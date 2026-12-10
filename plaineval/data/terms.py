"""项目术语库：读者熟悉度的唯一判定来源。

判「某词读者是否认识」需要证据，而证据在项目材料里。材料在公司环境，
当前拿不到，所以每条记录由人确认后写入；等能连上公司环境再批量补。

一条记录只回答两件事：
  1. 这个词读者以前见过吗（familiarity）
  2. 原文有没有解释它（explanation_quote）

只有「不熟悉 且 原文未解释」才构成 W2 问题。
正文自身出现该词不算证据——那是循环论证。
"""
from __future__ import annotations

import json
from pathlib import Path

REVISION = "2026-12-08-term-inventory-v1"

FAMILIAR = "熟悉"
UNFAMILIAR = "未确认"
NOT_APPLICABLE = "不适用"

EVIDENCE_QUERY = "问题同词"
EVIDENCE_MATERIAL = "项目材料"
EVIDENCE_CONFIRMED = "人工确认"
EVIDENCE_NONE = "暂无证据"

DEFAULT_PATH = Path(__file__).with_name("project_terms.json")


class TermInventory:
    """术语库：一词一条，人工确认后写入，可逐步扩充。"""

    def __init__(self, path=None):
        self.path = Path(path) if path else DEFAULT_PATH
        if self.path.is_file():
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            self.revision = payload.get("revision", REVISION)
            self.terms = payload.get("terms", {})
        else:
            self.revision = REVISION
            self.terms = {}

    @staticmethod
    def _key(term):
        return term.strip().lower()

    def lookup(self, term):
        return self.terms.get(self._key(term))

    def record(self, term, familiarity, basis, *,
               evidence=EVIDENCE_NONE, evidence_quote=None,
               explanation_quote=None, project=None, note=""):
        """写入一条已确认的术语。证据不全一律拒绝，不做猜测。"""
        if familiarity not in (FAMILIAR, UNFAMILIAR, NOT_APPLICABLE):
            raise ValueError(f"未知的熟悉度取值: {familiarity}")
        if evidence not in (EVIDENCE_QUERY, EVIDENCE_MATERIAL,
                            EVIDENCE_CONFIRMED, EVIDENCE_NONE):
            raise ValueError(f"未知的证据来源: {evidence}")
        if not basis.strip():
            raise ValueError("必须写明判定依据")
        if evidence in (EVIDENCE_MATERIAL, EVIDENCE_CONFIRMED) and not evidence_quote:
            raise ValueError("来自材料或人工确认的证据必须附原文片段")
        if familiarity == UNFAMILIAR and explanation_quote:
            raise ValueError("原文已解释的术语不应记为未确认")

        self.terms[self._key(term)] = {
            "term": term,
            "familiarity": familiarity,
            "basis": basis,
            "evidence": evidence,
            "evidence_quote": evidence_quote,
            "explanation_quote": explanation_quote,
            "project": project,
            "note": note,
        }
        return self.terms[self._key(term)]

    def judge(self, term, explanation_quote=None):
        """W2 判定：只有「未确认熟悉 且 原文未解释」才是问题。"""
        record = self.lookup(term)
        if record is None:
            return {"term": term, "verdict": "未登记",
                    "is_issue": None, "reason": "术语库无此词，需人工确认"}
        if record["familiarity"] == NOT_APPLICABLE:
            return {"term": term, "verdict": "不适用", "is_issue": False,
                    "reason": record["basis"]}
        if record["familiarity"] == FAMILIAR:
            return {"term": term, "verdict": "熟悉", "is_issue": False,
                    "reason": f"{record['evidence']}：{record['basis']}"}
        explained = explanation_quote or record.get("explanation_quote")
        if explained:
            return {"term": term, "verdict": "已解释", "is_issue": False,
                    "reason": f"原文已说明：{explained[:60]}"}
        return {"term": term, "verdict": "问题", "is_issue": True,
                "reason": f"未确认熟悉且原文未解释（{record['basis']}）"}

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(
            {"revision": self.revision, "terms": self.terms},
            ensure_ascii=False, indent=2), encoding="utf-8")
        return self.path

    def stats(self):
        from collections import Counter
        counts = Counter(r["familiarity"] for r in self.terms.values())
        return {"total": len(self.terms), **counts}


RULES = """
熟悉度判定规则（按优先级）：
1. 用户确认不熟悉 → 未确认，无论材料是否用过
2. query.md 出现同词 → 熟悉（题目已给概念）
3. 项目材料出现同词 → 熟悉（材料同词）
4. 以上都没有 → 未确认（暂无熟悉证据）

只有「未确认 且 原文未解释」才判 W2 问题。
正文自身出现该词不算熟悉证据——那是循环论证。
"""
