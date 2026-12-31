"""Two independent dashboard requests must claim and notify each badge once."""
import json
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

import pytest

from core.achievements import _get_earned, _mark_earned, check_achievements
from core.progress import ProgressDAO

KEY = "achievements_earned"


@pytest.fixture
def pair(tmp_path, monkeypatch):
    monkeypatch.setattr("core.paths.load_all_paths", lambda: [])
    monkeypatch.setattr("core.loader.load_language", lambda lang: [])
    db = str(tmp_path / "dashboard.db")
    a, b = ProgressDAO(db), ProgressDAO(db)
    try:
        yield a, b
    finally:
        a.close()
        b.close()


def events(dao):
    return [json.loads(payload)["achievement_id"] for (payload,) in dao.conn.execute(
        "SELECT payload_json FROM learning_events WHERE event_type='achievement_unlocked' ORDER BY id")]


def synchronize_reads(a, b, monkeypatch):
    barrier = Barrier(2, timeout=4)
    def intercept(reader):
        used = False
        def get(key, default=None):
            nonlocal used
            value = reader(key, default)
            if key == KEY and not used:
                used = True
                barrier.wait()
            return value
        return get
    for dao in (a, b):
        monkeypatch.setattr(dao, "get_meta", intercept(dao.get_meta))


def test_two_dashboards_do_not_announce_the_same_badge(pair, monkeypatch):
    a, b = pair
    a.record_attempt_and_status("python", "demo", "print(1)", True, "ok")
    synchronize_reads(a, b, monkeypatch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(check_achievements, pair))
    expected = Counter(["first_solve", "python_first"])
    assert Counter(replies[0] + replies[1]) == expected
    assert Counter(events(b)) == expected
    assert _get_earned(b) == set(expected)
    assert check_achievements(a) == []


@pytest.mark.parametrize("previous", [None, "", "retired,,legacy", '["old,one","old,two"]'])
def test_concurrent_extensions_preserve_both_and_legacy(pair, previous, monkeypatch):
    a, b = pair
    if previous is not None:
        a.set_meta(KEY, previous)
    expected = _get_earned(a) | {"streak_3", "python_first"}
    synchronize_reads(a, b, monkeypatch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(_mark_earned, pair, ["streak_3", "python_first"]))
    assert json.loads(b.get_meta(KEY)) == sorted(expected)
    assert not events(a)


def test_unrelated_progress_and_empty_paths_cannot_create_completion(pair, monkeypatch):
    a, _ = pair
    monkeypatch.setattr("core.paths.load_all_paths", lambda: [
        SimpleNamespace(id="people_analytics", milestones=[]),
        SimpleNamespace(id="agent_mastery", milestones=[])])
    assert check_achievements(a) == []
    assert a.get_meta(KEY) is None and events(a) == []


def test_failure_does_not_partially_save_a_batch(pair):
    a, b = pair
    a.record_attempt_and_status("python", "demo", "print(1)", True, "ok")
    a.set_meta(KEY, "legacy")
    a.conn.execute("""CREATE TRIGGER reject_python BEFORE UPDATE ON meta
                      WHEN NEW.key='achievements_earned' AND NEW.value LIKE '%python_first%'
                      BEGIN SELECT RAISE(ABORT,'simulated failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="simulated failure"):
        check_achievements(a)
    assert b.get_meta(KEY) == "legacy"
    assert events(b) == []
    a.conn.execute("DROP TRIGGER reject_python")
    assert check_achievements(b) == ["first_solve", "python_first"]


def test_retry_does_not_touch_timestamp(pair):
    a, b = pair
    _mark_earned(a, "python_first")
    first = a.get_meta_ts(KEY)
    _mark_earned(b, "python_first")
    assert a.get_meta_ts(KEY) == first


def test_ignored_write_does_not_loop_or_announce(pair):
    a, b = pair
    a.record_attempt_and_status("python", "demo", "print(1)", True, "ok")
    a.conn.execute("""CREATE TRIGGER ignored BEFORE INSERT ON meta
                      WHEN NEW.key='achievements_earned' BEGIN SELECT RAISE(IGNORE); END""")
    with pytest.raises(RuntimeError, match="未生效"):
        check_achievements(a)
    assert not events(b) and b.get_meta(KEY) is None


def test_partial_overlap_keeps_announcement_order_and_saves_once(pair, monkeypatch):
    a, b = pair
    a.record_attempt_and_status("python", "demo", "print(1)", True, "ok")
    a.record_attempt_and_status("sql", "task", "select 1", True, "ok")
    original = a.compare_and_set_meta
    writes = []
    def intervene(key, old, updated):
        if not writes:
            _mark_earned(b, "python_first")
        writes.append(original(key, old, updated))
        return writes[-1]
    monkeypatch.setattr(a, "compare_and_set_meta", intervene)
    assert check_achievements(a) == ["first_solve", "sql_first"]
    assert writes == [False, True]
    assert events(b) == ["first_solve", "sql_first"]
    assert _get_earned(b) == {"first_solve", "python_first", "sql_first"}


def test_parallel_dashboard_responses_share_one_unlock(tmp_path, monkeypatch):
    from contextlib import closing
    from fastapi.testclient import TestClient
    from api.app import create_app

    path = str(tmp_path / "http.db")
    monkeypatch.setenv("LS_PROGRESS_DB", path)
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    with closing(ProgressDAO(path)) as db:
        db.record_attempt_and_status("python", "demo", "print(1)", True, "ok")
    with TestClient(create_app()) as client:
        barrier = Barrier(2, timeout=5)
        read = ProgressDAO.get_meta
        def together(self, key, default=None):
            raw = read(self, key, default)
            if key == KEY and raw is None and not getattr(self, "_observed_empty", False):
                self._observed_empty = True
                barrier.wait()
            return raw
        monkeypatch.setattr(ProgressDAO, "get_meta", together)
        def request(_):
            response = client.get("/api/dashboard?pause_ai=true")
            assert response.status_code == 200
            return response.json()["achievements"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            one, two = pool.map(request, range(2))
        assert request(2)["newly_unlocked"] == []
    assert Counter(one["newly_unlocked"] + two["newly_unlocked"]) == Counter(["first_solve", "python_first"])
    assert one["summary"]["earned"] == two["summary"]["earned"] == 2
    with closing(ProgressDAO(path)) as db:
        assert Counter(events(db)) == Counter(["first_solve", "python_first"])
