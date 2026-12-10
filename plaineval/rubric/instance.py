"""Occurrence-local inventories and judgments; never infer clear from no finding."""
from __future__ import annotations

import copy
import hashlib
import json

from .layered import (INDICATORS, LEGACY_REVISION as LEGACY_LAYERED_REVISION,
                            catalog_for as layered_catalog, contract as layered_contract)

REVISION = "occurrence-context-v2"
LEGACY_REVISION = "occurrence-context-v1"
SEARCHES = ("word_boundaries", "P1", "P2", "P3", "P4", "P5")
RELATIONS = {"R1": ("word", "phrase"), "R2": ("word", "sentence"),
             "R3": ("word", "passage"), "R4": ("phrase", "sentence"),
             "R5": ("phrase", "passage"), "R6": ("sentence", "passage")}


def contract(revision=REVISION):
    indicators = (INDICATORS if revision == REVISION else
                  layered_catalog(layered_contract(LEGACY_LAYERED_REVISION)))
    if revision not in (REVISION, LEGACY_REVISION):
        raise ValueError("Instance review: unknown revision")
    payload = json.dumps([SEARCHES, RELATIONS, indicators], ensure_ascii=False,
                         sort_keys=True).encode("utf-8")
    return {"revision": revision, "catalog_sha256": hashlib.sha256(payload).hexdigest()}


def catalog_for(declared):
    revision = declared.get("revision")
    if revision not in (REVISION, LEGACY_REVISION) or any(
            declared.get(k) != v for k, v in contract(revision).items()):
        raise ValueError("Instance review: catalog revision or hash changed")
    return (INDICATORS if revision == REVISION else
            layered_catalog(layered_contract(LEGACY_LAYERED_REVISION)))


def empty():
    return {**contract(), "structure_sha256": None, "discovery": [], "instances": []}


def structure_hash(layered):
    payload = json.dumps(layered["passages"], ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def discovery_hash(row):
    payload = json.dumps([row["words"], row["phrases"]], ensure_ascii=False,
                         sort_keys=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def span(unit, start=0, end=None):
    end = len(unit["text"]) if end is None else end
    return {"g": unit["g"], "start": start, "end": end, "quote": unit["text"][start:end]}


def contexts(layered):
    return {s["id"]: (p["id"], s) for p in layered["passages"] for s in p["sentences"]}


def inventory(audit, layered):
    """Derive mandatory instances from the explicit occurrence inventory, not findings."""
    ctx = contexts(layered)
    result = []

    def add(key, level, locations, sids, pids, **extra):
        result.append({"id": key, "level": level, "locations": locations,
                       "sentence_ids": sids, "passage_ids": pids, **extra})

    for row in audit["discovery"]:
        sid = row["sentence_id"]
        pid, _ = ctx[sid]
        for loc in row["words"]:
            key = f'w:{sid}:{loc["g"]}:{loc["start"]}:{loc["end"]}'
            add(key, "word", [loc], [sid], [pid])
        for phrase in row["phrases"]:
            add(f'p:{sid}:{phrase["id"]}', "phrase", phrase["locations"], [sid], [pid],
                kind=phrase["kind"], analysis=phrase.get("analysis"))
        add(f"s:{sid}", "sentence", row["locations"], [sid], [pid])
    for passage in layered["passages"]:
        rows = [r for r in audit["discovery"] if ctx[r["sentence_id"]][0] == passage["id"]]
        add(f'd:{passage["id"]}', "passage", [loc for r in rows for loc in r["locations"]],
            [r["sentence_id"] for r in rows], [passage["id"]])
    bases = list(result)
    for item in bases:
        targets = []
        if item["level"] in ("word", "phrase"):
            targets += [("R2" if item["level"] == "word" else "R4",
                         f's:{item["sentence_ids"][0]}'),
                        ("R3" if item["level"] == "word" else "R5",
                         f'd:{item["passage_ids"][0]}')]
        elif item["level"] == "sentence":
            targets.append(("R6", f'd:{item["passage_ids"][0]}'))
        if item["level"] == "word":
            targets += [("R1", p["id"]) for p in bases if p["level"] == "phrase"
                        and p["sentence_ids"] == item["sentence_ids"]
                        and any(a["g"] == b["g"] and a["start"] < b["end"] and b["start"] < a["end"]
                                for a in item["locations"] for b in p["locations"])]
        for relation, target in targets:
            add(f'{relation}:{item["id"]}>{target}', "relationship", item["locations"],
                item["sentence_ids"], item["passage_ids"],
                relation=relation, endpoints=[item["id"], target])
    return result


def indicator_ids(instance, catalog=None):
    return [key for key, value in (INDICATORS if catalog is None else catalog).items()
            if (key.startswith(instance["relation"] + ".") if instance["level"] == "relationship"
                else value["level"] == instance["level"])]


def synchronize(version, layered, previous=None, *, upgrade=False):
    """Seed an unassessed queue; preserve unchanged records, never overwrite judgments."""
    if not layered.get("boundaries_confirmed"):
        raise ValueError("Instance review: confirm complete sentence/passage boundaries first")
    previous = copy.deepcopy(previous or empty())
    catalog_for(previous)
    if any(previous.get(k) != v for k, v in contract().items()) and not upgrade:
        raise ValueError("Instance review: catalog upgrade required; archive and explicitly upgrade")
    if "revision" in layered and set(layered_catalog(layered)) != set(INDICATORS):
        raise ValueError("Instance review: upgrade the layered catalog first")
    fingerprint = structure_hash(layered)
    if previous["structure_sha256"] not in (None, fingerprint):
        raise ValueError("Instance review: structure changed; archive the existing instance audit")
    units = {u["g"]: u for u in version["units"]}
    existing = {r["sentence_id"]: r for r in previous["discovery"]}
    discovery = []
    for sid, (_, sentence) in contexts(layered).items():
        if sid in existing:
            discovery.append(existing[sid])
            continue
        words = []
        for g in sentence["unit_ids"]:
            unit = units[g]
            tokens = unit.get("tokens") or [
                {"start": i, "end": i + 1} for i in range(len(unit["text"]))]
            words.extend(span(unit, t["start"], t["end"]) for t in tokens
                         if any(c.isalnum() for c in unit["text"][t["start"]:t["end"]]))
        discovery.append({
            "sentence_id": sid, "locations": [span(units[g]) for g in sentence["unit_ids"]],
            "searches": {key: {"status": "unassessed", "reason": ""} for key in SEARCHES},
            "words": words, "phrases": []})
    audit = {**contract(), "structure_sha256": fingerprint, "discovery": discovery, "instances": []}
    changed_sentences = set()
    for row in discovery:
        fingerprint = discovery_hash(row)
        if row.get("inventory_sha256") != fingerprint:
            changed_sentences.add(row["sentence_id"])
            for search in row["searches"].values():
                search.update(status="unassessed", reason="")
            row["inventory_sha256"] = fingerprint
    saved = {item["id"]: item for item in previous["instances"]}
    for item in inventory(audit, layered):
        old = saved.get(item["id"])
        if (old is not None and {k: v for k, v in old.items() if k != "checks"} == item
                and not changed_sentences.intersection(item["sentence_ids"])):
            saved_checks = {c["id"]: c for c in old["checks"]}
        else:
            saved_checks = {}
        item["checks"] = [
            saved_checks.get(key, {"id": key, "applicability": "unassessed", "verdict": "unassessed",
                                   "reason": "", "evidence": [], "observation_refs": []})
            for key in indicator_ids(item)]
        audit["instances"].append(item)
    return audit


def validate(audit, version, layered, observations, *, required=False, complete=False, expected_contract=None):
    """Enforce local coverage; semantic discovery and judgments still require review."""
    def need(condition, message):
        if not condition:
            raise ValueError(f"Instance review: {message}")

    if audit is None:
        need(not required, "missing mandatory occurrence review")
        return 0
    catalog = catalog_for(audit)
    if expected_contract is not None:
        need(all(audit.get(k) == v for k, v in expected_contract.items()),
             "audit does not match the required catalog")
    if audit.get("structure_sha256") is None:
        need(not audit.get("discovery") and not audit.get("instances"), "unbound inventory")
        need(not complete, "unassessed instance inventory")
        return 1
    need(layered is not None and layered.get("boundaries_confirmed") is True,
         "confirmed sentence/passage structure required")
    if "revision" in layered:
        need(set(catalog) == set(layered_catalog(layered)), "layered and occurrence catalogs differ")
    need(audit["structure_sha256"] == structure_hash(layered), "structure changed")
    units, ctx = {u["g"]: u for u in version["units"]}, contexts(layered)

    def location(loc, allowed):
        g, start, end = loc.get("g"), loc.get("start"), loc.get("end")
        need(g in allowed and type(start) is int and type(end) is int
             and 0 <= start < end <= len(units[g]["text"])
             and units[g]["text"][start:end] == loc.get("quote"), "nonlocal or invalid evidence span")

    discovery = audit.get("discovery", [])
    need([r["sentence_id"] for r in discovery] == list(ctx), "every sentence needs its own discovery record")
    remaining = 0
    for row in discovery:
        sid = row["sentence_id"]
        gs = ctx[sid][1]["unit_ids"]
        need(row.get("inventory_sha256") == discovery_hash(row),
             "discovery inventory changed; synchronize and reopen affected judgments")
        need(row["locations"] == [span(units[g]) for g in gs], "discovery must retain the whole sentence")
        need(set(row["searches"]) == set(SEARCHES), "missing discovery search")
        for search in row["searches"].values():
            need(search["status"] in ("unassessed", "complete"), "unknown discovery status")
            remaining += search["status"] == "unassessed"
            if search["status"] == "complete":
                need(bool(search.get("reason", "").strip()), "discovery needs a local semantic account")
        covered = set()
        for word in row["words"]:
            location(word, gs)
            chars = {(word["g"], i) for i in range(word["start"], word["end"])
                     if units[word["g"]]["text"][i].isalnum()}
            need(bool(chars) and not covered.intersection(chars), "duplicate or empty word occurrence")
            covered.update(chars)
        expected = {(g, i) for g in gs for i, c in enumerate(units[g]["text"]) if c.isalnum()}
        need(covered == expected, "word inventory must cover every lexical character once")
        ids = []
        for phrase in row["phrases"]:
            need(isinstance(phrase.get("id"), str) and phrase["id"] and phrase["id"] not in ids,
                 "duplicate or missing phrase identity")
            ids.append(phrase["id"])
            need(phrase.get("kind") in ("phrase", "coordination"), "unknown phrase kind")
            need(bool(phrase.get("locations")), "phrase needs local spans")
            for loc in phrase["locations"]:
                location(loc, gs)
            if phrase["kind"] == "coordination" and phrase.get("analysis") is not None:
                analysis = phrase["analysis"]
                need(all(isinstance(analysis.get(k), str) and analysis[k].strip()
                         for k in ("shared_scope", "connection", "context_recovery")),
                     "coordination needs scope, connection and contextual recovery")
                need(len(analysis.get("members", [])) >= 2, "expand every coordination member")
                for member in analysis["members"]:
                    need(all(isinstance(member.get(k), str) and member[k].strip()
                             for k in ("predicate", "arguments", "function")),
                         "coordination members need predicate, arguments and semantic function")
                    need(bool(member.get("locations")), "coordination member needs original spans")
                    for loc in member["locations"]:
                        location(loc, gs)
                        need(any(p["g"] == loc["g"] and p["start"] <= loc["start"]
                                 and loc["end"] <= p["end"] for p in phrase["locations"]),
                             "coordination member outside its object")
    expected = inventory(audit, layered)
    actual = audit.get("instances", [])
    need(len(actual) == len(expected), "missing or extra occurrence instances; synchronize the inventory")
    referenced = set()
    for item, fixed in zip(actual, expected):
        need({k: v for k, v in item.items() if k != "checks"} == fixed,
             "occurrence identities, spans, endpoints or context changed; synchronize the inventory")
        checks = item.get("checks", [])
        need([c["id"] for c in checks] == indicator_ids(item, catalog), "missing or duplicate instance indicators")
        for check in checks:
            verdict, applicability = check.get("verdict"), check.get("applicability")
            need(verdict in ("unassessed", "clear", "issue", "not_applicable"), "unknown verdict")
            need(applicability in ("unassessed", "applicable", "not_applicable"), "unknown applicability")
            if verdict == "unassessed":
                remaining += 1
                need(not check.get("observation_refs"), "unassessed cannot cite issues")
                continue
            need(applicability == ("not_applicable" if verdict == "not_applicable" else "applicable"),
                 "decide applicability for this occurrence")
            need(bool(check.get("reason", "").strip()), "specific local judgment required")
            if item.get("kind") == "coordination":
                need(item.get("analysis") is not None, "expand coordination before judging it")
            evidence = check.get("evidence", [])
            need(bool(evidence), "local original evidence required")
            allowed = [g for sid in item["sentence_ids"] for g in ctx[sid][1]["unit_ids"]]
            for loc in evidence:
                location(loc, allowed)
            for anchor in item["locations"]:
                need(any(e["g"] == anchor["g"] and e["start"] <= anchor["start"]
                         and anchor["end"] <= e["end"] for e in evidence),
                     "evidence must cover this occurrence, not another example")
            refs = check.get("observation_refs")
            need(isinstance(refs, list) and len(refs) == len(set(refs))
                 and set(refs) <= set(observations), "unknown or duplicate observation")
            need(bool(refs) == (verdict == "issue"), "only issue must reference observations")
            for ref in refs:
                need(any(a["g"] == b["g"] and a["start"] < b["end"] and b["start"] < a["end"]
                         for a in item["locations"] for b in observations[ref]["locations"]),
                     "issue must concern this occurrence")
            referenced.update(refs)
    if complete:
        need(remaining == 0, "unassessed discovery or instance indicators prevent full review")
        need(referenced == set(observations), "some observations have no occurrence-local analysis")
    return remaining


def summary(audit):
    checks = [c for item in audit["instances"] for c in item["checks"]]
    return {"instances": len(audit["instances"]), "indicators": len(checks),
            "unassessed_indicators": sum(c["verdict"] == "unassessed" for c in checks),
            "unassessed_discovery": sum(s["status"] == "unassessed"
                                        for r in audit["discovery"] for s in r["searches"].values())}
