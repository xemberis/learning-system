"""The transfer clock uses first successful practice assessment, independent of lock time."""
from contextlib import closing
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
import pytest

from api.routes.self_check import lock_self_check, submit_self_check
from api.schemas import SelfCheckLockRequest, SelfCheckSubmitRequest
from core.data_portability import export_all, import_all, import_archive_once
from core.loader import find_problem
from core.progress import ProgressDAO
from core.self_check import exercise_page, transfer_readiness


LOCKED_AT = datetime(2026, 5, 1, 16, tzinfo=timezone.utc)
DELAY = timedelta(hours=48)
TICK = timedelta(microseconds=1)
PASS = ["hit", "hit", "hit"]
FAIL = ["miss", "hit", "hit"]
PRACTICE_PASS_CLOCK_PREFIX = "pilot:passed-at:"
ITEMS = ["14_api_json/a08", "15_retry_review/b05", "16_scoring_rubric/e09"]


@pytest.fixture
def clock(monkeypatch):
    class Clock(datetime):
        current = LOCKED_AT

        @classmethod
        def now(cls, tz=None):
            return cls.current.astimezone(tz)

    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.delenv("RUNNER_SECURITY_MODE", raising=False)
    monkeypatch.setattr("core.self_check.datetime", Clock)
    monkeypatch.setattr(ProgressDAO, "submission_time", lambda _: Clock.current.isoformat(timespec="microseconds"))
    return Clock


def _lock(db, problem, phase, reason):
    choices = problem.checkpoint if phase == "practice" else problem.checkpoint["transfer"]
    return lock_self_check(SelfCheckLockRequest(problem_id=problem.id, phase=phase, choice=choices["correct"],
                                              reason=reason), dao=db)


def _submit(db, problem, lock, marks):
    return submit_self_check(SelfCheckSubmitRequest(problem_id=problem.id, phase=lock["phase"],
                                                   answer=lock["answer"], marks=marks), dao=db)


def _seed_other_prereqs(db, topic):
    for problem in topic.problems[:-2]:
        db.record_judgement("agent_dev", problem.id, "synthetic earlier pass", True, "", False, 3,
                            dedup_minutes=0, rubric=None, submitted_at=(LOCKED_AT - DELAY).isoformat())


def _assert_phase(db, topic, problem, expected, due):
    item = next(entry for entry in transfer_readiness(db) if entry["problem_id"] == problem.id)
    page, phase, deadline = exercise_page(problem, topic, db)
    assert item["status"] == expected
    assert deadline == due and item["due_at"] == (due.isoformat() if due else None)
    assert phase == ("transfer" if expected in {"ready", "completed"} else "preview")
    if phase == "preview":
        assert page["statement"] == problem.statement
    else:
        assert page["statement"] == problem.checkpoint["transfer"]["statement"]


@pytest.mark.parametrize("slug", ITEMS)
def test_first_successful_assessment_starts_exact_transfer_window_even_after_import(clock, tmp_path, slug):
    topic, problem = find_problem("agent_dev", f"agent_dev/{slug}")
    prerequisite = topic.problems[-2]
    passed_at = LOCKED_AT + timedelta(hours=49)
    expected = passed_at + DELAY
    with closing(ProgressDAO(str(tmp_path / "source.sqlite3"))) as db:
        _seed_other_prereqs(db, topic)
        failed = _lock(db, prerequisite, "practice", "synthetic failed first practice")
        assert not _submit(db, prerequisite, failed, FAIL)["passed"]
        clock.current += TICK
        pending = _lock(db, prerequisite, "practice", "synthetic later assessment")
        clock.current = passed_at
        _assert_phase(db, topic, problem, "locked_prereqs", None)
        assert not _submit(db, prerequisite, failed, PASS)["passed"]
        success = _submit(db, prerequisite, pending, PASS)
        assert success["passed"] and success["score"] == 10
        _assert_phase(db, topic, problem, "waiting_48h", expected)

        saved_stamp, = db.conn.execute("SELECT ts FROM attempts WHERE id=?", (success["attempt_id"],)).fetchone()
        assert saved_stamp == pending["answer"]["ts"]
        clock.current = passed_at + timedelta(hours=2)
        replay = _submit(db, prerequisite, pending, FAIL)
        assert replay["replayed"] and replay["passed"] and replay["score"] == 10
        again = _lock(db, prerequisite, "practice", "synthetic later independent pass")
        assert _submit(db, prerequisite, again, PASS)["passed"]
        _assert_phase(db, topic, problem, "waiting_48h", expected)
        archive = export_all(db)

    destination = tmp_path / "target.sqlite3"
    with closing(ProgressDAO(str(destination))) as target:
        target.record_attempt_and_status("agent_dev", "synthetic/collision", "", False, "")
        assert import_archive_once(target, archive["data"])
        assert import_archive_once(target, archive["data"]) is None
    with closing(ProgressDAO(str(destination))) as target:
        clock.current = expected - TICK
        _assert_phase(target, topic, problem, "waiting_48h", expected)
        with pytest.raises(HTTPException) as error:
            _lock(target, problem, "transfer", "not yet")
        assert error.value.status_code == 409
        clock.current = expected
        _assert_phase(target, topic, problem, "ready", expected)
        formal = _lock(target, problem, "transfer", "synthetic formal pass")
        assert _submit(target, problem, formal, PASS)["passed"]
        _assert_phase(target, topic, problem, "completed", expected)
        clock.current = expected - DELAY
        _assert_phase(target, topic, problem, "completed", expected)
        assert _submit(target, problem, formal, FAIL)["replayed"]
        assert target.event_count("self_check_previewed") == 0


def test_missing_assessment_event_does_not_move_new_success_back_to_lock_time(clock, tmp_path):
    topic, problem = find_problem("agent_dev", "agent_dev/14_api_json/a08")
    prerequisite = topic.problems[-2]
    with closing(ProgressDAO(str(tmp_path / "without-event.sqlite3"))) as db:
        _seed_other_prereqs(db, topic)
        pending = _lock(db, prerequisite, "practice", "synthetic successful grade without optional event")
        clock.current = LOCKED_AT + timedelta(hours=50)
        db.conn.execute("CREATE TRIGGER fail_evidence BEFORE INSERT ON learning_events "
                        "WHEN NEW.event_type='self_check_assessed' BEGIN SELECT RAISE(ABORT,'fixture'); END")
        assert _submit(db, prerequisite, pending, PASS)["passed"]
        assert db.event_count("self_check_assessed") == 0
        _assert_phase(db, topic, problem, "waiting_48h", clock.current + DELAY)


def test_legacy_pass_without_assessment_clock_keeps_existing_deadline(clock, tmp_path):
    topic, problem = find_problem("agent_dev", "agent_dev/14_api_json/a08")
    prerequisite = topic.problems[-2]
    with closing(ProgressDAO(str(tmp_path / "legacy.sqlite3"))) as db:
        _seed_other_prereqs(db, topic)
        db.record_judgement("agent_dev", prerequisite.id, "legacy imported answer", True, "", False, 3,
                            dedup_minutes=0, rubric=None, submitted_at=LOCKED_AT.isoformat())
        due = LOCKED_AT + DELAY
        clock.current = due - TICK
        _assert_phase(db, topic, problem, "waiting_48h", due)
        clock.current = due
        _assert_phase(db, topic, problem, "ready", due)


def test_earliest_successful_assessment_wins_even_if_its_answer_was_locked_later(clock, tmp_path):
    topic, problem = find_problem("agent_dev", "agent_dev/15_retry_review/b05")
    prerequisite = topic.problems[-2]
    with closing(ProgressDAO(str(tmp_path / "reverse-lock-order.sqlite3"))) as db:
        _seed_other_prereqs(db, topic)
        earlier_lock = _lock(db, prerequisite, "practice", "earlier lock but later assessed")
        clock.current += TICK
        later_lock = _lock(db, prerequisite, "practice", "later lock but assessed first")
        clock.current = LOCKED_AT + timedelta(hours=51)
        assert _submit(db, prerequisite, later_lock, PASS)["passed"]
        due = clock.current + DELAY
        clock.current += timedelta(hours=1)
        assert _submit(db, prerequisite, earlier_lock, PASS)["passed"]
        _assert_phase(db, topic, problem, "waiting_48h", due)


def test_clock_tracks_restored_and_copied_attempts_but_not_reused_local_ids(clock, tmp_path):
    topic, problem = find_problem("agent_dev", "agent_dev/14_api_json/a08")
    prerequisite = topic.problems[-2]
    with closing(ProgressDAO(str(tmp_path / "stable-clock.sqlite3"))) as db:
        _seed_other_prereqs(db, topic)
        lock = _lock(db, prerequisite, "practice", "synthetic saved practice")
        clock.current = LOCKED_AT + timedelta(hours=50)
        result = _submit(db, prerequisite, lock, PASS)
        due = clock.current + DELAY
        archive = export_all(db)
        with closing(ProgressDAO(str(tmp_path / "copied.sqlite3"))) as copied:
            assert import_all(copied, archive)["attempts"] == len(topic.problems) - 1
            assert import_all(copied, archive)["attempts"] == len(topic.problems) - 1
            assert copied.attempt_count("agent_dev", prerequisite.id) == 2
            _assert_phase(copied, topic, problem, "waiting_48h", due)

        with db.conn:
            db.conn.execute("DELETE FROM attempts WHERE id=?", (result["attempt_id"],))
        _assert_phase(db, topic, problem, "locked_prereqs", None)
        with db.conn:
            db.conn.execute(
                "INSERT INTO attempts(id, lang, problem_id, code, passed, ts) VALUES (?, 'agent_dev', ?, ?, 1, ?)",
                (result["attempt_id"], prerequisite.id, "independent legacy attempt", LOCKED_AT.isoformat()),
            )
        _assert_phase(db, topic, problem, "ready", LOCKED_AT + DELAY)
        with db.conn:
            db.conn.execute("DELETE FROM attempts WHERE id=?", (result["attempt_id"],))

        without_clock = {**archive["data"], "meta": [row for row in archive["data"]["meta"]
                                                    if not row["key"].startswith(PRACTICE_PASS_CLOCK_PREFIX)]}
        assert import_archive_once(db, without_clock)["attempts"] == 1
        _assert_phase(db, topic, problem, "ready", LOCKED_AT + DELAY)
        assert import_archive_once(db, archive["data"])["attempts"] == 0
        assert import_archive_once(db, archive["data"]) is None
        _assert_phase(db, topic, problem, "waiting_48h", due)

        conflicting_clock = {**archive["data"], "meta": [
            {**row, "value": LOCKED_AT.isoformat(), "updated_ts": (due + DELAY).isoformat()}
            if row["key"].startswith(PRACTICE_PASS_CLOCK_PREFIX) else row for row in archive["data"]["meta"]
        ]}
        assert import_archive_once(db, conflicting_clock)["attempts"] == 0
        _assert_phase(db, topic, problem, "waiting_48h", due)


def test_failed_clock_write_rolls_back_pass_before_retry(clock, tmp_path):
    topic, problem = find_problem("agent_dev", "agent_dev/16_scoring_rubric/e09")
    prerequisite = topic.problems[-2]
    with closing(ProgressDAO(str(tmp_path / "clock-write-retry.sqlite3"))) as db:
        _seed_other_prereqs(db, topic)
        pending = _lock(db, prerequisite, "practice", "synthetic retry after clock write failed")
        clock.current = LOCKED_AT + timedelta(hours=50)
        db.conn.execute(f"CREATE TRIGGER fail_clock BEFORE INSERT ON meta "
                        f"WHEN NEW.key LIKE '{PRACTICE_PASS_CLOCK_PREFIX}%' "
                        "BEGIN SELECT RAISE(ABORT,'fixture'); END")
        with pytest.raises(HTTPException) as exc:
            _submit(db, prerequisite, pending, PASS)
        assert exc.value.status_code == 503
        assert db.attempt_count("agent_dev", prerequisite.id) == 0
        _assert_phase(db, topic, problem, "locked_prereqs", None)
        db.conn.execute("DROP TRIGGER fail_clock")
        clock.current += timedelta(hours=1)
        assert _submit(db, prerequisite, pending, PASS)["passed"]
        _assert_phase(db, topic, problem, "waiting_48h", clock.current + DELAY)
