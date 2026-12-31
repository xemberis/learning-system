"""只用临时数据库、假点评和本地运行器验证练习结算。"""
import sqlite3
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from core import judge
from core.progress import ProgressDAO
from core.runners.base import RunResult


def row_count(dao, table):
    return dao.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


@pytest.fixture()
def dao(tmp_path):
    db = ProgressDAO(str(tmp_path / "isolated.db"))
    try:
        yield db
    finally:
        db.close()


def test_open_grade_failure_rolls_back_and_retry_skips_model(dao, monkeypatch):
    calls = []

    def grade(*args):
        calls.append(args)
        return {"passed": True, "feedback": "ok", "score": 92, "llm_ok": True,
                "dimensions": [{"name": "正确性", "score": 92}]}

    monkeypatch.setattr(judge, "grade_open_answer", grade)
    monkeypatch.setattr(judge, "ai_disabled", lambda: False)  # 只使用上面的评分桩，离线也要到达写库故障点。
    dao.conn.execute("""
        CREATE TRIGGER fail_rubric BEFORE INSERT ON rubric_scores
        BEGIN SELECT RAISE(ABORT, 'simulated disk failure'); END
    """)
    result = judge.judge("agent_dev", {"id": "open-example", "judge_mode": "ai_open"}, "original", dao)
    assert result.passed and result.pending_save is not None
    for table in ("attempts", "problems_status", "review_state", "rubric_scores", "learning_events"):
        assert row_count(dao, table) == 0
    dao.conn.execute("DROP TRIGGER fail_rubric")
    saved = judge.save_judgement(result, dao)
    assert saved.pending_save is None and saved.passed
    assert saved.open_grade["score"] == 92
    judge.save_judgement(saved, dao)
    assert len(calls) == 1
    for table in ("attempts", "problems_status", "review_state", "rubric_scores", "learning_events"):
        assert row_count(dao, table) == 1


@pytest.mark.parametrize("legacy_client", [False, True])
@pytest.mark.parametrize("same_answer_already_saved", [False, True])
def test_pending_http_retry_after_a_new_attempt_reuses_the_original_row(
        tmp_path, monkeypatch, legacy_client, same_answer_already_saved):
    from fastapi.testclient import TestClient
    from api.app import create_app

    path = str(tmp_path / "pending-http.db")
    monkeypatch.setenv("LS_PROGRESS_DB", path)
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.delenv("RUNNER_SECURITY_MODE", raising=False)
    monkeypatch.setattr(judge._RUNNERS["python"], "run", lambda code, **kw: RunResult(True, code))
    pid = "python/01_hello_and_vars/01_hello_world"
    initial = {"lang": "python", "problem_id": pid, "code": "Hello, World!", "pause_ai": True}

    with closing(ProgressDAO(path)) as db, TestClient(create_app()) as client:
        with db.conn:
            db.conn.execute("CREATE TRIGGER fail BEFORE INSERT ON attempts "
                            "BEGIN SELECT RAISE(ABORT, 'simulated failure'); END")
        response = client.post("/api/practice/judge", json=initial)
        assert response.status_code == 200
        pending = response.json()["pending_save"]
        assert pending is not None
        assert pending["recovery_id"]
        if legacy_client:
            pending.pop("recovery_id")
        with db.conn:
            db.conn.execute("DROP TRIGGER fail")
        if same_answer_already_saved:
            other = client.post("/api/practice/judge", json=initial).json()
            assert other["passed"] and other["attempt_id"] is not None
        elif not legacy_client:
            with db.conn:
                db.conn.execute("CREATE TRIGGER fail_receipt BEFORE INSERT ON submission_recovery_receipts "
                                "BEGIN SELECT RAISE(ABORT, 'simulated receipt write failure'); END")
            failed = client.post("/api/practice/save-pending", json=pending).json()
            assert not failed["saved"] and db.total_attempts() == 0
            assert row_count(db, "review_state") == 0 and row_count(db, "problems_status") == 0
            with db.conn:
                db.conn.execute("DROP TRIGGER fail_receipt")
        first = client.post("/api/practice/save-pending", json=pending).json()
        assert first["saved"] and first["replayed"] == same_answer_already_saved
        assert first["history_only"] is False
        if same_answer_already_saved:
            assert first["attempt_id"] == other["attempt_id"]
        latest = client.post("/api/practice/judge", json={**initial, "code": "wrong"}).json()
        assert not latest["passed"]
        before = db.conn.execute("SELECT * FROM review_state").fetchall()
        events_before = db.event_count()

        replay = client.post("/api/practice/save-pending", json=pending).json()
        assert replay["saved"] and replay["replayed"]
        assert replay["attempt_id"] == first["attempt_id"]
        assert replay["history_only"] == first["history_only"]
        assert db.total_attempts() == 2
        assert db.event_count() == events_before
        assert db.conn.execute("SELECT * FROM review_state").fetchall() == before
        assert db.get_status("python", pid) == "wrong"
        if not legacy_client:
            wrong_receipt = client.post("/api/practice/save-pending", json={**pending, "code": "different"}).json()
            assert not wrong_receipt["saved"] and wrong_receipt["attempt_id"] is None
            assert db.total_attempts() == 2

        # Even an identical clock tick and answer can be a new user submission.
        monkeypatch.setattr(ProgressDAO, "submission_time", lambda self: pending["submitted_at"])
        independent = client.post("/api/practice/judge", json=initial).json()
        assert not independent["replayed"] and independent["attempt_id"] != first["attempt_id"]
        assert db.total_attempts() == 3


def test_pending_replay_preserves_the_first_history_only_result(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from api.app import create_app

    path = str(tmp_path / "history-only.db")
    monkeypatch.setenv("LS_PROGRESS_DB", path)
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.delenv("RUNNER_SECURITY_MODE", raising=False)
    pid = "python/01_hello_and_vars/01_hello_world"
    with closing(ProgressDAO(path)) as db, TestClient(create_app()) as client:
        db.record_attempt_and_status("python", pid, "later wrong", False, "", update_review=True)
        pending = {
            "lang": "python", "pid": pid, "code": "earlier correct", "passed": True,
            "submitted_at": db.conn.execute("SELECT datetime('now','-1 minute')").fetchone()[0],
            "recovery_id": "a" * 32,
        }
        first = client.post("/api/practice/save-pending", json=pending).json()
        assert first["saved"] and first["history_only"] and not first["replayed"]

        replay = client.post("/api/practice/save-pending", json=pending).json()
        assert replay == {**first, "replayed": True}
        assert db.total_attempts() == 2 and db.get_status("python", pid) == "wrong"


def test_simultaneous_submits_leave_one_attempt_and_review(tmp_path, monkeypatch):
    path = str(tmp_path / "race.db")
    connections = [ProgressDAO(path), ProgressDAO(path)]
    gate = Barrier(2, timeout=5)
    def review(*args):
        gate.wait()
        return "ok"

    monkeypatch.setattr(judge, "review", review)
    monkeypatch.setattr(judge, "ai_disabled", lambda: False)  # 确保两次提交都经过上面的同步屏障。
    monkeypatch.setattr(judge._RUNNERS["python"], "run", lambda *a, **kw: RunResult(True, "42"))
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(judge.judge, "python", {"id": "same", "expected_output": "42"},
                                   "print(42)", dao) for dao in connections]
            results = [future.result(timeout=10) for future in futures]
        assert all(r.passed and r.pending_save is None for r in results)
        assert sum(r.replayed for r in results) == 1
        assert row_count(connections[0], "attempts") == 1
        assert connections[0].conn.execute("SELECT review_streak FROM review_state").fetchall() == [(1,)]
    finally:
        for connection in connections:
            connection.close()


def test_feedback_uses_failed_case_and_does_not_leak_answer(dao, monkeypatch):
    monkeypatch.setattr(judge, "review", lambda *args: "feedback")
    monkeypatch.setattr(judge._RUNNERS["python"], "run", lambda *a, **kw: RunResult(True, kw["stdin"]))
    problem = {"id": "three-cases", "expected_output": "wrong default", "tests": [
        {"stdin": "1", "expected_output": "1"},
        {"stdin": "2", "expected_output": "hidden\nvalue"},
        {"stdin": "3", "expected_output": "3"},
    ]}
    result = judge.judge("python", problem, "print(input())", dao)
    assert not result.passed and (result.passed_count, result.test_count) == (1, 3)
    assert "2 行 / 12 字符" in result.expected_display and "hidden" not in result.expected_display
    assert result.actual_display == "2"
    problem["tests"][1]["expected_output"] = "2"
    result = judge.judge("python", problem, "print(input()) # second try", dao)
    assert result.passed and result.expected_display == result.actual_display == "3"
    assert result.passed_count == result.test_count == 3


def test_telemetry_failure_does_not_prompt_duplicate_save(dao, monkeypatch):
    def offline(*args, **kwargs):
        raise sqlite3.OperationalError("telemetry offline")

    monkeypatch.setattr(dao, "emit_event", offline)
    result = judge.JudgeResult(True, None, "ok", "", "",
                               pending_save=judge.PendingSave("python", "pid", "print(42)", 2))
    assert judge.save_judgement(result, dao).pending_save is None
    assert row_count(dao, "attempts") == 1
    assert dao.get_status("python", "pid") == "solved"


def test_history_read_failure_stops_before_executing_or_grading(tmp_path, monkeypatch):
    def unavailable(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    db = ProgressDAO(str(tmp_path / "locked.db"))
    monkeypatch.setattr(db, "recent_submission", unavailable)
    monkeypatch.setattr(judge._RUNNERS["python"], "run", lambda *_a, **_k: pytest.fail("执行了代码"))
    monkeypatch.setattr(judge, "grade_open_answer", lambda *_a, **_k: pytest.fail("请求了模型"))
    try:
        for mode in ("run", "ai_open"):
            result = judge.judge("python", {"id": "python/test/p", "judge_mode": mode}, "test", db)
            assert result.retryable and result.pending_save is None
            assert "无法核对最近提交" in result.retry_notice
        assert db.total_attempts() == 0
    finally:
        db.close()


@pytest.mark.parametrize("switch_pages", [True, False])
def test_app_retries_only_the_original_submission(tmp_path, monkeypatch, switch_pages):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest

    pid = "python/01_hello_and_vars/01_hello_world"
    path = str(tmp_path / "app.db")
    monkeypatch.setenv("LS_PROGRESS_DB", path)
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)
    runs = []

    def run(code, **kw):
        runs.append(code)
        return RunResult(True, "wrong")

    monkeypatch.setattr(judge._RUNNERS["python"], "run", run)
    monkeypatch.setattr(judge, "review", lambda *args: "feedback")
    db = ProgressDAO(path)
    try:
        db.conn.execute("""
            CREATE TRIGGER fail_attempt BEFORE INSERT ON attempts
            BEGIN SELECT RAISE(ABORT, 'simulated disk failure'); END
        """)
        at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=60)
        at.session_state["route"] = "language"
        at.session_state["selected_lang"] = "python"
        at.run()
        at.text_area(key=f"editor_{pid}_0").set_value('print("first")').run()
        at.button(key=f"run_{pid}").click().run()
        assert not at.exception
        assert any("学习进度未保存" in w.value for w in at.warning)
        assert row_count(db, "attempts") == 0
        at.text_area(key=f"editor_{pid}_0").set_value('print("edit")').run()
        assert at.button(key=f"reset_{pid}").disabled
        assert at.button(key=f"run_{pid}").disabled
        if switch_pages:
            at.button(key="back_home_python").click().run()
            assert not at.exception
            assert len(at.session_state["_pending_judgements"]) == 1
            assert not any('print("first")' in item.value for item in at.code)
            at.toggle(key=f"pending_show_{pid}").set_value(True).run()
            assert any('print("first")' in item.value for item in at.code)
            at.button(key=f"pending_retry_{pid}").click().run()
            assert any("仍然无法写入进度" in item.value for item in at.warning)
            assert db.total_attempts() == 0
            at.button(key="side_python").click().run()
            assert not at.exception
            assert at.button(key=f"run_{pid}").disabled
        db.conn.execute("DROP TRIGGER fail_attempt")
        key = f"pending_retry_{pid}" if switch_pages else f"save_judge_{pid}"
        at.button(key=key).click().run()
        assert not at.exception
        assert not at.session_state["_pending_judgements"]
        assert row_count(db, "review_state") == 1
        assert not at.button(key=f"run_{pid}").disabled
        assert not any("学习进度未保存" in w.value for w in at.warning)
        assert at.text_area(key=f"editor_{pid}_0").value == 'print("edit")'
        assert runs == ['print("first")']
        assert db.conn.execute("SELECT code FROM attempts").fetchall() == [('print("first")',)]
    finally:
        db.close()


def test_draft_can_be_recovered_after_app_restart_without_marking_attempt(tmp_path, monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest

    path = str(tmp_path / "drafts.db")
    monkeypatch.setenv("LS_PROGRESS_DB", path)
    monkeypatch.setenv("RUNNER_SECURITY_MODE", "local_only")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)
    pid = "python/01_hello_and_vars/01_hello_world"
    editor = f"editor_{pid}_0"
    content = "# 我的本机草稿\nprint('hello')"

    def fresh():
        at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=60)
        at.session_state["route"] = "language"
        at.session_state["selected_lang"] = "python"
        at.run()
        assert not at.exception
        return at

    first = fresh()
    first.text_area(key=editor).set_value(content).run()
    first.button(key=f"draft_save_{pid}").click().run()
    assert not first.exception
    monkeypatch.setenv("PUBLIC_DEPLOY", "1")
    shared = fresh()
    assert not any(content in item.value for item in shared.code)
    assert not any(button.key == f"draft_restore_{pid}" for button in shared.button)
    monkeypatch.delenv("PUBLIC_DEPLOY")
    second = fresh()
    assert second.text_area(key=editor).value != content
    second.button(key=f"draft_restore_{pid}").click().run()
    assert not second.exception
    assert second.text_area(key=f"editor_{pid}_1").value == content
    second.button(key=f"draft_delete_{pid}").click().run()
    assert not second.exception
    assert second.text_area(key=f"editor_{pid}_1").value == content
    db = ProgressDAO(path)
    try:
        assert db.get_editor_draft("python", pid) is None
        assert db.get_status("python", pid) == "unseen"
        assert row_count(db, "attempts") == 0
        assert row_count(db, "review_state") == 0
    finally:
        db.close()


def test_pending_queue_distinguishes_homonyms_and_replays_without_duplicate(tmp_path, monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from ui.pending_judgements import _Entry

    db_file = str(tmp_path / "queue.db")
    monkeypatch.setenv("LS_PROGRESS_DB", db_file)
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.setenv("RUNNER_SECURITY_MODE", "local_only")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    first = judge.PendingSave("python", "python/old/a", "first", 1)
    second = judge.PendingSave("python", "python/old/b", "second", 1)
    entries = {(p.lang, p.pid): _Entry("重复题名", p, True, "完成") for p in (first, second)}
    db = ProgressDAO(db_file)
    try:
        db.record_attempt_and_status(second.lang, second.pid, second.code, True, "已存", update_review=True)
        at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=60)
        at.session_state["route"] = "catalog"
        at.session_state["_pending_judgements"] = entries
        at.run()
        assert not at.exception
        options = at.selectbox(key="pending_judgement_select").options
        assert len(set(options)) == 2
        at.selectbox(key="pending_judgement_select").select(options[-1]).run()
        at.button(key=f"pending_retry_{second.pid}").click().run()
        assert not at.exception
        assert list(at.session_state["_pending_judgements"]) == [(first.lang, first.pid)]
        assert db.total_attempts() == 1
        assert row_count(db, "review_state") == 1
        at.button(key=f"pending_retry_{first.pid}").click().run()
        assert not at.exception
        assert not at.session_state["_pending_judgements"]
        assert db.total_attempts() == 2
        assert row_count(db, "review_state") == 2
    finally:
        db.close()
