"""Explicit semantic review across linguistic scales, independent of scoring."""
from __future__ import annotations

import hashlib
import html
import json
import base64
import gzip
import copy

REVISION = "five-level-context-v2"
REGISTER_INDICATORS = {"W3.3", "W3.4", "R3.3"}
LEVELS = {"word": "单词", "phrase": "词组", "sentence": "句子",
          "passage": "语段", "relationship": "层间关系"}
METHODS = {
    "word": "分词只提供候选；回到完整句子确定义项与实际作用，再查读者证据、语体及语用适切性和语段中的一致性。搭配成立不等于符合本处沟通场景。",
    "phrase": "识别中心语、成分与修饰范围；用括号展开、代换和最小补写比较读法，再确认整句功能。",
    "sentence": "还原完整表达，区分外层主干与嵌入命题，核对必要角色、时体、情态及分句关系。",
    "passage": "按局部待回答问题和表达功能划分，不按视觉换行划分；核对标题、句间关系及信息用途。",
    "relationship": "自下而上还原意思，自上而下约束读法；语境可以许可省略，但不能补造未表达的状态。",
}

# Indicators are separately judged criteria, not scoring weights.
OBJECTS = (
    ("W1", "word", "词义", "本处义项明确", "竞争义项可由上下文消歧"),
    ("W2", "word", "读者熟悉度", "熟悉依据对应目标读者及同一义项", "不熟悉表达在原文中得到充分解释"),
    ("W3", "word", "用词准确性", "动作、状态和对象用词准确", "用通常释义代换不改变本处原意",
     "语体符合本处文本类型与沟通场景，不引入不相称的正式宣告、宣传或口语色彩",
     "语用符合说话者角色、目标读者与表达目的，不额外暗示权威、承诺或确定性"),
    ("W4", "word", "名称与术语", "名称及别名有来源、不猜译", "同一对象叫法与术语义项保持一致或明确区分"),
    ("P1", "phrase", "搭配关系", "动作与对象、修饰语与中心语语义相容", "组合符合本处要表达的关系"),
    ("P2", "phrase", "中心语", "中心语及整体所指清楚", "省略的中心语可从上下文恢复"),
    ("P3", "phrase", "修饰范围", "时间、数量、条件和否定的附着范围清楚", "影响理解的竞争结构已被消除"),
    ("P4", "phrase", "内部并列", "并列项处于相同语义层级或明确分层", "共用中心语、时体及条件的范围清楚"),
    ("P5", "phrase", "词组整体含义", "组合意义可理解、不以各词熟悉替代整体检查", "特殊项目表达有熟悉依据或充分解释"),
    ("S1", "sentence", "句子主干", "核心谓词与实际断言明确", "外层断言与引用、修饰及宾语内部命题分清"),
    ("S2", "sentence", "必要成分", "动作、对象及必要结果完整", "省略角色可从实际上下文恢复而非凭空补写"),
    ("S3", "sentence", "状态与行动", "状态、计划、分类、条件和查证过程区分正确", "时体与情态绑定正确的谓词层级"),
    ("S4", "sentence", "并列与复句关系", "各分句层级及共享范围清楚", "因果、转折、条件及先后关系可恢复"),
    ("S5", "sentence", "否定、疑问与数量", "否定焦点和问题类型明确", "数量的集合、单位、分母与统计角色明确"),
    ("S6", "sentence", "理解负担", "不必反复重建主干或补必要关系", "不存在未消歧的实质竞争读法；不以句长判错"),
    ("D1", "passage", "局部问题与段落功能", "局部待回答问题和表达功能可确定", "内容实际履行该功能而非只说将如何回答"),
    ("D2", "passage", "标题与正文", "正文给出标题承诺的内容", "不以方法代替进展、以过程说明代替所需结果"),
    ("D3", "passage", "句间组织", "背景、依据、结论和例子的关系成立", "必要推理桥梁存在，结论不越过已有证据"),
    ("D4", "passage", "实体与指代链", "指示语、版本、数量集合和分配对象可恢复", "跨句对象、版本和范围一致"),
    ("D5", "passage", "时间与依赖", "已完成、进行中、待启动及未知分清", "前置条件、先后与并行关系不冲突"),
    ("D6", "passage", "信息价值", "句子提供局部所需的状态、行动或必要范围", "背景与重复内容具有实际用途，而非无信息增量"),
    ("D7", "passage", "内部一致性", "前后命题及数字角色不冲突", "结论强度符合本文依据，不代替现实业务核验"),
    ("R1", "relationship", "单词↔词组", "组合后的义项和角色判断正确", "搭配相容且整体解释需求已检查"),
    ("R2", "relationship", "单词↔句子", "区分外层主干用词与嵌入成分用词", "已、未、需、可等标记的作用域绑定正确"),
    ("R3", "relationship", "单词↔语段", "跨句名称、状态词和指示词同词同义、同名同物", "义项、统计角色或所指切换有说明",
     "用词的语体与语用符合所属语段的实际场景和任务，不能以词义清楚或搭配成立替代适切性核验"),
    ("R4", "relationship", "词组↔句子", "词组的谓语、宾语、定语等实际功能明确", "内部动作或状态未被误当整句断言，修饰不越界"),
    ("R5", "relationship", "词组↔语段", "事实陈述、类别列举、引用和要求的用途分清", "词组在该位置履行语段任务"),
    ("R6", "relationship", "句子↔语段", "句子命题回答局部问题或承担明确支持作用", "句间证据、对象、时间及信息增量一致"),
)
INDICATORS = {
    f"{key}.{index}": {"object_id": key, "level": level, "object": name, "criterion": criterion}
    for key, level, name, *criteria in OBJECTS
    for index, criterion in enumerate(criteria, 1)
}


LEGACY_REVISION = "four-level-context-v1"
LEGACY_OBJECTS = tuple(
    (key, level, name, *criteria[:2]) for key, level, name, *criteria in OBJECTS)


def contract(revision=REVISION):
    objects = {REVISION: OBJECTS, LEGACY_REVISION: LEGACY_OBJECTS}[revision]
    payload = json.dumps(objects, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return {"revision": revision, "catalog_sha256": hashlib.sha256(payload).hexdigest()}


def catalog_for(declared):
    revision = declared.get("revision")
    if revision not in (REVISION, LEGACY_REVISION) or any(
            declared.get(k) != v for k, v in contract(revision).items()):
        raise ValueError("Layered review: catalog revision or hash changed")
    return {key: value for key, value in INDICATORS.items()
            if revision == REVISION or key not in REGISTER_INDICATORS}


def upgrade_catalog(audit):
    """Keep known historical judgments; new criteria always start unassessed."""
    catalog_for(audit)
    result = copy.deepcopy(audit)
    saved = {c["id"]: c for c in result["checks"]}
    result.update(contract())
    result["checks"] = [saved.get(c["id"], c) for c in template()["checks"]]
    return result


def template():
    return {**contract(), "boundaries_confirmed": False, "passages": [],
            "checks": [{"id": key, "verdict": "unassessed", "reason": "",
                        "passage_ids": [], "evidence": [], "observation_refs": []}
                       for key in INDICATORS]}


def validate(audit, units, observations, *, required=False, complete=False, expected_contract=None):
    """Validate declared coverage and evidence, not the truth of semantic judgments."""
    def need(condition, message):
        if not condition:
            raise ValueError(f"Layered review: {message}")

    if audit is None:
        need(not required, "missing mandatory five-level and cross-level review")
        return 0
    catalog = catalog_for(audit)
    if expected_contract is not None:
        need(all(audit.get(k) == v for k, v in expected_contract.items()),
             "audit does not match the required catalog")
    passages = audit.get("passages")
    need(isinstance(passages, list), "passages must be a list")
    pids, sentences, covered = [], {}, []
    for passage in passages:
        pid = passage.get("id")
        need(isinstance(pid, str) and pid and pid not in pids, "duplicate or missing passage id")
        need(bool(passage.get("function", "").strip())
             and bool(passage.get("review_note", "").strip()), "passage needs function and review note")
        pids.append(pid)
        need(bool(passage.get("sentences")), "passage has no sentences or functional fragments")
        for sentence in passage["sentences"]:
            sid, gs = sentence.get("id"), sentence.get("unit_ids")
            need(isinstance(sid, str) and sid and sid not in sentences, "duplicate or missing sentence id")
            need(sentence.get("kind") in ("sentence", "heading", "table_row", "label",
                                         "fragment", "reference", "metadata", "format_marker"),
                 "identify complete sentences versus functional fragments")
            need(bool(sentence.get("boundary_reason", "").strip()), "sentence boundaries need confirmation")
            need(isinstance(gs, list) and gs and all(type(g) is int and g in units for g in gs),
                 "sentence points to missing source units")
            sentences[sid] = (pid, gs)
            covered.extend(gs)
    if audit.get("boundaries_confirmed"):
        need(covered == list(units), "sentence/passage partition must cover every source unit once in order")
    if complete:
        need(audit.get("boundaries_confirmed") is True, "full review needs confirmed sentence/passage boundaries")
    checks = audit.get("checks")
    need(isinstance(checks, list) and all(isinstance(item, dict) for item in checks), "checks must be a list")
    by_id = {item.get("id"): item for item in checks}
    need(len(by_id) == len(checks) and set(by_id) == set(catalog), "incomplete or duplicate indicator coverage")
    remaining, referenced = 0, set()
    for key, check in by_id.items():
        verdict = check.get("verdict")
        need(verdict in ("clear", "issue", "not_applicable", "unassessed"), f"{key}: unknown verdict")
        if verdict == "unassessed":
            remaining += 1
            need(not check.get("observation_refs"), f"{key}: unassessed cannot cite issues")
            continue
        need(audit.get("boundaries_confirmed") is True, f"{key}: confirm structure before judging")
        need(check.get("passage_ids") == pids, f"{key}: explicitly review the whole declared scope")
        need(bool(check.get("reason", "").strip()), f"{key}: specific semantic reason required")
        refs = check.get("observation_refs")
        need(isinstance(refs, list) and len(refs) == len(set(refs))
             and set(refs) <= set(observations), f"{key}: unknown or duplicate observation")
        need(bool(refs) == (verdict == "issue"), f"{key}: only issue must reference observations")
        referenced.update(refs)
        evidence = check.get("evidence")
        need(isinstance(evidence, list) and bool(evidence), f"{key}: original context evidence required")
        for location in evidence:
            sid, g = location.get("sentence_id"), location.get("g")
            need(sid in sentences and g in sentences[sid][1]
                 and location.get("passage_id") == sentences[sid][0],
                 f"{key}: evidence must belong to its complete sentence and passage")
            start, end = location.get("start"), location.get("end")
            need(type(start) is int and type(end) is int and 0 <= start < end <= len(units[g]["text"])
                 and units[g]["text"][start:end] == location.get("quote"),
                 f"{key}: evidence does not match source")
        for ref in refs:
            need(any(loc["g"] in {item["g"] for item in evidence}
                     for loc in observations[ref]["locations"]),
                 f"{key}: issue evidence must include the linked finding location")
    if complete:
        need(remaining == 0, "full review cannot contain unassessed indicators")
        need(referenced == set(observations), "some observations have no layered analysis")
    return remaining


def document(title, body):
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(title)}</title><style>'
            'body{margin:0;color:#242b33;background:#f6f7f9;font:15px/1.8 "Microsoft YaHei",sans-serif}'
            'main{max-width:1120px;margin:auto;padding:28px 22px 64px}h1{font-size:27px}h2{font-size:22px}'
            'h3{font-size:18px}a{color:#245b85}section{margin:30px 0}nav{display:flex;flex-wrap:wrap;gap:8px 20px}'
            '.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;background:white;font-size:14px}'
            'th,td{border:1px solid #d6dce2;padding:10px;text-align:left;vertical-align:top}'
            'th{background:#eaf0f5}p,td,li{overflow-wrap:anywhere}.issue{color:#9c2c24;font-weight:bold}'
            '.clear{color:#23623c}.note{color:#56616d}blockquote{margin:8px 0;padding-left:12px;border-left:3px solid #c1ccd6}'
            'summary{cursor:pointer}details{margin:8px 0}code{font-size:12px}'
            '.rubric-table{table-layout:fixed;min-width:760px}.rubric-table th:nth-child(1){width:11%}'
            '.rubric-table th:nth-child(2){width:23%}.rubric-table th:nth-child(3){width:66%}'
            '.rubric-table p{margin:5px 0}.rubric-table code{overflow-wrap:anywhere}'
            '@media(max-width:600px){main{padding:16px 12px}th,td{padding:7px}h1{font-size:23px}}'
            '@media print{body{background:white}main{max-width:none;padding:0}nav{display:none}tr{break-inside:avoid}}'
            '</style></head><body><main>' + body + '</main></body></html>')


def methodology_html():
    from .indicators import RUBRICS, rubric
    if set(RUBRICS) != set(INDICATORS):
        raise ValueError("Every indicator needs its own adjudication rubric")
    for key in INDICATORS:
        if not all(isinstance(value, str) and value.strip() for value in rubric(key).values()):
            raise ValueError(f"{key}: incomplete adjudication rubric")
    body = ('<h1>五层语言质量评估</h1>'
            '<p>单词、词组、句子、语段、层间关系是同一文本的五个分析尺度，不是五套独立计分。'
            '<strong>字词必须放回完整句子审核，句子必须放回语段功能审核。</strong></p>'
            '<p>本清单包含五层28个对象、59项指标。'
            '指标是语义判据，不是词频、句长或嵌套深度的自动判错阈值。</p>'
            '<p><strong>第三列逐项公开判题规则。59项均需人工逐实例语义裁决，'
            '目前没有能够自动裁定这些语义问题的完整代码。</strong>'
            '列出的伪表达式仅表示人工判题逻辑，不是已实现的程序；'
            '实际运行的代码校验另列于“代码门槛”。本表是规范，不是任何案例已完成核验的证明。</p><nav>')
    body += "".join(f'<a href="#{key}">{name}</a>' for key, name in LEVELS.items())
    body += '<a href="#code-gates">实际代码门槛与边界</a></nav>'
    for level, name in LEVELS.items():
        body += f'<section id="{level}"><h2>{name}</h2><p>{METHODS[level]}</p>'
        body += ('<div class="table-wrap"><table class="rubric-table"><thead><tr>'
                 '<th>评估对象</th><th>逐项核验指标</th>'
                 '<th>逐指标断言／Rubric／表达式与实现边界</th></tr></thead><tbody>')
        for key, item_level, obj, *criteria in OBJECTS:
            if item_level == level:
                for i, criterion in enumerate(criteria, 1):
                    indicator = f"{key}.{i}"
                    rules = rubric(indicator)
                    body += f'<tr id="indicator-{indicator}" data-indicator="{indicator}">'
                    if i == 1:
                        body += f'<td rowspan="{len(criteria)}">{html.escape(obj)}</td>'
                    body += f'<td><code>{indicator}</code><br>{html.escape(criterion)}</td>'
                    body += f'<td data-rubric="{indicator}" data-judgment-mode="human">'
                    for field, label in (
                            ("inspect", "核验对象与操作"), ("clear", "通过"),
                            ("issue", "不通过"), ("not_applicable", "不适用"),
                            ("unknown", "未完成")):
                        body += f'<p><strong>{label}：</strong>{html.escape(rules[field])}</p>'
                    body += ('<p><strong>人工判题伪表达式（不执行）：</strong><br><code>'
                             + html.escape(rules["expression"]) + '</code></p>'
                             '<p><strong>实际实现：</strong>人工语义裁决；'
                             '<a href="#code-gates">G1—G5</a>只验证清单、状态、证据与引用。')
                    if key == "P4":
                        body += '并列节点另受G6字段校验，但字段齐全不证明成员分析正确。'
                    if key == "W2":
                        body += '若该词进入terms清单，另有G8来源与解释条件校验；来源是否同义仍须人工确认。'
                    body += '</p></td></tr>'
        body += '</tbody></table></div></section>'
    body += ('<section id="code-gates"><h2>实际代码门槛与边界</h2>'
             '<p>以下是当前实现中的结构校验节选，不是上表语义谓词的自动实现。'
             '<code>plaineval.layered_review.validate</code>核对指标级记录；'
             '<code>plaineval.instance_review.validate</code>核对逐实例记录。'
             '理由非空、证据跨度正确，不代表理由成立；代码不能据此证明中心语、并列切分或语体判断正确。</p>'
             '<ol>'
             '<li><strong>G1 指标覆盖：</strong>'
             '<code>set(by_id) == set(catalog)</code>；逐实例要求'
             '<code>[c["id"] for c in checks] == indicator_ids(item, catalog)</code>。'
             '只能发现漏填或重复指标，不能发现未识别出的真实语言结构。</li>'
             '<li><strong>G2 状态与适用性：</strong>'
             '<code>verdict in ("unassessed", "clear", "issue", "not_applicable")</code>；'
             '已裁决实例要求<code>applicability == ("not_applicable" if verdict == "not_applicable" else "applicable")</code>。'
             '代码只检查状态一致，不自动决定适用性。</li>'
             '<li><strong>G3 原文与本处证据：</strong>'
             '<code>0 &lt;= start &lt; end &lt;= len(text) and text[start:end] == quote</code>；'
             '实例证据须属于本句，并覆盖该实例每个锚点。位置正确不代表分析正确。</li>'
             '<li><strong>G4 问题引用：</strong>'
             '<code>bool(refs) == (verdict == "issue")</code>；引用须存在、无重复，'
             '且问题位置与实例锚点重叠。多个指标可引用同一独立问题，不重复计问题点。</li>'
             '<li><strong>G5 完成门槛：</strong>'
             '<code>remaining == 0</code>且所有问题有分析引用，才通过记录完整性检查；'
             'full还受整体review状态校验。该门槛不是语义正确性证明，'
             '由句级释义批量生成的通过或不适用只能保留为草稿，不能冒充独立核验。</li>'
             '<li><strong>G6 并列字段：</strong>'
             '<code>len(analysis["members"]) &gt;= 2</code>，各成员须有原文位置、'
             '<code>predicate / arguments / function</code>，另填'
             '<code>shared_scope / connection / context_recovery</code>。'
             '检查的是字段存在；候选切分是否完整、共享是否成立仍是人工判断。</li>'
             '<li><strong>G7 对象发现与词边界：</strong>'
             '<code>covered == expected</code>要求本句字母数字字符恰好覆盖一次；'
             '清单改变会重开对应句段裁决。它不能证明切词正确，也不能证明所有词组、嵌入或竞争结构均已发现。</li>'
             '<li><strong>G8 词项条件校验：</strong>'
             '<code>review.validate_terms</code>要求义项、来源核对、接受的命中与解释审查，'
             '再调用<code>plaineval.grader.familiarity.classify_candidate</code>核对既有条件与词项裁决的一致性。'
             '仅对进入terms清单的词项生效；接受某次命中是否同义、解释是否充分，不由字面命中自动决定。</li>'
             '</ol><p>每项通过必须来自该对象、该指标的实质判断。'
             '不能把一句顺读释义复制到多项指标后，凭字段齐全宣称完成。'
             '如需补词才能读通，应记录候选结构、原文许可依据与排除其他读法的理由；不能先改写再放行。</p></section>'
             '<section><h2>语体与语用适切性</h2>'
             '<p>W3.3核对文本类型与沟通场景；W3.4核对说话者角色、目标读者及表达目的；'
             'R3.3把用词放回所属语段，独立复核其语体和语用。'
             '词义明确、动宾搭配成立、整句可以读懂，不代表这些指标通过；否定或条件作用域也不豁免检查。</p>'
             '<p>例如内部Review中的“宣布总分或胜率”，应核对正式宣告口吻是否符合评估分析和结果汇报的任务，'
             '并按实际目的考虑“公布”“报告”或“得出结论”。正式通告中的“宣布会议决定”则可能合适，'
             '不能把“宣布”设为禁词。引用中的措辞须区分原话与作者自己的语体。</p>'
             '<p>每项须说明本处场景、实际用词及匹配或不匹配的理由；不能用“更自然”或“全文已看”代替判据。'
             '同一选词缺口跨指标或重复出现仍只记一个独立问题。旧版56项记录不包含这三项，'
             '升级后新增项保持未核验，完成前不恢复正式评分。</p></section>'
             '<section><h2>审核与影响范围</h2><ol>'
             '<li>保留原文与位置；先确认完整句和语段边界。标题、表格行、标签和元数据另标类型，不冒充自然句。</li>'
             '<li>逐项记录通过、不通过、不适用或未完成；通过须有具体理由与原文证据，不适用须说明适用条件为何不存在。</li>'
             '<li>词和词组证据必须关联完整句与所属语段。层间六类关系单独审核，不能由各层通过反推层间通过。</li>'
             '<li>自下而上分析组合、嵌入、主干和命题；自上而下检查语境许可、局部问题和标题承诺。</li>'
             '<li>同一缺口跨层、跨指标只归入一个独立问题。触发位置、理解所需上下文与计分影响范围分别处理。</li>'
             '<li>指标目录不等于实际对象清单。逐句主动发现词组、嵌入、修饰和并列；'
             '每个词、词组、句段及层间端点分别保留出现位置，不合并重复实例。</li>'
             '<li>逐实例决定指标适用性，再给出本处裁决、理由和证据；不适用也须说明。'
             '并列须逐项展开动作、对象、语义功能、共享情态及条件、连接关系和语境补全依据。</li>'
             '<li>对象发现、适用性或任一实例指标未完成，保持未决，不得宣称全篇通过或发布正式分数。'
             '代码只生成未核验队列，不能由没有finding反推通过。</li>'
             '</ol><p>词性标签不是句法角色判决，零频不是错误，长句不是错误，合法省略不扣分。'
             '内部一致性仅依据已有文本及取得的材料，不冒充现实业务核验。</p>'
             '<p>结构校验能够拒绝漏项、无证据裁决和错误引用，但不能证明语义判断一定正确。'
             '新评估须完成本清单；历史冻结评估未重评前，不声称已覆盖新增检查。</p></section>'
             '<section><h2>逐实例闭环与并列反例</h2>'
             '<p>确认完整句段 → 逐句发现对象并确认分词边界 → 同步未核验队列 → '
             '逐对象、逐适用指标判断 → 用本处原文复核 → 关联去重问题 → 检查未决项。'
             '每个完整句另有搭配、中心语、修饰、并列和整体含义的发现记录；规则零命中也不能跳过。</p>'
             '<p>“你可以说不或离开”中两个动作虽不同，却可以共同表达允许的选择。'
             '不能把“不同动作不可并列”设成规则。'
             '“什么时候可以说‘通过’或对外比较”则须展开验收结论与比较／发布的具体用途和各自条件，'
             '不能只凭共享“可以”判表达清楚。</p>'
             '<p>结构校验只能保证已声明清单、位置和裁决的闭合，不能证明语义发现绝无遗漏；'
             '仍需逐句主动发现和有上下文的独立复核。发现遗漏后补入新实例并重新打开相关裁决，'
             '不以旧版通过结论自动放行。</p></section>'
             '<section><h2>示例：内部状态不等于整句状态</h2>'
             '<blockquote>当前进展：区分已执行、已生成评分材料和已验收。</blockquote>'
             '<p>“已执行”等是被区分的类别；外层主干是“区分三种类别”，不是项目状态断言。'
             '词组本身可以成立，但它与整句主干、与“当前进展”语段任务之间存在功能错位。'
             '若确是规则或目录说明，须结合实际语境另外判断，不能把“区分”设为禁词。</p></section>')
    return document("五层语言质量评估", body)


def occurrence_browser(side, occurrence, units, sentence_map):
    payload = {
        "units": {g: u["text"] for g, u in units.items()},
        "sentences": {sid: s["unit_ids"] for sid, s in sentence_map.items()},
        "discovery": occurrence["discovery"],
        "instances": [
            {**{k: item[k] for k in ("id", "level", "sentence_ids", "locations")},
             "analysis": item.get("analysis"),
             "checks": [[c["id"], c["verdict"], c["reason"], c["observation_refs"],
                         c["evidence"] if c["evidence"] != item["locations"] else None]
                        for c in item["checks"]]}
            for item in occurrence["instances"]]}
    encoded = base64.b64encode(gzip.compress(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))).decode("ascii")
    return (f'<div id="instances-{side}"><button type="button" class="load">查看全部实例记录</button>'
            '<div class="controls" hidden><label>层级 <select class="level">'
            '<option value="">全部</option>'
            + ''.join(f'<option value="{k}">{v}</option>' for k, v in LEVELS.items())
            + '</select></label> <label>结论 <select class="verdict"><option value="">全部</option>'
            '<option value="issue">不通过</option><option value="clear">通过</option>'
            '<option value="not_applicable">不适用</option></select></label> '
            '<label>实例／句子编号或原文 <input class="search" type="search"></label> '
            '<button type="button" class="previous">上一页</button> '
            '<button type="button" class="next">下一页</button><p class="count"></p></div>'
            '<div class="records"></div></div>'
            f'<script type="application/octet-stream" id="instance-data-{side}">{encoded}</script>'
            '<script>(()=>{'
            f'const root=document.getElementById("instances-{side}"), dataNode=document.getElementById("instance-data-{side}");'
            r'''
const names={clear:"通过",issue:"不通过",not_applicable:"不适用",unassessed:"未完成"};
const el=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n};
let data,rows=[],page=0;
const records=root.querySelector(".records"),count=root.querySelector(".count");
function render(){
 records.replaceChildren();const start=page*40;
 count.textContent=`匹配${rows.length}个实例；第${rows.length?page+1:0}／${Math.ceil(rows.length/40)}页，每页40个。`;
 for(const item of rows.slice(start,start+40)){
  const d=el("details");d.dataset.instance=item.id;
  d.append(el("summary",`${item.id}｜${item.locations.map(l=>l.quote).join(" ｜ ")}｜${item.checks.length}项`));
  d.addEventListener("toggle",()=>{
   if(!d.open||d.dataset.loaded)return;d.dataset.loaded="true";
   for(const sid of item.sentence_ids){
    d.append(el("p",`${sid}：${data.sentences[sid].map(g=>data.units[g]).join(" ｜ ")}`));
    const discovery=data.discovery.find(r=>r.sentence_id===sid);
    if(discovery){const f=el("details");f.append(el("summary","本句对象发现"));
     for(const [key,v] of Object.entries(discovery.searches))f.append(el("p",`${key}｜${v.status}：${v.reason}`));
     d.append(f);}
   }
   if(item.analysis){const a=item.analysis;
    for(const m of a.members||[])d.append(el("p",`${m.locations.map(l=>l.quote).join("、")}：谓词 ${m.predicate}；对象 ${m.arguments}；用途 ${m.function}`));
    for(const k of ["shared_scope","connection","context_recovery"])if(a[k])d.append(el("p",a[k]));
   }
   for(const [id,verdict,reason,refs,evidence] of item.checks){
    d.append(el("p",`${id} ${names[verdict]}：${reason}`));
    if(refs.length)d.append(el("p",`关联独立问题：${refs.join("、")}`));
    const spans=evidence||item.locations;
    d.append(el("p",`本处证据：${spans.map(l=>`g${l.g}[${l.start},${l.end}) ${l.quote}`).join(" ｜ ")}`));
   }
  });records.append(d);
 }
 root.querySelector(".previous").disabled=page===0;
 root.querySelector(".next").disabled=(page+1)*40>=rows.length;
}
function filter(){
 const level=root.querySelector(".level").value,verdict=root.querySelector(".verdict").value;
 const text=root.querySelector(".search").value.trim().toLowerCase();
 rows=data.instances.filter(i=>(!level||i.level===level)&&(!verdict||i.checks.some(c=>c[1]===verdict))&&
  (!text||[i.id,...i.sentence_ids,...i.locations.map(l=>l.quote)].join(" ").toLowerCase().includes(text)));
 page=0;render();
}
root.querySelector(".load").addEventListener("click",async event=>{
 const button=event.currentTarget;button.disabled=true;button.textContent="正在载入记录";
 try{
  const bytes=Uint8Array.from(atob(dataNode.textContent.trim()),c=>c.charCodeAt(0));
  const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
  data=JSON.parse(await new Response(stream).text());dataNode.remove();
  root.querySelector(".controls").hidden=false;button.remove();
  root.querySelectorAll("select").forEach(n=>n.addEventListener("change",filter));
  root.querySelector(".search").addEventListener("input",filter);
  root.querySelector(".previous").addEventListener("click",()=>{page--;render()});
  root.querySelector(".next").addEventListener("click",()=>{page++;render()});
  filter();
 }catch(error){button.disabled=false;button.textContent="载入失败，点击重试";count.textContent=error.message}
});
})();</script>''')


def audit_html(case_id, prepared, audits, findings, occurrences=None):
    esc = html.escape
    body = (f'<h1>{esc(case_id)}｜五部分逐项核验</h1>'
            '<p>范围：A（Concordia）与B（Cowork）的中文回答及已取得的中文交付内容。'
            '各侧按记录所绑定版本核验，层间关系另行检查；同一问题在多个指标中出现不重复计分。</p>'
            '<p>指标级记录不能证明每个实际结构均已核验。'
            + ('实际实例及本处裁决可按层级、句子和结论查阅。' if occurrences else '')
            + '同一独立问题跨指标或重复出现仍只记一个问题点。</p><nav>')
    body += "".join(f'<a href="#side-{side}">候选{side}</a>' for side in audits) + '</nav>'
    names = {"clear": "通过", "issue": "不通过", "not_applicable": "不适用", "unassessed": "未完成"}
    for side, audit in audits.items():
        units = {u["g"]: u for u in prepared["versions"][side]["units"]}
        sentence_map = {s["id"]: s for p in audit["passages"] for s in p["sentences"]}
        catalog = catalog_for(audit)
        body += (f'<section id="side-{side}"><h2>候选{side}</h2>'
                 f'<p>指标版本：{esc(audit["revision"])}，共{len(catalog)}项／侧。</p>')
        if occurrences:
            from .instance import summary
            occurrence = occurrences[side]
            stats = summary(occurrence)
            complete = not (stats["unassessed_indicators"] or stats["unassessed_discovery"])
            body += (f'<h3>逐实例状态：{"已完成" if complete else "未完成"}</h3>'
                     f'<p>已登记{stats["instances"]}个实例、{stats["indicators"]}项实例指标；'
                     f'{stats["unassessed_indicators"]}项指标尚未核验，'
                     f'{stats["unassessed_discovery"]}项逐句对象发现尚未闭合。'
                     '登记不是通过，未决项不使用其他位置的正例代填。</p>')
            body += occurrence_browser(side, occurrence, units, sentence_map)
        body += f'<details><summary>实际用户请求</summary><p>{esc(prepared["versions"][side]["query"])}</p></details>'
        counts = {key: sum(c["verdict"] == key for c in audit["checks"]) for key in names}
        body += '<h3>指标级记录（不代表全篇逐实例完成）</h3><p>' + '；'.join(f'{names[k]} {v}项' for k, v in counts.items()) + '。</p>'
        body += '<div class="table-wrap"><table><thead><tr><th>核验范围</th><th>通过</th><th>不通过</th><th>不适用／未完成</th></tr></thead><tbody>'
        for level, name in LEVELS.items():
            selected = [c for c in audit["checks"] if INDICATORS[c["id"]]["level"] == level]
            body += (f'<tr><td>{name}</td>'
                     f'<td>{sum(c["verdict"] == "clear" for c in selected)}</td>'
                     f'<td>{sum(c["verdict"] == "issue" for c in selected)}</td>'
                     f'<td>{sum(c["verdict"] in ("not_applicable", "unassessed") for c in selected)}</td></tr>')
        body += '</tbody></table></div>'
        body += '<h3>独立问题</h3><ol>'
        for i, finding in enumerate(findings[side], 1):
            body += (f'<li id="{side}-finding-{i}"><strong>{esc(finding["title"])}</strong>：'
                     f'{esc(finding["reason"])}<br>建议：{esc(finding["rewrite"])}</li>')
        body += '</ol>'
        by_id = {c["id"]: c for c in audit["checks"]}
        for level, name in LEVELS.items():
            body += f'<h3>{name}</h3><div class="table-wrap"><table><thead><tr><th>对象／指标</th><th>结论与依据</th></tr></thead><tbody>'
            for key, indicator in catalog.items():
                if indicator["level"] != level:
                    continue
                check = by_id[key]
                body += (f'<tr data-indicator="{key}" data-side="{side}"><td><code>{key}</code> {esc(indicator["object"])}<br>'
                         f'{esc(indicator["criterion"])}</td><td><span class="{check["verdict"]}">'
                         f'{names[check["verdict"]]}</span>：{esc(check["reason"])}')
                for loc in check["evidence"]:
                    sentence = sentence_map[loc["sentence_id"]]
                    text = " ｜ ".join(units[g]["text"] for g in sentence["unit_ids"])
                    body += (f'<details><summary>原文：{esc(loc["quote"])}</summary><p>'
                             f'{esc(loc["passage_id"])} / {esc(loc["sentence_id"])}：{esc(text)}</p></details>')
                body += '</td></tr>'
            body += '</tbody></table></div>'
        body += '<h3>全篇语段核验范围</h3>'
        for passage in audit["passages"]:
            body += (f'<details><summary>{esc(passage["id"])}｜{esc(passage["function"])}</summary>'
                     f'<p>{esc(passage["review_note"])}</p>')
            for sentence in passage["sentences"]:
                text = " ｜ ".join(units[g]["text"] for g in sentence["unit_ids"])
                body += f'<p><code>{esc(sentence["id"])}</code> [{esc(sentence["kind"])}] {esc(text)}</p>'
            body += '</details>'
        body += '</section>'
    return document(case_id + "｜五部分逐项核验", body)
