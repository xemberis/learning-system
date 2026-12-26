"""Tests for core/behavior_diag.py and behavior-aware core/recommend.py."""
from datetime import datetime, timedelta, timezone

import pytest

from core.behavior_diag import diagnose_problem_state, evaluate_strategy_replay, problem_diagnostic_badges
from core.loader import find_problem
from core.progress import ProgressDAO
from core.recommend import recommend


@pytest.fixture
def dao(tmp_path):
    d = ProgressDAO(str(tmp_path / "beh.db"))
    yield d
    d.close()


def test_diagnose_five_states_and_single_skip_keeps_unknown():
    # Single skip -> insufficient_evidence (NEVER label low motivation)
    d_skip = diagnose_problem_state([], [], [{"payload": {"reason": "unknown"}}])
    assert d_skip["state"] == "insufficient_evidence"

    # Overconfident fail
    d_over = diagnose_problem_state(
        [{"passed": False}],
        [{"payload": {"confidence": "high", "passed": False}}],
    )
    assert d_over["state"] == "overconfident_gap"

    # Consecutive >= 2 misses -> stuck_disambiguate
    d_stuck = diagnose_problem_state([{"passed": False}, {"passed": False}], [])
    assert d_stuck["state"] == "stuck_disambiguate"

    # Fast repeat pass with unseen sibling -> rote_check_needed
    d_rote = diagnose_problem_state(
        [{"passed": True}, {"passed": False}],
        [{"payload": {"passed": True, "duration_sec": 12}}],
        has_unseen_sibling=True,
    )
    assert d_rote["state"] == "rote_check_needed"

    # Stable progress
    d_stable = diagnose_problem_state(
        [{"passed": True}, {"passed": True}],
        [{"payload": {"passed": True, "duration_sec": 60}}],
    )
    assert d_stable["state"] == "stable_progress"


def test_recommend_prioritizes_ready_48h_transfer_and_overconfident_wrong(dao):
    # Unlock E09 48h transfer
    topic, _ = find_problem("agent_dev", "agent_dev/16_scoring_rubric/e09")
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=49)).strftime("%Y-%m-%d %H:%M:%S")
    for prev in topic.problems[:-1]:
        dao.record_judgement("agent_dev", prev.id, "ok", True, "", False, 2, dedup_minutes=0, rubric=None, submitted_at=old_ts)

    plan = recommend(n=3, dao=dao, pause_ai=True)
    assert plan[0]["problem_id"] == "agent_dev/16_scoring_rubric/e09"
    assert plan[0]["reason_code"] == "transfer_ready"

    # Overconfident wrong badge
    dao.record_judgement("python", "python/01_hello_and_vars/01_hello_world", "x", False, "", True, 1, dedup_minutes=0, rubric=None)
    dao.record_judgement("python", "python/01_hello_and_vars/01_hello_world", "y", False, "", True, 1, dedup_minutes=0, rubric=None)
    dao.emit_event("attempt_telemetry", lang="python", problem_id="python/01_hello_and_vars/01_hello_world",
                   payload={"passed": False, "confidence": "high", "calibration": "overconfident"})
    badges = problem_diagnostic_badges(dao, [("python", "python/01_hello_and_vars/01_hello_world")])
    codes = {b["code"] for b in badges[("python", "python/01_hello_and_vars/01_hello_world")]}
    assert {"stuck", "overconfident"}.issubset(codes)


def test_strategy_replay_reports_coverage_and_small_sample_honesty(dao):
    dao.emit_event("problem_skipped", lang="python", problem_id="python/01_hello_and_vars/01_hello_world",
                   payload={"reason": "unknown"})
    replay = evaluate_strategy_replay(dao, min_samples=10)
    assert replay["insufficient_evidence_count"] >= 1
    assert replay["sample_sufficient"] is False
    assert "不足 10 次" in replay["honesty_note"]
