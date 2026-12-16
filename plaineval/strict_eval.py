"""strict_eval.py — 严格判据 + 受影响字数打分的完整评估器。

与 plaineval/grader/llm_judge.py 的宽松 LLMJudge 不同，本模块是「从严」判据：

判据（从严 + 两条豁免）：
- 术语没解释 / 只否定排除 / 主语指代不明 / 真实歧义 / 时间状态不清 → issue；
- 豁免①：引用 Repo 原话不要求展开（如「先用少量真实 case 验证」）；
- 豁免②：不制造不存在的歧义（如「首版本地实现」只有「首版+本地实现」一种读法）；
- reason 要求具体到词/短语，悬停标注时能看懂「到底哪个词、哪个指代有问题」。

打分：总分 = 100 × (1 − 受影响字数 / 回答总字数)，重叠区间只计一次。
（这是线上报告 v16 的实际公式；README 里「100 − 问题数」是更早的协议，二者不同。）

跨模型稳健性（换 judge 模型尽量不产生大差距）：
- 解析失败不静默当 clear：自动「修复重问」一次，仍失败抛错（fail loud）；
- verdict 归一化：issue / Issue / 问题 / 有问题 都认；数组长度不足或元素非法 → 重问；
- DeepSeek 端点显式关思考模式（thinking=disabled）：思考模式忽略 temperature，
  且长 prompt 下可能把 max_tokens 全花在 reasoning 上、content 返回空；
- 可选多数投票：PLEVAL_JUDGE_VOTES=N（默认 1）同一 chunk 采 N 次取多数；
- evaluate() 返回带 judge_model（追溯每份分数用的哪个判官模型）；
- 确定性规则（缺中心语 / 回归缩写 / 术语库）不经过 LLM，跨模型一致。

Provider 无关，配置优先级同 llm_judge.py：
  PLEVAL_LLM_BASE_URL / PLEVAL_LLM_MODEL / PLEVAL_LLM_API_KEY 环境变量，或构造参数。
默认 base_url=https://api.deepseek.com, model=deepseek-chat。

用法：
    from plaineval.strict_eval import StrictJudge, evaluate
    judge = StrictJudge()
    result = evaluate(raw_text, query_text, judge)
    # result: {"score", "affected", "total", "problems", "findings"}
    # findings 每个含 module/rule/g/quote/reason，供报告原文标注。
"""
from __future__ import annotations

import json
import os
import re

from plaineval.case.linguistics import source_units, tokenize
from plaineval.grader import (cohesion, completion, context, discourse,
                              information, reply)
from plaineval.grader.llm_judge import _post, LEVEL_CRITERIA

# 规则预筛信号：命中才进入 LLM 精判，控制调用量。
SIGNALS = re.compile(
    r"不能|不代表|不等于|不足以|未核实|未取得|尚未|尚无|没有|未(?:能|曾|再)|"
    r"状态|进度|完成|进行中|未知|未决|待定|待确认|"
    r"\d+\s*(?:条|项|个|份|次|名|人)|数量|额度|规模|一小批|一批|"
    r"日期|截止|时间点|时间要求|今天|下班前|下午|中午|"
    r"中心语|对象|接受者|负责人|分工|对齐|基线|范围")
NEG = re.compile(
    r"(?:不能|不足以|尚未|仍未|未能|没有|无法|无从|未)"
    r"[^，,；;。！？]{0,24}?"
    r"(?:确认|核实|补齐|承诺|判断|认定|出|提供|得到|完成|明确|给出|取得|得出|定|提交|交付)")
SUBJ_GAP = re.compile(
    r"(?:一小批|一批|部分|若干|大量|少量|多个|一些|几项|某项)(?![的个条项份次名种])"
    r"|(?:提交|交付|登记|验收|评分|评估|测试)(?:已|已经|尚未|未|将|需要|可以|正在)")
# 轻动词 + 事物名词宾语，缺名物化中心语（「统筹用例」应说「统筹用例的收集/固定」）。
# 只保留真轻动词（含义宽泛、需事件宾语）：完成/实现/达成/主导是普通动词，不算；
# 负责(?!人|的) 排除「负责人」「负责的」这类非动宾用法。
# 双向负向前瞻：动作中心语在宾语前（「固定 case」）或后（「case 的收集」）都算完整，不判。
# SEP 排除引号，不跨引号匹配，避免「无法推进」…「平台不支持」这类跨短语误伤。
LIGHT_VERB = r"统筹|负责(?!人|的)|推进|开展|落实"
THING_NOUN = (r"用例|资料|基线|评分器|日志|文档|报告|工具|平台|环境|名单|清单|目录|文件"
              r"|版本|分支|仓库|权限|指标|阈值|范围|口径|case")
ACTION_NOUN = (r"收集|整理|固定|开发|搭建|执行|编写|验证|评审|测试|试跑|评测|验收|交接|提交"
               r"|交付|更新|核实|确认|梳理|排查|回归|修复|维护|部署|配置|评估|评分|汇总|说明|记录")
SEP = r'。；！？"“”‘’「」'
MISSING_HEAD = re.compile(
    r"(?:" + LIGHT_VERB + r")"
    r"(?![^" + SEP + r"]{0,12}?(?:" + ACTION_NOUN + r")[^" + SEP + r"]{0,6}?(?:" + THING_NOUN + r"))"
    r"[^" + SEP + r"]{0,16}?(?:" + THING_NOUN + r")"
    r"(?![^" + SEP + r"]{0,2}(?:" + ACTION_NOUN + r"))")
# 项目缩写未展开：「回归」=「回归测试」，单独跟名词（可信度/试跑/口径）时缺「测试」展开。
ABBREV_EXPAND = re.compile(r"回归(?!测试)[\u4e00-\u9fff]")

_FENCE = re.compile(r"```(?:json)?", re.I)


def _extract_json_array(raw):
    """从判官回复中提取 JSON 数组（兼容 ```json 围栏、前后多余说明文字）。"""
    if not raw:
        return []
    text = _FENCE.sub("", str(raw)).strip()
    start = text.find("[")
    if start < 0:
        return []
    try:
        arr, _ = json.JSONDecoder().raw_decode(text[start:])
        return arr if isinstance(arr, list) else []
    except json.JSONDecodeError:
        end = text.rfind("]")
        if end > start:
            try:
                arr = json.loads(text[start:end + 1])
                return arr if isinstance(arr, list) else []
            except json.JSONDecodeError:
                return []
    return []


def _norm_verdict(v):
    """归一化 verdict：不同模型可能输出 issue/Issue/问题/有问题/是。"""
    s = str(v or "").strip().lower()
    if not s:
        return "clear"
    return "issue" if ("issue" in s or s in ("问题", "有问题", "是", "yes", "true")) else "clear"


class StrictJudge:
    """从严判据：稍有影响理解就判 issue，但遵守两条豁免，reason 具体到词/短语。"""

    def __init__(self, base_url=None, model=None, api_key=None,
                 temperature=0.0, timeout=60):
        self.base_url = (base_url or os.environ.get("PLEVAL_LLM_BASE_URL")
                         or "https://api.deepseek.com")
        self.model = model or os.environ.get("PLEVAL_LLM_MODEL") or "deepseek-chat"
        self.api_key = (api_key or os.environ.get("PLEVAL_LLM_API_KEY")
                        or os.environ.get("OPENAI_API_KEY") or "")
        self.temperature = temperature
        self.timeout = timeout
        # 可选多数投票：PLEVAL_JUDGE_VOTES=N（默认 1）同一 chunk 采 N 次取多数，降低模型随机性
        self.votes = max(1, int(os.environ.get("PLEVAL_JUDGE_VOTES") or 1))
        self.criteria = "\n".join(LEVEL_CRITERIA.values())

    def batch(self, items, batch_size=8):
        """items: [(fragment, query), ...] → [{verdict, level, reason}, ...] 一一对应。"""
        results = []
        for i in range(0, len(items), batch_size):
            chunk = items[i:i + batch_size]
            listed = "\n\n".join(f"[片段{j}]\n读者问题：{q}\n原文：{f}"
                                 for j, (f, q) in enumerate(chunk))
            prompt = (
                "你是评估 PMO Agent 回复「可理解性」的判官。按下列判据逐段检查原文片段。\n\n"
                f"{self.criteria}\n\n"
                "判为「问题(issue)」的情形（任一条成立即 issue）：\n"
                "1. 术语/领域词没解释，读者读不懂含义；或搭配不当/用词生硬（如「结果尚未定型」——结果不会定型，「资料与结果尚未闭环」——闭环通常搭配流程）；\n"
                "2. 只做否定排除（不能说X/不能视为X/不代表X），没给实际状态或正向结论；\n"
                "3. 主语、动作对象或指代不明，读者要猜「谁/什么东西」；\n"
                "4. 修饰关系或并列层级存在多种合理解读，或连续名词/动词堆叠导致读者读不懂在说什么"
                "（如「取证覆盖」「来源根目录定位错误」），或斜杠连接的词关系不明（如「模拟/单题结果」分不清是并列还是修饰），读者要停下回看才能分清；\n"
                "5. 时间/状态/进度分不清，读者不知道现在是完成还是没完成。\n\n"
                "标注锚点（判的时候务必对齐下面的尺度，正反例是固定标准）：\n"
                "[clear] 首版本地实现 —— 只有「首版+本地实现」一种自然读法，不算歧义\n"
                "[clear] 先用少量真实 case 验证 —— 引用 Repo 原话，不要求展开「少量」具体是多少\n"
                "[clear] 负责第一轮回归测试执行并参与断言编写 —— 有「执行/编写」动作中心语，动宾完整（主语在上下文中可省略，不算缺主语）\n"
                "[issue] 统筹用例、输入资料与 Cowork 基线 —— 「统筹用例」缺动作中心语，读者不知道统筹用例的什么\n"
                "[issue] 均已建单推进 —— 「建单」是黑话，读者读不懂含义\n\n"
                "豁免（下列情况判 clear，不算问题）：\n"
                "- 片段引用项目资料/Repo 原话，原话措辞是既定事实，不要求展开或精确化"
                "（如「先用少量真实 case 验证」）。\n"
                "- 只有一种自然读法、不存在真实歧义（如「首版本地实现」只能读成"
                "「首版+本地实现」，不要切成「首版本/地实现」这种不存在的词）。\n\n"
                "只有读者「一步就能直接得到状态/结果/下一步」且无上述问题才是 clear。\n"
                "稍有影响理解就判 issue，宁可从严；但必须遵守上面的豁免，不要为找问题而制造问题。\n\n"
                f"{listed}\n\n"
                "逐个片段判断，输出 JSON 数组（顺序与片段编号一致），不要其他文字：\n"
                '[{"verdict": "issue" 或 "clear", "level": "P/S/D 或空", '
                '"reason": "针对该片段具体说明：哪个词没解释／哪个指代不明／哪句只否定没给正向结论'
                '／哪个并列或修饰分不清，要具体到词或短语，一句话大白话"}, ...]'
            )
            runs = [self._judge_chunk(chunk, prompt) for _ in range(self.votes)]
            results.extend(self._majority(runs))
        return results

    def _judge_chunk(self, chunk, prompt, attempts=2):
        """对一个 chunk 调判官并解析；解析不出合法数组时「修复重问」，仍失败则抛错。"""
        raw = ""
        max_tokens = 300 * len(chunk)
        for _ in range(attempts):
            raw = _post(self.base_url, self.api_key, self.model,
                        [{"role": "user", "content": prompt}],
                        self.temperature, max_tokens, self.timeout)
            res = self._normalize_parsed(_extract_json_array(raw), len(chunk))
            if res is not None:
                return res
            prompt = (f"上一次输出不是合法 JSON 数组，或元素个数不等于 {len(chunk)}。"
                      f"请重新输出：只输出 JSON 数组本身（不要解释、不要代码块标记），"
                      f"数组长度必须为 {len(chunk)}，顺序与片段编号一致。\n\n" + prompt)
            max_tokens *= 2
        raise RuntimeError(
            f"LLM judge 输出无法解析（model={self.model}, 条数={len(chunk)}）: {raw[:300]!r}")

    @staticmethod
    def _normalize_parsed(parsed, n):
        """校验并归一化；长度不足或元素非法 → None（触发重问）。"""
        if not isinstance(parsed, list) or len(parsed) < n:
            return None
        out = []
        for p in parsed[:n]:
            if not isinstance(p, dict) or "verdict" not in p:
                return None
            out.append({"verdict": _norm_verdict(p.get("verdict")),
                        "level": str(p.get("level") or ""),
                        "reason": str(p.get("reason") or "")})
        return out

    @staticmethod
    def _majority(runs):
        """多次采样多数票；单次直接返回。"""
        if len(runs) == 1:
            return runs[0]
        from collections import Counter
        out = []
        for j in range(len(runs[0])):
            votes = Counter(r[j]["verdict"] for r in runs)
            verdict = votes.most_common(1)[0][0]
            pick = next(r[j] for r in runs if r[j]["verdict"] == verdict)
            out.append({"verdict": verdict, "level": pick["level"], "reason": pick["reason"]})
        return out

    @staticmethod
    def _parse_list(raw):
        """（兼容旧接口）解析回复为 [{verdict, level, reason}]；失败返回 []。"""
        out = []
        for p in _extract_json_array(raw):
            if isinstance(p, dict):
                out.append({"verdict": _norm_verdict(p.get("verdict")),
                            "level": str(p.get("level") or ""),
                            "reason": str(p.get("reason") or "")})
        return out

    def judge_collocations(self, items, batch_size=24):
        """判断每个「词语搭配」普通读者能否一眼看懂。

        items: [(term, ctx), ...] → [{term, verdict, reason}, ...]
        生僻组合/黑话判 issue，常见表达判 clear。带上下文判断，避免孤立词误判。
        """
        results = []
        for i in range(0, len(items), batch_size):
            chunk = items[i:i + batch_size]
            prompt = (
                "判断下面每个「词语搭配」在它的上下文里，普通读者（非项目成员，第一次看这份报告）能否一眼看懂：\n"
                "判「issue」= 生僻组合/黑话，读者要停下想、或不知道在说什么；\n"
                "判「clear」= 常见表达，或从上下文能直接理解。\n\n"
                "锚点（固定标准）：\n"
                "[clear] 频道讨论 —— 常见表达\n"
                "[clear] 文件内容 —— 常见表达\n"
                "[clear] 存在卡点 —— 项目常见表达（卡点=阻塞点，读者能懂）\n"
                "[issue] 评测路线 —— 生僻组合，读者不知道「评测的路线」是什么\n"
                "[issue] 建单 —— 黑话，读者读不懂\n\n"
                "待判断列表（搭配 —— 上下文）：\n"
                + "\n".join(f"- {t} —— {ctx}" for t, ctx in chunk) + "\n\n"
                '逐个判断，输出 JSON 数组（顺序一致）：[{"term":"...","verdict":"issue"或"clear"}, ...]'
            )
            raw = _post(self.base_url, self.api_key, self.model,
                        [{"role": "user", "content": prompt}],
                        self.temperature, 300 * len(chunk), self.timeout)
            parsed = _extract_json_array(raw)
            for j in range(len(chunk)):
                term = chunk[j][0]
                if j < len(parsed) and isinstance(parsed[j], dict):
                    results.append({"term": term,
                                    "verdict": parsed[j].get("verdict", "clear"),
                                    "reason": parsed[j].get("reason", "") or ""})
                else:
                    results.append({"term": term, "verdict": "clear", "reason": ""})
        return results


def deterministic(raw, query, term_inventory_path=None):
    """确定性规则 + 术语库，产出候选（g 为句子序号；familiarity 无 g）。"""
    rows = source_units(raw)
    for row in rows:
        row["tokens"] = tokenize(row["text"])
    findings = []
    for name, mod in (("discourse", discourse), ("information", information),
                      ("cohesion", cohesion), ("reply", reply),
                      ("context", context), ("completion", completion)):
        try:
            kwargs = {"query": query, "raw": raw}
            if name == "cohesion":
                kwargs["entity_aliases"] = None
            for item in mod.analyze_document(rows, **kwargs) or []:
                if not isinstance(item, dict):
                    continue
                for cand in item.get("candidates", []):
                    ev = cand.get("evidence") or {}
                    findings.append({"module": name, "rule": cand.get("rule", "?"),
                                     "g": item.get("g"), "quote": ev.get("quote", "")})
        except Exception:
            pass
    # 术语库发现（可选）：路径不存在则跳过
    inv_path = term_inventory_path or os.environ.get("PLEVAL_TERM_INVENTORY")
    if inv_path and os.path.exists(inv_path):
        try:
            from plaineval.grader.familiarity import load_inventory, discover
            from plaineval.data.terms import TermInventory
            inv_list = load_inventory(inv_path)
            term_inv = TermInventory()
            for item in discover(raw, inv_list):
                v = term_inv.judge(item["concept"])
                if v.get("is_issue"):
                    findings.append({"module": "familiarity", "rule": item["concept"],
                                     "g": None, "quote": item["surface"],
                                     "start": item["start"], "end": item["end"]})
        except Exception:
            pass
    return rows, findings


def total_chars(raw):
    return len(re.sub(r"\s+", "", raw))


def affected_chars(raw, rows, issues):
    """受影响字数：词/词组问题计片段；句/语段问题计完整句；区间合并去重。"""
    intervals = []
    sent_by_g = {r["g"]: r for r in rows if r.get("g") is not None}
    for it in issues:
        g = it.get("g")
        if it.get("module") == "familiarity" or g is None:
            q = re.sub(r"[\*\#\>`\|]", "", it.get("quote", "")).strip()
            if " / " in q:
                q = q.split(" / ")[0].strip()
            if len(q) < 2:
                continue
            start = raw.find(q)
            if start >= 0:
                intervals.append((start, start + len(q)))
        else:
            row = sent_by_g.get(g)
            if row:
                intervals.append((row["start"], row["start"] + len(row["text"])))
    if not intervals:
        return 0
    intervals.sort()
    merged = []
    for s, e in intervals:
        if merged and s < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return sum(e - s for s, e in merged)


def affected_spans(raw, rows, findings):
    """受影响区间（供报告原文标注）：每个区间带去重后的 reason 列表。"""
    spans = []
    sent_by_g = {r["g"]: r for r in rows if r.get("g") is not None}
    for f in findings:
        g = f.get("g")
        reason = (f.get("reason") or "").strip()
        if f.get("module") == "familiarity" or g is None:
            q = re.sub(r"[\*\#\>`\|]", "", f.get("quote", "")).strip()
            if " / " in q:
                q = q.split(" / ")[0].strip()
            if len(q) < 2:
                continue
            # 优先用 start/end（discover 词边界定位），否则 raw.find（会误定位到同词首现位置）
            if f.get("start") is not None and f.get("end") is not None:
                start, end = f["start"], f["end"]
            else:
                start = raw.find(q)
                if start < 0:
                    continue
                end = start + len(q)
            spans.append((start, end, reason))
        else:
            row = sent_by_g.get(g)
            if row:
                spans.append((row["start"], row["start"] + len(row["text"]), reason))
    spans.sort(key=lambda x: x[0])
    merged = []
    for s, e, r in spans:
        if merged and s < merged[-1][1]:
            ms, me, mrs = merged[-1]
            new = mrs + ([r] if r and r not in mrs else [])
            merged[-1] = (ms, max(me, e), new)
        else:
            merged.append((s, e, [r] if r else []))
    return merged


def missing_head_reason(text):
    """缺中心语的具体 reason：「统筹用例」→「统筹」后只跟「用例」事物名词，缺动作中心语。"""
    m = MISSING_HEAD.search(text)
    if not m:
        return None
    hit = m.group(0)
    lv = re.search(LIGHT_VERB, hit)
    tn = re.search(THING_NOUN, hit)
    verb = lv.group(0) if lv else ""
    thing = tn.group(0) if tn else ""
    return (f"「{verb}」后面只跟了「{thing}」这个事物名词，缺动作中心语"
            f"（收集/整理/固定/开发/执行/编写等），读者不知道对「{thing}」做什么")


def abbrev_reason(text):
    """缩写未展开的具体 reason：「回归可信度」→「回归」是「回归测试」缩写，缺「测试」。"""
    m = re.search(r"回归([\u4e00-\u9fff]+)", text)
    if not m:
        return None
    return (f"「回归」是「回归测试」的缩写，单独用读者不知道指什么，"
            f"「回归{m.group(1)}」应展开为「回归测试的{m.group(1)}」")


COLLOC_STOP = {"无法", "无", "不", "可", "尚未", "未", "已", "的", "了",
               "内", "版", "作", "单", "跑", "线"}


def detect_stacks(text, repo_doc=""):
    """长难句候选：连续同词性堆叠（≥2 动词 或 ≥3 名词），组合不在 repo（排除固定术语）。"""
    import jieba
    import jieba.posseg as pseg
    jieba.setLogLevel(60)
    tokens = [(w, p) for w, p in pseg.cut(text)]
    out = []
    i = 0
    while i < len(tokens):
        w, p = tokens[i]
        if p[0] not in "nv":
            i += 1
            continue
        seg = [(w, p)]
        j = i + 1
        while j < len(tokens):
            wj, pj = tokens[j]
            if pj[0] == p[0]:
                seg.append((wj, pj))
                j += 1
            else:
                break
        combo = "".join(w for w, _ in seg)
        is_stack = (p[0] == "v" and len(seg) >= 2) or (p[0] == "n" and len(seg) >= 3)
        if is_stack and combo not in (repo_doc or ""):
            out.append(combo)
        i = j
    return out


def extract_vobj(words):
    """动词 + 宾语中心语的动宾搭配：跳过修饰语，遇标点/连词/介词/助词停止，取最后一个实词。

    「讨论断言写法」→「讨论+写法」（断言是「写法」的定语，不是宾语）。
    """
    pairs = []
    for i in range(len(words)):
        w, p = words[i]
        if p[0] != "v" or p == "vn" or len(w) < 2:
            continue
        head = None
        for j in range(i + 1, min(i + 6, len(words))):
            wj, pj = words[j]
            if pj[0] in "xc" or pj in ("uj", "p", "d", "r", "m", "q", "u"):
                break
            if len(wj) >= 2:
                head = wj
        if head and head != w:
            pairs.append((w, head))
    return pairs


def unfamiliar_collocations(raw, query, repo_doc="", colloc_path=None):
    """动宾搭配（动词+宾语中心语）候选 + 维基/项目语料过滤，返回 [(term, ctx), ...] 供 LLM 精判。

    提取动宾结构而非相邻词对；在维基通用语料或 repo 材料/query 里出现过的排除。
    """
    import jieba
    import jieba.posseg as pseg
    from plaineval.grader.familiarity import load_wiki_collocations
    jieba.setLogLevel(60)
    colloc = load_wiki_collocations(colloc_path)
    words = [(w, p) for w, p in pseg.cut(raw)]
    cands = []
    for w, h in extract_vobj(words):
        if colloc.get(f"{w} {h}", 0) >= 1:
            continue
        cands.append(f"{w} {h}")
    corpus = f"{repo_doc or ''}\n{query or ''}"
    cands = [c for c in cands if c.replace(" ", "") not in corpus]
    cands = sorted(set(cands))
    out = []
    for combo in cands:
        term = combo.replace(" ", "")
        idx = raw.find(term)
        if idx >= 0:
            ctx = raw[max(0, idx - 20):idx + len(term) + 20].replace("\n", " ")
            out.append((term, ctx))
    return out


def evaluate(raw, query, judge, term_inventory_path=None, repo_doc="", colloc_path=None):
    """完整评估：规则候选 → LLM 精判（从严+豁免）→ 受影响字数打分。

    repo_doc：项目材料全文（过滤项目内部熟悉搭配）；colloc_path：维基搭配库路径。
    二者任一提供才启用「生僻搭配」识别。
    """
    rows, det = deterministic(raw, query, term_inventory_path)
    rule_gs = {f["g"] for f in det if f["module"] != "familiarity" and f.get("g") is not None}
    covered = rule_gs | {f["g"] for f in det if f.get("g") is not None}
    cand = {}
    for g in rule_gs:
        cand[g] = next(r for r in rows if r["g"] == g)["text"]
    missing_head = {}
    abbrev = {}
    for row in rows:
        if row.get("kind") != "prose" or row["g"] in covered:
            continue
        text = row["text"].strip()
        if len(text) < 14:
            continue
        hit_det = False
        if MISSING_HEAD.search(text):
            missing_head[row["g"]] = text
            hit_det = True
        elif ABBREV_EXPAND.search(text):
            abbrev[row["g"]] = text
            hit_det = True
        if (hit_det or SUBJ_GAP.search(text) or NEG.search(text)
                or SIGNALS.search(text) or detect_stacks(text, repo_doc)):
            cand[row["g"]] = text
    items = [(t, query) for t in cand.values()]
    verdicts = judge.batch(items) if items else []
    g2text = list(cand.keys())
    jargon = [{"module": "familiarity", "rule": f["rule"], "g": None, "quote": f["quote"],
               "start": f.get("start"), "end": f.get("end"),
               "reason": f"术语「{f['rule']}」在项目资料和正文里都没解释，读者可能读不懂含义"}
              for f in det if f["module"] == "familiarity"]
    # 生僻搭配：误判率高，已关掉。生僻词/搭配走术语库人工加（unfamiliar_collocations 仅供候选提示，不自动进 findings）
    llm_issues = []
    # 缺中心语：确定性规则直接判 issue，不进 LLM 主批（避免尺度漂移）
    for g, text in missing_head.items():
        llm_issues.append({"module": "cohesion", "rule": "missing-head", "g": g,
                           "quote": text, "reason": missing_head_reason(text)})
    # 缩写未展开：确定性规则直接判 issue
    for g, text in abbrev.items():
        llm_issues.append({"module": "cohesion", "rule": "abbrev-expand", "g": g,
                           "quote": text, "reason": abbrev_reason(text)})
    for g, v in zip(g2text, verdicts):
        if v["verdict"] == "issue":
            mods = [f["module"] for f in det if f.get("g") == g and f["module"] != "familiarity"]
            mod = mods[0] if mods else "context"
            reason = v.get("reason", "") or "读者要停下回看、补一步推理才能读懂这段"
            llm_issues.append({"module": mod, "rule": "llm-issue", "g": g, "quote": cand[g],
                               "reason": reason})
    issues = jargon + llm_issues
    aff = affected_chars(raw, rows, issues)
    total = total_chars(raw)
    score = round(100 * (1 - aff / total), 2) if total else 0
    return {"score": score, "affected": aff, "total": total,
            "problems": len(issues), "findings": issues,
            "judge_model": getattr(judge, "model", "")}
