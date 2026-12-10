"""Validate saved semantic decisions and calculate 100 minus independent points."""
from __future__ import annotations

from pathlib import Path

from ..grader.familiarity import FAIL_CLASSES, classify_candidate
from ..data.terms import TermInventory
from ..case.linguistics import source_units
from ..rubric.layered import (contract as layered_contract, validate as validate_layered,
                            catalog_for as layered_catalog)
from ..rubric.instance import (contract as instance_contract, validate as validate_instances,
                             catalog_for as instance_catalog)
from ..rubric.protocol import PROTOCOL
from ..workflow import load_inputs, read_json, sha256

VERDICTS = {"issue", "clear", "unassessed"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def evidence_span(text, evidence):
    start, end = evidence.get("start"), evidence.get("end")
    require(type(start) is int and type(end) is int
            and 0 <= start < end <= len(text)
            and text[start:end] == evidence.get("quote"),
            f"Evidence does not match exact source characters: {evidence}")


def indexed(items, key, expected=None):
    require(isinstance(items, list), f"Expected a list keyed by {key}")
    result = {}
    for item in items:
        value = item.get(key)
        require(value is not None and value not in result, f"Missing or duplicate {key}: {value}")
        result[value] = item
    if expected is not None:
        require(set(result) == set(expected), f"Incomplete {key} coverage")
    return result


def observation_refs(item, observations):
    refs = item.get("observation_refs")
    require(isinstance(refs, list) and len(set(refs)) == len(refs)
            and set(refs) <= set(observations), "Unknown or duplicate observation reference")
    verdict = item.get("verdict")
    require(verdict in VERDICTS, "Verdict must be issue, clear or unassessed")
    if verdict != "unassessed":
        require(bool(item.get("reason", "").strip()), "An assessed decision requires a reason")
    require(bool(refs) == (verdict == "issue"), "Only issue decisions must reference observations")
    return set(refs)


def validate_function_check(candidate, decision, units):
    contract = candidate.get("function_contract")
    if not contract or decision.get("verdict") == "unassessed":
        return
    check = decision.get("function_check")
    require(isinstance(check, dict), "Heading-function candidates require an explicit function_check")
    require(check.get("actual_role") in ("state_report", "action_plan", "bare_activity", "meta_description"),
            "Function check requires the actual matrix-clause role, not an unknown or embedded role")
    evidence_span(units[candidate["g"]]["text"], check.get("matrix_predicate", {}))
    if check["matrix_predicate"] != contract["matrix_predicate"]:
        override = check.get("predicate_override", {})
        require(override.get("candidate_role") in ("modifier", "complement", "quotation", "name")
                and bool(override.get("reason", "").strip()),
                "Function check must identify the matrix predicate, not an embedded state; "
                "correcting a surface candidate requires predicate_override")
        scope = override.get("scope_evidence", {})
        evidence_span(units[candidate["g"]]["text"], scope)
        require(all(scope["start"] <= span["start"] < span["end"] <= scope["end"]
                    for span in (check["matrix_predicate"], contract["matrix_predicate"])),
                "Predicate override must show both the embedded candidate and actual matrix predicate")
    require(bool(check.get("reason", "").strip()), "Function check requires a specific contextual reason")
    evidence = check.get("context_evidence")
    require(isinstance(evidence, list) and bool(evidence), "Function check requires original context evidence")
    for location in evidence:
        require(location.get("g") in units, "Function check context points to an unknown unit")
        evidence_span(units[location["g"]]["text"], location)
    if decision.get("verdict") == "clear" and check["actual_role"] != contract["expected_role"]:
        require(check.get("exception") in (
            "outline_description", "rule_or_example", "explicit_state_action_separation"),
            "A clear heading-function mismatch requires an explicit contextual exception")


def validate_terms(prepared, decisions, observations, calibrations, inventory=None):
    """Term review: the inventory decides familiarity, the decision records evidence."""
    inventory = inventory if inventory is not None else TermInventory()
    terms = indexed(decisions, "concept", [item["concept"] for item in prepared["terms"]])
    for term in prepared["terms"]:
        decision = terms[term["concept"]]
        refs = observation_refs(decision, observations)
        if decision["verdict"] == "unassessed":
            continue
        require(decision.get("sense", "").strip() and decision.get("sources_checked") is True
                and decision.get("explanation_checked") is True,
                "Term review requires a sense, completed source lookup and explanation review")
        hits = indexed(term["source_matches"], "id")
        accepted = decision.get("accepted_hits")
        require(isinstance(accepted, list) and len(set(accepted)) == len(accepted)
                and set(accepted) <= set(hits), "Unknown or duplicate accepted source match")
        evidence = {hits[key]["level"]: True for key in accepted}
        explanation = decision.get("explanation_span")
        require(type(decision.get("explanation_sufficient")) is bool,
                "explanation_sufficient must be a boolean")
        if explanation is not None:
            evidence_span(prepared["raw"], explanation)
        if decision["explanation_sufficient"]:
            require(explanation is not None, "A sufficient explanation requires a source span")
            evidence["E4"] = True

        # 术语库优先：库里登记过就按库的判定，绝不能"未登记也算通过"
        known = inventory.judge(term["concept"], explanation_quote=(
            decision.get("explanation_text") if decision["explanation_sufficient"] else None))
        if known["is_issue"] is None:
            raise ValueError(
                f"Term not in inventory, needs human confirmation: {term['concept']}")
        require(known["is_issue"] == (decision["verdict"] == "issue"),
                f"Term verdict conflicts with the project term inventory: {term['concept']} "
                f"(inventory says {known['verdict']}: {known['reason']})")

        calibration = next((item for item in calibrations
                            if item["concept"].casefold() == term["concept"].casefold()
                            and item["sense"] == decision["sense"]), None)
        label = classify_candidate(term["concept"], evidence, calibration=calibration)
        require((label in FAIL_CLASSES) == (decision["verdict"] == "issue"),
                f"Term verdict conflicts with verified evidence and calibration: {term['concept']}")
        for ref in refs:
            require(any(
                row["start"] + loc["start"] <= occurrence["start"]
                and row["start"] + loc["end"] >= occurrence["end"]
                for loc in observations[ref]["locations"]
                for row in prepared["units"] if row["g"] == loc["g"]
                for occurrence in term["occurrences"]),
                "Term observation must cover an occurrence of that concept")
def validate_version(prepared, reviewed, calibrations, *, layered_required=False, instance_required=False,
                     layered_expected=None, instance_expected=None, inventory=None):
    status = reviewed.get("status")
    require(status in ("pending", "full", "partial", "excluded"), "Unknown assessment status")
    if status == "excluded":
        require(bool(reviewed.get("exclusion_reason", "").strip()), "Excluded versions need a reason")
    if status in ("full", "partial"):
        reviewer = reviewed.get("reviewer", {})
        require(reviewer.get("kind") in ("human", "llm", "synthetic-demo")
                and bool(reviewer.get("identity", "").strip()), "Record who made the semantic judgments")
    units = indexed(prepared["units"], "g")
    require(list(units) == list(range(1, len(units) + 1)), "Prepared unit ids must be continuous")
    for unit in units.values():
        evidence_span(prepared["raw"], {"start": unit["start"], "end": unit["end"], "quote": unit["text"]})
    expected_units = source_units(prepared["raw"])
    require([{key: unit[key] for key in ("g", "text", "start", "end", "kind", "heading")}
             for unit in units.values()] == expected_units, "Prepared full-text unit coverage changed")
    observations = indexed(reviewed.get("observations"), "id")
    for observation in observations.values():
        require(all(
            observation.get(key, "").strip() for key in ("reason", "rewrite", "dedup_key")),
            "Observations require a reason, minimal rewrite and dedup_key")
        require(bool(observation.get("locations")), "An observation needs original-text locations")
        for location in observation["locations"]:
            require(location.get("g") in units, "Observation points to an unknown unit")
            evidence_span(units[location["g"]]["text"], location)
    remaining = 0
    candidates = indexed(prepared["candidates"], "id")
    judgments = indexed(reviewed.get("candidates"), "id", candidates)
    for key, decision in judgments.items():
        refs = observation_refs(decision, observations)
        candidate = candidates[key]
        require(candidate.get("g") in units, "Candidate points to an unknown unit")
        evidence_span(units[candidate["g"]]["text"], candidate["evidence"])
        if decision["verdict"] != "unassessed":
            require(bool(decision.get("context_check", "").strip()), "Candidate decisions need a context check")
        validate_function_check(candidate, decision, units)
        require(all(any(loc["g"] == candidate["g"] for loc in observations[ref]["locations"])
                    for ref in refs), "Candidate observation is not in the candidate unit")
        remaining += decision["verdict"] == "unassessed"
    validate_terms(prepared, reviewed.get("terms"), observations, calibrations, inventory=inventory)
    remaining += sum(item["verdict"] == "unassessed" for item in reviewed["terms"])
    remaining += validate_layered(
        reviewed.get("layered_review"), units, observations,
        required=layered_required, complete=status == "full", expected_contract=layered_expected)
    remaining += validate_instances(
        reviewed.get("instance_review"), prepared, reviewed.get("layered_review"), observations,
        required=instance_required, complete=status == "full", expected_contract=instance_expected)
    if status == "full":
        require(remaining == 0, "Full review cannot contain unassessed decisions")
    if status == "partial":
        require(remaining > 0, "Partial review must identify unassessed decisions")
    # 计分：100 − 有问题的自然语言单元数（word/phrase/sentence/passage/relationship 五层实例）
    # 一个实例内多个指标判 issue 只算 1 个问题；各层实例独立计数。
    # 缺少逐实例审核（instance_review）时无法按实例计分，不产出总分。
    instances = reviewed.get("instance_review", {}).get("instances", [])
    issue_instances = sum(
        1 for item in instances
        if any(check.get("verdict") == "issue" for check in item.get("checks", [])))
    score = 100 - issue_instances if status == "full" and instances else None
    return {"status": status, "score": score,
            "problem_count": issue_instances,
            "unassessed_decisions": remaining}


def validate_review(case_dir, *, require_complete=False, inventory=None):
    """Read frozen preparation and saved decisions; do not rerun candidate engines."""
    root = Path(case_dir)
    config, versions, _, _, calibrations, hashes = load_inputs(root)
    prepared_path = root / "prepared.json"
    prepared, review = read_json(prepared_path), read_json(root / "review.json")
    for artifact in (prepared, review):
        require(artifact.get("schema_version") == 1 and artifact.get("protocol") == PROTOCOL
                and artifact.get("case_id") == config["case_id"], "Artifact protocol or case_id changed")
        require(set(artifact.get("versions", {})) == set(versions), "Artifact version scope changed")
    require(prepared.get("input_sha256") == hashes, "Case inputs changed; archive and prepare a new review")
    require(prepared.get("calibrations") == calibrations, "Prepared calibration scope changed")
    require(review.get("prepared_sha256") == sha256(prepared_path.read_bytes()), "Preparation hash changed")
    results = {}
    layered_required = "layered_review_contract" in prepared or "layered_review_contract" in review
    layered_expected = review.get("layered_review_contract", prepared.get("layered_review_contract"))
    instance_expected = review.get("instance_review_contract", prepared.get("instance_review_contract"))
    version_contracts = review.get("version_review_contracts", {})
    require(isinstance(version_contracts, dict) and set(version_contracts) <= set(versions),
            "Unknown version in review catalog overrides")
    contract_keys = {"layered_review_contract", "instance_review_contract"}
    for declared in version_contracts.values():
        require(isinstance(declared, dict) and bool(declared) and set(declared) <= contract_keys,
                "Unknown per-version review catalog")
    for key, catalog, current in (
            ("layered_review_contract", layered_catalog, layered_contract),
            ("instance_review_contract", instance_catalog, instance_contract)):
        for artifact in (prepared, review):
            if key in artifact:
                catalog(artifact[key])
        if prepared.get(key) == current() and key in review:
            require(review[key] == current(), "Cannot downgrade a prepared review catalog")
        for declared in version_contracts.values():
            if key not in declared:
                continue
            catalog(declared[key])
            if prepared.get(key) == current() or review.get(key) == current():
                require(declared[key] == current(), "Cannot downgrade a required per-version review catalog")
    instance_required = "instance_review_contract" in prepared or "instance_review_contract" in review
    for side, source in versions.items():
        version = prepared["versions"][side]
        declared = version_contracts.get(side, {})
        require(all(version.get(key) == source[key] for key in ("raw", "query", "label")),
                "Prepared source text or actual query changed")
        results[side] = validate_version(version, review["versions"][side], calibrations,
                                         layered_required=layered_required or "layered_review_contract" in declared,
                                         instance_required=instance_required or "instance_review_contract" in declared,
                                         layered_expected=declared.get("layered_review_contract", layered_expected),
                                         instance_expected=declared.get("instance_review_contract", instance_expected),
                                         inventory=inventory)
    if require_complete:
        require(all(item["status"] in ("full", "excluded") for item in results.values()),
                "Some versions are pending or partial; no complete score is available")
    return {"schema_version": 1, "protocol": PROTOCOL, "case_id": config["case_id"],
            "versions": results, "valid_samples": sum(item["score"] is not None for item in results.values())}
