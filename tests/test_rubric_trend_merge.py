"""Open-question aggregates on local, disposable examples only."""
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from core.data_portability import export_all, import_archive_once
from core.progress import ProgressDAO
from core.rubric_dims import DIMENSION_CANON, canonical_dimension


def add(db, rows, age=0):
    instant = datetime.combine(date.today() - timedelta(days=age), time(12)).astimezone(timezone.utc)
    with db.conn:
        db.conn.executemany(
            "INSERT INTO rubric_scores(lang, problem_id, dimension_id, dimension, score, ts) "
            "VALUES ('sql','p',?,?,?,?)",
            [(*entry, instant.isoformat()) for entry in rows],
        )


@pytest.fixture
def db():
    with closing(ProgressDAO(":memory:")) as dao:
        yield dao


def test_registry_can_read_its_own_labels():
    for code, label, _ in DIMENSION_CANON:
        assert canonical_dimension(label) == (code, label)


def test_different_generations_count_each_score_once_without_averaging_means(db):
    with closing(ProgressDAO(":memory:")) as legacy:
        add(legacy, [(None, "清晰度", 0), (None, "清晰度", 40), (None, "表述清晰", 20)])
        archive = export_all(legacy)["data"]
    db.record_rubric_scores("sql", "p", None, [{"name": "结构清晰", "score": 100}])
    assert import_archive_once(db, archive)["rubric_scores"] == 3
    assert import_archive_once(db, archive) is None
    original = export_all(db)["data"]
    assert db.dimension_trends() == [{"label": "清晰度", "avg": 40, "count": 4}]
    assert db.dimension_averages() == {"清晰度": 40}
    assert export_all(db)["data"] == original


def test_no_overwrite_by_legacy_label_and_no_loss_of_custom_names(db):
    add(db, [("clarity", "表达", 90), (None, "清晰度", 30),
             ("other", "检索路径", 15), ("other", "背景交代", 95),
             (None, " 检索路径 ", 45), (None, "clarity", 60)])
    assert db.dimension_averages() == {"清晰度": 60, "检索路径": 30, "背景交代": 95}
    assert db.dimension_trends() == [
        {"label": "检索路径", "avg": 30, "count": 2},
        {"label": "清晰度", "avg": 60, "count": 3},
        {"label": "背景交代", "avg": 95, "count": 1},
    ]


def test_prior_style_mapping_of_exact_format_label_and_explicit_ids(db):
    add(db, [("style", "格式规范", 60), ("format", "排版", 100),
             ("style", "命名习惯", 70), ("clarity", "逻辑结构", 20)])
    db.record_rubric_scores("sql", "q", None, [{"name": "格式规范", "score": 80}])
    assert db.dimension_averages() == {"格式规范": 80, "代码风格": 70, "清晰度": 20}
    assert db.dimension_trends()[-1] == {"label": "格式规范", "avg": 80, "count": 3}


def test_invalid_imported_scores_cannot_count_as_zero_or_create_a_fake_strength(db):
    add(db, [(None, "正确性", x) for x in (0, 50.5, 100, -1, 102, "N/A", float("inf"))])
    add(db, [("other", " ", 0), (None, "", 100), ("safety", "安全", "unknown")])
    assert db.dimension_averages() == {"正确性": 50.2}
    assert db.dimension_trends() == [{"label": "正确性", "avg": pytest.approx(150.5/3), "count": 3}]
    assert len(export_all(db)["data"]["rubric_scores"]) == 10


def test_local_window_precedes_grouping_and_ties_have_stable_order(db):
    add(db, [(None, "结构", 50), ("style", "命名", 50)], age=29)
    add(db, [("clarity", "表达", 100)], age=30)
    add(db, [("style", "命名", 0)], age=-1)
    assert db.dimension_trends(days=0) == []
    assert db.dimension_trends(days=30) == [
        {"label": "代码风格", "avg": 50, "count": 1},
        {"label": "清晰度", "avg": 50, "count": 1},
    ]
    assert db.dimension_averages() == {"清晰度": 75, "代码风格": 25}


def test_dashboard_counts_ratings_not_distinct_exercises(db, monkeypatch):
    from ui.pages import dashboard
    from unittest.mock import Mock

    add(db, [("clarity", "表达", 50), ("clarity", "表述", 70)])
    ui = Mock()
    monkeypatch.setattr(dashboard, "st", ui)
    monkeypatch.setattr(dashboard, "section_title", lambda *_: None)
    dashboard._render_rubric_trends(db)
    assert ui.markdown.call_count == 1
    assert "60 分 (2 条评分)" in ui.markdown.call_args.args[0]


def test_dashboard_returns_only_one_row_per_display_name(tmp_path, monkeypatch):
    path = str(tmp_path / "demo.db")
    monkeypatch.setenv("LS_PROGRESS_DB", path)
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    with closing(ProgressDAO(path)) as db:
        add(db, [(None, "完整性", 20), ("completeness", "要素", 80), ("other", "摘录", 68)])
    with TestClient(create_app()) as client:
        response = client.get("/api/dashboard?pause_ai=true")
    assert response.status_code == 200
    assert response.json()["rubric_trends"] == [
        {"label": "完整性", "avg": 50, "count": 2},
        {"label": "摘录", "avg": 68, "count": 1},
    ]
