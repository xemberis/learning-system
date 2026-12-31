"""Current-course review summaries must not hide or mutate archived history."""
from contextlib import closing
from datetime import date, timedelta

from fastapi.testclient import TestClient

from api.app import create_app
from core.progress import ProgressDAO
from tests.test_app_flow import PID, _app


def install(db, rows):
    with db.conn:
        db.conn.executemany(
            "INSERT INTO review_state(lang,problem_id,next_due_date,interval_days,review_streak,last_result) "
            "VALUES (?,?,?,?,?,?)", rows)


def seed(tmp_path, monkeypatch):
    path = str(tmp_path / "flow.db")
    monkeypatch.setenv("LS_PROGRESS_DB", path)
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    with closing(ProgressDAO(path)) as db:
        install(db, [
            ("python", "gone", "2000-01-01", 59, 0, "fail"),
            ("sql", PID, "2000-01-01", 63, 0, "fail"),
            ("python", PID, date.today().isoformat(), 3, 1, "pass"),
        ])
    return path


def test_dashboard_api_uses_the_same_course_keys_and_keeps_archives(tmp_path, monkeypatch):
    path = seed(tmp_path, monkeypatch)
    with TestClient(create_app()) as client:
        response = client.get("/api/dashboard?pause_ai=true")
    assert response.status_code == 200
    health = response.json()["review_health"]
    assert health["total_pool"] == health["total_due"] == health["due_today"] == 1
    assert health["high_risk"] == [] and health["avg_interval"] == 3
    with closing(ProgressDAO(path)) as db:
        assert db.review_health_stats()["total_pool"] == len(db.get_due_reviews()) == 3


def test_streamlit_does_not_tell_users_to_review_retired_questions(tmp_path, monkeypatch):
    seed(tmp_path, monkeypatch)
    app = _app(tmp_path, monkeypatch)
    app.session_state["route"] = "dashboard"
    app.run()
    assert not app.exception
    metrics = {m.label: m.value for m in app.metric}
    assert metrics["复习池"] == "1" and metrics["高风险题"] == "0"
    assert metrics["平均间隔"] == "3 天"
    assert any("「到期复习」有 1 道" in c.value for c in app.caption)


def test_duplicate_ids_and_global_risk_order_are_independent_of_batches():
    today = date.today()
    keys = [("python", f"p{i:04d}") for i in range(805)] + [("sql", "p0804")]
    with closing(ProgressDAO(":memory:")) as db:
        install(db, [
            (lang, pid, (today - timedelta(days=i//2+1)).isoformat(), 1 if i < 800 else 61, 0, "fail")
            for i, (lang, pid) in enumerate(keys)
        ] + [("cpp", "p0804", "1999-01-01", 135, 0, "fail")])
        db.mark_status("sql", "p0804", "wrong")
        before = db.conn.total_changes
        trace = []
        db.conn.set_trace_callback(trace.append)
        h = db.review_health_stats(iter(keys + keys))
        db.conn.set_trace_callback(None)
        assert db.conn.total_changes == before
        assert len(trace) <= 4
        assert h["total_pool"] == h["total_due"] == h["high_risk_count"] == 806
        assert h["avg_interval"] == 1.4 and h["wrong_due"] == 1
        assert h["buckets"] == {"1_3": 6, "4_7": 8, "7_plus": 792}
        assert [(r["lang"], r["problem_id"]) for r in h["high_risk"]] == [
            keys[i] for i in [804, 805, 802, 803, 800, 801, 798, 799, 796, 797]
        ]
        assert db.review_health_stats([])["total_pool"] == 0


def test_future_and_malformed_rows_never_count_as_due():
    with closing(ProgressDAO(":memory:")) as db:
        install(db, [("sql", f"x{i}", due, 3+i, 0, "fail") for i, due in enumerate(
            [None, "2022-02-29", "9999-12-31", "0000-01-01", "2000-01-01", date.today().isoformat()])])
        keys = [("sql", f"x{i}") for i in range(6)]
        h = db.review_health_stats(keys)
        assert h["total_pool"] == 6 and h["avg_interval"] == 5.5
        assert h["total_due"] == 2 and h["high_risk_count"] == 1
        assert h["due_today"] == 1 and h["buckets"]["7_plus"] == 1
        assert h["total_due"] == len(db.current_due_dates(keys))
        assert db.review_health_stats([("sql", "x2")])["avg_interval"] == 5
