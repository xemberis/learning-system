"""在当前题库上安排复习，旧题和暂停的开放题不占推荐名额。"""
from types import SimpleNamespace

import pytest

import core.recommend as planner
from core.progress import ProgressDAO


@pytest.fixture
def inventory(monkeypatch):
    items = [
        {"lang": "python", "topic_slug": "lesson", "problem_id": f"lesson/{i}",
         "title": str(i), "judge_mode": "ai_open" if i == 0 else "run", "difficulty": i + 1}
        for i in range(7)
    ]
    milestone = SimpleNamespace(id="m1", topics=["python/lesson"])
    path = SimpleNamespace(id="course", milestones=[milestone])
    monkeypatch.setattr(planner, "all_problems", lambda: items)
    monkeypatch.setattr("core.paths.load_all_paths", lambda: [path])
    monkeypatch.setattr(planner, "_CROSS_LINKS", [{
        "from_path": "course", "from_milestone": "m1",
        "suggest_topics": ["sql/other"], "reason": "合成课程",
    }])
    monkeypatch.delenv("LS_AI_OFFLINE", raising=False)
    db = ProgressDAO(":memory:")
    try:
        yield db, items
    finally:
        db.close()


def test_only_due_exercises_fill_requested_size_and_keep_order(inventory):
    db, items = inventory
    for index, item in enumerate(items):
        db.mark_status("python", item["problem_id"], "solved")
        db.conn.execute("INSERT INTO review_state(lang, problem_id, next_due_date) VALUES ('python', ?, ?)",
                        (item["problem_id"], f"2001-01-{7-index:02}"))
    db.conn.commit()
    pick = planner.recommend(5, db)
    assert [p["problem_id"] for p in pick] == [f"lesson/{i}" for i in range(6, 1, -1)]
    assert all(p["reason_code"] == "review_due" and "due_date" in p for p in pick)
    assert planner.recommend(0, db) == planner.recommend(-1, db) == []


def test_review_only_archive_does_not_mislabel_extra_due_rows_as_new(inventory):
    db, items = inventory
    db.conn.executemany("INSERT INTO review_state(lang, problem_id, next_due_date) VALUES ('python', ?, '2000-01-01')",
                        [(item["problem_id"],) for item in items])
    db.conn.commit()
    result = planner.recommend(20, db)
    assert len(result) == 7
    assert {p["reason_code"] for p in result} == {"review_due"}


def test_only_path_errors_keep_their_review_link_and_do_not_repeat(inventory):
    db, items = inventory
    for p in items:
        db.mark_status("python", p["problem_id"], "wrong")
    result = planner.recommend(6, db, pause_ai=True)
    assert len(result) == 6
    assert {p["problem_id"] for p in result} == {p["problem_id"] for p in items[1:]}
    assert all(p["reason_code"] == "path_blocking" for p in result)


def test_paused_open_question_does_not_hide_next_exercise_or_reduce_graduation_requirement(inventory):
    db, items = inventory
    items.append({"lang": "sql", "topic_slug": "other", "problem_id": "other/1",
                  "title": "SQL", "difficulty": 1, "judge_mode": "run"})
    pick = planner.recommend(1, db, pause_ai=True)[0]
    assert (pick["reason_code"], pick["problem_id"]) == ("path_next", "lesson/1")
    assert planner.recommend(1, db)[0]["problem_id"] == "lesson/0"
    for p in items[1:-1]:
        db.mark_status("python", p["problem_id"], "solved")
    assert planner.cross_recommend(3, db, pause_ai=True) == []
    db.mark_status("python", "lesson/0", "solved")
    assert planner.cross_recommend(3, db, pause_ai=True)[0]["problem_id"] == "other/1"


def test_old_statuses_are_not_loaded_or_changed(inventory, monkeypatch):
    db, _ = inventory
    db.conn.executemany("INSERT INTO problems_status(lang, problem_id, status) VALUES ('old', ?, 'wrong')",
                        [(str(i),) for i in range(2500)])
    db.conn.commit()
    before = db.conn.total_changes
    monkeypatch.setattr(db, "all_problems_status", lambda: pytest.fail("读取了全部历史题目"))
    assert planner.recommend(4, db)
    assert not planner.cross_recommend(4, db)
    assert db.conn.total_changes == before
