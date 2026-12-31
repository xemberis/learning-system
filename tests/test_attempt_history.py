"""历史提交的读取与恢复不能改动进度或用户保存的草稿。"""
from pathlib import Path
import sqlite3

import pytest
from streamlit.testing.v1 import AppTest

from core.progress import ProgressDAO


PID = "python/01_hello_and_vars/01_hello_world"
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def db(tmp_path, monkeypatch):
    db_file = str(tmp_path / "history.db")
    monkeypatch.setenv("LS_PROGRESS_DB", db_file)
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    dao = ProgressDAO(db_file)
    try:
        yield dao
    finally:
        dao.close()


def _app(route="language"):
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    app.session_state["route"] = route
    app.session_state["selected_lang"] = "python"
    app.session_state["selected_topic_idx"] = 0
    app.session_state["selected_problem_idx"] = 0
    app.run()
    assert not app.exception
    return app


def test_history_respects_exercise_clock_and_tied_invalid_times(db):
    times = ["2025-06-06 16:00:00+08:00", "2025-06-06 08:01:00", "2025-06-06T08:00:00Z",
             "bad", "2024-01-01 00:00:00", "no-time"]
    with db.conn:
        db.conn.executemany("INSERT INTO attempts(lang,problem_id,code,passed,ai_feedback,ts) "
                            "VALUES('python',?,?,?,?,?)",
                            [(PID, str(i), i % 2, "反馈", ts) for i, ts in enumerate(times)])
    another = db.record_attempt_and_status("python", "python/other/other", "secret", False, "")
    pre = db.problem_attempts("python", PID, limit=2)
    assert set(pre[0]) == {"ts", "passed", "id"}
    assert [r["id"] for r in pre] == [2, 3]
    assert [r["id"] for r in db.problem_attempts("python", PID, before=3)] == [1, 5, 6, 4]
    assert [r["id"] for r in db.problem_attempts("python", PID, before=6)] == [4]
    assert [r["id"] for r in db.problem_attempts("python", PID, passed=True)] == [2, 6, 4]
    assert [r["id"] for r in db.problem_attempts("python", PID, passed=False)] == [3, 1, 5]
    assert db.problem_attempts("python", PID, before=another) == []
    assert db.problem_attempt("python", PID, another) is None
    assert db.problem_attempt("sql", PID, 2) is None
    assert db.problem_attempt("python", PID, 1) == {"code": "0", "feedback": "反馈"}
    for limit in (0, 101):
        with pytest.raises(ValueError):
            db.problem_attempts("python", PID, limit=limit)


def test_history_indexes_apply_to_real_queries_and_keep_latest_failure(db):
    with db.conn:
        db.conn.executemany("INSERT INTO attempts(lang,problem_id,code,passed,ts) "
                            "VALUES('python',?,?,?,'2026-01-01 00:00:00')",
                            [(PID, "wrong-first", 0), (PID, "wrong-last", 0), (PID, "pass", 1)])
        db.conn.execute("INSERT INTO problems_status(lang,problem_id,status) VALUES('python',?,'wrong')", (PID,))
    queries = []
    db.conn.set_trace_callback(queries.append)
    try:
        assert db.list_mistakes()[0]["code"] == "wrong-last"
        assert db.problem_attempts("python", PID)[0]["passed"]
        assert db.recent_attempts(1)[0]["passed"]
    finally:
        db.conn.set_trace_callback(None)
    plans = [" ".join(row[3] for row in db.conn.execute("EXPLAIN QUERY PLAN " + query))
             for query in queries if query.lstrip().startswith("SELECT")]
    # 精确时间使用 record_utc；不同 SQLite 版本可选同题索引过滤后排序。
    # 两种选择都限定当前题，不能退回扫描整个作答表。
    for plan in plans[:2]:
        assert any(index in plan for index in ("idx_attempts_problem_clock", "idx_attempts_lang_pid"))
        assert "SCAN a " not in plan and "SCAN attempts" not in plan
    assert "idx_attempts_clock" in plans[2]


def test_history_restore_compare_and_undo_preserve_progress(db):
    for i in range(12):
        db.record_attempt_and_status("python", PID, f"print({i})", i % 2 == 0, "", update_review=True)
    db.save_editor_draft("python", PID, "print('draft')")
    before = db.conn.execute("SELECT * FROM review_state").fetchall()
    at = _app()
    code_key = "code::" + PID
    original = at.session_state[code_key]
    at.toggle(key="history_show_" + PID).set_value(True).run()
    assert not at.exception
    assert len(at.selectbox(key=f"history_id_{PID}_全部_None").options) == 10
    at.button(key=f"history_older_{PID}").click().run()
    assert len(at.selectbox(key=f"history_id_{PID}_全部_3").options) == 2
    at.button(key=f"history_newer_{PID}").click().run()
    at.radio(key=f"history_filter_{PID}").set_value("仅通过").run()
    assert len(at.selectbox(key=f"history_id_{PID}_仅通过_None").options) == 6
    at.toggle(key=f"history_diff_{PID}").set_value(True).run()
    assert any("+print(10)" in block.value for block in at.code)
    at.button(key=f"history_restore_{PID}_11").click().run()
    assert not at.exception
    assert at.session_state[code_key] == "print(10)"
    at.button(key=f"history_undo_{PID}").click().run()
    assert at.session_state[code_key] == original
    assert at.session_state["editor_epoch::" + PID] == 2
    assert db.total_attempts() == 12
    assert db.get_editor_draft("python", PID)[0] == "print('draft')"
    assert db.conn.execute("SELECT * FROM review_state").fetchall() == before


def test_history_is_only_loaded_on_request_and_handles_read_failure(db, monkeypatch):
    calls = []

    def read_error(*args, **kwargs):
        calls.append(args[2])
        raise sqlite3.OperationalError("unavailable")

    monkeypatch.setattr(ProgressDAO, "problem_attempts", read_error)
    at = _app()
    assert not calls
    at.toggle(key="history_show_" + PID).set_value(True).run()
    assert not at.exception
    assert calls == [PID]
    assert not at.button(key="run_" + PID).disabled
    monkeypatch.setenv("PUBLIC_DEPLOY", "1")
    at.run()
    assert not any(t.key == "history_show_" + PID for t in at.toggle)
    assert calls == [PID]


def test_wrong_page_filters_and_excludes_user_answers_from_search(db):
    for i in range(26):
        db.record_attempt_and_status("sql", f"sql/retired/q{i:02d}", "hello", False, "hello")
    db.record_attempt_and_status("python", PID, "print(1)", False, "oops")
    at = _app("mistakes")
    assert len([b for b in at.button if b.key and b.key.startswith("redo_") and not b.key.startswith("redo_from")]) == 20
    at.button(key="wrong_next").click().run()
    assert "第 2 / 2 页" in " ".join(c.value for c in at.caption)
    at.text_input(key="wrong_search").set_value("HELLO 打印").run()
    assert not at.exception
    assert at.session_state["wrong_page"] == 0
    assert at.button(key="redo_" + PID)
    assert not any(b.key and b.key.startswith("redo_sql") for b in at.button)
    at.radio(key="wrong_lang").set_value("sql").run()
    assert not any(b.key == "redo_" + PID for b in at.button)
    at.text_input(key="wrong_search").set_value("HELLO").run()
    assert any("没有匹配" in c.value for c in at.caption)
    at.text_input(key="wrong_search").set_value("q25").run()
    assert at.button(key="redo_sql/retired/q25").disabled
    at.radio(key="wrong_lang").set_value("python").run()
    at.text_input(key="wrong_search").set_value("打印").run()
    at.button(key="redo_" + PID).click().run()
    at.toggle(key="history_show_" + PID).set_value(True).run()
    assert not at.exception
    assert at.button(key=f"history_restore_{PID}_27")
    assert db.total_attempts() == 27
    at.button(key="review_overview").click().run()
    assert not at.exception
    assert at.radio(key="wrong_lang").value == "python"
    assert at.text_input(key="wrong_search").value == "打印"
    assert at.button(key="redo_" + PID)


@pytest.fixture
def textarea_editor(monkeypatch):
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)


def test_redo_with_restored_passing_code_clears_wrong_queue(db, textarea_editor):
    correct = "print('Hello, World!')"
    prior = db.record_attempt_and_status("python", PID, correct, True, "", update_review=True)
    db.record_attempt_and_status("python", PID, "print(0)", False, "", update_review=True)
    at = _app("mistakes")
    at.button(key="redo_" + PID).click().run()
    at.toggle(key="history_show_" + PID).set_value(True).run()
    at.radio(key=f"history_filter_{PID}").set_value("仅通过").run()
    at.button(key=f"history_restore_{PID}_{prior}").click().run()
    # 恢复时重建编辑器。让 AppTest 清掉重绘前的旧控件再点击提交。
    at.run()
    assert not at.exception
    assert db.total_attempts() == 2 and db.get_status("python", PID) == "wrong"
    assert at.session_state["code::" + PID] == correct
    at.button(key="run_" + PID).click().run()
    assert not at.exception
    assert db.total_attempts() == 3 and db.get_status("python", PID) == "solved"
    at.button(key="back_to_review_queue").click().run()
    assert not at.exception
    assert not any(button.key == "redo_" + PID for button in at.button)


def test_wrong_filter_hides_retired_and_ungradable_tasks_and_respects_query_after_pass(db, textarea_editor):
    for lang, pid in [("python", PID), ("python", "python/01_hello_and_vars/02_a_plus_b"),
                      ("agent_dev", "agent_dev/05_modular_config/08_change_safely"), ("sql", "old")]:
        db.record_attempt_and_status(lang, pid, "sample", False, "")
    at = _app("mistakes")
    at.toggle(key="wrong_available").set_value(True).run()
    assert not at.exception
    assert any("找到 2 道错题" in c.value for c in at.caption)
    at.text_input(key="wrong_search").set_value("打印").run()
    at.button(key="redo_" + PID).click().run()
    assert not at.exception
    assert at.session_state["review_target"].query == "打印"
    at.text_area(key=f"editor_{PID}_0").set_value("print('Hello, World!')").run()
    at.button(key="run_" + PID).click().run()
    assert not at.exception
    assert any("当前筛选范围内" in c.value for c in at.caption)
    assert not any(b.key and b.key.startswith("next_review_wrong") for b in at.button)
    at.button(key="back_to_review_queue").click().run()
    assert not at.exception
    assert at.toggle(key="wrong_available").value is True
    assert at.text_input(key="wrong_search").value == "打印"
    assert any("没有匹配" in c.value for c in at.caption)


def test_weak_topic_opens_actual_miss_and_stays_in_topic_until_finished(db, textarea_editor):
    second = "python/01_hello_and_vars/02_a_plus_b"
    third = "python/01_hello_and_vars/03_greeting_var"
    other = "python/02_conditionals/01_odd_even"
    db.record_attempt_and_status("python", PID, "", True, "")
    for pid in [second, third, other]:
        db.record_attempt_and_status("python", pid, "sample", False, "")
    with db.conn:
        db.conn.execute("UPDATE problems_status SET last_attempt_ts='2000-01-01' WHERE problem_id=?", (third,))
    at = _app("mistakes")
    at.button(key="weak_python_01_hello_and_vars").click().run()
    assert not at.exception
    assert at.session_state["review_target"].problem_id == second
    at.text_area(key=f"editor_{second}_0").set_value("print(3 + 5)").run()
    at.button(key=f"run_{second}").click().run()
    assert not at.exception
    at.button(key="next_review_wrong_python_" + third).click().run()
    assert at.session_state["review_target"].topic == "01_hello_and_vars"
    at.text_area(key=f"editor_{third}_0").set_value("name='Python'\nprint('Hello, ' + name + '!')").run()
    at.button(key=f"run_{third}").click().run()
    assert not at.exception
    assert any("本专题目前可以重做" in c.value for c in at.caption)
    assert not any(b.key and b.key.startswith("next_review_wrong") for b in at.button)
    at.button(key="back_to_review_queue").click().run()
    assert not at.exception
    assert at.button(key="redo_" + other)
    assert db.get_status("python", other) == "wrong"


def test_public_wrong_page_never_requests_submission_text(db, monkeypatch):
    monkeypatch.setenv("RUNNER_SECURITY_MODE", "public")
    db.record_attempt_and_status("python", PID, "private code", False, "private feedback")

    def forbidden(*a):
        pytest.fail("不得读取私人提交")

    monkeypatch.setattr(ProgressDAO, "mistake_page", forbidden)
    monkeypatch.setattr(ProgressDAO, "list_mistakes", forbidden)
    at = _app("mistakes")
    assert not at.code and not any("上次代码" in e.label for e in at.expander)


def test_offline_open_only_topic_leads_to_lesson_without_new_grading(db):
    pid = "agent_dev/05_modular_config/08_change_safely"
    db.record_attempt_and_status("agent_dev", pid, "sample", False, "")
    app = _app("mistakes")
    start = app.button(key="weak_agent_dev_05_modular_config")
    assert start.label == "先学习 →"
    start.click().run()
    assert not app.exception
    assert next(e for e in app.expander if "知识点讲解" in e.label).proto.expanded
    assert app.button(key=f"run_{pid}").disabled
    app.button(key="review_overview").click().run()
    assert not app.exception
    assert db.total_attempts() == 1 and db.get_status("agent_dev", pid) == "wrong"
