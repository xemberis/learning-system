"""Exercise the real backfill against disposable archives only."""
from datetime import datetime, timezone
import json

import pytest

from core.judge import _record_attempt_with_id
from core.progress import ProgressDAO
from scripts.backfill_events import _utc_to_local_date, backfill


@pytest.mark.parametrize("stamp", [
    "2026-01-01T00:10:00+14:00", "2025-12-30 22:10:00.999999999-1200",
    "2025-12-31T10:10:00Z", "2025-12-31 10:10", "2025-12-31t10:10:00z",
])
def test_instants(stamp):
    expected = datetime(2025, 12, 31, 10, 10, tzinfo=timezone.utc).astimezone().date()
    assert _utc_to_local_date(stamp) == str(expected)


@pytest.mark.parametrize("stamp", ["2026-01-01 00:30:00.bad", "2026-01-01 00:30:00.1+25:00",
                                    "2026-02-29", 123, "0001-01-01T00:00+12:00"])
def test_invalid_timestamp(stamp):
    assert _utc_to_local_date(stamp) is None


@pytest.mark.parametrize("payload,created", [
    ('{"attempt_id":"001"}', 1), ('{"attempt_id":true}', 2), ('{"attempt_id":1.0}', 2),
    ('{"attempt_id":[]}', 2), ('{"attempt_id":{}}', 2), ('[]', 1), ('null', 1), ('1', 1),
])
def test_distinguish_precise_and_legacy(tmp_path, payload, created):
    path = str(tmp_path / "a.db")
    d = ProgressDAO(path)
    with d.conn:
        d.conn.execute("INSERT INTO attempts(lang,problem_id,code,passed,ts) "
                       "VALUES('sql','p','demo',1,'2026-10-01 02:00:00')")
        d.conn.execute("INSERT INTO learning_events(event_type,lang,problem_id,payload_json,local_date) "
                       "VALUES('attempt_submitted','sql','p',?,?)",
                       (payload, _utc_to_local_date("2026-10-01 02:00:00")))
    d.close()
    assert backfill(db_path=path)["events_to_create"] == created
    assert backfill(apply=True, db_path=path)["created"] == created
    assert backfill(apply=True, db_path=path)["created"] == 0


def test_respect_live_judge_contract(tmp_path):
    path = str(tmp_path / "a.db")
    d = ProgressDAO(path)
    for day, minute, code, passed, grade in [
        (1, 0, "one", False, None), (1, 5, "one", False, None),
        (1, 10, "one", True, None), (1, 20, "two", True, None),
        (2, 0, "one", True, None), (2, 30, "essay", True, {"score": 80}),
    ]:
        assert _record_attempt_with_id("sql", "q", code, passed, "", d, grade=grade,
                                      submitted_at=f"2026-02-0{day} 06:{minute:02d}:00")[0]
    assert d.conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 6
    assert d.event_count() == 8
    # Remove one genuine result only. Dry run must not change other events.
    with d.conn:
        d.conn.execute("DELETE FROM learning_events WHERE event_type='problem_passed' "
                       "AND json_extract(payload_json,'$.attempt_id') = 4")
    assert backfill(db_path=path)["events_to_create"] == 1
    assert d.event_count() == 7
    assert backfill(apply=True, db_path=path)["created"] == 1
    assert backfill(apply=True, db_path=path)["created"] == 0
    assert d.event_count() == 8
    kind, payload = d.conn.execute("SELECT event_type,payload_json FROM learning_events "
                                   "ORDER BY id DESC LIMIT 1").fetchone()
    assert (kind, json.loads(payload)["attempt_id"]) == ("problem_passed", 4)
    d.close()


def test_offset_history_day_and_skip_count(tmp_path):
    path = str(tmp_path / "a.db")
    d = ProgressDAO(path)
    with d.conn:
        d.conn.executemany("INSERT INTO attempts(lang,problem_id,code,passed,ts) VALUES('a','x','x',1,?)",
                           [("2026-01-01T00:10:00+14:00",), ("bad",)])
    summary = backfill(apply=True, db_path=path)
    assert summary["created"] == 2
    assert summary["invalid_timestamps"] == 1
    day = str(datetime(2025, 12, 31, 10, 10, tzinfo=timezone.utc).astimezone().date())
    assert [r[0] for r in d.conn.execute("SELECT local_date FROM learning_events")] == [day, day]
    d.close()
