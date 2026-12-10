"""Optional LTP dependency parsing with a graceful fallback.

The structural rules are more precise with real syntax: a coordination member
is whatever the parser labels COO, and an adverbial marker is whatever carries
an ADV arc onto a verb. Without LTP the caller falls back to surface-form
heuristics — those miss more, but they never invent a syntax tree.

The model is downloaded once through a mirror and then runs fully offline.
"""
from __future__ import annotations

import os

_MODEL = None
_REASON = None
_LOADED = False


def load():
    """Return the LTP model, or None when it cannot be used here."""
    global _MODEL, _REASON, _LOADED
    if _LOADED:
        return _MODEL
    _LOADED = True
    try:
        os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
        from ltp import LTP
        _MODEL = LTP("LTP/small")
    except Exception as error:
        _REASON = f"{type(error).__name__}: {error}"
        _MODEL = None
    return _MODEL


def available():
    return load() is not None


def status():
    load()
    return {"available": _MODEL is not None, "reason": _REASON or ""}


def parse(sentences):
    """Return [{words, pos, head, label}] per sentence; head is 1-based, 0 means ROOT."""
    model = load()
    sentences = [s for s in (sentences or []) if s.strip()]
    if model is None or not sentences:
        return []
    output = model.pipeline(sentences, tasks=["cws", "pos", "dep"])
    return [{"words": output.cws[i], "pos": output.pos[i],
             "head": output.dep[i]["head"], "label": output.dep[i]["label"]}
            for i in range(len(sentences))]


VERBAL = {"v", "a", "ad", "an", "vn", "vd", "vi", "vm"}
NOMINAL = {"n", "nt", "nd", "nh", "ni", "nl", "ns", "nz", "ng", "nw"}


def head_of(tree):
    """(index, word, pos) of the root predicate, or None."""
    if not tree:
        return None
    for index, label in enumerate(tree["label"], 1):
        if label == "HED":
            return index, tree["words"][index - 1], tree["pos"][index - 1]
    return None


def has_verbal_head(tree):
    """True when the sentence root is verbal/adjectival, i.e. it asserts something."""
    root = head_of(tree)
    return bool(root) and root[2] in VERBAL


def any_verbal(tree):
    return bool(tree) and any(pos in VERBAL for pos in tree["pos"])


def child_indices(tree, head, labels=None):
    """1-based indexes of tokens whose head is `head`, optionally filtered by arc label."""
    if not tree:
        return []
    return [index for index, (h, label) in enumerate(zip(tree["head"], tree["label"]), 1)
            if h == head and (labels is None or label in labels)]


def span_of(tree, head):
    """Character span covered by the subtree rooted at `head` (approximate, via index bounds)."""
    if not tree:
        return 0, 0
    members = []
    stack = [head]
    while stack:
        current = stack.pop()
        members.append(current)
        stack.extend(child_indices(tree, current))
    return min(members), max(members)


def coordination_members(tree):
    """COO groups: [(head_index, [member_index, ...]), ...] with at least two members."""
    if not tree:
        return []
    groups = {}
    for index, (head, label) in enumerate(zip(tree["head"], tree["label"]), 1):
        if label == "COO" and head > 0:
            groups.setdefault(head, []).append(index)
    return [(head, members) for head, members in groups.items() if len(members) >= 2]


def is_adverbial(tree, index):
    """True when the token at 1-based `index` modifies a verbal head as ADV/CMP."""
    if not tree or not 1 <= index <= len(tree["words"]):
        return False
    if tree["label"][index - 1] not in ("ADV", "CMP"):
        return False
    head = tree["head"][index - 1]
    return head > 0 and tree["pos"][head - 1] in VERBAL


def index_of(tree, word, start=0):
    """1-based index of the first occurrence of `word` at or after `start` (0-based scan)."""
    if not tree:
        return None
    for index, token in enumerate(tree["words"], 1):
        if index - 1 >= start and token == word:
            return index
    return None
