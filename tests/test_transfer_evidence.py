"""The latest saved return, not event delivery order, owns the two marks."""
import json

import pytest

from core.progress import ProgressDAO
from core.research_export import build_validity_summary
from core.self_check import transfer_readiness


@pytest.fixture
def scope(tmp_path):
    dao = ProgressDAO(str(tmp_path / "transfer.db"))
    keys = [r["problem_id"] for r in transfer_readiness(dao) if r["lang"] == "agent_dev"]
    try:
        yield dao, keys
    finally:
        dao.close()


def save(db, pid, ts="2025-03-01", passed=1):
    return db.conn.execute(
        "INSERT INTO attempts(lang,problem_id,ts,code,passed) VALUES('agent_dev',?,?,'',?)",
        (pid, ts, passed),
    ).lastrowid


def mark(db, pid, n, choice=True, key=True, ts="2025-03-02", phase="transfer"):
    return db.emit_event(
        "self_check_assessed", lang="agent_dev", problem_id=pid, submitted_at=ts,
        payload=dict(attempt_id=n, phase=phase, choice_correct=choice, key_rubric_hit=key),
    )


def summary(db):
    return build_validity_summary(db)["transfers"]


def test_no_marks_do_not_mean_wrong(scope):
    db, (pid, *_) = scope
    save(db, pid)
    t = summary(db)
    assert (t["returned_count"], t["return_rate"], t["transfer_pass_rate"]) == (1, 1, 1)
    assert t["option_accuracy"] is None and t["key_rubric_accuracy"] is None


def test_missing_latest_cannot_inherit_an_older_score(scope):
    db, (pid, *_) = scope
    mark(db, pid, save(db, pid))
    save(db, pid, "2025-03-02", passed=0)
    t = summary(db)
    assert t["items"][0]["transfer_attempts"] == 2
    assert t["items"][0]["latest_choice_correct"] is None
    assert t["items"][0]["latest_key_rubric_hit"] is None
    assert t["completed_count"] == 1 and t["transfer_pass_rate"] == 1


def test_late_old_delivery_and_correction(scope):
    db, (pid, *_) = scope
    newer = save(db, pid, "2025-03-01T00:00:00.0000007Z")
    older = save(db, pid, "2025-03-01T08:00:00.0000006+08:00")
    mark(db, pid, newer, False, False)
    mark(db, pid, newer, True, False)
    mark(db, pid, older, False, True, ts="2025-03-04")
    t = summary(db)
    assert (t["option_accuracy"], t["key_rubric_accuracy"]) == (1, 0)


def test_each_rate_has_its_own_denominator(scope):
    db, (a, b, c, *_) = scope
    mark(db, a, save(db, a), 1, None)
    mark(db, b, save(db, b), 0, 1)
    mark(db, c, save(db, c), "true", 9)
    t = summary(db)
    assert (t["returned_count"], t["option_accuracy"], t["key_rubric_accuracy"]) == (3, .5, 1)
    assert (t["option_hits"], t["option_total"], t["key_rubric_hits"], t["key_rubric_total"]) == (1, 2, 1, 1)
    assert t["items"][0]["latest_choice_correct"] is True


@pytest.mark.parametrize("invalid", [True, "1", 1.0, None, 999, []])
def test_foreign_or_unlinked_evidence(scope, invalid):
    db, (pid, *_) = scope
    save(db, pid)
    mark(db, pid, invalid)
    data = transfer_readiness(db)[0]
    assert data["latest_choice_correct"] is None and data["latest_key_rubric_hit"] is None


def test_bad_payload_does_not_break_dashboard(scope):
    db, (pid, *_) = scope
    n = save(db, pid)
    mark(db, pid, n, False, True)
    event = mark(db, pid, n)
    db.conn.execute("UPDATE learning_events SET payload_json=? WHERE id=?", (json.dumps([1]), event))
    item = transfer_readiness(db)[0]
    assert (item["latest_choice_correct"], item["latest_key_rubric_hit"]) == (False, True)


def test_unknown_clock_and_orphan_events_are_not_grades(scope):
    db, (a, b, *_) = scope
    mark(db, a, save(db, a, "invalid"))
    mark(db, b, 1)
    assert all(r["latest_choice_correct"] is None for r in transfer_readiness(db))
    assert summary(db)["returned_count"] == 1


def test_latest_retry_at_same_clock_is_distinct(scope):
    db, (pid, *_) = scope
    old, new = save(db, pid), save(db, pid)
    mark(db, pid, new, False, True)
    mark(db, pid, old, True, False)
    item = transfer_readiness(db)[0]
    assert (item["latest_choice_correct"], item["latest_key_rubric_hit"]) == (False, True)
