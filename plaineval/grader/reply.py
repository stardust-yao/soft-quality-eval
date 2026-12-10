"""Finite reply-register, statistical-role and process-node candidates."""
import re

from .discourse import analyze_document as discourse_document

REVISION = "2026-12-01-reply-v1"
PART = r"[^，,；;。！？\n]"


def _span(text, start, end):
    return {"start": start, "end": end, "quote": text[start:end]}


def process_node(text):
    value = text.strip()
    milestone = re.fullmatch(
        r"(?P<subject>.{0,35}?(?:证据|材料|基线|规则|口径|结果|清单|报告|数据|方案|环境|条件|验收|复跑|测试))"
        r"(?P<predicate>(?:已|全部|均)?(?:收齐|齐备|备齐|就绪|收口|确定|确认|通过|完成))", value)
    if milestone:
        return {
            "text": value, "form": "milestone_clause",
            "subject": milestone.group("subject"), "predicate": milestone.group("predicate"),
            "role": "完成条件或目标状态，不据此推定已经完成",
            "nominal_head": "规则" if milestone.group("subject").endswith("规则") else None,
        }
    if re.match(r"(?:重新|再次|正式)?(?:复跑|重跑|回归|验收|测试|收集|补齐|汇总|收齐|确定|明确|确认|制定|完成|提交)", value):
        return {"text": value, "form": "activity_phrase", "subject": None,
                "predicate": None, "role": "动作或活动名称"}
    return {"text": value, "form": "unresolved", "role": "有限模板未覆盖，不判错"}


def analyze_row(text, *, query="", heading=""):
    structures, candidates = [], []

    def add(rule, match, requirement, slots):
        ev = _span(text, *match.span())
        structures.append({"rule": rule, "evidence": ev, "analysis": slots})
        candidates.append({
            "revision": REVISION, "rule": rule, "evidence": ev,
            "scope_evidence": _span(text, 0, len(text)),
                        "observed_slots": slots, "scope_slots": {"query": query, "heading": heading},
            "missing": [requirement], "requirement": requirement,
            "result": "candidate_requires_context_adjudication", "automatic_error": False,
        })

    asks_wording = re.search(r"(?:能否|是否可以|可不可以|能不能|如何|怎么).{0,8}(?:宣称|声称|称|表述|措辞)", query)
    if not asks_wording:
        for match in re.finditer(
                rf"(?:不能|不宜|不应)(?:再|直接|简单|轻易)?(?:宣称|声称|称)(?:为)?"
                rf"(?P<claim>{PART}{{2,55}})", text):
            add("speech-act-instead-of-state", match,
                "区分对象命题p与对言说行为SAY(x,p)的情态限制；状态问题须直接回答对象状态，不只评价能否如此称说。",
                {"claim": _span(text, *match.span("claim")), "speech_actor": None,
                 "matrix_function": "限制某种说法的使用", "object_state": "requires_context",
                 "exceptions": ["用户明确问措辞或可否对外宣称", "有必要的来源归属或引语", "明确的声明许可规则"]})

    for match in re.finditer(
            r"(?:分别)?在(?P<counts>\d+\s*(?:条|项|个)(?:\s*[、,，]\s*\d+\s*(?:条|项|个))*)"
            r"中(?P<predicate>更优|更好|表现更好)", text):
        add("comparative-count-role-compression", match,
            "展开维度、比较双方、样本中心语及数量的统计角色；写明N是更优样本数量还是比较集合规模，不把在N条中更优当作通用禁句。",
            {"counts": _span(text, *match.span("counts")),
             "predicate": _span(text, *match.span("predicate")),
             "sample_head": None, "count_role": "更优样本数／比较集合规模，须结合上下文落定",
             "dimension_mapping": "requires_context", "base_population": "requires_context"})

    separator = r"(?:→|->|⇒)"
    node = r"[^，,；;。！？“”「」：:\n→⇒]+?"
    for match in re.finditer(rf"{node}(?:\s*{separator}\s*{node})+(?=[，,；;。！？“”「」\n]|$)", text):
        parts = re.split(rf"\s*{separator}\s*", match.group())
        nodes = [process_node(part) for part in parts]
        forms = {n["form"] for n in nodes}
        if forms == {"milestone_clause", "activity_phrase"}:
            add("process-node-form-switch", match,
                "核对同层流程节点是主谓式完成条件还是动作短语；明确角色后可混合，不按字面动词先后位置或箭头本身判错。",
                {"nodes": nodes, "forms": sorted(forms),
                 "role_labels": "not_explicit_in_matched_sequence",
                 "already_completed_inference": False})
    return {"structures": structures, "candidates": candidates}


def analyze_document(rows, *, query="", raw=""):
    return [{
        "g": row["g"], "text": row["text"], "heading": row["heading"],
        **analyze_row(row["text"], query=query, heading=row["heading"]),
    } for row in discourse_document(rows, query=query, raw=raw)]
