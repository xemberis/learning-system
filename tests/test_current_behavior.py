from contextlib import closing
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks
import pytest

from api.routes.practice import get_problem_detail
from core.behavior_diag import (overconfident_problem_keys, problem_diagnostic_badges,
                                rote_risk_topics)
from core.progress import ProgressDAO


PID = "python/01_hello_and_vars/01_hello_world"
KEY = ("python", PID)
TOPIC = ("python", "01_hello_and_vars")


@pytest.fixture
def db():
    with closing(ProgressDAO(":memory:")) as dao:
        yield dao


def save(db, ok, minutes=1):
    stamp = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
    return db.conn.execute(
        "INSERT INTO attempts(lang,problem_id,code,passed,ts) VALUES('python',?,'',?,?)",
        (PID, ok, stamp),
    ).lastrowid


def event(db, n, ok, duration=5, kind="attempt_telemetry", **extra):
    return db.emit_event(kind, lang="python", problem_id=PID, payload={
        "attempt_id": n, "passed": ok, "confidence": "high", "duration_sec": duration, **extra,
    })


def badges(db):
    return {b["code"] for b in problem_diagnostic_badges(db, [KEY]).get(KEY, [])}


def detail(db):
    return get_problem_detail(*KEY, BackgroundTasks(), db)["diagnostic"]["state"]


def test_current_poor_answer_cannot_turn_into_fast_pass(db):
    current = save(db, False)
    previous = save(db, True, 3)
    event(db, current, False)
    event(db, previous, True)
    assert (overconfident_problem_keys(db), rote_risk_topics(db)) == ({KEY}, set())
    assert badges(db) == {"overconfident"}
    assert detail(db) == "overconfident_gap"


def test_previous_uncertainty_and_duration_not_carried_forward(db):
    event(db, save(db, True, 3), True, uncertain_count=1, confidence="low")
    save(db, True)
    assert not badges(db)
    assert not rote_risk_topics(db)
    assert detail(db) == "stable_progress"


def test_prior_slow_duration_is_not_the_latest_failure_time(db):
    event(db, save(db, True, 3), True, duration=310, confidence="low")
    save(db, False)
    assert detail(db) == "insufficient_evidence"


def test_rated_attempt_is_not_overwritten_by_other_sources(db):
    n = save(db, True)
    event(db, n, True, kind="self_check_assessed", rubric_states=["hit","uncertain","hit"])
    event(db, n, True, calibration="calibrated")
    assert badges(db) == {"overconfident", "uncertain"}
    assert detail(db) == "overconfident_gap"


def test_use_saved_outcome_and_most_recent_correction(db):
    n = save(db, False)
    event(db, n, False, confidence="low")
    event(db, n, True, calibration="calibrated")
    assert overconfident_problem_keys(db) == {KEY}
    assert detail(db) == "overconfident_gap"


@pytest.mark.parametrize("n", [True, 1.0, "1", None, [], 987])
def test_malformed_or_unknown_link_does_not_create_alert(db, n):
    save(db, True)
    event(db, n, False, uncertain_count=1)
    assert not badges(db)
    assert detail(db) == "insufficient_evidence"


def test_unrelated_volume_does_not_erase_problem(db):
    event(db, save(db, False), False)
    db.conn.execute("""
        WITH RECURSIVE rows(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM rows WHERE n<2001)
        INSERT INTO learning_events(event_type,lang,problem_id,payload_json,created_at,local_date)
        SELECT 'problem_skipped','r','r/other/q','{}',CURRENT_TIMESTAMP,date('now','localtime') FROM rows
    """)
    assert len(db.events_by_type(("problem_skipped",))) == 2000
    assert badges(db) == {"overconfident"}


def test_delayed_event_does_not_move_an_old_attempt_into_recent_window(db):
    event(db, save(db, False, 90*1440), False)
    assert not badges(db)
    assert detail(db) == "overconfident_gap"


@pytest.mark.parametrize("duration", [-1, False, 2.5, "3"])
def test_invalid_durations_cannot_make_a_fast_pass(db, duration):
    save(db, False, 2)
    event(db, save(db, True), True, duration=duration)
    assert not rote_risk_topics(db)
    assert detail(db) == "stable_progress"


def test_fast_repeat_can_span_window_and_recent_rating_can_be_missing(db):
    event(db, save(db, False, 40*1440), False)
    event(db, save(db, True), True, duration=20, confidence="unknown")
    assert rote_risk_topics(db) == {TOPIC}
    assert not overconfident_problem_keys(db)


def test_legacy_without_id_must_agree_with_persisted_answer(db):
    save(db, True)
    db.emit_event("attempt_telemetry", lang="python", problem_id=PID,
                  payload={"passed": False, "confidence": "high"})
    assert not badges(db)


def test_unlinked_rating_days_later_is_not_evidence_for_a_saved_answer(db):
    save(db, False, 5*1440)
    db.emit_event("attempt_telemetry", lang="python", problem_id=PID,
                  payload={"passed": False, "confidence": "high"})
    assert not badges(db)


def test_recommended_review_shows_the_same_cue_as_the_detail(db):
    from core.recommend import recommend

    first = db.record_attempt_and_status(*KEY, "a", True, "")
    last = db.record_attempt_and_status(*KEY, "b", False, "")
    event(db, last, False)
    event(db, first, True)
    item = next(x for x in recommend(n=5, dao=db, pause_ai=True) if x["problem_id"] == PID)
    assert "高把握" in item["behavior_cue"]
    assert badges(db) == {"overconfident"}
    assert detail(db) == "overconfident_gap"
