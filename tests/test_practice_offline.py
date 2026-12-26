"""离线练习使用独立进度库，不运行模型脚本。"""
from contextlib import closing
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import ai_generate, ai_review, judge
from core.loader import load_language
from core.progress import ProgressDAO


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    path = str(tmp_path / "practice.db")
    monkeypatch.setenv("LS_PROGRESS_DB", path)
    monkeypatch.setenv("RUNNER_SECURITY_MODE", "local_only")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.delenv("LS_AI_OFFLINE", raising=False)
    monkeypatch.setattr("ui.components._ACE_LOADED", True)
    monkeypatch.setattr("ui.components._HAS_ACE", False)
    with closing(ProgressDAO(path)) as db:
        yield db


def _start(lang, i=0, j=0):
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=45)
    at.session_state["route"] = "language"
    at.session_state["selected_lang"] = lang
    at.session_state["selected_topic_idx"] = i
    at.session_state["selected_problem_idx"] = j
    at.run()
    assert not at.exception
    return at


def test_session_pause_and_resume_preserve_progress_and_code(isolated, monkeypatch):
    calls = []
    monkeypatch.setattr(judge, "review", lambda *args: calls.append(args[2]) or "测试点评")
    pid = "python/01_hello_and_vars/01_hello_world"
    at = _start("python")
    at.toggle(key="pause_ai").set_value(True).run()
    assert not any(btn.key in {f"gen_{pid}", f"preask_{pid}"} for btn in at.button)
    at.text_area(key=f"editor_{pid}_0").set_value("print(unknown)").run()
    at.button(key=f"run_{pid}").click().run()
    assert not at.exception
    assert not calls
    assert any("未请求 AI" in c.value and "离线提示" in c.value for c in at.caption)
    assert isolated.get_status("python", pid) == "wrong"
    at.toggle(key="pause_ai").set_value(False).run()
    assert at.text_area(key=f"editor_{pid}_0").value == "print(unknown)"
    at.text_area(key=f"editor_{pid}_0").set_value("print('Hello, World!')").run()
    at.button(key=f"run_{pid}").click().run()
    assert not at.exception
    assert calls == ["print('Hello, World!')"]
    assert isolated.get_status("python", pid) == "solved"
    assert isolated.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 2


def test_spacing_tip_passes_without_ai_and_survives_replay(isolated, monkeypatch):
    monkeypatch.setattr(judge, "review", lambda *a: pytest.fail("格式提示不需要请求模型"))
    pid = "python/01_hello_and_vars/01_hello_world"
    for replay in (False, True):
        at = _start("python")
        at.text_area(key=f"editor_{pid}_0").set_value('print("Hello,World!")').run()
        at.button(key=f"run_{pid}").click().run()
        assert not at.exception
        assert any("没有重新运行" in m.value for m in at.info) is replay
        assert any("通过！" in m.value and "逗号后少了一个空格" in m.value for m in at.markdown)
        assert not any("AI 老师点评" in m.value for m in at.markdown)
    assert isolated.get_status("python", pid) == "solved"
    assert isolated.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 1
    at.text_area(key=f"editor_{pid}_0").set_value('print("Hello,world!")').run()
    at.button(key=f"run_{pid}").click().run()
    assert not at.exception
    assert any("verdict near" in m.value and "大小写" in m.value for m in at.markdown)
    assert isolated.get_status("python", pid) == "wrong"


def test_spacing_rejudges_old_miss_after_window(isolated, monkeypatch):
    monkeypatch.setattr(judge, "review", lambda *a: pytest.fail("不应请求模型"))
    p = load_language("python")[0].problems[0]
    code = 'print("Hello,World!")'
    isolated.record_judgement("python", p.id, code, False, "旧规则", True, 1,
                              dedup_minutes=0, rubric=None, submitted_at="2020-01-01 00:00:00")
    result = judge.judge("python", p, code, isolated)
    assert result.passed and not result.replayed
    assert result.actual_display == "Hello,World!" and result.expected_display == "Hello, World!"
    assert isolated.get_status("python", p.id) == "solved"
    assert not isolated.list_mistakes()
    assert isolated.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 2


def test_pause_survives_sidebar_navigation(isolated):
    at = _start("python")
    at.toggle(key="pause_ai").set_value(True).run()
    for lang in ("sql", "python"):
        at.button(key=f"side_{lang}").click().run()
        assert not at.exception and at.session_state["selected_lang"] == lang
        assert at.toggle(key="pause_ai").value is True
        assert any("仅本机判题" in c.value for c in at.caption)
        assert not any((b.key or "").startswith("gen_") for b in at.button)


def test_env_disables_model_entry_points_and_open_scoring(isolated, monkeypatch):
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    lang = "agent_dev"
    i, j, p = next((i, j, p) for i, topic in enumerate(load_language(lang))
                   for j, p in enumerate(topic.problems) if p.judge_mode == "ai_open")
    at = _start(lang, i, j)
    assert not any(toggle.key == "pause_ai" for toggle in at.toggle)
    assert at.toggle(key=f"history_show_{p.id}").value is False
    assert at.button(key=f"run_{p.id}").disabled
    assert any(btn.key == f"draft_save_{p.id}" for btn in at.button)
    monkeypatch.setattr(ai_review.subprocess, "run", lambda *a, **kw: pytest.fail("禁止启动模型"))
    assert ai_review._call("test", "test") == ""
    assert ai_generate.generate_variant("python", {}) is None
    monkeypatch.setattr(judge, "grade_open_answer", lambda *a: pytest.fail("禁止发起评分"))
    result = judge.judge(lang, p, "当前回答", isolated)
    assert result.retryable and "未提交" in result.ai_feedback
    assert isolated.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 0


def test_sql_sample_data_and_order_feedback(isolated, monkeypatch):
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.setattr(judge, "review", lambda *args: pytest.fail("禁止发起点评"))
    p = load_language("sql")[0].problems[0]
    at = _start("sql")
    assert any("CREATE TABLE students" in item.value for item in at.code)
    for suffix, expected in [("", "wrong"), (" ORDER BY id", "solved")]:
        at.text_area(key=f"editor_{p.id}_0").set_value(p.starter_code + "SELECT * FROM students" + suffix).run()
        at.button(key=f"run_{p.id}").click().run()
        assert not at.exception
        assert isolated.get_status("sql", p.id) == expected
        if not suffix:
            assert any("最外层查询加上 ORDER BY" in c.value for c in at.caption)


def test_unavailable_model_preserves_actionable_guidance(isolated, monkeypatch):
    monkeypatch.setattr(judge, "review", lambda *a: "AI 点评暂时不可用。\n\n离线提示：检查变量名")
    p = load_language("python")[0].problems[0]
    at = _start("python")
    at.text_area(key=f"editor_{p.id}_0").set_value("print(x)").run()
    at.button(key=f"run_{p.id}").click().run()
    assert not at.exception
    assert any("离线提示：检查变量名" in w.value for w in at.warning)
