"""推荐应能直接进入上次课程与复习队列，使用本机独立进度库。"""
from contextlib import closing

from core.loader import load_language
from core.progress import ProgressDAO
from core.recommend import recommend
from tests.test_app_flow import _app, PID
from ui.pages.mistakes import next_review_problem


def test_home_continues_sql_after_first_success_even_with_an_older_archive(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    first, second = load_language("sql")[0].problems[:2]
    with closing(ProgressDAO(str(tmp_path / "flow.db"))) as dao:
        dao.record_attempt_and_status("sql", first.id, "SELECT * FROM students", True, "")
        dao.conn.execute(
            "INSERT INTO attempts(lang, problem_id, code, passed, ts) VALUES ('python', ?, '', 1, '2000-01-01')",
            (PID,),
        )
        dao.conn.commit()
        item = recommend(n=1, dao=dao)[0]
        assert (item["problem_id"], item["reason_code"]) == (second.id, "course_continue")
    app = _app(tmp_path, monkeypatch).run()
    assert not app.exception
    assert any("继续上次课程" in m.value and second.title in m.value for m in app.markdown)
    app.button(key="home_next_action").click().run()
    assert not app.exception
    assert app.session_state["selected_lang"] == "sql"
    assert "code::" + second.id in app.session_state


def test_retired_records_and_paused_open_questions_cannot_hide_due_review(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    questions = [q for topic in load_language("python") for q in topic.problems]
    opened = next(p for p in questions if p.judge_mode == "ai_open")
    harder = next(p for p in questions if p.judge_mode == "run" and p.difficulty > 1)
    with closing(ProgressDAO(str(tmp_path / "flow.db"))) as dao:
        dao.conn.executemany(
            "INSERT INTO review_state(lang,problem_id,next_due_date) VALUES ('python',?,?)",
            [(f"python/old/{i}", "2000-01-01") for i in range(1001)]
            + [(opened.id, "2001-01-01"), (harder.id, "2002-01-01"), (PID, "2003-01-01")],
        )
        dao.conn.commit()
        items = recommend(4, dao)
        assert [p["problem_id"] for p in items[:2]] == [harder.id, PID]
        assert items[0]["due_date"] == "2002-01-01"
        assert next_review_problem(dao, "due").problem_id == harder.id
        assert all(p["judge_mode"] != "ai_open" for p in items)
    app = _app(tmp_path, monkeypatch).run()
    assert not app.exception
    assert any("应复习日期 2002-01-01" in m.value for m in app.markdown)
    app.button(key="home_next_action").click().run()
    assert not app.exception
    assert app.session_state["review_target"].queue == "due"
    assert app.session_state["review_target"].problem_id == harder.id


def test_recommend_does_not_scan_answers_for_feedback_or_label_unseen_topics_weak(monkeypatch):
    monkeypatch.delenv("LS_AI_OFFLINE", raising=False)
    with closing(ProgressDAO(":memory:")) as dao:
        assert all(item["reason_code"] != "weak_topic" for item in recommend(12, dao))
        dao.mark_status("python", PID, "wrong")
        statements = []
        dao.conn.set_trace_callback(statements.append)
        assert recommend(1, dao)[0]["problem_id"] == PID
        assert not any("ai_feedback" in query.lower() for query in statements)


def test_pausing_only_this_session_keeps_the_open_exercise_in_the_course(monkeypatch):
    monkeypatch.delenv("LS_AI_OFFLINE", raising=False)
    opened = next(p for topic in load_language("agent_dev") for p in topic.problems if p.judge_mode == "ai_open")
    with closing(ProgressDAO(":memory:")) as dao:
        dao.mark_status("agent_dev", opened.id, "wrong")
        assert recommend(1, dao)[0]["problem_id"] == opened.id
        assert all(item["judge_mode"] != "ai_open" for item in recommend(12, dao, pause_ai=True))
        assert recommend(1, dao)[0]["problem_id"] == opened.id
