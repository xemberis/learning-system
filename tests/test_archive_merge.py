"""迁移两台设备的历史，文件、时钟和数据库都用合成样本。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import date, timedelta
import hashlib
import json
import sqlite3
from threading import Barrier

import pytest

from core.data_portability import export_all, import_all, import_archive_once, read_archive
from core.progress import ProgressDAO
from scripts.import_dry_run import inspect_payload
from tests.test_dashboard_import_feedback import _Upload, _wire


@pytest.fixture
def bundle(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "source.db"))) as source:
        aid = source.record_attempt_and_status(
            "python", "sample", "old solution", True, "old feedback", update_review=True,
            rubric={"dimensions": [{"name": "表达", "score": 89}]},
        )
        source.emit_event("problem_passed", lang="python", problem_id="sample", payload={
            "attempt_id": aid, "code_hash": hashlib.sha256(b"old solution").hexdigest()[:16],
        })
        pack = export_all(source)
    data = pack["data"]
    stamp = "2020-02-03T08:00:00+08:00"
    data["attempts"][0]["ts"] = stamp
    data["rubric_scores"][0]["ts"] = stamp
    data["problems_status"][0]["last_attempt_ts"] = stamp
    data["review_state"][0]["updated_ts"] = stamp
    return pack


@pytest.fixture
def dest(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "destination.db"))) as database:
        database.record_attempt_and_status("python", "sample", "local", False, "try again")
        database.record_attempt_and_status(
            "python", "sample", "newest code", False, "newest feedback", update_review=True,
            rubric={"dimensions": [{"name": "表达", "score": 56}]},
        )
        yield database


@pytest.mark.parametrize("legacy", [True, False])
def test_merge_links_scores_and_events_without_disturbing_latest_attempt(dest, bundle, legacy):
    data = bundle["data"]
    if legacy:
        del data["attempts"][0]["id"]
    else:
        data["attempts"][0]["id"] = 94
        data["rubric_scores"][0]["attempt_id"] = 94
        event = data["learning_events"][0]
        event["payload_json"] = json.dumps({**json.loads(event["payload_json"]), "attempt_id": 94})
    original = deepcopy(bundle)
    report = inspect_payload(bundle, dest.conn, {"python": {"sample"}})
    assert not report["references"]
    assert not import_all(dest, bundle).get("unlinked_attempts")
    assert bundle == original
    assert dest.total_attempts() == 3
    assert dest.get_status("python", "sample") == "wrong"
    assert dest.list_mistakes()[0]["code"] == "newest code"
    assert dest.repeated_mistakes() == [{"lang": "python", "problem_id": "sample", "misses": 2}]
    assert dest.recent_attempts(1)[0]["ai_feedback"] == "newest feedback"
    assert [item["attempt_id"] for item in dest.rubric_history("python", "sample")] == [2, 3]
    assert dest.conn.execute(
        "SELECT a.code FROM attempts a JOIN rubric_scores r ON a.id = r.attempt_id WHERE score = 89"
    ).fetchone() == ("old solution",)
    assert json.loads(dest.conn.execute("SELECT payload_json FROM learning_events").fetchone()[0])["attempt_id"] == 3


def test_mismatched_and_orphan_references_never_attach_to_local_code(dest, bundle):
    data = bundle["data"]
    data["rubric_scores"][0]["attempt_id"] = 2  # 本地恰有同号作答
    data["learning_events"][0]["payload_json"] = '{"attempt_id":1, "code_hash":"different"}'
    assert import_all(dest, bundle)["unlinked_attempts"] == 2
    assert dest.conn.execute("SELECT attempt_id FROM rubric_scores WHERE score = 89").fetchone() == (None,)
    assert dest.rubric_history("python", "sample")[-1]["attempt_id"] is None
    obj = json.loads(dest.conn.execute("SELECT payload_json FROM learning_events").fetchone()[0])
    assert obj == {"attempt_id": None, "code_hash": "different"}


def test_timestamp_comparison_understands_iso_timezone_and_sqlite_utc(dest, bundle):
    dest.conn.execute("UPDATE problems_status SET last_attempt_ts='2020-02-03 00:01:00'")
    dest.conn.execute("UPDATE review_state SET updated_ts='2020-02-03 00:01:00'")
    dest.set_meta("current_lesson", "local")
    bundle["data"]["meta"].append({"key": "current_lesson", "value": "old", "updated_ts": "2020-02-03 00:00:00"})
    import_all(dest, bundle)  # 源库为 08:00+08:00，同一天实际早一分钟
    assert dest.get_status("python", "sample") == "wrong"
    assert dest.conn.execute("SELECT updated_ts FROM review_state").fetchone() == ("2020-02-03 00:01:00",)
    assert dest.get_meta("current_lesson") == "local"


def test_page_import_dedup_survives_new_session_and_json_reformatting(dest, bundle, monkeypatch):
    _, first, errors = _wire(monkeypatch, dest)
    assert first(upload=_Upload(bundle), confirm=True)["reruns"] == 1
    assert not errors
    bundle["exported_at"] = "different export time"
    text = json.dumps(bundle, indent=4, sort_keys=True).encode("utf-8-sig")
    with closing(ProgressDAO(dest.db_path)) as reopened:
        fake, second, errors = _wire(monkeypatch, reopened)
        assert second(upload=_Upload(text), confirm=True)["reruns"] == 0
        assert any("已跳过重复导入" in str(call) for call in fake.calls)
        assert not errors
        assert reopened.total_attempts() == 3
        assert reopened.conn.execute("SELECT COUNT(*) FROM learning_events").fetchone() == (1,)


def test_receipt_and_records_share_the_same_transaction(dest, bundle):
    data = read_archive(json.dumps(bundle))
    dest.conn.execute("CREATE TRIGGER stop_transfer BEFORE INSERT ON rubric_scores "
                      "BEGIN SELECT RAISE(ABORT, 'stop'); END")
    with pytest.raises(sqlite3.IntegrityError):
        import_archive_once(dest, data)
    assert dest.conn.execute("SELECT COUNT(*) FROM import_receipts").fetchone() == (0,)
    assert dest.total_attempts() == 2
    dest.conn.execute("DROP TRIGGER stop_transfer")
    assert import_archive_once(dest, data)["attempts"] == 1
    assert import_archive_once(dest, data) is None


def test_concurrent_confirm_only_writes_once(dest, bundle):
    ready = Barrier(2)

    def confirm():
        with closing(ProgressDAO(dest.db_path)) as other:
            ready.wait(timeout=10)
            return import_archive_once(other, read_archive(json.dumps(bundle)))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: confirm(), range(2)))
    assert sum(value is not None for value in results) == 1
    assert dest.total_attempts() == 3


def test_invalid_legacy_due_dates_cannot_break_review_or_dashboard(dest, bundle):
    bundle["data"]["review_state"][0]["next_due_date"] = "2019-02-29"
    assert import_all(dest, bundle)["review_state_skipped"] == 1
    dest.conn.execute("UPDATE review_state SET next_due_date='2019-02-29'")
    assert dest.get_due_reviews() == []
    assert dest.get_due_reviews_total() == 0
    assert dest.due_review_ids() == set()
    assert dest.review_health_stats()["total_due"] == 0


def test_review_health_totals_are_not_limited_to_displayed_rows(dest):
    day = date.today()
    dest.conn.execute("UPDATE review_state SET next_due_date=?", (day.isoformat(),))
    dest.conn.executemany(
        "INSERT INTO review_state(lang, problem_id, next_due_date, last_result) VALUES ('sql', ?, ?, 'fail')",
        [(f"review-{index}", (day - timedelta(days=index % 9 + 1)).isoformat()) for index in range(5001)],
    )
    stats = dest.review_health_stats()
    assert stats["total_due"] == dest.get_due_reviews_total() == 5002
    assert stats["due_today"] == 1 and sum(stats["buckets"].values()) == 5001
    assert stats["wrong_due"] == 1 and dest.get_due_reviews_total(exclude_wrong=True) == 5001
    assert stats["high_risk_count"] == 5001
    assert len(stats["high_risk"]) == 10
    assert all(item["overdue_days"] == 9 for item in stats["high_risk"])
    assert dest.due_review_ids(1) == {(item["lang"], item["problem_id"]) for item in dest.get_due_reviews(1)}
