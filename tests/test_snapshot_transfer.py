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


@pytest.fixture
def checkpoint_devices(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from api.app import create_app
    from api.deps import get_dao

    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.delenv("RUNNER_SECURITY_MODE", raising=False)
    with closing(ProgressDAO(str(tmp_path / "first.db"))) as a, closing(
            ProgressDAO(str(tmp_path / "second.db"))) as b:
        first, second = create_app(), create_app()
        first.dependency_overrides[get_dao] = lambda: a
        second.dependency_overrides[get_dao] = lambda: b
        with TestClient(first) as client_a, TestClient(second) as client_b:
            yield (a, client_a), (b, client_b)


CHECKPOINT = "agent_dev/16_scoring_rubric/e05"


def _checkpoint_lock(client, choice, reason, confidence="unknown"):
    response = client.post("/api/self-check/lock", json={
        "problem_id": CHECKPOINT, "phase": "practice", "choice": choice, "reason": reason, "confidence": confidence,
    })
    assert response.status_code == 200
    return response.json()["answer"]


def _checkpoint_submit(client, answer):
    response = client.post("/api/self-check/submit", json={
        "problem_id": CHECKPOINT, "phase": "practice", "answer": answer, "marks": ["hit"] * 3,
    })
    assert response.status_code == 200
    return response.json()


def test_self_check_replay_uses_one_original_assessment_before_and_after_migration(checkpoint_devices):
    (source_db, source), (target_db, target) = checkpoint_devices
    answer = _checkpoint_lock(source, 1, "同一组作答依据", "high")
    body = {"problem_id": CHECKPOINT, "phase": "practice", "answer": answer,
            "marks": ["uncertain", "hit", "miss"]}
    original = source.post("/api/self-check/submit", json=body).json()
    assert (original["passed"], original["score"], original["uncertain_count"]) == (False, 6, 1)
    changed = {**body, "answer": {**answer, "confidence": "low"}, "marks": ["hit"] * 3}
    fields = ("phase", "passed", "score", "choice_correct", "rubric_states",
              "uncertain_count", "confidence", "calibration", "history_only")
    expected = {key: original[key] for key in fields}

    for payload in (changed, body):
        replay = source.post("/api/self-check/submit", json=payload).json()
        assert {key: replay[key] for key in fields} == expected
        assert replay["replayed"] and replay["attempt_id"] == original["attempt_id"]
    assert source_db.event_count("self_check_assessed") == 1

    next_answer = _checkpoint_lock(source, 1, "同一组作答依据", "medium")
    new = _checkpoint_submit(source, next_answer)
    assert not new["replayed"] and new["passed"] and new["score"] == 10
    assert new["attempt_id"] != original["attempt_id"]
    target_db.record_attempt_and_status("agent_dev", "agent_dev/16_scoring_rubric/e06", "独立作答", False, "")
    _device_import(source, target)

    imported_replay = target.post("/api/self-check/submit", json=changed).json()
    assert {key: imported_replay[key] for key in fields} == expected
    assert imported_replay["replayed"] and imported_replay["attempt_id"] != original["attempt_id"]
    rows = [json.loads(line) for line in target.get("/api/data/research-export?format=jsonl").text.splitlines()]
    exported = [row for row in rows if row["problem_id"] == CHECKPOINT]
    assert [(row["passed"], row["rubric_uncertain_n"], row["confidence"]) for row in exported] == [
        (0, 1, "high"), (1, 0, "medium"),
    ]
    assert imported_replay["attempt_id"] == exported[0]["attempt_id"]
    assert target.get("/api/reports?days=7&format=json").json()["report"]["total_attempts"] == 3
    assert target_db.get_status("agent_dev", CHECKPOINT) == "solved"
    assert target_db.event_count("self_check_assessed") == 2


def test_failed_write_can_retry_and_missing_historical_evidence_is_not_replaced(checkpoint_devices):
    (db, client), _ = checkpoint_devices
    answer = _checkpoint_lock(client, 1, "重试样例依据", "high")
    body = {"problem_id": CHECKPOINT, "phase": "practice", "answer": answer, "marks": ["miss"] * 3}
    with db.conn:
        db.conn.execute("CREATE TRIGGER fail_attempt BEFORE INSERT ON attempts "
                        "BEGIN SELECT RAISE(ABORT,'attempt write failed'); END")
    assert client.post("/api/self-check/submit", json=body).status_code == 503
    assert db.total_attempts() == 0 and db.event_count("self_check_assessed") == 0
    assert db.get_status("agent_dev", CHECKPOINT) == "unseen"
    with db.conn:
        db.conn.execute("DROP TRIGGER fail_attempt")
        db.conn.execute("CREATE TRIGGER fail_evidence BEFORE INSERT ON learning_events "
                        "WHEN NEW.event_type='self_check_assessed' "
                        "BEGIN SELECT RAISE(ABORT,'evidence write failed'); END")
    saved = client.post("/api/self-check/submit", json=body).json()
    assert not saved["passed"] and saved["score"] == 4
    assert db.total_attempts() == 1 and db.event_count("self_check_assessed") == 0
    with db.conn:
        db.conn.execute("DROP TRIGGER fail_evidence")

    replay = client.post("/api/self-check/submit", json={**body, "marks": ["hit"] * 3}).json()
    assert replay["replayed"] and not replay["passed"] and replay["attempt_id"] == saved["attempt_id"]
    assert replay["score"] is None and replay["choice_correct"] is None and replay["rubric_states"] == []
    assert replay["confidence"] == "unknown" and replay["calibration"] == "unrated"
    assert db.total_attempts() == 1 and db.event_count("self_check_assessed") == 0


def test_historical_only_self_check_retains_its_save_status_on_replay(checkpoint_devices):
    (db, client), _ = checkpoint_devices
    earlier = _checkpoint_lock(client, 1, "较早作答")
    later = _checkpoint_lock(client, 0, "较晚作答")
    assert not _checkpoint_submit(client, later)["passed"]
    before = db.conn.execute("SELECT * FROM review_state").fetchall()
    first = _checkpoint_submit(client, earlier)
    replay = _checkpoint_submit(client, earlier)
    assert first["passed"] and first["history_only"] and not first["replayed"]
    assert replay["passed"] and replay["history_only"] and replay["replayed"]
    assert replay["attempt_id"] == first["attempt_id"]
    assert db.get_status("agent_dev", CHECKPOINT) == "wrong"
    assert db.conn.execute("SELECT * FROM review_state").fetchall() == before


def _device_import(source, target):
    archive = source.get("/api/data/export")
    assert archive.status_code == 200
    first = target.post("/api/data/import/confirm", json={"content": archive.text})
    again = target.post("/api/data/import/confirm", json={"content": archive.text})
    assert first.status_code == 200 and not first.json()["duplicate"]
    assert again.status_code == 200 and again.json()["duplicate"]


@pytest.mark.parametrize("different_clock_spelling", [False, True])
def test_replay_after_import_uses_the_original_choice_at_an_identical_clock(
        checkpoint_devices, monkeypatch, different_clock_spelling):
    (db_a, client_a), (db_b, client_b) = checkpoint_devices
    monkeypatch.setattr(ProgressDAO, "submission_time", lambda self: "2025-09-01 09:00:00.123456")
    wrong = _checkpoint_lock(client_a, 0, "相同的作答备注")
    right = _checkpoint_lock(client_b, 1, "相同的作答备注")
    assert not _checkpoint_submit(client_a, wrong)["passed"]
    assert _checkpoint_submit(client_b, right)["passed"]
    if different_clock_spelling:
        with db_b.conn:
            db_b.conn.execute("UPDATE attempts SET ts='2025-09-01T09:00:00.123456Z'")
        first = client_b.get("/api/problems/agent_dev/" + CHECKPOINT).json()["self_check"]
        assert first["first_result"] and first["first_result"]["passed"]
    _device_import(client_b, client_a)

    wrong_replay, right_replay = _checkpoint_submit(client_a, wrong), _checkpoint_submit(client_a, right)
    assert wrong_replay["replayed"] and not wrong_replay["passed"]
    assert right_replay["replayed"] and right_replay["passed"]
    assert db_a.attempt_count("agent_dev", CHECKPOINT) == 2
    assert db_a.event_count("self_check_assessed") == 2
    rows = [json.loads(line) for line in client_a.get("/api/data/research-export?format=jsonl").text.splitlines()]
    assert [(row["passed"], row["choice_correct"]) for row in rows] == [(0, 0), (1, 1)]
    assert client_a.get("/api/reports?days=7&format=json").json()["report"]["total_attempts"] == 2


def test_unidentifiable_legacy_replay_does_not_choose_between_different_verdicts(
        checkpoint_devices, monkeypatch):
    (db_a, client_a), (_, client_b) = checkpoint_devices
    monkeypatch.setattr(ProgressDAO, "submission_time", lambda self: "2025-09-01 09:00:00.123456")
    first = _checkpoint_lock(client_a, 1, "相同的作答备注")
    second = _checkpoint_lock(client_b, 1, "相同的作答备注")
    request = {"problem_id": CHECKPOINT, "phase": "practice", "answer": first, "marks": ["miss"] * 3}
    assert not client_a.post("/api/self-check/submit", json=request).json()["passed"]
    assert _checkpoint_submit(client_b, second)["passed"]
    _device_import(client_b, client_a)

    replay = client_a.post("/api/self-check/submit", json=request)
    assert replay.status_code == 409
    assert "重新锁定" in replay.json()["detail"]
    assert db_a.attempt_count("agent_dev", CHECKPOINT) == 2
    assert db_a.event_count("self_check_assessed") == 2


@pytest.mark.parametrize("receives_earlier", [False, True])
def test_import_preserves_the_first_shared_answer_not_the_latest_metadata_edit(
        checkpoint_devices, monkeypatch, receives_earlier):
    (db_a, client_a), (db_b, client_b) = checkpoint_devices
    earlier_stamp, later_stamp = "2025-09-01 08:00:00", "2025-09-01 09:00:00"
    monkeypatch.setattr(ProgressDAO, "submission_time", lambda self: earlier_stamp)
    earlier = _checkpoint_lock(client_a, 0, "较早的首答备注")
    assert not _checkpoint_submit(client_a, earlier)["passed"]
    monkeypatch.setattr(ProgressDAO, "submission_time", lambda self: later_stamp)
    later = _checkpoint_lock(client_b, 1, "较晚的首答备注")
    assert _checkpoint_submit(client_b, later)["passed"]
    key = "pilot:first:practice:" + CHECKPOINT
    for db, updated in [(db_a, earlier_stamp), (db_b, later_stamp)]:
        with db.conn:
            db.conn.execute("UPDATE meta SET updated_ts=? WHERE key=?", (updated, key))

    target, source = (client_b, client_a) if receives_earlier else (client_a, client_b)
    _device_import(source, target)
    detail = target.get("/api/problems/agent_dev/" + CHECKPOINT)
    view = detail.json()["self_check"]
    assert view["first_answer"]["reason"] == "较早的首答备注"
    assert view["first_result"]["passed"] is False
    assert detail.json()["status"] == "solved"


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
