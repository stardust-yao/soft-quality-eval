"""Deterministic structural assertions over a whole document.

Every rule here is a code-based check: it compares surface form, character
classes, label types or number/unit pairing. None of them asks a model and
none of them claims a semantic verdict. A hit means "this structure is
provably inconsistent"; it never means "this sentence is wrong".
"""
import re

from ..case import syntax

REVISION = "2026-12-08-structure-validated-v3"

# ---- Form tables. Extend from HSK / 现代汉语语料库, never from one corpus alone.
NEGATION = ("不", "没", "未", "非", "无", "缺少", "缺乏", "尚无", "尚未")
ADJ_TAIL = ("不足", "明确", "清楚", "充分", "完整", "一致", "清晰", "具体",
            "过高", "过低", "有限", "过重", "准确", "统一", "稳定", "欠缺")
VERB_TAIL = ("量化", "缺口", "遗漏", "缺失", "确认", "核实", "验证")
VERB_SUFFIX = ("化", "性", "度")
DEICTIC = ("该", "此", "其", "上述", "前述", "这项", "这个", "本轮", "本次", "这里", "那里")
CLAUSE_CONNECTIVE = ("若", "如果", "假如", "一旦", "除非", "只要", "即使")
UNIT_SUFFIX = ("个", "项", "条", "份", "次", "处", "版", "轮", "天", "小时", "分钟",
               "月", "日", "年", "%", "％", "倍", "字", "页", "人", "类")

BOLD = re.compile(r"\*\*([^*\n]{1,60})\*\*")
ENUM = re.compile(r"[^，。；：、\n]{2,14}(?:、[^，。；：、\n]{2,14})+")
URL = re.compile(r"<?https?://[^\s>)]+>?")
TIME = re.compile(r"\d{1,2}:\d{2}(?::\d{2})?")
DATE = re.compile(
    r"\d{1,4}\s*年\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?"
    r"|\d{1,2}\s*月\s*\d{1,2}\s*日"
    r"|\d{4}[-/.]\d{1,2}[-/.]\d{1,2}"
    r"|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
    r"|\d{4}年\d{1,2}月")
VERSION = re.compile(r"\d+(?:\.\d+){1,3}(?:-\d+)?")
IDENTIFIER = re.compile(
    r"[A-Za-z]+-?\d+[A-Za-z0-9-]*|[A-Za-z]+/\d+"
    r"|(?:Citation|Source|Ref|Table|Figure|Step|第)\\s*\\d+"
    r"|\\d+[-_]\\d+[-_]\\d+")
NUMBER = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)(?![\d.])")
SENTENCE_END = re.compile(r"[。！？]")

# Numbers that legitimately stand alone as a count of something named inline.
COUNT_VERB = re.compile(r"(?:为|是|共|计|达到?|已登记|共有|约)\s*$")
COUNT_FOLLOW = re.compile(
    r"^\s*(?:个|项|条|份|次|处|人|类|倍|字|页|%|％|小时|分钟|秒|天|周|月|年|"
    r"元|万|亿|米|千米|公斤|克|度|版|轮|行|列|张|台|套)")


def mask_non_prose(text):
    """Blank out spans where digits are not quantities: URLs, times, dates, versions, ids."""
    chars = list(text)
    for pattern in (URL, TIME, DATE, VERSION, IDENTIFIER):
        for match in pattern.finditer(text):
            for i in range(match.start(), match.end()):
                chars[i] = "\u3000"
    return "".join(chars)


def _sentence_at(text, position):
    start = 0
    for match in SENTENCE_END.finditer(text, 0, position):
        start = match.end()
    end = len(text)
    for match in SENTENCE_END.finditer(text, position):
        end = match.end()
        break
    return text[start:end]



def tail_form(text):
    """Classify what a label or list item ends in: ADJ / V / N."""
    text = text.strip()
    for suffix in ADJ_TAIL:
        if text.endswith(suffix):
            return "ADJ"
    for suffix in VERB_TAIL:
        if text.endswith(suffix):
            return "V"
    if len(text) >= 2 and text.endswith(VERB_SUFFIX):
        return "V"
    return "N"


def _span(text, start, end):
    return {"start": start, "end": end, "quote": text[start:end]}


def _finding(rule, evidence, requirement, observed):
    return {
        "revision": REVISION, "rule": rule, "evidence": evidence,
        "observed": observed, "requirement": requirement,
        "result": "candidate_requires_context_adjudication", "automatic_error": False,
    }


def label_groups(rows):
    """Group bold labels per heading section — a section is one coordination scope."""
    sections, current = [], None
    for row in rows:
        text = row["text"]
        if row.get("kind") == "heading":
            current = {"heading": text, "labels": [], "status": "has_labels", "unbalanced": False}
            sections.append(current)
            continue
        if current is None:
            current = {"heading": "", "labels": [], "status": "has_labels", "unbalanced": False}
            sections.append(current)
        if text.count("**") % 2 == 1:
            current["unbalanced"] = True
        for match in BOLD.finditer(text):
            label = match.group(1).strip().rstrip("：:").strip()
            if not label or label.startswith("http"):
                continue
            label = label.replace("**", "").strip()
            if not label:
                continue
            current["labels"].append({"text": label, "g": row["g"],
                                      "start": match.start(1), "end": match.start(1) + len(match.group(1)),
                                      "broken_bold": row["text"].count("**") % 2 == 1})
    for section in sections:
        # 段落内任一行 ** 计数为奇数 → 整段加粗边界不可信，不参与并列/列表判定
        if section.get("unbalanced"):
            section["status"] = "broken_markup"
        else:
            section["status"] = "has_labels" if len(section["labels"]) >= 2 else "no_labels"
    return sections


def _sentence_scope(labels):
    """Bold content that reads as a clause is a sentence, not a list label."""
    result = []
    for lb in labels:
        text = lb["text"]
        if SENTENCE_END.search(text):
            result.append(lb)
            continue
        if any(text.startswith(c) for c in CLAUSE_CONNECTIVE):
            result.append(lb)
            continue
        # 含逗号已经是分句串；标签不会用逗号
        if "，" in text or "," in text:
            result.append(lb)
            continue
        # 「X，不是Y」「X而非Y」是判断句
        if any(k in text for k in ("不是", "而非", "而不是", "并非", "但不")):
            result.append(lb)
            continue
        # 超过 20 字的加粗基本是整句
        if len(text) > 20:
            result.append(lb)
            continue
        # 含数字判述（"X 为 0"）或系词判述的加粗不是标签
        if re.search(r"(?:为|是|达|共有|约)\s*\d", text):
            result.append(lb)
            continue
        if re.search(r"(?:为|是|属于|称为|包括)(?![\u4e00-\u9fff]{0,2}的)", text):
            result.append(lb)
    return result


COARSE = {"n": "N", "nt": "N", "nd": "N", "nh": "N", "ni": "N", "nl": "N",
          "ns": "N", "nz": "N", "ng": "N", "nw": "N",
          "v": "V", "vn": "V", "vd": "V", "vi": "V", "vm": "V", "vp": "V",
          "a": "A", "ad": "A", "an": "A", "ag": "A",
          "m": "NUM", "q": "NUM", "mq": "NUM",
          "d": "ADV", "r": "PRON", "p": "PREP", "c": "CONJ", "u": "PART",
          "wp": "PUNCT", "ws": "PUNCT"}


def _coarse_shape(pos):
    return [COARSE.get(tag, "OTHER") for tag in pos if COARSE.get(tag) not in ("PUNCT", "PART")]


def _label_pos_shape(label):
    """Coarse POS shape of one label, using LTP when the model is available."""
    trees = syntax.parse([label])
    if trees:
        return _coarse_shape(trees[0]["pos"])
    return []


def rule_label_parallel_form(rows):
    """Coordination members in one section must share one POS shape.

    With LTP the comparison uses real POS tags; without it, the tail form table.
    """
    findings = []
    sections = label_groups(rows)
    usable = syntax.available()
    for section in sections:
        if section.get("status") == "broken_markup":
            continue
        labels = [lb for lb in section["labels"] if not _sentence_scope([lb])]
        if len(labels) < 2:
            continue
        if usable:
            shapes = [(lb, _label_pos_shape(lb["text"])) for lb in labels]
            shapes = [(lb, shape) for lb, shape in shapes if shape]
            if len(shapes) < 2:
                continue
            keys = [shape[-1] for _, shape in shapes]
            observed_forms = list(keys)
        else:
            shapes = [(lb, tail_form(lb["text"])) for lb in labels]
            observed_forms = [form for _, form in shapes]
            keys = observed_forms
        distinct = set(keys)
        if len(distinct) <= 1:
            continue
        majority = max(distinct, key=lambda k: sum(1 for x in keys if x == k))
        minority = [(lb, key) for (lb, _), key in zip(shapes, keys) if key != majority]
        findings.append(_finding(
            "coordination-parallel-form",
            {"heading": section["heading"],
             "members": [{"text": lb["text"], "g": lb["g"], "stem": lb["start"]} for lb, _ in shapes]},
            "同一列表里的并列项应共享同一种词性结构；混合名词短语、动词短语和形容词短语会让读者难以把它们读成同一层级。",
            {"mode": "syntax" if usable else "form",
             "forms": observed_forms, "majority": majority,
             "minority": [{"text": lb["text"], "form": key} for lb, key in minority]}))
    return findings


def rule_list_item_type_mixed(rows):
    """A section mixing labels and full sentences is inconsistent item typing."""
    findings = []
    for section in label_groups(rows):
        if section.get("status") == "broken_markup":
            continue
        labels = section["labels"]
        if len(labels) < 2:
            continue
        sentences = _sentence_scope(labels)
        proper = [lb for lb in labels if lb not in sentences]
        if not sentences or not proper:
            continue
        findings.append(_finding(
            "list-item-type-mixed",
            {"heading": section["heading"],
             "members": [{"text": lb["text"], "g": lb["g"], "stem": lb["start"],
                          "type": "sentence" if lb in sentences else "label"} for lb in labels]},
            "同一列表的条目应属于同一类型；把整句放进只列短语的列表会破坏可扫读性。",
            {"sentence_items": [lb["text"] for lb in sentences],
             "label_items": [lb["text"] for lb in proper]}))
    return findings


def rule_enum_parallel_form(rows):
    """顿号 enumerations: judge by COO arcs, not by tail-form guessing.

    A legal enumeration puts every member in one COO group under a shared head.
    When the parser cannot group them at all, report the spots where the syntax
    proves a mismatch and stay silent otherwise — never guess from characters.
    """
    findings = []
    if not syntax.available():
        return findings
    for row in rows:
        text = row["text"]
        for match in ENUM.finditer(text):
            passage = match.group(0)
            parts = [part.strip() for part in passage.split("、") if part.strip()]
            if len(parts) < 3:
                continue
            tree = syntax.parse([passage])[0]
            head_pos = [pos for word, pos in zip(tree["words"], tree["pos"]) if pos != "wp"]
            if not head_pos:
                continue
            groups = syntax.coordination_members(tree)
            covered = {index for _, members in groups for index in members}
            heads = {head for head, _ in groups}
            # 所有非标点词都在同一 COO 组里 = 语法上完全平行
            lexical = [i for i, pos in enumerate(tree["pos"], 1) if pos != "wp"]
            if heads and lexical and all(i in covered or i in heads for i in lexical):
                continue
            # 存在多个并列组且各自平行（如 "A、B和C、D"）也视为合法
            if len(groups) >= 2 and all(len(members) >= 2 for _, members in groups):
                continue
            findings.append(_finding(
                "enum-parallel-form",
                _span(text, *match.span()),
                "顿号并列的各项应在句法上处于同一层级；无法形成同一并列组说明有成分越级混入。",
                {"mode": "coo", "parts": parts,
                 "words": tree["words"], "pos": tree["pos"], "label": tree["label"],
                 "coo_groups": [[tree["words"][h - 1], [tree["words"][i - 1] for i in m]]
                                for h, m in groups]}))
    return findings


STRONG_DEICTIC = ("该", "此", "其", "上述", "前述", "该批", "该项")


def rule_section_deictic_unbound(rows):
    """A strong deictic (该/此/其/上述) needs a referent anywhere before it in the document."""
    findings = []
    seen_before = ""
    for row in rows:
        text = row["text"]
        if row.get("kind") == "heading":
            seen_before += text
            continue
        for deictic in STRONG_DEICTIC:
            start = text.find(deictic)
            while start >= 0:
                preceding = seen_before + text[:start]
                # 前面须有至少一个具名实体（2 字以上连续中文或英文标识符）
                if not re.search(r"[\u4e00-\u9fff]{2,}|[A-Za-z][A-Za-z0-9_.-]{2,}", preceding):
                    findings.append(_finding(
                        "deictic-unbound",
                        _span(text, start, start + len(deictic)),
                        "强指示词应指向文中已出现的具体对象；全文首次出现前就使用“该/此/其”会让指向悬空。",
                        {"deictic": deictic, "prefix": preceding[-20:]}))
                    break
                start = text.find(deictic, start + 1)
        seen_before += text
    return findings


def rule_number_without_role(rows):
    """Standalone quantities need a unit; digits in URLs, times, versions and ids do not."""
    findings = []
    for row in rows:
        text = mask_non_prose(row["text"])
        original = row["text"]
        for match in NUMBER.finditer(text):
            number = match.group(1)
            before = text[:match.start()]
            after = text[match.end():]
            if COUNT_VERB.search(before) or COUNT_FOLLOW.match(after):
                continue
            sentence = _sentence_at(text, match.start())
            if re.search(r"(?:共|计|合计|总计|为|是)\s*\u3000*\d", sentence):
                continue
            findings.append(_finding(
                "number-without-unit",
                _span(original, *match.span()),
                "数字应带单位，或在同一句说明它统计的对象，否则读者无法判断数量角色。",
                {"number": number, "context": sentence.strip()[:80]}))
    return findings


def rule_heading_without_body(rows):
    """A heading with no content before the next heading promises something it never delivers."""
    findings = []
    headings = [i for i, r in enumerate(rows) if r.get("kind") == "heading"]
    for position, index in enumerate(headings):
        # 文档主标题（第一个 heading）后直接跟章节标题是正常结构，不判空段
        if position == 0:
            continue
        row = rows[index]
        next_index = headings[position + 1] if position + 1 < len(headings) else len(rows)
        if any(r["text"].strip() for r in rows[index + 1:next_index]
               if r.get("kind") != "heading"):
            continue
        nxt = rows[next_index] if next_index < len(rows) else None
        if nxt is None:
            continue
        findings.append(_finding(
            "heading-without-body",
            _span(row["text"], 0, len(row["text"])),
            "标题后应给出它承诺的内容；只有标题没有正文的段落不提供信息。",
            {"heading": row["text"], "next": nxt["text"][:40]}))
    return findings


def rule_clause_missing_predicate(rows):
    """A full sentence needs a predicate; with LTP that means a verbal HED."""
    findings = []
    usable = syntax.available()
    for row in rows:
        text = row["text"].strip()
        if row.get("kind") == "heading" or len(text) < 8:
            continue
        if text.startswith("[") or (text.startswith("**") and text.endswith("**")):
            continue
        if not SENTENCE_END.search(text):
            continue
        body = LABEL_PREFIX.sub("", text)
        if not body.strip():
            continue
        if usable:
            trees = syntax.parse([body])
            if trees and (syntax.has_verbal_head(trees[0]) or syntax.any_verbal(trees[0])):
                continue
            if not trees:
                pass
            else:
                findings.append(_finding(
                    "clause-missing-predicate",
                    _span(row["text"], 0, len(row["text"])),
                    "完整句应含谓语；句法树里没有动词或形容词性核心时，读者无法判断发生什么。",
                    {"mode": "syntax", "pos": trees[0]["pos"], "text": body[:70]}))
                continue
        if PREDICATE_MARK.search(body):
            continue
        if re.search(r"(?:是否|能否|可否|要不要|有没有)", body):
            continue
        if body.count("、") >= 2 and not re.search(r"[，。；]", body.rstrip("。！？")):
            continue
        findings.append(_finding(
            "clause-missing-predicate",
            _span(row["text"], 0, len(row["text"])),
            "完整句应含可识别的谓语；只有名词性成分的句子读者无法判断发生什么。",
            {"mode": "form", "text": body[:80]}))
    return findings


def rule_negation_scope_vague(rows):
    """A negation with no recoverable focus is unscopable."""
    findings = []
    for row in rows:
        text = row["text"]
        for marker in ("不", "未", "没", "非"):
            for match in re.finditer(re.escape(marker), text):
                following = text[match.end():match.end() + 3]
                if not following.strip():
                    continue
                if re.match(r"(?:是|能|可|会|足|代表|视为|据|支持|属于|存在|明确|清楚|充分|同|一致|完整|准确)", following):
                    continue
                if re.match(r"[\u4e00-\u9fff]", following):
                    continue
                findings.append(_finding(
                    "negation-scope-vague",
                    _span(text, *match.span()),
                    "否定应紧跟被否定的焦点；悬空否定会让读者不知道否定的是什么。",
                    {"marker": marker, "after": following}))
    return findings


NOMINAL_BEFORE = re.compile(r"(?:的|测试|工作|任务|项目|用例|缺陷|结果|报告|草稿)$")


def _is_state_marker(clause, marker):
    """A time marker counts only where it is adverbial, not part of a nominal like 「测试完成」."""
    start = 0
    while True:
        position = clause.find(marker, start)
        if position < 0:
            return False
        before = clause[:position]
        after = clause[position + len(marker):]
        # 「已…」「尚未…」「没有…」开头的副词性用法一律算
        if marker in ("已经", "已", "尚未", "未", "没有", "正在", "计划", "将", "待"):
            return True
        # 「完成」要排除名词化：「的完成」「测试完成」「工作完成」
        if marker == "完成":
            if NOMINAL_BEFORE.search(before):
                start = position + len(marker)
                continue
            # 「完成了」「已完成」「完成度」之外，紧邻名词宾语的也算动词
            if re.match(r"^[\u4e00-\u9fff]{0,3}(?:了|的|$|，|；|。)", after) or before.endswith(("已", "已经", "将", "未", "没")):
                return True
            start = position + len(marker)
            continue
        return True


def rule_time_marker_conflict(rows):
    """Complete and incomplete markers on the SAME clause about the same subject conflict."""
    findings = []
    CLAUSE_SPLIT = re.compile(r"[，；。！？]")
    for row in rows:
        text = row["text"]
        if len(text) < 10:
            continue
        # 按分句切开，只在同一分句内判定
        for clause in CLAUSE_SPLIT.split(text):
            if len(clause) < 4:
                continue
            done = [m for m, kind in TIME_MARK if kind == "done" and _is_state_marker(clause, m)]
            notdone = [m for m, kind in TIME_MARK if kind == "not" and _is_state_marker(clause, m)]
            if not (done and notdone):
                continue
            # 「尚未记录」「没有已登记」「未发现已配置」是嵌套关系，不是两个状态并列
            if re.search(r"(?:尚未|未|没有?)[\\u4e00-\\u9fff]{0,3}(?:已|已经)", clause):
                continue
            if re.search(r"(?:已|已经)[\\u4e00-\\u9fff]{0,3}(?:尚未|未|没有?)", clause):
                continue
            # 「已完成…但未…」这类显式转折是合法的对照，不算冲突
            if any(c in clause for c in ("但", "然而", "不过", "却")):
                continue
            # 「已确认未…」「已核实尚无…」：否定词修饰的是被确认的内容，不是同一谓词冲突
            if re.search(r"(?:已|完成)(?:经)?(?:确认|核实|检查|验证)", clause):
                continue
            position = min(clause.find(m) for m in done + notdone)
            offset = text.find(clause) + position
            findings.append(_finding(
                "time-marker-conflict",
                _span(text, max(0, offset), min(len(text), offset + 6)),
                "同一分句里的“已完成”和“未完成”应显式区分对象或加转折；并列陈述会让状态判断冲突。",
                {"markers": done + notdone, "clause": clause.strip()[:60]}))
    return findings


def rule_connective_pair_incomplete(rows):
    """A paired connective (虽然…但是 / 因为…所以) must have its partner in the sentence."""
    findings = []
    PAIRS = (("虽然", "但是", "但"), ("尽管", "但是", "但"), ("因为", "所以", "因此"),
             ("不但", "而且", "并且"), ("只有", "才", "才"), ("如果", "就", "则"))
    for row in rows:
        text = row["text"]
        if not SENTENCE_END.search(text):
            continue
        for first, *seconds in PAIRS:
            if first in text and not any(sec in text for sec in seconds):
                findings.append(_finding(
                    "connective-pair-incomplete",
                    _span(text, text.find(first), text.find(first) + len(first)),
                    "成对关联词应同现；缺另一半会让前后小句关系不明确。",
                    {"first": first, "expected": seconds}))
    return findings


def rule_heading_promise_unfulfilled(rows):
    """A heading naming 进展/风险/建议 etc. whose body never mentions that concept."""
    findings = []
    PROMISE = {"进展": ("进展", "完成", "新增", "推进", "更新"),
               "风险": ("风险", "阻塞", "问题", "缺口", "不足"),
               "建议": ("建议", "推荐", "下一步", "宜", "应"),
               "决策": ("决策", "决定", "确认", "待办")}
    for index, row in enumerate(rows):
        if row.get("kind") != "heading":
            continue
        heading = row["text"]
        body_rows = []
        for later in rows[index + 1:]:
            if later.get("kind") == "heading":
                break
            body_rows.append(later["text"])
        if not body_rows:
            continue
        body = "".join(body_rows)
        for topic, keywords in PROMISE.items():
            if topic in heading and not any(kw in body for kw in keywords):
                findings.append(_finding(
                    "heading-promise-unfulfilled",
                    _span(heading, 0, len(heading)),
                    "标题承诺的主题应在正文出现；标题说某类内容而正文完全不提，读者会找不到预期信息。",
                    {"heading": heading, "topic": topic, "body_preview": body[:60]}))
                break
    return findings


# ---- 形式完整性规则：代码能 100% 确定的排版错误 ----

HEADING_PREFIX = re.compile(r"^(?:已核实|已确认|待确认|附|注)：")
CANDIDATE_NOUN = re.compile(r"候选(?:演示|脚本|用例|方案|case|场景|版本)")


def rule_bold_unclosed(rows):
    """A row opening with ** but not closing it leaves Markdown broken."""
    findings = []
    ONLY_MARKUP = re.compile(r"^(?:\*\*|__|\s)+$")
    for row in rows:
        text = row["text"]
        if ONLY_MARKUP.match(text.strip() or " "):
            continue
        markers = text.count("**")
        if markers == 0 or markers % 2 == 0:
            continue
        findings.append(_finding(
            "bold-unclosed",
            _span(text, 0, min(len(text), 20)),
            "加粗标记必须成对；未闭合的 ** 会让后续正文在渲染时变成加粗或丢失标记。",
            {"markers": markers, "text": text[:60]}))
    return findings


def rule_orphan_marker(rows):
    """A row that is only markup carries no content."""
    findings = []
    STRIP = re.compile(r"^(?:\*\*|__|##+|\s|[-*•])+$")
    for row in rows:
        text = row["text"]
        if row.get("kind") == "heading":
            continue
        if text.strip() and STRIP.match(text.strip()):
            findings.append(_finding(
                "orphan-marker",
                _span(text, 0, len(text)),
                "只含标记符的行没有内容，是渲染残渣，应合并到上下文。",
                {"text": repr(text)}))
    return findings


def rule_heading_level_mismatch(rows):
    """A sub-entry heading ('已核实：...') at the same level as its section heading is mis-levelled."""
    findings = []
    for index, row in enumerate(rows):
        if row.get("kind") != "heading":
            continue
        if not HEADING_PREFIX.match(row["text"]):
            continue
        for earlier in reversed(rows[:index]):
            if earlier.get("kind") == "heading" and not HEADING_PREFIX.match(earlier["text"]):
                findings.append(_finding(
                    "heading-level-mismatch",
                    _span(row["text"], 0, len(row["text"])),
                    "分类标题与其下条目应处于不同层级；同级并列会让条目看不出归属。",
                    {"heading": row["text"], "section": earlier["text"]}))
                break
    return findings


def rule_candidate_alias_inconsistent(rows):
    """「候选演示/候选脚本/候选 case」naming one object three ways is ambiguous."""
    findings = []
    sections, current = [], None
    for row in rows:
        if row.get("kind") == "heading":
            current = {"heading": row["text"], "rows": []}
            sections.append(current)
            continue
        if current is None:
            current = {"heading": "", "rows": []}
            sections.append(current)
        current["rows"].append(row)
    seen_forms = {}
    for section in sections:
        forms = {}
        for row in section["rows"]:
            for match in CANDIDATE_NOUN.finditer(row["text"]):
                forms.setdefault(match.group(0), []).append((row["g"], match.start()))
        for form, places in forms.items():
            seen_forms.setdefault(form, places)
    if len(seen_forms) < 2:
        return findings
    first_form = sorted(seen_forms, key=lambda f: seen_forms[f][0])[0]
    g, start = seen_forms[first_form][0]
    row = next(r for r in rows if r["g"] == g)
    findings.append(_finding(
        "candidate-alias-inconsistent",
        _span(row["text"], start, start + len(first_form)),
        "同一对象应使用同一称法；同为「候选X」接不同后缀，读者无法判断指的是用例、场景、脚本还是方案。",
        {"forms": sorted(seen_forms), "count": len(seen_forms)}))
    return findings


def rule_zero_without_scope(rows):
    """Three or more zero counts in one sentence need a stated scope."""
    findings = []
    ZERO = re.compile(r"(?:为|是|：|\s|，)\s*0(?![\d.])")
    SCOPE = re.compile(r"(?:本轮|本次|全部|历史|累计|本周|本月|近\s*\d+|统计(?:窗口|口径|范围))")
    for row in rows:
        text = row["text"]
        zeros = ZERO.findall(text)
        if len(zeros) < 3:
            continue
        if SCOPE.search(text):
            continue
        findings.append(_finding(
            "zero-without-scope",
            _span(text, 0, min(len(text), 40)),
            "连续多个零值应说明统计口径（全量/本轮、项目级/团队级），否则读者无法判断这些 0 计的是什么。",
            {"zeros": len(zeros), "text": text[:60]}))
    return findings


RULES = (
    # 经 2 个 case / 6 个版本验证，且用户能在页面上感知
    rule_heading_without_body, rule_list_item_type_mixed,
    rule_enum_parallel_form, rule_candidate_alias_inconsistent,
    rule_zero_without_scope,
)

# 曾实现但因跨文本误报停用：
#   rule_bold_unclosed            行末自动闭合，页面显示正常
#   rule_orphan_marker            孤立 ** 对读者不可见
#   rule_heading_level_mismatch   渲染后字号已区分层级
#   rule_number_without_role       阶段编号/日期/引用序号被当成数量
#   rule_time_marker_conflict      「已/未」无法判断是否描述同一对象
#   rule_connective_pair_incomplete 「如果」不必然需要「就」
#   rule_negation_scope_vague      单字否定缺少焦点判据
#   rule_clause_missing_predicate  谓语与否取决于句法，字串无法判定
#   rule_section_deictic_unbound   「本轮/本次」是全文术语
#   rule_heading_promise_unfulfilled  标题主题词表过窄
#   rule_label_parallel_form       结构标题被误当列表标签
DISABLED = (
    rule_number_without_role, rule_time_marker_conflict,
    rule_connective_pair_incomplete, rule_negation_scope_vague,
    rule_clause_missing_predicate, rule_section_deictic_unbound,
    rule_heading_promise_unfulfilled, rule_label_parallel_form,
)


def analyze_document(rows, *, query="", raw=""):
    findings = []
    for rule in RULES:
        findings.extend(rule(rows))
    return findings
