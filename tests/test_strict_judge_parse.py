"""strict_eval 判官输出解析的跨模型稳健性测试。"""
from plaineval.strict_eval import _extract_json_array, _norm_verdict, StrictJudge


def test_extract_plain_array():
    assert _extract_json_array('[{"verdict":"issue","reason":"x"}]') == [
        {"verdict": "issue", "reason": "x"}]


def test_extract_fenced_json():
    raw = '```json\n[{"verdict":"clear"}]\n```'
    assert _extract_json_array(raw)[0]["verdict"] == "clear"


def test_extract_with_surrounding_prose():
    raw = '以下是判断结果：\n[{"verdict":"issue"}]\n希望有帮助。'
    assert _extract_json_array(raw)[0]["verdict"] == "issue"


def test_extract_garbage_returns_empty():
    assert _extract_json_array("我无法判断") == []


def test_norm_verdict_case_and_chinese():
    assert _norm_verdict("Issue") == "issue"
    assert _norm_verdict("有问题") == "issue"
    assert _norm_verdict("YES") == "issue"
    assert _norm_verdict("clear") == "clear"
    assert _norm_verdict("") == "clear"


def test_normalize_parsed_rejects_short_or_bad():
    assert StrictJudge._normalize_parsed([{"verdict": "issue"}], 2) is None
    assert StrictJudge._normalize_parsed([{"reason": "x"}], 1) is None
    ok = StrictJudge._normalize_parsed([{"verdict": "Issue", "reason": "r"}], 1)
    assert ok == [{"verdict": "issue", "level": "", "reason": "r"}]


def test_majority_vote():
    runs = [
        [{"verdict": "issue", "level": "", "reason": "a"}],
        [{"verdict": "issue", "level": "", "reason": "b"}],
        [{"verdict": "clear", "level": "", "reason": "c"}],
    ]
    assert StrictJudge._majority(runs)[0]["verdict"] == "issue"
