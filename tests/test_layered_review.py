import copy
import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from plaineval.demo import create_demo
from plaineval.report.review import validate_review
from plaineval.workflow import read_json, sha256, write_json
from plaineval.rubric.layered import INDICATORS, methodology_html
from plaineval.rubric.indicators import RUBRICS
from plaineval.workflow_cli import main


class LayeredReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = create_demo(Path(self.temp.name) / "case")
        self.review = read_json(self.root / "review.json")

    def save(self, review):
        write_json(self.root / "review.json", review)

    def test_method_page_and_rubric_export_explain_every_indicator_without_claiming_automation(self):
        page = methodology_html()
        rows = re.findall(r'<td data-rubric="([^"]+)" data-judgment-mode="human">(.*?)</td>', page, re.S)
        self.assertEqual(len(rows), len(INDICATORS))
        self.assertEqual({key for key, _ in rows}, set(INDICATORS))
        for key, content in rows:
            with self.subTest(indicator=key):
                for label in ("核验对象与操作", "通过", "不通过", "不适用", "未完成",
                              "人工判题伪表达式（不执行）", "实际实现", "#code-gates"):
                    self.assertIn(label, content)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["rubric"]), 0)
        exported = json.loads(output.getvalue())["layered_review"]["indicators"]
        for key, content in rows:
            self.assertEqual(exported[key]["rubric"]["expression_kind"],
                             "人工判题伪表达式，不是已实现的自动判错代码")
            self.assertIn(exported[key]["rubric"]["clear"], content)
        self.assertIn("处理口径是操作而非材料", exported["D1.2"]["rubric"]["issue"])

    def test_missing_or_empty_indicator_rule_blocks_method_publication(self):
        with patch.dict(RUBRICS, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "own adjudication rubric"):
                methodology_html()
        key = next(iter(RUBRICS))
        with patch.dict(RUBRICS, {key: ("", *RUBRICS[key][1:])}):
            with self.assertRaisesRegex(ValueError, "incomplete adjudication rubric"):
                methodology_html()

    def test_new_full_review_requires_layered_analysis_and_each_relationship(self):
        for mutation, message in (
            (lambda a: a.pop("layered_review"), "missing mandatory"),
            (lambda a: a["layered_review"]["checks"].pop(), "indicator coverage"),
            (lambda a: a["layered_review"]["checks"][-1].update(
                verdict="unassessed", observation_refs=[]), "unassessed indicators"),
        ):
            with self.subTest(message=message):
                review = copy.deepcopy(self.review)
                mutation(review["versions"]["a"])
                self.save(review)
                with self.assertRaisesRegex(ValueError, message):
                    validate_review(self.root, require_complete=True)

    def test_word_evidence_must_be_in_its_declared_sentence_and_passage(self):
        review = copy.deepcopy(self.review)
        evidence = review["versions"]["a"]["layered_review"]["checks"][0]["evidence"][0]
        evidence["sentence_id"] = "s1"
        self.save(review)
        with self.assertRaisesRegex(ValueError, "complete sentence and passage"):
            validate_review(self.root)

    def test_fragment_partition_cannot_omit_or_duplicate_source_content(self):
        for duplicate in (True, False):
            with self.subTest(duplicate=duplicate):
                review = copy.deepcopy(self.review)
                sentences = review["versions"]["a"]["layered_review"]["passages"][0]["sentences"]
                if duplicate:
                    sentences[-1]["unit_ids"].append(1)
                else:
                    sentences.pop()
                self.save(review)
                with self.assertRaisesRegex(ValueError, "cover every source unit"):
                    validate_review(self.root)

    def test_clear_and_not_applicable_cannot_replace_evidence_with_generic_text(self):
        for verdict in ("clear", "not_applicable"):
            with self.subTest(verdict=verdict):
                review = copy.deepcopy(self.review)
                check = review["versions"]["a"]["layered_review"]["checks"][0]
                check.update(verdict=verdict, reason="已检查全文。", evidence=[])
                self.save(review)
                with self.assertRaisesRegex(ValueError, "original context evidence"):
                    validate_review(self.root)

    def test_legacy_preparation_is_not_silently_claimed_to_have_layered_coverage(self):
        path = self.root / "prepared.json"
        prepared = read_json(path)
        prepared.pop("layered_review_contract")
        prepared.pop("instance_review_contract")
        write_json(path, prepared)
        for version in self.review["versions"].values():
            version.pop("layered_review")
            version.pop("instance_review")
        self.review["prepared_sha256"] = sha256(path.read_bytes())
        self.save(self.review)
        self.assertIsNone(validate_review(self.root)["versions"]["a"]["score"])


if __name__ == "__main__":
    unittest.main()
