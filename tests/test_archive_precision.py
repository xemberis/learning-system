"""Archive chronology uses temporary SQLite databases only."""
from contextlib import closing
from datetime import datetime, timezone

import pytest

from core.data_portability import export_all, import_all, import_archive_once
from core.progress import ProgressDAO
from core.record_time import local_stamp, strictly_newer


@pytest.mark.parametrize("old,new", [
    ("2026-04-03 01:02:03.123100", "2026-04-03T09:02:03.123400+08:00"),
    ("2026-04-03 01:02:03.999999Z", "2026-04-03T01:02:04Z"),
    ("2024-02-29T00:00:00-03:30", "2024-02-29T03:30:00.000000001+00:00"),
    ("2028-02-29T05:45:00+0545", "2028-02-29T00:00:01"),
])
@pytest.mark.parametrize("reverse", [True, False])
def test_three_keyed_tables_preserve_newest_value(tmp_path, old, new, reverse):
    with closing(ProgressDAO(str(tmp_path / "test.db"))) as dao:
        payload = export_all(dao)
        for is_new in (reverse, not reverse):
            version = new if is_new else old
            payload["data"].update(
                problems_status=[dict(lang="py", problem_id="p", last_attempt_ts=version,
                                      status="solved" if is_new else "wrong")],
                review_state=[dict(lang="py", problem_id="p", updated_ts=version,
                                   interval_days=6 if is_new else 1, last_result="pass" if is_new else "fail")],
                meta=[dict(key="progress", value="later" if is_new else "earlier", updated_ts=version)],
            )
            import_all(dao, payload)
        assert dao.get_status("py", "p") == "solved"
        assert dao.conn.execute("SELECT interval_days, last_result FROM review_state").fetchall() == [(6,"pass")]
        assert dao.get_meta("progress") == "later"
        assert dao.get_meta_ts("progress") == new


def test_equal_or_invalid_times_cannot_overwrite_local_state(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "local.db"))) as dao:
        archive = export_all(dao)
        for stamp in ["2026-01-01T00:00:00.123Z", "2026-01-01 08:00:00.123000+08:00",
                      "2026-02-29", "now", "2026-01-02 00:00:00+01:60"]:
            archive["data"]["meta"] = [{"key": "k", "value": stamp, "updated_ts": stamp}]
            import_all(dao, archive)
        assert dao.get_meta("k") == "2026-01-01T00:00:00.123Z"
    assert not strictly_newer(None, None)
    assert strictly_newer("2026-01-01", "unreadable")


def test_two_saves_during_one_clock_tick_restore_the_latest(tmp_path, monkeypatch):
    freeze = datetime(2028,2,29,23,59,59,999999,tzinfo=timezone.utc)
    monkeypatch.setattr("core.record_time.local_stamp", lambda prev: local_stamp(prev, now=freeze))
    with closing(ProgressDAO(str(tmp_path / "one.db"))) as origin, closing(
            ProgressDAO(str(tmp_path / "two.db"))) as dest:
        for value in ("first", "second"):
            origin.set_meta("k", value)
            origin.update_review_state("py", "p", passed=value=="second")
            origin.mark_status("py", "p", "solved" if value=="second" else "wrong")
            snapshot = export_all(origin)["data"]
            assert import_archive_once(dest, snapshot) is not None
            assert import_archive_once(dest, snapshot) is None
        assert dest.get_meta("k") == "second"
        assert dest.get_meta_ts("k") == "2028-03-01 00:00:00.000000"
        assert dest.get_status("py", "p") == "solved"
        assert dest.conn.execute("SELECT last_result FROM review_state").fetchone() == ("pass",)
