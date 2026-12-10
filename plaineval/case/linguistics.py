"""Exact source units and optional local linguistic evidence, never grades."""
from __future__ import annotations

import re
from pathlib import Path


def source_units(raw):
    rows, heading, offset = [], "", 0
    for line in raw.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        if not body.strip() or re.fullmatch(r"\s*[|:\-\s]+\s*", body):
            offset += len(line)
            continue
        is_heading = bool(re.match(r"^\s*#{1,6}\s+", body))
        if body.lstrip().startswith("|"):
            spans = [(m.start(), m.end()) for m in re.finditer(r"[^|]+", body)]
            kind = "table"
        else:
            prefix = re.match(r"^\s*(?:#{1,6}\s+|[-*+]\s+|\d+[.)、]\s+)?", body).end()
            spans = [(prefix + m.start(), prefix + m.end()) for m in
                     re.finditer(r"[^。！？]+(?:[。！？]+|$)", body[prefix:])]
            kind = "heading" if is_heading else "prose"
        for start, end in spans:
            start += len(body[start:end]) - len(body[start:end].lstrip())
            end = start + len(body[start:end].rstrip())
            if start == end:
                continue
            text = body[start:end]
            if is_heading:
                heading = text
            rows.append({"g": len(rows) + 1, "text": text,
                         "start": offset + start, "end": offset + end,
                         "kind": kind, "heading": heading})
        offset += len(line)
    return rows


def tokenize(text):
    import jieba
    import jieba.posseg as pseg
    jieba.setLogLevel(60)
    result, cursor = [], 0
    for word, pos in pseg.cut(text):
        start = text.index(word, cursor)
        cursor = start + len(word)
        result.append({"text": word, "pos": pos, "start": start, "end": cursor})
    return result


def parse_dependencies(texts, model_dir):
    """Require caller-provided models; never download or call a hosted service."""
    import stanza
    pipeline = stanza.Pipeline(
        "zh-hans", dir=str(Path(model_dir)), package=None,
        processors={"tokenize": "gsdsimp", "pos": "gsdsimp_nocharlm",
                    "lemma": "identity", "depparse": "gsdsimp_nocharlm"},
        use_gpu=False, download_method=None, verbose=False)
    return [[[
        {"id": word.id, "text": word.text, "lemma": word.lemma,
         "pos": word.upos, "head": word.head, "rel": word.deprel,
         "start": word.start_char, "end": word.end_char}
        for word in sentence.words] for sentence in document.sentences]
        for document in pipeline.bulk_process(list(texts))]
