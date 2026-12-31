"""Interleaved and failed inserts must not split a path marker from its event."""
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from api.routes import paths
from core.paths import LearningPath, Milestone
from core.progress import ProgressDAO
from ui.pages import path as page


@pytest.fixture
def writers(tmp_path, monkeypatch):
    db = str(tmp_path / "events.sqlite")
    a, b = ProgressDAO(db), ProgressDAO(db)
    a.record_attempt_and_status("python", "p", "ok", True, "")
    m = Milestone("m", "M", "synthetic", [], 1.)
    p = LearningPath("track", "T", "", "", 1., [m])
    monkeypatch.setattr(paths, "load_path", lambda name: p)
    monkeypatch.setattr(paths, "is_public_deploy", lambda: False)
    monkeypatch.setattr(paths, "transfer_readiness", lambda dao: [])
    monkeypatch.setattr(paths, "_resolve_milestone", lambda m, cache: (
        [{"lang": "python", "problem_id": "p"}], []))
    try:
        yield a, b
    finally:
        a.close()
        b.close()


def counts(dao):
    return Counter(t for t, in dao.conn.execute("SELECT event_type FROM learning_events"))


def visit(dao, api):
    if api:
        return paths.get_path_detail("track", pause_ai=True, dao=dao)
    page._emit_path_started(dao, "track")
    page._emit_milestone_completed(dao, "track", "m")


def test_api_and_app_racing_to_log_the_same_visit(writers, monkeypatch):
    a, b = writers
    barriers = {key: Barrier(2, timeout=4) for key in ["path_started:track", "milestone_done:track:m"]}
    def intercept(get):
        seen = set()
        def read(key, default=None):
            v = get(key, default)
            if key in barriers and key not in seen:
                seen.add(key)
                barriers[key].wait()
            return v
        return read
    for db in writers:
        monkeypatch.setattr(db, "get_meta", intercept(db.get_meta))
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(visit, writers, [True, False]))
    assert counts(a) == Counter(path_started=1, path_milestone_completed=1)
    assert all(b.get_meta(key) == "1" for key in barriers)


@pytest.mark.parametrize("api", [False, True])
@pytest.mark.parametrize("target", ["meta", "learning_events"])
def test_mark_and_event_rollback_then_retry(writers, api, target):
    a, b = writers
    a.conn.execute(f"""CREATE TRIGGER reject BEFORE INSERT ON {target}
                       BEGIN SELECT RAISE(ABORT,'temporary failure'); END""")
    visit(a, api)
    assert counts(b) == {}
    assert b.get_meta("path_started:track") is None and b.get_meta("milestone_done:track:m") is None
    a.conn.execute("DROP TRIGGER reject")
    visit(b, not api)
    visit(a, api)
    assert counts(a) == Counter(path_started=1, path_milestone_completed=1)


def test_competing_same_day_insert(writers):
    a, b = writers
    b.conn.execute("PRAGMA busy_timeout=0")
    outcomes = []
    def submit(dao):
        return dao.emit_event("attempt_submitted", lang="python", problem_id="p",
                              payload={"code_hash": "x"}, dedup_code_hash="x")
    def before_write(sql):
        if sql.startswith("INSERT INTO learning_events") and not outcomes:
            try:
                outcomes.append(submit(b))
            except sqlite3.OperationalError as exc:
                outcomes.append(str(exc))
    a.conn.set_trace_callback(before_write)
    try:
        result = submit(a)
    finally:
        a.conn.set_trace_callback(None)
    assert outcomes
    if isinstance(outcomes[0], str):
        assert "locked" in outcomes[0]
        outcomes[0] = submit(b)
    assert sorted([result, *outcomes])[0] == -1
    assert counts(a) == Counter(attempt_submitted=1)


def test_daily_key_is_stored_even_when_payload_omitted(writers):
    a, b = writers
    kwargs = dict(event_type="problem_failed", lang="python", problem_id="p", dedup_code_hash="x")
    assert a.emit_event(**kwargs) > 0
    assert b.emit_event(**kwargs) == -1
    assert counts(a) == Counter(problem_failed=1)


def test_public_path_and_incomplete_milestone_do_not_log_success(writers, monkeypatch):
    a, _ = writers
    monkeypatch.setattr(paths, "is_public_deploy", lambda: True)
    visit(a, True)
    assert not counts(a)
    monkeypatch.setattr(paths, "is_public_deploy", lambda: False)
    monkeypatch.setattr(paths, "_resolve_milestone", lambda m, cache: (
        [{"lang": "python", "problem_id": "p"}], ["removed"]))
    visit(a, True)
    assert counts(a) == Counter(path_started=1)


def test_local_day_is_the_key_and_distinct_answers_are_kept(writers):
    from datetime import datetime, timezone
    a, b = writers
    start = datetime(2026, 12, 31, 23, 59, 59).astimezone()
    following = datetime(2027, 1, 1, 0, 0).astimezone()
    opts = dict(event_type="attempt_submitted", lang="python", problem_id="p", dedup_code_hash="aa")
    a.emit_event("attempt_submitted", "python", problem_id="p", submitted_at=start.isoformat())
    with a.conn:
        a.conn.execute("UPDATE learning_events SET payload_json='broken'")
    assert a.emit_event(**opts, submitted_at=start.isoformat()) > 0
    assert b.emit_event(**opts, submitted_at=start.astimezone(timezone.utc).isoformat()) == -1
    assert b.emit_event(**opts, submitted_at=following.isoformat()) > 0
    for field, value in [("event_type", "problem_passed"), ("lang", "r"),
                         ("problem_id", "another"), ("dedup_code_hash", "bb")]:
        assert b.emit_event(**dict(opts, **{field: value}), submitted_at=start.isoformat()) > 0
    assert counts(b) == Counter(attempt_submitted=6, problem_passed=1)


def test_marker_is_rolled_back_on_ignored_event(writers):
    a, b = writers
    a.conn.execute("""CREATE TRIGGER ignored BEFORE INSERT ON learning_events
                      BEGIN SELECT RAISE(IGNORE); END""")
    visit(a, False)
    assert counts(b) == {} and b.get_meta("path_started:track") is None
    a.conn.execute("DROP TRIGGER ignored")
    visit(b, True)
    assert counts(a) == Counter(path_started=1, path_milestone_completed=1)


def test_marker_does_not_change_unrelated_repeated_events(writers):
    a, b = writers
    a.set_meta("path_started:track", "legacy")
    visit(b, True)
    for db in writers:
        db.emit_event("lesson_viewed", lang="python", topic_id="only")
    assert counts(b) == Counter(path_milestone_completed=1, lesson_viewed=2)
    assert b.get_meta("path_started:track") == "legacy"


def test_conflicting_payload_is_not_silently_overwritten(writers):
    a, _ = writers
    payload = {"code_hash": "a"}
    with pytest.raises(ValueError, match="标识"):
        a.emit_event("problem_failed", payload=payload, dedup_code_hash="b")
    assert payload == {"code_hash": "a"} and not counts(a)
