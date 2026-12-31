"""恢复同一道题的历史版本后，判定、错题本和复习计划应保持一致。"""
from contextlib import closing

import pytest

from core import judge, progress
from datetime import datetime, timedelta, timezone
from core.progress import ProgressDAO
from core.runners.base import RunResult


@pytest.mark.parametrize("first,second", [("42", "0"), ("0", "42")])
def test_return_to_older_version_is_a_new_attempt(tmp_path, monkeypatch, first, second):
    # Windows 的墙钟可能连续多次返回同一刻，顺序时间仍按微秒前推。
    frozen = datetime.now(timezone.utc)
    real_stamp = progress.local_stamp
    monkeypatch.setattr(progress, "_last_submission_time", None)
    monkeypatch.setattr(progress, "local_stamp", lambda previous=None: real_stamp(previous, now=frozen))
    runs = []

    def run(code, **kwargs):
        runs.append(code)
        return RunResult(True, code)

    monkeypatch.setattr(judge._RUNNERS["python"], "run", run)
    problem = {"id": "sample", "expected_output": "42"}
    with closing(ProgressDAO(str(tmp_path / "review.db"))) as dao:
        def submit(code):
            return judge.judge("python", problem, code, dao, pause_ai=True)

        submit(first)
        submit(second)
        # 同秒提交时按编号区分先后。
        with dao.conn:
            dao.conn.execute("UPDATE attempts SET ts = datetime('now', '-1 minute')")
        restored = submit(first)
        assert not restored.replayed and restored.pending_save is None
        assert restored.passed == (first == "42")
        assert dao.get_status("python", "sample") == ("solved" if restored.passed else "wrong")
        assert len(dao.mistake_index()) == int(not restored.passed)
        assert dao.conn.execute("SELECT last_result, review_streak FROM review_state").fetchone() == (
            ("pass", 1) if restored.passed else ("fail", 0)
        )
        # 其他课程的同题号和本课其他题不影响双击保护。
        dao.record_attempt_and_status("sql", "sample", second, True, "other course")
        dao.record_attempt_and_status("python", "other", second, True, "other problem")
        assert submit(first).replayed
        assert runs == [first, second, first]
        assert dao.attempt_count("python", "sample") == 3


def test_imported_older_code_does_not_supersede_latest_version(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "history.db"))) as dao:
        with dao.conn:
            dao.conn.executemany(
                "INSERT INTO attempts(lang, problem_id, code, passed, ai_feedback, ts) "
                "VALUES('python', 'sample', ?, ?, ?, datetime('now', ?))",
                [("current", 1, "latest", "-1 minute"), ("old", 0, "imported", "-3 minutes")],
            )
        assert dao.recent_submission("python", "sample", "current", 10) == (1, "latest")
        assert dao.recent_submission("python", "sample", "old", 10) is None


def test_future_imported_attempt_is_not_a_replay(tmp_path, monkeypatch):
    frozen = datetime.now(timezone.utc)
    real_stamp = progress.local_stamp
    monkeypatch.setattr(progress, "local_stamp", lambda previous=None: real_stamp(previous, now=frozen))
    ahead = real_stamp(now=frozen + timedelta(seconds=1))
    with closing(ProgressDAO(str(tmp_path / "future.db"))) as dao:
        with dao.conn:
            dao.conn.execute(
                "INSERT INTO attempts(lang,problem_id,code,passed,ai_feedback,ts) VALUES(?,?,?,?,?,?)",
                ("python", "sample", "42", 1, "future", ahead),
            )
        assert dao.recent_submission("python", "sample", "42", 10) is None
        assert dao.recent_submission("python", "sample", "42", 10, submitted_at=ahead) is None
