"""Self-contained reports from validated, saved reviews; no model execution."""
from __future__ import annotations

import html
from pathlib import Path

from .review import validate_review
from ..workflow import read_json


def esc(value):
    return html.escape(str(value), quote=True)


def highlighted_unit(unit, observations):
    spans = [(loc["start"], loc["end"])
             for observation in observations for loc in observation["locations"]
             if loc["g"] == unit["g"]]
    boundaries = sorted({0, len(unit["text"]), *(value for a, b in spans for value in (a, b))})
    rendered = []
    for start, end in zip(boundaries, boundaries[1:]):
        text = esc(unit["text"][start:end])
        marked = any(a <= start and end <= b for a, b in spans)
        rendered.append(f'<mark>{text}</mark>' if marked else text)
    return "".join(rendered)


def render_report(prepared, review, result):
    contents, score_rows = [], []
    for side, version in prepared["versions"].items():
        judged, score = review["versions"][side], result["versions"][side]
        observations = {item["id"]: item for item in judged["observations"]}
        observation_ids = {key: f"observation-{side}-{i}" for i, key in enumerate(observations, 1)}
        score_text = str(score["score"]) if score["score"] is not None else "不计总分"
        score_rows.append(
            f'<tr><th><a href="#version-{side}">{esc(version["label"])}</a></th>'
            f'<td>{esc(score["status"])}</td><td>{score_text}</td>'
            f'<td>{score["problem_count"]}</td></tr>')
        original = "".join(
            f'<p class="unit" id="source-{side}-{unit["g"]}"><small>g{unit["g"]} · {esc(unit["kind"])}</small><br>'
            f'{highlighted_unit(unit, observations.values())}</p>' for unit in version["units"])
        cards = []
        for key, observation in observations.items():
            quotes = "".join(
                f'<blockquote>{esc(loc["quote"])} '
                f'<a href="#source-{side}-{loc["g"]}">原文 g{loc["g"]}</a></blockquote>'
                for loc in observation["locations"])
            diagnosis = "".join(f'<dt>{esc(label)}</dt><dd>{esc(value)}</dd>'
                                for label, value in observation["diagnosis"].items())
            cards.append(
                f'<article class="observation" id="{observation_ids[key]}">'
                f'<h4>问题 {esc(key)}</h4>{quotes}'
                f'<p>{esc(observation["reason"])}</p><dl>{diagnosis}</dl>'
                f'<p><b>改写示例：</b>{esc(observation["rewrite"])}</p></article>')
        LEVEL_NAMES = {"word": "单词", "phrase": "词组", "sentence": "句子",
                       "passage": "语段", "relationship": "层间关系"}
        instance_rows = []
        for item in judged.get("instance_review", {}).get("instances", []):
            issue_checks = [c for c in item.get("checks", []) if c.get("verdict") == "issue"]
            if not issue_checks:
                continue
            quotes = "、".join(esc(loc["quote"]) for loc in item["locations"])
            reasons = "；".join(f'{esc(c["id"])}：{esc(c["reason"])}' for c in issue_checks)
            instance_rows.append(
                f'<tr><th>{LEVEL_NAMES.get(item["level"], item["level"])}</th>'
                f'<td>{esc(item["id"])}</td><td>{quotes}</td><td>{reasons}</td></tr>')
        terms = []
        term_reviews = {item["concept"]: item for item in judged["terms"]}
        for term in version["terms"]:
            decision = term_reviews[term["concept"]]
            hits = {hit["id"]: hit for hit in term["source_matches"]}
            evidence = "；".join(
                f'{hits[key]["level"]} · {hits[key]["source_id"]}：“{hits[key]["quote"]}”'
                for key in decision["accepted_hits"])
            terms.append(
                f'<tr><th>{esc(term["concept"])}</th><td>{esc(decision["verdict"])}</td>'
                f'<td>{esc(decision["reason"])}</td><td>{esc(evidence or "无已确认的熟悉用例")}</td></tr>')
        term_table = (
            '<h3>A2用词依据</h3><div class="table-wrap"><table><thead><tr>'
            '<th>表达</th><th>裁决</th><th>理由</th><th>熟悉依据</th></tr></thead><tbody>'
            + "".join(terms) + '</tbody></table></div>') if terms else ""
        contents.append(
            f'<section id="version-{side}"><h2>{esc(version["label"])} · {score_text}</h2>'
            f'<p>评估状态：{esc(score["status"])}；待完成裁决：{score["unassessed_decisions"]}。</p>'
            + (f'<p>{esc(judged["exclusion_reason"])}</p>' if judged.get("exclusion_reason") else "")
            + f'<h3>实际请求</h3><pre>{esc(version["query"])}</pre>'
            '<h3>原文与问题定位</h3>' + original
            + '<h3>有问题的自然语言单元</h3><p>每个有问题的词、词组、句子、语段或层间关系各计1个问题；同一单元内多个指标判问题只算1个。</p>'
            '<div class="table-wrap"><table><thead><tr><th>层级</th><th>单元</th><th>原文</th><th>问题与依据</th></tr></thead>'
            f'<tbody>{"".join(instance_rows)}</tbody></table></div>'
            + '<h3>逐问题分析</h3>' + "".join(cards) + term_table + '</section>')
    dimension_heads = '<th>问题数</th>'
    return """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>""" + esc(prepared["title"]) + """ · 可理解性评估</title><style>
*{box-sizing:border-box}body{margin:0;background:#f6f4ee;color:#292722;font:15px/1.8 "Microsoft YaHei",sans-serif}
main{max-width:1100px;margin:auto;padding:28px 20px 60px}h1{font-size:26px}h2{font-size:22px}
section{border-top:1px solid #dcd5c7;margin-top:30px;padding-top:20px}a{color:#315c6b}
.table-wrap{overflow-x:auto}table{width:100%;border-collapse:collapse;background:#fff;font-size:13px}
th,td{padding:10px;border:1px solid #ddd6c9;text-align:left;vertical-align:top}thead{background:#eee9dd}
.observation{background:#fff;border:1px solid #ddd6c9;margin:14px 0;padding:16px}
.observation h4{margin:0}blockquote{margin:12px 0;border-left:3px solid #ddd6c9;padding-left:12px}
pre,.unit{white-space:pre-wrap;overflow-wrap:anywhere}pre{font:inherit;background:#fff;padding:12px}
small{color:#736d62}mark{background:#f9e6b5}mark.inactive{background:transparent}
nav{position:sticky;top:0;padding:10px 0;background:#f6f4ee;display:flex;flex-wrap:wrap;gap:8px}
button{font:inherit;border:1px solid #bbb3a4;background:white;padding:4px 12px;cursor:pointer}
button[aria-pressed="true"]{background:#e5e0d5;font-weight:bold}
dl{display:grid;grid-template-columns:150px minmax(0,1fr);gap:8px}dt{font-weight:bold}dd{margin:0;overflow-wrap:anywhere}
[hidden]{display:none!important}@media(max-width:600px){dl{display:block}dd{margin-bottom:10px}}
</style></head><body><main><h1>""" + esc(prepared["title"]) + """</h1>
<p>评估采用已保存的评审裁决；代码验证来源、覆盖与证据，按100减有问题的自然语言单元数计分。
规则命中不是错误，未完成或排除的样本不生成总分。问题数量不是每千字错误率，也不证明版本整体能力。</p>
<div class="table-wrap"><table><thead><tr><th>版本</th><th>状态</th><th>总分</th>""" + dimension_heads + """
</tr></thead><tbody>""" + "".join(score_rows) + """</tbody></table></div>
""" + "".join(contents) + """
<section><h2>方法与复核边界</h2><p>59项指标按单词、词组、句子、语段、层间关系五个尺度逐实例核验；
每个有问题的自然语言单元计1个问题，总分等于100减问题数。
完整原文、逐单元裁决、实例裁决与来源见本地prepared.json和review.json。
生成页面不调用LLM、Stanza或MLM，也不重新运行候选检测。</p></section>
</main></body></html>"""


def write_report(case_dir, output, inventory=None):
    result = validate_review(case_dir, inventory=inventory)
    root = Path(case_dir)
    prepared = read_json(root / "prepared.json")
    protected = {root / name for name in prepared["input_sha256"]}
    protected.update((root / "prepared.json", root / "review.json"))
    if Path(output).resolve() in {path.resolve() for path in protected}:
        raise ValueError("Report output must not overwrite case inputs or review artifacts")
    content = render_report(prepared, read_json(root / "review.json"), result)
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return result
