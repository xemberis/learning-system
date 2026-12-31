"""Synthetic model responses exercise the real open-grade API and archive path."""

from collections import OrderedDict
from contextlib import closing
import json

from fastapi.testclient import TestClient
import pytest

from api.app import create_app
from core import ai_review
from core.loader import find_problem
from core.progress import ProgressDAO


QUESTION_ID = "python/22_hr_model/01_logistic_turnover"
ANSWER = "离线合成答复，只用于验证评审结论与反馈来源。"
MODEL_FEEDBACK = "未通过。\n\n- 已说明如何划分训练集和测试集。\n- 建议补充测试集准确率。"


@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "source.db"))
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.setattr("core.judge.ai_disabled", lambda: False)
    monkeypatch.setattr(ai_review, "_feedback_cache", OrderedDict())
    monkeypatch.setattr(ai_review, "_call", lambda *args, **kwargs: pytest.fail("模型必须保持离线"))


def _submissions(client, answer=ANSWER):
    response = client.post("/api/practice/judge", json={
        "lang": "python", "problem_id": QUESTION_ID, "code": answer,
    })
    assert response.status_code == 200
    return response.json()


def test_override_displays_both_sources_across_replay_and_export(monkeypatch, tmp_path):
    prompts = []

    def respond(prompt, system, chain):
        prompts.append(system)
        return json.dumps({"passed": False, "score": 82, "feedback": MODEL_FEEDBACK}), "fixture"

    monkeypatch.setattr(ai_review, "_call_chain", respond)
    history_query = {"lang": "python", "problem_id": QUESTION_ID}
    with TestClient(create_app()) as source:
        result = _submissions(source)
        assert result["passed"] and result["open_grade"]["score"] == 82
        displayed = result["ai_feedback"]
        assert displayed.startswith("**系统最终判定：通过。**")
        assert "82 分" in displayed and "80 分" in displayed
        assert "**AI 原评建议：未通过。**" in displayed
        assert displayed.endswith(MODEL_FEEDBACK)
        assert displayed.count("系统最终判定") == 1
        assert displayed.count(MODEL_FEEDBACK) == 1

        replayed = _submissions(source)
        assert replayed["replayed"] and replayed["passed"]
        assert replayed["ai_feedback"] == displayed
        history = source.get(f"/api/practice/history/{result['attempt_id']}", params=history_query)
        assert history.json()["feedback"] == displayed
        saved = source.get("/api/data/export")
        assert saved.status_code == 200
        assert saved.json()["data"]["attempts"][0]["ai_feedback"] == displayed

    _, lesson = find_problem("python", QUESTION_ID)
    original_grade = ai_review.grade_open_answer("python", lesson.to_dict(), ANSWER)
    assert original_grade["reported_passed"] is False
    assert original_grade["feedback"] == MODEL_FEEDBACK
    assert len(prompts) == 1
    assert "评审建议" in prompts[0] and "平台最终判定" in prompts[0]

    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "target.db"))
    with TestClient(create_app()) as target:
        payload = {"content": saved.text}
        first = target.post("/api/data/import/confirm", json=payload)
        second = target.post("/api/data/import/confirm", json=payload)
        assert first.status_code == second.status_code == 200
        assert not first.json()["duplicate"] and second.json()["duplicate"]
        exported = target.get("/api/data/export").json()["data"]["attempts"]
        assert len(exported) == 1 and exported[0]["ai_feedback"] == displayed
        history = target.get(f"/api/practice/history/{exported[0]['id']}", params=history_query)
        assert history.json()["feedback"] == displayed


@pytest.mark.parametrize("reported,score,flags,expected,reason", [
    (False, 79, {}, False, None),
    (False, 82, {"must_pass_failed": True}, False, None),
    (False, 82, {"needs_review": True}, False, None),
    (False, 82, {"dimensions": [{"status": "uncertain"}]}, False, None),
    (True, 82, {"needs_review": True}, True, None),
    (True, 82, {"must_pass_failed": True}, False, "必达项未满足"),
    (True, 39, {}, False, "低于 40 分"),
])
def test_existing_grade_outcomes_and_only_known_overrides_labelled(
    monkeypatch, reported, score, flags, expected, reason,
):
    grade = {"passed": reported, "score": score, "feedback": MODEL_FEEDBACK, **flags}
    monkeypatch.setattr(ai_review, "_call_chain", lambda *args: (json.dumps(grade), "fixture"))
    with TestClient(create_app()) as client:
        result = _submissions(client)
    assert result["passed"] is expected and result["open_grade"]["score"] == score
    feedback = result["ai_feedback"]
    if reason is None:
        assert feedback == MODEL_FEEDBACK
    else:
        assert feedback.startswith("**系统最终判定：未通过。**")
        assert reason in feedback and "**AI 原评建议：通过。**" in feedback
        assert feedback.endswith(MODEL_FEEDBACK)


def test_legacy_text_without_structured_verdict_retains_original_feedback(monkeypatch):
    monkeypatch.setattr(ai_review, "_call_chain", lambda *args: (MODEL_FEEDBACK, "legacy"))
    with TestClient(create_app()) as client:
        old = _submissions(client)
        replay = _submissions(client)
    assert not old["passed"] and old["open_grade"] is None
    assert old["ai_feedback"] == replay["ai_feedback"] == MODEL_FEEDBACK
    assert replay["replayed"]


def test_existing_saved_result_is_not_reinterpreted_from_its_feedback(monkeypatch, tmp_path):
    monkeypatch.setattr(ai_review, "_call_chain", lambda *args: pytest.fail("旧记录不应重新评分"))
    with closing(ProgressDAO(str(tmp_path / "source.db"))) as db:
        old_id = db.record_attempt("python", QUESTION_ID, ANSWER, True, MODEL_FEEDBACK)

    with TestClient(create_app()) as client:
        replay = _submissions(client)
        assert replay["replayed"] and replay["passed"]
        assert replay["ai_feedback"] == MODEL_FEEDBACK
        [exported] = client.get("/api/data/export").json()["data"]["attempts"]
        assert exported["id"] == old_id and exported["passed"] == 1
        assert exported["ai_feedback"] == MODEL_FEEDBACK
