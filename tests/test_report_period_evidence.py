from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import pytest

from core.progress import ProgressDAO
from core.report import generate_report, report_to_html, report_to_markdown


def _utc(day, clock=time.min):
    return datetime.combine(day, clock).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _populate(dao, today):
    start = today - timedelta(days=6)
    old = start - timedelta(days=1)
    tomorrow = today + timedelta(days=1)
    with dao.conn:
        dao.conn.executemany(
            "INSERT INTO attempts (lang, problem_id, code, passed, ai_feedback, ts) VALUES (?, ?, 'PRIVATE-CODE', ?, 'PRIVATE-FEEDBACK', ?)",
            [
                ("python", "same-id", 1, _utc(old, time.max)),
                ("python", "same-id", 1, _utc(start)),
                ("python", "same-id", 1, _utc(today)),
                ("sql", "same-id", 1, _utc(start)),
                ("sql", "same-id", 1, _utc(today)),
                ("python", "not-yet", 0, _utc(today)),
                ("python", "not-yet", 1, _utc(tomorrow)),
                ("python", "failed-before-window", 0, _utc(old)),
                ("python", "failed-before-window", 1, _utc(start)),
            ],
        )
        dao.conn.executemany(
            "INSERT INTO review_state (lang, problem_id, next_due_date) VALUES ('python', ?, ?)",
            [(f"due-{i}", today.isoformat()) for i in range(112)],
        )
        dao.conn.execute("INSERT INTO problems_status (lang, problem_id, status) VALUES ('python', 'due-0', 'wrong')")
    return start


def test_weekly_window_counts_first_passes_not_successful_retries():
    today = date.today()
    dao = ProgressDAO(":memory:")
    try:
        start = _populate(dao, today)
        report = generate_report(dao, 7)
        monthly = generate_report(dao, 30)
    finally:
        dao.close()
    assert report["period_start"] == start.isoformat()
    assert report["period_end"] == today.isoformat()
    assert (report["period_attempts"], report["period_passed"], report["period_exercises"], report["period_first_passes"]) == (6, 5, 4, 2)
    assert (monthly["period_attempts"], monthly["period_passed"], monthly["period_exercises"], monthly["period_first_passes"]) == (8, 6, 4, 3)
    assert report["due_reviews"] == 111
    for artifact in (report_to_markdown(report), report_to_html(report)):
        assert f"{start.isoformat()} 至 {today.isoformat()}" in artifact
        assert "本期首次通过的题目" in artifact
        assert "本期练过的题目" in artifact
        assert "111" in artifact
        assert "PRIVATE-" not in artifact


def test_report_evidence_visible_in_actual_dashboard_entry(tmp_path, monkeypatch):
    testing = pytest.importorskip("streamlit.testing.v1")
    db = str(tmp_path / "report.db")
    monkeypatch.setenv("LS_PROGRESS_DB", db)
    dao = ProgressDAO(db)
    try:
        start = _populate(dao, date.today())
    finally:
        dao.close()
    at = testing.AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=45)
    at.session_state["route"] = "dashboard"
    at.run()
    assert not at.exception
    at.button(key="gen_weekly").click().run()
    assert not at.exception
    assert f"{start.isoformat()} 至 {date.today().isoformat()}" in at.session_state["last_report_md"]
    assert "本期首次通过的题目 | 2 道" in at.session_state["last_report_md"]
    assert "本期首次通过的题目" in at.session_state["last_report_html"]
