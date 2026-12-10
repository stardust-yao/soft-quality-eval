"""Project-calibrated predicate frames and non-scoring corpus corroboration.

Surface slots are not parser-produced semantic roles. Unattested collocations
are evidence gaps, never grammar errors or vocabulary-familiarity judgments.
"""
from collections import Counter, defaultdict
import re

REVISION = "2026-12-01-frames-v6"
FRAMES = (
    ("basis-needs-result",
        r"(?P<link>并|并且|同时)(?P<basis_predicate>结合|根据|依据)"
        r"(?P<basis>[^，,；;。！？]{1,45})(?=[，,；;。！？]|$)",
        ("result_predicate",),
        "核查动作之后的依据性分句需交代据此做了什么；或将两类材料统一列为核对对象。",
    ),
    ("total-count-attachment",
        r"(?P<scope>全部|所有)\s*(?P<count>\d+|[一二三四五六七八九十]+)"
        r"\s*(?P<classifier>项|个|份)(?P<object>[^，。；：]{0,8}(?:任务|事项|工作|文件))",
        ("count_as_parenthesis_or_clear_scope",),
        "本项目要求把全称范围与数量分开绑定，例如所有任务（共2项）；不是通用语法禁令。",
    ),
    ("accessible-evidence-carrier",
        r"(?P<access>可查阅|可访问|可打开|可下载)(?P<object>证据|证明)",
        ("accessible_artifact_or_link",),
        "查阅／访问作用于文档、链接等载体；说明提供什么材料来支持哪项状态，不把载体和证明作用压成一词组。",
    ),
    ("state-comparison-update",
        r"(?P<subject>这|该状态|这一结果)比[^，。；]{0,12}"
        r"(?P<baseline>[“「][^”」]{0,18}(?:完成|进行中|待开始|%|％)[^”」]{0,12}[”」])"
        r"(?P<predicate>更新)(?=[，。；]|$)",
        ("message_recency_vs_task_state",),
        "状态值不是消息时间；明确说哪条消息更晚，以及它报告了什么新进度，不以回指可恢复替代搭配检查。",
    ),
    ("registration-obstacle-head",
        r"(?P<predicate>登记)(?:的)?(?:实际|具体)?"
        r"(?P<object>阻碍|困难|卡点|障碍)(?!事项|信息|情况|记录|说明)",
        ("recorded_information_head",),
        "登记一般针对事项或信息；本项目读者校准要求说明已记录的阻碍情况，不直接压缩为登记阻碍。",
    ),
    ("new-handling-object",
        r"(?P<modal>无需|需要|不必|需)(?P<predicate>新增)(?P<event>处理|跟进|协调)"
        r"(?=[，。；！？]|$)",
        ("new_request_or_item",),
        "新增应命名新增的事项／请求，处理应有对象；不能把新增直接用来描述人处理的动作。",
    ),
    ("mark-result-complement",
        r"(?P<predicate>标记)(?P<result>已?完成(?:或|和|及)(?:已)?验收通过)",
        ("mark_as_result",),
        "展开标记的对象及结果补语，例如把任务标记为已完成或验收通过；仅省略主语不自动算错。",
    ),
    ("task-state-owner",
        r"(?P<object>任务)(?P<aspect>仍|目前|当前)?为"
        r"[“「](?P<value>进行中|待开始|已完成|未开始|待验收)[”」]",
        ("task_status_head",),
        "枚举值描述任务状态，不是任务实体本身；显式写任务状态仍为某值。",
    ),
    ("empty-field-register",
        r"(?P<field>完成证据)(?:为)?(?P<value>空白|空)",
        ("reader_facing_evidence_statement",),
        "系统字段的空值不直接充当对读者的结论；说明当前记录未提供支持任务完成的材料。",
    ),
    ("description-source-binding",
        r"(?P<labels>(?:以上|上述)[“「][^”」]{1,30}[”」])"
        r"(?:仅)?指(?P<source>[^，。；]{0,30}(?:记录|可见内容))",
        ("status_description_and_source_relation",),
        "区分状态标签的含义与状态描述的证据来源；依据信息生成不等于仅指信息本身。",
    ),
    ("person-task-attributes",
        r"(?P<person>[A-Z][a-z]+|你|他|她|我)(?:\s*)(?:已有|有了)"
        r"(?P<attributes>状态(?:和|及|与)(?:完成|交付|验收)要求)",
        ("owned_task_head",),
        "检查任务属性是否被直接赋给负责人；姓名本身不是不熟悉或指代不清的证据。",
    ),
    ("question-field-coordination",
        r"(?P<question>是否[^，。；：]{1,25})"
        r"(?:，以及|、|以及)(?P<fields>(?:交付范围|完成日期|截止时间|负责人|验收标准)"
        r"(?:[、和及](?:交付范围|完成日期|截止时间|负责人|验收标准))*)"
        r"(?=[，。；]|$)",
        ("parallel_question_or_field_type",),
        "是非问与裸字段不直接混列；改为平行的待确认问题，不要求所有并列名词改成句子。",
    ),
    ("existential-condition-branches",
        r"存在(?P<object>[^，。；]{1,25}的\s*(?:case|用例|记录))"
        r"\s*或(?P<predicate>缺失|缺少)(?P<missing>[^，。；]{1,12})",
        ("parallel_condition_propositions",),
        "存在的名词宾语与缺少某物的状态分支混接；将两侧展开为完整条件再核对对象。",
    ),
)
RESULT_VERBS = re.compile(
    r"核查|核对|判断|确认|确定|整理|分析|得出|形成|给出|汇总|回答|建议|决定|调整|制定|评估")


def frame_assertions(text):
    findings = []
    for rule, pattern, missing, requirement in FRAMES:
        for match in re.finditer(pattern, text):
            scope_slots = {}
            if rule == "basis-needs-result":
                prefix = text[:match.start()]
                if not re.search(r"[，,]\s*$", prefix):
                    continue
                matrix = re.split(r"[；;。！？]", prefix.rstrip("，, "))[-1]
                if not re.search(r"核对|核查|检查|查看|梳理|整理|分析|收集|阅读|审阅|看过", matrix):
                    continue
                continuation = re.match(r"[，,]\s*([^；;。！？]*)", text[match.end():])
                if (RESULT_VERBS.search(match.group("basis"))
                        or (continuation and RESULT_VERBS.search(continuation.group(1)))):
                    continue
                scope_slots = {
                    "matrix_clause": matrix,
                    "basis_clause": match.group(),
                    "result_clause": None,
                    "phrase_assessment": "依据短语本身不判错；仅在当前整句中核对前半动作及后续结果关系。",
                }
            if rule == "empty-field-register" and re.search(
                    r"(?:字段|列|数据库|JSON|接口返回)", text[:match.start()]):
                continue
            findings.append({
                "revision": REVISION, "rule": rule,
                "evidence": {"start": match.start(), "end": match.end(), "quote": match.group()},
                "observed_slots": {name: {"text": match.group(name),
                                          "start": match.start(name), "end": match.end(name)}
                                   for name in match.groupdict()},
                "missing": list(missing), "requirement": requirement,
                "level": "sentence_structure" if rule == "basis-needs-result"
                         else "predicate_argument",
                "scope_slots": scope_slots,
                "scope_evidence": {"start": 0, "end": len(text), "quote": text},
                "result": "candidate_requires_context_adjudication",
            })
    return findings


def inspection_only_context(query):
    """Local query calibration, not permission inference or a global B5 waiver."""
    return bool(re.search(r"看看|查看|梳理|检查", query)
                and re.search(r"(?:先|本次|这次).{0,6}(?:不用|不要|不需).{0,4}提醒", query))


class CollocationIndex:
    """Counts of lexical dependency pairs from a caller-supplied CoNLL-U corpus."""

    def __init__(self):
        self.pairs = Counter()
        self.heads = Counter()
        self.examples = defaultdict(list)

    @classmethod
    def from_conllu(cls, content):
        index = cls()
        for block in content.strip().split("\n\n"):
            nodes, sentence_id = {}, ""
            for line in block.splitlines():
                if line.startswith("# sent_id = "):
                    sentence_id = line.partition(" = ")[2]
                elif line and not line.startswith("#"):
                    fields = line.split("\t")
                    if len(fields) == 10 and fields[0].isdigit():
                        nodes[int(fields[0])] = fields
            for fields in nodes.values():
                if not fields[6].isdigit() or int(fields[6]) not in nodes:
                    continue
                head = nodes[int(fields[6])]
                relation = fields[7].split(":")[0]
                if (relation not in ("obj", "nsubj", "xcomp")
                        or head[3] not in ("VERB", "ADJ")
                        or fields[3] not in ("NOUN", "VERB", "ADJ")):
                    continue
                key = (head[1], relation, fields[1])
                index.pairs[key] += 1
                index.heads[key[:2]] += 1
                if len(index.examples[key]) < 3 and sentence_id not in index.examples[key]:
                    index.examples[key].append(sentence_id)
        return index

    def lookup(self, head, relation, dependent, *, minimum_head_support=10):
        key = (head, relation.split(":")[0], dependent)
        pair_count, head_count = self.pairs[key], self.heads[key[:2]]
        status = ("attested" if pair_count else "unattested-with-head-support"
                  if head_count >= minimum_head_support else "insufficient-head-support")
        return {
            "head": head, "relation": key[1], "dependent": dependent,
            "pair_count": pair_count, "head_relation_count": head_count,
            "status": status, "example_ids": self.examples.get(key, []),
            "alternatives": [
                {"dependent": dep, "count": count}
                for (_, _, dep), count in sorted(
                    ((k, v) for k, v in self.pairs.items() if k[:2] == key[:2]),
                    key=lambda item: (-item[1], item[0]))
            ][:5],
            "automatic_error": False,
            "scope": "该语料中的词面依存搭配，未作词义消歧；未见不等于不合法，不作同义替换建议。",
        }
