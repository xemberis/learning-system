"""两个窗口共用临时库。只用替身判题，不执行用户代码或请求模型。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from threading import Event

import pytest

from core import judge
from core.data_portability import export_all, import_all
from core.progress import ProgressDAO
from core.runners.base import RunResult


PROBLEM = {"id": "sample", "expected_output": "42"}


def _state(db):
    return (db.conn.execute("SELECT * FROM problems_status").fetchall(),
            db.conn.execute("SELECT * FROM review_state").fetchall())


@pytest.mark.parametrize("delayed,latest", [("42", "0"), ("0", "42")])
def test_slow_grading_keeps_newer_state_and_history_order(tmp_path, monkeypatch, delayed, latest):
    started, resume = Event(), Event()

    def run(code, **kwargs):
        if code == delayed:
            started.set()
            assert resume.wait(10)
        return RunResult(True, code)

    monkeypatch.setattr(judge._RUNNERS["python"], "run", run)
    path = str(tmp_path / "windows.db")
    with closing(ProgressDAO(path)) as old, closing(ProgressDAO(path)) as new:
        with ThreadPoolExecutor(max_workers=1) as pool:
            slow = pool.submit(judge.judge, "python", PROBLEM, delayed, old, pause_ai=True)
            try:
                assert started.wait(5)
                fresh = judge.judge("python", PROBLEM, latest, new, pause_ai=True)
                assert fresh.passed == (latest == "42") and fresh.pending_save is None
                before = _state(new)
            finally:
                resume.set()
            result = slow.result(timeout=10)
        assert _state(new) == before
        assert result.history_only and result.pending_save is None
        history = new.problem_attempts("python", "sample")
        assert [row["passed"] for row in history] == [latest == "42", delayed == "42"]
        assert new.recent_submission("python", "sample", latest, 10) is not None
        assert len(new.mistake_index()) == int(latest == "0")
        with closing(ProgressDAO(":memory:")) as restored:
            import_all(restored, export_all(new))
            assert _state(restored) == before
            assert restored.problem_attempts("python", "sample") == history


def test_pending_retry_after_later_attempt_does_not_reset_schedule(tmp_path, monkeypatch):
    path = str(tmp_path / "retry.db")
    monkeypatch.setattr(judge._RUNNERS["python"], "run", lambda code, **kw: RunResult(True, code))
    with closing(ProgressDAO(path)) as old, closing(ProgressDAO(path)) as new:
        old.conn.execute("CREATE TEMP TRIGGER fail BEFORE INSERT ON attempts "
                         "BEGIN SELECT RAISE(ABORT, 'failed'); END")
        result = judge.judge("python", PROBLEM, "0", old, pause_ai=True)
        assert result.pending_save is not None
        old.conn.execute("DROP TRIGGER fail")
        judge.judge("python", PROBLEM, "42", new, pause_ai=True)
        before = _state(new)
        judge.save_judgement(result, old)
        judge.save_judgement(result, old)
        assert _state(new) == before
        assert result.pending_save is None and result.history_only
        assert new.total_attempts() == 2 and not new.mistake_index()


def test_retry_window_uses_original_submission_time_not_retry_time(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "window.db"))) as dao:
        original = dao.conn.execute("SELECT datetime('now','-20 minutes')").fetchone()[0]
        pending = judge.PendingSave("python", "sample", "same", 3, submitted_at=original)
        result = judge.JudgeResult(True, None, "old", "", "", pending_save=pending)
        dao.record_attempt_and_status("python", "sample", "same", True, "new", update_review=True)
        before = _state(dao)
        saved = judge.save_judgement(result, dao)
        assert saved.history_only and not saved.replayed and saved.pending_save is None
        assert _state(dao) == before and dao.total_attempts() == 2
        assert dao.recent_submission("python", "sample", "same", 10) == (1, "new")


def test_cross_midnight_retry_keeps_submission_day_for_scores_events_and_due_date(tmp_path, monkeypatch):
    yesterday = date.today() - timedelta(days=1)
    stamp = datetime.combine(yesterday, time(23, 59, 59, 987000)).astimezone(timezone.utc)
    original = stamp.replace(tzinfo=None).isoformat(" ", timespec="milliseconds")
    calls = []

    def grade(*args):
        calls.append(args)
        return {"passed": False, "feedback": "retry", "llm_ok": True, "score": 30,
                "dimensions": [{"name": "正确性", "score": 30}]}

    monkeypatch.setattr(judge, "ai_disabled", lambda: False)
    monkeypatch.setattr(judge, "grade_open_answer", grade)
    with closing(ProgressDAO(str(tmp_path / "day.db"))) as dao:
        monkeypatch.setattr(dao, "submission_time", lambda: original)
        dao.conn.execute("CREATE TEMP TRIGGER fail BEFORE INSERT ON rubric_scores "
                         "BEGIN SELECT RAISE(ABORT, 'failed'); END")
        result = judge.judge("agent_dev", {"id": "essay", "judge_mode": "ai_open"}, "text", dao)
        assert result.pending_save is not None and dao.total_attempts() == 0
        dao.conn.execute("DROP TRIGGER fail")
        judge.save_judgement(result, dao)
        assert not result.history_only and result.pending_save is None and len(calls) == 1
        assert dao.attempts_by_day(2) == [{"date": yesterday.isoformat(), "attempts": 1, "passed": 0}]
        assert dao.attempts_on_day(date.today().isoformat()) == []
        assert dao.conn.execute("SELECT created_at, local_date FROM learning_events").fetchall() == [
            (original, yesterday.isoformat())]
        assert dao.conn.execute("SELECT ts FROM rubric_scores").fetchone() == (original,)
        assert dao.conn.execute("SELECT next_due_date, updated_ts FROM review_state").fetchone() == (
            date.today().isoformat(), original)


@pytest.mark.parametrize("use_panel", [False, True])
def test_retry_in_app_explains_history_only_and_keeps_latest_mistake(tmp_path, monkeypatch, use_panel):
    from streamlit.testing.v1 import AppTest

    path = str(tmp_path / "app.db")
    monkeypatch.setenv("LS_PROGRESS_DB", path)
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.setenv("RUNNER_SECURITY_MODE", "local_only")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)
    monkeypatch.setattr(judge._RUNNERS["python"], "run", lambda *a, **kw: RunResult(True, "Hello, World!"))
    pid = "python/01_hello_and_vars/01_hello_world"
    with closing(ProgressDAO(path)) as other:
        other.conn.execute("CREATE TRIGGER fail BEFORE INSERT ON attempts "
                           "BEGIN SELECT RAISE(ABORT, 'failed'); END")
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=60)
        app.session_state["route"] = "language"
        app.session_state["selected_lang"] = "python"
        app.run()
        app.text_area(key=f"editor_{pid}_0").set_value("correct").run()
        app.button(key="run_" + pid).click().run()
        assert not app.exception and app.session_state["_pending_judgements"]
        other.conn.execute("DROP TRIGGER fail")
        other.record_attempt_and_status("python", pid, "wrong", False, "try again", update_review=True)
        before = _state(other)
        app.run()  # 顶部待存面板在下次页面渲染时可用。
        app.button(key=("pending_retry_" if use_panel else "save_judge_") + pid).click().run()
        assert not app.exception and not app.session_state["_pending_judgements"]
        assert any("未更改当前进度" in info.value for info in app.info)
        assert not app.button(key="run_" + pid).disabled
        assert other.total_attempts() == 2 and _state(other) == before
    with closing(ProgressDAO(path)) as reopened:
        assert _state(reopened) == before
        assert reopened.list_mistakes()[0]["code"] == "wrong"
