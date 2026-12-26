"""重叠快照、并库再迁移和同毫秒历史只用临时合成库。"""
from contextlib import closing
import json
import hashlib
import sqlite3

import pytest

from core.data_portability import export_all, import_archive_once, import_all
from core.progress import ProgressDAO
from core.transfer_links import HISTORY_TABLES
from scripts.import_dry_run import inspect_payload, self_export_payload


def submit(db):
    aid = db.record_attempt_and_status(
        "sql", "same", "answer", False, "review",
        rubric={"dimensions": [{"name": "表达", "score": 80}]},
        update_review=True,
    )
    db.emit_event("attempt_submitted", lang="sql", problem_id="same", payload={"attempt_id": aid})
    with db.conn:
        for table, field in [("attempts", "ts"), ("rubric_scores", "ts"),
                             ("learning_events", "created_at"), ("problems_status", "last_attempt_ts"),
                             ("review_state", "updated_ts")]:
            db.conn.execute(f"UPDATE {table} SET {field}='2025-10-10 00:00:00.111'")


def check_history(db, count):
    data = export_all(db)["data"]
    ids = [a["id"] for a in data["attempts"]]
    assert len(ids) == count
    assert [r["attempt_id"] for r in data["rubric_scores"]] == ids
    assert [json.loads(r["payload_json"])["attempt_id"] for r in data["learning_events"]] == ids
    assert [r["id"] for r in db.problem_attempts("sql", "same")] == ids[::-1]


def test_overlapping_snapshots_same_millisecond_and_new_references(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "a.db"))) as a, closing(ProgressDAO(str(tmp_path / "b.db"))) as b:
        submit(a)
        submit(b)
        early = export_all(a)["data"]
        import_archive_once(b, early)
        check_history(b, 2)
        submit(a)
        later = export_all(a)["data"]
        preview = inspect_payload(export_all(a), b.conn, {"sql": {"same"}})
        assert not preview["fields"] and not preview["errors"]
        assert all(r["inner_duplicate_keys"] == 0 and r["already_in_db_rows"] == 1
                   for r in preview["duplicates"] if r["table"] in HISTORY_TABLES)
        stats = import_archive_once(b, later)
        assert stats["attempts"] == stats["rubric_scores"] == stats["learning_events"] == 1
        check_history(b, 3)
        a.record_rubric_scores("sql", "same", 1, [{"name": "额外", "score": 71}])
        stats = import_archive_once(b, export_all(a)["data"])
        assert stats["attempts"] == 0 and stats["rubric_scores"] == 1
        assert b.conn.execute("SELECT attempt_id FROM rubric_scores WHERE score=71").fetchone() == (2,)


def test_roundtrip_to_source_and_third_database(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "a.db"))) as a, closing(ProgressDAO(str(tmp_path / "b.db"))) as b:
        submit(a)
        submit(b)
        first = export_all(a)
        import_all(b, first)
        merged = export_all(b)["data"]
        import_archive_once(a, merged)
        check_history(a, 2)
    with closing(ProgressDAO(str(tmp_path / "c.db"))) as c:
        import_archive_once(c, merged)
        import_archive_once(c, first["data"])
        check_history(c, 2)


def test_conflicting_identity_never_links_to_unrelated_answer(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "a.db"))) as a, closing(ProgressDAO(str(tmp_path / "b.db"))) as b:
        submit(a)
        data = export_all(a)["data"]
        import_archive_once(b, data)
        submit(a)
        changed = export_all(a)["data"]
        changed["attempts"][0]["code"] = "different"
        with pytest.raises(ValueError, match="冲突"):
            import_archive_once(b, changed)
        check_history(b, 1)
        assert b.conn.execute("SELECT count(*) FROM import_receipts").fetchone() == (1,)
        import_archive_once(b, export_all(a)["data"])
        check_history(b, 2)


def test_upgrade_legacy_history_and_keep_old_writer_compatible(tmp_path):
    path = str(tmp_path / "legacy.db")
    with closing(ProgressDAO(path)) as db:
        submit(db)
        original = db.conn.execute("SELECT * FROM attempts").fetchall()
        # 只移除本次升级增加的独立表和触发器，模拟升级前的原始库结构。
        for kind in HISTORY_TABLES:
            for action in ("insert", "delete"):
                db.conn.execute(f"DROP TRIGGER transfer_{action}_{kind}")
        db.conn.execute("DROP TABLE transfer_ids")
    with closing(ProgressDAO(path)) as db:
        assert db.conn.execute("SELECT * FROM attempts").fetchall() == original
        first = export_all(db)["data"]
        assert all(first[k][0]["transfer_id"] for k in HISTORY_TABLES)
    # 旧版程序原样按原列写入。升级后的库仍可用原 SQL 读取，也能识别刚写入的记录。
    with closing(sqlite3.connect(path)) as old:
        with old:
            old.execute("INSERT INTO attempts VALUES (2,'sql','same','x',1,'ok','2025-10-11')")
    with closing(ProgressDAO(path)) as db:
        current = export_all(db)["data"]
        assert current["attempts"][0] == first["attempts"][0]
        assert current["attempts"][1]["transfer_id"] != first["attempts"][0]["transfer_id"]
        assert import_archive_once(db, first)["attempts"] == 0
        assert db.total_attempts() == 2


def test_equivalent_timestamps_and_equal_meta_keep_local(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "legacy.db"))) as db:
        submit(db)
        with db.conn:
            db.conn.execute("INSERT INTO meta VALUES ('cursor', 'local', '2025-10-10 00:00:00.111')")
        data = export_all(db)["data"]
        data["meta"][0].update(value="different", updated_ts="2025-10-10T08:00:00.111+08:00")
        data["attempts"][0]["ts"] = "2025-10-10T08:00:00.111+08:00"
        import_archive_once(db, data)
        check_history(db, 1)
        assert db.get_meta("cursor") == "local"
        # 老档无标识和原作答编号，按等价 UTC 时刻核对旧序号。
        for table in HISTORY_TABLES:
            del data[table][0]["transfer_id"]
        del data["attempts"][0]["id"]
        data["learning_events"][0]["payload_json"] = json.dumps({
            "attempt_id": 1, "code_hash": hashlib.sha256(b"answer").hexdigest()[:16],
        })
        assert not import_archive_once(db, data).get("unlinked_attempts")
        check_history(db, 2)


def test_rubric_limit_counts_submissions_not_dimensions(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "rubric.db"))) as db:
        submit(db)
        db.record_rubric_scores("sql", "same", 1, [{"name": str(i), "score": 77} for i in range(23)])
        assert len(db.rubric_history("sql", "same", limit=1)[0]["dimensions"]) == 24
        for i in range(2):
            db.record_rubric_scores("sql", "same", None, [{"name": str(i), "score": 58}])
        history = db.rubric_history("sql", "same", limit=2)
        assert [r["attempt_id"] for r in history] == [None, None]
        assert [len(r["dimensions"]) for r in history] == [1, 1]


def test_last_table_failure_does_not_consume_overlapping_snapshot(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "a.db"))) as a, closing(ProgressDAO(str(tmp_path / "b.db"))) as b:
        submit(a)
        import_archive_once(b, export_all(a)["data"])
        submit(a)
        a.set_meta("checkpoint", "new")
        later = export_all(a)["data"]
        b.conn.execute("CREATE TRIGGER block_meta BEFORE INSERT ON meta BEGIN SELECT RAISE(ABORT,'stop'); END")
        with pytest.raises(sqlite3.IntegrityError):
            import_archive_once(b, later)
        check_history(b, 1)
        assert b.conn.execute("SELECT COUNT(*) FROM transfer_ids").fetchone() == (3,)
        b.conn.execute("DROP TRIGGER block_meta")
        assert import_archive_once(b, later)["attempts"] == 1
        check_history(b, 2)
        assert b.get_meta("checkpoint") == "new"
        assert import_archive_once(b, later) is None


@pytest.mark.parametrize("extra", ["rubric_scores", "learning_events"])
def test_manual_copy_and_new_child_records_can_merge_both_ways(tmp_path, extra):
    with closing(ProgressDAO(str(tmp_path / "a.db"))) as a, closing(ProgressDAO(str(tmp_path / "b.db"))) as b:
        submit(a)
        import_archive_once(b, export_all(a)["data"])
        if extra == "rubric_scores":
            a.record_rubric_scores("sql", "same", 1, [{"name": "追加", "score": 71}])
        else:
            a.emit_event("new_event", lang="sql", problem_id="same", payload={"attempt_id": 1})
        latest = export_all(a)
        assert import_all(b, latest)["attempts"] == 1
        merged = export_all(b)["data"]
        assert import_archive_once(a, merged)["attempts"] == 1
        assert import_archive_once(b, latest["data"])[extra] == 1
        for db in (a, b):
            data = export_all(db)["data"]
            assert len(data["attempts"]) == 2
            assert len({row["transfer_id"] for row in data[extra]}) == 4
            if extra == "rubric_scores":
                refs = [r["attempt_id"] for r in data[extra] if r["score"] == 71]
            else:
                refs = [json.loads(r["payload_json"])["attempt_id"] for r in data[extra]
                        if r["event_type"] == "new_event"]
            assert sorted(refs) == [1, 2]
        assert import_archive_once(a, export_all(b)["data"])[extra] == 0


@pytest.mark.parametrize("trimmed_first", [False, True])
def test_pruned_history_preserves_or_repairs_known_references(tmp_path, trimmed_first):
    with closing(ProgressDAO(str(tmp_path / "a.db"))) as a, closing(ProgressDAO(str(tmp_path / "b.db"))) as b:
        submit(a)
        submit(a)
        complete = export_all(a)["data"]
        with a.conn:
            a.conn.execute("DELETE FROM attempts WHERE id=1")
        trimmed = export_all(a)["data"]
        for snapshot in ([trimmed, complete] if trimmed_first else [complete, trimmed]):
            import_archive_once(b, snapshot)
        rows = export_all(b)["data"]
        by_id = {r["id"]: r["transfer_id"] for r in rows["attempts"]}
        expected = [r["transfer_id"] for r in complete["attempts"]]
        assert [by_id[r["attempt_id"]] for r in rows["rubric_scores"]] == expected
        assert [by_id[json.loads(r["payload_json"])["attempt_id"]] for r in rows["learning_events"]] == expected
        # 来源库删除了首条作答，本机子记录仍引用旧编号 1，恢复后应改为新分配的编号。
        import_archive_once(a, rows)
        restored = export_all(a)["data"]
        assert [r["attempt_id"] for r in restored["rubric_scores"]] == [3, 2]
        assert [json.loads(r["payload_json"])["attempt_id"] for r in restored["learning_events"]] == [3, 2]
        complete["rubric_scores"][0]["attempt_id"] = 2
        with pytest.raises(ValueError, match="冲突"):
            import_archive_once(b, complete)


@pytest.mark.parametrize("count,prune", [(2, True), (3, True), (2, False)])
def test_missing_old_ids_and_ambiguous_timestamp_never_guess_by_position(tmp_path, count, prune):
    with closing(ProgressDAO(str(tmp_path / "a.db"))) as a, closing(ProgressDAO(str(tmp_path / "b.db"))) as b:
        for _ in range(count):
            submit(a)
        if prune:
            with a.conn:
                a.conn.execute("DELETE FROM attempts WHERE id=1")
        data = export_all(a)["data"]
        for table in HISTORY_TABLES:
            for row in data[table]:
                row.pop("id", None)
                del row["transfer_id"]
        assert import_archive_once(b, data)["unlinked_attempts"] == 2 * count
        assert b.conn.execute("SELECT COUNT(attempt_id) FROM rubric_scores").fetchone() == (0,)


def test_read_only_inspection_distinguishes_manual_append_and_merge(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "a.db"))) as a, closing(ProgressDAO(str(tmp_path / "b.db"))) as b:
        submit(a)
        submit(b)
        import_archive_once(b, export_all(a)["data"])
        a.record_rubric_scores("sql", "same", 1, [{"name": "追加", "score": 71}])
        payload = export_all(a)
        b.conn.execute("PRAGMA query_only=ON")
        assert self_export_payload(b.conn)["data"] == export_all(b)["data"]
        preview = inspect_payload(payload, b.conn, {"sql": {"same"}})["merge"]["rubric_scores"]
        assert preview["insert_new"] == 1 and preview["conflict_value_differs"] == 0
        assert preview["manual_append"] == 2 and preview["already_present"] == 1
        payload["data"]["rubric_scores"][0]["score"] = 99
        conflict = inspect_payload(payload, b.conn, {"sql": {"same"}})["merge"]["rubric_scores"]
        assert conflict["conflict_value_differs"] == 1


def test_only_new_scores_are_visible_in_import_feedback(tmp_path, monkeypatch):
    from tests.test_dashboard_import_feedback import _Upload, _wire

    with closing(ProgressDAO(str(tmp_path / "a.db"))) as a, closing(ProgressDAO(str(tmp_path / "b.db"))) as b:
        submit(a)
        import_archive_once(b, export_all(a)["data"])
        a.record_rubric_scores("sql", "same", 1, [{"name": "追加", "score": 71}])
        fake, render, errors = _wire(monkeypatch, b)
        assert render(upload=_Upload(export_all(a)), confirm=True)["reruns"] == 1
        render()
        assert not errors and any("新增评分明细 1 条" in str(call) for call in fake.calls)


def test_legacy_single_survivor_same_time_without_evidence_keeps_score_unlinked(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "a.db"))) as a, closing(ProgressDAO(str(tmp_path / "b.db"))) as b:
        submit(a)
        data = export_all(a)["data"]
        data["attempts"][0]["code"] = "other answer at same instant"
        data["learning_events"] = []
        del data["attempts"][0]["id"]
        for table in ("attempts", "rubric_scores"):
            del data[table][0]["transfer_id"]
        assert import_archive_once(b, data)["unlinked_attempts"] == 1
        assert b.conn.execute("SELECT attempt_id, score FROM rubric_scores").fetchone() == (None, 80)


def test_same_token_different_question_reference_is_not_a_pruned_parent(tmp_path):
    with closing(ProgressDAO(str(tmp_path / "a.db"))) as a, closing(ProgressDAO(str(tmp_path / "b.db"))) as b:
        submit(a)
        import_archive_once(b, export_all(a)["data"])
        a.record_attempt_and_status("python", "other", "other", False, "again")
        payload = export_all(a)
        payload["data"]["rubric_scores"][0]["attempt_id"] = 2
        preview = inspect_payload(payload, b.conn, {})["merge"]["rubric_scores"]
        assert preview["conflict_value_differs"] == 1
        with pytest.raises(ValueError, match="冲突"):
            import_archive_once(b, payload["data"])
        check_history(b, 1)


@pytest.mark.parametrize("change", [False, True])
def test_preview_tracks_duplicate_tokens_within_one_file(tmp_path, change):
    with closing(ProgressDAO(str(tmp_path / "a.db"))) as a, closing(ProgressDAO(str(tmp_path / "b.db"))) as b:
        submit(a)
        payload = export_all(a)
        attempts = payload["data"]["attempts"]
        attempts.append(dict(attempts[0], id=2, code="different" if change else "answer"))
        preview = inspect_payload(payload, b.conn, {})["merge"]["attempts"]
        assert preview["insert_new"] == 1
        assert preview["conflict_value_differs"] == int(change)
        if change:
            with pytest.raises(ValueError, match="冲突"):
                import_archive_once(b, payload["data"])
        else:
            assert import_archive_once(b, payload["data"])["attempts"] == 1
