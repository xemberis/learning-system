"""Replay should not revise a transition using future observations."""
import pytest

from core.behavior_diag import evaluate_strategy_replay
from core.progress import ProgressDAO
from core.research_export import build_validity_summary


@pytest.fixture
def dao(tmp_path):
    obj = ProgressDAO(str(tmp_path / "replay.db"))
    yield obj
    obj.close()


def clock(sec):
    return f"2026-02-03 04:05:{sec:02}"


def submit(d, t, item, ok, *, lang="python", topic="t"):
    pid = f"{lang}/{topic}/{item}"
    ts = clock(t) if isinstance(t, int) else t
    n = d.conn.execute("INSERT INTO attempts(lang,problem_id,code,passed,ts) VALUES(?,?,?,?,?)",
                       (lang,pid,"",int(ok),ts)).lastrowid
    return n,lang,pid,ts


def assess(d, row, conf, *, stamp=None, kind="attempt_telemetry", **extra):
    number,lang,pid,ts = row
    d.emit_event(kind, lang=lang, problem_id=pid, submitted_at=stamp or ts,
                 payload={"attempt_id":number,"confidence":conf,**extra})


def flagged(d):
    return evaluate_strategy_replay(d)["behavior_flagged_next"]


def test_later_failure_does_not_relabel_an_earlier_pass(dao):
    a = submit(dao, 1, "a", True)
    assess(dao, a, "high", passed=True)
    submit(dao, 2, "b", True)
    assert flagged(dao)["total"] == 0
    assess(dao, submit(dao, 3, "a", False), "high", passed=False)
    assert flagged(dao)["total"] == 0
    submit(dao, 4, "b", False)
    assert flagged(dao) == {"passed":0, "total":1, "rate":0.0}


def test_later_success_does_not_erase_a_measured_gap(dao):
    assess(dao,submit(dao,1,"a",False),"high",passed=False)
    submit(dao,2,"b",True)
    assess(dao,submit(dao,3,"a",True),"high",passed=True)
    assert flagged(dao) == {"passed":1,"total":1,"rate":1.0}
    assert build_validity_summary(dao,days=None)["strategy_replay"]["behavior_flagged_next"] == flagged(dao)


@pytest.mark.parametrize("when", [2,3])
def test_post_outcome_assessment_not_visible_before_switch(dao,when):
    a = submit(dao,1,"a",False)
    submit(dao,2,"b",True)
    assess(dao,a,"high",stamp=clock(when),passed=False)
    stats = evaluate_strategy_replay(dao)
    assert stats["behavior_flagged_next"]["total"] == 0
    assert stats["baseline_after_fail"]["total"] == 1
    assert stats["rated_transitions"] == 0


def test_same_source_multiple_assessments_are_cut_at_transition(dao):
    a = submit(dao,1,"a",False)
    assess(dao,a,"low",stamp=clock(1))
    assess(dao,a,"high",stamp=clock(1))
    submit(dao,2,"b",True)
    assess(dao,a,"medium",stamp=clock(3))
    assert flagged(dao)["total"] == 1


def test_legacy_seconds_and_finer_offsets(dao):
    a = submit(dao,clock(1)+".3456789","a",False)
    assess(dao,a,"high",stamp=clock(1))
    submit(dao,"2026-02-03T12:05:01.345679+08:00","b",True)
    assert flagged(dao)["total"] == 1


def test_stale_or_missing_source_not_assigned_to_next_repeat(dao):
    assess(dao,submit(dao,1,"a",False),"high",passed=False)
    submit(dao,2,"a",False)
    submit(dao,3,"b",True)
    result=evaluate_strategy_replay(dao)
    assert result["transitions_total"] == 1 and result["behavior_flagged_next"]["total"] == 0


@pytest.mark.parametrize("wrong", [True, 99, "1", None])
def test_unlinked_payload_never_taints_transition(dao, wrong):
    a = submit(dao,1,"a",False)
    assess(dao,(wrong,*a[1:]),"high",passed=False)
    submit(dao,2,"b",True)
    assert flagged(dao)["total"] == 0


def test_rubric_uncertainty_and_authoritative_attempt_result(dao):
    a=submit(dao,1,"a",True)
    assess(dao,a,"high",kind="self_check_assessed",passed=True,
           rubric_states=["hit","uncertain","hit"],calibration="calibrated")
    b=submit(dao,2,"b",True)
    assess(dao,b,"high",passed=False,calibration="overconfident")
    submit(dao,3,"c",False)
    assert flagged(dao)=={"passed":1,"total":1,"rate":1.0}


def test_topics_languages_invalid_clock_and_sparse_signal(dao):
    submit(dao,"bad","old",True)
    submit(dao,1,"a",False)
    submit(dao,2,"b",True,lang="r")
    submit(dao,3,"b",True,topic="other")
    submit(dao,4,"b",True)
    submit(dao,5,"a",True)
    data=evaluate_strategy_replay(dao,min_samples=2)
    assert data["transitions_total"]==2 and data["sample_sufficient"]
    assert data["invalid_clock_count"]==1 and data["rated_transitions"]==0
    assert "不足" in data["honesty_note"] and "高把握" in data["honesty_note"]


def test_legacy_same_instant_not_ordered_by_row_id_for_replay(dao):
    assess(dao,submit(dao,1,"a",False),"high")
    submit(dao,1,"b",True)
    result=evaluate_strategy_replay(dao)
    assert result["transitions_total"] == 0 and result["ambiguous_transitions"] == 1
