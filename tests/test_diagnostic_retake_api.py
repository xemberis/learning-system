"""The local diagnostic changes the starting point without changing practice history."""
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from core.diagnostic import DIAGNOSTIC_QUESTIONS
from core.loader import find_problem, load_language
from core.progress import ProgressDAO


INTRO = {"01_hello_and_vars", "02_conditionals", "03_loops", "04_functions", "05_lists"}
SELF = "agent_dev/14_api_json/a01"
WRONG = "sql/01_select_where/01_select_all"


@pytest.fixture
def local_client(monkeypatch, tmp_path):
    filename = str(tmp_path / "synthetic.sqlite3")
    monkeypatch.setenv("LS_TEST_MODE", "1")
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.setenv("LS_PROGRESS_DB", filename)
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.delenv("RUNNER_SECURITY_MODE", raising=False)
    with TestClient(create_app(), raise_server_exceptions=False) as client, closing(ProgressDAO(filename)) as dao:
        yield client, dao


def _answers(correct_positions):
    return {q["id"]: q["answer"] if i in correct_positions else (q["answer"] + 1) % len(q["options"])
            for i, q in enumerate(DIAGNOSTIC_QUESTIONS, 1)}


def _submit(client, answers):
    return client.post("/api/diagnostic/submit", json={"answers": answers})


def _successful(client, answers, key, path, milestone):
    response = _submit(client, answers)
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["choices"] == answers
    assert result["recommendation_key"] == key
    assert result["recommendation"]["path"] == path
    assert result["recommendation"]["milestone"] == milestone
    assert len(response.json()["review"]) == len(answers)
    return result


def _assert_result(client, result):
    for path, field in (("/api/diagnostic", "result"), ("/api/home", "diagnostic"), ("/api/paths", "diagnostic")):
        response = client.get(path)
        assert response.status_code == 200, response.text
        assert response.json()[field] == result, path


def test_retake_updates_recommendation_while_preserving_milestone_and_self_check(local_client):
    client, dao = local_client
    old = _successful(client, _answers(set()), "zero_base", "agent_mastery", "a0")
    introductory = [p.id for topic in load_language("python") if topic.slug in INTRO for p in topic.problems]
    assert len(introductory) >= 20
    for pid in introductory + [WRONG]:
        dao.record_judgement(pid.split("/")[0], pid, "synthetic practice", pid != WRONG, "",
                             update_review=True, difficulty=1, dedup_minutes=0, rubric=None)

    _, exercise = find_problem("agent_dev", SELF)
    locked = client.post("/api/self-check/lock", json={
        "problem_id": SELF, "phase": "practice", "choice": exercise.checkpoint["correct"],
        "reason": "Synthetic diagnostic coexistence check",
    })
    assert locked.status_code == 200, locked.text
    body = locked.json()
    assessed = client.post("/api/self-check/submit", json={
        "problem_id": SELF, "phase": "practice", "answer": body["answer"],
        "marks": [True] * len(body["rubric"]),
    })
    assert assessed.status_code == 200 and assessed.json()["score"] == 10
    home = client.get("/api/home").json()
    before = (dao.total_attempts(), home["totals"], home["next_action"]["problem_id"])

    higher = _answers(set(range(1, 7)))
    pending = dict(higher)
    pending.pop(DIAGNOSTIC_QUESTIONS[-1]["id"])
    assert _submit(client, pending).status_code == 400
    with TestClient(create_app(), raise_server_exceptions=False) as reopened:
        _assert_result(reopened, old)

    for answers, key, path, milestone in (
        (higher, "all_good", "agent_mastery", "a2"),
        (higher, "all_good", "agent_mastery", "a2"),
        (_answers({3, 4}), "data_oriented", "people_analytics", "m1"),
        (_answers(set()), "zero_base", "agent_mastery", "a0"),
    ):
        result = _successful(client, answers, key, path, milestone)
        _assert_result(client, result)
        assert dao.get_meta("diagnostic_recommendation") == key
        home = client.get("/api/home").json()
        assert (dao.total_attempts(), home["totals"], home["next_action"]["problem_id"]) == before
        assert dao.get_status("agent_dev", SELF) == "solved"
    milestones = client.get("/api/paths/agent_mastery").json()["milestones"]
    done = next(row for row in milestones if row["id"] == "a0")
    assert done["is_complete"] and done["total"] == len(introductory) and done["next_problem"] is None
    assert dao.problem_attempts("agent_dev", SELF, limit=1)[0]["id"] == assessed.json()["attempt_id"]


@pytest.mark.parametrize("choice,status", [(-1, 400), (4, 400), (True, 422), ("1", 422), (1.0, 422)])
def test_malformed_retake_does_not_replace_last_complete_result(local_client, choice, status):
    client, dao = local_client
    saved = _successful(client, _answers(set(range(1, 7))), "all_good", "agent_mastery", "a2")
    incomplete = _answers(set())
    incomplete[DIAGNOSTIC_QUESTIONS[0]["id"]] = choice
    response = _submit(client, incomplete)
    assert response.status_code == status, response.text
    if status == 400:
        assert "第 1 题" in response.json()["detail"]
    _assert_result(client, saved)
    assert dao.get_meta("diagnostic_recommendation") == "all_good"
    assert dao.total_attempts() == 0


def test_failed_retake_returns_retryable_error_and_keeps_previous_state(local_client):
    client, dao = local_client
    saved = _successful(client, _answers(set(range(1, 7))), "all_good", "agent_mastery", "a2")
    dao.conn.execute("""
        CREATE TRIGGER refuse_recommendation BEFORE INSERT ON meta WHEN NEW.key='diagnostic_recommendation'
        BEGIN SELECT RAISE(ABORT, 'synthetic storage failure'); END
    """)
    lower = _answers(set())
    response = _submit(client, lower)
    assert response.status_code == 503, response.text
    assert "再次提交" in response.json()["detail"]
    _assert_result(client, saved)
    assert dao.get_meta("diagnostic_recommendation") == "all_good"
    dao.conn.execute("DROP TRIGGER refuse_recommendation")
    _successful(client, lower, "zero_base", "agent_mastery", "a0")
