"""An explicitly synthetic, fully reviewed example, without project materials."""
import re
from pathlib import Path

from .workflow import prepare_case, write_json
from .rubric.layered import INDICATORS
from .rubric.instance import synchronize


def create_demo(folder):
    root = Path(folder)
    if root.exists() and any(root.iterdir()):
        raise ValueError("Demo destination must be new or empty")
    root.mkdir(parents=True, exist_ok=True)
    (root / "query.md").write_text("请汇报测试进度，并列出需要确认的事项。\n", encoding="utf-8")
    (root / "a.md").write_text(
        "# 当前进度\n已核对测试清单，并结合会议资料整理。\n当前版本还有两项待确认。\n请先锁范围，再锁范围。\n",
        encoding="utf-8")
    (root / "b.md").write_text(
        "# 当前进度\n示例应用1.0版的测试已完成。\n# 待确认事项\n请确认是否在周五发布示例应用1.0版。\n",
        encoding="utf-8")
    (root / "project.md").write_text("项目名为示例应用，待评估的产品版本为1.0版。\n", encoding="utf-8")
    write_json(root / "inventory.json", [["锁范围", "锁范围"]])
    write_json(root / "case.json", {
        "schema_version": 1, "case_id": "synthetic-demo", "title": "合成示例：回复可理解性评估",
        "query_file": "query.md",
        "versions": {"a": {"file": "a.md", "label": "示例A"}, "b": {"file": "b.md", "label": "示例B"}},
        "inventory_file": "inventory.json",
        "general_screening": {"method": "合成示例人工指定候选，不宣称运行通用词频库"},
        "sources": [{"id": "project", "level": "E3", "file": "project.md"}],
    })
    prepared, review = prepare_case(root)
    definitions = [
        (2, "整理", "对象或产物未交代", "basis-output",
         "整理出需要确认的事项清单。",
         {"skeleton": "核对〔清单〕；结合〔材料〕整理〔对象或产物未明〕",
          "argument_check": "有整理动作，但未交代整理什么或形成什么。",
          "context_recovery": "提问提示任务方向，未明确整理材料还是事项。"}),
        (3, "当前版本", "产品版本身份未在回复内绑定", "version-identity",
         "示例应用1.0版还有两项待确认。",
         {"required_entity": "产品及版本", "antecedents": [],
          "recovery_failure": "回复未命名版本，需读者另查项目材料。"}),
        (4, "锁范围", "不熟悉表达未解释", "scope-expression",
         "请先确定本轮测试包含哪些用例。",
         {"sense_or_relation": "先确定本次测试包含哪些用例",
          "evidence_basis": "已检查实际提问及合成项目正文，无同词同义用法，回复内也未解释。"}),
    ]
    for side, version in review["versions"].items():
        version["status"] = "full"
        version["reviewer"] = {"kind": "synthetic-demo", "identity": "随包提供的人工编写演示裁决",
                               "prompt_version": None, "model_parameters": {}}
        if side == "a":
            for number, (g, fragment, title, key, rewrite, diagnosis) in enumerate(definitions, 1):
                text = prepared["versions"][side]["units"][g - 1]["text"]
                starts = [match.start() for match in re.finditer(re.escape(fragment), text)]
                ref = f"issue-{number}"
                version["observations"].append({
                    "id": ref, "reason": title, "rewrite": rewrite, "dedup_key": key,
                    "locations": [{"g": g, "start": start, "end": start + len(fragment), "quote": fragment}
                                  for start in starts],
                    "diagnosis": diagnosis,
                })
            version["terms"][0].update(
                sense="先确定本次测试包含哪些用例", sources_checked=True, explanation_checked=True,
                verdict="issue", reason="合成材料完成比对后无熟悉证据且正文未解释。",
                observation_refs=["issue-3"])
        for decision in version["candidates"]:
            candidate = next(item for item in prepared["versions"][side]["candidates"]
                             if item["id"] == decision["id"])
            refs = [item["id"] for item in version["observations"]
                    if any(loc["g"] == candidate["g"] for loc in item["locations"])]
            decision.update(
                verdict="issue" if refs else "clear", observation_refs=refs,
                reason="预先编写的合成示例裁决；规则本身不自动决定通过或失败。",
                context_check="已对照此合成示例的实际请求、完整回复和项目材料。")
        # This is a declared synthetic fixture, not a way to adjudicate real inputs.
        audit = version["layered_review"]
        rows = prepared["versions"][side]["units"]
        audit["boundaries_confirmed"] = True
        audit["passages"] = [{
            "id": "p1", "function": "合成进度回复及待确认事项",
            "review_note": "人工预写的演示结构和裁决；不代表真实样本评审。",
            "sentences": [
                {"id": f"s{row['g']}", "unit_ids": [row["g"]],
                 "kind": "heading" if row["kind"] == "heading" else "sentence",
                 "boundary_reason": "演示输入每行预先编写为完整句或标题。"} for row in rows],
        }]
        linked = {
            "W2.1": "issue-3", "W2.2": "issue-3", "P5.2": "issue-3", "R1.2": "issue-3",
            "W4.2": "issue-2", "D4.1": "issue-2", "D4.2": "issue-2",
            "R3.1": "issue-2", "R3.2": "issue-2",
            "S2.1": "issue-1", "S2.2": "issue-1", "S6.1": "issue-1", "R4.1": "issue-1",
        } if side == "a" else {}
        for check in audit["checks"]:
            ref = linked.get(check["id"])
            observation = next((o for o in version["observations"] if o["id"] == ref), None)
            row = rows[observation["locations"][0]["g"] - 1] if observation else rows[1]
            check.update(
                verdict="issue" if ref else "clear", passage_ids=["p1"],
                reason=("合成预设：" + observation["reason"] if observation else
                        "合成预设检查：" + INDICATORS[check["id"]]["criterion"] + "；并非自动语义结论。"),
                observation_refs=[ref] if ref else [],
                evidence=[{"g": row["g"], "start": 0, "end": len(row["text"]),
                           "quote": row["text"], "sentence_id": f"s{row['g']}", "passage_id": "p1"}])
        instances = synchronize(prepared["versions"][side], audit)
        for discovery in instances["discovery"]:
            for search in discovery["searches"].values():
                search.update(status="complete", reason="仅供合成输入演示的预写对象清单，不用于真实材料。")
        for item in instances["instances"]:
            local = [o for o in version["observations"] if any(
                a["g"] == b["g"] and a["start"] < b["end"] and b["start"] < a["end"]
                for a in item["locations"] for b in o["locations"])]
            for check in item["checks"]:
                check.update(
                    applicability="applicable", verdict="issue" if local else "clear",
                    reason="合成夹具预写裁决，非实际评估或自动语义结论。",
                    evidence=item["locations"], observation_refs=[o["id"] for o in local])
        version["instance_review"] = instances
    write_json(root / "review.json", review)
    return root
