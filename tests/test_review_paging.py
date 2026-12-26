"""到期复习按页查询，不让历史存档里已下架的题挡住后续可做的练习。"""
from contextlib import closing
import os

from core import loader
from core.progress import ProgressDAO
from tests.test_app_flow import PID, _app
from ui.pages import mistakes


def _seed(dao):
    dao.conn.executemany(
        "INSERT INTO review_state (lang, problem_id, next_due_date) VALUES ('python', ?, '2000-01-01')",
        [(f"python/removed/q{i:02d}",) for i in range(50)],
    )
    dao.conn.execute(
        "INSERT INTO review_state (lang, problem_id, next_due_date) VALUES ('python', ?, '2000-01-02')",
        (PID,),
    )
    dao.conn.commit()


def test_continuation_reaches_valid_card_after_full_page_of_missing_questions(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "review.db"))) as dao:
        _seed(dao)
        assert [r["problem_id"] for r in dao.get_due_reviews(offset=50)] == [PID]
        assert mistakes.next_review_problem(dao, "due").problem_id == PID
        assert mistakes.next_review_problem(dao, "mixed", scope="python").problem_id == PID
        assert mistakes.next_review_problem(dao, "due", ("python", PID)) is None


def test_review_pagination_opens_last_question_and_clamps_after_completion(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    with closing(ProgressDAO(str(tmp_path / "flow.db"))) as dao:
        _seed(dao)
    app = _app(tmp_path, monkeypatch).run()
    app.button(key="home_review").click().run()
    assert not app.exception
    assert app.button(key="review_previous_page").disabled
    app.button(key="review_next_page").click().run()
    assert not app.exception
    assert app.button(key="review_next_page").disabled
    assert not app.button(key=f"review_python_{PID}").disabled
    app.button(key="review_previous_page").click().run()
    app.button(key="review_next_page").click().run()
    with closing(ProgressDAO(str(tmp_path / "flow.db"))) as other:
        other.update_review_state("python", PID, True)
    app.run()
    assert not app.exception
    assert app.session_state["due_review_page"] == 0
    assert not any(button.key == "review_next_page" for button in app.button)


def test_direct_due_review_uses_current_keys_excluding_wrong_across_pages(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    with closing(ProgressDAO(str(tmp_path / "flow.db"))) as dao:
        _seed(dao)
        wrong_pid = "python/01_hello_and_vars/02_a_plus_b"
        dao.record_attempt_and_status("python", wrong_pid, "x", False, "", update_review=True)
        with dao.conn:
            dao.conn.execute("UPDATE review_state SET next_due_date='1999-01-01' WHERE problem_id=?", (wrong_pid,))
        assert len(dao.current_due_dates([("python", PID), ("python", wrong_pid)])) == 2
        issued = []
        dao.conn.set_trace_callback(issued.append)
        assert mistakes.next_review_problem(dao, "due").problem_id == PID
        assert not any(" OFFSET " in statement for statement in issued)
    app = _app(tmp_path, monkeypatch).run()
    app.button(key="home_review").click().run()
    assert not app.exception
    assert any("有 1 道可以开始复习" in item.value for item in app.caption)
    app.button(key="start_due_review").click().run()
    assert not app.exception
    assert app.session_state["review_target"].problem_id == PID


def test_actual_loader_recovers_replaced_removed_and_readded_content_within_ttl(tmp_path, monkeypatch):
    pid = "python/fixture/recovery"
    path = tmp_path / (pid + ".yaml")
    path.parent.mkdir(parents=True)
    path.write_text("title: Original\n", encoding="utf-8")
    monkeypatch.setattr(loader, "_DEFAULT_CONTENT", str(tmp_path))
    monkeypatch.setattr(loader, "_SIG_TTL_SEC", 3600.0)
    loader.invalidate_cache()
    mistakes._problem_lookup_cache.clear()
    try:
        assert mistakes._lookup_problem("python", pid)[1].title == "Original"
        original = path.stat()
        path.write_text("title: Much longer title\n", encoding="utf-8")
        os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
        assert mistakes._lookup_problem("python", pid)[1].title == "Much longer title"
        assert loader.find_problem("python", pid)[1].title == "Much longer title"
        path.unlink()
        assert mistakes._lookup_problem("python", pid) == (None, None)
        path.write_text("title: Back\n", encoding="utf-8")
        assert mistakes._lookup_problem("python", pid)[1].title == "Back"
    finally:
        loader.invalidate_cache()
        mistakes._problem_lookup_cache.clear()


def test_more_archived_solutions_than_current_course_does_not_break_home(tmp_path, monkeypatch):
    with closing(ProgressDAO(str(tmp_path / "flow.db"))) as dao:
        dao.conn.executemany(
            "INSERT INTO problems_status(lang, problem_id, status) VALUES('python', ?, 'solved')",
            [(f"python/old/p{i}",) for i in range(500)],
        )
        dao.conn.commit()
    app = _app(tmp_path, monkeypatch).run()
    assert not app.exception
    assert any("历史累计通过 500 道" in item.value for item in app.caption)


def test_bad_lesson_encoding_never_hides_the_topics_remaining_problems(tmp_path):
    path = tmp_path / "python" / "fixture"
    path.mkdir(parents=True)
    (path / "_lesson.md").write_bytes(b"\xff\xff")
    (path / "ok.yaml").write_text("title: Visible\n", encoding="utf-8")
    topics = loader.load_language("python", str(tmp_path))
    assert topics[0].problems[0].title == "Visible"
    assert loader.get_load_diagnostics()[0].error_type == "UnicodeDecodeError"
    assert not loader.load_language("python/fixture", str(tmp_path))


def test_review_cache_bounds_removed_legacy_items_and_keeps_hot_questions(monkeypatch):
    misses = []
    monkeypatch.setattr(mistakes, "_LOOKUP_LIMIT", 5)
    monkeypatch.setattr(mistakes, "find_problem", lambda lang, pid: misses.append(pid) or (None, None))
    mistakes._problem_lookup_cache.clear()
    try:
        for i in range(60):
            mistakes._lookup_problem("python", "hot")
            mistakes._lookup_problem("python", f"retired{i}")
        assert misses.count("hot") == 1
        assert len(mistakes._problem_lookup_cache) == len(mistakes._lookup_latest) == 5
    finally:
        mistakes._problem_lookup_cache.clear()
