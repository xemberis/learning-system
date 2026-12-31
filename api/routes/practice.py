"""Course topics, problem detail, judge, drafts, history, variants, chat, and telemetry."""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from types import SimpleNamespace
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from api.deps import get_dao
from api.schemas import (
    ChatRequest,
    DraftDeleteRequest,
    DraftSaveRequest,
    FeedbackVerifyRequest,
    JudgeRequest,
    PendingSaveRequest,
    RunRequest,
    SkipRequest,
    VariantRequest,
)
from core.ai_generate import generate_variant
from core.ai_review import ask_lesson, follow_up, is_degraded_feedback
from core.behavior_diag import diagnose_problem_state, extract_behavior_signals
from core.config import ai_disabled, is_public_deploy
from core.judge import LOCAL_TIP_PREFIX, JudgeResult, PendingSave, _RUNNERS, case_stdin, judge, save_judgement
from core.loader import find_problem, load_language
from core.metacognition import calibration_outcome, content_version_hash, normalize_confidence
from core.progress import ProgressDAO, format_local_ts
from core.runners import error_feedback
from core.self_check import FIRST_ANSWER_PREFIX, exercise_page, saved_check, transfer_readiness
from core.sql_equivalence import requires_outer_sort
from ui.components import ALL_LANGS, LANG_META

router = APIRouter(prefix="/api", tags=["practice"])

_CREATE_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"\[]?(\w+)[`\"\]]?\s*\((.*?)\)\s*;",
    re.IGNORECASE | re.DOTALL,
)
_SQL_CONSTRAINT_START = re.compile(
    r"^(PRIMARY\s+KEY|FOREIGN\s+KEY|CONSTRAINT|UNIQUE|CHECK)\b",
    re.IGNORECASE,
)


def _parse_sql_tables(setup_sql: Optional[str]) -> list[dict]:
    """Extract table names and column names from CREATE TABLE statements for quick schema pills."""
    if not setup_sql:
        return []
    tables = []
    for match in _CREATE_TABLE_RE.finditer(setup_sql):
        name = match.group(1)
        body = match.group(2)
        cols = []
        # Split top-level commas (ignore commas inside DECIMAL(10,2) etc.)
        parts: list[str] = []
        buf: list[str] = []
        depth = 0
        for ch in body:
            if ch == "(":
                depth += 1
                buf.append(ch)
            elif ch == ")":
                depth = max(0, depth - 1)
                buf.append(ch)
            elif ch == "," and depth == 0:
                parts.append("".join(buf))
                buf = []
            else:
                buf.append(ch)
        if buf:
            parts.append("".join(buf))
        for raw_part in parts:
            seg = re.sub(r"--[^\n]*", "", raw_part).strip()
            if not seg or _SQL_CONSTRAINT_START.match(seg):
                continue
            col_name = seg.split()[0].strip('`"[]')
            if col_name:
                cols.append(col_name)
        tables.append({"name": name, "columns": cols})
    return tables


@router.get("/courses/{lang}/topics")
def get_course_topics(lang: str, dao: ProgressDAO = Depends(get_dao)):
    if lang not in LANG_META:
        raise HTTPException(status_code=404, detail=f"未知课程：{lang}")
    topics = load_language(lang)
    all_pids = [p.id for t in topics for p in t.problems]
    statuses = dao.statuses_for(lang, all_pids)
    drafts = {} if is_public_deploy() else dao.editor_draft_dates()
    misses_map = dao.consecutive_failures_map([(lang, pid) for pid in all_pids])
    tr_map = {t["problem_id"]: t for t in transfer_readiness(dao) if t["lang"] == lang}

    return {
        "lang": lang,
        "meta": LANG_META[lang],
        "topics": [
            {
                "slug": t.slug,
                "title": t.title,
                "problems": [
                    {
                        "id": p.id,
                        "title": p.title,
                        "difficulty": p.difficulty,
                        "judge_mode": p.judge_mode,
                        "tags": p.tags,
                        "status": statuses.get(p.id, "unseen"),
                        "has_draft": (lang, p.id) in drafts,
                        "consecutive_failures": misses_map.get((lang, p.id), 0),
                        "transfer": tr_map.get(p.id),
                    }
                    for p in t.problems
                ],
            }
            for t in topics
        ],
    }


def _record_lesson_viewed(db_path: str, lang: str, topic_slug: str) -> None:
    try:
        bg_dao = ProgressDAO(db_path)
        try:
            bg_dao.emit_event("lesson_viewed", lang=lang, topic_id=topic_slug)
        finally:
            bg_dao.close()
    except Exception:
        pass


@router.get("/problems/{lang}/{problem_id:path}")
def get_problem_detail(
    lang: str,
    problem_id: str,
    background_tasks: BackgroundTasks,
    dao: ProgressDAO = Depends(get_dao),
):
    if lang not in LANG_META:
        raise HTTPException(status_code=404, detail=f"未知课程：{lang}")
    topic, problem = find_problem(lang, problem_id)
    if not topic or not problem:
        raise HTTPException(status_code=404, detail=f"题目不存在：{problem_id}")

    status = dao.get_status(lang, problem.id)
    consec_fail = dao.consecutive_failures(lang, problem.id)
    draft = None
    if not is_public_deploy():
        raw_draft = dao.get_editor_draft(lang, problem.id)
        if raw_draft:
            draft = {"code": raw_draft[0], "saved_at": format_local_ts(raw_draft[1])}

    hist_rows = dao.problem_attempts(lang, problem.id, limit=10)
    signals = extract_behavior_signals(dao, days=None, problem_key=(lang, problem.id), ratings_only=True)
    telem_events = signals["telemetry_by_problem"].get((lang, problem.id), [])
    skip_events = dao.events_by_type(("problem_skipped",), lang=lang, problem_id=problem.id, limit=5)
    topic_statuses = dao.statuses_for(lang, (p.id for p in topic.problems))
    has_unseen_sibling = any(p.id != problem.id and topic_statuses.get(p.id) is None for p in topic.problems)
    diag = diagnose_problem_state(hist_rows, telem_events, skip_events, has_unseen_sibling=has_unseen_sibling)

    self_check_info = None
    if problem.judge_mode == "self_check":
        page, phase, due = exercise_page(problem, topic, dao)
        first_raw = dao.get_meta(f"{FIRST_ANSWER_PREFIX}{phase}:{problem.id}")
        first = json.loads(first_raw) if first_raw else None
        first_res = saved_check(dao, problem.id, page, first) if first else None
        self_check_info = {
            "phase": phase,
            "due_at": due.isoformat() if due else None,
            "statement": page["statement"],
            "options": page["options"],
            "rubric": page["rubric"],
            "rubric_version": content_version_hash(page),
            "first_answer": first,
            "first_result": ({"passed": bool(first_res[0]), "feedback": first_res[1]} if first_res else None),
        }

    if not is_public_deploy():
        if getattr(dao, "db_path", ":memory:") == ":memory:":
            try:
                dao.emit_event("lesson_viewed", lang=lang, topic_id=topic.slug)
            except Exception:
                pass
        else:
            background_tasks.add_task(_record_lesson_viewed, dao.db_path, lang, topic.slug)

    return {
        "lang": lang,
        "lang_meta": LANG_META[lang],
        "topic": {
            "slug": topic.slug,
            "title": topic.title,
            "lesson_md": topic.lesson_md or "",
            "problems": [
                {"id": p.id, "title": p.title, "judge_mode": p.judge_mode, "status": topic_statuses.get(p.id, "unseen")}
                for p in topic.problems
            ],
        },
        "problem": {
            "id": problem.id,
            "title": problem.title,
            "topic": problem.topic,
            "difficulty": problem.difficulty,
            "tags": problem.tags,
            "statement": problem.statement,
            "starter_code": problem.starter_code,
            "setup_sql": problem.setup_sql,
            "sql_tables": _parse_sql_tables(problem.setup_sql) if lang == "sql" else [],
            "sample_stdin": (case_stdin(problem.tests[0]) if problem.tests and isinstance(problem.tests[0], dict) else None),
            "multi_row_sql": lang == "sql" and len(problem.expected_rows or []) > 1,
            "sql_requires_order": lang == "sql" and requires_outer_sort(
                problem.sql_order or "auto", len(problem.expected_rows or [])
            ),
            "hints": problem.hints or [],
            "judge_mode": problem.judge_mode,
            "rubric": problem.rubric,
            "is_pilot": "本机试学" in (problem.tags or []),
            "has_reference_answer": bool(problem.reference_answer),
            "reference_answer": problem.reference_answer if (status == "solved" and problem.judge_mode != "self_check") else None,
        },
        "status": status,
        "consecutive_failures": consec_fail,
        "diagnostic": diag,
        "draft": draft,
        "attempt_count": dao.attempt_count(lang, problem.id),
        "self_check": self_check_info,
    }


def _display_cell(value):
    """Encode only values that a browser cannot round-trip as JSON primitives."""
    if isinstance(value, bytes):
        return {"sql_type": "BLOB", "text": f"X'{value.hex().upper()}'"}
    if type(value) is int and abs(value) >= 2**53:
        return {"sql_type": "INTEGER", "text": str(value)}
    if isinstance(value, float) and not math.isfinite(value):
        text = "NaN" if math.isnan(value) else ("Infinity" if value > 0 else "-Infinity")
        return {"sql_type": "REAL", "text": text}
    return value


def _display_rows(rows, limit):
    return [[_display_cell(cell) for cell in row] for row in rows[:limit]]


def _preview_rows(result, limit):
    """Return a page, minimum known row count and whether more rows might exist."""
    if result is None or result.rows is None:
        return None, 0, False
    incomplete = getattr(result, "_rows_truncated", False)
    return _display_rows(result.rows, limit), len(result.rows) + int(incomplete), incomplete


@router.post("/practice/run")
def run_sandbox(body: RunRequest):
    """Lightweight sandbox test-run: zero DB writes, zero attempt/mistake pollution."""
    if is_public_deploy():
        raise HTTPException(status_code=403, detail="公开部署模式下不允许执行代码")

    if body.is_variant and body.variant_problem:
        setup_sql = body.variant_problem.get("setup_sql")
        tests = body.variant_problem.get("tests")
    else:
        topic, problem = find_problem(body.lang, body.problem_id)
        if not topic or not problem:
            raise HTTPException(status_code=404, detail="题目不存在")
        setup_sql = problem.setup_sql
        tests = problem.tests

    runner = _RUNNERS.get(body.lang)
    if runner is None:
        raise HTTPException(status_code=400, detail=f"不支持运行该课程：{body.lang}")

    if body.stdin is not None:
        stdin_val = body.stdin
    elif tests and isinstance(tests, list) and isinstance(tests[0], dict):
        stdin_val = case_stdin(tests[0])
    else:
        stdin_val = ""

    expected = {"setup_sql": setup_sql} if setup_sql else None
    run_res = runner.run(body.code, stdin=stdin_val, expected=expected)

    err_text = run_res.stderr or ""
    err_line = error_feedback.locate(body.lang, err_text) if (not run_res.ok and err_text) else None
    err_kind = error_feedback.classify(body.lang, err_text, run_res.timed_out) if not run_res.ok else "none"
    err_headline = error_feedback.headline(err_kind) if not run_res.ok else ""
    hint = error_feedback.friendly_hint(body.lang, err_text) if (not run_res.ok and err_text) else ""

    rows_out, row_count, incomplete = _preview_rows(run_res, 200)

    return {
        "ok": run_res.ok,
        "stdout": run_res.stdout or "",
        "stderr": err_text,
        "timed_out": bool(run_res.timed_out),
        "elapsed_ms": int(run_res.elapsed_ms or 0),
        "headers": getattr(run_res, "_headers", None),
        "rows": rows_out,
        "row_count": row_count,
        "row_count_is_lower_bound": incomplete,
        "truncated": row_count > len(rows_out or []),
        "error_line": err_line,
        "error_kind": err_kind,
        "error_headline": err_headline,
        "friendly_hint": hint,
        "stdin_used": stdin_val,
    }


@router.post("/practice/judge")
def judge_submission(body: JudgeRequest, dao: ProgressDAO = Depends(get_dao)):
    if body.is_variant and body.variant_problem:
        problem_obj = body.variant_problem
        judge_dao = None
    else:
        topic, problem = find_problem(body.lang, body.problem_id)
        if not topic or not problem:
            raise HTTPException(status_code=404, detail="题目不存在")
        problem_obj = problem
        judge_dao = dao

    res = judge(body.lang, problem_obj, body.code, dao=judge_dao, pause_ai=body.pause_ai)
    tip = res.ai_feedback.removeprefix(LOCAL_TIP_PREFIX) if res.ai_feedback.startswith(LOCAL_TIP_PREFIX) else ""
    if res.ai_feedback.startswith(LOCAL_TIP_PREFIX) or res.ai_feedback.startswith("本机判题已完成"):
        feedback_source = "local_rule"
    elif is_degraded_feedback(res.ai_feedback):
        feedback_source = "degraded"
    else:
        feedback_source = "ai_review"

    # 使用这次提交自身的回执。重放记录只有原判定和点评，不拼接进程缓存里的评分。
    grade_meta = None
    if not body.is_variant and not res.retryable and not res.replayed:
        grade_meta = res.pending_save.grade if res.pending_save else res.open_grade

    conf = normalize_confidence(body.confidence)
    cal = "unrated" if res.retryable else calibration_outcome(conf, res.passed)
    if (not body.is_variant and not res.retryable and not res.replayed
            and res.pending_save is None and not is_public_deploy()):
        dur = None
        if body.duration_sec is not None and 0 <= body.duration_sec <= 3600:
            dur = int(body.duration_sec)
        try:
            dao.emit_event(
                "attempt_telemetry",
                lang=body.lang,
                problem_id=body.problem_id,
                payload={
                    "schema_version": 1,
                    "attempt_id": res.attempt_id,
                    "passed": res.passed,
                    "confidence": conf,
                    "calibration": cal,
                    "duration_sec": dur,
                    "hints_viewed": max(0, int(body.hints_viewed)),
                    "lesson_opened": bool(body.lesson_opened),
                    "is_review_queue": bool(body.is_review_queue),
                    "feedback_source": feedback_source,
                },
            )
        except Exception:
            pass

    pending_payload = None
    if res.pending_save is not None:
        ps = res.pending_save
        pending_payload = {
            "lang": ps.lang,
            "pid": ps.pid,
            "code": ps.code,
            "difficulty": ps.difficulty,
            "passed": res.passed,
            "ai_feedback": res.ai_feedback,
            "grade": ps.grade,
            "submitted_at": ps.submitted_at,
            "recovery_id": ps.recovery_id,
        }

    ref_answer = None
    if res.passed and not body.is_variant and hasattr(problem_obj, "reference_answer"):
        ref_answer = problem_obj.reference_answer

    consec_fail = 0 if body.is_variant else dao.consecutive_failures(body.lang, body.problem_id)

    err_text = getattr(res.run_result, "stderr", "") if res.run_result else ""
    err_line = error_feedback.locate(body.lang, err_text) if (not res.passed and err_text) else None
    err_headline = (
        error_feedback.headline(
            error_feedback.classify(body.lang, err_text, bool(getattr(res.run_result, "timed_out", False)))
        )
        if (not res.passed and err_text)
        else ""
    )
    sql_headers = getattr(res.run_result, "_headers", None) if (body.lang == "sql" and res.run_result) else None
    actual_rows, actual_count, incomplete = _preview_rows(res.run_result if body.lang == "sql" else None, 100)
    raw_expected_rows = (
        problem_obj.get("expected_rows")
        if isinstance(problem_obj, dict)
        else getattr(problem_obj, "expected_rows", None)
    )
    expected_rows_out = _display_rows(raw_expected_rows, 100) if (
        body.lang == "sql" and res.passed and raw_expected_rows is not None
    ) else None

    return {
        "passed": res.passed,
        "attempt_id": res.attempt_id,
        "ai_feedback": res.ai_feedback,
        "feedback_source": feedback_source,
        "degraded": is_degraded_feedback(res.ai_feedback),
        "tip": tip,
        "expected_display": res.expected_display,
        "actual_display": res.actual_display,
        "diff_hint": res.diff_hint,
        "retryable": res.retryable,
        "retry_notice": res.retry_notice,
        "replayed": res.replayed,
        "history_only": res.history_only,
        "test_count": res.test_count,
        "passed_count": res.passed_count,
        "elapsed_ms": getattr(res.run_result, "elapsed_ms", 0) if res.run_result else 0,
        "stdout": getattr(res.run_result, "stdout", "") if res.run_result else "",
        "stderr": err_text,
        "error_line": err_line,
        "error_headline": err_headline,
        "sql_headers": sql_headers,
        "actual_rows": actual_rows,
        "actual_row_count": actual_count,
        "row_count_is_lower_bound": incomplete,
        "expected_row_count": len(raw_expected_rows) if expected_rows_out is not None else None,
        "expected_rows": expected_rows_out,
        "pending_save": pending_payload,
        "calibration": cal,
        "confidence": conf,
        "consecutive_failures": consec_fail,
        "reference_answer": ref_answer,
        "open_grade": (
            {
                "score": grade_meta.get("score"),
                "dimensions": grade_meta.get("dimensions") or [],
                "needs_review": bool(grade_meta.get("needs_review")),
                "must_pass_failed": bool(grade_meta.get("must_pass_failed")),
                "uncertain_dimensions": int(grade_meta.get("uncertain_dimensions") or 0),
                "prompt_version": grade_meta.get("prompt_version"),
                "model": grade_meta.get("model"),
            }
            if isinstance(grade_meta, dict)
            else None
        ),
    }


@router.post("/practice/save-pending")
def retry_pending_save(body: PendingSaveRequest, dao: ProgressDAO = Depends(get_dao)):
    if is_public_deploy():
        raise HTTPException(status_code=403, detail="公开部署模式不保存进度")
    recovery_id = body.recovery_id
    if recovery_id is None and body.submitted_at is not None:
        # Older clients already sent a stable timestamp but had no explicit receipt.
        identity = json.dumps((body.lang, body.pid, body.code, body.submitted_at)).encode("ascii")
        recovery_id = "legacy:" + hashlib.sha256(identity).hexdigest()
    pending = PendingSave(body.lang, body.pid, body.code, body.difficulty, body.grade,
                          submitted_at=body.submitted_at, recovery_id=recovery_id)
    original = JudgeResult(body.passed, None, body.ai_feedback, "", "", pending_save=pending)
    saved = save_judgement(original, dao)
    return {
        "saved": saved.pending_save is None,
        "replayed": saved.replayed,
        "history_only": saved.history_only,
        "attempt_id": saved.attempt_id,
    }


@router.post("/practice/draft")
def save_draft(body: DraftSaveRequest, dao: ProgressDAO = Depends(get_dao)):
    if is_public_deploy():
        raise HTTPException(status_code=403, detail="公开部署模式不提供本机草稿")
    try:
        ok = dao.replace_editor_draft(body.lang, body.problem_id, body.code, body.expected_code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail=f"无法写入本机草稿：{exc}")
    if not ok:
        latest = dao.get_editor_draft(body.lang, body.problem_id)
        raise HTTPException(
            status_code=409,
            detail="本机草稿已在其他窗口更新，请先核对最新草稿。",
            headers={"X-Draft-Conflict": "1"},
        )
    latest = dao.get_editor_draft(body.lang, body.problem_id)
    return {"ok": True, "saved_at": format_local_ts(latest[1]) if latest else None}


@router.delete("/practice/draft")
def delete_draft(body: DraftDeleteRequest, dao: ProgressDAO = Depends(get_dao)):
    if is_public_deploy():
        raise HTTPException(status_code=403, detail="公开部署模式不提供本机草稿")
    ok = dao.delete_editor_draft(body.lang, body.problem_id, body.expected_code)
    if not ok:
        raise HTTPException(status_code=409, detail="草稿已变化或不存在，请刷新后重试")
    return {"ok": True}


@router.get("/practice/history")
def list_history(
    lang: str,
    problem_id: str,
    passed: Optional[bool] = None,
    before: Optional[int] = None,
    limit: int = Query(10, ge=1, le=50),
    dao: ProgressDAO = Depends(get_dao),
):
    if is_public_deploy():
        return {"items": [], "has_more": False}
    rows = dao.problem_attempts(lang, problem_id, passed=passed, before=before, limit=limit + 1)
    has_more = len(rows) > limit
    items = [
        {"id": r["id"], "ts": format_local_ts(r["ts"]), "raw_ts": r["ts"], "passed": r["passed"]}
        for r in rows[:limit]
    ]
    return {"items": items, "has_more": has_more}


@router.get("/practice/history/{attempt_id}")
def get_history_detail(attempt_id: int, lang: str, problem_id: str, dao: ProgressDAO = Depends(get_dao)):
    if is_public_deploy():
        raise HTTPException(status_code=403, detail="公开部署模式不开放提交历史详情")
    detail = dao.problem_attempt(lang, problem_id, attempt_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="该历史版本不存在")
    return detail


@router.post("/practice/variant")
def create_variant(body: VariantRequest):
    if ai_disabled():
        raise HTTPException(status_code=503, detail="当前为离线模式，AI 变式题已关闭")
    topic, problem = find_problem(body.lang, body.problem_id)
    if not topic or not problem:
        raise HTTPException(status_code=404, detail="原题不存在")
    variant = generate_variant(body.lang, problem.to_dict())
    if not variant:
        raise HTTPException(status_code=503, detail="AI 出题暂时不可用或超时，请稍后再试")
    if body.lang == "sql":
        variant["sql_requires_order"] = requires_outer_sort(
            variant.get("sql_order") or "auto", len(variant.get("expected_rows") or [])
        )
    return {"variant": variant}


@router.post("/practice/chat")
def practice_chat(body: ChatRequest):
    if ai_disabled():
        raise HTTPException(status_code=503, detail="当前为离线模式，AI 问答已关闭")
    question = body.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="请输入问题内容")
    history = [{"role": m.role, "text": m.text} for m in body.history]
    topics = load_language(body.lang)
    topic = next((t for t in topics if t.slug == body.topic_slug), None)
    if not topic:
        raise HTTPException(status_code=404, detail="专题不存在")

    if body.mode == "lesson":
        reply = ask_lesson(body.lang, topic.title, topic.lesson_md or "", history, question)
        return {"reply": reply, "source": "ai_review"}

    problem = next((p for p in topic.problems if p.id == body.problem_id), None)
    if not problem:
        raise HTTPException(status_code=404, detail="题目不存在")

    if body.mode == "pre_submit":
        ctx_md = (
            (topic.lesson_md or "")
            + f"\n\n当前题目：{problem.title}\n题面：{problem.statement}\n学生当前代码：\n```\n{body.code[:2000]}\n```"
        )
        reply = ask_lesson(body.lang, topic.title, ctx_md, history, question)
        return {"reply": reply, "source": "ai_review"}

    stmt = problem.statement
    if problem.judge_mode == "ai_open" and problem.rubric:
        stmt = f"{stmt}\n\n【本题评分标准 rubric】\n{problem.rubric}"
    fake_run = SimpleNamespace(stdout=body.stdout, stderr=body.stderr)
    reply = follow_up(
        lang=body.lang,
        problem={"title": problem.title, "statement": stmt},
        code=body.code,
        run_result=fake_run,
        passed=body.passed,
        initial_review=body.initial_review,
        history=history,
        user_question=question,
    )
    return {"reply": reply, "source": "ai_review"}


@router.post("/practice/telemetry/feedback-verify")
def verify_feedback(body: FeedbackVerifyRequest, dao: ProgressDAO = Depends(get_dao)):
    if is_public_deploy():
        return {"ok": True}
    dao.emit_event(
        "feedback_verified",
        lang=body.lang,
        problem_id=body.problem_id,
        payload={
            "schema_version": 1,
            "attempt_id": body.attempt_id,
            "source": body.source,
            "verified": bool(body.verified),
        },
    )
    return {"ok": True}


@router.post("/practice/telemetry/skip")
def skip_review_problem(body: SkipRequest, dao: ProgressDAO = Depends(get_dao)):
    reason = (body.reason or "unknown").strip() or "unknown"
    if not is_public_deploy():
        dao.emit_event(
            "problem_skipped",
            lang=body.lang,
            problem_id=body.problem_id,
            payload={
                "schema_version": 1,
                "queue": body.queue,
                "reason": reason,
            },
        )
    from api.routes.mistakes import pick_next_review
    nxt = pick_next_review(
        dao, body.queue, (body.lang, body.problem_id),
        scope=body.scope, previous_lane=body.lane, topic_slug=body.topic_slug,
        query=body.query, pause_ai=body.pause_ai,
    )
    return {"ok": True, "reason": reason, "next": nxt}
