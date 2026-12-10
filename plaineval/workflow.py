"""Prepare versioned review inputs without making semantic judgments."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
import re
from pathlib import Path

from .grader import (calibrated, cohesion, completion,
               context, discourse, frame,
               information, relation, reply)
from .grader.familiarity import discover, load_inventory
from .case.linguistics import parse_dependencies, source_units, tokenize
from .rubric.layered import contract as layered_contract, template as layered_template
from .rubric.instance import contract as instance_contract, empty as instance_template
from .rubric.protocol import PROTOCOL

LAYERS = {
    "discourse": discourse, "information": information,
    "cohesion": cohesion, "reply": reply,
    "bindings": context, "completion": completion,
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def write_json(path, value):
    Path(path).write_bytes(json_bytes(value))


def case_file(root, name):
    if not isinstance(name, str) or not name:
        raise ValueError("A case file must have a nonempty relative filename")
    if Path(name).is_absolute():
        raise ValueError("Case filenames must be relative to the case directory")
    root = Path(root).resolve()
    path = (root / name).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise ValueError(f"Case file is outside the case directory: {name}") from None
    if not path.is_file():
        raise ValueError(f"Missing case file: {name}")
    return path


def load_inputs(case_dir):
    root = Path(case_dir).resolve()
    config = read_json(case_file(root, "case.json"))
    if config.get("schema_version") != 1 or not config.get("case_id"):
        raise ValueError("case.json requires schema_version=1 and a case_id")
    if not isinstance(config.get("versions"), dict) or not config["versions"]:
        raise ValueError("case.json requires at least one version")
    hashes = {"case.json": sha256((root / "case.json").read_bytes())}

    def read(name):
        path = case_file(root, name)
        if path in (root / "prepared.json", root / "review.json"):
            raise ValueError("Prepared and review artifacts cannot be used as case inputs")
        data = path.read_bytes()
        hashes[name] = sha256(data)
        return data.decode("utf-8")

    versions = {}
    for side, spec in config["versions"].items():
        if not re.fullmatch(r"[A-Za-z0-9_-]+", side):
            raise ValueError(f"Invalid version identifier: {side}")
        raw, query = read(spec["file"]), read(spec.get("query_file", config.get("query_file")))
        if not raw.strip() or not query.strip():
            raise ValueError(f"Version requires nonempty response and actual query: {side}")
        versions[side] = {"raw": raw, "query": query, "label": spec.get("label", side)}
    sources = {}
    for source in config.get("sources", []):
        if (source.get("level") not in ("E2", "E3") or not source.get("id")
                or source["id"] in sources or source["id"] == "query"):
            raise ValueError("Sources require unique ids and level E2 or E3; E5 is forbidden")
        sources[source["id"]] = {**source, "text": read(source["file"])}
    inventory = None
    if config.get("inventory_file"):
        if not config.get("general_screening"):
            raise ValueError("An inventory requires general_screening provenance")
        read(config["inventory_file"])
        inventory = load_inventory(str(root / config["inventory_file"]))
    calibrations = []
    if config.get("calibrations_file"):
        calibrations = json.loads(read(config["calibrations_file"]))["entries"]
    seen = set()
    for item in calibrations:
        if (not all(item.get(key) for key in ("concept", "sense", "source"))
                or not isinstance(item.get("familiar"), bool)):
            raise ValueError("Calibration requires concept, sense, familiar bool and source")
        key = (item["concept"].casefold(), item["sense"])
        if key in seen:
            raise ValueError("Duplicate calibration for the same concept and sense")
        seen.add(key)
    return config, versions, sources, inventory, calibrations, hashes


def structural_candidates(rows, raw, query, entity_aliases=None):
    report = relation.analyze_document(rows, raw=raw)
    analyses = {
        key: {item["g"]: item for item in module.analyze_document(
            rows, query=query, raw=raw,
            **({"entity_aliases": entity_aliases} if key == "cohesion" else {}))}
        for key, module in LAYERS.items()}
    relation_rows = {row["g"]: row for row in report["units"]}
    candidates = []
    for row in rows:
        g, text = row["g"], row["text"]
        row["analyses"] = {key: items[g] for key, items in analyses.items()}
        row["analyses"]["feedback"] = calibrated.calibrated_assertions(
            text, query=query, addressed=bool(re.search(r"你|您", query)))
        row["analyses"]["frames"] = frame.frame_assertions(text)
        row["analyses"]["relations"] = relation_rows[g]
        pools = {
            "feedback": row["analyses"]["feedback"], "frames": row["analyses"]["frames"],
            "relations": [item for item in relation_rows[g]["records"] if item["status"] == "candidate"],
            **{key: items[g].get("candidates", []) for key, items in analyses.items()},
        }
        for layer, items in pools.items():
            for item in items:
                evidence = item.get("evidence") or {
                    key: item[key] for key in ("start", "end", "quote")}
                candidates.append({
                    "id": f'{g}:{layer}:{len(candidates) + 1}', "g": g, "layer": layer,
                    "rule": item["rule"], "evidence": evidence,
                    "requirement": item.get("requirement", item.get("assertion", "")),
                    "automatic_error": False,
                    **({"function_contract": item["function_contract"]}
                       if "function_contract" in item else {}),
                })
    return candidates


def build_preparation(case_dir, stanza_model_dir=None):
    config, versions, sources, inventory, calibrations, hashes = load_inputs(case_dir)
    prepared = {
        "schema_version": 1, "protocol": PROTOCOL, "case_id": config["case_id"],
        "title": config.get("title", config["case_id"]), "input_sha256": hashes,
        "layered_review_contract": layered_contract(),
        "instance_review_contract": instance_contract(),
        "libraries": {"python": platform.python_version(),
                      "jieba": importlib.metadata.version("jieba")},
        "engine_revisions": {
            **{key: module.REVISION for key, module in LAYERS.items()},
            "feedback": calibrated.REVISION, "frames": frame.REVISION,
            "relations": relation.REVISION,
        },
        "general_screening": config.get("general_screening"),
        "calibrations": calibrations, "versions": {},
    }
    if stanza_model_dir:
        prepared["libraries"]["stanza"] = importlib.metadata.version("stanza")
        folder = Path(stanza_model_dir)
        resources = [folder / "resources.json", *sorted((folder / "zh-hans").rglob("*.pt"))]
        if not resources[0].is_file() or len(resources) == 1:
            raise ValueError("Stanza model directory requires resources.json and zh-hans model files")
        prepared["stanza_resources"] = {
            str(path.relative_to(folder)): sha256(path.read_bytes()) for path in resources}
    for side, version in versions.items():
        rows = source_units(version["raw"])
        if not rows:
            raise ValueError(f"Response has no reviewable units: {side}")
        for row in rows:
            row["tokens"] = tokenize(row["text"])
        if stanza_model_dir:
            parsed = parse_dependencies([row["text"] for row in rows], stanza_model_dir)
            for row, dependencies in zip(rows, parsed):
                row["dependencies"] = dependencies
        candidates = structural_candidates(rows, version["raw"], version["query"], config.get("entity_aliases"))
        terms = []
        found = discover(version["raw"], inventory) if inventory is not None else []
        for concept in dict.fromkeys(item["concept"] for item in found):
            matches = []
            pattern = next(pattern for name, pattern in inventory if name == concept)
            for source in [{"id": "query", "level": "E1", "text": version["query"]}, *sources.values()]:
                for match in pattern.finditer(source["text"]):
                    if match.end() > match.start():
                        matches.append({
                            "id": f'h{len(matches) + 1}', "source_id": source["id"], "level": source["level"],
                            "start": match.start(), "end": match.end(), "quote": match.group(),
                            "context": source["text"][max(0, match.start() - 40):match.end() + 40],
                        })
            terms.append({"concept": concept,
                          "occurrences": [item for item in found if item["concept"] == concept],
                          "source_matches": matches})
        prepared["versions"][side] = {
            **version, "units": rows, "candidates": candidates, "terms": terms}
    return prepared


def review_template(prepared, preparation_sha):
    result = {"schema_version": 1, "protocol": PROTOCOL, "case_id": prepared["case_id"],
              "prepared_sha256": preparation_sha, "versions": {}}
    for side, version in prepared["versions"].items():
        result["versions"][side] = {
            "status": "pending", "reviewer": {"kind": "", "identity": "", "prompt_version": "",
                                            "model_parameters": {}},
            "candidates": [{"id": item["id"], "verdict": "unassessed", "reason": "",
                            "context_check": "", "observation_refs": [],
                            **({"function_check": None} if "function_contract" in item else {})}
                           for item in version["candidates"]],
            "terms": [{"concept": item["concept"], "sense": "", "sources_checked": False,
                       "accepted_hits": [], "explanation_checked": False, "explanation_span": None,
                       "explanation_sufficient": False, "verdict": "unassessed",
                       "reason": "", "observation_refs": []} for item in version["terms"]],
            "observations": [],
            "layered_review": layered_template(),
            "instance_review": instance_template(),
        }
    return result


def prepare_case(case_dir, *, force=False, stanza_model_dir=None):
    root = Path(case_dir)
    targets = [root / "prepared.json", root / "review.json"]
    if not force and any(path.exists() for path in targets):
        raise ValueError("Review files already exist; archive them or explicitly use --force")
    prepared = build_preparation(root, stanza_model_dir)
    payload = json_bytes(prepared)
    review = review_template(prepared, sha256(payload))
    targets[0].write_bytes(payload)
    write_json(targets[1], review)
    return prepared, review
