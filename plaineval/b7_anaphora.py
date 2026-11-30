# -*- coding: utf-8 -*-
"""B7 指代清不清 —— 按对象类别诊断

依据：Gatti, Martinelli, Navigli (2026). Interpretable Coreference Resolution
      Evaluation Using Explicit Semantics. ACL 2026. doi:10.18653/v1/2026.acl-long.2126
      批评单一总分「不给诊断信息」，主张按语义类别报。

判据（硬）：
    能列出 ≥2 个合理对象 → 指代不清
    只有一个合理对象     → 清楚

另加一档（可扣分）：
    需读者自己配对 —— 如「前一份 / 后一份」，要回到前文数出两个对象才能对上。
    这不是「不清」，但读者要额外推理，属于表述问题。

类别：人 / 文件 / 时间 / 项目 / 层级·分组 / 决策项

**扫描器必须人工剔误报**：「因此 / 据此 / 此前 / 此外 / 与此同时」里的「此」不是实体回指。
本实现的「此」已用前后向排除，但仍建议人工过一遍。
"""
from __future__ import annotations

import re

from .units import clean_units

ANAPH = [
    ("前/后/这/那一+量词", re.compile(r"(前|后|这|那)一(份|个|条|项|版|批|层|点)")),
    ("该+名词", re.compile(r"该([\u4e00-\u9fa5]{2,6})")),
    ("上述+名词", re.compile(r"上述([\u4e00-\u9fa5]{2,6})")),
    ("此+名词（排除因此/据此/此前等）",
     re.compile(r"(?<![因据从为彼])此(?!前|外|时|举|后|致|类|间|刻)([\u4e00-\u9fa5]{2,6})")),
    ("它/它们", re.compile(r"它们|它(?!们)")),
    ("其+名词（排除其中/其他/尤其/极其等）", re.compile(r"其(?![中他余它实次外是极])")),
    ("前者/后者", re.compile(r"前者|后者")),
    ("泛指回指", re.compile(r"(各层|各项|同一组|整组|这一项)")),
]

# 句主题关键词：**通用默认值**，不含任何具体项目/人名。
# 这只是「句子在讲什么」的粗分类，用于快速定位句子，**不是指代对象的类别**。
# 如果你的 case 里有特定角色名、文件类型，用 aspects.json 的 "anaphora_categories"
# 覆盖对应类别，不要改这个文件。
CAT = {
    "人": ["负责人", "执行人", "复核人", "同事", "团队", "谁", "Owner", "Member"],
    "文件": ["文件", "文档", "表格", "清单", "工单"],
    "时间": ["日期", "窗口", "时间", "本周", "下周", "当天"],
    "项目": ["项目", "任务", "实例", "模块", "用例"],
    "层级/分组": ["层", "组", "分类", "等级", "批次", "档"],
    "决策项": ["决定", "拍板", "取舍", "决策", "建议", "方案", "规则"],
}

# 需要读者自己配对的形式
PAIRING = re.compile(r"(前|后)一(份|个|条|项)")


def _trim_to_np(surface: str) -> str:
    """把「指示词 + 贪婪名词」匹配结果截到名词短语边界。

    「上述时间块落实到」→「上述时间块」；「该用例的执行」→「该用例」。
    只处理以「上述/该/此」开头、且带 {2,6} 贪婪尾巴的命中；
    其余（它/其/前者/前一份等）原样返回。

    判据：指示词后面连续保留名词性词（n/z/eng/m/q），
    遇到动词/形容词/助词/副词即停——那部分是被贪婪量词误吞的谓语尾巴。
    """
    head = None
    for h in ("上述", "该", "此"):
        if surface.startswith(h):
            head = h
            break
    if head is None:
        return surface
    rest = surface[len(head):]
    if not rest:
        return surface
    import jieba
    import jieba.posseg as pseg
    jieba.setLogLevel(60)
    kept = ""
    for w, f in pseg.cut(rest):
        if f.startswith(("n", "z", "eng")) or f in ("m", "q"):
            kept += w
        else:
            break
    return head + kept if kept else surface


def _theme(s: str, cats: dict | None = None) -> str:
    """句子主题的粗分类（供快速定位用，不是指代对象类别）。

    指代词（如「它们」）所指对象的类别取决于先行词——先行词往往在别的句子，
    或在本句里却不是句主题词。因此不能用整句关键词计数来判定指代类别，
    指代类别必须人工确认后填回。
    """
    table = {**CAT, **(cats or {})}
    sc = {k: sum(s.count(w) for w in ws) for k, ws in table.items()}
    best = max(sc.items(), key=lambda x: x[1])
    return best[0] if best[1] > 0 else "未分类"


def scan(raw: str, categories: dict | None = None) -> dict:
    units, _ = clean_units(raw)
    hits = []
    seen = set()
    for i, s in enumerate(units, 1):
        for label, rx in ANAPH:
            for m in rx.finditer(s):
                surf = _trim_to_np(m.group(0))
                key = (i, surf)
                if key in seen:
                    continue
                seen.add(key)
                hits.append({
                    "句序": i, "类型": label, "表达": surf,
                    "句主题": _theme(s, categories),
                    "指代类别": None,   # 需人工判定后填回
                    "需配对": bool(PAIRING.search(s)),
                    "原句": s,
                })
    from collections import Counter
    # 去重单位 = 一个可指认的阅读障碍点，不是命中次数。
    # 「前一份 / 后一份」在同一句里 = 一处问题，不能算两处。
    pairing_sentences = sorted({h["句序"] for h in hits if h["需配对"]})
    return {
        "作者句数": len(units),
        "回指数": len(hits),
        "每百句": round(len(hits) / max(1, len(units)) * 100, 1),
        "句主题计数": dict(Counter(h["句主题"] for h in hits)),
        "需配对数": len(pairing_sentences),
        "需配对句序": pairing_sentences,
        "明细": hits,
        "去重单位": "一个可指认的阅读障碍点（句级）。同一句里的多个指代算一处。",
        "指代类别判定": "代码不自动判定指代对象类别（句内关键词计数不可靠）；「指代类别」字段需人工确认后填回。",
        "说明": "「需配对」= 同一句里出现两个指代（如「前一份/后一份」），读者要回前文数对象才能对上。",
    }
