"""Finite cohesion candidates with explicit structures, not grammar verdicts."""
import re

from .discourse import analyze_document as discourse_document

REVISION = "2026-12-01-cohesion-v1"
BOUNDARY = r"，,；;。！？"
PART = rf"[^{BOUNDARY}]"
MATERIAL = r"材料|资料|结果|样本|记录|证据"
TOPIC = r"口径|规则|方案|标准|范围|方法"


def _span(text, start, end):
    return {"start": start, "end": end, "quote": text[start:end]}


def analyze_row(text, *, query="", heading="", entity_aliases=None):
    findings, structures = [], []

    def add(rule, match, requirement, slots):
        ev = _span(text, *match.span())
        structures.append({"rule": rule, "evidence": ev, "analysis": slots})
        findings.append({
            "revision": REVISION, "rule": rule, "evidence": ev,
            "scope_evidence": _span(text, 0, len(text)),
                        "observed_slots": slots, "scope_slots": {"query": query, "heading": heading},
            "missing": [requirement], "requirement": requirement,
            "result": "candidate_requires_context_adjudication", "automatic_error": False,
        })

    def captures(match):
        return {key: _span(text, *match.span(key)) for key in match.groupdict()
                if match.group(key) is not None}

    for match in re.finditer(
            rf"把(?P<object>{PART}{{0,16}}?(?:范围|安排|计划|方案))"
            r"(?:视为|当作)(?:已经|已)?一致", text):
        add("agreement-participants-unbound", match,
            "区分多个范围相同与多人对范围达成共识；明确一致的参与方及议题，不凭空把方向当比较项。",
            {**captures(match), "alternatives": ["多个范围相同", "多人对同一范围达成共识"]})

    for match in re.finditer(
            rf"(?P<existential>(?:已经|已)有(?:{MATERIAL}))"
            rf"、(?P<topic>{TOPIC})(?P<state>(?:仍|尚)?(?:待|需)(?:确认|讨论|验证|核对))", text):
        add("parallel-information-packaging", match,
            "检查同层摘要是否混用存现表达与主谓状态句，必要时统一主题—述题组织；不同词序不是通用语法禁令。",
            {**captures(match), "left_structure": "副词已＋谓词有＋对象",
             "right_structure": "主题／主语＋待确认类述语", "universal_word_order_ban": False})

    for match in re.finditer(
            rf"(?P<long>(?:长期|远期){PART}{{1,18}}?(?:一致|统一))"
            rf"[，,]但(?P<middle>{PART}{{1,25}}?(?:未验证|未确定|未校准))"
            rf"[，,](?P<short>(?:短期|近期){PART}{{1,20}}?(?:冲突|分歧|未统一))", text):
        add("interrupted-contrast-axis", match,
            "说明目标共识、方法有效性、执行冲突各是什么关系；不能只凭两两关键词相对就当作三项同层并列。",
            {**captures(match), "possible_time_pair": ["long", "short"],
             "intervening_dimension": "middle", "relation_status": "requires_context"})

    for match in re.finditer(
            r"(?P<first>(?:暂停|停止|恢复)(?:安排|要求|计划))"
            r"(?P<link>与|及|和)(?P<count>\d+\s*(?:条|项))"
            r"(?P<second>(?:收尾|复测|回归|验收)(?:要求|计划|安排))", text):
        add("compressed-event-nominal-coordination", match,
            "展开两项要求的事件和对象；数量需绑定用例等中心语，不把数量短语误称形容词，也不把所有动词修饰名词判错。",
            {**captures(match), "nominal_heads": ["安排／要求／计划", "要求／计划／安排"],
             "missing_bindings": ["暂停或恢复什么", "数量修饰什么", "收尾或复测什么"]})

    for match in re.finditer(
            rf"(?P<topic>[A-Za-z][A-Za-z0-9_ -]{{0,20}})\s*(?:的)?问题"
            rf"已有[“「](?P<claim>{PART}{{1,20}}?)[”」]的报告", text):
        add("source-claim-nominal-compression", match,
            "区分问题、报告者、报告行为和所述修复事件；问题已有报告的形式可以成立，但需核对引述及省略是否让来源链难懂。",
            {**captures(match), "possible_roles": ["问题对象", "报告者", "报告内容"],
             "source_actor": None})

    for match in re.finditer(
            r"没有(?P<event>(?:复测|复跑|回归)(?:验收|验证|评审))"
            r"(?P<head>证据|记录|结果)", text):
        event = match.group("event")
        add("event-modifier-attachment-competition", match,
            "区分没有＋事件的证据与没有实施事件＋对象两种切分；仅在当前语境存在竞争性理解时补的或展开，不统一给所有定语加的。",
            {**captures(match),
             "readings": [f"没有〔{event}的{match.group('head')}〕",
                          f"没有〔{event[:2]}〕〔{event[2:]}{match.group('head')}〕"],
             "de_insertion_always_required": False})

    for match in re.finditer(
            rf"可以(?:决定)?(?:建设|制定|推进|启动|完善){PART}{{0,18}}?"
            rf"[，,](?:不能|不宜)(?:现在|立即|直接){PART}{{0,8}}?(?:宣称|宣布|用于){PART}{{1,25}}", text):
        add("implicit-permission-readiness-contrast", match,
            "区分允许开始建设与尚未达到使用条件，核对是否需显式转折；中文意合允许不写连接词，不由逗号直接判错。",
            {"relation": "许可与当前成熟度的转折／让步", "explicit_link": None})

    for match in re.finditer(
            rf"风险是(?P<risk>{PART}{{1,18}}?)[；;]"
            rf"(?P<action>不(?:必|需要)因此(?:停止|暂停){PART}{{1,20}})", text):
        add("risk-action-scope-bridge", match,
            "说明延误哪项交付、为何不影响其他执行；分号和因此不能独自交代转折与作用范围。",
            {**captures(match), "relation": "结果交付风险与可继续执行范围"})

    for match in re.finditer(
            rf"不能(?:继续|再)把(?P<mentioned>{PART}{{1,35}}?)"
            rf"(?:直接)?(?:认定为|当作|视为)(?P<excluded>{PART}{{1,35}})", text):
        add("continued-exclusion-information-purpose", match,
            "核对被排除的旧阻塞信息现在支持什么状态或行动；有相关历史背景不等于已说明引用用途。",
            {**captures(match), "information_purpose": "requires_context"})

    pair = re.search(r"(?P<pair>[A-Za-z][A-Za-z0-9_]*\s*[／/]\s*[A-Za-z][A-Za-z0-9_]*)", text)
    if pair:
        for match in re.finditer(
                rf"[：:](?P<intervening>{PART}{{1,25}}、{PART}{{1,25}})"
                r"[；;](?P<pointer>分别)(?:确认|核对|检查)", text):
            if pair.end() > match.start():
                continue
            add("distributive-antecedent-competition", match,
                "核对分别实际分配给哪组对象；远处双对象与邻近字段清单竞争时重述对象，不按距离阈值或出现分别就扣分。",
                {**captures(match), "earlier_pair": _span(text, *pair.span("pair")),
                 "competing_set": "intervening", "automatic_antecedent_choice": None})

    for match in re.finditer(r"(?:作出?|做出?)(?P<modifier>有条件(?:推进|开展|执行))的决定", text):
        add("decision-shell-collocation", match,
            "名词化决定包装语法可成立；按实际读者校准检查是否应直接说继续做什么及限制条件，不按定语长度或罕见度自动判错。",
            {**captures(match), "nominal_head": "决定", "modifier_structure": "状中动词短语"})

    for alias, calibration in (entity_aliases or {}).items():
        if not alias or not calibration.get("canonical") or not calibration.get("source"):
            raise ValueError("Entity spelling candidates require a canonical form and verified source")
        if alias == calibration["canonical"]:
            continue
        for match in re.finditer(re.escape(alias), text):
            add("calibrated-entity-surface", match,
                "只按有来源的项目称呼校准检查实体表面形式；不猜姓名别称，原始引用不擅改。",
                {"observed": match.group(), **calibration})
    return {"structures": structures, "candidates": findings}


def analyze_document(rows, *, query="", raw="", entity_aliases=None):
    base = discourse_document(rows, query=query, raw=raw)
    return [{
        "g": row["g"], "text": row["text"], "heading": row["heading"],
        **analyze_row(row["text"], query=query, heading=row["heading"], entity_aliases=entity_aliases),
    } for row in base]
