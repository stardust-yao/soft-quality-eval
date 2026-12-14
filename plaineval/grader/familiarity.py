# -*- coding: utf-8 -*-
"""A2 用词熟悉度与解释

本模块产出候选、证据分类与概念计数，不负责整篇评分。
当前五层协议由plaineval.report.review按去重独立问题数计算100−N。
旧API中的K值pending及“唯一计分项”字段仅为历史格式兼容，不是当前计分机制。

两件事可自动：
    ① 候选发现：按一份固定概念清单在回答里定位（最长不重叠匹配）
    ② 汇总：读入逐词判定，按「绝对数扣分」的口径算**未解释陌生概念数**

判题（熟悉 / 不熟悉、是否需要解释、正文是否已解释）必须由人或 LLM
按判定表逐词完成——本模块不代替判题。

## 信息源（判定不靠读者确认，靠内部数据对照）

    E1 问题原文              用户自己的提问里出现过这个词
    E2 成员自然对话（IM 校准） 用户在日常表达里用过        ← 排除测试指令、同词不同义
    E3 项目资料（工具实际返回） 项目语境里已存在这个概念      ← 只认返回正文，不认调用参数
    E4 本轮回答自身           正文里已解释                ← 只有定义/例子算解释
    E5 Agent 自己的输出        ❌ 禁止作为证据（循环论证）

判定顺序：

    E1 命中          → 豁免（问题已给概念）
    E4 命中          → 豁免（正文已有解释）
    E2 或 E3 命中     → 豁免（内部已用）
    通用语料筛出的候选，在项目语料及人工校准表均无命中 → 不熟悉
    不熟悉且正文未解释 → 未解释陌生；不设「证据不足」第三档

## 四条硬标准（判题时必须遵守）

1. **「调用参数 / 下载完成通知」≠「读到内容」**
   只认实际返回的材料文本。工具返回里的标题不算读到正文。

2. **不能把 Agent 自己说过的话当作用户常用的证明**
   否则是循环论证：它先说了这个词，再用自己说过的话证明这个词读者熟悉。

3. **同词不同义不放行**
   如「基线」在统计语境和在项目语境不是一个概念，不能因为一个义项常见就放过另一个。

4. **测试指令不计入自然对话词频**
   「用这个词造个句」里的出现，不代表用户在自然表达里会用。

## 计数口径

绝对数扣分：**按概念去重**，不按出现次数。
长文本天然更容易出现生僻词——接受这个偏差，并在报告里写出来。
"""
from __future__ import annotations

import json
import os
import re
import zipfile
from pathlib import Path

# 【待定】每个「未解释陌生概念」扣多少分。仅为占位，不用于产出分数。
K_PER_TERM = None

# 标准路径：内部数据全不命中 + 正文未解释
# 兼容：早期把「读者确认不熟悉」当判据；现在不要求读者确认，保留为等类别名
FAIL_CLASSES = {"未解释陌生", "内部数据无命中且原文未解释", "读者确认不熟悉，原文未充分解释"}
PASS_CLASSES = {
    "问题已给概念", "项目资料已用", "Teams日常用语", "正文已有解释或线索",
    "正文语境可理解", "项目测试用语，正文也有解释", "已有概念组合，不另计",
    "日历专名，不计陌生", "人工校准熟悉", "通用词，非候选",
}
LEGACY_UNMATCHED_CLASSES = {"证据不足", "材料缺失", "待查"}
REVISION = "2026-12-01-a2-two-stage-v1"


def classify_candidate(concept: str, evidence: dict, *,
                       general_candidate: bool = True,
                       calibration: dict | None = None) -> str:
    """对已完成语料比对的候选落定二档；evidence 的命中已由调用方核对同词同义。

    calibration 由调用方按项目及义项选择，不做字符串近似或跨义项迁移。
    正文解释只免除解释缺失，不证明词语本身熟悉。
    """
    if not general_candidate:
        return "通用词，非候选"
    hits = {key for key, value in evidence.items()
            if key in {"E1", "E2", "E3", "E4"}
            and (value is True or (isinstance(value, str) and value.startswith(("命中", "有"))))}
    if calibration is not None:
        if (calibration.get("concept", "").casefold() != concept.casefold()
                or not isinstance(calibration.get("familiar"), bool)
                or not calibration.get("source")):
            raise ValueError("人工校准须匹配概念，并带熟悉度和来源")
        if calibration["familiar"]:
            return "人工校准熟悉"
        return "正文已有解释或线索" if "E4" in hits else "读者确认不熟悉，原文未充分解释"
    for key, label in (("E1", "问题已给概念"), ("E2", "Teams日常用语"),
                       ("E3", "项目资料已用"), ("E4", "正文已有解释或线索")):
        if key in hits:
            return label
    return "未解释陌生"

# 信息源登记（供文档与校验共用）
EVIDENCE_SOURCES = [
    {"id": "E1", "name": "问题原文", "proves": "用户提问里已出现", "boundary": "出现≠会用"},
    {"id": "E2", "name": "成员自然对话", "proves": "用户日常表达用过", "boundary": "排除测试指令；同词不同义不放行"},
    {"id": "E3", "name": "项目资料（工具实际返回）", "proves": "项目语境已存在", "boundary": "只认返回正文，不认调用参数"},
    {"id": "E4", "name": "本轮回答自身", "proves": "正文已解释", "boundary": "只有定义/例子算解释"},
    {"id": "E5", "name": "Agent 自己的输出", "proves": "无", "boundary": "禁止作为证据（循环论证）"},
]

# 不再往包里放领域数据：清单属于 case，放在 cases/<case>/inventory.json
EXAMPLE_INVENTORY = None


def load_inventory(path: str | None = None) -> list[tuple[str, re.Pattern]]:
    """读概念清单：[[概念, 正则], ...]

    清单是**领域相关**的——本仓库带的是 `cases/demo/inventory.json`，只有 3 项，仅作演示。
    换项目必须自己建：把该领域里"内行才懂、外行看到会卡住"的说法列出来。
    """
    if path is None:
        return None
    with open(path, encoding="utf-8") as file:
        raw = json.load(file)
    inv = raw["inventory"] if isinstance(raw, dict) else raw
    return [(term, re.compile(pat, re.IGNORECASE if re.search(r"[A-Za-z]", pat) else 0))
            for term, pat in inv]


def discover(text: str, inventory) -> list[dict]:
    """定位候选词：词边界匹配（术语只在作为独立词时命中），最长不重叠，同一概念多处逐条返回。

    词边界约束防止「收口」误匹配「验收口径」里的「收」+「口」（跨词边界）。
    """
    import jieba
    jieba.setLogLevel(60)
    bounds = set()
    cursor = 0
    for tok in jieba.cut(text):
        s = text.find(tok, cursor)
        if s >= 0:
            bounds.add(s)
            bounds.add(s + len(tok))
            cursor = s + len(tok)
    cands = []
    for term, rx in inventory:
        for m in rx.finditer(text):
            if m.end() > m.start() and m.start() in bounds and m.end() in bounds:
                cands.append((m.start(), m.end(), term, m.group(0)))
    cands.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    picked, last_end = [], -1
    for start, end, term, surface in cands:
        if start >= last_end:
            picked.append({"concept": term, "surface": surface,
                           "start": start, "end": end})
            last_end = end
    return picked


def general_frequency_candidates(text: str, min_freq: int = 100) -> list[dict]:
    """通用语料筛选第一步：jieba 分词后，词频低于 min_freq 的实词作为黑话候选。

    返回 [{word, pos, freq}, ...]，按出现顺序。只保留名词/动词/形容词等实词，
    单字、数词、代词、介词、助词等排除。
    """
    import jieba
    import jieba.posseg as pseg
    jieba.setLogLevel(60)
    jieba.initialize()
    freq = jieba.dt.FREQ
    candidates = []
    for word, pos in pseg.cut(text):
        if len(word) < 2:
            continue
        if pos[0] not in ("n", "v", "a"):
            continue
        f = freq.get(word, 0)
        if f < min_freq:
            candidates.append({"word": word, "pos": pos, "freq": f})
    return candidates


# ---------------------------------------------------------------------------
# 搭配语料库（通用语料筛选的第二步数据源）：中文维基百科句法搭配
# 来源 iris2hu/Chinese-collocation-complexity（MIT 开源）
# 格式：搭配(空格分词) \t 类型 \t ... \t 频次 \t ... \t 互信息
# ---------------------------------------------------------------------------

WIKI_COLLOC_URL = (
    "https://raw.githubusercontent.com/iris2hu/Chinese-collocation-complexity/"
    "main/collocation_data/wiki_collocation_data.txt.zip")
WIKI_COLLOC_CACHE = Path.home() / ".cache" / "plaineval" / "wiki_collocation_data.txt"

_colloc_data = {}


def _ensure_wiki_colloc(cache_path: str | None = None) -> str:
    """确保维基搭配库 txt 存在，返回路径。首次运行自动下载解压缓存。

    优先用显式 cache_path；其次用默认缓存 ~/.cache/plaineval/；
    都没有则下载（约 16.7MB zip）并解压。
    """
    if cache_path and Path(cache_path).is_file():
        return str(cache_path)
    if WIKI_COLLOC_CACHE.is_file():
        return str(WIKI_COLLOC_CACHE)
    WIKI_COLLOC_CACHE.parent.mkdir(parents=True, exist_ok=True)
    zip_path = WIKI_COLLOC_CACHE.with_suffix(".zip")
    import urllib.request
    urllib.request.urlretrieve(WIKI_COLLOC_URL, str(zip_path))
    with zipfile.ZipFile(zip_path) as archive:
        for name in archive.namelist():
            if name.endswith("wiki_collocation_data.txt"):
                with archive.open(name) as src, WIKI_COLLOC_CACHE.open("wb") as dst:
                    dst.write(src.read())
                break
    return str(WIKI_COLLOC_CACHE)


def load_wiki_collocations(cache_path: str | None = None) -> dict:
    """加载维基搭配库为 {搭配: 频次}。搭配是空格分词形式，如 "锁 范围"。"""
    if "data" in _colloc_data:
        return _colloc_data["data"]
    path = _ensure_wiki_colloc(cache_path)
    data = {}
    with open(path, encoding="utf-8") as file:
        for line in file:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 6:
                data[parts[1]] = int(parts[4])
    _colloc_data["data"] = data
    return data


def collocation_candidates(text: str, colloc_path: str | None = None,
                           min_freq: int = 1) -> list[dict]:
    """第一步·通用语料筛：分词后取相邻实词组合（搭配），查维基搭配库。

    搭配不在通用语料库（或频次 < min_freq）= 新颖搭配候选。
    返回 [{collocation, freq}, ...]，collocation 是空格分词形式。
    """
    import jieba
    import jieba.posseg as pseg
    jieba.setLogLevel(60)
    colloc = load_wiki_collocations(colloc_path)
    words = [(w, p) for w, p in pseg.cut(text)]
    candidates, seen = [], set()
    for i in range(len(words) - 1):
        # 只取相邻两词、且两个词都为实词的组合作为「搭配」；
        # 单词交给术语库直接定位兜底，三词碎片与含虚词的组合（如「目标 与 排期」）不是搭配，排除。
        span = words[i:i + 2]
        if not all(p[0] in "nva" for _, p in span):
            continue
        combo = " ".join(w for w, _ in span)
        if combo in seen:
            continue
        seen.add(combo)
        f = colloc.get(combo, 0)
        if f < min_freq:
            candidates.append({"collocation": combo, "freq": f})
    return candidates


def project_corpus_filter(candidates: list[dict], repo_doc: str = "",
                          query: str = "") -> list[dict]:
    """第二步·项目语料筛：候选在项目 repo 文档或用户 query 里字面出现 = 项目成员熟悉，排除。

    repo_doc 是该 case 对应的项目材料全文（公司环境提供），query 是用户提问。
    返回仍在候选（两处都没有）的搭配。
    """
    corpus = f"{repo_doc or ''}\n{query or ''}"
    remaining = []
    for cand in candidates:
        term = cand["collocation"].replace(" ", "")
        if term and term in corpus:
            continue
        remaining.append(cand)
    return remaining


def find_unfamiliar_terms(text: str, repo_doc: str = "", query: str = "",
                          colloc_path: str | None = None) -> list[dict]:
    """三步流程：通用语料筛 → 项目语料筛 → 人工术语库裁定。

    返回黑话候选 [{collocation, freq, term, reason}, ...]：
    - 人工术语库标「未确认」→ 黑话（权威，覆盖前两步）
    - 人工标「熟悉/已解释/不适用」→ 排除（权威，覆盖前两步）
    - 未登记 → 按前两步（通用语料与项目语料均无命中 = 黑话）
    """
    from ..data.terms import TermInventory, UNFAMILIAR
    candidates = collocation_candidates(text, colloc_path)
    candidates = project_corpus_filter(candidates, repo_doc, query)
    inventory = TermInventory()
    result = []
    seen = set()
    for cand in candidates:
        term = cand["collocation"].replace(" ", "")
        verdict = inventory.judge(term)
        if verdict.get("is_issue") is True:
            reason = verdict["reason"]
        elif verdict.get("is_issue") is False:
            continue
        else:
            reason = "通用语料与项目语料均无命中"
        if term not in seen:
            seen.add(term)
            result.append({**cand, "term": term, "reason": reason})
    # 术语库「未确认」的词直接在正文定位：覆盖单词级陌生词（收口/倒排/签收/复跑等），
    # 它们不再作为搭配候选产出，需由人工术语库兜底召回。
    for key, rec in inventory.terms.items():
        if rec.get("familiarity") != UNFAMILIAR:
            continue
        term = rec.get("term", key)
        hit = term in text or (term.lower() != term and term.lower() in text.lower())
        if not hit or term in seen:
            continue
        verdict = inventory.judge(term)
        if verdict.get("is_issue") is True:
            seen.add(term)
            result.append({"collocation": term, "freq": None,
                           "term": term, "reason": verdict["reason"]})
    return result


def check_evidence(j: dict) -> list[str]:
    """证据自洽校验：判为「未解释」的，E1–E4 必须全部未命中。

    这是防自己写错的一道闸——判了扣分但证据里写着「E3 命中」，
    说明标签和证据矛盾，必须人工回看。
    """
    ev = j.get("evidence") or {}
    cls = j.get("classification", "")
    if cls not in FAIL_CLASSES:
        return []
    keys = ("E4",) if cls == "读者确认不熟悉，原文未充分解释" else ("E1", "E2", "E3", "E4")
    hits = [k for k in keys
            if ev.get(k) is True or str(ev.get(k, "")).startswith(("命中", "有"))]
    if hits:
        return [f"{j['concept']}：判为未解释，但 {','.join(hits)} 显示命中"]
    return []


def summarize(judgments: list[dict]) -> dict:
    """按概念去重后汇总。judgments: [{concept, classification, eligible}]"""
    seen, fail, ok = set(), [], []
    for j in judgments:
        c = j["concept"]
        if c in seen:
            continue
        seen.add(c)
        cls = j.get("classification", "")
        if cls in FAIL_CLASSES or cls in LEGACY_UNMATCHED_CLASSES:
            fail.append(c)
        elif cls in PASS_CLASSES:
            ok.append(c)
    conflicts = [m for j in judgments for m in check_evidence(
        {**j, "classification": "未解释陌生"}
        if j.get("classification") in LEGACY_UNMATCHED_CLASSES else j)]
    return {
        "角色": "评估（唯一计分项，但 K 值 pending）",
        "证据矛盾": conflicts,
        "判过概念数": len(seen),
        "豁免数": len(ok),
        "未解释陌生概念数": len(fail),
        "未解释清单": fail,
        "规则版本": REVISION,
        "本轮处理": "只报计数，不产出分数（K 值未定）",
        "分母内生": "「适用概念数」算不算豁免类没有定论，所以判过/豁免/未解释三个数一起报，不合成比率。",
        "计数口径": "按概念去重，不按出现次数",
    }


def run(text: str, inventory_path: str | None = None,
        judgments_path: str | None = None,
        calibrations_path: str | None = None) -> dict:
    inv = load_inventory(inventory_path)
    if inv is None:
        return {
            "角色": "评估（唯一计分项，但 K 值 pending）",
            "状态": "未运行 —— 没有指定概念清单（aspects.json 的 inventory 字段）",
            "候选词数": None, "判过概念数": None, "豁免数": None,
            "未解释陌生概念数": None, "未解释清单": [], "证据矛盾": [],
            "怎么启用": "在 aspects.json 里指定 inventory 路径；清单必须按领域自建。",
            "信息源": EVIDENCE_SOURCES,
            "判定顺序": "通用语料筛候选 → 项目语料及人工校准比对；无命中即不熟悉，正文未解释则计问题；不设证据不足档",
        }
    cands = discover(text, inv)
    out = {
        "角色": "评估",
        "信息源": EVIDENCE_SOURCES,
        "判定顺序": "通用语料筛候选 → 项目语料及人工校准比对；无命中即不熟悉，正文未解释则计问题；不设证据不足档",
        "候选词数": len(cands),
        "候选": [{"概念": c["concept"], "原文形式": c["surface"]} for c in cands],
        "清单来源": inventory_path or "（未提供）",
    }
    if judgments_path and os.path.exists(judgments_path):
        with open(judgments_path, encoding="utf-8") as file:
            js = json.load(file)
        judgments = js if isinstance(js, list) else js.get("judgments", [])
        if calibrations_path:
            with open(calibrations_path, encoding="utf-8") as file:
                entries = json.load(file)["entries"]
            corrections = {entry["concept"].casefold(): entry for entry in entries}
            judgments = [
                {**j, "classification": classify_candidate(
                    j["concept"], j.get("evidence") or {},
                    calibration=corrections[j["concept"].casefold()])}
                if j["concept"].casefold() in corrections else j
                for j in judgments
            ]
            out["人工校准来源"] = calibrations_path
        out.update(summarize(judgments))
    else:
        out.update({
            "判过概念数": None,
            "未解释陌生概念数": None,
            "本轮处理": "未提供逐词判定（judgments）——候选已列出，请人判后回填",
            "K值": "pending",
        })
    return out
