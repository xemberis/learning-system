"""Readiness, exercise and unlock boundary must agree without writing any attempts."""
from datetime import datetime, timedelta, timezone
import json

import pytest

from core.loader import find_problem
from core.progress import ProgressDAO
from core.self_check import exercise_page, transfer_readiness


UTC = timezone.utc
AT = datetime(2026, 5, 2, tzinfo=UTC)


@pytest.fixture
def unit(tmp_path):
    db = ProgressDAO(str(tmp_path / "unit.db"))
    topic, problem = find_problem("agent_dev", "agent_dev/14_api_json/a08")
    try:
        yield db, topic, problem
    finally:
        db.close()


def _seed(unit, stamps, *, passed=1, lang="agent_dev"):
    dao, topic, _ = unit
    dao.conn.executemany(
        "INSERT INTO attempts(lang, problem_id, code, passed, ts) VALUES (?, ?, '', ?, ?)",
        [(lang, item.id, passed, stamp) for item, stamp in zip(topic.problems[:-1], stamps)],
    )


def _read(unit, now):
    db, topic, problem = unit
    writes = db.conn.total_changes
    page, phase, due = exercise_page(problem, topic, db, now=now)
    item = next(x for x in transfer_readiness(db, now=now) if x["problem_id"] == problem.id)
    assert writes == db.conn.total_changes
    assert (phase == "transfer") == (item["status"] in ("ready", "completed"))
    assert (page["statement"] == problem.statement) == (phase == "preview")
    assert (due.isoformat() if due else None) == item["due_at"]
    return item


@pytest.mark.parametrize("stamp,delta", [
    ("2026-04-30T08:00:00+0800", 0),
    ("2026-04-29 20:00:00-04:00", 0),
    ("2026-04-30 00:00:00.000300", 300),
    ("2026-04-30 00:00:00.00000000000000001", 1),
    ("2026-04-30T00:00:00.00030000000000Z", 300),
    ("2026-04-30 00:00:00.999999100", 1000000),
])
def test_first_possible_tick(unit, stamp, delta):
    due = AT + timedelta(microseconds=delta)
    _seed(unit, ["2026-05-01"] * 7)
    _seed(unit, [stamp] + ["2026-04-28"] * 6)
    _seed(unit, ["2026-04-24"] * 7, passed=0)
    _seed(unit, ["2026-04-23"] * 7, lang="r")
    item = _read(unit, (due - timedelta(microseconds=1)).astimezone(timezone(timedelta(hours=8))))
    assert item["status"] == "waiting_48h" and item["prereqs_done"] == 7
    assert item["hours_remaining"] == pytest.approx(1 / 3600000000, abs=1e-16)
    assert item["due_at"] == due.isoformat()
    assert _read(unit, due)["status"] == "ready"
    assert _read(unit, due.replace(tzinfo=None))["hours_remaining"] == 0


@pytest.mark.parametrize("bad", ["2026-04-31", "junk", "9999-12-31 23:59:59", "2026-01-01T24:00Z"])
def test_invalid_or_unrepresentable_pass_is_not_counted(unit, bad):
    _seed(unit, ["2026-04-29"] * 6 + [bad])
    item = _read(unit, AT)
    assert (item["prereqs_done"], item["prereqs_total"]) == (6, 7)
    assert item["due_at"] is None and item["hours_remaining"] is None
    assert item["status"] == "locked_prereqs"
    _seed(unit, ["2026-04-30"] * 7)
    assert _read(unit, AT)["status"] == "ready"


def test_missing_prerequisites_do_not_open_or_crash(unit):
    db, topic, problem = unit
    topic = type(topic)(topic.slug, topic.title, topic.lesson_md, [problem])
    assert exercise_page(problem, topic, db, AT)[1:] == ("preview", None)


def test_completion_is_preserved(unit):
    db, _, problem = unit
    db.conn.execute(
        "INSERT INTO attempts(lang, problem_id, code, passed, ts) VALUES ('agent_dev', ?, '', 1, '2026-04-20')",
        (problem.id,),
    )
    item = next(x for x in transfer_readiness(db, AT) if x["problem_id"] == problem.id)
    assert item["status"] == "completed" and item["hours_remaining"] == 0


def test_actual_routes_at_boundary(unit, monkeypatch):
    from fastapi.testclient import TestClient
    from api.app import create_app

    db, _, problem = unit
    monkeypatch.setenv("LS_PROGRESS_DB", str(db.db_path))
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.delenv("RUNNER_SECURITY_MODE", raising=False)
    _seed(unit, ["2026-04-30T08:00:00.0000001+0800"] * 7)
    db.conn.commit()
    due = AT + timedelta(microseconds=1)
    clock = AT

    class Frozen(datetime):
        @classmethod
        def now(cls, tz):
            return clock.astimezone(tz)

    monkeypatch.setattr("core.self_check.datetime", Frozen)
    client = TestClient(create_app())
    pid = problem.id

    def check_views(status, phase):
        detail = client.get(f"/api/problems/agent_dev/{pid}").json()["self_check"]
        assert (detail["phase"], detail["due_at"]) == (phase, due.isoformat())
        home = client.get("/api/home").json()
        path = client.get("/api/paths/ai_product").json()
        dashboard = client.get("/api/dashboard").json()["validity"]["transfers"]["items"]
        path_items = [t for m in path["milestones"] for t in m["transfers"]]
        for items in (home["transfers"], path_items, dashboard):
            item = next(t for t in items if t["problem_id"] == pid)
            assert (item["status"], item["due_at"]) == (status, due.isoformat())
        rec = home["next_action"] or {}
        assert (rec.get("reason_code") == "transfer_ready" and rec.get("problem_id") == pid) == (status == "ready")

    def lock(phase, choice):
        return client.post("/api/self-check/lock", json={
            "problem_id": pid, "phase": phase, "choice": choice, "reason": "case",
        })

    def submit(locked):
        response = client.post("/api/self-check/submit", json={
            "problem_id": pid, "phase": locked["phase"], "answer": locked["answer"], "marks": ["hit"] * 3,
        })
        assert response.status_code == 200
        return response.json()

    check_views("waiting_48h", "preview")
    assert lock("transfer", 0).status_code == 409
    preview = lock("preview", problem.checkpoint["correct"]).json()
    assert submit(preview)["phase"] == "preview"
    clock = due
    check_views("ready", "transfer")
    assert submit(preview)["phase"] == "preview"
    assert db.attempt_count("agent_dev", pid) == 0
    assert lock("preview", 0).status_code == 409
    actual = lock("transfer", problem.checkpoint["transfer"]["correct"]).json()
    assert submit(actual)["passed"]
    assert submit(actual)["replayed"]
    assert db.attempt_count("agent_dev", pid) == 1
    check_views("completed", "transfer")


def test_preview_locked_before_due_keeps_its_own_key_and_event(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from api.app import create_app

    pid = "agent_dev/15_retry_review/b05"
    topic, problem = find_problem("agent_dev", pid)
    correct = problem.checkpoint["correct"]
    assert correct != problem.checkpoint["transfer"]["correct"]
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.delenv("RUNNER_SECURITY_MODE", raising=False)
    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "preview.db"))
    db = ProgressDAO(str(tmp_path / "preview.db"))
    clock = AT - timedelta(seconds=1)

    class Frozen(datetime):
        @classmethod
        def now(cls, tz):
            return clock.astimezone(tz)

    monkeypatch.setattr("core.self_check.datetime", Frozen)
    try:
        _seed((db, topic, problem), [(AT - timedelta(hours=48)).isoformat()] * len(topic.problems))
        db.conn.commit()
        with TestClient(create_app()) as client:
            lock = client.post("/api/self-check/lock", json={
                "problem_id": pid, "phase": "preview", "choice": correct, "reason": "synthetic",
            })
            assert lock.status_code == 200 and lock.json()["choice_correct"]
            body = dict(problem_id=pid, phase="preview", answer=lock.json()["answer"], marks=["hit"]*3)
            clock = AT + timedelta(seconds=1)
            assert client.get(f"/api/problems/agent_dev/{pid}").json()["self_check"]["phase"] == "transfer"
            result = client.post("/api/self-check/submit", json=body).json()
            assert result["phase"] == "preview" and result["choice_correct"] and result["passed"]
            assert result["score"] == 10 and db.attempt_count("agent_dev",pid) == 0
            rows = db.conn.execute("SELECT payload_json FROM learning_events "
                                   "WHERE event_type='self_check_previewed' AND problem_id=?", (pid,)).fetchall()
            assert len(rows) == 1
            event = json.loads(rows[0][0])
            assert event["score"] == 10 and event["passed"] and event["choice_correct"]
            assert event["rubric_version"] == lock.json()["answer"]["rubric_version"]
    finally:
        db.close()
