"""LLM-as-a-judge：按五层语义判据裁决候选 / 发现漏判。

Provider 无关：走 OpenAI 兼容的 chat/completions 协议，任意 LLM 均可。
配置优先级（从高到低）：
  1. 构造参数 base_url / model / api_key
  2. 环境变量 PLEVAL_LLM_BASE_URL / PLEVAL_LLM_MODEL / PLEVAL_LLM_API_KEY
  3. 环境变量 OPENAI_API_KEY（key 兜底）
  4. 默认 base_url=https://api.deepseek.com, model=deepseek-chat

本模块只负责「按判据裁决」，不负责评分。temperature 默认 0，保证可复现。
"""
from __future__ import annotations

import json
import os
import re

import requests

from ..rubric.layered import INDICATORS, METHODS

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"

# 判据精简：只保留「最能晒出问题」的 9 项（P/S/D 三层）。
# W 单词由术语库覆盖、R 层间 0 命中，均不进 LLM。
# D1「是否回答读者问的事」是语段层核心判据，贡献最多问题，不可砍。
LEVEL_CRITERIA = {
    "P": "词组层——P1搭配：动作与对象、修饰语与中心语是否语义相容；P2中心语：中心语及整体所指是否清楚；P4内部并列：并列项是否同一语义层级。",
    "S": "句子层——S1主干：核心谓词与实际断言是否明确；S2必要成分：动作、对象、必要结果是否完整；S3状态行动：状态/计划/分类/查证过程是否区分正确。",
    "D": "语段层——D1局部问题：是否回答了读者问的那件事；D5时间依赖：已完成/进行中/待启动/未知是否分清；D6信息价值：句子是否提供读者所需的状态、行动或范围。",
}


def _post(base_url, api_key, model, messages, temperature, max_tokens, timeout):
    endpoint = base_url.rstrip("/") + "/chat/completions"
    body = {"model": model, "temperature": temperature,
            "messages": messages, "max_tokens": max_tokens}
    # DeepSeek 思考模式默认开启：先花 reasoning_tokens 再给 content（判官 prompt 较长时可能
    # 把 max_tokens 全耗在 reasoning 上、content 返回空），且思考模式忽略 temperature。
    # 判官要的是可复现的标签判断 → DeepSeek 端点显式关掉思考模式；其他 provider 不发此字段。
    if "deepseek" in (base_url or "").lower():
        body["thinking"] = {"type": "disabled"}
    resp = requests.post(
        endpoint,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=body,
        timeout=timeout,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"].get("content") or ""


class LLMJudge:
    """按五层语义判据裁决文本片段。provider 无关。"""

    def __init__(self, base_url=None, model=None, api_key=None,
                 temperature=0.0, timeout=60):
        self.base_url = base_url or os.environ.get("PLEVAL_LLM_BASE_URL") or DEFAULT_BASE_URL
        self.model = model or os.environ.get("PLEVAL_LLM_MODEL") or DEFAULT_MODEL
        self.api_key = (api_key or os.environ.get("PLEVAL_LLM_API_KEY")
                        or os.environ.get("OPENAI_API_KEY") or "")
        self.temperature = temperature
        self.timeout = timeout

    def _require_key(self):
        if not self.api_key:
            raise ValueError(
                "未配置 LLM API key：请设置 PLEVAL_LLM_API_KEY 或 OPENAI_API_KEY，"
                "或传入 api_key 参数")

    def judge_fragment(self, fragment, query, level=None):
        """按判据判断一个片段是否有可理解性问题。

        返回 {"verdict": "issue"/"clear", "level": "W/P/S/D/R 或空", "reason": str}
        """
        self._require_key()
        levels = [level] if level in LEVEL_CRITERIA else list(LEVEL_CRITERIA)
        criteria = "\n".join(LEVEL_CRITERIA[l] for l in levels)
        prompt = (
            "你是评估 PMO Agent 回复「可理解性」的判官。按下列判据检查原文片段。\n\n"
            f"{criteria}\n\n"
            "注意：片段只要「让读者能直接得到要的状态/结果/下一步」就不算问题；"
            "只有「读者要自己猜、要自己补、读了还是不知道」才算问题。\n\n"
            f"读者问题（query）：{query}\n\n"
            f"原文片段：{fragment}\n\n"
            "判断该片段是否存在判据描述的可理解性问题。只输出 JSON，不要其他文字：\n"
            '{"verdict": "issue" 或 "clear", "level": "P/S/D 或空", "reason": "一句话，大白话"}'
        )
        raw = _post(self.base_url, self.api_key, self.model,
                    [{"role": "user", "content": prompt}],
                    self.temperature, 300, self.timeout)
        return self._parse(raw)

    def judge_fragments_batch(self, items, level=None, batch_size=10):
        """批量判多个片段，一次 API 调用判一批，省调用次数。

        items: [(fragment, query), ...]
        返回 [{verdict, level, reason}, ...]，与 items 一一对应。
        """
        self._require_key()
        levels = [level] if level in LEVEL_CRITERIA else list(LEVEL_CRITERIA)
        criteria = "\n".join(LEVEL_CRITERIA[l] for l in levels)
        results = []
        for i in range(0, len(items), batch_size):
            chunk = items[i:i + batch_size]
            listed = "\n\n".join(
                f"[片段{i + j}]\n读者问题：{q}\n原文：{f}"
                for j, (f, q) in enumerate(chunk))
            prompt = (
                "你是评估 PMO Agent 回复「可理解性」的判官。按下列判据检查每个原文片段。\n\n"
                f"{criteria}\n\n"
                "注意：片段只要「让读者能直接得到要的状态/结果/下一步」就不算问题；"
                "只有「读者要自己猜、要自己补、读了还是不知道」才算问题。\n\n"
                f"{listed}\n\n"
                "逐个片段判断，输出 JSON 数组（顺序与片段编号一致），不要其他文字：\n"
                '[{"verdict": "issue" 或 "clear", "level": "P/S/D 或空", "reason": "一句话，大白话"}, ...]'
            )
            raw = _post(self.base_url, self.api_key, self.model,
                        [{"role": "user", "content": prompt}],
                        self.temperature, 200 * len(chunk), self.timeout)
            parsed = self._parse_list(raw)
            for j in range(len(chunk)):
                if j < len(parsed):
                    results.append(parsed[j])
                else:
                    results.append({"verdict": "clear", "level": "", "reason": ""})
        return results

    @staticmethod
    def _parse_list(raw):
        raw = raw.strip()
        m = re.search(r"\[.*\]", raw, flags=re.S)
        if not m:
            return []
        try:
            parsed = json.loads(m.group())
        except json.JSONDecodeError:
            return []
        out = []
        for p in parsed:
            if isinstance(p, dict):
                out.append({
                    "verdict": p.get("verdict", "clear"),
                    "level": p.get("level", "") or "",
                    "reason": p.get("reason", "") or "",
                })
            else:
                out.append({"verdict": "clear", "level": "", "reason": ""})
        return out

    def judge_neg_exclusion(self, fragment, query):
        """判一条否定句是否「只做排除、没给正向结论」。

        规则筛否定词后，用本方法精判：纯排除(issue) vs 排除+正向(clear)。
        """
        self._require_key()
        prompt = (
            "你是评估 PMO Agent 回复的判官。判断这条句子是否「只做否定排除」：\n"
            "规则：句子对读者关心的状态/结果/下一步，如果只说「不能X/尚未X/未X/不足以X」这类排除，"
            "而没有给出实际状态或正向结论，就是问题(issue)；"
            "如果同时给了实际状态、结果、或明确的下一步，就不算问题(clear)。\n"
            "注意：排除和正向针对不同主体时，对「被排除的那个主体」仍算只做排除。\n\n"
            f"读者问题：{query}\n原文：{fragment}\n\n"
            '只输出 JSON：{"verdict": "issue" 或 "clear", "reason": "一句话"}'
        )
        raw = _post(self.base_url, self.api_key, self.model,
                    [{"role": "user", "content": prompt}],
                    self.temperature, 300, self.timeout)
        parsed = self._parse(raw)
        return {"verdict": parsed["verdict"], "level": "D",
                "reason": parsed["reason"]}

    def judge_subject_gap(self, fragment, query):
        """判一句话的主语/中心语是否缺失（读者要自己猜「谁/什么东西」）。"""
        self._require_key()
        prompt = (
            "你是评估 PMO Agent 回复的判官。检查这句话的主语（动作/状态的发出者）是否完整明确：\n"
            "规则：如果句子省略了必要的动作主语、或名词短语缺了中心语"
            "（如'一小批'缺'case'、'提交'缺'记录'），导致读者要自己猜'谁/什么东西'，"
            "就是问题(issue)；主语明确完整则 clear。\n"
            "注意：口语里常见的省略（如祈使句省略'你'）不算问题；"
            "数量词后跟的是它的自然中心语（如'大量补跑''部分用例'）也不算问题；"
            "但数量词后跟「抽象名词」（如'一小批完整链路'，'一小批'修饰的是可数的 case/任务，"
            "不是'链路'）就缺了中心语，算问题；"
            "缺的是真正影响理解的中心语才算。\n\n"
            f"读者问题：{query}\n原文：{fragment}\n\n"
            '只输出 JSON：{"verdict": "issue" 或 "clear", "reason": "一句话"}'
        )
        raw = _post(self.base_url, self.api_key, self.model,
                    [{"role": "user", "content": prompt}],
                    self.temperature, 300, self.timeout)
        parsed = self._parse(raw)
        return {"verdict": parsed["verdict"], "level": "S",
                "reason": parsed["reason"]}

    @staticmethod
    def _parse(raw):
        raw = raw.strip()
        m = re.search(r"\{.*\}", raw, flags=re.S)
        if not m:
            return {"verdict": "clear", "level": "", "reason": raw[:120]}
        try:
            parsed = json.loads(m.group())
        except json.JSONDecodeError:
            return {"verdict": "clear", "level": "", "reason": raw[:120]}
        return {
            "verdict": parsed.get("verdict", "clear"),
            "level": parsed.get("level", "") or "",
            "reason": parsed.get("reason", "") or "",
        }

    def judge_candidate(self, candidate, query):
        """裁决一个确定性规则生成的候选。

        candidate 需含 rule / requirement / evidence(quote)。
        返回 {"verdict": "issue"/"clear", "reason": str, "context_check": str}
        """
        self._require_key()
        requirement = candidate.get("requirement", "") or candidate.get("assertion", "")
        evidence = (candidate.get("evidence") or {}).get("quote", "")
        prompt = (
            "你是评估 PMO Agent 回复「可理解性」的判官。下面是一条自动规则发现的候选问题，"
            "请你裁决它是真问题还是误报。\n\n"
            f"规则要求：{requirement}\n\n"
            f"读者问题（query）：{query}\n\n"
            f"命中的原文片段：{evidence}\n\n"
            "裁决关键（务必遵守）：\n"
            "- 你不是判「句子本身语法规不规范」，而是判「读者问了什么，句子给了没有」。\n"
            "- 读者问的是「状态/结果/下一步」，句子却只做否定排除"
            "（如「不能视为X」「不能替代Y」「不能据此认定Z」）而没有给出实际状态 → 真问题。\n"
            "- 只有当句子「已经给出了读者要的实际状态/结果/下一步」才是误报。\n"
            "- 「句子意思清楚」不等于「回答了读者的问题」。\n"
            "只输出 JSON，不要其他文字：\n"
            '{"verdict": "issue" 或 "clear", "reason": "一句话"}'
        )
        raw = _post(self.base_url, self.api_key, self.model,
                    [{"role": "user", "content": prompt}],
                    self.temperature, 300, self.timeout)
        parsed = self._parse(raw)
        return {
            "verdict": parsed["verdict"],
            "reason": parsed["reason"],
            "context_check": parsed.get("reason", ""),
        }


def available_indicators():
    """返回 59 项判据清单（供外部查看判据源）。"""
    return {
        key: {"level": val["level"], "object": val["object"], "criterion": val["criterion"]}
        for key, val in INDICATORS.items()
    }
