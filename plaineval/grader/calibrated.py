"""Versioned, finite Chinese readability templates; candidates, never scores.

These are project-calibrated editing criteria, not universal grammar laws.
Captured spans are surface evidence, not inferred semantic roles or an SRL tree.
"""
import re

REVISION = "2026-12-01-feedback-v3"
TEMPLATES = (
    (
        "A3-controller-coordination",
        r"(?<!由)(?P<person>你|我|他|她|我们|你们)"
        r"(?P<human>[^，。；：]{0,12}?(?:负责|参与|承担))、"
        r"(?P<object_state>(?:尚未|未|已)[^，。；：]{0,6}?(?:关闭|完成|交付))的"
        r"(?P<head>[^，。；：]{0,6}?(?:任务|工作|事项))",
        "顿号两侧分别依赖人和任务作为主语；检查是否需要改为明确的两个定语或拆句。",
    ),
    (
        "A3-quoted-state-head",
        r"区分[“「](?P<left>(?:系统|实际)?(?:尚未|未|已)[^”」]{0,6}(?:关闭|完成))[”」]"
        r"(?:和|与)[“「](?P<right>(?:系统|实际)?(?:尚未|未|已)[^”」]{0,6}(?:关闭|完成))[”」]",
        "比较的是状态谓语而未命名被区分的任务／状态类别；不能仅靠读者补出中心语。",
    ),
    (
        "B5-inference-tail",
        r"(?P<operator>不代表|不等于|不能(?:据此|直接)?(?:算作|视为|认定|当作|判断))"
        r"(?P<claim>[^，。；！？]{0,20}(?:完成|没做|获批|达标|已分配任务))",
        "逐分句检查实际状态与推理尾句；已有未知或邻句状态不自动豁免重复的否定推理。",
    ),
    (
        "A3-version-regression-attachment",
        r"完成(?P<count>\d+|[一二三四五六七八九十百]+)条"
        r"(?P<cases>[^，。；：]{0,6}(?:Case|用例))(?P<version>新版|新版本)回归(?:测试)?",
        "用例数量、版本限定和回归活动挤在一个名词串；明确版本修饰什么及回归测试的对象。",
    ),
    (
        "A2-package-head-compression",
        r"(?P<compressed>新版包)",
        "本项目校准要求写清新版本的安装包；这是缩略用法问题，不是陌生词或通用禁用词。",
    ),
    (
        "A2-deadline-predicate",
        r"未指定(?P<scope>[^，。；：]{0,8}?)(?P<date>完成日期|截止日期|截止时间)",
        "期限状态的项目表达采用未设定／待确认；不推广为指定在所有语境都不能与日期搭配。",
    ),
    (
        "A3-category-head",
        r"区分(?P<labels>(?:通过|失败|受阻|未执行)(?:[、和或及，](?:通过|失败|受阻|未执行)){1,})",
        "动词宾语只列分类标签，检查是否缺状态／结果这一中心语；不否定这些状态分类本身。",
    ),
    (
        "B7-person-shift",
        r"(?:已有|提到)(?P<people>两人|双方|二人)(?P<continuation>[“「]|表示|说|开始)",
        "面向你的第二人称叙述突然换为两人；即使能回查配对，也需检查人称连续性。",
    ),
    (
        "A3-coordinated-binding",
        r"(?P<owner>两人|双方|二人)的(?P<first>[^，。；：、]{1,14})、"
        r"(?P<artifact>最新[^，。；：、及]{0,14}(?:Sheet|表格|报告))(?:及|和)"
        r"(?P<count>已完成数量|完成数量|完成数)",
        "首项所有者、表格指向和末项统计口径未分别绑定，不能仅凭三项都是名词就放行。",
    ),
    (
        "A2-requirement-comparison",
        r"(?:把|将)[^，。；]{0,16}需求与[^，。；]{0,16}(?:Case|用例)逐项对应",
        "该动作应明确为逐项对照并产出调整项；区别于名词性的对应关系和编号映射。",
    ),
    (
        "A3-acceptance-result",
        r"(?:完成标准|验收标准)[：:](?P<action>记录|整理|讨论)(?P<object>[^；。]{1,80})",
        "明确的完成标准应给出可核对的完成结果，而不只列记录／整理动作；一般目标和行动指引不适用。",
    ),
    (
        "A3-dependent-condition-coordination",
        r"(?P<verb>记录|说明|确认)(?P<object>[^，。；]{0,8})是否"
        r"(?P<state>就绪|可用|恢复)(?:及|和|与)(?P<missing>尚缺|缺少)(?:条件|事项|支持)",
        "是否就绪与未就绪时所缺条件分属判断及其条件分支，改用明确的若未就绪分支。",
    ),
    (
        "A3-question-form-coordination",
        r"(?P<binary>是否[^，。；]+)[，,]\s*还是(?P<alternative>[^，。；]+)",
        "是非问和选择问通过还是直接并列，检查是否应改为是A还是B或分别核实两个问题。",
    ),
    (
        "A3-submission-head",
        r"(?P<compressed>对应提交)(?:及|和|与)(?P<evidence>证据|相关证据)",
        "提交活动缺少明确的内容／材料中心语，须说明核对的是哪一周期提交的什么内容。",
    ),
    (
        "B3-progress-report-bridge",
        r"(?P<progress>(?:\d+|[一二三四五六七八九十]+)项进展)[，,]"
        r"(?P<substitution>不能用[^，。；]{0,12}周期的周报直接替代)",
        "进展内容和承载它的周报不是同层对象；说明报告是否覆盖该时段及所需内容的对应关系。",
    ),
    (
        "B3-process-causal-conclusion",
        r"(?P<process>(?:我)?(?:刚|刚刚|已经)核查了[^，。；]{1,24})[，,]"
        r"(?P<conclusion>因此没有[^，。；]{1,30}(?:可列|可提供))",
        "核查动作不是无事项结论的原因；把实际查到的结果明确接到因此之前，不只靠读者跨句回补。",
    ),
    (
        "A3-candidate-head",
        r"仍是待(?P<person>你|您|用户)确认的候选(?![\w\u4e00-\u9fff])",
        "待确认事项被压成没有明确对象类别的候选；检查是否应直接写这两项工作仍需确认。",
    ),
    (
        "B3-negative-list-introduction",
        r"(?P<negative>不能(?:直接)?(?:算作|视为)已(?:分配|派发)任务)[：:]\s*$",
        "否定任务归类没有引出随后列举的两项工作；冒号前需命名展开对象，不能把否定判断当清单介绍。",
    ),
    (
        "A3-review-object-type",
        r"评审(?P<case>[^，。；：]{0,18}(?:case|用例))\s*的\s*"
        r"(?P<objects>(?:assertion|断言)\s*(?:和|及|与)\s*评分结果)",
        "在本项目任务标题中，展开主干评审评分结果，检查动作究竟是审查断言还是核对评分合理性；不把名词性的评审结果或所有审查结果搭配判错。",
    ),
    (
        "A3-confirmation-target",
        r"(?:负责人|牵头人)[：:](?P<history>上一轮(?:建议[^，。；]{1,32}牵头|列为[^，。；]{1,32}))"
        r"[，,](?P<confirmation>尚未确认|(?:补建|创建)任务时需确认)(?=[。；]|$)",
        "历史建议人选与当前待确认状态之间缺少明确的确认对象；另查补建时机不能替代确认谁负责。",
    ),
    (
        "A3-question-list-parallelism",
        r"(?P<question>是否(?:建|创建|补建)任务)、(?P<names>[^，。；：]{1,40}"
        r"(?:牵头人|负责人|期限|验收标准)[^，。；：]{0,25})",
        "并列清单混用是非问命题与裸字段名；统一为完整待确认问题或先命名是否建任务这一决策。",
    ),
    (
        "A3-polarity-contrast-pairing",
        r"(?P<question>(?:(?:待|尚未)确认)?是否[^，,；;。！？]{1,36})[，,；;]"
        r"\s*(?P<contrast>不是(?:[“「][^”」]{1,35}[”」]|"
        r"(?:从零|重新|新建|重写|新增|首次)[^，。；！？]{0,30}))",
        "前半是待决的是非问，后半是否定范围；不是并不回答是否，也没有一个与它同层的肯定范围，应分开命名两种关系。",
    ),
    (
        "B3-colon-topic-binding",
        r"(?:分别)?(?:优化|调整|修改)(?:两个|三个|\d+个)(?:prompt|提示词|模板)[：:]"
        r"(?P<expansion>具体对象[^；。]{0,45}(?:未明确|待确认|未确定))",
        "冒号前把多个对象当作已确定行动对象，冒号后却没有交代这些对象是谁；改为对象身份待确认的完整状态句。",
    ),
)


def calibrated_assertions(text, *, query="", addressed=False):
    """Return exact template spans with explicit exceptions, without grading."""
    findings = []
    for rule, pattern, requirement in TEMPLATES:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            tail = text[match.end():]
            if rule == "A3-quoted-state-head" and re.match(
                    r"(?:的)?(?:任务|状态|情况|两类任务|(?:这)?两种状态)", tail):
                continue
            if rule == "A3-category-head" and re.match(r"(?:等)?(?:状态|结果|类别)", tail):
                continue
            if rule == "A3-category-head" and re.search(
                    r"(?:状态|结果|类别)(?:应|需|须)?(?:明确)?$", text[:match.start()]):
                continue
            if rule == "A3-acceptance-result" and re.search(
                    r"已(?:记录|整理|保存|确认)|记录完整|可(?:查询|追溯|查阅)|形成|交付|留存", match.group()):
                continue
            if rule == "B7-person-shift" and not addressed:
                continue
            if rule == "B5-inference-tail":
                if not re.search(r"任务|进度|状态|日报|周报", query):
                    continue
                clause = re.split(r"[；。]", text[:match.start()])[-1]
                if re.search(r"例如|假设|定义|若|如果|验收规则|完成条件", clause):
                    continue
            findings.append({
                "revision": REVISION, "rule": rule,
                "start": match.start(), "end": match.end(), "quote": match.group(),
                "captures": {name: {"text": match.group(name), "start": match.start(name),
                                    "end": match.end(name)} for name in match.groupdict()},
                "assertion": requirement, "result": "candidate_requires_adjudication",
            })
    return findings
