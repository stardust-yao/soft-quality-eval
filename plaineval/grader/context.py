"""Context-dependent entity and scale bindings; candidates are not verdicts."""
import re

from .discourse import analyze_document as discourse_document

REVISION = "2026-12-01-bindings-v1"


def _span(text, start, end):
    return {"start": start, "end": end, "quote": text[start:end]}


def analyze_row(text, *, query="", heading="", context=()):
    structures, candidates = [], []
    patterns = (
        ("deictic-version-binding", r"当前版本|这个版本|该版本",
         ["被测产品", "具体版本或可核验的版本定位"],
         "版本指示语须能绑定上下文或已核验项目实体；重复当前版本不算建立版本身份，确实未知时明说未知，不猜版本号。"),
        ("elliptical-scope-binding", r"全量(?:范围|覆盖|截止)?|覆盖(?:下降|降低|减少)",
         ["被量化或被覆盖的对象集合", "范围或覆盖维度"],
         "查明全量的名词中心语及覆盖的对象、维度；有明确的同义任务集合可以恢复，不要求每次重复数量，也不把全量一律判陌生。"),
        ("concurrent-participant-binding", r"并行(?:评估|测试|执行)?",
         ["同时执行的工作或批次", "人员或执行环境"],
         "区分同时做哪些工作与由哪些人或环境执行；泛称多人或多环境不等于已绑定本计划，举例、假设和泛论不强加具体姓名。"),
        ("increment-baseline-binding", r"新增\s*(?:token\s*)?消耗(?:较低|较高|更低|更高)?",
         ["新增的是哪项工作的消耗", "增量起点或比较基准"],
         "增量消耗与总消耗分开，并核对高低的比较基准；新增消耗不是通用禁用搭配，有明确统计基准时可成立。"),
        ("comparison-scale-binding", r"消耗(?:低于|高于|少于|多于)全量",
         ["比较双方的资源消耗量", "全量执行的具体对象"],
         "不能只把一个消耗量和一个省略对象的执行范围直接比较；检查上下文是否已显式建立同量纲省略，不因比较词本身判错。"),
    )
    for rule, pattern, slots, requirement in patterns:
        for match in re.finditer(pattern, text):
            ev = _span(text, *match.span())
            observed = {"required_bindings": slots, "binding_status": "requires_context"}
            structures.append({"rule": rule, "evidence": ev, "analysis": observed})
            candidates.append({
                "revision": REVISION, "rule": rule, "evidence": ev,
                "scope_evidence": _span(text, 0, len(text)),
                "level": "context_binding", "observed_slots": observed,
                "scope_slots": {"query": query, "heading": heading,
                                "preceding_rows": list(context)},
                "missing": slots, "requirement": requirement,
                "result": "candidate_requires_context_adjudication", "automatic_error": False,
            })
    return {"structures": structures, "candidates": candidates}


def analyze_document(rows, *, query="", raw=""):
    source = list(rows)
    positioned = bool(raw) and all(isinstance(r.get("start"), int) for r in source)
    ordered = sorted(source, key=lambda r: r["start"]) if positioned else source
    order = {row["g"]: index for index, row in enumerate(ordered)}
    base = discourse_document(source, query=query, raw=raw)
    result = []
    for row in base:
        context = [{"g": r["g"], "text": r["text"]} for r in ordered[:order[row["g"]]]]
        result.append({
            "g": row["g"], "text": row["text"], "heading": row["heading"],
            "context_order_basis": "source_offsets" if positioned else "input_order",
            **analyze_row(row["text"], query=query, heading=row["heading"], context=context),
        })
    return result
