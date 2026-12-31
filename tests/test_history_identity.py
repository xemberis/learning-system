"""Migration identity checks use only synthetic, isolated databases."""
from contextlib import closing
from copy import deepcopy
import hashlib
import json
from decimal import Decimal

import pytest

from core.data_portability import export_all, import_archive_once
from core.progress import ProgressDAO
from scripts.import_dry_run import inspect_payload


STAMP = "2028-03-01T00:00:00.123456789Z"
FIELDS = [("attempts", "ts"), ("rubric_scores", "ts"), ("learning_events", "created_at")]


@pytest.fixture
def store():
    with closing(ProgressDAO(":memory:")) as db:
        db.record_attempt_and_status("sql", "p", "sample", False, "test",
                                     rubric={"dimensions": [{"name": "test", "score": 1}]})
        db.emit_event("attempt_telemetry", lang="sql", problem_id="p",
                      payload={"attempt_id": 1, "values": [True, {"flag": False, "number": 1}]})
        with db.conn:
            for name, field in FIELDS:
                db.conn.execute(f"UPDATE {name} SET {field}=?", (STAMP,))
        yield db


def check_conflict(db, incoming, table):
    before = export_all(db)["data"]
    # A good new answer precedes the conflict. A failed merge must undo both it and the receipt.
    row = dict(before["attempts"][0], transfer_id="a" * 32, id=100, code="additional")
    incoming["data"]["attempts"].insert(0, row)
    preview = inspect_payload(incoming, db.conn, {"sql": {"p"}})
    with pytest.raises(ValueError, match="冲突"):
        import_archive_once(db, incoming["data"])
    assert preview["merge"][table]["conflict_value_differs"] == 1
    assert export_all(db)["data"] == before
    assert db.conn.execute("SELECT count(*) FROM import_receipts").fetchone() == (0,)
    corrected = deepcopy(before)
    corrected["attempts"].insert(0, row)
    assert import_archive_once(db, corrected)["attempts"] == 1
    assert import_archive_once(db, corrected) is None


@pytest.mark.parametrize("table,field", FIELDS)
@pytest.mark.parametrize("value", [
    "2028-02-29T20:30:00.123456788-0330",
    "2028-03-01T00:00:00.1234567891+0000",
    "2028-03-01T01:00:00.123456789+00:60",
])
def test_distinct_or_invalid_instant_does_not_merge(store, table, field, value):
    incoming = export_all(store)
    incoming["data"][table][0][field] = value
    check_conflict(store, incoming, table)


@pytest.mark.parametrize("value", [
    "2028-02-29T20:30:00.1234567890-03:30",
    "2028-03-01t00:00:00.123456789z",
    "2028-03-01 05:45:00.123456789000+0545",
])
def test_equal_instants_and_equal_numbers_remain_idempotent(store, value):
    archive = export_all(store)
    for name, field in FIELDS:
        archive["data"][name][0][field] = value
    archive["data"]["learning_events"][0]["payload_json"] = (
        '{"values":[true,{"number":1.0e0,"flag":false}], "attempt_id":1}')
    preview = inspect_payload(archive, store.conn, {"sql": {"p"}})
    assert all(preview["merge"][table]["already_present"] == 1 for table, _ in FIELDS)
    result = import_archive_once(store, archive["data"])
    assert all(result[table] == 0 for table, _ in FIELDS)
    assert import_archive_once(store, archive["data"]) is None


@pytest.mark.parametrize("values", [
    '[1,{"flag":false,"number":1}]',
    '[true,{"flag":0,"number":1}]',
    '[true,{"flag":false,"number":true}]',
    '[true,{"flag":false,"number":1.00000000000000001}]',
])
def test_event_values_cannot_change_under_same_identity(store, values):
    archive = export_all(store)
    archive["data"]["learning_events"][0]["payload_json"] = '{"attempt_id":1,"values":' + values + '}'
    check_conflict(store, archive, "learning_events")


def test_orphan_repair_only_changes_parent_id(store):
    archive = export_all(store)
    with store.conn:
        store.conn.execute("UPDATE learning_events SET payload_json=?",
                           ('{"attempt_id":null,"values":[true,{"flag":0,"number":1}]}',))
    check_conflict(store, archive, "learning_events")


@pytest.mark.parametrize("bad_ref", ["1.5", "18446744073709551616", "{}", "true"])
def test_malformed_existing_reference_is_not_a_deleted_parent(store, bad_ref):
    archive = export_all(store)
    current = archive["data"]["learning_events"][0]["payload_json"]
    changed = current.replace('"attempt_id": 1', '"attempt_id": ' + bad_ref)
    assert current != changed
    with store.conn:
        store.conn.execute("UPDATE learning_events SET payload_json=?", (changed,))
    check_conflict(store, archive, "learning_events")


def test_parent_remap_preserves_decimal_evidence_and_nested_fields(store):
    archive = export_all(store)["data"]
    event = archive["learning_events"][0]
    event["payload_json"] = (
        '{"attempt_id":1,"a":[1.00000000000000001,{"attempt_id":1,"flag":true,"name":"小组"}]}')
    with closing(ProgressDAO(":memory:")) as dest:
        dest.record_attempt_and_status("sql", "other", "other", False, "")
        import_archive_once(dest, archive)
        saved = export_all(dest)["data"]["learning_events"][0]
        expected = json.loads(event["payload_json"], parse_float=Decimal)
        expected["attempt_id"] = 2
        assert json.loads(saved["payload_json"], parse_float=Decimal) == expected
        event["payload_json"] = event["payload_json"].replace("1.00000000000000001", "1.0")
        with pytest.raises(ValueError, match="冲突"):
            import_archive_once(dest, archive)


@pytest.mark.parametrize("column, table, serialized, conflicting", [
    ("passed", "attempts", "0", "1"),
    ("score", "rubric_scores", "1.00", "1.00000000000000001"),
])
def test_overlapping_archives_match_compatible_values_stored_with_sqlite_affinity(
        store, column, table, serialized, conflicting):
    early = export_all(store)
    early["data"][table][0][column] = serialized
    with closing(ProgressDAO(":memory:")) as dest:
        dest.record_attempt_and_status("sql", "p", "independent", False, "")
        import_archive_once(dest, early["data"])
        store.record_attempt_and_status("sql", "p", "later", True, "")
        later = export_all(store)
        later["data"][table][0][column] = serialized
        preview = inspect_payload(later, dest.conn, {"sql": {"p"}})
        assert preview["merge"][table]["already_present"] == 1
        stats = import_archive_once(dest, later["data"])
        assert stats["attempts"] == 1 and stats["rubric_scores"] == stats["learning_events"] == 0
        assert import_archive_once(dest, later["data"]) is None
        assert dest.total_attempts() == 3
        aid = dest.conn.execute("SELECT id FROM attempts WHERE code='sample'").fetchone()[0]
        assert dest.conn.execute("SELECT attempt_id FROM rubric_scores").fetchone() == (aid,)
        event = dest.conn.execute("SELECT payload_json FROM learning_events").fetchone()[0]
        assert json.loads(event)["attempt_id"] == aid
        later["data"][table][0][column] = conflicting
        with pytest.raises(ValueError, match="冲突"):
            import_archive_once(dest, later["data"])
        assert dest.total_attempts() == 3
        assert dest.conn.execute("SELECT count(*) FROM import_receipts").fetchone() == (2,)


@pytest.mark.parametrize("different", [False, True])
def test_legacy_score_requires_same_exact_instant(store, different):
    archive = export_all(store)["data"]
    del archive["attempts"][0]["id"]
    for table, _ in FIELDS:
        del archive[table][0]["transfer_id"]
    if different:
        archive["rubric_scores"][0]["ts"] = "2028-03-01T00:00:00.123456788Z"
    archive["learning_events"][0]["payload_json"] = json.dumps(
        {"attempt_id": 1, "code_hash": hashlib.sha256(b"sample").hexdigest()[:16]})
    with closing(ProgressDAO(":memory:")) as other:
        result = import_archive_once(other, archive)
        assert result.get("unlinked_attempts", 0) == int(different)
        expected = None if different else 1
        assert other.conn.execute("SELECT attempt_id, score FROM rubric_scores").fetchone() == (expected, 1)
