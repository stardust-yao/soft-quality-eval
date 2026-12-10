"""Finite completion and nominal-head candidates; no automatic verdicts."""
import re

from .context import analyze_document as binding_document

REVISION = "2026-12-01-completion-v1"
PART = r"[^，,；;。！？\n]"
ACTOR = r"(?:[A-Za-z][A-Za-z0-9_]*|他|她|同事|负责人)"


def _span(text, start, end):
    return {"start": start, "end": end, "quote": text[start:end]}


def analyze_row(text, *, query="", heading="", context=()):
    structures, candidates = [], []

    def add(rule, match, requirement, slots):
        ev = _span(text, *match.span())
        structures.append({"rule": rule, "evidence": ev, "analysis": slots})
        candidates.append({
            "revision": REVISION, "rule": rule, "evidence": ev,
            "scope_evidence": _span(text, 0, len(text)),
            "level": "argument_and_reference_completion", "observed_slots": slots,
            "scope_slots": {"query": query, "heading": heading, "preceding_rows": list(context)},
            "missing": [requirement], "requirement": requirement,
            "result": "candidate_requires_context_adjudication", "automatic_error": False,
        })

    for match in re.finditer(r"(?:并且|并|同时)(?:结合|根据|依据)(?P<body>[^；;。！？\n]+?)(?=[；;。！？\n]|$)", text):
        if not re.search(r"核对|核查|检查|阅读|审阅", text[:match.start()]):
            continue
        body = match.group("body").rstrip("，, ")
        if not re.search(r"(?:整理|分析|汇总|评估|报告|资料|记录)$", body):
            continue
        add("basis-result-object-unbound", match,
            "既检查有无结果谓语，也检查谓语的对象或产物；材料内部的评估报告不算结果谓语，不能只凭提问可猜出对象放行。",
            {"basis_and_result": body, "object_binding": "requires_context",
             "noun_internal_verb_is_not_predicate": True})

    patterns = (
        ("task-concept-merge-mapping", r"(?:合成|合并为?)一项",
         "明确方向、做法、统计规则与拟建任务的包含、依据或交付关系，写明哪几项工作合并为哪项任务；项的数量不能代替实体关系。",
         {"roles": ["背景讨论", "工作方式", "拟建任务", "任务内交付项"]}),
        ("temporal-event-anchor", r"(?:重构|迁移|升级)后(?:复测|回归|测试|准备)",
         "后是相对于事件的时间关系，须说明哪个对象的哪项重构或迁移及完成条件；重复事件名不等于已绑定具体里程碑。",
         {"event_object": None, "completion_condition": "requires_context"}),
        ("negated-reclassification-load",
         rf"并非{PART}{{0,20}}?没人负责{PART}{{0,8}}[，,]而是{PART}{{0,55}}?尚未{PART}{{0,35}}?的工作",
         "核对否定纠正式对照的焦点和长定语中心语；负责人已安排与尚未登记是两个属性，不把已有和尚未一律分析成转折。",
         {"packaging": "否定纠正式对照＋后置中心语工作", "universal_contrast_ban": False}),
        ("event-noun-segmentation", r"讨论(?:明确|确定)(?!了)",
         "核对讨论是会议事件名词还是执行动作；日期后连续动词可能造成切分竞争，必要时补的、在讨论中或明确了，不禁止所有事件主语。",
         {"possible_readings": ["讨论事件／明确某安排", "讨论／明确某安排这件事"]}),
        ("deictic-artifact-binding", r"(?:当前|现有|已有)\s*(?:assertions?|断言|评分结果|结果|实现)",
         "先确定是否真为指示性名词短语，再绑定文件、代码、版本或提交记录；实现若修饰分工则不能误判成代码成果。",
         {"artifact_type": "requires_context", "identity": "requires_context"}),
        ("joint-viewing-calibration", rf"请你与\s*{ACTOR}\s*查看",
         "本项目读者偏好显式一起查看以说明共同动作；与某人查看并非全汉语语法禁句，只保留当前搭配候选。",
         {"reader_calibration": "一起查看", "universal_preposition_ban": False}),
        ("relative-marker-scope-competition",
         r"提出(?:了)?需要(?:讨论|修改|核实)(?:断言写法|评分方案|用例清单|修改项|问题)",
         "区分提出一个需要做某事的命题，与提出需要被讨论或修改的具体对象；有两种读取时补的或展开，不给所有动词修饰语机械加的。",
         {"readings": ["提出〔需要讨论／修改某对象〕", "提出〔需要讨论／修改的某对象〕"],
          "object_type": "命题／待提报对象"}),
        ("event-artifact-head", r"(?:现有|已有)实现",
         "区分实现活动、实现成果及已有分工；代码成果需写程序、代码或版本等中心语，事件性定语可合法，不认定实现从不能作名词。",
         {"semantic_types": ["活动", "代码成果", "方案"], "head_scope": "requires_context"}),
        ("shared-role-head-scope", r"已有实现和试跑分工",
         "核对分工是否共同统辖实现和试跑，写明此前谁负责哪些工作；不能把它机械补成实现结果和试跑结果分工。",
         {"shared_head": "分工", "event_modifiers": ["实现", "试跑"], "assignee": "requires_context"}),
        ("recipient-handoff-calibration", rf"给\s*{ACTOR}\s*交接",
         "按本项目读者校准用向某人交接材料或把材料交接给某人；不禁止介词给或动词后的交接给。",
         {"reader_calibration": "向某人交接／把材料交接给某人", "universal_preposition_ban": False}),
    )
    for rule, pattern, requirement, slots in patterns:
        for match in re.finditer(pattern, text, re.I):
            add(rule, match, requirement, slots)
    return {"structures": structures, "candidates": candidates}


def analyze_document(rows, *, query="", raw=""):
    base = binding_document(rows, query=query, raw=raw)
    source = list(rows)
    positioned = bool(raw) and all(isinstance(r.get("start"), int) for r in source)
    ordered = sorted(source, key=lambda r: r["start"]) if positioned else source
    order = {row["g"]: index for index, row in enumerate(ordered)}
    return [{
        "g": row["g"], "text": row["text"], "heading": row["heading"],
        "context_order_basis": "source_offsets" if positioned else "input_order",
        **analyze_row(row["text"], query=query, heading=row["heading"],
                      context=[{"g": r["g"], "text": r["text"]} for r in ordered[:order[row["g"]]]]),
    } for row in base]
