"""路径卡片、续练和跨课程推荐只使用当前课程标识。"""
from types import SimpleNamespace

import pytest

from core import recommend as planner
from core.paths import load_path
from core.progress import ProgressDAO
from ui.pages import path as path_page


def _item(lang, topic, pid, mode="run"):
    return dict(lang=lang, topic_slug=topic, problem_id=pid, title=pid,
                difficulty=1, judge_mode=mode)


@pytest.fixture
def course(monkeypatch):
    items = [_item("python", "intro", "one"), _item("python", "later", "two"),
             _item("sql", "intro", "one"), _item("sql", "intro", "two")]
    stages = [SimpleNamespace(id="first", topics=["python/intro"]),
              SimpleNamespace(id="second", topics=["python/later"])]
    path = SimpleNamespace(id="study", milestones=stages)
    monkeypatch.setattr(planner, "all_problems", lambda: items)
    monkeypatch.setattr("core.paths.load_all_paths", lambda: [path])
    monkeypatch.setattr(planner, "_CROSS_LINKS", [dict(
        from_path="study", from_milestone="first", suggest_topics=["sql/intro"], reason="补充")])
    db = ProgressDAO(":memory:")
    try:
        yield db, items, path
    finally:
        db.close()


def test_path_total_deduplicates_repeated_topics_but_keeps_equal_ids_across_courses(course, monkeypatch):
    db, _, path = course
    db.mark_status("python", "one", "solved")
    rows = {"first": [dict(lang="python", problem_id="one")],
            "second": [dict(lang=lang, problem_id="one") for lang in ("python", "sql")]}
    monkeypatch.setattr(path_page, "_get_milestone_problems", lambda stage: rows[stage.id])
    assert path_page._path_overall_progress(path, db) == (2, 1)
    assert db.milestone_progress(rows["second"])["solved"] == 1


def test_retired_and_variant_attempts_do_not_displace_last_current_course(course):
    db, _, _ = course
    db.record_attempt_and_status("sql", "one", "", True, "")
    with db.conn:
        db.conn.executemany("INSERT INTO attempts(lang, problem_id, code, passed) VALUES ('old', ?, '', 0)",
                            [(str(i),) for i in range(1001)])
    db.record_attempt_and_status("sql", "deleted", "", False, "")
    db.record_attempt_and_status("python", "AI_VARIANT::x", "", True, "")
    before = db.conn.total_changes
    assert db.last_practiced() == ("sql", "deleted")
    pick = planner.recommend(1, db)[0]
    assert (pick["lang"], pick["problem_id"], pick["reason_code"]) == ("sql", "two", "course_continue")
    assert db.last_practiced(set()) is None
    assert db.conn.total_changes == before


def test_quick_stats_shared_exercises_count_once_in_the_whole_path():
    path = load_path("quick_stats")
    rows = [p for stage in path.milestones for p in path_page._get_milestone_problems(stage)]
    keys = [(p["lang"], p["problem_id"]) for p in rows]
    shared = next(key for key in keys if keys.count(key) > 1)
    db = ProgressDAO(":memory:")
    try:
        db.mark_status(*shared, "solved")
        assert path_page._path_overall_progress(path, db) == (len(set(keys)), 1)
    finally:
        db.close()


def test_paused_last_attempt_still_anchors_the_course_without_becoming_a_candidate(course):
    db, items, _ = course
    items[2]["judge_mode"] = "ai_open"
    db.record_attempt_and_status("sql", "one", "", False, "")
    pick = planner.recommend(1, db, pause_ai=True)[0]
    assert (pick["lang"], pick["problem_id"], pick["reason_code"]) == ("sql", "two", "course_continue")


def test_only_wrong_in_current_stage_blocks_path_and_progress_reclassifies_it(course):
    db, _, _ = course
    db.mark_status("python", "two", "wrong")
    db.mark_status("sql", "two", "wrong")

    def reasons():
        return {(p["lang"], p["problem_id"]): p["reason_code"] for p in planner.recommend(8, db)}

    first = reasons()
    assert first["python", "two"] == first["sql", "two"] == "wrong_retry"
    assert first["python", "one"] == "path_next"
    db.mark_status("python", "one", "solved")
    second = reasons()
    assert second["python", "two"] == "path_blocking"
    assert second["sql", "two"] == "wrong_retry"


def test_cross_course_supplement_skips_review_only_archive_and_keeps_its_own_status(course):
    db, _, _ = course
    db.mark_status("python", "one", "solved")
    db.conn.execute("INSERT INTO review_state(lang,problem_id,next_due_date) VALUES ('sql','one','2000-01-01')")
    db.conn.commit()
    assert [(p["lang"], p["problem_id"]) for p in planner.cross_recommend(3, db)] == [("sql", "two")]
    assert planner._detect_completed_milestones(db) == {("study", "first")}
