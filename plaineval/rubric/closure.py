"""Exhaustive, source-bound execution over an explicitly supplied inventory.

``seed_document`` retains Unicode code-point offsets, not UTF-8/UTF-16 offsets.
``run_document`` calls a synchronous ``model(request) -> dict`` when necessary.
Its optional ``on_checkpoint(snapshot)`` receives a resumable, independent audit
after each settled extraction/judgment batch; persistence errors propagate.
FIELD_SCHEMA and each request's response_schema are JSON Schemas. Model facts
and decisions remain unverified semantic judgments; completion describes only
the declared inventory, not discovery completeness or semantic truth.
"""
from __future__ import annotations

import copy
import hashlib
import json

from .indicators import RUBRICS, rubric
from .layered import INDICATORS, OBJECTS


REVISION = "semantic-closure-v2"
_CATALOG_SHA256 = "18bcee4979f6b6532444ee7c02e96176defd7c0182dd2b650497c45e0b30eb5b"
_VERDICTS = ("clear", "issue", "not_applicable", "unassessed")
_LEVELS = ("word", "phrase", "sentence", "passage", "relationship")


def _record(properties):
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


def _array(items, minimum=0):
    return {"type": "array", "items": items, "minItems": minimum}


def _enum(*values):
    return {"type": "string", "enum": list(values)}


_TEXT = {"type": "string", "minLength": 1}
_SPAN = _record({"start": {"type": "integer", "minimum": 0},
                 "end": {"type": "integer", "minimum": 1}, "quote": _TEXT})
_EVIDENCE = _array(_SPAN)
_SUPPORTED = _array(_SPAN, 1)


def _family(description, items):
    def branch(state):
        reviewed = state == "reviewed"
        properties = {
            "state": {"const": state},
            "reason": _TEXT if state != "unknown" else {"type": "string"},
            "evidence": _SUPPORTED if state != "unknown" else _EVIDENCE,
            "items": _array(items, 1) if reviewed else {"type": "array", "maxItems": 0},
        }
        return _record(properties)
    return {"description": description,
            "oneOf": [branch(state) for state in ("unknown", "not_applicable", "reviewed")]}


FIELD_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": REVISION,
    "description": (
        "Fixed semantic facts, not indicator verdict flags. reviewed means the entire "
        "family was explicitly examined for this object in its linked contexts; it is "
        "not a claim of model truth. Unknown is never an empty reviewed analysis. "
        "Every evidence span uses absolute Unicode code-point offsets into source.text. "
        "Evidence must be within this object's locations or its directly linked contexts. "
        "Facts describe the current object, not all facts in its surrounding paragraph."
    ),
    "type": "object",
    "properties": {
        "readings": _family(
            "Enumerate context-tested interpretations, including eliminated candidates. "
            "material means the reading changes understanding or action relative to "
            "another viable interpretation; excluded candidates need source grounds. "
            "Every reading must expose concrete assignments of semantic slots (sense, "
            "referent, attachment, scope, predicate role, etc.) to values; a generic "
            "whole-sentence paraphrase without those assignments is not an analysis.",
            _record({"meaning": _TEXT, "material": {"type": "boolean"},
                     "disposition": _enum("viable", "excluded"),
                     "assignments": _array(_record({
                         "slot": _TEXT, "value": _TEXT, "evidence": _SUPPORTED}), 1),
                     "evidence": _SUPPORTED})),
        "selection": _family(
            "Exhaustive predicate/modifier selection relations in this object. Actual "
            "and context-allowed types use the SAME semantic type vocabulary, chosen "
            "for this context, not part-of-speech tags. actual_types are still-possible "
            "types, not a bag of unrelated descriptive labels. No universal lexical "
            "prohibition may replace the context-conditioned allowed types.",
            _record({"predicate": _TEXT, "role": _TEXT,
                     "actual_types": _array(_TEXT, 1),
                     "allowed_types": _array(_TEXT, 1), "evidence": _SUPPORTED})),
        "bindings": _family(
            "Required predicate roles and their actual fillers. Candidates are alternative "
            "recoveries (a plural group can be ONE referent), not arbitrary paraphrases. "
            "A licensed ellipsis needs one recoverable referent and licensing_evidence "
            "from this object or an actual linked antecedent/header. Missing means "
            "explicitly reviewed and absent, never merely not extracted.",
            _record({
                "role": _TEXT, "required": {"type": "boolean"},
                "realization": _enum("expressed", "licensed_ellipsis", "missing", "ambiguous"),
                "candidates": _array(_record({"referent": _TEXT, "evidence": _SUPPORTED})),
                "licensing_evidence": _EVIDENCE, "evidence": _SUPPORTED,
            })),
        "relations": _family(
            "Exhaustive semantic relations needed for the combination in this position, "
            "with endpoints and what the source actually expresses. required_relation "
            "and expressed_relation are explanatory prose, NOT canonical IDs: unequal "
            "wording never proves incompatible meanings, nor does equal wording prove "
            "equivalence. relation_match explicitly records a source-grounded semantic "
            "comparison: equivalent, incompatible, unknown, or not_applicable when no "
            "relation is expressed/recovered. realization_reason must explain that "
            "analysis using the item's source evidence. expressed means an actual "
            "relation is expressed; only an explicit equivalent comparison establishes "
            "that it realizes the required relation. An incompatible comparison needs "
            "an actual semantic conflict, not different paraphrases. Relation descriptions "
            "are case-dependent, e.g. recommendation-to-adoption or nominal-label; "
            "a legitimate noun label does not require inventing an adoption action. "
            "Licensed omitted bridges require actual source licensing evidence and "
            "an equivalent recovered relation. expressed_relation is null for omitted "
            "relations, including licensed ellipsis. missing requires null expressed_relation, "
            "not_applicable relation_match and no licensing evidence. Conflicting or "
            "uncertain facts must remain unknown, not be repaired into an issue.",
            _record({
                "source": _TEXT, "target": _TEXT, "required_relation": _TEXT,
                "expressed_relation": {"type": ["string", "null"], "minLength": 1},
                "realization": _enum("expressed", "licensed_ellipsis", "missing", "ambiguous"),
                "relation_match": _enum("equivalent", "incompatible", "unknown", "not_applicable"),
                "realization_reason": _TEXT,
                "licensing_evidence": _EVIDENCE, "evidence": _SUPPORTED,
            })),
        "explanations": _family(
            "Concept familiarity for the actual target reader and explanation of its "
            "current use. Familiarity needs reader/meaning-matched source support, not "
            "the concept's occurrence in this very text. Do not invent external reader "
            "knowledge. Sufficient explanation needs actual definition/example evidence; "
            "insufficient is a completed search, not an empty default. Reader calibration "
            "may instead be cited with reader_context_paths: nonempty JSON Pointers into "
            "the frozen evaluation_context containing the actual reader/query calibration. "
            "Those references never replace the required source evidence for the concept.",
            _record({
                "concept": _TEXT, "reader_basis": _enum("familiar", "unfamiliar", "unknown"),
                "explanation": _enum("sufficient", "insufficient", "not_needed", "unknown"),
                "reader_context_paths": _array(_TEXT),
                "reader_evidence": _EVIDENCE, "explanation_evidence": _EVIDENCE,
                "evidence": _SUPPORTED,
            })),
    },
    "additionalProperties": False,
}
FIELD_SCHEMA["required"] = list(FIELD_SCHEMA["properties"])

# Explicitly enumerate the frozen catalog: additions must not silently get a default.
ROUTES = {
    "W1.1": "model", "W1.2": "competing_readings",
    "W2.1": "model", "W2.2": "explanation",
    "W3.1": "model", "W3.2": "model", "W3.3": "model", "W3.4": "model",
    "W4.1": "model", "W4.2": "model",
    "P1.1": "selection_compatibility", "P1.2": "relation_realization",
    "P2.1": "model", "P2.2": "model", "P3.1": "model", "P3.2": "model",
    "P4.1": "model", "P4.2": "model", "P5.1": "model", "P5.2": "model",
    "S1.1": "model", "S1.2": "model", "S2.1": "required_binding", "S2.2": "model",
    "S3.1": "model", "S3.2": "model", "S4.1": "model", "S4.2": "model",
    "S5.1": "model", "S5.2": "model", "S6.1": "model", "S6.2": "competing_readings",
    "D1.1": "model", "D1.2": "model", "D2.1": "model", "D2.2": "model",
    "D3.1": "model", "D3.2": "model", "D4.1": "model", "D4.2": "model",
    "D5.1": "model", "D5.2": "model", "D6.1": "model", "D6.2": "model",
    "D7.1": "model", "D7.2": "model",
    "R1.1": "model", "R1.2": "endpoint_combination", "R2.1": "model", "R2.2": "model",
    "R3.1": "model", "R3.2": "model", "R3.3": "model",
    "R4.1": "model", "R4.2": "model", "R5.1": "model", "R5.2": "model",
    "R6.1": "model", "R6.2": "model",
}
_REQUIRED = {
    "model": [], "competing_readings": ["readings"],
    "selection_compatibility": ["selection"], "required_binding": ["bindings"],
    "relation_realization": ["relations"], "explanation": ["explanations"],
    "endpoint_combination": [],
}


def _hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


_SCHEMA_SHA256 = _hash({"fields": FIELD_SCHEMA, "routes": ROUTES})


def _need(condition, reason):
    if not condition:
        raise ValueError(f"Semantic closure: {reason}")


def _catalog():
    derived = {
        f"{key}.{index}": {"object_id": key, "level": level, "object": name,
                           "criterion": criterion}
        for key, level, name, *criteria in OBJECTS
        for index, criterion in enumerate(criteria, 1)
    }
    _need(len(ROUTES) == 59 and set(ROUTES) == set(INDICATORS) == set(RUBRICS)
          and INDICATORS == derived, "unknown criterion or catalog drift")
    _need(_hash({"indicators": INDICATORS, "objects": OBJECTS, "rubrics": RUBRICS})
          == _CATALOG_SHA256, "criterion/rubric catalog drift; explicit migration required")
    _need(_hash({"fields": FIELD_SCHEMA, "routes": ROUTES}) == _SCHEMA_SHA256,
          "field schema or routing drift")


def _json_value(value):
    ancestors = set()

    def visit(node):
        if isinstance(node, (dict, list)):
            _need(id(node) not in ancestors, "circular JSON structure")
            ancestors.add(id(node))
            if isinstance(node, dict):
                _need(all(type(key) is str for key in node), "JSON object keys must be strings")
                children = node.values()
            else:
                children = node
            for child in children:
                visit(child)
            ancestors.remove(id(node))
        else:
            _need(node is None or type(node) in (str, int, float, bool), "non-JSON value")
    visit(value)
    # Serialize once, not once per subtree in a 100,000-check audit.
    json.dumps(value, ensure_ascii=False, allow_nan=False)


def _shape(value, schema, path="response", root=None):
    """Validate the JSON Schema subset used by this module, without dependencies."""
    root = schema if root is None else root
    if "$ref" in schema:
        target = root
        _need(schema["$ref"].startswith("#/"), f"{path}: nonlocal schema reference")
        for component in schema["$ref"][2:].split("/"):
            target = target[component]
        _shape(value, target, path, root)
        return
    for constraint in schema.get("allOf", []):
        _shape(value, constraint, path, root)
    if "if" in schema:
        try:
            _shape(value, schema["if"], path, root)
        except ValueError:
            branch = "else"
        else:
            branch = "then"
        if branch in schema:
            _shape(value, schema[branch], path, root)
    if "oneOf" in schema:
        matches = 0
        for alternative in schema["oneOf"]:
            try:
                _shape(value, alternative, path, root)
                matches += 1
            except ValueError:
                pass
        _need(matches == 1, f"{path}: does not match exactly one allowed shape/state")
        return
    if "const" in schema:
        _need(type(value) is type(schema["const"]) and value == schema["const"],
              f"{path}: incorrect constant")
    if "enum" in schema:
        _need(value in schema["enum"], f"{path}: unknown value")
    kind = schema.get("type")
    kinds = kind if isinstance(kind, list) else [kind]
    types = {"object": dict, "array": list, "string": str,
             "integer": int, "boolean": bool, "null": type(None)}
    if kind:
        _need(any(type(value) is types[k] for k in kinds), f"{path}: incorrect type")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        _need(set(schema.get("required", [])) <= set(value), f"{path}: missing fields")
        if schema.get("additionalProperties") is False:
            _need(set(value) <= set(properties), f"{path}: extra fields")
        for key, subschema in properties.items():
            if key in value:
                _shape(value[key], subschema, f"{path}.{key}", root)
    elif isinstance(value, list):
        _need(len(value) >= schema.get("minItems", 0), f"{path}: empty/missing items")
        _need(len(value) <= schema.get("maxItems", len(value)), f"{path}: too many items")
        for item in value:
            if "items" in schema:
                _shape(item, schema["items"], f"{path}[]", root)
        if "contains" in schema:
            count = 0
            for item in value:
                try:
                    _shape(item, schema["contains"], f"{path}[]", root)
                    count += 1
                except ValueError:
                    pass
            _need(schema.get("minContains", 1) <= count <= schema.get("maxContains", len(value)),
                  f"{path}: missing/duplicate requested ID")
    elif isinstance(value, str):
        _need(len(value.strip()) >= schema.get("minLength", 0), f"{path}: empty text")
    elif type(value) is int:
        _need(value >= schema.get("minimum", value), f"{path}: value below minimum")


def _spans(raw, spans, allowed=None, *, required=False):
    _shape(spans, _SUPPORTED if required else _EVIDENCE, "evidence/locations")
    seen = set()
    for span in spans:
        start, end = span["start"], span["end"]
        _need(0 <= start < end <= len(raw) and raw[start:end] == span["quote"],
              "span does not align with bound source")
        _need((start, end) not in seen, "duplicate location/evidence")
        seen.add((start, end))
        if allowed is not None:
            _need(any(a["start"] <= start < end <= a["end"] for a in allowed),
                  "evidence is outside object and actual linked contexts")


def _allowed(obj, by_id):
    return obj["locations"] + [
        loc for cid in obj["context_ids"] for loc in by_id[cid]["locations"]]


def _field_evidence(value, raw, allowed):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "evidence" or key.endswith("_evidence"):
                _spans(raw, item, allowed)
            else:
                _field_evidence(item, raw, allowed)
    elif isinstance(value, list):
        for item in value:
            _field_evidence(item, raw, allowed)


def _context_paths(value, context):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "reader_context_paths":
                _need(len(item) == len(set(item)), "duplicate reader context reference")
                for pointer in item:
                    _need(pointer.startswith("/"), "reader context reference must be a JSON Pointer")
                    target = context
                    try:
                        for token in pointer[1:].split("/"):
                            _need("~" not in token.replace("~0", "").replace("~1", ""),
                                  "invalid escape in reader context JSON Pointer")
                            token = token.replace("~1", "/").replace("~0", "~")
                            if isinstance(target, list):
                                _need(token.isascii() and token.isdigit()
                                      and str(int(token)) == token,
                                      "invalid reader context array reference")
                                target = target[int(token)]
                            else:
                                _need(isinstance(target, dict), "invalid reader context reference")
                                target = target[token]
                    except (KeyError, IndexError):
                        raise ValueError(f"Semantic closure: unknown reader context reference {pointer}") from None
                    _need(target is not None and target != "" and target != [] and target != {},
                          "reader context reference has no calibration content")
            else:
                _context_paths(item, context)
    elif isinstance(value, list):
        for item in value:
            _context_paths(item, context)


def _fields(fields, raw, allowed, names=None, evaluation_context=None):
    names = list(FIELD_SCHEMA["properties"]) if names is None else names
    schema = _record({name: FIELD_SCHEMA["properties"][name] for name in names})
    _shape(fields, schema, "fields")
    _field_evidence(fields, raw, allowed)
    _context_paths(fields, evaluation_context or {})


def _objects(raw, objects, *, seed=False, evaluation_context=None):
    _need(type(objects) is list, "objects must be a list")
    by_id = {}
    for obj in objects:
        _need(type(obj) is dict, "object must be a dictionary")
        oid = obj.get("id")
        _need(type(oid) is str and bool(oid.strip()) and oid not in by_id,
              "missing or duplicate object ID")
        _need(obj.get("level") in _LEVELS, f"{oid}: invalid level")
        _spans(raw, obj.get("locations"), required=True)
        ids = obj.get("context_ids")
        _need(type(ids) is list and all(type(cid) is str for cid in ids)
              and len(ids) == len(set(ids)) and oid not in ids,
              f"{oid}: invalid/duplicate/self context IDs")
        _need(type(obj.get("syntax")) is dict, f"{oid}: syntax must be a JSON dictionary")
        if obj["level"] == "relationship":
            _need(obj.get("relation") in ("R1", "R2", "R3", "R4", "R5", "R6"),
                  f"{oid}: missing or unknown relationship")
        else:
            _need("relation" not in obj, f"{oid}: relation requires relationship level")
        if seed and "fields" not in obj:
            obj["fields"] = {
                name: {"state": "unknown", "reason": "", "evidence": [], "items": []}
                for name in FIELD_SCHEMA["properties"]}
        by_id[oid] = obj
    known_ids = set(by_id)
    for obj in objects:
        _need(set(obj["context_ids"]) <= known_ids, f'{obj["id"]}: unknown context ID')
        _fields(obj.get("fields"), raw, _allowed(obj, by_id),
                evaluation_context=evaluation_context)
    _json_value(objects)
    return by_id


def seed_document(raw: str, objects: list[dict], source_id: str = "A", *,
                  evaluation_context=None) -> dict:
    """Copy and validate every inventory object; no discovery or clear defaults.

    Optional pre-supplied ``fields`` must satisfy FIELD_SCHEMA in full. Overlap
    can represent related constituents and is retained; duplicate spans within
    one object's locations are invalid. Only direct context links license
    evidence outside the object itself. Optional evaluation_context is a frozen
    JSON dictionary of the actual task/query/reader calibration, not past findings.
    """
    _catalog()
    _need(type(raw) is str, "source text must be a string")
    _need(type(source_id) is str and bool(source_id.strip()), "source ID must be nonempty")
    _need(evaluation_context is None or type(evaluation_context) is dict,
          "evaluation_context must be a JSON dictionary or None")
    context = copy.deepcopy(evaluation_context if evaluation_context is not None else {})
    _json_value(context)
    saved = copy.deepcopy(objects)
    _objects(raw, saved, seed=True, evaluation_context=context)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return {"revision": REVISION, "schema_revision": REVISION,
            "catalog_sha256": _CATALOG_SHA256, "schema_sha256": _SCHEMA_SHA256,
            "source_sha256": digest,
            "evaluation_context": context, "evaluation_context_sha256": _hash(context),
            "source": {"id": source_id, "text": raw, "sha256": digest}, "objects": saved}


def _indicator_ids(obj):
    return [key for key, item in INDICATORS.items()
            if (key.startswith(obj["relation"] + ".") if obj["level"] == "relationship"
                else item["level"] == obj["level"])]


def _unique_evidence(value):
    spans = []

    def collect(node):
        if isinstance(node, dict):
            for key, item in node.items():
                if key == "evidence" or key.endswith("_evidence"):
                    for loc in item:
                        if loc not in spans:
                            spans.append(copy.deepcopy(loc))
                else:
                    collect(item)
        elif isinstance(node, list):
            for item in node:
                collect(item)
    collect(value)
    return spans


def _endpoint_combination(obj, by_id):
    endpoints = obj["syntax"].get("endpoints")
    pending = ("unassessed", "Need the actual word/phrase endpoints and reviewed whole-phrase facts.", [])
    if not (by_id and isinstance(endpoints, list) and len(endpoints) == 2
            and all(type(oid) is str and oid in by_id for oid in endpoints)):
        return pending
    bases = {by_id[oid]["level"]: by_id[oid] for oid in endpoints}
    if set(bases) != {"word", "phrase"}:
        return pending
    word, phrase = bases["word"], bases["phrase"]
    if not all(any(p["start"] <= w["start"] < w["end"] <= p["end"]
                   for p in phrase["locations"]) for w in word["locations"]):
        return pending
    explanation = phrase["fields"]["explanations"]
    expression = "".join(loc["quote"] for loc in phrase["locations"])
    if explanation["state"] == "reviewed" and not any(
            item["concept"] == expression for item in explanation["items"]):
        return pending
    compatibility = _execute("selection_compatibility", phrase, by_id)
    explained = _execute("explanation", phrase, by_id)
    evidence = _unique_evidence({"evidence": compatibility[2] + explained[2]})
    allowed = _allowed(obj, by_id)
    if any(not any(a["start"] <= loc["start"] < loc["end"] <= a["end"] for a in allowed)
           for loc in evidence):
        return "unassessed", "Endpoint evidence is not licensed by this relationship's contexts.", []
    states = (compatibility[0], explained[0])
    verdict = ("unassessed" if "unassessed" in states else "issue" if "issue" in states
               else "not_applicable" if all(s == "not_applicable" for s in states) else "clear")
    reason = (f'Reused phrase endpoint {phrase["id"]}: selection: {compatibility[1]}; '
              f'whole-expression explanation: {explained[1]}')
    return verdict, reason, evidence


def _execute(operator, obj, by_id=None):
    if operator == "model":
        return "unassessed", "Criterion requires explicit rubric-based model judgment.", []
    if operator == "endpoint_combination":
        return _endpoint_combination(obj, by_id)
    family = obj["fields"][_REQUIRED[operator][0]]
    if family["state"] == "unknown":
        return "unassessed", f"Missing reviewed semantic family: {_REQUIRED[operator][0]}.", []
    if family["state"] == "not_applicable":
        return "not_applicable", family["reason"], copy.deepcopy(family["evidence"])
    items = family["items"]
    states, notes = [], []
    if operator == "competing_readings":
        viable = [item for item in items if item["disposition"] == "viable"]
        if not viable:
            states = ["unassessed"]
        else:
            states = ["issue" if len(viable) > 1 and any(item["material"] for item in viable)
                      else "clear"]
        notes = [f'{item["disposition"]}: {item["meaning"]} (material={item["material"]}); '
                 f'assignments={[(a["slot"], a["value"]) for a in item["assignments"]]}'
                 for item in items]
    elif operator == "selection_compatibility":
        for item in items:
            actual, allowed = set(item["actual_types"]), set(item["allowed_types"])
            states.append("clear" if actual <= allowed else
                          "issue" if actual.isdisjoint(allowed) else "unassessed")
            notes.append(f'{item["predicate"]}/{item["role"]}: actual={item["actual_types"]}; '
                         f'context-allowed={item["allowed_types"]}')
    elif operator == "required_binding":
        for item in items:
            if not item["required"]:
                continue
            realization, candidates = item["realization"], item["candidates"]
            if realization == "missing" and not candidates:
                state = "issue"
            elif realization == "ambiguous" and len(candidates) >= 2:
                state = "issue"
            elif realization in ("expressed", "licensed_ellipsis") and len(candidates) == 1:
                state = ("clear" if realization == "expressed" or item["licensing_evidence"]
                         else "unassessed")
            else:
                state = "unassessed"
            states.append(state)
            notes.append(f'{item["role"]}: {realization}; '
                         f'candidates={[c["referent"] for c in candidates]}')
    elif operator == "relation_realization":
        for item in items:
            realization, expressed = item["realization"], item["expressed_relation"]
            match, licensed = item["relation_match"], bool(item["licensing_evidence"])
            if realization == "expressed" and expressed is not None and not licensed:
                state = ("clear" if match == "equivalent" else
                         "issue" if match == "incompatible" else "unassessed")
            elif (realization == "missing" and expressed is None
                  and match == "not_applicable" and not licensed):
                state = "issue"
            elif (realization == "licensed_ellipsis" and expressed is None
                  and match == "equivalent" and licensed):
                state = "clear"
            else:
                state = "unassessed"
            states.append(state)
            notes.append(f'{item["source"]} -> {item["target"]}: required='
                         f'{item["required_relation"]}; expressed={expressed}; {realization}; '
                         f'match={match}; grounding={item["realization_reason"]}')
    elif operator == "explanation":
        for item in items:
            basis, explanation = item["reader_basis"], item["explanation"]
            if (basis == "unknown"
                    or not (item["reader_evidence"] or item["reader_context_paths"])
                    or explanation == "unknown"):
                state = "unassessed"
            elif basis == "familiar" and explanation == "not_needed":
                state = "not_applicable"
            elif explanation == "sufficient" and item["explanation_evidence"]:
                state = "clear"
            elif basis == "unfamiliar" and explanation == "insufficient":
                state = "issue"
            else:
                state = "unassessed"
            states.append(state)
            notes.append(f'{item["concept"]}: reader={basis}; explanation={explanation}')
    else:
        raise ValueError(f"Semantic closure: unknown operator {operator}")
    # Do not let a known issue (or an empty list) mask unresolved premises.
    if not states or "unassessed" in states:
        verdict = "unassessed"
    elif "issue" in states:
        verdict = "issue"
    elif all(state == "not_applicable" for state in states):
        verdict = "not_applicable"
    else:
        verdict = "clear"
    return verdict, "; ".join(notes) or "No usable required semantic premises.", _unique_evidence(family)


def _check(obj, key, by_id):
    operator = ROUTES[key]
    verdict, reason, evidence = _execute(operator, obj, by_id)
    return {"object_id": obj["id"], "indicator_id": key, "verdict": verdict,
            "reason": reason, "evidence": evidence, "operator": operator,
            "required_fields": list(_REQUIRED[operator]),
            "required_endpoint_fields": (
                {"phrase": ["selection", "explanations"]} if operator == "endpoint_combination" else {}),
            "execution_mode": "model" if operator == "model" else "code",
            "execution_trace": [] if operator == "model" else [f"code:{verdict}"],
            "model_failures": []}


def _compact(item, names=()):
    record = {key: copy.deepcopy(item[key]) for key in ("id", "level", "syntax")}
    record["locations"] = [
        {"start": loc["start"], "end": loc["end"]} for loc in item["locations"]]
    record["context_ids"] = list(item["context_ids"])
    if "relation" in item:
        record["relation"] = item["relation"]
    record["fields"] = {
        name: copy.deepcopy(value) for name, value in item["fields"].items()
        if name in names or value["state"] != "unknown"}
    return record


def _contextual(obj, by_id, names):
    return {
        "object": _compact(obj, names),
        "context_ids": list(obj["context_ids"]),
        "allowed_evidence_locations": [
            {"start": loc["start"], "end": loc["end"]} for loc in _allowed(obj, by_id)],
    }


def _task(check):
    key = check["indicator_id"]
    return {"object_id": check["object_id"], "indicator_id": key,
            "operator": check["operator"], "required_fields": check["required_fields"],
            "required_endpoint_fields": check["required_endpoint_fields"],
            "rubric_ref": key}


_INSTRUCTIONS = (
    "Return exactly one JSON object matching response_schema, no prose or extra keys. "
    "Cover every requested ID exactly once, with no unsolicited objects/checks. "
    "Use only the bound source and the actual supplied linked contexts. All evidence "
    "uses absolute Unicode code-point half-open offsets and exact original quotes. "
    "Conclusive results, including not_applicable, need nonempty source evidence inside "
    "allowed_evidence_locations and a specific reason. Do not infer clear from an empty "
    "search, generic sentence paraphrase, common-looking words, or missing fields. "
    "Do not invent a relation, antecedent, explanation, reader calibration or real-world "
    "state. A noun label or context-licensed ellipsis can be valid. This is semantic "
    "review, not gold annotation. Unknown knowledge must remain unknown/unassessed. "
    "Use evaluation_context only for the actual task/query and explicitly supplied "
    "reader/terminology calibration. It is not a findings oracle and ordinary-looking "
    "words do not prove reader familiarity. External calibration paths are not source "
    "spans; all quoted evidence must still align with the bound evaluated source. "
    "All pending checks for one object are grouped in its checks list. Resolve "
    "rubric_ref in the shared rubrics dictionary and context_ids in shared contexts. "
    "Reuse supplied object/endpoint semantic facts rather than re-extracting them; "
    "neither endpoint success nor shared context implies success for another criterion. "
)


def _request(phase, document, batch, by_id):
    alternatives, items, definitions = [], [], {}
    if phase == "extract":
        for entry in batch:
            oid, names = entry["object_id"], entry["required_fields"]
            for name in names:
                definitions[name] = copy.deepcopy(FIELD_SCHEMA["properties"][name])
            items.append({"object_id": oid, "required_fields": names,
                          "checks": [_task(check) for check in entry["checks"]],
                          **_contextual(by_id[oid], by_id, names)})
            alternatives.append(_record({
                "object_id": {"const": oid},
                "fields": _record({name: {"$ref": f"#/$defs/{name}"} for name in names}),
            }))
        key = "annotations"
        instructions = (
            "EXTRACT semantic facts for each requested object and exactly its "
            "required_fields, following response_schema.$defs. Review all relevant instances of "
            "that family, not a hand-selected example. Encode alternative readings, "
            "predicate arguments/allowed semantic types, roles, relations or explanations "
            "as structured facts, never criterion verdict booleans. Use state=unknown "
            "when the entire analysis cannot be completed; reviewed needs actual items, "
            "not an empty no-finding default. Do not judge the checks in this phase. "
        )
    else:
        decision_schema = _record({
            "object_id": _TEXT, "indicator_id": _TEXT,
            "verdict": _enum(*_VERDICTS), "reason": _TEXT, "evidence": _EVIDENCE})
        decision_schema["if"] = {"properties": {
            "verdict": {"enum": ["clear", "issue", "not_applicable"]}}}
        decision_schema["then"] = {"properties": {"evidence": {"minItems": 1}}}
        definitions["decision"] = decision_schema
        for entry in batch:
            oid, names = entry["object_id"], entry["required_fields"]
            items.append({"object_id": oid, "required_fields": names,
                          "checks": [{**_task(check), "previous_reason": check["reason"]}
                                     for check in entry["checks"]],
                          **_contextual(by_id[oid], by_id, names)})
            for check in entry["checks"]:
                key = check["indicator_id"]
                alternatives.append({"type": "object", "properties": {
                    "object_id": {"const": oid}, "indicator_id": {"const": key}}})
        key = "decisions"
        instructions = (
            "JUDGE each requested object/indicator independently using its exact criterion "
            "and rubric (the rubric's expression is a human rule, not executable code). "
            "The supplied fields may be incomplete or mistaken; do not treat them as "
            "gold. Examine the actual source and linked contexts. Missing knowledge, "
            "refusal or inability to decide must yield unassessed with an explicit reason. "
        )
    rows = _array({"oneOf": alternatives}, len(alternatives))
    if phase == "judge":
        rows["items"] = {"allOf": [
            {"$ref": "#/$defs/decision"}, {"oneOf": alternatives}]}
    rows["maxItems"] = len(alternatives)
    rows["allOf"] = [
        {"contains": {"type": "object", "properties": {
            name: alternative["properties"][name]
            for name in ("object_id", "indicator_id") if name in alternative["properties"]}},
         "minContains": 1, "maxContains": 1}
        for alternative in alternatives]
    response_schema = _record({key: rows})
    if definitions:
        response_schema["$defs"] = definitions
        if phase == "extract":
            response_schema["description"] = FIELD_SCHEMA["description"]
    context_ids, rubrics = [], {}
    for entry in batch:
        obj = by_id[entry["object_id"]]
        linked = list(obj["context_ids"])
        endpoints = obj["syntax"].get("endpoints", [])
        if isinstance(endpoints, list):
            linked += [oid for oid in endpoints if type(oid) is str and oid in by_id]
        for oid in linked:
            if oid not in context_ids:
                context_ids.append(oid)
        for check in entry["checks"]:
            key = check["indicator_id"]
            rubrics[key] = {"criterion": INDICATORS[key]["criterion"], "rubric": rubric(key)}
    return {"phase": phase, "revision": REVISION,
            "source": copy.deepcopy(document["source"]),
            "evaluation_context": copy.deepcopy(document["evaluation_context"]),
            "evaluation_context_sha256": document["evaluation_context_sha256"],
            "instructions": _INSTRUCTIONS + instructions,
            "response_schema": response_schema, "items": items,
            "contexts": {oid: _compact(by_id[oid]) for oid in context_ids},
            "rubrics": rubrics}


def _response(response, request, by_id):
    _json_value(response)
    _shape(response, request["response_schema"])
    raw = request["source"]["text"]
    if request["phase"] == "extract":
        expected = {item["object_id"]: item["required_fields"] for item in request["items"]}
        rows = response["annotations"]
        actual = [row["object_id"] for row in rows]
        _need(len(actual) == len(set(actual)) and set(actual) == set(expected),
              "extraction must cover exactly the requested object IDs")
        for row in rows:
            obj = by_id[row["object_id"]]
            _fields(row["fields"], raw, _allowed(obj, by_id), expected[obj["id"]],
                    request["evaluation_context"])
    else:
        expected = {(check["object_id"], check["indicator_id"])
                    for item in request["items"] for check in item["checks"]}
        rows = response["decisions"]
        actual = [(row["object_id"], row["indicator_id"]) for row in rows]
        _need(len(actual) == len(set(actual)) and set(actual) == expected,
              "judgment must cover exactly the requested object/indicator IDs")
        for row in rows:
            _spans(raw, row["evidence"], _allowed(by_id[row["object_id"]], by_id),
                   required=row["verdict"] != "unassessed")
    return rows


def subset_request(request, items):
    """Narrow a backend sub-batch, including its exact response ID/count schema.

    Backends splitting oversized prompts must use this rather than only slicing
    ``items``. Merge child annotations/decisions before returning to the engine.
    A judgment item may contain a nonempty subset of its original ``checks``;
    its required fields, rubrics and response IDs/counts are narrowed together.
    Extraction items remain atomic and must be unchanged.
    """
    _need(type(items) is list and bool(items), "sub-batch items must be nonempty")
    original = {item["object_id"]: item for item in request["items"]}
    ids = [item.get("object_id") for item in items]
    _need(all(type(oid) is str and oid in original for oid in ids)
          and len(set(ids)) == len(ids), "invalid sub-batch object IDs")
    if request["phase"] == "extract":
        _need(all(item == original[item["object_id"]] for item in items),
              "extraction sub-batch items must be unchanged original records")
    else:
        for item in items:
            old = original[item["object_id"]]
            _need({key: value for key, value in item.items() if key != "checks"}
                  == {key: value for key, value in old.items() if key != "checks"},
                  "only judgment checks may be narrowed, not object/context facts")
            checks = item.get("checks")
            _need(type(checks) is list and bool(checks) and all(type(check) is dict
                  and type(check.get("object_id")) is str
                  and type(check.get("indicator_id")) is str for check in checks),
                  "judgment sub-batch checks must be nonempty records with string IDs")
            pairs = [(check["object_id"], check["indicator_id"]) for check in checks]
            _need(len(pairs) == len(set(pairs)), "duplicate judgment sub-batch check")
            _need(all(check in old["checks"] for check in checks),
                  "unknown or modified judgment sub-batch check")
    result = copy.deepcopy(request)
    result["items"] = copy.deepcopy(items)
    if request["phase"] == "judge":
        for item in result["items"]:
            item["required_fields"] = list(dict.fromkeys(
                name for check in item["checks"] for name in check["required_fields"]))
            item["object"]["fields"] = {
                name: value for name, value in item["object"]["fields"].items()
                if name in item["required_fields"] or value["state"] != "unknown"}
    items = result["items"]
    key = "annotations" if request["phase"] == "extract" else "decisions"
    wanted = ({(oid,) for oid in ids} if key == "annotations" else {
        (check["object_id"], check["indicator_id"]) for item in items for check in item["checks"]})
    rows = result["response_schema"]["properties"][key]
    names = ("object_id",) if key == "annotations" else ("object_id", "indicator_id")
    choices = rows["items"] if key == "annotations" else rows["items"]["allOf"][1]
    choices["oneOf"] = [
        alternative for alternative in choices["oneOf"]
        if tuple(alternative["properties"][name]["const"] for name in names) in wanted]
    rows["allOf"] = [
        constraint for constraint in rows["allOf"]
        if tuple(constraint["contains"]["properties"][name]["const"] for name in names) in wanted]
    rows["minItems"] = rows["maxItems"] = len(wanted)
    used_fields = {name for item in items for name in item["required_fields"]}
    if key == "annotations" and "$defs" in result["response_schema"]:
        result["response_schema"]["$defs"] = {
            name: value for name, value in result["response_schema"]["$defs"].items()
            if name in used_fields}
    used_rubrics = {check["indicator_id"] for item in items for check in item["checks"]}
    result["rubrics"] = {key: value for key, value in result["rubrics"].items() if key in used_rubrics}
    contexts = set()
    for item in items:
        contexts.update(item["context_ids"])
        endpoints = item["object"]["syntax"].get("endpoints", [])
        if isinstance(endpoints, list):
            contexts.update(oid for oid in endpoints if type(oid) is str)
    result["contexts"] = {key: value for key, value in result["contexts"].items() if key in contexts}
    return result


def _invoke(phase, document, batch, by_id, model, number, calls, failures):
    call = {"id": f"{phase}:{number}", "phase": phase, "batch_index": number, "item_count": len(batch),
            "object_ids": list(dict.fromkeys(item["object_id"] for item in batch)),
            "source_sha256": document["source_sha256"]}
    call["checks"] = [
        {"object_id": check["object_id"], "indicator_id": check["indicator_id"]}
        for item in batch for check in item["checks"]]
    call["check_count"] = len(call["checks"])
    calls.append(call)
    try:
        if model is None:
            raise RuntimeError("model_unavailable: no model callback supplied")
        request = _request(phase, document, batch, by_id)
        # A callback may not mutate the engine's validation contract or source.
        response = model(copy.deepcopy(request))
        rows = _response(response, request, by_id)
    except Exception as error:
        failure = {**call, "error_type": type(error).__name__, "message": str(error)}
        failures.append(failure)
        call["status"] = "failed"
        return None, failure
    call["status"] = "accepted"
    return copy.deepcopy(rows), None


def _failure_ref(failure):
    return {key: copy.deepcopy(failure[key]) for key in ("id", "phase", "error_type", "message")}


def _review_hash(document):
    return _hash({key: document[key] for key in (
        "objects", "source_sha256", "evaluation_context_sha256", "schema_sha256", "catalog_sha256")})


def _previous_checks(document, checks, by_id):
    if "checks" not in document:
        return {}
    old = document["checks"]
    _need(type(old) is list and all(type(c) is dict
          and type(c.get("object_id")) is str and type(c.get("indicator_id")) is str for c in old),
          "previous checks must be records with string IDs")
    expected = {(c["object_id"], c["indicator_id"]): c for c in checks}
    actual = [(c["object_id"], c["indicator_id"]) for c in old]
    _need(len(actual) == len(expected) and set(actual) == set(expected)
          and len(set(actual)) == len(actual), "unknown, missing or duplicate previous criterion")
    _need(document.get("review_input_sha256") == _review_hash(document),
          "previous decisions no longer bind to the inventory/fields/context; reseed explicitly")
    raw = document["source"]["text"]
    for saved in old:
        fresh = expected[(saved["object_id"], saved["indicator_id"])]
        _need(set(saved) == set(fresh), "invalid previous check fields")
        _need(saved["operator"] == fresh["operator"]
              and saved["required_fields"] == fresh["required_fields"]
              and saved["required_endpoint_fields"] == fresh["required_endpoint_fields"],
              "previous check operator/required fields mismatch")
        _shape(saved["verdict"], _enum(*_VERDICTS), "previous verdict")
        _shape(saved["reason"], _TEXT, "previous reason")
        _shape(saved["execution_trace"], _array(_TEXT), "previous execution trace")
        _shape(saved["model_failures"], _array(_record({
            "id": _TEXT, "phase": _enum("extract", "judge"), "error_type": _TEXT,
            "message": {"type": "string"}})), "previous failure references")
        _spans(raw, saved["evidence"], _allowed(by_id[saved["object_id"]], by_id),
               required=saved["verdict"] != "unassessed")
        modes = ("model",) if saved["operator"] == "model" else (
            "code", "code_after_extract", "model_fallback")
        _need(saved["execution_mode"] in modes, "invalid previous execution mode")
        if saved["verdict"] != "unassessed" and saved["execution_mode"].startswith("code"):
            _need(saved["verdict"] == fresh["verdict"] and saved["evidence"] == fresh["evidence"],
                  "previous code verdict is not supported by the bound semantic fields")
    return {(c["object_id"], c["indicator_id"]): c for c in old}


def _rerun_check(check, by_id):
    verdict, reason, evidence = _execute(check["operator"], by_id[check["object_id"]], by_id)
    check.update(verdict=verdict, reason=reason, evidence=evidence,
                 execution_mode="code_after_extract")
    check["execution_trace"].append(f"code:{verdict}")


def _audit_output(document, checks, object_count, expected_count, calls, failures, resumed):
    by_indicator = {key: {"expected": 0, "unassessed": 0} for key in INDICATORS}
    unassessed = 0
    for check in checks:
        counts = by_indicator[check["indicator_id"]]
        counts["expected"] += 1
        if check["verdict"] == "unassessed":
            counts["unassessed"] += 1
            unassessed += 1
    coverage = {
        "inventory_objects": object_count, "catalog_indicators": len(ROUTES),
        "resumed_checks": resumed,
        "expected_checks": expected_count, "recorded_checks": len(checks),
        "unassessed_checks": unassessed, "assessed_checks": len(checks) - unassessed,
        "by_indicator": by_indicator,
    }
    result = document.copy()
    result.update(checks=checks, coverage=coverage, expected_checks=expected_count,
                  recorded_checks=len(checks), unassessed_checks=unassessed,
                  status="complete" if checks and not unassessed else "partial",
                  model_calls=calls, model_failures=failures,
                  review_input_sha256=_review_hash(document),
                  semantic_judgments_are_gold=False,
                  completion_scope="declared inventory decisions; not discovery completeness or semantic truth")
    _json_value(result)
    return result


def run_document(document, model=None, batch_size=8, *, on_checkpoint=None) -> dict:
    """Run code, extract missing premises, rerun code, then judge unresolved checks.

    Missing callbacks, callback exceptions, invalid/refused outputs and unknown
    premises never manufacture clear. Invalid extraction batches quarantine
    their dependent code checks for this run; other checks still run. Valid
    extraction that leaves premises unknown does reach actual judgment fallback.
    Responses are atomic per batch. Input is not mutated. An audit can itself be
    resumed: source/context/inventory-bound conclusive checks are validated and
    retained; only unresolved checks and their missing code premises are requested.
    batch_size limits grouped objects, not individual criterion count.
    on_checkpoint(snapshot), if supplied, runs after each settled batch (including
    explicitly failed batches), with a deep-copied JSON-serializable full audit.
    Extraction snapshots include newly derived code/endpoint decisions. Snapshots
    can be persisted and passed directly to run_document. The hook is outside
    model-error handling: a persistence exception stops execution and propagates.
    No hook is called when there are no model batches. The hook may mutate its
    snapshot without changing engine state or other snapshots.
    Model/backend timeout and real semantic quality are the caller's responsibility.
    """
    _catalog()
    _need(type(batch_size) is int and batch_size > 0, "batch_size must be a positive integer")
    _need(model is None or callable(model), "model must be callable or None")
    _need(on_checkpoint is None or callable(on_checkpoint), "on_checkpoint must be callable or None")
    _need(type(document) is dict, "document must be a dictionary")
    result = copy.deepcopy(document)
    for key, expected in (("revision", REVISION), ("schema_revision", REVISION),
                          ("catalog_sha256", _CATALOG_SHA256),
                          ("schema_sha256", _SCHEMA_SHA256)):
        _need(result.get(key) == expected, f"{key} mismatch; explicit migration required")
    source = result.get("source")
    _shape(source, _record({"id": _TEXT, "text": {"type": "string"}, "sha256": _TEXT}), "source")
    digest = hashlib.sha256(source["text"].encode("utf-8")).hexdigest()
    _need(source["sha256"] == digest == result.get("source_sha256"), "source hash binding mismatch")
    context = result.get("evaluation_context")
    _need(type(context) is dict, "evaluation_context must be a JSON dictionary")
    _json_value(context)
    _need(result.get("evaluation_context_sha256") == _hash(context),
          "evaluation context hash binding mismatch")
    by_id = _objects(source["text"], result.get("objects"), evaluation_context=context)
    checks = [_check(obj, key, by_id) for obj in result["objects"] for key in _indicator_ids(obj)]
    expected_pairs = [(check["object_id"], check["indicator_id"]) for check in checks]
    previous = _previous_checks(result, checks, by_id)
    resumed = 0
    for index, check in enumerate(checks):
        saved = previous.get((check["object_id"], check["indicator_id"]))
        if saved is not None:
            if saved["verdict"] != "unassessed":
                checks[index] = saved
                resumed += 1
            else:
                check["model_failures"] = copy.deepcopy(saved["model_failures"])
                check["execution_trace"] = saved["execution_trace"] + check["execution_trace"]
    pending = {}
    for check in checks:
        if check["operator"] == "model" or check["verdict"] != "unassessed":
            continue
        obj = by_id[check["object_id"]]
        missing = [name for name in check["required_fields"] if obj["fields"][name]["state"] == "unknown"]
        if missing:
            entry = pending.setdefault(obj["id"], {"object_id": obj["id"],
                                                  "required_fields": [], "checks": []})
            entry["checks"].append(check)
            for name in missing:
                if name not in entry["required_fields"]:
                    entry["required_fields"].append(name)
    calls = copy.deepcopy(result.get("model_calls", []))
    failures = copy.deepcopy(result.get("model_failures", []))
    _need(type(calls) is list and all(type(c) is dict and c.get("phase") in ("extract", "judge")
                                    for c in calls), "invalid model call history")
    _need(type(failures) is list, "invalid model failure history")
    blocked, extracted = set(), set()
    endpoint_dependents = {}
    if on_checkpoint is not None:
        for check in checks:
            if check["operator"] != "endpoint_combination" or check["verdict"] != "unassessed":
                continue
            endpoints = by_id[check["object_id"]]["syntax"].get("endpoints", [])
            if isinstance(endpoints, list):
                for oid in endpoints:
                    if type(oid) is str and oid in by_id:
                        endpoint_dependents.setdefault(oid, []).append(check)

    def checkpoint():
        if on_checkpoint is not None:
            snapshot = _audit_output(result, checks, len(by_id), len(expected_pairs),
                                     calls, failures, resumed)
            on_checkpoint(copy.deepcopy(snapshot))

    extraction_start = sum(call["phase"] == "extract" for call in calls)
    entries = list(pending.values())
    for offset in range(0, len(entries), batch_size):
        batch = entries[offset:offset + batch_size]
        rows, failure = _invoke("extract", result, batch, by_id, model,
                                extraction_start + offset // batch_size, calls, failures)
        for entry in batch:
            for check in entry["checks"]:
                check["execution_trace"].append("extract:failed" if failure else "extract:accepted")
                if failure:
                    blocked.add((check["object_id"], check["indicator_id"]))
                    check["reason"] = f'Extraction failed: {failure["error_type"]}: {failure["message"]}'
                    check["model_failures"].append(_failure_ref(failure))
        if rows is not None:
            for row in rows:
                by_id[row["object_id"]]["fields"].update(row["fields"])
                extracted.add(row["object_id"])
            if on_checkpoint is not None:
                affected = {}
                for entry in batch:
                    for check in entry["checks"] + endpoint_dependents.get(entry["object_id"], []):
                        affected[(check["object_id"], check["indicator_id"])] = check
                for pair, check in affected.items():
                    if pair not in blocked and check["verdict"] == "unassessed":
                        _rerun_check(check, by_id)
        checkpoint()
    if on_checkpoint is None:
        for check in checks:
            pair = (check["object_id"], check["indicator_id"])
            if check["operator"] == "model" or pair in blocked or check["verdict"] != "unassessed":
                continue
            if check["object_id"] in extracted or (extracted and check["operator"] == "endpoint_combination"):
                _rerun_check(check, by_id)
    judge_groups = {}
    for check in checks:
        if check["verdict"] != "unassessed" or (check["object_id"], check["indicator_id"]) in blocked:
            continue
        entry = judge_groups.setdefault(check["object_id"], {
            "object_id": check["object_id"], "required_fields": [], "checks": []})
        entry["checks"].append(check)
        for name in check["required_fields"]:
            if name not in entry["required_fields"]:
                entry["required_fields"].append(name)
    judge = list(judge_groups.values())
    judgment_start = sum(call["phase"] == "judge" for call in calls)
    for offset in range(0, len(judge), batch_size):
        batch = judge[offset:offset + batch_size]
        rows, failure = _invoke("judge", result, batch, by_id, model,
                                judgment_start + offset // batch_size, calls, failures)
        decisions = {} if rows is None else {
            (row["object_id"], row["indicator_id"]): row for row in rows}
        for check in [check for entry in batch for check in entry["checks"]]:
            check["execution_mode"] = "model" if check["operator"] == "model" else "model_fallback"
            check["execution_trace"].append("judge:failed" if failure else "judge:accepted")
            if failure:
                check["reason"] = f'Judgment failed: {failure["error_type"]}: {failure["message"]}'
                check["model_failures"].append(_failure_ref(failure))
            else:
                row = decisions[(check["object_id"], check["indicator_id"])]
                check.update({key: copy.deepcopy(row[key]) for key in ("verdict", "reason", "evidence")})
        checkpoint()
    return _audit_output(result, checks, len(by_id), len(expected_pairs), calls, failures, resumed)
