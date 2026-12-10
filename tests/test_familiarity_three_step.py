# -*- coding: utf-8 -*-
"""三步黑话筛选流程：通用语料筛 → 项目语料筛 → 人工术语库裁定。

验证代码逻辑（用本地维基搭配库，不依赖网络下载；repo_doc 用构造字符串近似）。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from plaineval.grader.familiarity import (
    collocation_candidates, find_unfamiliar_terms, project_corpus_filter)

# 本地维基搭配库（首次运行会下载到 ~/.cache/plaineval/）
COLLOC = "/tmp/wiki_colloc/wiki_collocation_data.txt"


class TestCollocationCandidates(unittest.TestCase):
    """第一步·通用语料筛：搭配不在维基库 = 新颖候选。"""

    @classmethod
    def setUpClass(cls):
        if not Path(COLLOC).is_file():
            raise unittest.SkipTest("本地维基搭配库缺失，跳过（生产环境首次运行自动下载）")

    def test_jargon_collocation_recalled(self):
        """黑话搭配（锁范围）不在通用语料库，应进候选。"""
        text = "需对齐结果范围，锁范围未按读者习惯解释"
        combos = {c["collocation"] for c in collocation_candidates(text, colloc_path=COLLOC)}
        self.assertIn("锁 范围", combos)

    def test_common_collocation_excluded(self):
        """常见搭配（数据分析）在通用语料库，应被排除。"""
        text = "数据分析结果"
        combos = {c["collocation"] for c in collocation_candidates(text, colloc_path=COLLOC)}
        self.assertNotIn("数据 分析", combos)


class TestProjectCorpusFilter(unittest.TestCase):
    """第二步·项目语料筛：候选在 repo 文档或 query 出现 = 项目成员熟悉，排除。"""

    def test_hit_in_repo_excluded(self):
        cands = [{"collocation": "收齐 结果", "freq": 0}]
        repo = "评估项收齐结果后统一验收"
        self.assertEqual(project_corpus_filter(cands, repo_doc=repo), [])

    def test_hit_in_query_excluded(self):
        cands = [{"collocation": "锁 范围", "freq": 0}]
        self.assertEqual(project_corpus_filter(cands, query="关于锁范围的处理"), [])

    def test_miss_kept(self):
        cands = [{"collocation": "锁 范围", "freq": 0}]
        remaining = project_corpus_filter(cands, repo_doc="无关内容", query="无关提问")
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["collocation"], "锁 范围")


class TestFindUnfamiliarTerms(unittest.TestCase):
    """三步流程 + 人工术语库裁定。"""

    @classmethod
    def setUpClass(cls):
        if not Path(COLLOC).is_file():
            raise unittest.SkipTest("本地维基搭配库缺失，跳过（生产环境首次运行自动下载）")

    def test_human_unfamiliar_is_jargon(self):
        """人工术语库标「未确认」的词（收口），即使前两步判候选也最终判黑话。"""
        result = find_unfamiliar_terms("判定规则收口", colloc_path=COLLOC)
        terms = {r["term"] for r in result}
        self.assertIn("收口", terms)
        # 收口那一条的 reason 应来自人工术语库，不是默认的"通用语料与项目语料均无命中"
        shoukou = next(r for r in result if r["term"] == "收口")
        self.assertIn("未确认", shoukou["reason"])

    def test_repo_doc_excludes_technical_word(self):
        """候选在 repo 文档出现（技术词）= 项目成员熟悉，应被第二步排除。"""
        # "收齐结果" 是技术词，放进 repo 文档模拟"项目里出现过"
        repo = "评估项收齐结果后统一验收"
        result = find_unfamiliar_terms("先收齐结果再复核", repo_doc=repo, colloc_path=COLLOC)
        terms = {r["term"] for r in result}
        self.assertNotIn("收齐结果", terms)


if __name__ == "__main__":
    unittest.main()
