"""Cross-case summaries with explicit valid and common-complete denominators."""
from __future__ import annotations

from pathlib import Path

from .review import require, validate_review
from .render import esc, write_report
from ..workflow import read_json, write_json


def summarize(case_dirs):
    rows, seen, labels = [], set(), {}
    for folder in case_dirs:
        result = validate_review(folder)
        prepared = read_json(Path(folder) / "prepared.json")
        require(result["case_id"] not in seen, "Duplicate case_id in summary")
        seen.add(result["case_id"])
        for side, score in result["versions"].items():
            label = prepared["versions"][side]["label"]
            require(side not in labels or labels[side] == label, "Version id has inconsistent labels across cases")
            labels[side] = label
            rows.append({"case_id": result["case_id"], "version": side, "label": label, **score})
    require(bool(rows), "A summary requires at least one case")
    common = [cid for cid in seen if {row["version"] for row in rows
              if row["case_id"] == cid and row["score"] is not None} == set(labels)]
    totals = []
    for side, label in labels.items():
        valid = [row for row in rows if row["version"] == side and row["score"] is not None]
        matched = [row for row in valid if row["case_id"] in common]
        totals.append({
            "version": side, "label": label, "valid_samples": len(valid),
            "mean_score": sum(row["score"] for row in valid) / len(valid) if valid else None,
            "problem_count": sum(row["problem_count"] for row in valid),
            "common_samples": len(matched),
            "common_problem_count": sum(row["problem_count"] for row in matched),
        })
    return {"cases": len(seen), "common_complete_cases": len(common), "versions": totals, "rows": rows}


def write_summary(case_dirs, output_dir):
    folders = list(case_dirs)
    result = summarize(folders)
    output = Path(output_dir)
    protected = set()
    for folder in folders:
        root = Path(folder)
        prepared = read_json(root / "prepared.json")
        protected.update((root / name).resolve() for name in prepared["input_sha256"])
        protected.update((root / name).resolve() for name in ("prepared.json", "review.json"))
    outputs = [output / "index.html", output / "summary.json",
               *(output / f"case-{i:03d}.html" for i in range(1, len(folders) + 1))]
    require(not protected.intersection(path.resolve() for path in outputs),
            "Summary output must not overwrite case inputs or review artifacts")
    output.mkdir(parents=True, exist_ok=True)
    links = {}
    for index, folder in enumerate(folders, 1):
        cid = read_json(Path(folder) / "prepared.json")["case_id"]
        name = f"case-{index:03d}.html"
        write_report(folder, output / name)
        links[cid] = name
    totals = "".join(
        f'<tr><th>{esc(item["label"])}</th><td>{item["valid_samples"]}</td>'
        f'<td>{item["mean_score"]:.2f}</td><td>{item["problem_count"]}</td></tr>'
        if item["mean_score"] is not None else
        f'<tr><th>{esc(item["label"])}</th><td>0</td><td>不计总分</td><td>0</td></tr>'
        for item in result["versions"])
    details = "".join(
        f'<tr><th><a href="{links[row["case_id"]]}">{esc(row["case_id"])}</a></th>'
        f'<td>{esc(row["label"])}</td><td>{esc(row["status"])}</td>'
        f'<td>{row["score"] if row["score"] is not None else "不计总分"}</td>'
        f'<td>{row["problem_count"]}</td></tr>' for row in result["rows"])
    page = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>回复可理解性评估报告</title>
<style>body{max-width:1100px;margin:auto;padding:28px 20px;background:#f6f4ee;color:#292722;
font:15px/1.8 "Microsoft YaHei",sans-serif}h1{font-size:26px}table{width:100%;border-collapse:collapse;background:#fff}
th,td{border:1px solid #ddd6c9;padding:10px;text-align:left}a{color:#315c6b}.table-wrap{overflow-x:auto}
</style></head><body><h1>回复可理解性评估报告</h1>
<p>均分按各版本全部有效完整样本分别计算，缺失、部分和排除样本不补零。
请求、语料及复核深度可能不同，结果不构成受控版本胜负结论。</p>
<h2>分数总览</h2><div class="table-wrap"><table><thead><tr><th>版本</th><th>有效篇数</th>
<th>平均总分／100</th><th>问题单元总数</th></tr></thead><tbody>""" + totals + """
</tbody></table></div><h2>逐案例明细</h2>
<div class="table-wrap"><table><thead><tr><th>案例</th><th>版本</th><th>状态</th><th>总分</th><th>问题数</th>
</tr></thead><tbody>""" + details + """</tbody></table></div>
<h2>方法</h2><p>59项指标按自然语言单元逐实例裁决；每个有问题的词、词组、句子、语段或层间关系计1个问题，总分100减问题数。
规则命中、分词标签和数值旁证均不直接判错。summary.json保留实际样本分母和问题单元计数。</p></body></html>"""
    (output / "index.html").write_text(page, encoding="utf-8")
    write_json(output / "summary.json", result)
    return result
