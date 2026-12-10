"""Finite project-report contracts, not a general semantic or grammar judge.

Separate event wording, aspect/modality and discourse purpose. Surface spans
are observations, not parser-produced subjects, semantic roles or truth claims.
Unknown analyses abstain; every candidate still needs contextual adjudication.
"""
import re

REVISION = "2026-12-09-discourse-v3"
META_VERBS = ("区分", "说明", "介绍", "列出", "讨论", "汇报", "展示")
VERBS = (
    "|".join(META_VERBS) + "|"
    "补齐|收口|提交|确认|核实|核对|回填|更新|整理|收集|汇总|推进|安排|评审|复核|测试|"
    "执行|交接|归档|恢复|升级|固定|锁定|明确|记录|提供|修复|完成|发布|建立|重跑|开始|收尾|验证|检查|验收"
)
PREDICATE = re.compile(VERBS)
AGENT = r"(?:我们|你们|我|你|他|她|项目经理|测试负责人|任务负责人|[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)"
REPORT_LABEL = re.compile(r"当前(?:进度|进展|状态)|目前(?:进度|进展|状态)|项目状态|进展概况|已经完成|已完成事项")
PLAN_LABEL = re.compile(r"下一步|后续计划|执行计划|行动计划|待办|需要你处理")
RULE_LABEL = re.compile(r"定义|用法|示例|例如|判定规则|完成标准|完成状态规则")
ASPECT = re.compile(r"已经|已|正在|进行中|尚未|仍未|未开始|刚启动|刚开始|了")
MODAL = re.compile(r"请|建议|计划|下一步|随后|将|应当|应该|需要|仍需|尚需|仍待|尚待|需|待")
UNKNOWN_STATE = re.compile(r"无法(?:确认|判断|确定)|(?:状态|进度|期限|数量|范围|目标|负责人)(?:仍|尚)?(?:未知|不明|不明确)")
PENDING = re.compile(r"(?:仍需|尚需|仍待|尚待|需要|需|待)\s*(?:(?:逐项|逐一|进一步|再次|共同|最终|再)\s*)?(?:确认|核实|核对)")
INFERENCE = re.compile(
    r"(?:并)?不(?:等于|代表|证明|意味着)"
    r"|不(?:能|可)(?:替代|代替|当作|算作|计为)"
    r"|不能(?:据(?:此|这份|该|以上|上述)?[^，,；;。！？]{0,8}?|直接|仅凭[^，,；;。！？]{0,16})?"
    r"(?:认定|判定|算作|说|视为|宣布|确认|承诺|判断|计为|当作|替代|代替|证明)"
    r"|不能(?:把|将)[^，,；;。！？]{0,24}?(?:计为|视为|当作|算作|认定)"
    r"|(?:尚|目前)?不足以(?:判断|确认|承诺|核实|认定|支持|说明)"
    r"|不宜当成")
EVIDENTIAL = re.compile(
    r"(?:尚无|未见|尚未看到|没有(?:查到|看到)?|未找到|缺少)"
    r"[^，,；;。！？]{0,45}?(?:完成|结束|恢复|出分|提交|通过|交付|发布)"
    r"[^，,；;。！？]{0,12}?(?:确认|证明)(?=[，,；;。！？]|$)"
    r"|(?:没有|尚无|未找到)[^，,；;。！？]{0,12}证据(?:能)?证明[^，,；;。！？]{1,30}"
    r"|(?:本次)?未(?:从[^，,；;。！？]{0,15})?(?:独立)?核实[^，,；;。！？]{1,45}"
    r"|未(?:取得|获取|拿到|收到)[^，,；;。！？]{0,30}?(?:证据|记录|结果|确认)")
RESULT_CONCLUSION = re.compile(
    r"(?:因此|所以)[^，,；;。！？]{0,16}(?:判断为|处于|正在|已进入|刚开始|刚启动)")
OP_SELF_REPORT = re.compile(
    r"(?:本次|本轮|这次|此次)"
    r"[^。！？]{0,40}?"
    r"(?:没有|未(?:曾|再|另|将)?|不(?:会|再|替|另|将)?)"
    r"[^，。；！？]{0,25}?"
    r"(?:修改|创建|派发|提醒|联系|发起|归档|发送|验收|删除|变更|新建|读取|汇总|保存|更新|发布|提交)")


def _span(text, start, end):
    return {"start": start, "end": end, "quote": text[start:end]}


def _parts(text, start=0, end=None, separators="，,；;。！？"):
    end = len(text) if end is None else end
    pairs = {"“": "”", "「": "」", "（": "）", "(": ")"}
    stack, cursor, parts = [], start, []
    for pos in range(start, end):
        char = text[pos]
        if char in pairs:
            stack.append(pairs[char])
        elif stack and char == stack[-1]:
            stack.pop()
        elif not stack and char in separators:
            if text[cursor:pos].strip():
                parts.append(_span(text, cursor, pos))
            cursor = pos + 1
    if text[cursor:end].strip():
        parts.append(_span(text, cursor, end))
    return parts


def _agent(prefix, context):
    match = re.search(rf"(?:由|请)\s*(?P<actor>{AGENT})", prefix)
    if not match:
        match = re.search(
            rf"(?P<actor>{AGENT})\s*(?:仍|尚|还)?(?:需要|需|将|会|负责)"
            r"(?:逐项|逐一|进一步|再次|共同|最终|再)?(?:确认|核实|核对)?$", prefix)
    if not match:
        match = re.search(rf"(?P<actor>{AGENT})\s*(?:已经|已|正在)?$", prefix)
    if match:
        return {"actor": match.group("actor"), "source": "explicit_clause_prefix"}
    if context and all(context.get(k) for k in ("actor", "quote")):
        return {**context, "source": "explicit_local_owner_context"}
    return None


def classify_clause(text, start=0, end=None, *, owner_context=None):
    """Expose visible components; a bare VP is underspecified outside context."""
    end = len(text) if end is None else end
    clause = text[start:end]
    domain = re.match(
        rf"\s*(?:\d+[.、]\s*)?(?:针对|对于|对)(?:已|未|尚未)(?:{VERBS})"
        r"(?:Case|case|用例|任务|材料)(?:当天|逐条|分别|及时)\s*", clause)
    feature_start = domain.end() if domain else 0
    predicate = PREDICATE.search(clause, feature_start)
    prefix = clause[:predicate.start()] if predicate else clause
    feature_prefix = clause[feature_start:predicate.start()] if predicate else clause[feature_start:]
    aspect = (ASPECT.search(clause, feature_start, predicate.start())
              if predicate else ASPECT.search(clause, feature_start))
    if predicate and aspect is None:
        aspect = re.match(r"了", clause[predicate.end():])
    modal = MODAL.search(feature_prefix)
    unknown = UNKNOWN_STATE.search(clause)
    if INFERENCE.search(clause):
        role = "inference_only"
    elif EVIDENTIAL.search(clause):
        role = "evidential_process"
    elif re.match(r"\s*(?:如果|若|假如|假设)", clause):
        role = "condition"
    elif re.search(r"是否|哪些|多少|何时|哪里|谁来", clause):
        role = "question"
    elif modal and predicate:
        role = "action_plan"
    elif unknown or re.search(r"进行中|未开始|刚启动|刚开始", clause):
        role = "state_report"
    elif predicate and (
            re.search(r"已经|已|正在|尚未|仍未|未$", feature_prefix)
            or re.match(r"\s*了", clause[predicate.end():])):
        role = "state_report"
    elif predicate and re.fullmatch(r"\s*[:：]?\s*(?:(?:\d+[.、]|[-•])\s*)?(?:同时|并且|以及|并)?\s*", feature_prefix):
        role = "bare_activity"
    else:
        role = "unknown"
    pending = PENDING.search(clause)
    return {
        "evidence": _span(text, start, end), "role": role,
        "predicate": _span(text, start + predicate.start(), start + predicate.end()) if predicate else None,
        "surface_preverbal": prefix,
        "surface_complement": clause[predicate.end():] if predicate else None,
        "aspect_marker": aspect.group() if aspect else None,
        "modal_marker": modal.group() if modal else None,
        "polarity": "negative" if re.search(r"没有|尚未|仍未|不能|不等于|不代表|未开始", clause) else "unmarked",
        "agent": _agent(clause[:pending.end()] if pending else prefix, owner_context),
        "analysis_status": "surface_markers_only" if role != "unknown" else "abstain",
    }


def _expected(label):
    if RULE_LABEL.search(label):
        return "rule_or_example"
    if PLAN_LABEL.search(label):
        return "action_plan"
    if REPORT_LABEL.search(label):
        return "state_report"
    return "unspecified"


def _parallel_groups(text):
    groups = [(p["start"], p["end"]) for p in _parts(text, separators="；;。！？")]
    for match in re.finditer(r"[“「]([^”」]+)[”」]", text):
        if (re.search(r"目前到|处于|阶段(?:为|是)", text[:match.start()])
                or re.match(r"的?阶段", text[match.end():])):
            groups.append(match.span(1))
    return groups


def analyze_row(text, *, query="", heading="", owner_context=None, is_heading=False):
    local_label = text.split("：", 1)[0] if "：" in text else ""
    expected = _expected(local_label)
    if expected == "unspecified":
        expected = _expected(heading)
    clauses = [classify_clause(text, p["start"], p["end"], owner_context=owner_context)
               for p in _parts(text)]
    findings = []

    def add(rule, ev, requirement, slots):
        findings.append({
            "revision": REVISION, "rule": rule, "evidence": ev,
            "scope_evidence": _span(text, 0, len(text)),
                        "observed_slots": {}, "scope_slots": slots,
            "missing": [requirement], "requirement": requirement,
            "result": "candidate_requires_context_adjudication",
        })

    if is_heading or expected == "rule_or_example":
        return {"expected_role": expected, "clauses": clauses, "candidates": findings}
    project_query = bool(re.search(
        r"项目|任务|进度|阶段|下一步|正在推进|评估|benchmark|计划|方案|交付|验收|复盘"
        r"|资料|辨识|查询|核对|跟进|卡点|同名|冲突|回归", query))
    evidence_question = bool(re.search(
        r"证据|依据|为什么|为何|能否认定|(?:是否|有没有|有无)[^？?，,；;]{0,18}(?:完成|做完|结束|通过)|完成了吗|做完了吗", query))
    op_match = OP_SELF_REPORT.search(text)
    if op_match:
        add("operation-self-report",
            _span(text, op_match.start(), op_match.end()),
            "正文不应以“本次未做某事”交代未请求的操作；应直接报告状态或结果。",
            {})
    for clause in clauses:
        ev = clause["evidence"]
        part = ev["quote"]
        pending = PENDING.search(part)
        if pending and not clause["agent"]:
            add("confirmation-agent-unbound",
                _span(text, ev["start"] + pending.start(), ev["start"] + pending.end()),
                "核实／确认动作需绑定执行者；若只报告未知，直接写无法确认的对象状态。",
                {"clause": clause, "owner_context": owner_context})
        if project_query and not evidence_question:
            match = INFERENCE.search(part)
            if match:
                add("project-inference-without-result",
                    _span(text, ev["start"] + match.start(), ev["end"]),
                    "项目回答需给状态、明确未知或具体计划，不以不等于等排除推理代替结果。",
                    {"clause": clause, "query": query})
            match = EVIDENTIAL.search(part)
            if match and not RESULT_CONCLUSION.search(text[ev["end"]:]):
                add("evidence-process-instead-of-state",
                    _span(text, ev["start"] + match.start(), ev["start"] + match.end()),
                    "整体状态查询应直接报告已知状态或无法确认的结果，而非查证过程或缺少完成确认。",
                    {"clause": clause, "query": query})

    for start, end in _parallel_groups(text):
        body = text[start:end]
        matrix = classify_clause(text, start, end)["predicate"]
        if matrix and matrix["quote"] in META_VERBS:
            continue
        if not re.search(r"、|，同时|,同时|以及", body):
            continue
        parts = _parts(text, start, end, separators="、，,")
        if len(parts) < 2:
            continue
        analyses = [classify_clause(text, p["start"], p["end"]) for p in parts]
        roles = {a["role"] for a in analyses}
        shared_aspect = (roles <= {"state_report", "bare_activity"}
                         and re.match(rf"\s*(?:{AGENT}\s*)?已(?:经)?(?={VERBS})", body))
        if (roles <= {"state_report", "bare_activity", "action_plan"}
                and "state_report" in roles and roles.intersection({"bare_activity", "action_plan"})
                and not shared_aspect
                and not any(re.search(r"下一步|后续|建议|随后|接下来", p["quote"]) for p in parts)):
            add("parallel-state-action-mix", _span(text, start, end),
                "同层并列统一为状态报告或执行短语；需要两者时明确分开已知状态和下一步。",
                {"members": analyses, "shared_aspect": False})

    relevant = clauses
    if local_label and expected != "unspecified":
        offset = text.index("：") + 1
        relevant = [classify_clause(text, p["start"], p["end"])
                    for p in _parts(text, offset)]
    roles = {c["role"] for c in relevant}
    if ((expected == "state_report" and roles and roles <= {"bare_activity", "action_plan"})
            or (expected == "action_plan" and roles == {"state_report"})):
        add("heading-function-mismatch", _span(text, 0, len(text)),
            "正文话语功能须与当前进度或下一步计划标题一致；事实前提与后续行动可显式分隔。",
            {"heading": heading, "local_label": local_label, "expected_role": expected,
             "observed_clauses": relevant})
        matrix = next((clause["predicate"] for clause in relevant if clause["predicate"]), None)
        if matrix and matrix["quote"] in META_VERBS:
            findings[-1]["function_contract"] = {
                "expected_role": expected, "matrix_predicate": matrix,
                "embedded_aspect_is_not_matrix_state": True,
            }
    return {"expected_role": expected, "clauses": clauses, "candidates": findings}


def analyze_document(rows, *, query="", raw=""):
    result = []
    full_lines = raw.split("\n")
    for row in rows:
        heading, owner = row.get("heading", ""), row.get("owner_context")
        if raw and isinstance(row.get("start"), int):
            start = row["start"]
            lines = raw[:start].split("\n")
            for index in range(len(lines) - 2, -1, -1):
                line = lines[index]
                label = re.sub(r"^[#\s]+|\*\*|`", "", line).strip()
                if (re.match(r"^\s*#{1,6}\s+", line)
                        or (label and len(label) <= 30 and (_expected(label) != "unspecified"
                            or label in ("总体判断", "正在推进", "主要风险和阻碍", "当前负责人")
                            or full_lines[index + 1].lstrip().startswith(("：", ":"))))):
                    heading = label
                    break
            line_end = raw.find("\n", start)
            line = raw[raw.rfind("\n", 0, start) + 1:line_end if line_end >= 0 else len(raw)]
            plain_line = re.sub(r"\*\*|`", "", line)
            match = re.match(rf"\s*[-•]?\s*(?P<actor>{AGENT})\s*[｜|：:]", plain_line)
            if match:
                owner = {"actor": match.group("actor"), "quote": line.strip(), "g": row["g"]}
        result.append({
            "g": row["g"], "text": row["text"], "heading": heading, "owner_context": owner,
            **analyze_row(row["text"], query=query, heading=heading,
                          owner_context=owner, is_heading=row.get("kind") == "heading"),
        })
    return result
