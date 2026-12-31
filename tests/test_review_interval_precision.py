"""数据只写内存或临时文件。验证实际判题、间隔、历史倍率和导入后的再次结算。"""

from contextlib import closing
from datetime import date
from decimal import localcontext

import pytest

from core.data_portability import FORMAT_NAME, export_all, import_all
from core.progress import ProgressDAO, submission_day
from core.review_interval import MAX_STREAK, advance_review


def _status(dao, key="p"):
    row = dao.conn.execute(
        "SELECT interval_days, ease, review_streak, next_due_date FROM review_state "
        "WHERE lang='python' AND problem_id=?", (key,),
    ).fetchone()
    return None if row is None else tuple(row)


def _archive(entries):
    return {"format": FORMAT_NAME, "version": 1, "data": {
        "attempts": [], "problems_status": [], "rubric_scores": [], "learning_events": [],
        "review_state": entries, "meta": [],
    }}


def _entry(key, days=5, rate=1.6, streak=3):
    return {
        "lang": "python", "problem_id": key, "interval_days": days, "ease": rate,
        "review_streak": streak, "next_due_date": "2026-08-06", "last_result": "pass",
        "updated_ts": "2026-08-01T00:00:00Z",
    }


def test_judgements_schedule_eight_full_days_even_across_a_restart(tmp_path):
    db = str(tmp_path / "steps.db")
    expected = [
        (1, 1.8, 0), (2, 1.7, 1), (3, 1.7, 2), (5, 1.6, 3), (8, 1.6, 4),
    ]
    for i, (passed, difficulty) in enumerate([(False, 3), (True, 4), (True, 3), (True, 4), (True, 3)]):
        with closing(ProgressDAO(db)) as dao:
            stamp = f"2024-02-25 12:0{i}:00"
            _, history_only = dao.record_judgement(
                "python", "p", str(i), passed, "", True, difficulty,
                dedup_minutes=0, rubric=None, submitted_at=stamp,
            )
            assert not history_only
            row = _status(dao)
            assert row[:3] == expected[i]
            assert (date.fromisoformat(row[3]) - submission_day(stamp)).days == expected[i][0]
            assert dao.attempt_count("python", "p") == i + 1


@pytest.mark.parametrize("raw,days,expected", [
    (1.5999999999999999, 5, (8, 1.6)),
    (1.5999999999999996, 10, (16, 1.6)),
    (1.6999999999999997, 10, (17, 1.7)),
    (1.7999999999999998, 5, (9, 1.8)),
    (1.59999, 5, (7, 1.59999)),
    (1.75, 5, (8, 1.75)),
    (1.6, 6, (9, 1.6)),
])
def test_old_artifacts_repaired_on_next_answer_without_rounding_other_rates(raw, days, expected):
    with closing(ProgressDAO(":memory:")) as dao:
        import_all(dao, _archive([_entry("p", days, raw), _entry("untouched", days, raw)]))
        before = _status(dao, "untouched")
        assert before[1] == raw
        with localcontext() as context:
            context.prec = 2
            dao.update_review_state("python", "p", True, 3)
        assert _status(dao)[:3] == (*expected, 4)
        assert _status(dao, "untouched") == before


def test_archive_rejects_fractional_or_unrepresentable_counts_and_keeps_good_rows(capsys):
    entries = [_entry("valid", 5., 1.75, 3.), _entry("zero", 0, 1.5, 0),
               _entry("bound", 30, 2, MAX_STREAK), _entry("too_many", streak=2**64),
               _entry("partial_day", days=2.5), _entry("partial_pass", streak=4.5),
               _entry("flag", days=True), _entry("bad_rate", rate=float("nan")),
               _entry("infinite", streak=float("inf")), _entry("string", streak="5")]
    with closing(ProgressDAO(":memory:")) as dao:
        summary = import_all(dao, _archive(entries))
        assert summary["review_state"] == 3 and summary["review_state_skipped"] == 7
        assert "跳过 7 行" in capsys.readouterr().out
        rows = export_all(dao)["data"]["review_state"]
        assert {r["problem_id"] for r in rows} == {"valid", "zero", "bound"}
        assert all(type(r["interval_days"]) is type(r["review_streak"]) is int for r in rows)
        dao.update_review_state("python", "bound", True, 5)
        assert _status(dao, "bound")[:3] == (30, 1.9, MAX_STREAK)
        dao.update_review_state("python", "bound", False, 5)
        assert _status(dao, "bound")[:3] == (1, 1.7, 0)


def test_invalid_newer_archive_row_cannot_clobber_existing_schedule():
    with closing(ProgressDAO(":memory:")) as dao:
        import_all(dao, _archive([_entry("p")]))
        before = _status(dao)
        import_all(dao, _archive([dict(_entry("p", streak=.5), updated_ts="2026-08-02T10:00:00Z")]))
        assert _status(dao) == before


def test_non_tenth_growth_uses_full_rate_before_adjusting_for_difficulty():
    assert advance_review(8, 1.875, 2, True, 4) == (15, 1.775, 3)
    assert advance_review(6, 1.6, 2, True, 3) == (9, 1.6, 3)
    assert advance_review(0, 1.75, 0, True, 2) == (1, 1.75, 1)


def test_preflight_reports_the_same_skips_as_real_import(tmp_path):
    from scripts.import_dry_run import inspect_payload, open_ro

    path = tmp_path / "import.db"
    entries = [
        _entry("ok", 5, 1.6, 4),
        {"lang": "python", "problem_id": "defaults", "updated_ts": "2026-08-01T00:00:00Z"},
        _entry("fraction", 2.5),
        _entry("partial", streak=1.5),
        _entry("excess", rate=3),
        dict(_entry("impossible"), next_due_date="2026-11-31"),
    ]
    archive = _archive(entries)
    with closing(ProgressDAO(str(path))) as dao:
        with closing(open_ro(path)) as ro:
            report = inspect_payload(archive, ro, {"python": {e["problem_id"] for e in entries}})
        projection = report["merge"]["review_state"]
        assert projection["insert_new"] == 2
        assert projection["skipped_by_import_all"] == 4
        assert any(r.get("invalid_review_numbers") == 3 for r in report["illegal"])
        assert any(r.get("invalid_due_date") == 1 for r in report["illegal"])
        assert dao.conn.execute("SELECT count(*) FROM review_state").fetchone()[0] == 0
        actual = import_all(dao, archive)
        assert actual["review_state_skipped"] == projection["skipped_by_import_all"]
        assert actual["review_state"] == projection["insert_new"]
        assert _status(dao, "defaults")[:3] == (3, 2., 0)
