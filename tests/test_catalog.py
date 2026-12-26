"""从跨课程搜索或草稿进入原题。所有读写均用临时进度。"""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core.catalog import catalog_results
from core.loader import Problem, Topic, load_language
from core.progress import ProgressDAO

ROOT = Path(__file__).resolve().parents[1]
PID = "python/01_hello_and_vars/01_hello_world"


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = str(tmp_path / "catalog.db")
    monkeypatch.setenv("LS_PROGRESS_DB", path)
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.setenv("RUNNER_SECURITY_MODE", "local_only")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)
    dao = ProgressDAO(path)
    try:
        yield dao
    finally:
        dao.close()


def app(route="catalog"):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.session_state["route"] = route
    at.session_state["selected_lang"] = "python"
    at.run()
    assert not at.exception
    return at


def test_title_tag_statement_priority_and_open_questions():
    def problem(pid, title, statement="", tags=(), mode="run"):
        return Problem(pid, title, "t", 1, list(tags), statement, "保密提示",
                       judge_mode=mode, hints=["提示不显示"], expected_output="答案不显示")
    courses = {"sql": [Topic("t", "分组", "", [
        problem("a", "甲", "例" * 256 + "SUM(工资)"),
        problem("b", "乙", tags=["sum"]),
        problem("c", "SUM", mode="ai_open"),
    ])]}
    records = catalog_results(courses, {}, {}, query="ｓｕｍ")
    assert [r.pid for r in records] == ["c", "b", "a"]
    assert "SUM(工资)" in records[-1].excerpt and len(records[-1].excerpt) < 100
    assert [r.pid for r in catalog_results(courses, {}, {}, query="分组 sum", local_only=True)] == ["b", "a"]
    for secret in ("答案不显示", "保密提示", "提示不显示"):
        assert not catalog_results(courses, {}, {}, query=secret)
    assert [r.pid for r in catalog_results(courses, {("sql", "b"): "wrong"}, {}, state="wrong")] == ["b"]


def test_only_draft_view_recovers_retired_exercises_with_no_dynamic_path():
    drafts = {("sql", "older"): "2025-06-01", ("sql", "newer"): "2026-06-01",
              ("other", "outside"): "2026-08-01"}
    courses = {"sql": []}
    assert catalog_results(courses, {}, drafts) == []
    assert catalog_results(courses, {}, drafts, state="draft", local_only=True) == []
    rows = catalog_results(courses, {}, drafts, state="draft")
    assert [r.pid for r in rows] == ["newer", "older"]
    assert all(not item.available for item in rows)


def test_metadata_does_not_read_code_and_concurrent_draft_write_is_conditional(db):
    assert db.replace_editor_draft("python", PID, "first", None)
    assert not db.replace_editor_draft("python", PID, "other", None)
    assert db.replace_editor_draft("python", PID, "second", "first")
    assert not db.replace_editor_draft("python", PID, "other", "first")
    assert not db.delete_editor_draft("python", PID, "first")
    statements = []
    db.conn.set_trace_callback(statements.append)
    assert set(db.editor_draft_dates()) == {("python", PID)}
    assert not any("code" in sql for sql in statements)
    db.conn.set_trace_callback(None)
    assert db.get_editor_draft("python", PID)[0] == "second"
    assert db.total_attempts() == 0


def test_topic_statuses_are_batched_by_language_and_exclude_retired_exercises(db):
    with db.conn:
        db.conn.executemany("INSERT INTO problems_status(lang,problem_id,status) VALUES('python',?,'solved')",
                            [(str(i),) for i in range(1200)])
        db.conn.execute("INSERT INTO problems_status(lang,problem_id,status) VALUES('sql','1','wrong')")
    calls = []
    db.conn.set_trace_callback(calls.append)
    assert db.statuses_for("python", []) == {}
    assert not calls
    assert db.statuses_for("python", ["1", "1", "2", "missing"]) == {"1": "solved", "2": "solved"}
    assert len(calls) == 1
    assert len(db.statuses_for("python", (str(i) for i in range(801)))) == 801
    assert len(calls) == 4
    db.conn.set_trace_callback(None)


def test_even_one_retired_solution_does_not_mask_unfinished_course(db):
    db.mark_status("python", "python/old/removed", "solved")
    db.mark_status("python", PID, "solved")
    at = app("home")
    total = sum(len(topic.problems) for topic in load_language("python"))
    assert any(item.proto.text == f"进度 1/{total}" for item in at.get("progress"))
    assert any("历史累计通过 2 道" in item.value for item in at.caption)
    assert any("另有 1 道旧题" in item.value for item in at.caption)
    assert len(db.all_problems_status()) == 2


def test_search_page_and_draft_state_survive_return_to_results(db):
    target = load_language("python")[2].problems[-1]
    db.save_editor_draft("python", target.id, "print('saved')")
    at = app("home")
    at.button(key="home_catalog").click().run()
    at.button(key="catalog_next").click().run()
    assert at.session_state["_catalog_page"] == 1
    at.selectbox(key="catalog_lang").select("Python").run()
    assert at.session_state["_catalog_page"] == 0
    at.selectbox(key="catalog_state").select("本机草稿").run()
    at.text_input(key="catalog_query").set_value(target.id).run()
    assert not at.exception
    at.session_state["ai_variants"] = {target.id: {"id": "AI_VARIANT::old"}}
    at.session_state["code::" + target.id] = "print('unsaved')"
    at.button(key=f"catalog_open_{target.id}").click().run()
    assert not at.exception
    assert at.text_area(key=f"editor_{target.id}_0").value == "print('unsaved')"
    at.button(key=f"draft_restore_{target.id}").click().run()
    assert at.text_area(key=f"editor_{target.id}_1").value == "print('saved')"
    at.button(key=f"draft_undo_{target.id}").click().run()
    assert at.text_area(key=f"editor_{target.id}_2").value == "print('unsaved')"
    at.button(key="back_catalog").click().run()
    assert not at.exception
    assert at.text_input(key="catalog_query").value == target.id
    assert at.selectbox(key="catalog_state").value == "本机草稿"
    assert at.selectbox(key="catalog_lang").value == "Python"
    at.button(key="catalog_reset").click().run()
    assert at.text_input(key="catalog_query").value == ""
    assert at.selectbox(key="catalog_state").value == "全部题目"
    assert db.get_editor_draft("python", target.id)[0] == "print('saved')"
    assert db.total_attempts() == 0


def test_retired_draft_is_read_only_and_not_available_in_public(db, monkeypatch):
    db.save_editor_draft("gone", "missing", "draft_secret")
    at = app()
    at.selectbox(key="catalog_state").select("本机草稿").run()
    assert not any("draft_secret" in block.value for block in at.code)
    at.toggle(key="catalog_preview_gone_missing").set_value(True).run()
    assert any("draft_secret" in block.value for block in at.code)
    assert not any((button.key or "").startswith("catalog_open_") for button in at.button)
    monkeypatch.setenv("PUBLIC_DEPLOY", "1")
    monkeypatch.setattr(ProgressDAO, "editor_draft_dates", lambda *_: pytest.fail("公开模式读取了草稿"))
    public = app()
    assert "本机草稿" not in public.selectbox(key="catalog_state").options
    assert not any("draft_secret" in block.value for block in public.code)


@pytest.mark.parametrize("action", ["save", "restore", "delete"])
def test_old_tab_cannot_replace_deleted_saved_or_restored_content(db, action):
    db.save_editor_draft("python", PID, "first")
    at = app("language")
    at.text_area(key=f"editor_{PID}_0").set_value("in editor").run()
    db.save_editor_draft("python", PID, "new from another session")
    at.button(key=f"draft_{action}_{PID}").click().run()
    assert not at.exception
    assert any("草稿已变化" in w.value for w in at.warning)
    assert at.text_area(key=f"editor_{PID}_0").value == "in editor"
    assert db.get_editor_draft("python", PID)[0] == "new from another session"
    assert db.total_attempts() == 0
