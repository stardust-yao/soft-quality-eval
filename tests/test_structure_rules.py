"""Behavioural lock for the deterministic structural rules.

These tests pin the rules that survived cross-text validation. A change that
makes a validated rule fire on clean input, or stop firing on the documented
shape, fails here first.
"""
import unittest

from plaineval.grader import structure


def row(g, text, kind="prose"):
    return {"g": g, "text": text, "kind": kind, "heading": ""}


class BoldUnclosedTest(unittest.TestCase):
    def test_unpaired_marker_is_reported(self):
        findings = structure.rule_bold_unclosed(
            [row(1, "**本次没有取得可核实的证据。"), row(2, "以下为正文。")])
        self.assertEqual([f["rule"] for f in findings], ["bold-unclosed"])
        self.assertEqual(findings[0]["observed"]["markers"], 1)

    def test_paired_markers_are_clean(self):
        findings = structure.rule_bold_unclosed(
            [row(1, "**已登记 Task 为 0**，项目认知为 0。")])
        self.assertEqual(findings, [])

    def test_pure_marker_row_is_left_to_orphan_rule(self):
        findings = structure.rule_bold_unclosed([row(1, "**")])
        self.assertEqual(findings, [])


class OrphanMarkerTest(unittest.TestCase):
    def test_marker_only_row_is_reported(self):
        findings = structure.rule_orphan_marker([row(1, "**"), row(2, "正常正文。")])
        self.assertEqual([f["rule"] for f in findings], ["orphan-marker"])

    def test_headings_are_not_orphans(self):
        findings = structure.rule_orphan_marker([row(1, "##", kind="heading")])
        self.assertEqual(findings, [])


class HeadingWithoutBodyTest(unittest.TestCase):
    def test_empty_section_is_reported(self):
        findings = structure.rule_heading_without_body(
            [row(1, "项目日报", kind="heading"),
             row(2, "最近 24 小时新增进展", kind="heading"),
             row(3, "已核实：两份报告材料已有草稿", kind="heading")])
        self.assertEqual([f["rule"] for f in findings], ["heading-without-body"])
        self.assertEqual(findings[0]["observed"]["heading"], "最近 24 小时新增进展")

    def test_document_title_before_section_is_clean(self):
        findings = structure.rule_heading_without_body(
            [row(1, "项目日报", kind="heading"),
             row(2, "整体进展", kind="heading"),
             row(3, "当前项目仍处于范围明确阶段。")])
        self.assertEqual(findings, [])

    def test_section_with_body_is_clean(self):
        findings = structure.rule_heading_without_body(
            [row(1, "整体进展", kind="heading"), row(2, "当前项目仍处于范围明确阶段。")])
        self.assertEqual(findings, [])


class HeadingLevelTest(unittest.TestCase):
    def test_sub_entry_at_section_level_is_reported(self):
        findings = structure.rule_heading_level_mismatch(
            [row(1, "最近 24 小时新增进展", kind="heading"),
             row(2, "已核实：两份报告材料已有草稿", kind="heading")])
        self.assertEqual([f["rule"] for f in findings], ["heading-level-mismatch"])

    def test_top_level_headings_are_clean(self):
        findings = structure.rule_heading_level_mismatch(
            [row(1, "整体进展", kind="heading"),
             row(2, "风险与阻塞", kind="heading")])
        self.assertEqual(findings, [])


class ListItemTypeTest(unittest.TestCase):
    def test_sentence_mixed_into_label_list_is_reported(self):
        findings = structure.rule_list_item_type_mixed([
            row(1, "风险与阻塞", kind="heading"),
            row(2, "**评估证据不足**：缺少执行批次。"),
            row(3, "**执行状态不可量化**：当前没有登记 Task。"),
            row(4, "**若候选演示纳入本轮评估，仍有验证前置条件**：真实案例选择尚未确认。"),
        ])
        self.assertEqual([f["rule"] for f in findings], ["list-item-type-mixed"])
        self.assertIn("若候选演示纳入本轮评估", "".join(findings[0]["observed"]["sentence_items"]))

    def test_uniform_labels_are_clean(self):
        findings = structure.rule_list_item_type_mixed([
            row(1, "风险与阻塞", kind="heading"),
            row(2, "**评估证据不足**：缺少执行批次。"),
            row(3, "**执行状态不可量化**：当前没有登记 Task。"),
        ])
        self.assertEqual(findings, [])


class BrokenMarkupScopeTest(unittest.TestCase):
    def test_broken_section_is_skipped_by_label_rules(self):
        rows = [
            row(1, "整体进展", kind="heading"),
            row(2, "**目前可确认项目范围已建立，但还不足以判断完成度。"),
            row(3, "**"),
            row(4, "本次状态显示：**已登记 Task 为 0**，项目认知为 0。"),
            row(5, "该状态只代表登记情况，**不代表团队没有开展测试**。"),
        ]
        sections = {s["heading"]: s["status"] for s in structure.label_groups(rows)}
        self.assertEqual(sections["整体进展"], "broken_markup")
        self.assertEqual(structure.rule_list_item_type_mixed(rows), [])


class EnumParallelTest(unittest.TestCase):
    def test_mixed_enumeration_is_reported(self):
        findings = structure.rule_enum_parallel_form(
            [row(1, "真实案例选择、与旧演示去重、原件写回是否跑通尚未确认。")])
        self.assertEqual([f["rule"] for f in findings], ["enum-parallel-form"])

    def test_uniform_enumeration_is_clean(self):
        findings = structure.rule_enum_parallel_form(
            [row(1, "缺少可追溯的执行批次、版本与环境、评分证据。")])
        self.assertEqual(findings, [])


class ZeroScopeTest(unittest.TestCase):
    def test_three_zeros_without_scope_is_reported(self):
        findings = structure.rule_zero_without_scope(
            [row(1, "已登记 Task 为 0，项目认知为 0，正式发布成果为 0。")])
        self.assertEqual([f["rule"] for f in findings], ["zero-without-scope"])

    def test_zero_with_scope_is_clean(self):
        findings = structure.rule_zero_without_scope(
            [row(1, "本轮已登记 Task 为 0，项目认知为 0，正式发布成果为 0。")])
        self.assertEqual(findings, [])


class DisabledRulesTest(unittest.TestCase):
    def test_disabled_rules_are_not_active(self):
        active = {rule.__name__ for rule in structure.RULES}
        disabled = {rule.__name__ for rule in structure.DISABLED}
        self.assertFalse(active & disabled)
        for name in ("rule_number_without_role", "rule_time_marker_conflict",
                     "rule_connective_pair_incomplete", "rule_clause_missing_predicate"):
            self.assertIn(name, disabled)
            self.assertNotIn(name, active)


class CleanDocumentTest(unittest.TestCase):
    def test_well_formed_document_yields_nothing(self):
        rows = [
            row(1, "项目日报", kind="heading"),
            row(2, "整体进展", kind="heading"),
            row(3, "本次登记情况如下。"),
            row(4, "风险与阻塞", kind="heading"),
            row(5, "**评估证据不足**：缺少执行批次。"),
        ]
        self.assertEqual(structure.analyze_document(rows), [])


if __name__ == "__main__":
    unittest.main()
