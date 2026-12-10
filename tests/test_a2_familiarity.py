import json
import tempfile
import unittest
from pathlib import Path

from plaineval.grader.familiarity import classify_candidate, run, summarize


class TwoStageFamiliarityTests(unittest.TestCase):
    def test_project_absence_is_unfamiliar_not_pending(self):
        label = classify_candidate("控制实验", {"E1": False, "E2": False, "E3": False, "E4": False})
        self.assertEqual(label, "未解释陌生")
        result = summarize([{"concept": "控制实验", "classification": label}])
        self.assertEqual(result["未解释清单"], ["控制实验"])
        self.assertNotIn("证据不足", result)

    def test_familiar_calibration_excludes_candidate_on_next_screen(self):
        correction = {"concept": "显著性判断", "familiar": True, "source": "用户明确纠正"}
        self.assertEqual(classify_candidate("显著性判断", {}, calibration=correction), "人工校准熟悉")
        self.assertEqual(classify_candidate("显著性判断", {}), "未解释陌生")
        with self.assertRaises(ValueError):
            classify_candidate("控制实验", {}, calibration=correction)

    def test_project_hits_explanation_and_negative_calibration(self):
        self.assertEqual(classify_candidate("基线", {"E3": True}), "项目资料已用")
        self.assertEqual(classify_candidate("通用词", {}, general_candidate=False), "通用词，非候选")
        correction = {"concept": "收口", "familiar": False, "source": "用户明确反馈"}
        self.assertEqual(classify_candidate("收口", {"E3": True}, calibration=correction),
                         "读者确认不熟悉，原文未充分解释")
        self.assertEqual(classify_candidate("收口", {"E4": True}, calibration=correction), "正文已有解释或线索")

    def test_legacy_unmatched_labels_no_longer_silently_exempt(self):
        result = summarize([{"concept": word, "classification": label}
                            for word, label in zip(("甲", "乙", "丙"), ("证据不足", "待查", "材料缺失"))])
        self.assertEqual(result["未解释陌生概念数"], 3)
        self.assertNotIn("证据不足", result)

    def test_persistent_project_correction_is_consumed_on_next_run(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ("inventory.json", "judgments.json", "calibrations.json")]
            values = [
                [["置信区间", "置信区间"]],
                [{"concept": "置信区间", "classification": "证据不足", "evidence": {}}],
                {"entries": [{"concept": "置信区间", "familiar": True, "source": "用户明确纠正"}]},
            ]
            for path, value in zip(paths, values):
                path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(run("置信区间", *map(str, paths[:2]))["未解释清单"], ["置信区间"])
            corrected = run("置信区间", *map(str, paths))
            self.assertFalse(corrected["未解释清单"])
            self.assertEqual(corrected["豁免数"], 1)

    def test_explicit_unfamiliarity_can_override_project_usage_not_explanation(self):
        result = summarize([{"concept": "收口", "classification": "读者确认不熟悉，原文未充分解释",
                             "evidence": {"E3": True}}])
        self.assertFalse(result["证据矛盾"])
        self.assertEqual(result["未解释清单"], ["收口"])


if __name__ == "__main__":
    unittest.main()
