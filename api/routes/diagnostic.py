"""Diagnostic quiz & review endpoints."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException

from api.deps import get_dao
from api.schemas import DiagnosticSubmitRequest
from core.config import is_public_deploy
from core.diagnostic import (
    DIAGNOSTIC_QUESTIONS,
    diagnostic_review,
    evaluate_diagnostic,
    get_diagnostic_result,
    save_diagnostic_result,
)
from core.loader import load_language
from core.progress import ProgressDAO

router = APIRouter(prefix="/api/diagnostic", tags=["diagnostic"])


def _enrich_review_rows(rows: list[dict]) -> list[dict]:
    out = []
    for row in rows:
        q = row["question"]
        lang, slug, topic_name = q["topic"]
        topic = next((t for t in load_language(lang) if t.slug == slug), None)
        first_pid = topic.problems[0].id if (topic and topic.problems) else None
        out.append({
            "number": row["number"],
            "id": q["id"],
            "question": q["question"],
            "explanation": q["explanation"],
            "selected": row["selected"],
            "expected": row["expected"],
            "correct": row["correct"],
            "lang": lang,
            "topic_slug": slug,
            "topic_name": topic_name,
            "first_problem_id": first_pid,
        })
    return out


@router.get("")
def get_diagnostic(dao: ProgressDAO = Depends(get_dao)):
    existing = None if is_public_deploy() else get_diagnostic_result(dao)
    review_rows = _enrich_review_rows(diagnostic_review(existing)) if existing else []
    questions = [
        {
            "id": q["id"],
            "question": q["question"],
            "options": q["options"],
            "skill": q["skill"],
            "topic_name": q["topic"][2],
        }
        for q in DIAGNOSTIC_QUESTIONS
    ]
    return {"questions": questions, "result": existing, "review": review_rows}


@router.post("/submit")
def submit_diagnostic(body: DiagnosticSubmitRequest, dao: ProgressDAO = Depends(get_dao)):
    missing = [i + 1 for i, q in enumerate(DIAGNOSTIC_QUESTIONS) if q["id"] not in body.answers]
    if missing:
        raise HTTPException(status_code=400, detail=f"还有 {len(missing)} 题未作答：第 {', '.join(map(str, missing))} 题")
    result = evaluate_diagnostic(body.answers)
    invalid = [i + 1 for i, q in enumerate(DIAGNOSTIC_QUESTIONS) if q["id"] not in result["choices"]]
    if invalid:
        raise HTTPException(status_code=400, detail=f"请重新选择第 {', '.join(map(str, invalid))} 题的有效选项。")
    if not is_public_deploy():
        try:
            save_diagnostic_result(dao, result)
        except sqlite3.Error as exc:
            raise HTTPException(status_code=503, detail="暂时无法保存诊断结果，请稍后再次提交。") from exc
    review_rows = _enrich_review_rows(diagnostic_review(result))
    return {"result": result, "review": review_rows}
