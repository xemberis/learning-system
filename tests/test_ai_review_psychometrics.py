"""Tests for psychometric upgrades in core/ai_review.py (02 GPV + 05 Agent-ValueBench + 07 AI Ageism)."""
import json
from unittest.mock import patch

import core.ai_review as ai_review


def test_open_grading_preserves_evidence_status_and_protects_must_pass():
    response = json.dumps({
        "passed": False,
        "score": 84,
        "must_pass_failed": True,
        "needs_review": False,
        "feedback": "整体结构清晰，但漏掉了必达项。",
        "dimensions": [
            {"name": "正确性", "score": 90, "status": "hit", "evidence": "按作答编号去重", "comment": "准确"},
            {"name": "边界处理", "score": 40, "status": "miss", "evidence": "", "comment": "缺少必达的异常空分处理"},
        ],
    })
    with patch("core.ai_review._call", return_value=response):
        res = ai_review.grade_open_answer("agent_dev", {"statement": "Q", "rubric": "R"}, "我的回答")
    assert res["passed"] is False  # must_pass_failed prevents score>=80 override
    assert res["must_pass_failed"] is True
    assert res["dimensions"][0]["evidence"] == "按作答编号去重"
    assert res["dimensions"][0]["status"] == "hit"
    assert res["dimensions"][1]["status"] == "miss"


def test_open_grading_uncertain_dimension_sets_needs_review():
    response = json.dumps({
        "passed": False,
        "score": 82,
        "feedback": "表述处于边界，建议复核。",
        "dimensions": [
            {"name": "论证充分", "score": 70, "status": "uncertain", "evidence": "按学号对齐", "comment": "未写明比较方式"},
        ],
    })
    with patch("core.ai_review._call", return_value=response):
        res = ai_review.grade_open_answer("agent_dev", {"statement": "Q", "rubric": "R"}, "边界回答")
    assert res["needs_review"] is True
    assert res["uncertain_dimensions"] == 1
    assert res["passed"] is False  # needs_review prevents automatic force-pass


def test_post_check_r5_neutralizes_patronizing_labels_without_touching_good_feedback():
    patronizing = "【改进建议】你目前基础太弱，暂时别碰实验设计题，先把循环改对。"
    out = ai_review._post_check(patronizing, difficulty=3, passed=False)
    assert "仅针对本次提交中的具体证据" in out
    assert "自主决定" in out

    good = "【思路】通过。\n【改进建议】把第 3 行的变量名 x 改成 total_score。"
    assert ai_review._post_check(good, difficulty=3, passed=True) == good
