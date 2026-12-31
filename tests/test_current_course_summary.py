"""旧存档依旧可查，课程进度、练习和成就只看现有题目。"""
from types import SimpleNamespace

import pytest

from core import achievements, report
from core.progress import ProgressDAO
from tests.test_app_flow import _app, PID


@pytest.fixture
def db():
    dao = ProgressDAO(":memory:")
    try:
        yield dao
    finally:
        dao.close()


def test_report_retains_lifetime_figures_without_counting_old_exercises_in_goals(db, monkeypatch):
    items = [{"lang": "python", "problem_id": pid, "topic_slug": topic}
             for pid, topic in (("a", "loops"), ("b", "io"), ("c", "classes"))]
    monkeypatch.setattr(report, "all_problems", lambda: items)
    assert report.generate_report(db)["weak_topics"] == []
    for pid in ("a", "old1", "old2", "old3"):
        db.record_attempt_and_status("python", pid, "", True, "", update_review=True)
    for pid in ("b", "old4"):
        db.record_attempt_and_status("python", pid, "", False, "", update_review=True)
    with db.conn:
        db.conn.execute("UPDATE review_state SET next_due_date='2000-01-01'")
    summary = report.generate_report(db)
    assert (summary["grand_solved"], summary["grand_wrong"], summary["due_reviews"]) == (4, 2, 4)
    assert (summary["course_solved"], summary["course_wrong"], summary["course_due_reviews"]) == (1, 1, 1)
    assert summary["lang_progress"]["python"]["pct"] == 33.3
    assert [name for name, score in summary["weak_topics"]] == ["python/io"]
    for render in (report.report_to_html, report.report_to_markdown):
        output = render(summary)
        assert "当前已通过 1 题，待改 1 题" in output and "清理 1 道错题" in output
        assert "清理 2 道错题" not in output
    assert report._course_note({"course_solved": 1}) == ""
    db.record_attempt_and_status("python", "b", "", True, "", update_review=True)
    later = report.generate_report(db)
    assert not later["weak_topics"]
    goals = report._build_goals(later)
    assert not any("清理" in g for g in goals)
    assert "完成 1 道到期复习题" in goals


def test_half_badge_requires_ceiling_of_current_count_and_existing_awards_are_kept(db, monkeypatch):
    problems = [SimpleNamespace(id=pid) for pid in ("a", "b", "c")]
    topic = SimpleNamespace(slug="test", problems=problems)
    monkeypatch.setattr("core.loader.load_language", lambda lang: [topic] if lang == "python" else [])
    monkeypatch.setattr("core.paths.load_all_paths", lambda: [])

    def badge():
        return next(b for b in achievements.get_all_with_state(db) if b["achievement"].id == "python_half")

    for pid in ("old1", "old2", "old3"):
        db.record_attempt_and_status("python", pid, "", True, "")
    assert "python_half" not in achievements.check_achievements(db)
    assert badge()["progress"] == 0
    db.record_attempt_and_status("python", "a", "", True, "")
    assert "python_half" not in achievements.check_achievements(db)
    assert badge()["progress"] == 0.5
    db.record_attempt_and_status("python", "b", "", True, "")
    assert "python_half" in achievements.check_achievements(db)
    problems.clear()
    assert badge()["state"] == "earned" and badge()["progress"] == 1.0


def test_due_keys_are_course_specific_and_merge_in_time_order_without_writes(db):
    many = [("python", f"p{i}") for i in range(805)]
    keys = many + [("sql", "p1"), ("sql", "future"), ("sql", "bad")]
    with db.conn:
        db.conn.executemany("INSERT INTO review_state (lang, problem_id, next_due_date) VALUES (?, ?, ?)", [
            ("python", "p1", "2000-01-02"), ("sql", "p1", "2000-01-01"), ("cpp", "p1", "1999-01-01"),
            ("python", "p802", "2000-01-01"), ("sql", "bad", "2000-02-30"), ("sql", "future", "9999-12-31"),
        ])
    before = db.conn.total_changes
    assert list(db.current_due_dates(iter(keys + keys)).items()) == [
        (("python", "p802"), "2000-01-01"), (("sql", "p1"), "2000-01-01"), (("python", "p1"), "2000-01-02"),
    ]
    assert db.current_due_dates([]) == {}
    assert db.conn.total_changes == before


def test_mistake_summary_never_reads_source_and_page_tolerates_resolved_rows(db):
    for lang in ("python", "sql", "cpp"):
        db.record_attempt_and_status(lang, "a", f"{lang} code", False, f"{lang} feedback")
    db.mark_status("python", "orphan", "wrong")
    statements = []
    db.conn.set_trace_callback(statements.append)
    index = db.mistake_index()
    assert all(set(row) == {"lang", "problem_id", "ts"} for row in index)
    assert all("code" not in sql and "feedback" not in sql for sql in statements)
    db.record_attempt_and_status("cpp", "a", "", True, "")
    statements.clear()
    # 两条 Python 记录可能同一时刻写入，也可能相隔一个时钟刻度。显式指定页面顺序。
    by_key = {(row["lang"], row["problem_id"]): row for row in index}
    selected = [by_key[key] for key in (("sql", "a"), ("python", "a"), ("cpp", "a"), ("python", "orphan"))]
    page = db.mistake_page(selected)
    assert len(statements) == 1 and " IN (VALUES " in statements[0]
    assert [(row["lang"], row["problem_id"]) for row in page] == [("sql", "a"), ("python", "a"), ("python", "orphan")]
    assert [row["code"] for row in page] == ["sql code", "python code", ""]
    assert [row["ai_feedback"] for row in page] == ["sql feedback", "python feedback", ""]
    assert db.mistake_page([]) == []
    with pytest.raises(ValueError, match="100"):
        db.mistake_page(index * 26)
    assert db.list_mistakes() == db.mistake_page(db.mistake_index())


def test_repeated_misses_filter_keeps_full_ranking_across_batches(db):
    keys = [("python", f"p{i}") for i in range(805)]
    for key in [keys[1], keys[401], keys[801], ("sql", "p1")]:
        for _ in range(3 if key == keys[801] else 2):
            db.record_attempt_and_status(*key, "", False, "")
    assert db.repeated_mistakes([]) == []
    ranked = db.repeated_mistakes(iter(keys + keys))
    assert ranked == [m for m in db.repeated_mistakes() if m["lang"] == "python"]
    assert [row["problem_id"] for row in ranked] == ["p801", "p401", "p1"]


def test_home_and_dashboard_show_current_counts_and_keep_archived_attempts(tmp_path, monkeypatch):
    from contextlib import closing
    from core.loader import load_language

    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    with closing(ProgressDAO(str(tmp_path / "flow.db"))) as dao:
        for pid in [PID, "retired/python/1", "retired/python/2", "retired/python/3"]:
            dao.record_attempt_and_status("python", pid, "", pid != "retired/python/3", "", update_review=True)
        with dao.conn:
            dao.conn.execute("UPDATE review_state SET next_due_date='2000-01-01'")

    app = _app(tmp_path, monkeypatch).run()
    assert not app.exception
    assert any("到期复习 1 道 · 错题 0 道" in block.value for block in app.markdown)
    assert any("另有 3 道旧题" in c.value for c in app.caption)
    app.session_state["route"] = "dashboard"
    app.run()
    assert not app.exception
    total = sum(len(topic.problems) for topic in load_language("python"))
    assert any(m.label == "通过" and m.value == f"1 / {total}" for m in app.metric)
    assert any("另有 3 道旧题" in c.value for c in app.caption)
    assert any("错题 0 · 累计提交 4 次" in c.value for c in app.caption)
