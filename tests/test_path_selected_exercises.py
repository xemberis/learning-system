from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from core.loader import find_problem, load_language
from core.paths import Milestone, _parse_path, load_path
from core.progress import ProgressDAO
from core.recommend import _detect_completed_milestones, _path_exercises
from ui.components import ReturnTarget
from ui.pages import path as path_page


def test_explicit_selection_matches_recommendation_and_progress(monkeypatch):
    topic = load_language("python")[0]
    first, unselected, third = [p.id for p in topic.problems[:3]]
    missing = f"python/{topic.slug}/does_not_exist"
    milestone = Milestone(
        "selected", "Selected", "", [], 1, problem_ids=[third, missing, first, third]
    )
    path = SimpleNamespace(id="sample", milestones=[milestone])
    monkeypatch.setattr("core.paths.load_all_paths", lambda: [path])
    items = [
        dict(lang="python", topic_slug=topic.slug, problem_id=p.id) for p in topic.problems
    ]
    expected = [("python", third), ("python", first)]
    assert _path_exercises(items)[("sample", "selected")] == expected
    rows = path_page._get_milestone_problems(milestone)
    assert [(p["lang"], p["problem_id"]) for p in rows] == expected
    assert path_page._missing_selected_ids(milestone, rows) == [missing]

    dao = ProgressDAO(":memory:")
    try:
        dao.mark_status("python", unselected, "solved")
        dao.mark_status("python", missing, "solved")
        dao.mark_status("python", third, "solved")
        assert path_page._path_overall_progress(path, dao) == (2, 1)
        dao.mark_status("python", first, "solved")
        assert _detect_completed_milestones(dao, items=items) == set()
    finally:
        dao.close()


def test_path_parser_rejects_unsafe_or_partial_ids():
    for pid in ["python/topic", "python/../sample", "python/topic/a:b", 1]:
        with pytest.raises(ValueError, match="完整题号"):
            _parse_path("sample", {"title": "Sample", "milestones": [
                {"title": "Selected", "problem_ids": [pid]},
            ]})


def test_resume_practice_keeps_the_path_order_and_return_destination(monkeypatch):
    topic = load_language("python")[0]
    first, unselected, third = [p.id for p in topic.problems[:3]]
    milestone = Milestone("step", "Selected", "", [], 1, problem_ids=[first, third])
    path = SimpleNamespace(id="sample", milestones=[milestone])
    monkeypatch.setattr(path_page, "load_path", lambda path_id: path)
    mock_st = SimpleNamespace(
        session_state=dict(selected_path_id="sample"),
        button=lambda label, **kwargs: True,
        caption=lambda text: None,
    )
    monkeypatch.setattr(path_page, "st", mock_st)
    calls = []
    monkeypatch.setattr(path_page, "navigate_to_problem", lambda *args, **opts: calls.append((args, opts)))
    dao = ProgressDAO(":memory:")
    try:
        dao.mark_status("python", first, "solved")
        assert path_page.render_selected_path_continuation(
            dao, ReturnTarget("path_detail", "python", first, "step")
        )
        assert calls == [(("python", topic.slug, third), {
            "return_to": "path_detail", "milestone_id": "step",
        })]
    finally:
        dao.close()


def test_trial_path_has_18_required_and_18_optional_existing_exercises():
    path = load_path("ai_product")
    rows = [row for m in path.milestones for row in path_page._get_milestone_problems(m)]
    expected = [pid for m in path.milestones for pid in m.problem_ids]
    assert [row["problem_id"] for row in rows] == expected
    assert len(set(expected)) == 18
    assert len(path.optional_problem_ids) == 18
    assert not set(expected) & set(path.optional_problem_ids)
    for pid in path.optional_problem_ids:
        assert find_problem(pid.split("/", 1)[0], pid)[1], pid


def test_trial_path_starts_first_exercise_and_can_return(monkeypatch, tmp_path):
    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "path.db"))
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    app = AppTest.from_file("app.py", default_timeout=15)
    app.session_state["route"] = "path_detail"
    app.session_state["selected_path_id"] = "ai_product"
    app.run()
    assert not app.exception
    assert not any("题目暂不可用" in str(w.value) for w in app.warning)
    labels = [e.label for e in app.expander]
    for index, text in enumerate(["API 与 JSON — 0/8", "验收重复提交 — 0/5", "设计评分量规 — 0/5"]):
        assert text in labels[index]
    app.button(key="milestone_next_ai_product_api_json_agent_dev_agent_dev/14_api_json/a01").click().run()
    assert not app.exception
    assert app.session_state["route"] == "language"
    app.button(key="back_path_detail").click().run()
    assert not app.exception
    assert app.session_state["route"] == "path_detail"
    assert app.session_state["selected_path_id"] == "ai_product"
