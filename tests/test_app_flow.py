"""AppTest 端到端回归：真实跑 app.py，验证交互流程（不碰真实 progress.db）。

较慢（每个用例几秒），但能抓住 fake-st 单测抓不到的 widget 状态类 bug：
例如带 key 的编辑器在「重置」后因 widget 状态优先级而被旧值覆盖。
"""
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

pytest.importorskip("streamlit.testing")
from streamlit.testing.v1 import AppTest  # noqa: E402

from core.loader import load_language  # noqa: E402
from core.paths import get_milestone_topics_flat, load_path  # noqa: E402
from core.progress import ProgressDAO  # noqa: E402


def _app(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "flow.db"))
    return AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)


def _goto_language(at):
    at.session_state["route"] = "language"
    at.session_state["selected_lang"] = "python"
    at.session_state["selected_topic_idx"] = 0
    at.session_state["selected_problem_idx"] = 0
    at.run()
    assert not at.exception


PID = "python/01_hello_and_vars/01_hello_world"
CK = "code::" + PID


def test_home_shows_full_review_counts_and_opens_queue(tmp_path, monkeypatch):
    problems = [p for topic in load_language("python") for p in topic.problems][:9]
    db = ProgressDAO(str(tmp_path / "flow.db"))
    try:
        for i, problem in enumerate(problems):
            db.record_attempt_and_status("python", problem.id, "", i != 0, "", update_review=True)
        # Make eight schedules due today; leave another solved question in the future.
        # The first question is both due and wrong, as a failed review becomes due tomorrow.
        with db.conn:
            db.conn.executemany(
                "UPDATE review_state SET next_due_date=? WHERE lang='python' AND problem_id=?",
                [(date.today().isoformat(), problem.id) for problem in problems[:8]],
            )
    finally:
        db.close()

    at = _app(tmp_path, monkeypatch).run()
    assert not at.exception
    card = next(m.value for m in at.markdown if m.value.startswith("### 今日复习"))
    assert "到期复习 7 道 · 错题 1 道" in card, card
    assert "题待复习" not in card  # Do not sum overlapping queues as distinct questions.

    at.button(key="home_review").click().run()
    assert not at.exception
    assert at.session_state["route"] == "mistakes"
    assert any("到期复习 7 道" in m.value for m in at.markdown)
    wrong_pid = problems[0].id
    assert not any(b.key == f"review_python_{wrong_pid}" for b in at.button)
    at.button(key=f"redo_{wrong_pid}").click().run()
    assert not at.exception
    assert at.session_state["route"] == "language"
    assert f"code::{wrong_pid}" in at.session_state


def test_open_answer_outage_can_retry_unchanged_and_counts_only_once(tmp_path, monkeypatch, mock_ai_transport):
    lang = "agent_dev"
    topics = load_language(lang)
    topic_idx, problem_idx = next(
        (i, j) for i, topic in enumerate(topics) for j, p in enumerate(topic.problems)
        if p.judge_mode == "ai_open"
    )
    pid = topics[topic_idx].problems[problem_idx].id
    answer = "这是用于测试原样重试的回答。"
    submitted = []

    def grade(_lang, _problem, text):
        submitted.append(text)
        if len(submitted) == 1:
            return {"passed": False, "score": None, "feedback": "AI 评判暂时不可用", "llm_ok": False}
        return {"passed": True, "score": 90, "feedback": "内容准确", "llm_ok": True}

    monkeypatch.setattr("core.judge.grade_open_answer", grade)
    at = _app(tmp_path, monkeypatch)
    at.session_state["route"] = "language"
    at.session_state["selected_lang"] = lang
    at.session_state["selected_topic_idx"] = topic_idx
    at.session_state["selected_problem_idx"] = problem_idx
    at.run()
    editor = f"editor_{pid}_0"
    submit = f"run_{pid}"
    at.text_area(key=editor).set_value(answer).run()

    at.button(key=submit).click().run().run()
    assert not at.exception
    assert submitted == [answer]
    assert at.text_area(key=editor).value == answer
    assert not at.button(key=submit).disabled
    assert any("判题结果未记录" in w.value for w in at.warning)
    assert not any("<b>未通过</b>" in m.value for m in at.markdown)
    db = ProgressDAO(str(tmp_path / "flow.db"))
    try:
        assert db.get_status(lang, pid) == "unseen"
        assert db.conn.execute("SELECT COUNT(*) FROM attempts").fetchone() == (0,)

        at.button(key=submit).click().run().run()
        assert not at.exception
        assert submitted == [answer, answer]
        assert at.button(key=submit).disabled
        assert db.get_status(lang, pid) == "solved"
        assert db.conn.execute("SELECT code, passed FROM attempts").fetchall() == [(answer, 1)]
    finally:
        db.close()


def test_reset_button_remounts_editor_and_restores_starter(tmp_path, monkeypatch):
    at = _app(tmp_path, monkeypatch)
    at.run()
    _goto_language(at)
    assert CK in at.session_state

    starter = at.session_state[CK]
    # 模拟用户打字：编辑器 widget 状态（epoch 0）与 code:: 状态都被写
    at.session_state[CK] = "print('user typed this')"
    at.session_state["editor_" + PID + "_0"] = "print('user typed this')"
    at.run()
    assert at.session_state[CK] == "print('user typed this')"

    # 点击重置 → starter 恢复 + epoch 递增（编辑器重建）
    at.button(key="reset_" + PID).click().run()
    assert not at.exception
    assert at.session_state[CK] == starter
    assert at.session_state["editor_epoch::" + PID] == 1


@pytest.mark.parametrize("draft", ['# keep this last edit\nprint("hi")', ""])
def test_edit_sent_with_navigation_is_preserved_in_session(tmp_path, monkeypatch, draft):
    # Exercise the real app and Streamlit text editor fallback, not direct state injection.
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)
    at = _app(tmp_path, monkeypatch).run()
    at.button(key="enter_python").click().run()
    editor = f"editor_{PID}_0"
    # Editing and clicking away may send the editor value and navigation in the same batch.
    at.text_area(key=editor).set_value(draft)
    at.button(key="back_home_python").click().run()
    assert not at.exception
    assert at.session_state["route"] == "home"

    at.button(key="enter_python").click().run()
    assert not at.exception
    assert at.text_area(key=editor).value == draft


def test_failed_first_answer_offers_review_from_home(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_SECURITY_MODE", "local_only")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)
    monkeypatch.setattr("core.judge.review", lambda *args: "合成点评")
    at = _app(tmp_path, monkeypatch).run()
    assert at.button(key="home_diag")  # Fresh learners still get onboarding.

    at.button(key="enter_python").click().run()
    at.text_area(key=f"editor_{PID}_0").set_value("print('synthetic wrong answer')").run()
    at.button(key=f"run_{PID}").click().run()
    assert not at.exception
    at.button(key="back_home_python").click().run()
    assert not at.exception
    assert not any(b.key == "home_diag" for b in at.button)
    assert any("到期复习 0 道 · 错题 1 道" in m.value for m in at.markdown)

    at.button(key="home_review").click().run()
    at.button(key=f"redo_{PID}").click().run()
    assert not at.exception
    assert at.session_state["route"] == "language"
    assert at.text_area(key=f"editor_{PID}_0").value == "print('synthetic wrong answer')"


def test_wrong_history_can_seed_redo_without_overwriting_draft(tmp_path, monkeypatch):
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)
    latest = '# previous failed try\nprint("still wrong")\n'
    draft = '# new approach\nprint("Hello, World!")'
    db = ProgressDAO(str(tmp_path / "flow.db"))
    try:
        db.record_attempt_and_status("python", PID, 'print("older attempt")', False, "")
        db.record_attempt_and_status("python", PID, latest, False, "")
    finally:
        db.close()

    at = _app(tmp_path, monkeypatch).run()
    at.button(key="home_review").click().run()
    at.button(key=f"redo_{PID}").click().run()
    assert not at.exception
    editor = f"editor_{PID}_0"
    assert at.text_area(key=editor).value not in (latest, 'print("older attempt")')

    at.button(key="back_home_python").click().run()
    synthetic_variant = {"id": f"AI_VARIANT::{PID}", "title": "Synthetic variant"}
    at.session_state["ai_variants"] = {PID: synthetic_variant}
    at.button(key="home_review").click().run()
    at.button(key=f"redo_from_attempt_python_{PID}").click().run()
    assert not at.exception
    assert at.text_area(key=editor).value == latest
    assert at.session_state["ai_variants"][PID] == synthetic_variant
    at.text_area(key=editor).set_value(draft).run()

    at.button(key="back_home_python").click().run()
    at.button(key="home_review").click().run()
    at.button(key=f"redo_from_attempt_python_{PID}").click().run()
    assert not at.exception
    assert at.text_area(key=editor).value == draft
    assert any("已保留当前草稿" in i.value for i in at.info)

    db = ProgressDAO(str(tmp_path / "flow.db"))
    try:
        assert db.attempt_count("python", PID) == 2
    finally:
        db.close()


@pytest.mark.parametrize("queue, button_prefix, next_label", [
    ("wrong", "redo_", "下一道错题 →"),
    ("due", "review_python_", "复习下一题 →"),
])
def test_passing_review_offers_next_live_task_and_keeps_result(tmp_path, monkeypatch, queue, button_prefix, next_label):
    monkeypatch.setenv("RUNNER_SECURITY_MODE", "local_only")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)
    monkeypatch.setattr("core.judge.review", lambda *args: "合成点评")
    next_pid = "python/01_hello_and_vars/02_a_plus_b"
    missing_pid = "python/01_hello_and_vars/removed_fixture"
    db = ProgressDAO(str(tmp_path / "flow.db"))
    try:
        for pid in (PID, next_pid, missing_pid):
            db.record_attempt_and_status("python", pid, "synthetic seed", queue == "due", "", update_review=True)
        with db.conn:
            db.conn.execute("UPDATE review_state SET next_due_date='2000-01-02'")
            db.conn.execute("UPDATE review_state SET next_due_date='2000-01-01' WHERE problem_id=?", (missing_pid,))
            db.conn.execute("UPDATE problems_status SET last_attempt_ts='2000-01-02' WHERE problem_id=?", (missing_pid,))
            db.conn.execute("UPDATE problems_status SET last_attempt_ts='2000-01-01' WHERE problem_id<>?", (missing_pid,))
    finally:
        db.close()

    at = _app(tmp_path, monkeypatch).run()
    at.button(key="home_review").click().run()
    at.button(key=button_prefix + PID).click().run()

    at.text_area(key=f"editor_{PID}_0").set_value('print("Hello, World!")').run()
    at.button(key=f"run_{PID}").click().run()
    assert not at.exception
    assert at.session_state["route"] == "language"
    assert at.text_area(key=f"editor_{PID}_0").value == 'print("Hello, World!")'
    assert any("<b>通过！</b>" in m.value for m in at.markdown)
    assert any("计算 a + b" in c.value for c in at.caption)
    assert not any(b.key and b.key.startswith("practice_next_") for b in at.button)
    next(b for b in at.button if b.label == next_label).click().run()
    assert at.text_area(key=f"editor_{next_pid}_0").value

    at.text_area(key=f"editor_{next_pid}_0").set_value("print(3 + 5)").run()
    at.button(key=f"run_{next_pid}").click().run()
    assert not at.exception
    assert not any(b.label == next_label for b in at.button)
    next(b for b in at.button if b.label == "返回错题与复习").click().run()
    assert not at.exception
    assert at.session_state["route"] == "mistakes"
    assert "review_target" not in at.session_state


def test_mixed_review_alternates_due_and_wrong_within_chosen_language(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_SECURITY_MODE", "local_only")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)
    monkeypatch.setattr("core.judge.review", lambda *args: "合成点评")
    ordered = [
        (PID, True, 'print("Hello, World!")'),
        ("python/01_hello_and_vars/02_a_plus_b", False, "print(8)"),
        ("python/01_hello_and_vars/03_greeting_var", True, 'print("Hello, Python!")'),
        ("python/01_hello_and_vars/04_math_var", False, "print(7)\nprint(12)"),
    ]
    db = ProgressDAO(str(tmp_path / "flow.db"))
    try:
        for i, (pid, due, _) in enumerate(ordered):
            db.record_attempt_and_status("python", pid, "synthetic", due, "", update_review=True)
            with db.conn:
                db.conn.execute("UPDATE review_state SET next_due_date=? WHERE problem_id=?", (f"2000-01-0{i+2}", pid))
                db.conn.execute("UPDATE problems_status SET last_attempt_ts=? WHERE problem_id=?", (f"2000-02-0{8-i}", pid))
        sql_due = "sql/01_select_where/01_select_all"
        sql_wrong = "sql/01_select_where/02_score_filter"
        db.record_attempt_and_status("sql", sql_due, "synthetic", True, "", update_review=True)
        db.record_attempt_and_status("sql", sql_wrong, "synthetic", False, "", update_review=True)
        with db.conn:
            db.conn.execute("UPDATE review_state SET next_due_date='2000-01-01' WHERE lang='sql'")
    finally:
        db.close()

    at = _app(tmp_path, monkeypatch).run()
    at.button(key="home_review").click().run()
    scope = at.selectbox(key="mixed_review_language")
    assert scope.value == "all"
    scope.select("python").run()
    at.button(key="start_mixed_review").click().run()
    for i, (pid, _, answer) in enumerate(ordered):
        assert not at.exception
        assert at.session_state["selected_lang"] == "python"
        at.text_area(key=f"editor_{pid}_0").set_value(answer).run()
        at.button(key=f"run_{pid}").click().run()
        assert not at.exception
        assert any("<b>通过！</b>" in m.value for m in at.markdown)
        next_steps = [b for b in at.button if b.label == "继续混合复习 →"]
        if i < len(ordered) - 1:
            assert len(next_steps) == 1
            next_steps[0].click().run()
        else:
            assert not next_steps  # SQL still has two tasks, but is outside this session.
            at.button(key="back_to_review_queue").click().run()
    assert at.session_state["route"] == "mistakes"
    assert at.selectbox(key="mixed_review_language").value == "python"
    assert any(b.key == f"review_sql_{sql_due}" for b in at.button)
    assert any(b.key == f"redo_{sql_wrong}" for b in at.button)


def test_diagnostic_skip_navigates_to_paths(tmp_path, monkeypatch):
    at = _app(tmp_path, monkeypatch)
    at.run()
    at.session_state["route"] = "diagnostic"
    at.run()
    assert not at.exception

    # 点击「跳过诊断」→ 应去 paths（回归：曾写错成 session_state.page）
    skip = [b for b in at.button if b.label == "跳过诊断"]
    assert skip, "跳过诊断按钮应存在"
    skip[0].click().run()
    assert not at.exception
    assert at.session_state["route"] == "paths"


def test_practice_continues_inside_topic_then_marks_completion(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_SECURITY_MODE", "local_only")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)
    monkeypatch.setattr("core.judge.review", lambda *args: "合成点评")
    second = "python/01_hello_and_vars/02_a_plus_b"
    third = "python/01_hello_and_vars/03_greeting_var"
    topic = next(t for t in load_language("python") if t.slug == "01_hello_and_vars")
    db = ProgressDAO(str(tmp_path / "flow.db"))
    try:
        for problem in topic.problems:
            if problem.id not in (PID, third):
                db.record_attempt_and_status("python", problem.id, "synthetic seed", True, "")

        at = _app(tmp_path, monkeypatch).run()
        at.button(key="enter_python").click().run()
        at.text_area(key=f"editor_{PID}_0").set_value('print("Hello, World!")').run()
        at.button(key=f"run_{PID}").click().run()
        assert not at.exception
        assert at.session_state["selected_problem_idx"] == 0  # No automatic jump; keep this result.
        assert any("<b>通过！</b>" in m.value for m in at.markdown)
        assert not any(b.key == f"practice_next_{second}" for b in at.button)
        at.button(key=f"practice_next_{third}").click().run()
        assert at.session_state["selected_problem_idx"] == 2

        db.record_attempt_and_status("python", PID, "synthetic newer wrong", False, "")
        at.text_area(key=f"editor_{third}_0").set_value('print("Hello, Python!")').run()
        at.button(key=f"run_{third}").click().run()
        assert not at.exception
        assert at.button(key=f"practice_next_{PID}").label == "补做本专题 →"
        at.button(key=f"practice_next_{PID}").click().run()
        at.text_area(key=f"editor_{PID}_0").set_value("print('Hello, World!')").run()
        at.button(key=f"run_{PID}").click().run()
        assert not at.exception
        assert any("本专题全部通过" in c.value for c in at.caption)
        assert not any(b.key and b.key.startswith("practice_next_") for b in at.button)
    finally:
        db.close()


def test_repeated_misses_link_exact_problem_and_open_lesson(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_SECURITY_MODE", "local_only")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)
    monkeypatch.setattr("core.judge.review", lambda *args: "合成点评")
    stuck = "python/01_hello_and_vars/02_a_plus_b"
    resolved = "python/01_hello_and_vars/03_greeting_var"
    db = ProgressDAO(str(tmp_path / "flow.db"))
    try:
        for pid, outcomes in ((PID, [False, False, True, False]),
                              (stuck, [False, True, False, False]),
                              (resolved, [False, False, True])):
            for i, passed in enumerate(outcomes):
                db.record_attempt_and_status("python", pid, f"synthetic #{i}", passed, "")
    finally:
        db.close()

    at = _app(tmp_path, monkeypatch).run()
    at.button(key="home_review").click().run()
    assert not at.exception
    action = f"stuck_python_{stuck}"
    assert {b.key for b in at.button if b.key and b.key.startswith("stuck_")} == {action}
    assert any("计算 a + b" in c.value and "连续未通过 2 次" in c.value for c in at.caption)
    at.button(key=action).click().run()
    assert not at.exception
    assert at.session_state["selected_problem_idx"] == 1
    lesson = next(e for e in at.expander if "知识点讲解" in e.label)
    assert lesson.proto.expanded

    at.text_area(key=f"editor_{stuck}_0").set_value("print(8)").run()
    at.button(key=f"run_{stuck}").click().run()
    assert not at.exception
    at.button(key="back_to_review_queue").click().run()
    assert not at.exception
    assert not any(b.key == action for b in at.button)


def test_path_milestone_continues_from_next_unpassed_problem(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_SECURITY_MODE", "local_only")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)
    monkeypatch.setattr("core.judge.review", lambda *args: "合成点评")
    wrong_pid = "python/01_hello_and_vars/02_a_plus_b"
    third_pid = "python/01_hello_and_vars/03_greeting_var"
    path_button = "home_path_people_analytics"
    prefix = "milestone_next_people_analytics_m1_python_"
    db = ProgressDAO(str(tmp_path / "flow.db"))
    try:
        db.record_attempt_and_status("python", PID, "synthetic seed", True, "")
        db.record_attempt_and_status("python", wrong_pid, "synthetic seed", False, "")
    finally:
        db.close()

    at = _app(tmp_path, monkeypatch).run()
    at.button(key=path_button).click().run()
    assert not at.exception
    assert any("计算 a + b" in c.value for c in at.caption)
    assert at.button(key=prefix + wrong_pid).label == "重做这道题 →"
    at.button(key=prefix + wrong_pid).click().run()
    assert not at.exception
    assert at.session_state["selected_problem_idx"] == 1
    at.text_area(key=f"editor_{wrong_pid}_0").set_value("print(3 + 5)").run()
    at.button(key=f"run_{wrong_pid}").click().run()
    assert any("<b>通过！</b>" in m.value for m in at.markdown)

    at.button(key="back_home_python").click().run()
    at.button(key=path_button).click().run()
    assert not at.exception
    assert not any(b.key == prefix + wrong_pid for b in at.button)
    assert at.button(key=prefix + third_pid).label == "开始下一题 →"
    at.button(key=prefix + third_pid).click().run()
    assert not at.exception
    assert at.session_state["selected_problem_idx"] == 2

    # The same milestone loses its next-task button only after all its exercises pass.
    first_milestone = load_path("people_analytics").milestones[0]
    db = ProgressDAO(str(tmp_path / "flow.db"))
    try:
        for lang, slug in get_milestone_topics_flat(first_milestone):
            topic = next(t for t in load_language(lang) if t.slug == slug)
            for problem in topic.problems:
                db.record_attempt_and_status(lang, problem.id, "synthetic completion", True, "")
    finally:
        db.close()
    at.button(key="back_home_python").click().run()
    at.button(key=path_button).click().run()
    assert not at.exception
    assert not any(b.key and b.key.startswith(prefix) for b in at.button)
    assert at.button(key="goto_people_analytics_m1_python_01_hello_and_vars")


def test_path_topic_shows_title_and_returns_to_same_milestone(tmp_path, monkeypatch):
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)
    at = _app(tmp_path, monkeypatch).run()
    at.button(key="home_path_people_analytics").click().run()
    topic = load_language("python")[0]
    key = f"goto_people_analytics_m1_python_{topic.slug}"
    assert topic.title in at.button(key=key).label
    at.button(key=key).click().run()
    assert not at.exception
    assert at.session_state["_practice_return_target"].milestone_id == "m1"
    assert at.session_state["selected_problem_idx"] == 0
    at.button(key="back_path_detail").click().run()
    assert not at.exception
    assert at.session_state["route"] == "path_detail"
    assert at.session_state["selected_path_id"] == "people_analytics"
    assert at.button(key=key)


def test_weak_topic_practice_navigates_via_selection(tmp_path, monkeypatch):
    """错题本「弱项专练 → 练习」必须走统一导航（回归：曾写 lang/topic 无效键）。"""
    db = ProgressDAO(str(tmp_path / "flow.db"))
    try:
        db.mark_status("python", PID, "wrong")
    finally:
        db.close()

    at = _app(tmp_path, monkeypatch)
    at.run()
    at.session_state["route"] = "mistakes"
    at.run()
    assert not at.exception

    btn = [b for b in at.button if b.label == "练习 →"]
    assert btn, "弱项专练应有练习按钮"
    btn[0].click().run()
    assert not at.exception
    assert at.session_state["route"] == "language"
    assert at.session_state["selected_lang"] == "python"
    # selection 已被语言页消费（pop），最终落在正确的 topic 索引上
    assert at.session_state["selected_topic_idx"] == 0
    assert "selection" not in dict(at.session_state.filtered_state)
