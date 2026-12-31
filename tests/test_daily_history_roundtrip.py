"""Small cross-midnight and restored-history checks through real dashboard routes."""
from collections import Counter
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone

import pytest

from api.routes.dashboard import confirm_import, export_data, get_dashboard, get_day_attempts, preview_import
from api.routes.practice import get_history_detail
from api.schemas import ImportPayloadRequest
from core.progress import ProgressDAO


CURRENT = ("python", "python/01_hello_and_vars/01_hello_world")
ARCHIVED = ("cpp", "cpp/synthetic/retired")
FEEDBACK = "synthetic-feedback"
UTC = timezone.utc


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_TEST_MODE", "1")
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "never-opened.sqlite3"))
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.delenv("RUNNER_SECURITY_MODE", raising=False)
    with closing(ProgressDAO(str(tmp_path / "source.sqlite3"))) as source, \
         closing(ProgressDAO(str(tmp_path / "dest.sqlite3"))) as dest:
        yield source, dest


def _save(db, problem, label, passed, stamp):
    return db.record_judgement(*problem, label, passed, FEEDBACK, update_review=True, difficulty=1,
                               dedup_minutes=0, rubric=None, submitted_at=stamp)[0]


def _day(db, day, page=1, passed=None):
    return get_day_attempts(day.isoformat(), passed=passed, page=page, page_size=20, dao=db)


def _dashboard(db):
    return get_dashboard(funnel_days=None, validity_days=14, pause_ai=True, dao=db)


def _transfer(source, dest):
    archive = ImportPayloadRequest(content=export_data(dao=source).body.decode("utf8"))
    assert preview_import(archive)["counts"]["attempts"] == source.total_attempts()
    first = confirm_import(archive, dao=dest)
    assert not first["duplicate"] and first["stats"]["attempts"] == source.total_attempts()
    assert confirm_import(archive, dao=dest)["duplicate"]


def test_local_midnight_utc_midnight_same_instant_paging_and_restored_history(isolated):
    source, dest = isolated
    day = date.today() - timedelta(days=2)
    midnight = datetime.combine(day, time.min).astimezone(UTC)
    next_midnight = datetime.combine(day + timedelta(days=1), time.min).astimezone(UTC)
    utc_midnight = datetime.combine(midnight.date(), time.min, UTC)
    boundary_rows = (
        ("just before local midnight", midnight - timedelta(seconds=1), ".999999999Z"),
        ("local midnight", midnight, "Z"),
        ("just before next local midnight", next_midnight - timedelta(seconds=1), ".999999999Z"),
        ("next local midnight", next_midnight, "Z"),
        ("just before UTC midnight", utc_midnight - timedelta(seconds=1), ".999999999Z"),
        ("UTC midnight", utc_midnight, "Z"),
    )
    expected = Counter()
    day_labels = set()
    for label, instant, suffix in boundary_rows:
        stamp = instant.strftime("%Y-%m-%dT%H:%M:%S") + suffix
        _save(source, CURRENT, label, True, stamp)
        local_day = instant.astimezone().date()
        expected[local_day.isoformat()] += 1
        if local_day == day:
            day_labels.add(label)
    same_instant = (midnight + timedelta(hours=10)).isoformat(timespec="microseconds")
    for i in range(23):
        label = f"same instant {i}"
        _save(source, ARCHIVED if i % 2 == 0 else CURRENT, label, i % 3 != 0, same_instant)
        expected[day.isoformat()] += 1
        day_labels.add(label)
    previous = _day(source, day, passed=False)
    assert sum(not row["available"] for row in previous["items"]) == 4

    _save(dest, CURRENT, "unrelated destination history", True, (midnight - timedelta(days=4)).isoformat())
    _transfer(source, dest)
    assert dest.total_attempts() == source.total_attempts() + 1
    for db in (source, dest):
        overview = _dashboard(db)
        heat = {row["date"]: row["attempts"] for row in overview["heatmap"]}
        trend = {row["date"]: row["attempts"] for row in overview["trend_14d"]}
        for key, expected_count in expected.items():
            assert heat[key] == trend[key] == expected_count
            local = date.fromisoformat(key)
            assert db.report_activity(key, key)["submissions"] == expected_count
            if local != day:
                assert len(_day(db, local)["items"]) == expected_count
        first, second = _day(db, day), _day(db, day, page=2)
        assert first["has_more"] and not second["has_more"]
        assert len(first["items"]) == 20 and len(second["items"]) == len(day_labels) - 20
        rows = first["items"] + second["items"]
        assert len({row["id"] for row in rows}) == len(day_labels)
        assert all("code" not in row and "feedback" not in row for row in rows)
        inspected = [get_history_detail(row["id"], row["lang"], row["problem_id"], dao=db) for row in rows]
        assert {d["code"] for d in inspected} == day_labels
        assert all(d["feedback"] == FEEDBACK for d in inspected)
        assert [d["code"] for d in inspected if d["code"].startswith("same instant")] == [
            f"same instant {i}" for i in range(22, -1, -1)
        ]
        filtered = _day(db, day, passed=False)["items"]
        assert filtered == [row for row in rows if not row["passed"]]
        assert all(row["available"] == (row["lang"] != "cpp") for row in rows)


def test_supported_legacy_timestamp_displays_the_correct_local_date_after_restore(isolated):
    source, dest = isolated
    local_day = date.today() - timedelta(days=1)
    first_utc = datetime.combine(local_day, time(0, 15)).astimezone(UTC)
    second_utc = datetime.combine(local_day, time(0, 16)).astimezone(UTC)
    minute_stamp = first_utc.strftime("%Y-%m-%dT%H:%MZ")
    lowercase_stamp = second_utc.strftime("%Y-%m-%dt%H:%M:%Sz")
    with source.conn:
        source.conn.executemany(
            "INSERT INTO attempts(lang,problem_id,code,passed,ai_feedback,ts) VALUES(?,?,?,?,?,?)",
            [
                (*CURRENT, "minute UTC", True, FEEDBACK, minute_stamp),
                (*ARCHIVED, "lowercase imported ISO", False, FEEDBACK, lowercase_stamp),
            ],
        )
    assert [r["ts"] for r in source.attempts_on_day(local_day.isoformat())] == [lowercase_stamp, minute_stamp]
    _transfer(source, dest)
    for db in (source, dest):
        rows = _day(db, local_day)["items"]
        assert [r["ts"] for r in rows] == [f"{local_day} 00:16", f"{local_day} 00:15"]
        overview = _dashboard(db)
        assert [r["ts"] for r in overview["recent"]] == [r["ts"] for r in rows]
