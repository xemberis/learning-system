"""合成评分。共享缓存不得决定已经保存的那一次 API 回执。"""
from collections import OrderedDict
from contextlib import closing
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core import ai_review
from core.progress import ProgressDAO


@pytest.fixture(autouse=True)
def calls(monkeypatch):
    monkeypatch.setattr(ai_review, "_feedback_cache", OrderedDict())
    chain = Mock(side_effect=AssertionError("unexpected model request"))
    monkeypatch.setattr(ai_review, "_call_chain", chain)
    return chain


def response(value):
    return (json.dumps({
        "passed": value > 60, "score": value, "feedback": f"建议核对 {value}",
        "dimensions": [{"name": "正确性", "score": value, "comment": "示例"}],
    }), "offline-fixture")


@pytest.mark.parametrize("key", ["statement", "rubric", "reference_answer", "prompt_version", "system"])
def test_open_grading_binds_question_and_version(calls, key, monkeypatch):
    question = {"id": "demo/context", "statement": "s", "rubric": "r", "reference_answer": "ref"}
    calls.side_effect = [response(95), response(33)]
    grade = lambda: ai_review.grade_open_answer("python", question, "合成答案")
    before = grade()
    before["dimensions"][0]["score"] = 0
    assert grade()["dimensions"][0]["score"] == 95
    if key == "prompt_version":
        monkeypatch.setitem(ai_review.PROMPT_VERSIONS, "open_scoring", "next")
    elif key == "system":
        monkeypatch.setattr(ai_review, "AI_OPEN_SYSTEM", "new rules")
    else:
        question[key] += " change"
    assert grade()["score"] == 33
    assert grade()["passed"] is False and calls.call_count == 2
    assert "合成答案" not in repr(list(ai_review._feedback_cache))


@pytest.mark.parametrize("key", ["statement", "title", "difficulty", "expected_output", "stdout", "stderr", "passed"])
def test_code_feedback_depends_on_execution_and_problem(calls, key):
    q = dict(id="demo/run", statement="s", title="title", difficulty=1, expected_output="one")
    run = SimpleNamespace(stdout="one", stderr="")
    calls.side_effect = [("建议 A", "offline"), ("建议 B", "offline")]
    def review(passed=True):
        return ai_review.review("python", q, "synthetic", run, passed)
    assert review() == review() and calls.call_count == 1
    if key in ("stdout", "stderr"):
        setattr(run, key, "change")
    elif key == "difficulty":
        q[key] = 3
    elif key != "passed":
        q[key] += " change"
    assert review(key != "passed").startswith("建议 B")
    assert calls.call_count == 2
    assert "synthetic" not in repr(list(ai_review._feedback_cache))


def test_long_or_ambiguous_inputs_are_separated(calls):
    calls.side_effect = [response(v) for v in [90, 91, 92, 93]]
    for expected, (stmt, rubric) in enumerate([
        ("a|b", "c"), ("a", "b|c"), ("x"*1700+"1", "r"), ("x"*1700+"2", "r")
    ], 90):
        q = dict(id="same", statement=stmt, rubric=rubric)
        assert ai_review.grade_open_answer("demo", q, "a")["score"] == expected


def test_no_id_never_occupies_slots(calls):
    calls.side_effect = [response(90), response(91)]
    for score in (90, 91):
        assert ai_review.grade_open_answer("demo", {}, "a")["score"] == score
    assert not ai_review._feedback_cache


def test_falsy_expected_output_and_policy_change(calls, monkeypatch):
    calls.side_effect = [(f"建议 {i}", "offline") for i in range(4)]
    q = {"id": "x", "expected_output": 0}
    run = SimpleNamespace(stdout="0", stderr="")
    for i, expected in enumerate([0, False, "", ""]):
        q["expected_output"] = expected
        if i == 3:
            monkeypatch.setitem(ai_review.PROMPT_VERSIONS, "code_review_beginner_pass", "next")
        assert ai_review.review("python", q, "a", run, True).startswith(f"建议 {i}")
    assert "期望输出：0" in calls.call_args_list[0].args[0]
    assert "期望输出：False" in calls.call_args_list[1].args[0]


def test_pending_and_display_are_independent(calls, monkeypatch):
    from core.judge import _judge_open
    monkeypatch.setattr("core.judge.save_judgement", lambda result, dao: result)
    calls.side_effect = [response(91)]
    result = _judge_open("demo", {"id": "sample"}, "a", None)
    result.open_grade["dimensions"][0]["score"] = 17
    assert result.pending_save.grade["dimensions"][0]["score"] == 91


@pytest.mark.parametrize("interference", ["eviction", "replacement"])
def test_http_result_does_not_read_someone_elses_cached_grade(calls, monkeypatch, tmp_path, interference):
    from fastapi.testclient import TestClient
    from api.app import create_app
    from api.routes import practice

    db_path = str(tmp_path / "history.db")
    monkeypatch.setenv("LS_PROGRESS_DB", db_path)
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.setattr("core.judge.ai_disabled", lambda: False)
    q = SimpleNamespace(id="demo/context", judge_mode="ai_open", statement="s", rubric="r")
    monkeypatch.setattr(practice, "find_problem", lambda *_: (object(), q))
    calls.side_effect = [response(91), response(17)]
    original = practice.judge

    def interleave(*args, **kwargs):
        result = original(*args, **kwargs)
        if not result.replayed:
            ai_review._feedback_cache.clear()
            if interference == "replacement":
                ai_review.grade_open_answer("python", vars(q), "a")
        return result

    monkeypatch.setattr(practice, "judge", interleave)
    body = dict(lang="python", problem_id=q.id, code="a")
    with TestClient(create_app()) as client:
        first = client.post("/api/practice/judge", json=body).json()
        assert first["passed"] and first["attempt_id"] and "91" in first["ai_feedback"]
        assert first["open_grade"] and first["open_grade"]["score"] == 91
        assert first["open_grade"]["dimensions"][0]["score"] == 91
        again = client.post("/api/practice/judge", json=body).json()
        assert again["replayed"] and again["passed"] and "91" in again["ai_feedback"]
        assert again["open_grade"] is None
    with closing(ProgressDAO(db_path)) as db:
        assert db.total_attempts() == 1 and db.dimension_averages() == {"正确性": 91}
    assert calls.call_count == (1 if interference == "eviction" else 2)
