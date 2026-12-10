import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from plaineval.cli import main
from plaineval.demo import create_demo
from plaineval.grader.discourse import analyze_document, analyze_row, classify_clause
from plaineval.case.linguistics import source_units
from plaineval.report.review import validate_review
from plaineval.report.render import write_report
from plaineval.report.summary import summarize, write_summary
from plaineval.workflow import prepare_case, read_json, sha256, write_json


class ReportLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.links, self.cards = set(), [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            if attrs["id"] in self.ids:
                raise AssertionError(f"Duplicate anchor: {attrs['id']}")
            self.ids.add(attrs["id"])
        if tag == "a" and attrs.get("href", "").startswith("#"):
            self.links.append(attrs["href"][1:])
        if attrs.get("class") == "observation":
            self.cards.append(attrs.get("id"))


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = create_demo(Path(self.temp.name) / "demo")
        self.review = read_json(self.root / "review.json")

    def inventory(self):
        """Demo fixtures use their own terms; register them so term review can run."""
        from plaineval.data.terms import TermInventory, FAMILIAR, EVIDENCE_CONFIRMED
        path = Path(self.temp.name) / "terms.json"
        inventory = TermInventory(path)
        prepared = read_json(self.root / "prepared.json")
        # demo.py 明确把「锁范围」定义为不熟悉表达，它必须优先于任何默认登记
        from plaineval.data.terms import UNFAMILIAR
        inventory.record("锁范围", UNFAMILIAR, "不熟悉表达，原文未解释",
                         evidence=EVIDENCE_CONFIRMED,
                         evidence_quote="demo.py: 不熟悉表达未解释")
        seen = {"锁范围"}
        for version in prepared["versions"].values():
            for term in version.get("terms", []):
                concept = term.get("concept")
                if concept and concept not in seen:
                    seen.add(concept)
                    inventory.record(concept, FAMILIAR, "合成示例术语，测试内视为读者熟悉",
                                     evidence=EVIDENCE_CONFIRMED,
                                     evidence_quote="demo fixture term")
        inventory.save()
        return inventory

    def check(self, *, require_complete=False):
        return validate_review(self.root, require_complete=require_complete,
                               inventory=self.inventory())

    def save(self, review=None):
        write_json(self.root / "review.json", self.review if review is None else review)

    def rebind(self):
        self.review["prepared_sha256"] = sha256((self.root / "prepared.json").read_bytes())
        self.save()

    def test_demo_scores_issue_instances_not_candidates_or_occurrences(self):
        result = self.check(require_complete=True)
        self.assertEqual({key: value["score"] for key, value in result["versions"].items()},
                         {"a": 72, "b": 100})
        prepared = read_json(self.root / "prepared.json")["versions"]["a"]
        self.assertEqual(len(prepared["terms"][0]["occurrences"]), 2)
        for side, value in result["versions"].items():
            issue_instances = sum(
                1 for item in self.review["versions"][side]["instance_review"]["instances"]
                if any(check["verdict"] == "issue" for check in item["checks"]))
            self.assertEqual(value["problem_count"], issue_instances)
            self.assertEqual(value["score"], 100 - issue_instances)

    def test_prepare_leaves_every_candidate_unassessed(self):
        prepared, review = prepare_case(self.root, force=True)
        for side, version in prepared["versions"].items():
            self.assertTrue(all(item["verdict"] == "unassessed" for item in review["versions"][side]["candidates"]))
        result = self.check()
        self.assertEqual(result["valid_samples"], 0)
        self.assertIsNone(result["versions"]["b"]["score"])
        with self.assertRaisesRegex(ValueError, "pending or partial"):
            self.check(require_complete=True)
        with self.assertRaisesRegex(ValueError, "already exist"):
            prepare_case(self.root)

    def test_changed_inputs_and_preparation_cannot_silently_reuse_reviews(self):
        path = self.root / "query.md"
        original = path.read_bytes()
        path.write_bytes(original + b"\n")
        with self.assertRaisesRegex(ValueError, "inputs changed"):
            self.check()
        path.write_bytes(original)
        prepared = self.root / "prepared.json"
        prepared.write_bytes(prepared.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "Preparation hash changed"):
            self.check()

    def test_windows_newlines_preserve_original_character_positions(self):
        raw = "# 进度\r\n示例完成。\r\n第二句。\r\n"
        (self.root / "b.md").write_bytes(raw.encode("utf-8"))
        prepared, _ = prepare_case(self.root, force=True)
        version = prepared["versions"]["b"]
        self.assertEqual(version["raw"], raw)
        for unit in version["units"]:
            self.assertEqual(raw[unit["start"]:unit["end"]], unit["text"])
        self.assertIsNone(self.check()["versions"]["b"]["score"])

    def test_missing_candidate_is_not_implicit_clear(self):
        mutations = (
            lambda v: v["candidates"].pop(),
        )
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                review = copy.deepcopy(self.review)
                mutate(review["versions"]["a"])
                self.save(review)
                with self.assertRaisesRegex(ValueError, "coverage|five dimensions"):
                    self.check()

    def test_function_candidate_cannot_be_cleared_with_a_generic_paragraph_reason(self):
        raw = "当前进展\n：区分已执行、已生成材料和已验收。\n"
        (self.root / "b.md").write_text(raw, encoding="utf-8")
        prepared, review = prepare_case(self.root, force=True)
        candidate = next(item for item in prepared["versions"]["b"]["candidates"]
                         if item.get("function_contract"))
        decision = next(item for item in review["versions"]["b"]["candidates"]
                        if item["id"] == candidate["id"])
        decision.update(verdict="clear", reason="已检查全文。", context_check="状态和行动分开。")
        self.save(review)
        with self.assertRaisesRegex(ValueError, "explicit function_check"):
            self.check()
        decision["function_check"] = {
            "actual_role": "bare_activity",
            "matrix_predicate": candidate["function_contract"]["matrix_predicate"],
            "context_evidence": [{"g": 1, "start": 0, "end": 4, "quote": "当前进展"}],
            "reason": "此处提出分类动作，未报告当前状态；只有明确的目录说明语境才可作为例外。",
        }
        self.save(review)
        with self.assertRaisesRegex(ValueError, "explicit contextual exception"):
            self.check()
        decision["function_check"]["exception"] = "outline_description"
        self.save(review)
        self.assertIsNone(self.check()["versions"]["b"]["score"])
        decision["function_check"]["matrix_predicate"] = {"start": 3, "end": 6, "quote": "已执行"}
        self.save(review)
        with self.assertRaisesRegex(ValueError, "matrix predicate"):
            self.check()

    def test_observation_span_is_required(self):
        review = copy.deepcopy(self.review)
        observation = review["versions"]["a"]["observations"][0]
        observation["locations"][0]["end"] -= 1
        self.save(review)
        with self.assertRaisesRegex(ValueError, "Evidence"):
            self.check()

    def test_surface_function_candidate_does_not_override_a_contextually_verified_matrix_predicate(self):
        raw = "当前进展：讨论后的评分方案已提交。"
        (self.root / "b.md").write_text(raw, encoding="utf-8")
        prepared, review = prepare_case(self.root, force=True)
        candidate = next(c for c in prepared["versions"]["b"]["candidates"] if c.get("function_contract"))
        row = prepared["versions"]["b"]["units"][candidate["g"] - 1]
        text = row["text"]
        start = text.index("提交")
        decision = next(c for c in review["versions"]["b"]["candidates"] if c["id"] == candidate["id"])
        decision.update(verdict="clear", reason="讨论修饰方案，方案已提交才是状态断言。",
                        context_check="完整句的标题与实际提交状态匹配。", function_check={
                            "actual_role": "state_report",
                            "matrix_predicate": {"start": start, "end": start + 2, "quote": "提交"},
                            "reason": "讨论后的为定语，已提交为主干。",
                            "context_evidence": [{"g": row["g"], "start": 0, "end": len(text), "quote": text}],
                        })
        self.save(review)
        with self.assertRaisesRegex(ValueError, "requires predicate_override"):
            self.check()
        decision["function_check"]["predicate_override"] = {
            "candidate_role": "modifier", "reason": "讨论位于“讨论后的”定语内部，不是主干。",
            "scope_evidence": {"start": 0, "end": len(text), "quote": text}}
        self.save(review)
        self.assertIsNone(self.check()["versions"]["b"]["score"])

    def test_instance_level_dedup_counts_instances_not_indicators(self):
        # 计分单位是实例（自然语言单元）：一个实例内多个 issue 指标只算 1 个问题
        version = self.review["versions"]["a"]
        instances = version["instance_review"]["instances"]
        issue_instance_ids = {
            item["id"] for item in instances
            if any(check["verdict"] == "issue" for check in item["checks"])}
        total_issue_checks = sum(
            1 for item in instances
            for check in item["checks"] if check["verdict"] == "issue")
        result = self.check()["versions"]["a"]
        self.assertEqual(result["problem_count"], len(issue_instance_ids))
        self.assertLess(len(issue_instance_ids), total_issue_checks)

    def test_full_partial_and_excluded_have_distinct_scoring_semantics(self):
        version = self.review["versions"]["b"]
        version["layered_review"]["checks"][0]["verdict"] = "unassessed"
        version["layered_review"]["checks"][0]["reason"] = ""
        version["layered_review"]["checks"][0]["observation_refs"] = []
        self.save()
        with self.assertRaisesRegex(ValueError, "unassessed"):
            self.check()
        version["status"] = "partial"
        self.save()
        self.assertIsNone(self.check()["versions"]["b"]["score"])
        version["status"] = "excluded"
        self.save()
        with self.assertRaisesRegex(ValueError, "need a reason"):
            self.check()
        version["exclusion_reason"] = "合成的非有效回复示例"
        self.save()
        result = self.check(require_complete=True)
        self.assertEqual(result["valid_samples"], 1)
        self.assertIsNone(result["versions"]["b"]["score"])

    def test_word_zero_hits_is_issue_after_completed_lookup_not_clear(self):
        decision = self.review["versions"]["a"]["terms"][0]
        decision.update(verdict="clear", observation_refs=[])
        self.save()
        with self.assertRaisesRegex(ValueError, "Term verdict conflicts"):
            self.check()

    def test_source_calibration_is_scoped_to_concept_and_sense(self):
        config = read_json(self.root / "case.json")
        config["calibrations_file"] = "calibrations.json"
        write_json(self.root / "case.json", config)
        entry = {"concept": "锁范围", "sense": "另一义项", "familiar": True, "source": "合成读者反馈"}
        write_json(self.root / "calibrations.json", {"entries": [entry]})
        prepare_case(self.root, force=True)
        self.rebind()
        self.assertEqual(self.check()["versions"]["a"]["score"], 72)
        entry["sense"] = self.review["versions"]["a"]["terms"][0]["sense"]
        write_json(self.root / "calibrations.json", {"entries": [entry]})
        prepare_case(self.root, force=True)
        self.rebind()
        with self.assertRaisesRegex(ValueError, "Term verdict conflicts"):
            self.check()

    def test_agent_outputs_cannot_be_familiarity_sources(self):
        config = read_json(self.root / "case.json")
        config["sources"][0]["level"] = "E5"
        write_json(self.root / "case.json", config)
        with self.assertRaisesRegex(ValueError, "E5 is forbidden"):
            prepare_case(self.root, force=True)

    def test_report_does_not_rerun_candidate_engines_or_models(self):
        output = self.root / "report.html"
        with patch("plaineval.workflow.structural_candidates", side_effect=AssertionError("rerun")), \
             patch("plaineval.workflow.parse_dependencies", side_effect=AssertionError("model")):
            write_report(self.root, output, inventory=self.inventory())
        parser = ReportLinks()
        parser.feed(output.read_text(encoding="utf-8"))
        self.assertTrue(set(parser.links) <= parser.ids)
        self.assertEqual(parser.cards, ["observation-a-1", "observation-a-2", "observation-a-3"])

    def test_report_escapes_original_text_and_renders_pending_without_score(self):
        (self.root / "b.md").write_text('<script>alert("demo")</script>\n示例文本。\n', encoding="utf-8")
        prepare_case(self.root, force=True)
        output = self.root / "pending.html"
        result = write_report(self.root, output, inventory=self.inventory())
        text = output.read_text(encoding="utf-8")
        self.assertNotIn('<script>alert("demo")', text)
        self.assertIn("&lt;script&gt;alert", text)
        self.assertIsNone(result["versions"]["b"]["score"])
        self.assertIn("不计总分", text)

    def test_cli_reports_incomplete_review_with_nonzero_exit(self):
        prepare_case(self.root, force=True)
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            self.assertEqual(main(["check", str(self.root)]), 1)
            self.assertEqual(main(["check", str(self.root), "--allow-incomplete"]), 0)
            self.assertEqual(main(["rubric"]), 0)

    def test_summary_separates_valid_average_and_common_complete_distribution(self):
        second = create_demo(Path(self.temp.name) / "second")
        config, review = read_json(second / "case.json"), read_json(second / "review.json")
        config["case_id"] = "second-case"
        write_json(second / "case.json", config)
        prepare_case(second, force=True)
        review["case_id"] = config["case_id"]
        review["prepared_sha256"] = sha256((second / "prepared.json").read_bytes())
        review["versions"]["a"]["status"] = "partial"
        review["versions"]["a"]["layered_review"]["checks"][0]["verdict"] = "unassessed"
        review["versions"]["a"]["layered_review"]["checks"][0]["reason"] = ""
        review["versions"]["a"]["layered_review"]["checks"][0]["observation_refs"] = []
        write_json(second / "review.json", review)
        output = Path(self.temp.name) / "summary"
        result = write_summary([self.root, second], output)
        totals = {item["version"]: item for item in result["versions"]}
        self.assertEqual((totals["a"]["valid_samples"], totals["b"]["valid_samples"]), (1, 2))
        self.assertEqual((totals["a"]["mean_score"], totals["b"]["mean_score"]), (72, 100))
        self.assertEqual(result["common_complete_cases"], 1)
        self.assertTrue((output / "case-002.html").is_file())
        index = (output / "index.html").read_text(encoding="utf-8")
        self.assertIn("<th>问题数</th>", index)
        with self.assertRaisesRegex(ValueError, "Duplicate case_id"):
            summarize([self.root, self.root])

    def test_outputs_cannot_overwrite_saved_responses(self):
        path = self.root / "a.md"
        original = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "must not overwrite"):
            write_report(self.root, path, inventory=self.inventory())
        self.assertEqual(path.read_bytes(), original)


class SourceUnitTests(unittest.TestCase):
    def test_progress_label_uses_matrix_action_not_embedded_completed_categories(self):
        text = "当前进展：区分已执行、已生成评分材料和已验收。"
        analyzed = analyze_row(text)
        candidate = next(item for item in analyzed["candidates"]
                         if item["rule"] == "heading-function-mismatch")
        self.assertEqual(candidate["function_contract"]["matrix_predicate"]["quote"], "区分")
        self.assertEqual(classify_clause("区分已执行、已生成评分材料和已验收")["role"], "bare_activity")
        self.assertIsNone(classify_clause("区分已执行、已验收")["aspect_marker"])
        self.assertNotIn("parallel-state-action-mix", {item["rule"] for item in analyzed["candidates"]})
        for control in ("当前进展：结果已提交，用例已补齐。",
                        "当前进展：已区分已执行、已验收。",
                        "下一步：区分已执行、已验收。",
                        "完成状态规则：区分已执行、已验收。"):
            with self.subTest(control=control):
                self.assertNotIn("heading-function-mismatch",
                                 {item["rule"] for item in analyze_row(control)["candidates"]})

    def test_exported_label_keeps_its_context_but_stops_at_the_next_label(self):
        raw = "当前进展\n：区分已执行、已生成评分材料和已验收。\n主要发现\n：说明测试结果。\n"
        analyzed = analyze_document(source_units(raw), raw=raw)
        self.assertEqual(analyzed[1]["heading"], "当前进展")
        self.assertEqual(analyzed[1]["expected_role"], "state_report")
        self.assertTrue(any(item.get("function_contract") for item in analyzed[1]["candidates"]))
        self.assertEqual(analyzed[3]["heading"], "主要发现")
        self.assertEqual(analyzed[3]["expected_role"], "unspecified")
        self.assertFalse(any(item.get("function_contract") for item in analyzed[3]["candidates"]))

    def test_source_order_repeated_sentences_short_cells_and_headings_are_preserved(self):
        raw = "# 进度\n短句。\n短句。\n| 项目 | 状态 |\n| --- | --- |\n| 示例 | 已完成 |\n"
        rows = source_units(raw)
        self.assertEqual([row["text"] for row in rows],
                         ["进度", "短句。", "短句。", "项目", "状态", "示例", "已完成"])
        self.assertEqual(len({row["start"] for row in rows}), len(rows))
        for row in rows:
            self.assertEqual(raw[row["start"]:row["end"]], row["text"])

    def test_semicolon_does_not_split_unit_and_spaces_preserve_offsets(self):
        raw = "  - 先检查；再确认。下一句！ \r\n"
        rows = source_units(raw)
        self.assertEqual([row["text"] for row in rows], ["先检查；再确认。", "下一句！"])
        for row in rows:
            self.assertEqual(raw[row["start"]:row["end"]], row["text"])


if __name__ == "__main__":
    unittest.main()
