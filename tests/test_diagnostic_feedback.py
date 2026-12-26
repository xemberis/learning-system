"""诊断答案、推荐路径和跨页回顾，使用隔离进度与离线题库。"""
import json
from pathlib import Path
import sqlite3

import pytest
from streamlit.testing.v1 import AppTest

from core.diagnostic import (
    DIAGNOSTIC_QUESTIONS, RECOMMENDATIONS, diagnostic_review, evaluate_diagnostic,
    get_diagnostic_result, save_diagnostic_result,
)
from core.loader import load_language
from core.progress import ProgressDAO


@pytest.fixture
def db(monkeypatch, tmp_path):
    path = str(tmp_path / "diagnostic.db")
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


def sample():
    return evaluate_diagnostic({q["id"]: q["answer"] if i != 1 else 0
                                for i, q in enumerate(DIAGNOSTIC_QUESTIONS)})


def app(route="diagnostic"):
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=45)
    at.session_state["route"] = route
    at.run()
    assert not at.exception
    return at


def submit(at):
    for q in DIAGNOSTIC_QUESTIONS:
        at.radio(key="diag_" + q["id"]).set_value(sample()["choices"][q["id"]])
    next(button for button in at.button if button.label == "提交诊断").click().run()
    assert not at.exception


def test_review_preserves_wrong_answers_and_only_links_to_real_topics():
    result = sample()
    rows = diagnostic_review(result)
    assert result["total_correct"] == 5
    assert rows[0]["number"] == 2 and rows[0]["selected"] == "1 次" and rows[0]["expected"] == "3 次"
    assert all(row["correct"] for row in rows[1:])
    for row in rows:
        lang, slug, _ = row["question"]["topic"]
        topic = next(topic for topic in load_language(lang) if topic.slug == slug)
        assert topic.problems and topic.lesson_md
    assert not diagnostic_review({**result, "quiz_version": "old"})
    assert not diagnostic_review({**result, "total_correct": 3})
    assert not diagnostic_review({**result, "choices": {**result["choices"], "d2_loop": 99}})
    for bad in [True, 1.0, "1", {}, -1]:
        assert evaluate_diagnostic({"d1_python_read": bad})["total_correct"] == 0


@pytest.mark.parametrize("payload", [
    1, "hello", ["stale"], {"total_questions": 6}, {"total_correct": True, "total_questions": 6},
    {"total_questions": 6, "total_correct": 7, "recommendation_key": "all_good"},
    {"total_questions": 6, "total_correct": 3, "recommendation_key": []},
])
def test_incomplete_meta_does_not_crash_or_rewrite_legacy_record(db, payload):
    raw = json.dumps(payload)
    db.set_meta("diagnostic_result", raw)
    assert get_diagnostic_result(db) is None
    assert db.get_meta("diagnostic_result") == raw


def test_legacy_score_can_reopen_without_making_up_answers(db):
    source = {"total_correct": 5, "total_questions": 6,
              "recommendation": {"path": "agent_mastery", "milestone": "a2", "message": "old text"}}
    db.set_meta("diagnostic_result", json.dumps(source))
    saved = get_diagnostic_result(db)
    assert saved["recommendation"] == RECOMMENDATIONS["all_good"]
    assert not diagnostic_review(saved)
    at = app()
    assert any("5/6" in block.value for block in at.success)
    assert not any((button.key or "").startswith("study_diag_") for button in at.button)
    assert any("重新测试后" in block.value for block in at.caption)


def test_storage_error_rolls_back_pair_and_retries_without_reentering_choices(db):
    first = evaluate_diagnostic({})
    save_diagnostic_result(db, first)
    db.conn.execute("""
        CREATE TRIGGER block_recommendation BEFORE INSERT ON meta
        WHEN NEW.key='diagnostic_recommendation' BEGIN SELECT RAISE(ABORT, 'read only'); END
    """)
    with pytest.raises(sqlite3.IntegrityError):
        save_diagnostic_result(db, sample())
    assert get_diagnostic_result(db) == first
    assert db.get_meta("diagnostic_recommendation") == "zero_base"
    at = app()
    next(button for button in at.button if button.label == "重新测试").click().run()
    submit(at)
    assert any("保存诊断失败" in block.value for block in at.warning)
    assert at.radio(key="diag_d2_loop").value == 0
    assert get_diagnostic_result(db) == first
    db.conn.execute("DROP TRIGGER block_recommendation")
    next(button for button in at.button if button.label == "提交诊断").click().run()
    assert not at.exception
    assert get_diagnostic_result(db) == sample()
    assert db.get_meta("diagnostic_recommendation") == "all_good"


def test_home_and_paths_reopen_review_and_directly_enter_lesson(db):
    save_diagnostic_result(db, sample())
    at = app("home")
    assert at.button(key="home_diag_path")
    at.button(key="home_diag").click().run()
    assert not at.exception
    assert any("第 2 题 · 循环 · 答错" in e.label for e in at.expander)
    loop = next(t for t in load_language("python") if t.slug == "03_loops")
    pid = loop.problems[0].id
    at.session_state["ai_variants"] = {pid: {"id": "AI_VARIANT::old"}}
    at.session_state["code::" + pid] = "print('my notes')"
    at.button(key="study_diag_d2_loop").click().run()
    assert not at.exception
    assert at.session_state["route"] == "language"
    assert at.session_state["selected_lang"] == "python"
    assert any("03_loops" in (widget.key or "") for widget in at.text_area)
    assert any("知识点讲解" in e.label for e in at.expander)
    assert at.text_area(key=f"editor_{pid}_0").value == "print('my notes')"
    at.button(key="back_diagnostic").click().run()
    assert at.session_state["route"] == "diagnostic"
    assert at.button(key="study_diag_d2_loop")
    listed = app("paths")
    listed.button(key="path_diagnostic_review").click().run()
    assert not listed.exception
    assert listed.button(key="study_diag_d2_loop")
    assert db.total_attempts() == 0


def test_public_diagnostic_is_session_only(db, monkeypatch):
    previous = evaluate_diagnostic({})
    save_diagnostic_result(db, previous)
    monkeypatch.setenv("PUBLIC_DEPLOY", "1")
    first = app()
    submit(first)
    assert first.button(key="study_diag_d2_loop")
    assert get_diagnostic_result(db) == previous
    fresh = app()
    assert len(fresh.radio) == len(DIAGNOSTIC_QUESTIONS)
    assert all(radio.value is None for radio in fresh.radio)
    assert not any(button.key == "path_diagnostic_review" for button in app("paths").button)


def test_offline_milestone_can_read_lecture_return_to_stage_and_resume_grading(db, monkeypatch):
    at = app("paths")
    at.button(key="enter_path_agent_mastery").click().run()
    assert not at.exception
    read_key = "milestone_read_agent_mastery_a6"
    grade_prefix = "milestone_next_agent_mastery_a6_"
    assert not any((b.key or "").startswith(grade_prefix) for b in at.button)
    at.button(key=read_key).click().run()
    assert not at.exception
    assert any("开放题需要 AI 评分" in c.value for c in at.caption)
    assert at.button(key="back_home_agent_dev")
    at.button(key="back_path_detail").click().run()
    assert not at.exception
    assert at.session_state["route"] == "path_detail"
    assert at.session_state["selected_path_id"] == "agent_mastery"
    assert at.button(key=read_key)
    monkeypatch.delenv("LS_AI_OFFLINE")
    at.session_state["pause_ai"] = False
    at.run()
    assert not at.exception
    assert any((b.key or "").startswith(grade_prefix) for b in at.button)
    assert not any(b.key == read_key for b in at.button)
    assert db.total_attempts() == 0
