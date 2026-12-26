"""本地自然日、超长连续打卡、按日回顾和报告的同源验证。"""
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core.progress import ProgressDAO
from ui.pages.dashboard import HEATMAP_SQL


PID = "python/01_hello_and_vars/01_hello_world"


@pytest.fixture
def dao(tmp_path, monkeypatch):
    path = str(tmp_path / "activity.db")
    monkeypatch.setenv("LS_PROGRESS_DB", path)
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    db = ProgressDAO(path)
    try:
        yield db
    finally:
        db.close()


def _local(days_ago=0, at=time.min, hours=0):
    moment = datetime.combine(date.today() - timedelta(days=days_ago), at)
    return moment.astimezone(timezone(timedelta(hours=hours))).isoformat(timespec="seconds")


def _attempts(dao, rows):
    with dao.conn:
        dao.conn.executemany(
            "INSERT INTO attempts(lang,problem_id,code,passed,ai_feedback,ts) "
            "VALUES(?,?,?,?, 'private-feedback', ?)", rows)


def test_local_windows_have_exact_dates_and_one_day_drill_down(dao):
    _attempts(dao, [("python", PID, str(n), 1, _local(n, hours=-11)) for n in range(-1, 367)] +
              [("python", PID, "bad", 1, "invalid"),
               ("sql", PID, "failed", 0, _local(13, time.max, 14))])
    assert dao.attempts_by_day(days=0) == []
    assert len(dao.attempts_by_day(days=1)) == 1
    assert len(dao.attempts_by_day(days=367)) == 367
    daily = dao.attempts_by_day()
    assert len(daily) == 14
    first_day = (date.today() - timedelta(days=13)).isoformat()
    assert daily[0] == {"date": first_day, "attempts": 2, "passed": 1}
    heatmap = dao.conn.execute(HEATMAP_SQL).fetchall()
    assert len(heatmap) == 91
    assert heatmap[-14:] == [(r["date"], r["attempts"], r["passed"]) for r in daily]
    first, second = dao.attempts_on_day(first_day)
    assert set(first) == {"id", "lang", "problem_id", "ts", "passed"}
    assert first["lang"] == "sql" and not first["passed"]
    assert dao.attempts_on_day(first_day, passed=False) == [first]
    assert dao.attempts_on_day(first_day, limit=1, offset=1) == [second]
    assert dao.attempts_on_day(first_day, passed=True) == [second]
    with pytest.raises(ValueError):
        dao.attempts_on_day(first_day, limit=101)


def test_streak_does_not_truncate_or_admit_future_days_and_cache_rolls_over(dao, monkeypatch):
    _attempts(dao, [("python", PID, "x", 0, _local(i)) for i in range(-410, 1201)])
    assert dao.daily_streak() == 1201
    with dao.conn:
        dao.conn.execute("DELETE FROM attempts WHERE julianday(ts) >= julianday(?)", (_local(0),))
    assert dao.daily_streak() == 1200
    tomorrow = date.today() + timedelta(days=1)

    class Tomorrow(date):
        @classmethod
        def today(cls):
            return tomorrow

    monkeypatch.setattr("datetime.date", Tomorrow)
    assert dao.daily_streak() == 0


def test_weekly_report_uses_only_indexed_period_and_previous_passes(dao):
    _attempts(dao, [
        ("python", PID, "", 1, _local(7, time.max, 14)),
        ("python", PID, "", 1, _local(6, hours=-11)),
        ("python", PID, "", 1, _local(6, hours=14)),
        ("sql", PID, "", 0, _local(12)),
        ("sql", PID, "", 1, _local(2)),
        ("sql", PID, "", 1, _local(1)),
        ("sql", "empty", "", 0, _local(0)),
        ("sql", "future", "", 1, _local(-1)),
        ("sql", PID, "", 1, "invalid"),
    ])
    commands = []
    dao.conn.set_trace_callback(commands.append)
    day = date.today().isoformat()
    try:
        result = dao.report_activity((date.today() - timedelta(days=6)).isoformat(), day)
        dao.attempts_on_day(day)
        dao.daily_streak()
    finally:
        dao.conn.set_trace_callback(None)
    assert result == dict(submissions=5, pass_events=4, exercises=3, first_passes=1)
    plans = [" ".join(r[3] for r in dao.conn.execute("EXPLAIN QUERY PLAN " + query))
             for query in commands + [HEATMAP_SQL] if query.strip().startswith(("SELECT", "WITH"))]
    assert len(plans) == 4
    assert all("idx_attempts_clock" in plan for plan in plans)
    assert "idx_attempts_problem_clock" in plans[0]


def test_rubric_and_recommendation_ignore_out_of_window_records(dao):
    with dao.conn:
        for age, score in ((-1, 10), (0, 4), (6, 6), (7, 2)):
            dao.conn.execute("INSERT INTO rubric_scores(lang,problem_id,dimension,score,ts) "
                             "VALUES('python','q','correctness',?,?)", (score, _local(age, hours=-11)))
            dao.conn.execute("INSERT INTO learning_events(event_type,local_date,payload_json) "
                             "VALUES('recommendation_shown',?,?)", (
                                 (date.today() - timedelta(days=age)).isoformat(),
                                 "{" if age == 0 else '{"reason_code":"review_due"}'))
    trends = dao.dimension_trends(days=7)
    assert len(trends) == 1 and trends[0]["avg"] == 5 and trends[0]["count"] == 2
    assert len(dao.events_by_date(days=7)) == 2
    assert dao.recommendation_funnel(days=7)["shown"] == 2
    assert dao.recommendation_funnel_by_reason(days=7)["review_due"]["shown"] == 1
    assert dao.recommendation_funnel()["shown"] == 4


def _dashboard():
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=60)
    at.session_state["route"] = "dashboard"
    at.run()
    assert not at.exception
    return at


def test_day_review_pages_filters_and_returns_to_exercise_without_loading_draft(dao, monkeypatch):
    _attempts(dao, [("python", PID, f"print({i})", i % 2, _local()) for i in range(23)])
    dao.save_editor_draft("python", PID, "saved-draft")
    calls = []
    original = ProgressDAO.problem_attempt

    def observed(*args):
        calls.append(args[3])
        return original(*args)

    monkeypatch.setattr(ProgressDAO, "problem_attempt", observed)
    at = _dashboard()
    today = date.today().isoformat()
    at.selectbox(key="activity_day").set_value(today).run()
    assert not at.exception
    at.number_input(key=f"activity_page_{today}_全部").set_value(2).run()
    assert len(at.selectbox(key=f"activity_attempt_{today}_全部_2").options) == 3
    at.radio(key="activity_outcome").set_value("通过").run()
    assert len(at.selectbox(key=f"activity_attempt_{today}_通过_1").options) == 11
    assert calls == []
    at.toggle(key="activity_preview_22").set_value(True).run()
    assert any(c.value == "print(21)" for c in at.code)
    assert any(c.value == "private-feedback" for c in at.code)
    assert calls == [22]
    at.button(key="activity_open_22").click().run()
    assert not at.exception and at.session_state["route"] == "language"
    assert "print(21)" not in at.session_state["code::" + PID]
    assert dao.get_editor_draft("python", PID)[0] == "saved-draft"
    assert dao.total_attempts() == 23


def test_removed_course_can_still_be_read_privately(dao, monkeypatch):
    _attempts(dao, [("old", "missing", "retired-answer", 0, _local())])
    at = _dashboard()
    at.selectbox(key="activity_day").set_value(date.today().isoformat()).run()
    assert any("未收录" in c.value for c in at.caption)
    at.toggle(key="activity_preview_1").set_value(True).run()
    assert any(c.value == "retired-answer" for c in at.code)
    monkeypatch.setenv("PUBLIC_DEPLOY", "1")
    at = _dashboard()
    assert all(box.key != "activity_day" for box in at.selectbox)
    assert not at.get("file_uploader")
    assert not any("全部学习数据" in btn.label for btn in at.get("download_button"))
