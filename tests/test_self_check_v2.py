"""Tests for self_check v2: 3-state rubric, confidence, evidence anchor, preview event, and 48h transfer readiness."""
from datetime import datetime, timedelta, timezone
import json

import pytest

from core.loader import find_problem
from core.progress import ProgressDAO
from core.self_check import (
    assess,
    exercise_page,
    freeze_answer,
    record_preview_event,
    save_check,
    transfer_readiness,
)


@pytest.fixture
def dao(tmp_path):
    d = ProgressDAO(str(tmp_path / "sc_v2.db"))
    yield d
    d.close()


def test_three_state_assess_treats_uncertain_conservatively(dao):
    topic, prob = find_problem("agent_dev", "agent_dev/16_scoring_rubric/e05")
    page, phase, _ = exercise_page(prob, topic, dao)
    ans = freeze_answer(
        dao, prob.id, phase, page["correct"], "基于原句判断",
        confidence="high", evidence_quote="负强化会撤走厌恶刺激", duration_sec=45,
    )
    assert ans["confidence"] == "high"
    assert ans["evidence_quote"] == "负强化会撤走厌恶刺激"
    assert ans["duration_sec"] == 45

    # Critical item uncertain -> NOT passed, score only 4 + 2 + 2 = 8 but states[0] != "hit"
    passed, score, comment = assess(page, ans, ["uncertain", "hit", "hit"])
    assert not passed and score == 8
    assert "待复核（证据不足）" in comment

    # Non-critical uncertain + 2 hits -> passed (4 + 2 + 2 = 8, key hit)
    passed2, score2, comment2 = assess(page, ans, ["hit", "hit", "uncertain"])
    assert passed2 and score2 == 8
    assert "待复核（证据不足）" in comment2


def test_save_check_emits_structured_event_without_touching_rubric_scores(dao):
    topic, prob = find_problem("agent_dev", "agent_dev/16_scoring_rubric/e05")
    page, phase, _ = exercise_page(prob, topic, dao)
    ans = freeze_answer(dao, prob.id, phase, page["correct"], "依据原句", confidence="high", evidence_quote="原句")
    res = save_check(dao, prob, page, phase, ans, ["hit", "uncertain", "miss"])
    assert not res.passed
    assert res.attempt_id is not None
    # Contract: self_check NEVER writes to AI rubric_scores table
    assert dao.conn.execute("SELECT COUNT(*) FROM rubric_scores").fetchone()[0] == 0

    evs = dao.events_by_type(("self_check_assessed",), lang="agent_dev", problem_id=prob.id)
    assert len(evs) == 1
    p = evs[0]["payload"]
    assert p["attempt_id"] == res.attempt_id
    assert p["rubric_states"] == ["hit", "uncertain", "miss"]
    assert p["uncertain_count"] == 1
    assert p["confidence"] == "high"
    assert p["calibration"] == "overconfident"
    assert p["evidence_anchored"] is True
    assert len(p["rubric_version"]) == 12


def test_preview_event_and_transfer_readiness_all_three_units(dao):
    # All 3 pilot units (A08, B05, E09) now have 48h transfer checkpoints
    items = {t["problem_id"]: t for t in transfer_readiness(dao)}
    assert {"agent_dev/14_api_json/a08", "agent_dev/15_retry_review/b05", "agent_dev/16_scoring_rubric/e09"}.issubset(items)
    assert items["agent_dev/14_api_json/a08"]["status"] == "locked_prereqs"

    # Record a preview event on A08 -> zero attempts written, preview_count increments
    topic, a08 = find_problem("agent_dev", "agent_dev/14_api_json/a08")
    page, phase, _ = exercise_page(a08, topic, dao)
    assert phase == "preview"
    ans = freeze_answer(dao, a08.id, phase, page["correct"], "预演依据", confidence="medium")
    record_preview_event(dao, a08, page, ans, ["hit", "hit", "hit"])
    assert dao.attempt_count("agent_dev", a08.id) == 0

    # Pass A01..A07 at t-49h -> A08 becomes ready
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=49)).strftime("%Y-%m-%d %H:%M:%S")
    for prev in topic.problems[:-1]:
        dao.record_judgement("agent_dev", prev.id, "pass", True, "", False, 2, dedup_minutes=0, rubric=None, submitted_at=old_ts)
    items2 = {t["problem_id"]: t for t in transfer_readiness(dao)}
    assert items2["agent_dev/14_api_json/a08"]["status"] == "ready"
    assert items2["agent_dev/14_api_json/a08"]["preview_count"] == 1
