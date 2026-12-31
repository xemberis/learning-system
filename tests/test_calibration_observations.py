"""One rated answer is one observation, including on the dashboard."""
from datetime import datetime, timezone, timedelta

import pytest

from core.progress import ProgressDAO
from core.research_export import build_validity_summary, build_research_rows


@pytest.fixture
def dao(tmp_path):
    d = ProgressDAO(str(tmp_path / "calibration.db"))
    yield d
    d.close()


def saved(d, passed=True, days=0, pid="python/01_hello_and_vars/01_hello_world"):
    ts = (datetime.now(timezone.utc)-timedelta(days=days)).isoformat()
    lang=pid.split("/")[0]
    number=d.conn.execute("INSERT INTO attempts(lang,problem_id,passed,code,ts) VALUES(?,?,?,?,?)",
                           (lang,pid,int(passed),"",ts)).lastrowid
    return number,lang,pid


def event(d, row, kind="attempt_telemetry", **values):
    n,lang,pid=row
    d.emit_event(kind,lang=lang,problem_id=pid,payload={"attempt_id":n,**values})


def test_retries_never_unlock_sample_guard(dao):
    row=saved(dao)
    for _ in range(5):
        event(dao,row,passed=True,confidence="high")
    v=build_validity_summary(dao)["calibration"]
    assert v["rated_count"]==1 and not v["sufficient"]
    assert v["brier_score"]==.01


def test_current_result_latest_vote_and_real_answer_not_stale_labels(dao):
    row=saved(dao,False)
    event(dao,row,passed=False,confidence="low")
    event(dao,row,passed=True,confidence="high",calibration="calibrated")
    r=build_research_rows(dao)[0]
    v=build_validity_summary(dao)["calibration"]
    assert r["calibration"]=="overconfident" and v["overconfident_count"]==1
    assert v["rated_count"]==1 and v["brier_score"]==.81


def test_sc_marks_dominate_duplicate_telemetry_and_count_once(dao):
    row=saved(dao,pid="agent_dev/16_scoring_rubric/e05")
    event(dao,row,passed=False,confidence="low")
    event(dao,row,"self_check_assessed",rubric_states=["miss"]*3,evidence_anchored=False)
    event(dao,row,"self_check_assessed",passed=True,confidence="high",
          rubric_states=["hit","uncertain","hit"],evidence_anchored=True)
    data=build_validity_summary(dao)
    v=data["calibration"]
    assert v["rated_count"]==1 and v["unrated_count"]==0
    assert v["brier_score"]==.81 and v["evidence_anchor_rate"]==1
    assert data["uncertainty"]["self_check_miss"]==0
    assert data["uncertainty"]["self_check_uncertain_rate"]==.333


def test_wrong_problem_detached_and_variant_excluded(dao):
    n,lang,pid = saved(dao)
    for row in [(True,lang,pid),(12,lang,pid),(n,lang,"unrelated"),saved(dao,pid="python/extra/other")]:
        event(dao,row,passed=True,confidence="low")
    variant = saved(dao,pid="AI_VARIANT::example")
    event(dao,variant,confidence="high",passed=True)
    v=build_validity_summary(dao)
    assert v["calibration"]["rated_count"]==1


def test_evidence_and_uncertainty_dont_count_malformed_states(dao):
    event(dao,saved(dao),"self_check_assessed",confidence="medium",passed=True,
          evidence_anchored="false",rubric_states=["hit", "unknown", "miss"])
    v=build_validity_summary(dao)
    assert v["calibration"]["evidence_anchor_rate"] is None
    assert v["calibration"]["uncertain_item_rate"] is None
    assert v["uncertainty"]["self_check_hit"]==0


def test_date_window_uses_answer_day_and_does_not_truncate(dao,monkeypatch):
    event(dao,saved(dao,days=45),confidence="low",passed=True)
    for _ in range(4):
        event(dao,saved(dao),confidence="high",passed=True)
    assert build_validity_summary(dao,days=30)["calibration"]["rated_count"]==4
    original=dao.events_by_type
    def first(*a,**kw):
        kw["limit"]=1
        return original(*a,**kw)
    monkeypatch.setattr(dao,"events_by_type",first)
    assert build_validity_summary(dao,days=None)["calibration"]["rated_count"]==5
    assert build_validity_summary(dao,days=0)["calibration"]["rated_count"]==0


def test_latest_feedback_and_open_result_do_not_duplicate(dao):
    r = saved(dao)
    for flag in [True,False]:
        event(dao,r,"feedback_verified",source="local_rule",verified=flag)
        event(dao,r,"ai_open_scored",needs_review=flag,must_pass_failed=flag)
    v=build_validity_summary(dao)
    assert v["feedback_verification"]=={"local_rule":{"total":1,"verified":0,"rate":0.0}}
    assert v["uncertainty"]["open_scored_total"]==1 and v["uncertainty"]["open_needs_review"]==0


def test_unrated_and_anchor_only_do_not_change_brier(dao):
    event(dao,saved(dao),confidence="high",passed=True)
    event(dao,saved(dao),"self_check_assessed",confidence="unknown",evidence_anchored=True)
    event(dao,saved(dao),"self_check_assessed",confidence="unknown",evidence_anchored=False)
    v=build_validity_summary(dao)["calibration"]
    assert (v["rated_count"],v["unrated_count"],v["brier_score"])==(1,2,.01)
    assert v["anchor_count"]==1 and v["anchor_total"]==2 and v["evidence_anchor_rate"]==.5
