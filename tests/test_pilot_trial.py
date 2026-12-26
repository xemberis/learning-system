"""First-batch cases and UI, without real grades or external inference."""
from datetime import datetime, timedelta, timezone
import json

import pytest
from streamlit.testing.v1 import AppTest

from core.judge import judge
from core.loader import load_language, find_problem
from core.progress import ProgressDAO
from core.self_check import assess, exercise_page, freeze_answer, save_check


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "pilot.db"))
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    dao = ProgressDAO()
    yield dao
    dao.close()


def items():
    return [p for t in load_language("agent_dev") for p in t.problems if "本机试学" in p.tags]


def test_pilot_scope():
    from ui.components import ALL_LANGS
    assert set(ALL_LANGS) == {"python", "sql", "r", "agent_dev"}
    assert not load_language("cpp")
    assert len(items()) == 18
    assert sum(p.judge_mode == "run" for p in items()) == 4
    assert sum("transfer" in (p.checkpoint or {}) for p in items()) == 3


@pytest.mark.parametrize("p", [p for p in items() if p.judge_mode == "run"], ids=lambda p:p.id)
def test_pilot_runnable_reference_and_fixed_answer(db, p, monkeypatch):
    monkeypatch.delenv("LS_AI_OFFLINE")
    monkeypatch.setattr("core.judge.review", lambda *a, **kw: pytest.fail("unexpected AI use"))
    assert len(p.tests) >= 3
    assert not judge("agent_dev", p, "print(" + repr(p.expected_output) + ")", dao=db).passed
    result = judge("agent_dev", p, p.reference_answer, dao=db)
    assert result.passed and result.test_count == len(p.tests), result.diff_hint


@pytest.mark.parametrize("p", [p for p in items() if p.judge_mode == "self_check"], ids=lambda p:p.id)
def test_checkpoints_and_frozen_evidence(db, p):
    topic, _ = find_problem("agent_dev", p.id)
    page, phase, _ = exercise_page(p, topic, db)
    expected = page["correct"]
    with pytest.raises(ValueError):
        freeze_answer(db, p.id, phase, expected, " ")
    a = freeze_answer(db, p.id, phase, expected, "初始判断")
    assert assess(page, a, [True,True,False])[:2] == (True, 8)
    assert not assess(page, a, [False,True,True])[0]
    b = freeze_answer(db, p.id, phase, (expected+1)%3, "不同答案")
    assert not assess(page, b, [True]*3)[0]
    assert json.loads(db.get_meta(f"pilot:first:{phase}:{p.id}"))["reason"] == "初始判断"
    if phase == "preview":
        with pytest.raises(ValueError):
            save_check(db, p, page, phase, a, [True]*3)
        assert db.attempt_count("agent_dev", p.id) == 0
        stamp = datetime.now(timezone.utc) - timedelta(hours=48)
        for prev in topic.problems[:-1]:
            db.record_judgement("agent_dev", prev.id, "模拟", True, "", False, 2, dedup_minutes=0,
                                 rubric=None, submitted_at=stamp.strftime("%Y-%m-%d %H:%M:%S"))
        end = stamp.replace(microsecond=0) + timedelta(hours=48)
        assert exercise_page(p, topic, db, end - timedelta(seconds=1))[1] == "preview"
        page, phase, _ = exercise_page(p, topic, db, end)
        assert phase == "transfer" and page["statement"] != p.statement
        a = freeze_answer(db, p.id, phase, page["correct"], "复测作答")
    result = save_check(db, p, page, phase, a, [True]*3)
    assert result.passed and "自评 10/10" in result.ai_feedback
    assert save_check(db, p, page, phase, a, [True]*3).replayed
    assert db.attempt_count("agent_dev", p.id) == 1
    assert not db.conn.execute("SELECT COUNT(*) FROM rubric_scores").fetchone()[0]


def test_home_first_answer_continue_and_return(db):
    app = AppTest.from_file("app.py", default_timeout=30).run()
    assert not app.exception
    app.button(key="pilot_start").click().run()
    pid = "agent_dev/14_api_json/a01"
    app.button(key="milestone_next_ai_product_api_json_agent_dev_" + pid).click().run()
    assert not app.exception
    slot = "pilot:practice:" + pid
    assert all("用作答编号 T9" not in x.value for x in app.markdown)
    app.radio(key=slot+":pick").set_value("作答 T9")
    app.text_area(key=slot+":text").set_value("T9 代表一次主动作答，补发请求号变化。")
    app.button(key=slot+":lock").click().run()
    assert not app.exception
    assert db.attempt_count("agent_dev",pid) == 0
    assert any("用作答编号 T9" in x.value for x in app.markdown)
    mark_keys = [r.key for r in app.radio if r.key.startswith(slot + ":mark:")]
    assert len(mark_keys) == 3
    for i, key in enumerate(mark_keys[:2], 1):
        app.radio(key=key).set_value("已写到").run()
        assert any(f"自评 {4 + i * 2}/10" in x.value for x in app.caption)
    app.button(key=slot+":save").click().run()
    assert not app.exception
    assert db.attempt_count("agent_dev",pid) == 1
    reopened = AppTest.from_file("app.py", default_timeout=30)
    reopened.query_params["trial"] = "api"
    reopened.run()
    assert not reopened.exception
    assert not any(b.key == slot + ":recall" for b in reopened.button)
    assert any("自评 8/10" in x.value for x in reopened.markdown)
    app.button(key="milestone_next_ai_product_api_json_agent_dev_agent_dev/14_api_json/a02").click().run()
    assert not app.exception
    assert app.session_state["selected_problem_idx"] == 1
    app.button(key="back_path_detail").click().run()
    assert "1/8" in app.expander[0].label


def test_new_answer_with_same_text_and_late_replay(db):
    topic, problem = find_problem("agent_dev", "agent_dev/14_api_json/a01")
    page, phase, _ = exercise_page(problem, topic, db)
    def lock():
        return freeze_answer(db, problem.id, phase, page["correct"], "相同依据")
    a = lock()
    assert not save_check(db, problem, page, phase, a, [False]*3).passed
    assert save_check(db, problem, page, phase, lock(), [True]*3).passed
    old = save_check(db, problem, page, phase, a, [True]*3)
    assert old.replayed and not old.passed
    assert db.attempt_count("agent_dev", problem.id) == 2


@pytest.mark.parametrize("section, title", [
    ("api", "A01"), ("retry", "B01"), ("rubric", "E05"),
])
def test_trial_links_keep_path_and_offline(db, section, title, monkeypatch):
    monkeypatch.delenv("LS_AI_OFFLINE")
    app = AppTest.from_file("app.py", default_timeout=30)
    app.query_params["trial"] = section
    app.run()
    assert not app.exception
    assert app.session_state["pause_ai"]
    assert title in app.selectbox(key=next(b.key for b in app.selectbox
                                          if b.key.startswith("problem_select_"))).options[0]
    app.button(key="back_path_detail").click().run()
    assert not app.exception
    assert app.session_state["route"] == "path_detail"
    assert app.session_state["selected_path_id"] == "ai_product"
