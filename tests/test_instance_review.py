import copy
import base64
import gzip
import json
import re
import tempfile
import unittest
from pathlib import Path

from plaineval.demo import create_demo
from plaineval.rubric.instance import span, synchronize, validate, contract as instance_contract
from plaineval.report.review import validate_review
from plaineval.workflow import read_json, write_json
from plaineval.rubric.layered import (audit_html, contract as layered_contract,
                                     REGISTER_INDICATORS, upgrade_catalog)
from plaineval.workflow_cli import main
from plaineval.workflow import sha256


class InstanceReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = create_demo(Path(self.temp.name) / "case")
        self.review = read_json(self.root / "review.json")
        self.prepared = read_json(self.root / "prepared.json")

    def test_global_56_passes_do_not_substitute_for_occurrence_inventory(self):
        self.review["versions"]["b"].pop("instance_review")
        write_json(self.root / "review.json", self.review)
        with self.assertRaisesRegex(ValueError, "missing mandatory occurrence"):
            validate_review(self.root, require_complete=True)

    def legacy_review(self):
        review = copy.deepcopy(self.review)
        for version in review["versions"].values():
            version["layered_review"].update(layered_contract("four-level-context-v1"))
            version["instance_review"].update(instance_contract("occurrence-context-v1"))
            for audit in (version["layered_review"], *version["instance_review"]["instances"]):
                audit["checks"] = [c for c in audit["checks"] if c["id"] not in REGISTER_INDICATORS]
        return review

    def test_explicit_catalog_upgrade_preserves_old_judgments_but_reopens_new_indicators(self):
        prepared = copy.deepcopy(self.prepared)
        prepared["layered_review_contract"] = layered_contract("four-level-context-v1")
        prepared["instance_review_contract"] = instance_contract("occurrence-context-v1")
        write_json(self.root / "prepared.json", prepared)
        original_prepared = (self.root / "prepared.json").read_bytes()
        review = self.legacy_review()
        review["prepared_sha256"] = sha256(original_prepared)
        write_json(self.root / "review.json", review)
        original_review = (self.root / "review.json").read_bytes()
        validate_review(self.root, require_complete=True)
        self.assertEqual(main(["instances", str(self.root), "--upgrade-catalog"]), 0)
        updated = read_json(self.root / "review.json")
        self.assertEqual((self.root / "prepared.json").read_bytes(), original_prepared)
        archives = list(self.root.glob("review-before-catalog-*.json"))
        self.assertEqual(len(archives), 1)
        self.assertEqual(archives[0].read_bytes(), original_review)
        for side, version in updated["versions"].items():
            self.assertEqual(version["status"], "partial")
            for check in version["layered_review"]["checks"]:
                if check["id"] in REGISTER_INDICATORS:
                    self.assertEqual(check["verdict"], "unassessed")
                else:
                    previous = next(c for c in review["versions"][side]["layered_review"]["checks"]
                                    if c["id"] == check["id"])
                    self.assertEqual(check, previous)
            new_checks = [c for i in version["instance_review"]["instances"] for c in i["checks"]
                          if c["id"] in REGISTER_INDICATORS]
            self.assertTrue(new_checks)
            self.assertTrue(all(c["verdict"] == c["applicability"] == "unassessed" for c in new_checks))
        result = validate_review(self.root)
        self.assertTrue(all(v["score"] is None for v in result["versions"].values()))
        with self.assertRaisesRegex(ValueError, "pending or partial"):
            validate_review(self.root, require_complete=True)

    def test_new_preparation_cannot_use_legacy_passes_to_omit_register_checks(self):
        write_json(self.root / "review.json", self.legacy_review())
        with self.assertRaisesRegex(ValueError, "required catalog"):
            validate_review(self.root, require_complete=True)

    def test_one_side_can_upgrade_without_rewriting_the_other_side(self):
        prepared = copy.deepcopy(self.prepared)
        prepared["layered_review_contract"] = layered_contract("four-level-context-v1")
        prepared["instance_review_contract"] = instance_contract("occurrence-context-v1")
        write_json(self.root / "prepared.json", prepared)
        review = self.legacy_review()
        review["prepared_sha256"] = sha256((self.root / "prepared.json").read_bytes())
        review["layered_review_contract"] = prepared["layered_review_contract"]
        review["instance_review_contract"] = prepared["instance_review_contract"]
        saved_b = copy.deepcopy(review["versions"]["b"])
        a = review["versions"]["a"]
        a["layered_review"] = upgrade_catalog(a["layered_review"])
        a["instance_review"] = synchronize(
            prepared["versions"]["a"], a["layered_review"], a["instance_review"], upgrade=True)
        a["status"] = "partial"
        review["version_review_contracts"] = {
            "a": {"layered_review_contract": layered_contract(),
                  "instance_review_contract": instance_contract()}}
        write_json(self.root / "review.json", review)
        result = validate_review(self.root)
        self.assertIsNone(result["versions"]["a"]["score"])
        self.assertEqual(result["versions"]["b"]["status"], "full")
        self.assertEqual(read_json(self.root / "review.json")["versions"]["b"], saved_b)
        with self.assertRaisesRegex(ValueError, "pending or partial"):
            validate_review(self.root, require_complete=True)

    def test_per_side_override_cannot_downgrade_a_current_preparation(self):
        review = self.legacy_review()
        review["version_review_contracts"] = {
            "a": {"layered_review_contract": layered_contract("four-level-context-v1"),
                  "instance_review_contract": instance_contract("occurrence-context-v1")}}
        write_json(self.root / "review.json", review)
        with self.assertRaisesRegex(ValueError, "Cannot downgrade"):
            validate_review(self.root)

    def test_per_side_override_rejects_unknown_sides_and_catalog_hashes(self):
        for declared in ({"missing": {"layered_review_contract": layered_contract()}},
                         {"a": {"instance_review_contract": {
                             **instance_contract(), "catalog_sha256": "wrong"}}}):
            with self.subTest(declared=declared):
                review = copy.deepcopy(self.review)
                review["version_review_contracts"] = declared
                write_json(self.root / "review.json", review)
                with self.assertRaises(ValueError):
                    validate_review(self.root)

    def test_each_register_indicator_requires_global_and_occurrence_judgments(self):
        for key in sorted(REGISTER_INDICATORS):
            for scope in ("global", "occurrence"):
                with self.subTest(indicator=key, scope=scope):
                    review = copy.deepcopy(self.review)
                    version = review["versions"]["b"]
                    checks = (version["layered_review"]["checks"] if scope == "global" else
                              [c for i in version["instance_review"]["instances"] for c in i["checks"]])
                    check = next(c for c in checks if c["id"] == key)
                    check.update(verdict="unassessed", observation_refs=[])
                    write_json(self.root / "review.json", review)
                    with self.assertRaisesRegex(ValueError, "unassessed"):
                        validate_review(self.root, require_complete=True)

    def test_audit_page_reports_real_completion_and_preserves_lazy_instance_details(self):
        sides = self.review["versions"]
        audits = {k: v["layered_review"] for k, v in sides.items()}
        occurrences = {k: v["instance_review"] for k, v in sides.items()}
        page = audit_html("demo", self.prepared, audits, {k: [] for k in sides}, occurrences)
        self.assertIn("逐实例状态：已完成", page)
        self.assertNotIn("逐实例状态：未完成", page)
        data = re.search(r'id="instance-data-a">([^<]+)</script>', page).group(1)
        decoded = json.loads(gzip.decompress(base64.b64decode(data)))
        source = occurrences["a"]["instances"][0]
        saved = decoded["instances"][0]
        self.assertEqual(saved["id"], source["id"])
        self.assertEqual(saved["checks"][0][:4], [
            source["checks"][0][k] for k in ("id", "verdict", "reason", "observation_refs")])
        self.assertEqual(decoded["discovery"], occurrences["a"]["discovery"])
        occurrences["b"]["discovery"][0]["searches"]["P4"]["status"] = "unassessed"
        page = audit_html("demo", self.prepared, audits, {k: [] for k in sides}, occurrences)
        self.assertIn("逐实例状态：未完成", page)

    def test_missing_repeated_occurrence_and_borrowed_evidence_are_rejected(self):
        version = self.prepared["versions"]["a"]
        judged = self.review["versions"]["a"]
        audit = judged["instance_review"]
        observations = {o["id"]: o for o in judged["observations"]}
        repeated = [i for i in audit["instances"] if i["level"] == "word"
                    and i["locations"][0]["g"] == 4 and i["locations"][0]["quote"] == "锁"]
        self.assertEqual(len(repeated), 2)
        removed = copy.deepcopy(audit)
        removed["instances"] = [i for i in removed["instances"] if i["id"] != repeated[1]["id"]]
        with self.assertRaisesRegex(ValueError, "missing or extra"):
            validate(removed, version, judged["layered_review"], observations, complete=True)
        borrowed = copy.deepcopy(audit)
        target = next(i for i in borrowed["instances"] if i["id"] == repeated[1]["id"])
        target["checks"][0]["evidence"] = repeated[0]["locations"]
        with self.assertRaisesRegex(ValueError, "this occurrence"):
            validate(borrowed, version, judged["layered_review"], observations, complete=True)

    def test_unknown_applicability_or_discovery_blocks_full_and_preserves_partial(self):
        for field in ("applicability", "discovery"):
            with self.subTest(field=field):
                review = copy.deepcopy(self.review)
                audit = review["versions"]["b"]["instance_review"]
                if field == "applicability":
                    audit["instances"][0]["checks"][0]["applicability"] = "unassessed"
                else:
                    audit["discovery"][0]["searches"]["P4"]["status"] = "unassessed"
                write_json(self.root / "review.json", review)
                with self.assertRaisesRegex(ValueError, "applicability|unassessed discovery"):
                    validate_review(self.root)
        review["versions"]["b"]["status"] = "partial"
        write_json(self.root / "review.json", review)
        self.assertIsNone(validate_review(self.root)["versions"]["b"]["score"])

    def test_synchronization_never_judges_and_keeps_unchanged_decisions(self):
        judged = self.review["versions"]["b"]
        version = self.prepared["versions"]["b"]
        audit = synchronize(version, judged["layered_review"])
        self.assertTrue(all(c["verdict"] == "unassessed" for i in audit["instances"] for c in i["checks"]))
        self.assertEqual(synchronize(version, judged["layered_review"], judged["instance_review"]),
                         judged["instance_review"])
        audit["discovery"][0]["words"].pop()
        audit = synchronize(version, judged["layered_review"], audit)
        with self.assertRaisesRegex(ValueError, "every lexical character"):
            validate(audit, version, judged["layered_review"], {})

    def test_new_structure_reopens_discovery_and_affected_sentence_judgments(self):
        judged = self.review["versions"]["b"]
        audit = copy.deepcopy(judged["instance_review"])
        row = audit["discovery"][1]
        row["phrases"].append({"id": "new-phrase", "kind": "phrase",
                               "locations": row["locations"], "analysis": None})
        with self.assertRaisesRegex(ValueError, "inventory changed"):
            validate(audit, self.prepared["versions"]["b"], judged["layered_review"], {})
        audit = synchronize(self.prepared["versions"]["b"], judged["layered_review"], audit)
        row = audit["discovery"][1]
        self.assertTrue(all(s["status"] == "unassessed" for s in row["searches"].values()))
        sentence = next(i for i in audit["instances"] if i["id"] == "s:s2")
        self.assertTrue(all(c["verdict"] == "unassessed" for c in sentence["checks"]))
        untouched = next(i for i in audit["instances"] if i["id"] == "s:s1")
        self.assertTrue(all(c["verdict"] == "clear" for c in untouched["checks"]))

    def test_different_actions_can_be_legitimate_coordination_with_local_analysis(self):
        version = {"units": [{"g": 1, "text": "你可以说不或离开。"}]}
        layered = {"boundaries_confirmed": True, "passages": [{
            "id": "p1", "sentences": [{"id": "s1", "unit_ids": [1]}]}]}
        audit = synchronize(version, layered)
        row = audit["discovery"][0]
        row["phrases"] = [{
            "id": "choice", "kind": "coordination", "locations": [span(version["units"][0], 3, 8)],
            "analysis": {
                "members": [
                    {"locations": [span(version["units"][0], 3, 5)], "predicate": "说",
                     "arguments": "主语你；内容不", "function": "表示拒绝的可选行动"},
                    {"locations": [span(version["units"][0], 6, 8)], "predicate": "离开",
                     "arguments": "主语你；此处不要求特定地点", "function": "离开现场的可选行动"}],
                "shared_scope": "你和可以共同支配两项动作，无完成状态断言。",
                "connection": "或列举两种选择；言说与位移动作不同不妨碍本句并列。",
                "context_recovery": "当前表达的是允许选择，不把一项理解为另一项的验收前提。"}}]
        audit = synchronize(version, layered, audit)
        for search in row["searches"].values():
            search.update(status="complete", reason="已逐字读句，识别两个共享情态的选择项。")
        # synchronize copies discovery; use its current records.
        audit["discovery"][0]["searches"] = row["searches"]
        for item in audit["instances"]:
            for check in item["checks"]:
                check.update(applicability="applicable", verdict="clear",
                             reason="该选择表达的动作、对象与共享许可范围明确。",
                             evidence=[span(version["units"][0])])
        self.assertEqual(validate(audit, version, layered, {}, complete=True), 0)
        phrase = next(i for i in audit["instances"] if i["level"] == "phrase")
        phrase["analysis"] = None
        audit["discovery"][0]["phrases"][0]["analysis"] = None
        audit = synchronize(version, layered, audit)
        phrase = next(i for i in audit["instances"] if i["level"] == "phrase")
        phrase["checks"][0].update(applicability="applicable", verdict="clear",
                                  reason="对象未展开，不能放行。", evidence=phrase["locations"])
        with self.assertRaisesRegex(ValueError, "expand coordination"):
            validate(audit, version, layered, {}, complete=True)


if __name__ == "__main__":
    unittest.main()
