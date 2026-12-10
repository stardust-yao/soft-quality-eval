"""Review information purpose and compressed arguments without changing frozen engines."""
import re

from .discourse import analyze_document as discourse_document
from .discourse import analyze_row as discourse_row

REVISION = "2026-12-01-information-v1"
DOMAIN_QUERY = re.compile(r"项目|任务|进展|进度|决定|dataset|下一步|负责", re.I)
RELATION_QUERY = re.compile(
    r"(?:为什么|为何)[^？?。]{0,40}(?:不能|不等于|不代表)"
    r"|(?:能否|是否)[^？?。]{0,30}(?:证明|推出)"
    r"|解释[^？?。]{0,30}(?:不等于|不代表)")
EXCLUSION = re.compile(
    r"(?:并)?不(?:等于|代表|证明|意味着)"
    r"|不能把[^，,；;。！？]{1,35}?(?:当作|视为)"
    r"|不能(?:据此|直接|仅凭[^，,；;。！？]{0,16})?(?:证明|认定|判定|算作|说|视为|宣布|替代)"
    r"|不(?:宜当成|应当作)"
    r"|(?:也)?不是[^，,；;。！？]{0,20}(?:证据|回执)")
PURPOSE = re.compile(
    r"(?:仅|只)?(?:可|能)?(?:供[^，,；;。！？]{1,25}(?:参考|了解)"
    r"|用于[^，,；;。！？]{1,30}|用来[^，,；;。！？]{1,30}"
    r"|作为[^，,；;。！？]{1,25}(?:背景|参考)"
    r"|支持[^，,；;。！？]{1,30})")
MODIFIER = re.compile(
    r"(?P<left>[^，,；;。！？：]{1,25}?(?:相关|涉及|对应|影响))"
    r"(?P<link>及|和|与)(?P<right>[^，,；;。！？：]{1,25}?的)"
    r"(?P<head>(?:原|最初|首次)?触发\s*(?:Case|用例))", re.I)
SCOPE_OBJECT = re.compile(
    r"(?P<verb>执行|重跑|运行)\s*(?P<object>(?:(?:全量|全部)\s*(?:或|和|及)\s*)?"
    r"(?:完整|全部)?(?:的)?(?:受影响|受波及|涉及)?范围)(?!内|中|以)")


def _span(text, start, end):
    return {"start": start, "end": end, "quote": text[start:end]}


def analyze_row(text, *, query="", heading="", is_heading=False):
    clauses = discourse_row(text, query=query, heading=heading, is_heading=is_heading)["clauses"]
    findings = []

    def add(rule, ev, requirement, slots):
        findings.append({
            "revision": REVISION, "rule": rule, "evidence": ev,
            "scope_evidence": _span(text, 0, len(text)),
                        "observed_slots": slots, "scope_slots": {"query": query, "heading": heading},
            "missing": [requirement], "requirement": requirement,
            "result": "candidate_requires_context_adjudication",
        })

    if is_heading or re.match(r"\s*(?:定义|用法|示例|例如|判定规则)[：:]", text):
        return {"clauses": clauses, "candidates": findings}
    if DOMAIN_QUERY.search(query) and not RELATION_QUERY.search(query):
        for clause in clauses:
            ev = clause["evidence"]
            part = ev["quote"]
            for match in EXCLUSION.finditer(part):
                start = ev["start"] + match.start()
                add(
                    "exclusion-information-purpose", _span(text, start, ev["end"]),
                    "说明这条信息支持的状态、具体行动或参考用途；不能只排除某种推断。"
                    "已有用途仍需检查否定尾句是否新增信息，不自动通过。",
                    {"exclusion": _span(text, start, ev["end"]),
                     "visible_purposes": [_span(text, m.start(), m.end()) for m in PURPOSE.finditer(text)],
                     "surrounding_clauses": clauses, "automatic_value_judgment": False})
    for match in MODIFIER.finditer(text):
        add("coordinated-modifier-event-head", _span(text, *match.span()),
            "拆开并列条件各自修饰的用例，展开触发缺陷的事件关系；不以定语数量阈值直接判错。",
            {name: _span(text, *match.span(name)) for name in ("left", "link", "right", "head")})
    for match in SCOPE_OBJECT.finditer(text):
        if match.group("object") == "范围":
            continue
        add("execution-scope-as-object", _span(text, *match.span()),
            "执行／重跑的对象应明确为用例或测试活动，范围作为限定；不要只写执行范围。",
            {name: _span(text, *match.span(name)) for name in ("verb", "object")})
    return {"clauses": clauses, "candidates": findings}


def analyze_document(rows, *, query="", raw=""):
    base = discourse_document(rows, query=query, raw=raw)
    kinds = {row["g"]: row.get("kind") for row in rows}
    return [{
        "g": row["g"], "text": row["text"], "heading": row["heading"],
        **analyze_row(row["text"], query=query, heading=row["heading"],
                      is_heading=kinds[row["g"]] == "heading"),
    } for row in base]
