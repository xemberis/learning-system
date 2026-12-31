"""Only isolated temporary DBs and synthetic attempt metadata."""
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone

import pytest

from core.data_portability import export_all, import_all
from core.progress import ProgressDAO, submission_day
from core.record_time import utc_sort_key


@pytest.fixture
def dao(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "timeline.db"))) as db:
        yield db


def save(dao, stamp, good, pid="q", code=None):
    return dao.record_judgement(
        "python", pid, code or ("yes" if good else "no"), good, "test", True, 3,
        dedup_minutes=0, rubric=None, submitted_at=stamp,
    )


@pytest.mark.parametrize("latest", [True, False])
def test_same_millisecond_late_response_is_history_only(dao, latest):
    anchor = (datetime.now(timezone.utc)-timedelta(minutes=2)).replace(microsecond=123400)
    clock = anchor.astimezone(timezone(timedelta(hours=-3,minutes=-30))).isoformat()
    previous = (anchor-timedelta(microseconds=300)).isoformat()
    assert save(dao,clock,latest) == (1,False)
    assert save(dao,previous,not latest) == (2,True)
    assert dao.recent_submission("python","q","yes" if latest else "no",10)[0] == latest
    assert dao.get_status("python","q") == ("solved" if latest else "wrong")
    assert dao.conn.execute("SELECT interval_days,updated_ts FROM review_state").fetchone() == (
        6 if latest else 1, clock)
    assert [a["id"] for a in dao.problem_attempts("python","q")] == [1,2]
    assert [a["passed"] for a in dao.recent_attempts(2)] == [latest,not latest]
    assert dao.consecutive_failures("python","q") == int(not latest)
    with closing(ProgressDAO(":memory:")) as restored:
        import_all(restored,export_all(dao))
        assert restored.get_status("python","q") == dao.get_status("python","q")
        assert [a["ts"] for a in restored.problem_attempts("python","q")] == [clock, previous]


def test_day_boundary_includes_last_microsecond(dao):
    yesterday = date.today()-timedelta(days=1)
    end = datetime.combine(yesterday,time.max).astimezone(timezone.utc)
    for stamp in (end,end+timedelta(microseconds=1)):
        save(dao,stamp.isoformat(),True)
    prior, today = yesterday.isoformat(),date.today().isoformat()
    assert submission_day(end.isoformat()) == yesterday
    for days in (2,91,367):
        assert dao.attempts_by_day(days) == [
            dict(date=prior,attempts=1,passed=1),dict(date=today,attempts=1,passed=1)]
    assert dao.attempts_on_day(prior)[0]["id"] == 1
    assert dao.attempts_on_day(today)[0]["id"] == 2
    assert dao.report_activity(prior,prior)["first_passes"] == 1
    assert dao.report_activity(today,today)["first_passes"] == 0
    assert dao.daily_streak() == 2


def test_exact_retry_window_and_latest_unchanged(dao):
    submitted = (datetime.now(timezone.utc)-timedelta(minutes=30)).replace(microsecond=123100)
    last = submitted+timedelta(minutes=10)
    save(dao,last.isoformat(),True)
    assert dao.recent_submission("python","q","yes",10,submitted_at=submitted.isoformat()) == (1,"test")
    save(dao,(last+timedelta(microseconds=1)).isoformat(),True)
    assert dao.recent_submission("python","q","yes",10,submitted_at=submitted.isoformat()) is None


def test_paging_does_not_skip_equal_instants_or_legacy_offsets(dao):
    samples = [
        ("2025-01-01T00:00:00.012002Z", "later", 0),
        ("2025-01-01 00:00:00.012001", "earlier", 1),
        ("2025-01-01T05:30:00.012002000+05:30", "equal", 0),
        ("2025-01-01T08:00:00.012002001+0800", "last", 0),
        ("invalid", "old", 0),
    ]
    with dao.conn:
        dao.conn.executemany("INSERT INTO attempts(lang,problem_id,ts,code,passed) "
                             "VALUES('python','q',?,?,?)", samples)
        dao.conn.execute("INSERT INTO problems_status(lang,problem_id,status,last_attempt_ts) "
                         "VALUES('python','q','wrong',?)",(samples[3][0],))
    expected = [4,3,1,2,5]
    for limit in range(1,len(expected)+1):
        got = []
        for _ in range(7):
            rows = dao.problem_attempts("python","q",limit=limit,before=got[-1] if got else None)
            if not rows:
                break
            got.extend(r["id"] for r in rows)
        assert got == expected
        assert [r["ts"] for r in dao.recent_attempts(limit)] == [samples[i-1][0] for i in expected[:limit]]
    assert dao.consecutive_failures("python","q") == 3
    assert dao.repeated_mistakes()[0]["misses"] == 3
    assert dao.list_mistakes()[0]["code"] == "last"
    assert dao.recent_attempts(0) == []
    assert len(dao.recent_attempts(-1)) == len(expected)
    assert utc_sort_key(samples[0][0]) == utc_sort_key(samples[2][0])


def test_deep_latest_available_filters_ai_and_retired(dao):
    with dao.conn:
        dao.conn.execute("INSERT INTO attempts(lang,problem_id,ts,code,passed) "
                         "VALUES('r','old','2025-01-01 00:00:00.123456','',1)")
        dao.conn.executemany("INSERT INTO attempts(lang,problem_id,ts,code,passed) "
                             "VALUES('r',?,'2025-01-01 00:00:00.123457','',1)",
                             [(f"AI_VARIANT::{i}",) for i in range(34)])
    assert dao.last_practiced() == ("r","old")
    assert dao.last_practiced({("r","other")}) is None


def test_equal_time_local_submit_advances(dao):
    first = dao.submission_time()
    second = dao.submission_time()
    assert utc_sort_key(second) > utc_sort_key(first)


def test_invalid_dates_do_not_fill_a_day_or_hide_the_latest_submission(dao):
    records = [
        ("april31", "2026-04-31 12:00:00"),
        ("non_leap", "2030-02-29 08:00:00"),
        ("no_date", "bad"),
        ("valid", "2026-04-26 12:00:00Z"),
        ("offset", "2026-04-26 19:59:59+0800"),
    ]
    with dao.conn:
        dao.conn.executemany(
            "INSERT INTO attempts(lang,problem_id,ts,code,passed) VALUES ('r',?,?,'',1)",
            records,
        )
    assert dao.attempts_on_day("2026-05-01") == []
    assert dao.attempts_on_day("2026-05-02") == []
    assert dao.attempts_on_day("2030-03-01") == []
    assert dao.recent_attempts(1)[0]["problem_id"] == "valid"
    assert [r["problem_id"] for r in dao.recent_attempts(2)] == ["valid", "offset"]
    assert dao.last_practiced() == ("r", "valid")
    assert dao.last_practiced({("r", "non_leap")}) is None
    assert len(dao.recent_attempts(-1)) == len(records)
    assert dao.problem_attempts("r", "april31")[0]["ts"] == records[0][1]
