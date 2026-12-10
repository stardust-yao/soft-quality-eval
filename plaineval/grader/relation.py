"""Finite, typed surface-relation contracts for a non-scoring review queue.

Types and slots are observable lexical approximations, not a dependency parser,
SRL output, a learned lexicon, or a proof that a sentence is ungrammatical.
"""
import re

REVISION = "2026-12-01-relations-v4"
TYPE_PATTERNS = {
    "event": r"执行|测试|运行|提交|交付|发布|准备|分析|复核|复测|验证|评审|申请|升级|开发|修改|培训|签收|签名|盖章",
    "artifact": r"(?i:case)|(?:测试)?用例|(?:测试)?案例|报告|表格|材料|文档|安装包|清单",
    "resource": r"环境|额度|账号|权限|设备|经费|人手|人员|资源",
    "time": r"截止|期限|日期|时间|日程|窗口|时限|预算",
    "timezone": r"北京时间|UTC(?:[+-]\d+)?|GMT(?:[+-]\d+)?|东八区",
}
CONTRACTS = {
    "event-object": "推迟活动时明确活动；材料名不自动等于相关活动。",
    "acceptance-agent": "接受方案的参与方须明确，不能让方案本身承担接受动作。",
    "resource-predicate": "资源状态与受阻活动分开，检查并列项的语义类型。",
    "comparison-operands": "分别命名各字段的比较双方，而非把不同字段相互比较。",
    "conditional-quantity": "条件比较需明确被比较量及基准。",
    "statistical-population": "排除统计项时命名受影响的统计口径或集合。",
    "condition-types": "完成条件中的并列项需统一为可检查的结果或事件。",
    "schedule-coordination": "多时点动作串需明确先后或并行关系。",
    "timezone-binding": "时区限定时间，不与截止事件作同层并列。",
    "conditional-chain": "条件、换算、结论和排除项的绑定关系需分别可追踪。",
    "proposition-pair": "两个含内部动作的名词化命题在关系谓词前集中出现，需检查主干保持负担。",
    "assurance-scope": "资源判断、认知依据与保证命题不能压成未展开的模态链。",
    "causal-branching": "多项原因和行动需分别有对应关系，而非共享一个因此。",
    "hypothesis-transfer": "示例条件推到实际结论前须写明条件适用性。",
    "decision-direction": "拒绝某日期的原因需与提前或延后的处置方向对应。",
    "stream-barrier": "边出结果边评分与全部完成后才评分的启动关系需区分。",
    "priority-prerequisite": "优先级不是启动条件；执行低依赖项不自动成为准备高依赖条件的前提。",
}


def types(text):
    observed = [name for name, pattern in TYPE_PATTERNS.items() if re.search(pattern, text)]
    without_artifact_heads = re.sub(TYPE_PATTERNS["artifact"], "", text)
    if "event" in observed and not re.search(TYPE_PATTERNS["event"], without_artifact_heads):
        observed.remove("event")
    primary = "event" if "event" in observed else next(iter(observed), "unknown")
    return {"primary": primary, "observed": observed}


def evidence(text, start, end):
    return {"start": start, "end": end, "quote": text[start:end]}


def span(text, pattern):
    match = re.search(pattern, text)
    return evidence(text, *match.span()) if match else None


def clauses(text):
    """Split only outside quotes/brackets; retain local offsets and separators."""
    pairs = {"“": "”", "「": "」", "（": "）", "(": ")"}
    stack, result, start = [], [], 0
    for index, char in enumerate(text):
        if char in pairs:
            stack.append(pairs[char])
        elif stack and char == stack[-1]:
            stack.pop()
        elif not stack and char in "，,；;。！？":
            if text[start:index].strip():
                result.append({**evidence(text, start, index), "separator": char})
            start = index + 1
    if text[start:].strip():
        result.append({**evidence(text, start, len(text)), "separator": ""})
    return result


def analyze_unit(text):
    records = []

    def add(rule, match, slots, missing=(), supported=False):
        requirement = CONTRACTS[rule]
        records.append({
            "rule": rule, "status": "supported" if supported else "candidate",
            "evidence": evidence(text, *match.span()) if hasattr(match, "span") else match,
            "slots": slots, "missing": list(missing), "requirement": requirement,
        })

    for match in re.finditer(r"(?:延后|推迟|延期|提前)(?P<object>[^，。；：]{1,60})", text):
        obj = match.group("object")
        observed = types(obj)
        if observed["primary"] in ("event", "time"):
            add("event-object", match, {"object": observed}, supported=True)
        elif observed["primary"] == "artifact":
            add("event-object", match, {"object": observed}, ("event",))

    for match in re.finditer(r"(?:这|该方案|此方案|这一调整)(?:需要|须|应)(?:明确)?接受(?=[，。；]|$)", text):
        add("acceptance-agent", match, {"accepted": "anaphoric_proposal", "agent": None}, ("agent",))
    for match in re.finditer(r"(?:由|需|需要)(?:用户|负责人|Owner|客户|你|验收人)(?:明确)?(?:接受|批准|认可)", text, re.I):
        add("acceptance-agent", match, {"agent": match.group()}, supported=True)

    for match in re.finditer(r"(?P<subjects>[^，。；：]{1,60})(?P<predicate>受阻)", text):
        items = re.split(r"、|或|及|和", match.group("subjects"))
        tagged = [{"text": item, **types(item)} for item in items]
        if len(items) > 1 and any(t["primary"] == "resource" for t in tagged):
            add("resource-predicate", match, {"subjects": tagged}, ("obstructed_event",))
        elif all(t["primary"] == "event" for t in tagged):
            add("resource-predicate", match, {"subjects": tagged}, supported=True)

    for match in re.finditer(r"(?P<operands>[^：；。]{1,80})是否一致", text):
        obj = match.group("operands")
        items = re.split(r"、", obj)
        if len(items) < 3:
            continue
        bound = bool(re.search(r"与|对照|各自|分别|两份|原始|基线", obj))
        add("comparison-operands", match, {"fields": items, "counterpart": bound},
            () if bound else ("counterparts_for_each_field",), supported=bound)

    for match in re.finditer(r"(?:若|如果)(?P<quantity>[^，。；]{0,16}?)(?:超过|低于|高于)(?P<bound>窗口|阈值|预算|时限)", text):
        quantity = match.group("quantity").strip()
        add("conditional-quantity", match, {"quantity": quantity or None, "bound": match.group("bound")},
            () if quantity else ("compared_quantity",), supported=bool(quantity))

    for match in re.finditer(r"(?:避免|不得|不要)(?P<action>混入|计入)(?P<population>[^，。；]{0,18}统计)", text):
        population = match.group("population")
        bound = population != "统计"
        add("statistical-population", match, {"population": population if bound else None},
            () if bound else ("statistical_population",), supported=bound)

    for match in re.finditer(r"以(?P<items>[^，。；：]{1,60}?)(?:作为|为)(?:完成|验收)条件", text):
        items = re.split(r"及|和|与|、", match.group("items"))
        tagged = [{"text": item, **types(item)} for item in items]
        primary = {item["primary"] for item in tagged}
        if "artifact" in primary and "event" in primary:
            add("condition-types", match, {"conditions": tagged}, ("uniform_event_or_result",))
        elif primary == {"event"}:
            add("condition-types", match, {"conditions": tagged}, supported=True)

    for match in re.finditer(r"按[“「](?P<steps>[^”」]+)[”」]推进", text):
        steps = match.group("steps")
        times = re.findall(r"中午|上午|下午|下班前|\d{1,2}:\d{2}", steps)
        if len(times) > 1:
            explicit = bool(re.search(r"→|先.+再|随后|同时|之后", steps))
            add("schedule-coordination", match, {"times": times, "explicit_edges": explicit},
                () if explicit else ("temporal_action_edges",), supported=explicit)

    for match in re.finditer(r"按(?P<items>[^；。]{1,70})倒排", text):
        items = match.group("items")
        bad = bool(re.search(r"、\s*(?:" + TYPE_PATTERNS["timezone"] + r")", items))
        if re.search(TYPE_PATTERNS["timezone"], items):
            add("timezone-binding", match, {"timezone_is_coordinate": bad},
                ("timezone_attached_to_time",) if bad else (), supported=not bad)

    cs = clauses(text)
    roles = {
        "assumption": [c for c in cs if re.search(r"若|假设|如果", c["quote"])],
        "conversion": [c for c in cs if re.search(r"总共|合计|换算", c["quote"])],
        "outcome": [c for c in cs if re.search(r"仅支持|只能处理|可处理", c["quote"])],
        "exclusion": [c for c in cs if re.search(r"(?:没有|未|不)包含", c["quote"])],
    }
    if (len(roles["assumption"]) > 1 and all(roles.values())
            and not any(c["separator"] in ("。", "！", "？") for c in cs[:-1])):
        add("conditional-chain", evidence(text, 0, len(text)), roles, ("separate_named_inference_steps",))

    for match in re.finditer(
            r"(?P<left>[^：；，]+的(?:决定|要求|安排))，?\s*(?:与|和)"
            r"(?P<right>[^；，]+的(?:决定|要求|安排))(?P<relation>尚未明确对齐|尚未对齐|未协调)", text):
        left, right = match.group("left"), match.group("right")
        embedded = all(re.search(r"暂停|继续|完成|执行|跑完|补充", part) for part in (left, right))
        if embedded:
            add("proposition-pair", match, {"left": left, "right": right, "relation": match.group("relation")},
                ("separate_proposition_heads",))

    for match in re.finditer(r"(?:资源上|人员方面|资源方面)[，,][^；。]{0,10}(?:没有|缺少|不足)[^；。]{0,8}(?:依据|证据)(?:保证|确保)(?P<event>[^；。]+)", text):
        add("assurance-scope", match, {"event": match.group("event"), "observed_resources": None},
            ("resource_facts_separate_from_assurance",))

    for match in re.finditer(r"因此|所以|因而", text):
        left, right = text[:match.start()], text[match.end():]
        premises = [c["quote"] for c in clauses(left) if c["quote"].strip()]
        effects = [c["quote"] for c in clauses(right) if c["quote"].strip()]
        if len(premises) > 1 and len(effects) > 1 and re.search(r"并|同时", right):
            add("causal-branching", evidence(text, 0, len(text)),
                {"premises": premises, "effects": effects}, ("premise_effect_mapping",))

    for match in re.finditer(r"(?:如果|若)(?P<condition>[^，；。]{1,40}(?:不接受|不同意)[^，；。]{1,24})[，,](?P<actions>[^。；]+)", text):
        condition, actions = match.group("condition"), match.group("actions")
        date = bool(re.search(r"\d+月\d+日|截止|日期|期限", condition))
        directions = {"later": bool(re.search(r"延后|延期|推迟", actions)),
                      "less_scope": bool(re.search(r"压缩|缩减|减少", actions))}
        reason = bool(re.search(r"太早|太晚|过早|过晚|提前|来不及", condition))
        if date and all(directions.values()) and not reason:
            add("decision-direction", match, {"condition": condition, "effects": directions},
                ("reason_for_rejecting_date",))

    return {
        "text": text, "clauses": cs, "records": records,
        "review_status": "candidates" if any(r["status"] == "candidate" for r in records)
        else "limited_support" if records else "uncovered",
        "unexamined_contracts": sorted(set(CONTRACTS) - {r["rule"] for r in records}),
    }


def analyze_document(rows, raw=""):
    """Rows must be in source order; g remains the existing review-unit ID."""
    units = [{"g": row["g"], **analyze_unit(row["text"])} for row in rows]
    by_g = {unit["g"]: unit for unit in units}

    def link(rule, targets, witnesses, missing):
        requirement = CONTRACTS[rule]
        for row in targets:
            by_g[row["g"]]["records"].append({
                "rule": rule, "status": "candidate",
                "evidence": evidence(row["text"], 0, len(row["text"])),
                "slots": {"witnesses": witnesses}, "missing": missing, "requirement": requirement,
            })

    for index, row in enumerate(rows):
        if index >= 2:
            earlier, boundary = rows[index - 2:index]
            hypothesis = bool(re.search(r"例如|假设", earlier["text"]) and re.search(r"\d", earlier["text"]))
            qualified = bool(re.search(r"示例|假设", boundary["text"]))
            actual = bool(re.search(r"因此|所以", row["text"]) and re.search(r"主要取决于|必须|只能", row["text"]))
            bridge = bool(re.search(r"如果|若|接近实际|适用于|核实条件", row["text"]))
            if hypothesis and qualified and actual and not bridge:
                link("hypothesis-transfer", [boundary, row],
                     [{"g": r["g"], "text": r["text"]} for r in (earlier, boundary, row)],
                     ["applicability_of_hypothetical_inputs"])

        if "→" in row["text"]:
            steps = row["text"].split("→")
            barrier = any(re.search(r"最慢|全部|最后|全量", step) and re.search(r"完成|结束|跑完", step)
                          and any(re.search(r"评分|评估|复核", later) for later in steps[n + 1:])
                          for n, step in enumerate(steps))
            streams = [r for r in rows[:index] if re.search(r"不等全部|不必等全部|边.+边", r["text"])]
            if barrier and streams:
                link("stream-barrier", [row, streams[-1]],
                     [{"g": r["g"], "text": r["text"]} for r in (streams[-1], row)],
                     ["scoring_start_vs_final_batch_finish"])

    if raw:
        for index in range(len(rows) - 2):
            group = rows[index:index + 3]
            if not all("start" in row and "end" in row for row in group):
                continue
            gaps = [raw[a["end"]:b["start"]] for a, b in zip(group, group[1:])]
            arrows = all(re.fullmatch(r"\s*↓\s*", gap) for gap in gaps)
            low, setup, high = (row["text"] for row in group)
            if (arrows and re.search(r"低依赖|低风险|简单", low) and "执行" in low
                    and re.search(TYPE_PATTERNS["resource"], setup)
                    and re.search(r"准备|就绪|可用", setup)
                    and re.search(r"高依赖|高风险|复杂", high) and "执行" in high):
                link("priority-prerequisite", group,
                     [{"g": r["g"], "text": r["text"]} for r in group],
                     ["priority_edges_distinguished_from_prerequisites"])
    for unit in units:
        if any(record["status"] == "candidate" for record in unit["records"]):
            unit["review_status"] = "candidates"
        unit["unexamined_contracts"] = sorted(set(CONTRACTS) - {r["rule"] for r in unit["records"]})
    queue = []
    for unit in units:
        for index, record in enumerate(unit["records"]):
            if record["status"] == "candidate":
                queue.append({"id": f'{unit["g"]}:{record["rule"]}:{index}', "g": unit["g"],
                              "rule": record["rule"], "evidence": record["evidence"]})
        queue.append({"id": f'{unit["g"]}:manual-remaining', "g": unit["g"],
                      "rule": "manual-remaining", "evidence": evidence(unit["text"], 0, len(unit["text"]))})
    return {"revision": REVISION, "units": units, "review_queue": queue, "automatic_pass": False}


def validate_adjudications(report, decisions):
    """Gate completeness and quoted evidence, not the truth of human judgments."""
    expected = {item["id"]: item for item in report["review_queue"]}
    submitted = {item["id"]: item for item in decisions}
    if len(submitted) != len(decisions) or set(expected) != set(submitted):
        raise ValueError("Every candidate and remaining unit needs an explicit adjudication")
    texts = {unit["g"]: unit["text"] for unit in report["units"]}
    for id_, decision in submitted.items():
        if decision.get("verdict") not in ("issue", "clear", "unassessed"):
            raise ValueError(f"Unknown adjudication verdict: {id_}")
        if not all(decision.get(key) for key in ("reason", "context_check", "evidence")):
            raise ValueError(f"Missing adjudication evidence or context: {id_}")
        ev = decision["evidence"]
        if (not isinstance(ev.get("start"), int) or not isinstance(ev.get("end"), int)
                or not 0 <= ev["start"] < ev["end"] <= len(texts[expected[id_]["g"]])
                or texts[expected[id_]["g"]][ev["start"]:ev["end"]] != ev.get("quote")):
            raise ValueError(f"Untraceable adjudication evidence: {id_}")
        if decision["verdict"] == "issue" and not all(decision.get(key) for key in (
                "missing_relation", "rewrite", "deduplication_key")):
            raise ValueError(f"Issue needs a relation, repair and deduction identity: {id_}")
    return {"full_review_ready": all(item["verdict"] != "unassessed" for item in decisions),
            "automatic_pass": False}
