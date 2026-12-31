"""Local self-check & 48h delayed transfer endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from api.deps import get_dao
from api.schemas import SelfCheckLockRequest, SelfCheckSubmitRequest
from core.config import is_public_deploy
from core.loader import find_problem
from core.metacognition import content_version_hash, normalize_rubric_marks
from core.progress import ProgressDAO
from core.self_check import assess, exercise_page, freeze_answer, initial_page, record_preview_event, save_check

router = APIRouter(prefix="/api/self-check", tags=["self_check"])


@router.post("/lock")
def lock_self_check(body: SelfCheckLockRequest, dao: ProgressDAO = Depends(get_dao)):
    if is_public_deploy():
        raise HTTPException(status_code=403, detail="公开部署模式仅展示题面")
    topic, problem = find_problem("agent_dev", body.problem_id)
    if not topic or not problem or problem.judge_mode != "self_check":
        raise HTTPException(status_code=404, detail="自评题目不存在")
    page, actual_phase, _due = exercise_page(problem, topic, dao)
    if body.phase != actual_phase:
        raise HTTPException(status_code=409, detail=f"当前阶段已变更为 {actual_phase}，请刷新题面")
    try:
        answer = freeze_answer(
            dao,
            problem.id,
            actual_phase,
            body.choice,
            body.reason,
            confidence=body.confidence,
            evidence_quote=body.evidence_quote,
            duration_sec=body.duration_sec,
            rubric_version=body.rubric_version or content_version_hash(page),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "answer": answer,
        "phase": actual_phase,
        "choice_correct": answer["choice"] == page["correct"],
        "correct_index": page["correct"],
        "correct_option": page["options"][page["correct"]],
        "reference_answer": page["reference_answer"],
        "rubric": page["rubric"],
    }


@router.post("/submit")
def submit_self_check(body: SelfCheckSubmitRequest, dao: ProgressDAO = Depends(get_dao)):
    if is_public_deploy():
        raise HTTPException(status_code=403, detail="公开部署模式不保存自评结果")
    topic, problem = find_problem("agent_dev", body.problem_id)
    if not topic or not problem or problem.judge_mode != "self_check":
        raise HTTPException(status_code=404, detail="自评题目不存在")
    page, actual_phase, _due = exercise_page(problem, topic, dao)
    # Unlocking the transfer between lock and submit must not change the preview key.
    if body.phase == "preview" and actual_phase == "transfer":
        page = initial_page(problem)
    try:
        states = normalize_rubric_marks(body.marks)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if body.phase == "preview" or actual_phase == "preview":
        _, score, comment = assess(page, body.answer, states)
        preview = record_preview_event(dao, problem, page, body.answer, states)
        return {
            "phase": "preview",
            "passed": preview["passed"],
            "feedback": f"预演 {score}/10 · {comment}（不计进度）",
            "replayed": False,
            "history_only": False,
            **_assessment_fields(preview),
        }

    result = save_check(dao, problem, page, actual_phase, body.answer, states)
    if result.retryable:
        raise HTTPException(status_code=409, detail=result.ai_feedback)
    if result.pending_save is not None:
        raise HTTPException(status_code=503, detail="结果暂未保存，请稍后重试")
    feedback = result.ai_feedback
    if result.replayed:
        feedback = "重复提交，沿用上次结果。" + feedback
        if result.self_check_grade is None:
            feedback += " 原自评明细不可用。"
    if result.history_only:
        feedback += " 本次只补入历史，当前进度不变。"
    return {
        "phase": actual_phase,
        "passed": result.passed,
        "feedback": feedback,
        "replayed": result.replayed,
        "history_only": result.history_only,
        "attempt_id": result.attempt_id,
        **_assessment_fields(result.self_check_grade),
    }


def _assessment_fields(grade: dict | None) -> dict:
    # An older saved verdict may have no surviving assessment event.
    grade = grade or {}
    return {
        "score": grade.get("score"),
        "choice_correct": grade.get("choice_correct"),
        "rubric_states": grade.get("rubric_states", []),
        "uncertain_count": grade.get("uncertain_count", 0),
        "confidence": grade.get("confidence", "unknown"),
        "calibration": grade.get("calibration", "unrated"),
    }
