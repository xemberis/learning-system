"""跨表 JSON 导入和导出只接触测试自建库。"""
import sqlite3
from contextlib import closing

import pytest

from core.data_portability import export_all, import_all
from core.progress import ProgressDAO


@pytest.fixture
def transfer(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "source.db"))) as src:
        src.record_attempt_and_status("python", "p", "print(1)", True, "ok", update_review=True,
                                      rubric={"dimensions": [{"name": "表达", "score": 80}]})
        src.emit_event("lesson_viewed", lang="python", topic_id="test")
        src.set_meta("progress", "new")
        # 目标库在源库之后创建。显式指定业务时间，避免跨秒时把 old 当作更新的值。
        with src.conn:
            src.conn.execute("UPDATE meta SET updated_ts='2024-03-01 10:00:01' WHERE key='progress'")
        src.save_editor_draft("python", "p", "local only")
        payload = export_all(src)
    with closing(ProgressDAO(str(tmp_path / "dest.db"))) as dest:
        dest.set_meta("progress", "old")
        with dest.conn:
            dest.conn.execute("UPDATE meta SET updated_ts='2024-03-01 10:00:00' WHERE key='progress'")
        dest.save_editor_draft("python", "p", "other draft")
        yield dest, payload


def test_final_row_failure_rolls_back_every_table_then_retry_once(transfer):
    dest, payload = transfer
    assert "editor_drafts" not in payload["data"]
    original = export_all(dest)["data"]
    assert not dest.summary_by_lang()
    payload["data"]["meta"].append({"key": "bad", "value": None})
    with pytest.raises(sqlite3.IntegrityError):
        import_all(dest, payload)
    assert not dest.conn.in_transaction
    assert export_all(dest)["data"] == original

    payload["data"]["meta"].pop()
    statements = []
    dest.conn.set_trace_callback(statements.append)
    try:
        stats = import_all(dest, payload)
    finally:
        dest.conn.set_trace_callback(None)
    assert stats == {table: 1 for table in payload["data"]}
    assert sum(sql.startswith("RELEASE ") for sql in statements) == 1
    assert not any(sql.startswith("COMMIT") for sql in statements)
    assert dest.total_attempts() == 1
    assert dest.summary_by_lang()["python"]["solved"] == 1
    assert dest.get_editor_draft("python", "p")[0] == "other draft"
    with closing(ProgressDAO(dest.db_path)) as check:
        assert export_all(check)["data"] == payload["data"]


def test_failed_and_successful_transfer_leave_callers_transaction_open(transfer):
    dest, payload = transfer
    dest.conn.execute("UPDATE meta SET value='uncommitted' WHERE key='progress'")
    payload["data"]["learning_events"][0]["event_type"] = None
    with pytest.raises(sqlite3.IntegrityError):
        import_all(dest, payload)
    assert dest.conn.in_transaction and dest.get_meta("progress") == "uncommitted"
    assert dest.total_attempts() == 0
    payload["data"]["learning_events"][0]["event_type"] = "lesson_viewed"
    import_all(dest, payload)
    assert export_all(dest)["data"]["attempts"] and dest.conn.in_transaction
    dest.conn.rollback()
    assert dest.total_attempts() == 0 and dest.get_meta("progress") == "old"


def test_export_keeps_consistent_snapshot_when_another_connection_writes(transfer):
    dest, _ = transfer
    writes = []
    with closing(ProgressDAO(dest.db_path)) as other:
        def between_queries(statement):
            if "FROM problems_status" in statement and not writes:
                writes.append(other.record_attempt_and_status("sql", "p2", "SELECT 1", True, "ok"))

        dest.conn.set_trace_callback(between_queries)
        try:
            before = export_all(dest)["data"]
        finally:
            dest.conn.set_trace_callback(None)
    assert len(writes) == 1
    assert not before["attempts"] and not before["problems_status"]
    after = export_all(dest)["data"]
    assert len(after["attempts"]) == len(after["problems_status"]) == 1


def test_legacy_string_version_is_still_importable(transfer):
    dest, payload = transfer
    payload["version"] = "1"
    assert import_all(dest, payload)["attempts"] == 1


@pytest.mark.parametrize("version", [None, True, -1, 0, 1.5, "wrong", []])
def test_invalid_version_reported_before_writing(transfer, version):
    dest, payload = transfer
    payload["version"] = version
    with pytest.raises(ValueError, match="版本"):
        import_all(dest, payload)
    assert not dest.conn.in_transaction and dest.total_attempts() == 0
