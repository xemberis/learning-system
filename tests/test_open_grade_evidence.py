"""Exercise the real open-question parser, cache and SQLite writes with a fake response."""
from collections import OrderedDict
from contextlib import closing
import json
from unittest.mock import Mock

import pytest

from core import ai_review
from core.judge import _judge_open
from core.progress import ProgressDAO

QUESTION = {"id": "demo/open", "statement": "demo", "reference_answer": "not a grade"}


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(ai_review, "_feedback_cache", OrderedDict())
    client = Mock(side_effect=AssertionError("only simulated grades are allowed"))
    monkeypatch.setattr(ai_review, "_call_chain", client)
    return client


def result(client, data):
    client.side_effect = None
    client.return_value = (json.dumps(data), "fixture")
    return ai_review.grade_open_answer("demo", QUESTION, "response")


@pytest.mark.parametrize("false,true", [
    ("false", "true"), ("  FaLSe ", " TRUE "), (False, True), (0, 1),
])
@pytest.mark.parametrize("passed,must,review,score,verdict", [
    (True, False, False, 65, True), (True, True, False, 95, False),
    (False, False, False, 80, True), (False, False, True, 80, False),
    (True, False, False, 39, False), (False, True, True, 99, False),
])
def test_flags_are_values_not_string_truthiness(isolated, false, true, passed, must, review, score, verdict):
    forms = [false, true]
    grade = result(isolated, dict(passed=forms[passed], must_pass_failed=forms[must],
                                 needs_review=forms[review], score=score))
    assert grade["llm_ok"]
    assert grade["passed"] is verdict
    assert grade["must_pass_failed"] is must
    assert grade["needs_review"] is review


@pytest.mark.parametrize("raw", [
    '{}', '{"score":97}', '{"passed":"maybe","score":95}', '{"passed":null}',
    '{"passed":2}', '{"passed":["false"]}', '{"passed":true,"must_pass_failed":"unknown"}',
    '{"passed":false,"needs_review":{}}', '{"passed":true,"feedback":"通过', '[]',
    '```json\n{"passed":false,', '{"error":"quota"}', '  ',
])
def test_unusable_response_is_retryable_and_does_not_enter_history_or_cache(isolated, raw):
    isolated.side_effect = [(raw, "fixture"), ('{"passed":true,"score":80}', "fixture")]
    with closing(ProgressDAO(":memory:")) as db:
        bad = _judge_open("demo", QUESTION, "answer", db)
        assert bad.retryable and not bad.passed and not bad.expected_display
        assert bad.pending_save is None and bad.attempt_id is None
        assert not ai_review._feedback_cache
        assert db.total_attempts() == 0 and db.get_status("demo", QUESTION["id"]) == "unseen"
        assert not db.conn.execute("SELECT 1 FROM review_state").fetchall()
        assert db.event_count("ai_open_scored") == 0 and db.event_count("ai_open_degraded") == 1
        ok = _judge_open("demo", QUESTION, "answer", db)
        assert ok.passed and not ok.retryable and db.total_attempts() == 1
        assert ok.expected_display == QUESTION["reference_answer"]
        assert ai_review.grade_open_answer("demo", QUESTION, "answer")["passed"]
        assert isolated.call_count == 2


@pytest.mark.parametrize("score", [None, True, False, "n/a", "NaN", "Infinity", [], {}])
def test_unusable_score_is_not_an_observed_zero_or_one(isolated, score):
    res = result(isolated, {"passed": True, "score": score, "dimensions": [
        {"name": "空值"}, {"name": "坏值", "score": score}, {"name": "  ", "score": 1},
        {"name": "正确性", "score": 0}, {"name": "完整性", "score": "87.9"},
    ]})
    assert res["llm_ok"] and res["score"] is None and res["passed"]
    assert [(d["name"], d["score"]) for d in res["dimensions"]] == [("正确性", 0), ("完整性", 87)]


def test_uncertain_unscored_item_blocks_automatic_pass_without_a_fake_zero(isolated):
    payload = {"passed": False, "score": 95, "needs_review": "false", "dimensions": [
        {"name": "正确性", "score": 88}, {"name": "格式规范", "status": "uncertain"}]}
    isolated.side_effect = [(json.dumps(payload), "fixture")]
    with closing(ProgressDAO(":memory:")) as db:
        item = _judge_open("demo", QUESTION, "answer", db)
        assert not item.passed and not item.retryable
        assert db.dimension_averages() == {"正确性": 88}
        event, = db.events_by_type(["ai_open_scored"])
        assert event["payload"]["needs_review"] is True
        assert event["payload"]["uncertain_dimensions"] == 1


def test_offline_response_does_not_disclose_reference(isolated):
    isolated.side_effect = [("", None)]
    with closing(ProgressDAO(":memory:")) as db:
        item = _judge_open("demo", QUESTION, "answer", db)
        assert item.retryable and item.expected_display == ""
        assert db.total_attempts() == 0


def test_failed_response_is_unrated_and_retry_does_not_reuse_it(isolated, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from api.app import create_app
    from api.routes import practice

    path = str(tmp_path / "isolated.db")
    monkeypatch.setenv("LS_PROGRESS_DB", path)
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.setattr("core.judge.ai_disabled", lambda: False)
    question = SimpleNamespace(**QUESTION, judge_mode="ai_open")
    monkeypatch.setattr(practice, "find_problem", lambda *_: (object(), question))
    isolated.side_effect = [
        ('{"error":"timeout"}', "fixture"),
        ('{"passed":true,"score":90,"must_pass_failed":"false","needs_review":"false"}', "fixture"),
    ]
    body = dict(lang="python", problem_id=QUESTION["id"], code="answer", confidence="high")
    with TestClient(create_app()) as client:
        res = client.post("/api/practice/judge", json=body)
        assert res.status_code == 200
        first = res.json()
        assert first["retryable"] and not first["open_grade"] and not first["reference_answer"]
        assert not first["expected_display"] and first["calibration"] == "unrated"
        assert first["attempt_id"] is None and first["consecutive_failures"] == 0
        retry = client.post("/api/practice/judge", json=body).json()
        assert retry["passed"] and not retry["retryable"] and retry["attempt_id"]
        assert retry["open_grade"]["score"] == 90 and retry["calibration"] == "calibrated"
    with closing(ProgressDAO(path)) as db:
        assert db.total_attempts() == db.event_count("attempt_telemetry") == 1
        assert db.event_count("ai_open_scored") == db.event_count("ai_open_degraded") == 1
