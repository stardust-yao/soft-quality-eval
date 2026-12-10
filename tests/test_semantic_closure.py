"""Engine/control-flow fixtures only: these tests do not call a real model."""
import copy
import json
import unittest
from unittest.mock import patch

from plaineval.rubric.indicators import RUBRICS, rubric
from plaineval.rubric.layered import INDICATORS
from plaineval.rubric.closure import (
    FIELD_SCHEMA, REVISION, ROUTES, run_document, seed_document, subset_request)


def span(text, start=0, end=None):
    end = len(text) if end is None else end
    return {"start": start, "end": end, "quote": text[start:end]}


def obj(text, oid="p", level="phrase", start=0, end=None, contexts=(), **extra):
    return {"id": oid, "level": level, "locations": [span(text, start, end)],
            "context_ids": list(contexts), "syntax": {}, **extra}


def unknown():
    return {"state": "unknown", "reason": "Fixture has no completed semantic analysis.",
            "evidence": [], "items": []}


def reviewed(loc, *items):
    return {"state": "reviewed", "reason": "Fixture explicitly reviews this semantic family.",
            "evidence": [loc], "items": list(items)}


def selection(loc, actual="activity", allowed="activity"):
    return reviewed(loc, {"predicate": "执行", "role": "object",
                          "actual_types": [actual], "allowed_types": [allowed],
                          "evidence": [loc]})


def relation(loc, realization="expressed", required="nominal-label",
             expressed="nominal-label", licensing=(), *, match=None):
    if match is None:
        match = ("not_applicable" if realization == "missing" else
                 "unknown" if realization == "ambiguous" else "equivalent")
    return reviewed(loc, {"source": "recommendation", "target": "plan",
                          "required_relation": required, "expressed_relation": expressed,
                          "realization": realization, "licensing_evidence": list(licensing),
                          "relation_match": match,
                          "realization_reason": "Source-bound fixture analysis of the annotated relation.",
                          "evidence": [loc]})


def bind(loc, realization, candidates=(), licensing=(), required=True):
    return reviewed(loc, {"role": "agent", "required": required,
                          "realization": realization,
                          "candidates": [{"referent": value, "evidence": [evidence]}
                                         for value, evidence in candidates],
                          "licensing_evidence": list(licensing), "evidence": [loc]})


def familiarity(loc, concept, paths=()):
    return reviewed(loc, {
        "concept": concept, "reader_basis": "familiar", "explanation": "not_needed",
        "reader_context_paths": list(paths), "reader_evidence": [],
        "explanation_evidence": [], "evidence": [loc]})


def find(audit, oid, key):
    return next(c for c in audit["checks"]
                if (c["object_id"], c["indicator_id"]) == (oid, key))


class FixtureModel:
    """Return structured fixture facts; no semantic inference is performed."""

    def __init__(self, facts=None, verdict="unassessed", evidence=None):
        self.facts = facts or {}
        self.verdict = verdict
        self.evidence = evidence
        self.requests = []

    def __call__(self, request):
        self.requests.append(copy.deepcopy(request))
        if request["phase"] == "extract":
            return {"annotations": [
                {"object_id": item["object_id"],
                 "fields": {name: copy.deepcopy(
                     self.facts.get(item["object_id"], {}).get(name, unknown()))
                            for name in item["required_fields"]}}
                for item in request["items"]]}
        decisions = []
        for item in request["items"]:
            loc = item["object"]["locations"][0]
            evidence = self.evidence
            if evidence is None:
                evidence = [] if self.verdict == "unassessed" else [
                    span(request["source"]["text"], loc["start"], loc["end"])]
            for check in item["checks"]:
                decisions.append({
                    "object_id": check["object_id"], "indicator_id": check["indicator_id"],
                    "verdict": self.verdict, "reason": "Explicit fixture judgment, not a real model result.",
                    "evidence": copy.deepcopy(evidence)})
        return {"decisions": decisions}

    def judged_pairs(self):
        return {(check["object_id"], check["indicator_id"])
                for request in self.requests if request["phase"] == "judge"
                for item in request["items"] for check in item["checks"]}


class SemanticClosureTests(unittest.TestCase):
    def test_fixed_fact_schema_and_explicit_exhaustive_routes(self):
        self.assertEqual(len(INDICATORS), 59)
        self.assertEqual(set(ROUTES), set(INDICATORS))
        self.assertEqual(set(FIELD_SCHEMA["properties"]), {
            "readings", "selection", "bindings", "relations", "explanations"})
        self.assertEqual(sum(value != "model" for value in ROUTES.values()), 7)
        self.assertEqual(set(ROUTES.values()), {
            "model", "competing_readings", "selection_compatibility",
            "required_binding", "relation_realization", "explanation", "endpoint_combination"})
        json.dumps(FIELD_SCHEMA, ensure_ascii=False, allow_nan=False)

    def test_seed_preserves_unicode_offsets_original_objects_and_source(self):
        text = "😀\r\n建议方案。"
        objects = [obj(text, start=3, end=7, syntax={"tag": "NP", "tokens": ["建议", "方案"]})]
        original = copy.deepcopy(objects)
        document = seed_document(text, objects)
        self.assertEqual(document["source"]["text"], text)
        self.assertEqual(document["source"]["id"], "A")
        self.assertEqual(document["revision"], REVISION)
        self.assertEqual(document["schema_revision"], REVISION)
        self.assertEqual(document["objects"][0]["locations"], [span(text, 3, 7)])
        self.assertEqual(objects, original)
        self.assertTrue(all(family["state"] == "unknown"
                            for family in document["objects"][0]["fields"].values()))
        audit = run_document(document)
        self.assertEqual(audit["objects"][0]["syntax"], objects[0]["syntax"])
        self.assertEqual(audit["unassessed_checks"], audit["expected_checks"])
        self.assertEqual(audit["status"], "partial")
        self.assertTrue(audit["model_failures"])
        self.assertFalse(any(c["verdict"] == "clear" for c in audit["checks"]))

    def test_seed_rejects_bad_inventory_without_changing_caller(self):
        text = "词组上下文"
        mutations = (
            lambda items: items.append(copy.deepcopy(items[0])),
            lambda items: items[0]["locations"].append(copy.deepcopy(items[0]["locations"][0])),
            lambda items: items[0]["locations"][0].update(quote="不存在"),
            lambda items: items[0]["locations"][0].update(start=True),
            lambda items: items[0]["locations"][0].update(end=99),
            lambda items: items[0]["locations"][0].update(start=2, end=2, quote=""),
            lambda items: items[0].update(id=" "),
            lambda items: items[0].update(level="source-unit"),
            lambda items: items[0].update(context_ids=["absent"]),
            lambda items: items[0].update(context_ids=["p"]),
            lambda items: items[0].update(context_ids=["s", "s"]),
            lambda items: items[0].update(syntax=[]),
            lambda items: items[0].update(syntax={"bad": float("nan")}),
            lambda items: items[0].update(syntax={1: "not a JSON key"}),
            lambda items: items[0].update(relation="R1"),
            lambda items: items[0].update(level="relationship"),
            lambda items: items[0].update(level="relationship", relation="R7"),
        )
        for index, mutate in enumerate(mutations):
            with self.subTest(index=index):
                items = [obj(text, end=2), obj(text, "s", "sentence")]
                mutate(items)
                with self.assertRaises((ValueError, TypeError)):
                    seed_document(text, items)

    def test_distinct_overlapping_constituent_locations_are_preserved(self):
        text = "词组上下文"
        item = obj(text, end=2)
        item["locations"].append(span(text, 1, 4))
        document = seed_document(text, [item])
        self.assertEqual(document["objects"][0]["locations"], item["locations"])

    def test_every_level_and_only_matching_relationship_routes_make_59_checks(self):
        text = "测试。"
        items = [obj(text, level, level) for level in ("word", "phrase", "sentence", "passage")]
        items += [obj(text, f"r{i}", "relationship", relation=f"R{i}") for i in range(1, 7)]
        model = FixtureModel(verdict="clear")
        audit = run_document(seed_document(text, items), model, 5)
        self.assertEqual({item["id"] for item in audit["objects"]}, {item["id"] for item in items})
        self.assertEqual(audit["expected_checks"], 59)
        self.assertEqual(audit["recorded_checks"], 59)
        self.assertEqual(audit["unassessed_checks"], 0)
        self.assertEqual(audit["status"], "complete")
        self.assertFalse(audit["semantic_judgments_are_gold"])
        self.assertIn("not discovery completeness", audit["completion_scope"])
        self.assertEqual({c["indicator_id"] for c in audit["checks"]}, set(INDICATORS))
        for i in range(1, 7):
            self.assertTrue(all(c["indicator_id"].startswith(f"R{i}.")
                                for c in audit["checks"] if c["object_id"] == f"r{i}"))
        for counts in audit["coverage"]["by_indicator"].values():
            self.assertEqual(counts, {"expected": 1, "unassessed": 0})

    def test_unannotated_phrase_automatically_extracts_and_reruns_issue_without_rejudging(self):
        text = "执行范围"
        loc = span(text)
        model = FixtureModel({"p": {"selection": selection(loc, "boundary", "activity")}})
        document = seed_document(text, [obj(text)])
        audit = run_document(document, model)
        check = find(audit, "p", "P1.1")
        self.assertEqual(check["verdict"], "issue")
        self.assertEqual(check["execution_mode"], "code_after_extract")
        self.assertEqual(check["execution_trace"], [
            "code:unassessed", "extract:accepted", "code:issue"])
        self.assertNotIn(("p", "P1.1"), model.judged_pairs())
        self.assertIn(("p", "P1.2"), model.judged_pairs())
        self.assertEqual(find(audit, "p", "P1.2")["execution_mode"], "model_fallback")
        self.assertEqual(document["objects"][0]["fields"]["selection"]["state"], "unknown")
        self.assertEqual(audit["status"], "partial")

    def test_genuine_typed_clear_and_nominal_label_do_not_imply_other_criteria_clear(self):
        text = "建议方案：先复盘，再改进。"
        loc = span(text, 0, 4)
        model = FixtureModel({"p": {
            "selection": selection(loc, "plan", "plan"),
            "relations": relation(loc),
        }})
        audit = run_document(seed_document(text, [obj(text, end=4)]), model)
        for key in ("P1.1", "P1.2"):
            self.assertEqual(find(audit, "p", key)["verdict"], "clear")
            self.assertNotIn(("p", key), model.judged_pairs())
        self.assertEqual(find(audit, "p", "P5.1")["verdict"], "unassessed")
        self.assertEqual(audit["status"], "partial")

    def test_required_role_recovered_from_actual_linked_context_is_clear(self):
        text = "甲负责此事。已提交。"
        antecedent, ellipsis = span(text, 0, 5), span(text, 6, 9)
        items = [obj(text, "s", "sentence", 6, 9, contexts=["ctx"]),
                 obj(text, "ctx", "sentence", 0, 6)]
        document = seed_document(text, items)
        document["objects"][0]["fields"]["bindings"] = bind(
            ellipsis, "licensed_ellipsis", [("甲", antecedent)], [antecedent])
        model = FixtureModel()
        audit = run_document(document, model)
        check = find(audit, "s", "S2.1")
        self.assertEqual(check["verdict"], "clear")
        self.assertEqual(check["execution_mode"], "code")
        self.assertIn(antecedent, check["evidence"])
        self.assertNotIn(("s", "S2.1"), model.judged_pairs())

    def test_missing_and_competing_bindings_are_issues_but_missing_license_is_unknown(self):
        text = "已提交。"
        loc = span(text)
        for field, expected in (
            (bind(loc, "missing"), "issue"),
            (bind(loc, "ambiguous", [("甲", loc), ("乙", loc)]), "issue"),
            (bind(loc, "expressed", [("甲", loc)]), "clear"),
            (bind(loc, "licensed_ellipsis", [("甲", loc)]), "unassessed"),
            (bind(loc, "expressed", required=False), "unassessed"),
            (bind(loc, "missing", [("甲", loc)]), "unassessed"),
        ):
            with self.subTest(expected=expected, field=field):
                document = seed_document(text, [obj(text, "s", "sentence")])
                document["objects"][0]["fields"]["bindings"] = field
                model = FixtureModel()
                audit = run_document(document, model)
                self.assertEqual(find(audit, "s", "S2.1")["verdict"], expected)
                self.assertEqual(("s", "S2.1") in model.judged_pairs(), expected == "unassessed")

    def test_missing_relation_issue_valid_ellipsis_and_label_clear_no_lexical_rule(self):
        text = "建议本次核心判断"
        loc = span(text)
        variants = (
            (relation(loc, "missing", "recommendation-to-adoption", None), "issue"),
            (relation(loc, "licensed_ellipsis", "recommendation-to-adoption", None, [loc]), "clear"),
            (relation(loc), "clear"),
            (relation(loc, "expressed", "adoption", "classification", match="incompatible"), "issue"),
            (relation(loc, "licensed_ellipsis", "adoption", None), "unassessed"),
            (relation(loc, "ambiguous", "adoption", None), "unassessed"),
        )
        for field, expected in variants:
            with self.subTest(field=field):
                document = seed_document(text, [obj(text)])
                document["objects"][0]["fields"]["relations"] = field
                audit = run_document(document, FixtureModel())
                self.assertEqual(find(audit, "p", "P1.2")["verdict"], expected)

    def test_extracted_expressed_relation_paraphrases_do_not_become_string_mismatch_issues(self):
        text = "建议本次核心判断"
        loc = span(text)
        descriptions = (
            ("建议", "本次核心判断", "将引出的判断标示为建议提出的内容",
             "提案性标签中的建议内容关系", "建议将其后的判断引出为提案内容。"),
            ("本次", "核心判断", "限定判断适用的当前场合",
             "当前场合的指示性限定", "本次直接限定判断所在的当前场合。"),
            ("核心", "判断", "限定判断在当前讨论中的重要性",
             "核心地位的属性限定", "核心直接修饰判断的重要性。"),
        )
        entries = []
        for source, target, required, expressed, grounding in descriptions:
            entry = relation(loc, required=required, expressed=expressed)["items"][0]
            entry.update(source=source, target=target, realization_reason=grounding)
            self.assertNotEqual(entry["required_relation"], entry["expressed_relation"])
            entries.append(entry)
        model = FixtureModel({"p": {"relations": reviewed(loc, *entries)}})
        audit = run_document(seed_document(text, [obj(text)]), model)
        check = find(audit, "p", "P1.2")
        self.assertEqual(check["verdict"], "clear")
        self.assertEqual(check["execution_mode"], "code_after_extract")
        self.assertNotIn(("p", "P1.2"), model.judged_pairs())

    def test_relation_descriptions_alone_cannot_resolve_unknown_semantic_match(self):
        text = "建议方案"
        loc = span(text)
        for required, expressed in (
            ("nominal-label", "nominal-label"),
            ("proposal content", "the plan bearing the recommendation label"),
        ):
            with self.subTest(required=required, expressed=expressed):
                document = seed_document(text, [obj(text)])
                document["objects"][0]["fields"]["relations"] = relation(
                    loc, required=required, expressed=expressed, match="unknown")
                model = FixtureModel()
                audit = run_document(document, model)
                self.assertEqual(find(audit, "p", "P1.2")["verdict"], "unassessed")
                self.assertIn(("p", "P1.2"), model.judged_pairs())

    def test_conflicting_relation_facts_stay_unassessed_not_issues_or_clears(self):
        text = "建议方案"
        loc = span(text)
        variants = (
            relation(loc, "missing", expressed="an actually expressed relation"),
            relation(loc, "missing", expressed=None, licensing=[loc]),
            relation(loc, "missing", expressed=None, match="equivalent"),
            relation(loc, "expressed", expressed=None),
            relation(loc, "expressed", match="not_applicable"),
            relation(loc, "expressed", licensing=[loc]),
            relation(loc, "licensed_ellipsis", expressed=None, licensing=[loc], match="incompatible"),
            relation(loc, "licensed_ellipsis", licensing=[loc]),
        )
        for fields in variants:
            with self.subTest(fields=fields):
                document = seed_document(text, [obj(text)])
                document["objects"][0]["fields"]["relations"] = fields
                model = FixtureModel()
                audit = run_document(document, model)
                self.assertEqual(find(audit, "p", "P1.2")["verdict"], "unassessed")
                self.assertIn(("p", "P1.2"), model.judged_pairs())

    def test_v1_audits_and_relation_annotations_require_explicit_reextraction(self):
        text = "建议方案"
        old = seed_document(text, [obj(text)])
        old.update(revision="semantic-closure-v1", schema_revision="semantic-closure-v1")
        with self.assertRaisesRegex(ValueError, "revision mismatch"):
            run_document(old, FixtureModel())
        fields = relation(span(text))
        fields["items"][0].pop("relation_match")
        fields["items"][0].pop("realization_reason")
        audit = run_document(seed_document(text, [obj(text)]),
                             FixtureModel({"p": {"relations": fields}}, verdict="clear"))
        self.assertEqual(find(audit, "p", "P1.2")["verdict"], "unassessed")
        self.assertTrue(find(audit, "p", "P1.2")["model_failures"])
        self.assertEqual(audit["status"], "partial")

    def test_selection_with_unresolved_actual_types_never_defaults_clear(self):
        text = "活动范围"
        loc = span(text)
        document = seed_document(text, [obj(text)])
        family = selection(loc)
        family["items"][0]["actual_types"] = ["activity", "boundary"]
        document["objects"][0]["fields"]["selection"] = family
        model = FixtureModel()
        audit = run_document(document, model)
        self.assertEqual(find(audit, "p", "P1.1")["verdict"], "unassessed")
        self.assertIn(("p", "P1.1"), model.judged_pairs())

    def test_material_competing_readings_excluded_candidates_and_no_viable_reading(self):
        text = "复核记录"
        loc = span(text)
        for dispositions, material, expected in (
            (["viable", "viable"], [True, True], "issue"),
            (["viable", "viable"], [False, True], "issue"),
            (["viable", "viable"], [False, False], "clear"),
            (["viable", "excluded"], [True, True], "clear"),
            (["excluded", "excluded"], [True, True], "unassessed"),
        ):
            with self.subTest(dispositions=dispositions, material=material):
                field = reviewed(loc, *[
                    {"meaning": meaning, "material": significant,
                     "disposition": disposition, "evidence": [loc],
                     "assignments": [{"slot": "head", "value": meaning, "evidence": [loc]}]}
                    for meaning, significant, disposition in zip(
                        ["noun: review records", "verb: review the records"], material, dispositions)])
                document = seed_document(text, [obj(text, "s", "sentence")])
                document["objects"][0]["fields"]["readings"] = field
                audit = run_document(document, FixtureModel())
                self.assertEqual(find(audit, "s", "S6.2")["verdict"], expected)

    def test_explanation_requires_reader_basis_and_actual_explanation_evidence(self):
        for reader, explanation, has_basis, has_explanation, expected in (
            ("unfamiliar", "sufficient", True, True, "clear"),
            ("unfamiliar", "insufficient", True, False, "issue"),
            ("familiar", "not_needed", True, False, "not_applicable"),
            ("unknown", "sufficient", False, True, "unassessed"),
            ("unfamiliar", "sufficient", True, False, "unassessed"),
        ):
            with self.subTest(reader=reader, explanation=explanation):
                prefix = "读者已熟悉术语。" if reader == "familiar" else "读者首次接触术语。"
                text = prefix + "术语指待复核的记录。"
                start = len(prefix)
                loc = span(text, start, start + 2)
                basis, definition = span(text, 0, start), span(text, start, len(text))
                items = [obj(text, "w", "word", start, start + 2, contexts=["ctx"]),
                         obj(text, "ctx", "passage")]
                document = seed_document(text, items)
                document["objects"][0]["fields"]["explanations"] = reviewed(loc, {
                    "concept": "术语", "reader_basis": reader, "explanation": explanation,
                    "reader_context_paths": [],
                    "reader_evidence": [basis] if has_basis else [],
                    "explanation_evidence": [definition] if has_explanation else [],
                    "evidence": [loc]})
                audit = run_document(document, FixtureModel())
                self.assertEqual(find(audit, "w", "W2.2")["verdict"], expected)

    def test_reviewed_empty_is_invalid_unknown_and_not_applicable_are_not_empty_passes(self):
        text = "标签"
        loc = span(text)
        document = seed_document(text, [obj(text)])
        document["objects"][0]["fields"]["selection"] = reviewed(loc)
        with self.assertRaisesRegex(ValueError, "shape/state"):
            run_document(document)
        document["objects"][0]["fields"]["selection"] = {
            "state": "not_applicable", "reason": "Fixture explicitly identifies nonlanguage content.",
            "evidence": [loc], "items": []}
        audit = run_document(document, FixtureModel())
        self.assertEqual(find(audit, "p", "P1.1")["verdict"], "not_applicable")
        self.assertEqual(find(audit, "p", "P1.2")["verdict"], "unassessed")
        self.assertEqual(audit["status"], "partial")
        document["objects"][0]["fields"]["selection"]["evidence"] = []
        with self.assertRaises(ValueError):
            run_document(document)

    def test_generic_reading_paraphrase_without_semantic_assignments_is_rejected(self):
        text = "已提交。"
        document = seed_document(text, [obj(text, "s", "sentence")])
        document["objects"][0]["fields"]["readings"] = reviewed(span(text), {
            "meaning": "It has been submitted.", "material": False,
            "disposition": "viable", "evidence": [span(text)]})
        with self.assertRaises(ValueError):
            run_document(document, FixtureModel())

    def test_unknown_extraction_reaches_actual_judge_fallback(self):
        text = "词组"
        model = FixtureModel(verdict="issue")
        audit = run_document(seed_document(text, [obj(text)]), model)
        for key in ("P1.1", "P1.2"):
            check = find(audit, "p", key)
            self.assertEqual(check["verdict"], "issue")
            self.assertEqual(check["execution_mode"], "model_fallback")
            self.assertEqual(check["execution_trace"], [
                "code:unassessed", "extract:accepted", "code:unassessed", "judge:accepted"])
        self.assertEqual(audit["status"], "complete")

    def test_frozen_query_reader_calibration_is_passed_without_external_source_spans(self):
        text = "术语"
        context = {"actual_query": "请继续讨论术语的定义。",
                   "reader_calibration": [{"concept": text, "provenance": "actual-query"}]}
        model = FixtureModel({"w": {"explanations": familiarity(
            span(text), text, ["/reader_calibration/0"])}})
        document = seed_document(text, [obj(text, "w", "word")], evaluation_context=context)
        context["actual_query"] = "mutated by caller"
        audit = run_document(document, model)
        self.assertEqual(find(audit, "w", "W2.2")["verdict"], "not_applicable")
        for request in model.requests:
            self.assertEqual(request["evaluation_context"], document["evaluation_context"])
            self.assertEqual(request["evaluation_context_sha256"], document["evaluation_context_sha256"])
        self.assertNotEqual(document["evaluation_context"], context)
        self.assertEqual(find(audit, "w", "W2.2")["evidence"], [span(text)])

    def test_reader_familiarity_without_actual_calibration_stays_unknown(self):
        text = "普通词"
        for paths in ([], ["/nonexistent"], ["/reader_calibration/9"]):
            with self.subTest(paths=paths):
                document = seed_document(text, [obj(text, "w", "word")],
                                         evaluation_context={"reader_calibration": []})
                model = FixtureModel({"w": {"explanations": familiarity(span(text), text, paths)}})
                audit = run_document(document, model)
                self.assertEqual(find(audit, "w", "W2.2")["verdict"], "unassessed")
                self.assertEqual(audit["status"], "partial")

    def test_invalid_or_changed_evaluation_context_is_rejected(self):
        text = "词"
        for context in ([], "query", {"bad": float("nan")}):
            with self.subTest(context=context):
                with self.assertRaises(ValueError):
                    seed_document(text, [obj(text)], evaluation_context=context)
        document = seed_document(text, [obj(text)], evaluation_context={"actual_query": "原问"})
        document["evaluation_context"]["actual_query"] = "新问"
        model = FixtureModel()
        with self.assertRaisesRegex(ValueError, "context hash"):
            run_document(document, model)
        self.assertEqual(model.requests, [])

    def test_relationship_reuses_reviewed_whole_phrase_endpoint_facts(self):
        text = "建议方案"
        items = [obj(text, "w", "word", end=2), obj(text, "p"),
                 obj(text, "r", "relationship", end=2, contexts=["w", "p"],
                     relation="R1", syntax={"endpoints": ["w", "p"]})]
        for compatible, expected in ((True, "clear"), (False, "issue")):
            with self.subTest(compatible=compatible):
                document = seed_document(text, items, evaluation_context={"known_phrase": text})
                document["objects"][1]["fields"]["selection"] = selection(
                    span(text), "plan" if compatible else "boundary", "plan")
                document["objects"][1]["fields"]["explanations"] = familiarity(
                    span(text), text, ["/known_phrase"])
                model = FixtureModel()
                audit = run_document(document, model)
                check = find(audit, "r", "R1.2")
                self.assertEqual(check["verdict"], expected)
                self.assertEqual(check["execution_mode"], "code")
                self.assertNotIn(("r", "R1.2"), model.judged_pairs())
                for request in model.requests:
                    if request["phase"] == "extract":
                        self.assertNotIn("r", [item["object_id"] for item in request["items"]])
                    for item in request["items"]:
                        if item["object_id"] == "r":
                            self.assertEqual(
                                request["contexts"]["p"]["fields"]["selection"],
                                document["objects"][1]["fields"]["selection"])

    def test_relationship_is_rerun_after_endpoint_extraction_without_reextracting_endpoint(self):
        text = "建议方案"
        items = [obj(text, "w", "word", end=2), obj(text, "p"),
                 obj(text, "r", "relationship", end=2, contexts=["w", "p"],
                     relation="R1", syntax={"endpoints": ["w", "p"]})]
        document = seed_document(text, items, evaluation_context={"known_phrase": text})
        document["objects"][1]["fields"]["explanations"] = familiarity(
            span(text), text, ["/known_phrase"])
        model = FixtureModel({"p": {"selection": selection(span(text), "boundary", "plan")}})
        audit = run_document(document, model)
        check = find(audit, "r", "R1.2")
        self.assertEqual(check["verdict"], "issue")
        self.assertEqual(check["execution_mode"], "code_after_extract")
        self.assertNotIn(("r", "R1.2"), model.judged_pairs())
        self.assertEqual(sum(item["object_id"] == "p" for request in model.requests
                             if request["phase"] == "extract" for item in request["items"]), 1)

    def test_word_familiarity_is_not_whole_phrase_explanation(self):
        text = "建议方案"
        items = [obj(text, "w", "word", end=2), obj(text, "p"),
                 obj(text, "r", "relationship", end=2, contexts=["w", "p"],
                     relation="R1", syntax={"endpoints": ["w", "p"]})]
        document = seed_document(text, items, evaluation_context={"known_word": "建议"})
        document["objects"][1]["fields"]["selection"] = selection(span(text))
        document["objects"][1]["fields"]["explanations"] = familiarity(
            span(text), "建议", ["/known_word"])
        audit = run_document(document, FixtureModel())
        self.assertEqual(find(audit, "r", "R1.2")["verdict"], "unassessed")

    def test_backend_sub_batches_narrow_schema_ids_fields_contexts_and_merge_responses(self):
        text = "词组上下文"
        items = [obj(text, "w", "word", end=1, contexts=["ctx"]),
                 obj(text, "p", end=2, contexts=["ctx"]), obj(text, "ctx", "passage")]
        fixture = FixtureModel(verdict="clear")
        child_requests = []

        def backend(request):
            key = "annotations" if request["phase"] == "extract" else "decisions"
            merged = []
            for item in request["items"]:
                child = subset_request(request, [item])
                child_requests.append(child)
                rows = child["response_schema"]["properties"][key]
                expected_count = 1 if key == "annotations" else len(item["checks"])
                self.assertEqual(rows["minItems"], expected_count)
                self.assertEqual(rows["maxItems"], expected_count)
                choices = rows["items"] if key == "annotations" else rows["items"]["allOf"][1]
                self.assertEqual(len(choices["oneOf"]), expected_count)
                self.assertEqual(len(rows["allOf"]), expected_count)
                self.assertEqual(set(child["rubrics"]),
                                 {check["indicator_id"] for check in item["checks"]})
                if key == "annotations":
                    self.assertEqual(set(child["response_schema"]["$defs"]),
                                     set(item["required_fields"]))
                merged.extend(fixture(child)[key])
            return {key: merged}

        audit = run_document(seed_document(text, items), backend)
        self.assertEqual(audit["status"], "complete")
        self.assertTrue(child_requests)
        self.assertTrue(all(len(request["items"]) == 1 for request in child_requests))
        self.assertTrue(all(request["source"]["text"] == text for request in child_requests))

    def test_backend_can_split_checks_of_one_fourteen_check_judgment_object(self):
        text = "本段给出项目说明。"
        fixture = FixtureModel(verdict="clear")
        children = []

        def backend(request):
            self.assertEqual(request["phase"], "judge")
            self.assertEqual(len(request["items"]), 1)
            item = request["items"][0]
            self.assertEqual(len(item["checks"]), 14)
            result = []
            for offset in range(0, len(item["checks"]), 3):
                selected = item["checks"][offset:offset + 3]
                child = subset_request(request, [{**item, "checks": selected}])
                children.append(child)
                wanted = {(check["object_id"], check["indicator_id"]) for check in selected}
                schema = child["response_schema"]["properties"]["decisions"]
                self.assertEqual(schema["minItems"], len(selected))
                self.assertEqual(schema["maxItems"], len(selected))
                self.assertEqual({
                    (choice["properties"]["object_id"]["const"],
                     choice["properties"]["indicator_id"]["const"])
                    for choice in schema["items"]["allOf"][1]["oneOf"]}, wanted)
                self.assertEqual(len(schema["allOf"]), len(selected))
                self.assertEqual(set(child["rubrics"]), {key for _, key in wanted})
                self.assertEqual(child["source"], request["source"])
                self.assertEqual(child["evaluation_context"], request["evaluation_context"])
                if len(selected) > 1:
                    nested = subset_request(child, [
                        {**child["items"][0], "checks": child["items"][0]["checks"][:1]}])
                    self.assertEqual(nested["response_schema"]["properties"]["decisions"]["maxItems"], 1)
                    self.assertEqual(len(nested["rubrics"]), 1)
                result.extend(fixture(child)["decisions"])
            self.assertEqual(len(request["items"][0]["checks"]), 14)
            return {"decisions": result}

        audit = run_document(seed_document(text, [obj(text, "d", "passage")]), backend)
        self.assertEqual(audit["status"], "complete")
        self.assertEqual(audit["recorded_checks"], 14)
        self.assertEqual(len(children), 5)

    def test_check_subsets_narrow_fields_without_allowing_modified_facts_or_unknown_checks(self):
        text = "建议方案"
        fixture = FixtureModel()
        run_document(seed_document(text, [obj(text)]), fixture)
        request = next(request for request in fixture.requests if request["phase"] == "judge")
        item = request["items"][0]
        selected = next(check for check in item["checks"] if check["indicator_id"] == "P2.1")
        child = subset_request(request, [{**item, "checks": [selected]}])
        self.assertEqual(child["items"][0]["required_fields"], [])
        self.assertEqual(child["items"][0]["object"]["fields"], {})
        self.assertEqual(set(child["rubrics"]), {"P2.1"})
        self.assertEqual(len(item["checks"]), 10)
        self.assertEqual(set(item["object"]["fields"]), {"selection", "relations"})
        for mutate in (
            lambda record: record.update(checks=[]),
            lambda record: record.update(checks=[selected, selected]),
            lambda record: record.update(checks=[{**selected, "indicator_id": "P99.1"}]),
            lambda record: record["object"]["syntax"].update(changed="not original"),
        ):
            with self.subTest(mutation=mutate.__name__):
                changed = copy.deepcopy(item)
                mutate(changed)
                with self.assertRaises(ValueError):
                    subset_request(request, [changed])

    def test_extraction_sub_batch_remains_atomic_for_each_object(self):
        text = "建议方案"
        fixture = FixtureModel()
        run_document(seed_document(text, [obj(text)]), fixture)
        request = next(request for request in fixture.requests if request["phase"] == "extract")
        item = request["items"][0]
        self.assertGreater(len(item["checks"]), 1)
        with self.assertRaisesRegex(ValueError, "unchanged"):
            subset_request(request, [{**item, "checks": item["checks"][:1]}])

    def test_judgments_group_checks_and_share_context_and_rubrics_once(self):
        text = "词组上下文"
        items = [obj(text, "a", end=2, contexts=["ctx"]),
                 obj(text, "b", start=2, end=4, contexts=["ctx"]),
                 obj(text, "ctx", "passage")]
        model = FixtureModel()
        run_document(seed_document(text, items), model)
        request = next(request for request in model.requests if request["phase"] == "judge")
        self.assertEqual(set(request["contexts"]), {"ctx"})
        for oid in ("a", "b"):
            item = next(item for item in request["items"] if item["object_id"] == oid)
            self.assertEqual(len(item["checks"]), 10)
            self.assertEqual(item["context_ids"], ["ctx"])
            self.assertNotIn("contexts", item)
            self.assertTrue(all("rubric" not in check for check in item["checks"]))
        self.assertEqual(len([key for key in request["rubrics"] if key.startswith("P")]), 10)
        self.assertEqual(json.dumps(request, ensure_ascii=False).count(text), 1)

    def test_resume_only_requests_unresolved_checks_and_missing_code_families(self):
        text = "执行范围"
        first = FixtureModel({"p": {"selection": selection(span(text), "boundary", "activity")}})
        partial = run_document(seed_document(text, [obj(text)]), first)
        self.assertEqual(find(partial, "p", "P1.1")["verdict"], "issue")
        second = FixtureModel(verdict="clear")
        completed = run_document(partial, second)
        self.assertEqual(completed["status"], "complete")
        self.assertEqual(completed["coverage"]["resumed_checks"], 1)
        self.assertNotIn(("p", "P1.1"), second.judged_pairs())
        for request in second.requests:
            if request["phase"] == "extract":
                self.assertEqual(request["items"][0]["required_fields"], ["relations"])
        no_calls = FixtureModel()
        final = run_document(completed, no_calls)
        self.assertEqual(final["status"], "complete")
        self.assertEqual(final["checks"], completed["checks"])
        self.assertEqual(no_calls.requests, [])

    def test_resume_rejects_modified_inventory_or_unbound_conclusive_records(self):
        text = "词组"
        completed = run_document(seed_document(text, [obj(text)]), FixtureModel(verdict="clear"))
        changed = copy.deepcopy(completed)
        changed["objects"][0]["syntax"]["new"] = "different parse"
        with self.assertRaisesRegex(ValueError, "no longer bind"):
            run_document(changed, FixtureModel())
        changed = copy.deepcopy(completed)
        changed["checks"][0]["evidence"] = []
        with self.assertRaises(ValueError):
            run_document(changed, FixtureModel())

    def test_checkpoint_after_extraction_can_interrupt_and_resume_without_rejudging_code(self):
        class Interrupted(Exception):
            pass

        text = "建议方案；建议方案"
        locations = {"a": span(text, 0, 4), "b": span(text, 5, 9)}
        facts = {oid: {"selection": selection(loc, "plan", "plan"), "relations": relation(loc)}
                 for oid, loc in locations.items()}
        document = seed_document(text, [
            obj(text, "a", end=4), obj(text, "b", start=5, end=9)])
        saved = []

        def persist_then_interrupt(snapshot):
            saved.append(json.loads(json.dumps(snapshot, ensure_ascii=False)))
            raise Interrupted("stopped after first durable batch")

        first = FixtureModel(facts, verdict="clear")
        with self.assertRaisesRegex(Interrupted, "durable batch"):
            run_document(document, first, 1, on_checkpoint=persist_then_interrupt)
        self.assertEqual(len(first.requests), 1)
        self.assertEqual(first.requests[0]["phase"], "extract")
        checkpoint = saved[0]
        self.assertEqual(checkpoint["expected_checks"], 20)
        self.assertEqual(checkpoint["recorded_checks"], 20)
        self.assertEqual(checkpoint["coverage"]["assessed_checks"], 2)
        self.assertEqual(checkpoint["status"], "partial")
        self.assertEqual(checkpoint["model_calls"][-1]["status"], "accepted")
        for key in ("P1.1", "P1.2"):
            check = find(checkpoint, "a", key)
            self.assertEqual(check["verdict"], "clear")
            self.assertEqual(check["execution_mode"], "code_after_extract")
        self.assertNotIn("checks", document)
        second = FixtureModel(facts, verdict="clear")
        complete = run_document(checkpoint, second, 1)
        self.assertEqual(complete["status"], "complete")
        self.assertEqual(complete["recorded_checks"], 20)
        self.assertEqual(len({(c["object_id"], c["indicator_id"]) for c in complete["checks"]}), 20)
        self.assertEqual(complete["coverage"]["resumed_checks"], 2)
        for key in ("P1.1", "P1.2"):
            self.assertNotIn(("a", key), second.judged_pairs())
            self.assertEqual(find(complete, "a", key), find(checkpoint, "a", key))
        self.assertTrue(all(item["object_id"] != "a" for request in second.requests
                            if request["phase"] == "extract" for item in request["items"]))

    def test_checkpoint_write_error_propagates_and_last_saved_judgment_audit_resumes(self):
        text = "项目进展。"
        document = seed_document(text, [obj(text, oid, "passage") for oid in ("a", "b", "c")])
        durable, attempts = [], []

        def persist(snapshot):
            attempts.append(snapshot["model_calls"][-1]["id"])
            if len(attempts) == 2:
                raise OSError("checkpoint disk full")
            durable.append(json.loads(json.dumps(snapshot)))

        first = FixtureModel(verdict="clear")
        with self.assertRaisesRegex(OSError, "checkpoint disk full"):
            run_document(document, first, 1, on_checkpoint=persist)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(len(first.requests), 2)
        checkpoint = durable[0]
        self.assertEqual(checkpoint["recorded_checks"], 42)
        self.assertEqual(checkpoint["unassessed_checks"], 28)
        self.assertEqual(checkpoint["model_failures"], [])
        self.assertEqual(len(checkpoint["model_calls"]), 1)
        second = FixtureModel(verdict="clear")
        complete = run_document(checkpoint, second, 1)
        self.assertEqual(complete["status"], "complete")
        self.assertEqual(complete["recorded_checks"], 42)
        self.assertEqual(len({(c["object_id"], c["indicator_id"]) for c in complete["checks"]}), 42)
        self.assertEqual(complete["coverage"]["resumed_checks"], 14)
        self.assertFalse(any(oid == "a" for oid, _ in second.judged_pairs()))
        self.assertEqual({oid for oid, _ in second.judged_pairs()}, {"b", "c"})

    def test_all_batch_checkpoints_are_independent_json_audits_with_complete_inventory(self):
        text = "建议方案；建议方案"
        facts = {
            oid: {"selection": selection(loc, "plan", "plan"), "relations": relation(loc)}
            for oid, loc in (("a", span(text, 0, 4)), ("b", span(text, 5, 9)))}
        document = seed_document(text, [
            obj(text, "a", end=4), obj(text, "b", start=5, end=9)])
        snapshots = []
        complete = run_document(document, FixtureModel(facts, verdict="clear"), 1,
                                on_checkpoint=snapshots.append)
        baseline = run_document(document, FixtureModel(facts, verdict="clear"), 1)
        self.assertEqual(complete, baseline)
        self.assertEqual(len(snapshots), 4)
        self.assertEqual([s["model_calls"][-1]["phase"] for s in snapshots],
                         ["extract", "extract", "judge", "judge"])
        self.assertEqual(snapshots[0]["objects"][1]["fields"]["selection"]["state"], "unknown")
        self.assertEqual(snapshots[1]["objects"][1]["fields"]["selection"]["state"], "reviewed")
        self.assertEqual(snapshots[-1], complete)
        for snapshot in snapshots:
            restored = json.loads(json.dumps(snapshot, ensure_ascii=False, allow_nan=False))
            self.assertEqual(restored["expected_checks"], 20)
            self.assertEqual(restored["recorded_checks"], 20)
            self.assertEqual({obj["id"] for obj in restored["objects"]}, {"a", "b"})
            old_conclusive = {(c["object_id"], c["indicator_id"]) for c in restored["checks"]
                              if c["verdict"] != "unassessed"}
            model = FixtureModel(facts, verdict="clear")
            resumed = run_document(restored, model, 1)
            self.assertEqual(resumed["status"], "complete")
            self.assertTrue(old_conclusive.isdisjoint(model.judged_pairs()))
        snapshots[0]["source"]["text"] = "mutated snapshot"
        snapshots[0]["objects"][0]["syntax"]["changed"] = True
        snapshots[0]["checks"].clear()
        self.assertEqual(snapshots[1]["source"]["text"], text)
        self.assertEqual(snapshots[1]["objects"][0]["syntax"], {})
        self.assertEqual(complete, baseline)

    def test_checkpoint_mutation_inside_hook_cannot_change_engine_or_input(self):
        text = "项目进展。"
        document = seed_document(text, [obj(text, "d", "passage")])
        invoked = []

        def mutate(snapshot):
            invoked.append(snapshot["recorded_checks"])
            snapshot["source"]["text"] = "changed"
            snapshot["objects"][0]["syntax"]["changed"] = True
            snapshot["checks"].clear()
            snapshot["model_calls"].clear()
            snapshot["coverage"].clear()

        complete = run_document(document, FixtureModel(verdict="clear"), on_checkpoint=mutate)
        self.assertEqual(invoked, [14])
        self.assertEqual(complete["source"]["text"], text)
        self.assertEqual(complete["objects"][0]["syntax"], {})
        self.assertEqual(complete["recorded_checks"], 14)
        self.assertEqual(len(complete["checks"]), 14)
        self.assertEqual(len(complete["model_calls"]), 1)
        self.assertEqual(complete["coverage"]["assessed_checks"], 14)
        self.assertEqual(complete["status"], "complete")
        self.assertNotIn("checks", document)

    def test_checkpoint_after_failed_batch_is_explicit_unassessed_and_resumable(self):
        for level, phase in (("phrase", "extract"), ("passage", "judge")):
            with self.subTest(level=level, phase=phase):
                text = "项目说明。"
                document = seed_document(text, [obj(text, "x", level)])
                snapshots = []

                def unavailable(request):
                    raise TimeoutError("fixture inference timeout")

                partial = run_document(document, unavailable, on_checkpoint=snapshots.append)
                self.assertEqual(partial["status"], "partial")
                self.assertEqual(snapshots[0]["model_calls"][-1]["phase"], phase)
                self.assertEqual(snapshots[0]["model_calls"][-1]["status"], "failed")
                self.assertEqual(snapshots[0]["unassessed_checks"], snapshots[0]["expected_checks"])
                self.assertTrue(snapshots[0]["model_failures"])
                for snapshot in snapshots:
                    resumed = run_document(json.loads(json.dumps(snapshot)),
                                           FixtureModel(verdict="clear"))
                    self.assertEqual(resumed["status"], "complete")
                    self.assertEqual(resumed["recorded_checks"], partial["expected_checks"])

    def test_extraction_checkpoint_includes_new_endpoint_code_decisions(self):
        class Interrupted(Exception):
            pass

        text = "建议方案"
        document = seed_document(text, [
            obj(text, "w", "word", end=2), obj(text, "p"),
            obj(text, "r", "relationship", end=2, contexts=["w", "p"],
                relation="R1", syntax={"endpoints": ["w", "p"]}),
        ], evaluation_context={"known_phrase": text})
        document["objects"][1]["fields"]["explanations"] = familiarity(
            span(text), text, ["/known_phrase"])
        facts = {"p": {"selection": selection(span(text), "plan", "plan"),
                       "relations": relation(span(text))}}
        saved = []

        def stop_after_phrase(snapshot):
            call = snapshot["model_calls"][-1]
            if call["phase"] == "extract" and call["object_ids"] == ["p"]:
                saved.append(json.loads(json.dumps(snapshot, ensure_ascii=False)))
                raise Interrupted("endpoint is checkpointed")

        with self.assertRaises(Interrupted):
            run_document(document, FixtureModel(facts, verdict="clear"), 1,
                         on_checkpoint=stop_after_phrase)
        self.assertEqual(find(saved[0], "r", "R1.2")["verdict"], "clear")
        self.assertEqual(find(saved[0], "r", "R1.2")["execution_mode"], "code_after_extract")
        model = FixtureModel(facts, verdict="clear")
        complete = run_document(saved[0], model, 1)
        self.assertEqual(complete["status"], "complete")
        self.assertNotIn(("r", "R1.2"), model.judged_pairs())

    def test_invalid_extraction_is_atomic_and_leaves_dependent_checks_unassessed(self):
        text = "词组"

        def extra_field(response):
            response["annotations"][0]["fields"]["unsupported_family"] = unknown()

        def missing_field(response):
            response["annotations"][0]["fields"].pop("relations")

        def empty_reviewed(response):
            response["annotations"][0]["fields"]["selection"] = reviewed(span(text))

        def bad_source(response):
            response["annotations"][0]["fields"]["selection"] = selection(
                {"start": 0, "end": 2, "quote": "错字"})

        def extra_nested_field(response):
            field = selection(span(text))
            field["items"][0]["verdict"] = "clear"
            response["annotations"][0]["fields"]["selection"] = field

        for mutate in (
            lambda r: r["annotations"][0].update(object_id="unknown"),
            lambda r: r["annotations"].clear(),
            lambda r: r["annotations"].append(copy.deepcopy(r["annotations"][0])),
            lambda r: r.update(refusal="no"),
            extra_field, missing_field, empty_reviewed, bad_source, extra_nested_field,
        ):
            with self.subTest(mutation=mutate.__name__):
                fixture = FixtureModel(verdict="clear")

                def model(request):
                    response = fixture(request)
                    if request["phase"] == "extract":
                        mutate(response)
                    return response

                audit = run_document(seed_document(text, [obj(text)]), model)
                self.assertEqual(audit["status"], "partial")
                for key in ("P1.1", "P1.2"):
                    check = find(audit, "p", key)
                    self.assertEqual(check["verdict"], "unassessed")
                    self.assertTrue(check["model_failures"])
                    self.assertNotIn(("p", key), fixture.judged_pairs())
                self.assertEqual(audit["objects"][0]["fields"]["selection"]["state"], "unknown")
                self.assertTrue(audit["model_failures"])

    def test_duplicate_extraction_ids_with_matching_batch_length_are_rejected(self):
        text = "词组"
        fixture = FixtureModel(verdict="clear")

        def model(request):
            response = fixture(request)
            if request["phase"] == "extract":
                response["annotations"][1] = copy.deepcopy(response["annotations"][0])
            return response

        audit = run_document(seed_document(text, [obj(text, "a"), obj(text, "b")]), model)
        self.assertEqual(audit["unassessed_checks"], 4)
        self.assertEqual(audit["status"], "partial")

    def test_invalid_judgments_refusals_and_exceptions_never_manufacture_completion(self):
        text = "正文。"

        def exception(response):
            raise TimeoutError("fixture backend timeout")

        for mutate in (
            lambda r: r.update(extra=True),
            lambda r: r["decisions"].clear(),
            lambda r: r["decisions"][0].update(object_id="unknown"),
            lambda r: r["decisions"][0].update(indicator_id="D99.1"),
            lambda r: r["decisions"][0].update(verdict="pass"),
            lambda r: r["decisions"][0].update(reason=" "),
            lambda r: r["decisions"][0].update(evidence=[]),
            lambda r: r["decisions"][0].update(evidence=[{"start": 0, "end": 99, "quote": text}]),
            lambda r: r["decisions"][0].update(evidence=[{"start": 0, "end": 1, "quote": "错"}]),
            lambda r: r["decisions"][0]["evidence"].append(
                copy.deepcopy(r["decisions"][0]["evidence"][0])),
            lambda r: r["decisions"][0].update(confidence=1),
            lambda r: r["decisions"].__setitem__(1, copy.deepcopy(r["decisions"][0])),
            exception,
        ):
            with self.subTest(mutation=mutate.__name__):
                fixture = FixtureModel(verdict="clear")

                def model(request):
                    response = fixture(request)
                    mutate(response)
                    return response

                audit = run_document(seed_document(text, [obj(text, "d", "passage")]),
                                     model, batch_size=99)
                self.assertEqual(audit["unassessed_checks"], 14)
                self.assertEqual(audit["status"], "partial")
                self.assertTrue(all(c["model_failures"] for c in audit["checks"]))
                self.assertFalse(any(c["verdict"] == "clear" for c in audit["checks"]))
        for response in (None, "refused", {"refusal": "cannot comply"}):
            with self.subTest(response=response):
                audit = run_document(seed_document(text, [obj(text, "d", "passage")]),
                                     lambda request: response)
                self.assertEqual(audit["unassessed_checks"], 14)
                self.assertEqual(audit["status"], "partial")

    def test_conclusive_not_applicable_also_requires_nonempty_source_evidence(self):
        text = "正文"
        for verdict in ("clear", "issue", "not_applicable"):
            with self.subTest(verdict=verdict):
                audit = run_document(seed_document(text, [obj(text, "d", "passage")]),
                                     FixtureModel(verdict=verdict, evidence=[]))
                self.assertEqual(audit["unassessed_checks"], 14)
                self.assertEqual(audit["status"], "partial")

    def test_external_evidence_must_belong_to_directly_linked_actual_context(self):
        text = "词组。定义。别处。"
        definitions = span(text, 3, 6)
        for contexts, evidence, success in (
            (["ctx"], [definitions], True),
            ([], [definitions], False),
            (["ctx"], [span(text, 6, 9)], False),
            (["ctx"], [span(text, 2, 4)], False),
        ):
            with self.subTest(contexts=contexts, evidence=evidence):
                items = [obj(text, end=2, contexts=contexts),
                         obj(text, "ctx", "passage", 3, 6, contexts=["other"]),
                         obj(text, "other", "passage", 6, 9)]
                audit = run_document(seed_document(text, items),
                                     FixtureModel(verdict="clear", evidence=evidence), batch_size=1)
                self.assertEqual(find(audit, "p", "P5.1")["verdict"],
                                 "clear" if success else "unassessed")

    def test_extraction_evidence_outside_linked_context_is_rejected(self):
        text = "词组。别处。"
        fixture = FixtureModel({"p": {"selection": selection(span(text, 3, 6))}},
                               verdict="clear")
        audit = run_document(seed_document(text, [obj(text, end=2)]), fixture)
        self.assertEqual(find(audit, "p", "P1.1")["verdict"], "unassessed")
        self.assertEqual(audit["status"], "partial")
        self.assertIn("outside object", audit["model_failures"][0]["message"])

    def test_requests_are_self_contained_compact_and_carry_exact_rubrics(self):
        text = "完整上下文中的词组。"
        model = FixtureModel()
        run_document(seed_document(text, [
            obj(text, start=7, end=9, contexts=["ctx"]), obj(text, "ctx", "passage")
        ], "original"), model, batch_size=3)
        self.assertEqual(model.requests[0]["phase"], "extract")
        extraction = model.requests[0]
        self.assertEqual(set(extraction["response_schema"]["$defs"]), {"selection", "relations"})
        self.assertNotIn("field_schema", extraction)
        self.assertEqual(set(extraction["items"][0]["object"]["fields"]), {"selection", "relations"})
        context = extraction["contexts"]["ctx"]
        self.assertEqual(context["id"], "ctx")
        self.assertEqual(context["locations"], [{"start": 0, "end": len(text)}])
        self.assertEqual(context["fields"], {})
        self.assertEqual(json.dumps(extraction, ensure_ascii=False).count(text), 1)
        for request in model.requests:
            self.assertIn("instructions", request)
            self.assertIn("response_schema", request)
            self.assertEqual(request["source"]["text"], text)
            self.assertEqual(request["source"]["id"], "original")
            for item in request["items"]:
                tasks = item["checks"]
                for task in tasks:
                    rules = request["rubrics"][task["rubric_ref"]]
                    self.assertEqual(rules["rubric"], rubric(task["indicator_id"]))
                    self.assertEqual(rules["criterion"], INDICATORS[task["indicator_id"]]["criterion"])
                    self.assertIn("operator", task)
                    self.assertIn("required_fields", task)
                self.assertIn("context_ids", item)
                self.assertIn("contexts", request)

    def test_batching_is_bounded_and_all_extraction_finishes_before_judgment(self):
        text = "词组"
        model = FixtureModel()
        audit = run_document(seed_document(text, [obj(text, str(i)) for i in range(3)]),
                             model, batch_size=2)
        self.assertEqual([r["phase"] for r in model.requests[:2]], ["extract", "extract"])
        self.assertTrue(all(r["phase"] == "judge" for r in model.requests[2:]))
        self.assertTrue(all(len(r["items"]) <= 2 for r in model.requests))
        self.assertEqual(audit["expected_checks"], 30)
        self.assertEqual(audit["unassessed_checks"], 30)

    def test_source_catalog_schema_and_previous_check_binding(self):
        text = "正文"
        original = seed_document(text, [obj(text, "d", "passage")])
        for mutate in (
            lambda d: d["source"].update(text="改文"),
            lambda d: d["source"].update(sha256="wrong"),
            lambda d: d.update(source_sha256="wrong"),
            lambda d: d.update(catalog_sha256="wrong"),
            lambda d: d.update(schema_sha256="wrong"),
            lambda d: d.update(schema_revision="future"),
            lambda d: d.update(revision="future"),
            lambda d: d.update(checks=[{"object_id": "d", "indicator_id": "D99.1"}]),
        ):
            with self.subTest(mutation=mutate.__name__):
                document = copy.deepcopy(original)
                mutate(document)
                model = FixtureModel()
                with self.assertRaises(ValueError):
                    run_document(document, model)
                self.assertEqual(model.requests, [])
        audit = run_document(original, FixtureModel())
        rerun = run_document(audit, FixtureModel())
        self.assertEqual([(c["indicator_id"], c["verdict"]) for c in rerun["checks"]],
                         [(c["indicator_id"], c["verdict"]) for c in audit["checks"]])
        audit["checks"][0]["indicator_id"] = "D99.1"
        with self.assertRaisesRegex(ValueError, "previous criterion"):
            run_document(audit, FixtureModel())

    def test_runtime_catalog_unknown_keys_wording_rubric_and_route_drift_are_rejected(self):
        document = seed_document("正文", [obj("正文", "d", "passage")])
        for mapping, replacement in (
            (INDICATORS, {"X1.1": dict(INDICATORS["D1.1"])}),
            (INDICATORS, {"D1.1": {**INDICATORS["D1.1"], "criterion": "silently changed"}}),
            (RUBRICS, {"D1.1": ("changed", *RUBRICS["D1.1"][1:])}),
            (ROUTES, {"D1.1": "selection_compatibility"}),
        ):
            with self.subTest(replacement=replacement):
                with patch.dict(mapping, replacement):
                    with self.assertRaisesRegex(ValueError, "drift"):
                        run_document(document, FixtureModel())

    def test_callback_cannot_mutate_source_or_validation_contract(self):
        text = "正文"
        document = seed_document(text, [obj(text, "d", "passage")])
        fixture = FixtureModel(verdict="clear")

        def model(request):
            response = fixture(request)
            request["source"]["text"] = "not the source"
            request["response_schema"].clear()
            request["items"].clear()
            return response

        audit = run_document(document, model)
        self.assertEqual(audit["status"], "complete")
        self.assertEqual(audit["source"]["text"], text)
        self.assertNotIn("checks", document)
        self.assertEqual(audit, run_document(document, model))
        json.loads(json.dumps(audit, ensure_ascii=False, allow_nan=False))

    def test_empty_inventory_cannot_claim_semantic_completion_and_arguments_are_validated(self):
        audit = run_document(seed_document("", []))
        self.assertEqual(audit["expected_checks"], 0)
        self.assertEqual(audit["status"], "partial")
        document = seed_document("词组", [obj("词组")])
        for size in (0, -1, True, 1.5, "8"):
            with self.subTest(size=size):
                with self.assertRaisesRegex(ValueError, "batch_size"):
                    run_document(document, batch_size=size)
        with self.assertRaisesRegex(ValueError, "callable"):
            run_document(document, model="not a callback")
        with self.assertRaisesRegex(ValueError, "on_checkpoint"):
            run_document(document, on_checkpoint="not a callback")


if __name__ == "__main__":
    unittest.main()
