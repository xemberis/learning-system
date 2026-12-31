"""Regression checks for one-shot inputs to the wrong-answer list and review queue."""
from types import SimpleNamespace

import pytest

from api.routes import mistakes
from core.progress import ProgressDAO


@pytest.fixture
def review_history(tmp_path, monkeypatch):
    def load_language(lang):
        if lang != "python":
            return []
        problems = [
            SimpleNamespace(id=f"python/demo/{key}", title=title, judge_mode="exact")
            for key, title in [("one", "第一题"), ("two", "另一道测试题")]
        ]
        return [SimpleNamespace(slug="demo", title="示例专题", lesson_md="", problems=problems)]

    monkeypatch.setattr(mistakes, "load_language", load_language)
    dao = ProgressDAO(str(tmp_path / "synthetic.db"))
    try:
        for key in ("one", "two", "removed"):
            dao.record_attempt_and_status("python", f"python/demo/{key}", "sample", False, "")
        yield dao
    finally:
        dao.close()


def test_wrong_list_finds_title_and_excludes_removed_exercises(review_history):
    result = mistakes.get_mistakes(
        dao=review_history, query="示例 测试题", only_available=True, pause_ai=True,
        wrong_page=1, wrong_page_size=20, due_page=1, due_page_size=20,
    )
    assert result["counts"]["wrong_total"] == 3
    assert [row["title"] for row in result["wrong"]["items"]] == ["另一道测试题"]
    assert result["wrong"]["items"][0]["can_grade"]


def test_wrong_queue_skips_current_and_removed_exercises(review_history):
    item = mistakes.pick_next_review(
        review_history, "wrong", current=("python", "python/demo/one"),
        scope="python", topic_slug="demo", pause_ai=True,
    )
    assert item is not None
    assert (item["problem_id"], item["lane"]) == ("python/demo/two", "wrong")
