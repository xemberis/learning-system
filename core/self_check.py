"""Local course checkpoints. Keep original answers separate from AI grades."""
from datetime import datetime, timezone
import json
import logging
from typing import Optional

from core.judge import JudgeResult, PendingSave, save_judgement
from core.metacognition import (
    calibration_outcome,
    content_version_hash,
    normalize_confidence,
    normalize_rubric_marks,
)
from core.progress import PRACTICE_PASS_CLOCK_PREFIX

from core.transfer_clock import release_window

logger = logging.getLogger(__name__)
FIRST_ANSWER_PREFIX = "pilot:first:"


def validate_checkpoint(data):
    cp = data.get("checkpoint")
    if not isinstance(cp, dict):
        raise ValueError("缺少本机核对规则")
    for page in [dict(data, **cp)] + ([cp["transfer"]] if "transfer" in cp else []):
        if not isinstance(page, dict):
            raise ValueError("复测配置无效")
        options, correct = page.get("options"), page.get("correct")
        if (not isinstance(options, list) or len(options) < 2
                or not all(isinstance(x, str) and x.strip() for x in options)
                or len(set(options)) != len(options)
                or type(correct) is not int or not 0 <= correct < len(options)):
            raise ValueError("核对选项或答案无效")
        rubric = page.get("rubric")
        if (not isinstance(rubric, list) or len(rubric) != 3
                or not all(isinstance(x, str) and x.strip() for x in rubric)
                or not page.get("statement") or not page.get("reference_answer")):
            raise ValueError("请提供题面、参考答案和三个自评要点")


def _transfer_window(dao, lang, prerequisites, now):
    ids = [item.id for item in prerequisites]
    if not ids:
        return 0, None, None
    params = ",".join("?" for _ in ids)
    # Legacy attempts have no separate assessment clock. Never place a pass before its locked answer.
    first = dict(dao.conn.execute(
        "SELECT a.problem_id, MIN(MAX(record_utc(a.ts), COALESCE(record_utc(m.value), record_utc(a.ts)))) "
        "FROM attempts a LEFT JOIN transfer_ids t ON t.kind='attempts' AND t.local_id=a.id "
        "LEFT JOIN meta m ON m.key=? || t.transfer_id "
        f"WHERE a.lang=? AND a.passed=1 AND a.problem_id IN ({params}) GROUP BY a.problem_id",
        (PRACTICE_PASS_CLOCK_PREFIX, lang, *ids),
    ))
    return release_window((first.get(pid) for pid in ids), now)


def initial_page(problem):
    """Return the practice or preview material, independent of the current clock."""
    return dict(problem.checkpoint, statement=problem.statement, reference_answer=problem.reference_answer,
                rubric=[x.removeprefix("- ") for x in problem.rubric.splitlines() if x.strip()])


def exercise_page(problem, topic, dao, now=None):
    """Use a different case for the delayed check. Previews never earn credit."""
    cp = problem.checkpoint
    page = initial_page(problem)
    if "transfer" not in cp:
        return page, "practice", None
    now = now or datetime.now(timezone.utc)
    idx = next((i for i, item in enumerate(topic.problems) if item.id == problem.id), 0)
    lang = problem.id.partition("/")[0]
    _, due, remaining = _transfer_window(dao, lang, topic.problems[:idx], now)
    if remaining != 0 and not dao.conn.execute(
        "SELECT 1 FROM attempts WHERE lang=? AND problem_id=? AND passed=1 LIMIT 1",
        (lang, problem.id),
    ).fetchone():
        return page, "preview", due
    return cp["transfer"], "transfer", due


def _clamp_duration(value) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        secs = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    if secs < 0:
        return None
    return min(secs, 3600)


def freeze_answer(dao, pid, phase, choice, reason, *,
                  confidence: str = "unknown",
                  evidence_quote: str = "",
                  duration_sec=None,
                  rubric_version: Optional[str] = None):
    """Store the first answer before showing the key, retaining the initial evidence on retry."""
    if type(choice) is not int or not reason.strip():
        raise ValueError("请选择一项并写下判断依据。")
    key = f"{FIRST_ANSWER_PREFIX}{phase}:{pid}"
    answer = {
        "choice": choice,
        "reason": reason.strip(),
        "ts": dao.submission_time(),
        "confidence": normalize_confidence(confidence),
        "evidence_quote": str(evidence_quote or "").strip(),
        "duration_sec": _clamp_duration(duration_sec),
        "rubric_version": rubric_version or "",
    }
    raw = json.dumps(answer, ensure_ascii=False)
    with dao.conn:
        dao.conn.execute("INSERT OR IGNORE INTO meta(key,value,updated_ts) VALUES (?,?,CURRENT_TIMESTAMP)",
                         (key, raw))
    return answer


def assess(page, answer, marks):
    states = normalize_rubric_marks(marks)
    match = answer["choice"] == page["correct"]
    score = 4 * int(match) + 2 * sum(s == "hit" for s in states)
    passed = match and states[0] == "hit" and score >= 8
    missed = [label for label, s in zip(page["rubric"], states) if s == "miss"]
    uncertain = [label for label, s in zip(page["rubric"], states) if s == "uncertain"]
    comment = "选择正确" if match else "选择有误"
    if missed:
        comment += "。待补：" + "、".join(missed)
    if uncertain:
        comment += "。待复核（证据不足）：" + "、".join(uncertain)
    return passed, score, comment


def _self_check_payload(page, phase, answer, marks, *, attempt_id=None) -> dict:
    states = normalize_rubric_marks(marks)
    passed, score, _ = assess(page, answer, states)
    match = answer["choice"] == page["correct"]
    uncertain_count = sum(s == "uncertain" for s in states)
    conf = normalize_confidence(answer.get("confidence"))
    cal = calibration_outcome(conf, passed, has_uncertain=uncertain_count > 0)
    payload = {
        "schema_version": 1,
        "phase": phase,
        "choice_correct": match,
        "rubric_states": states,
        "key_rubric_hit": states[0] == "hit",
        "uncertain_count": uncertain_count,
        "score": score,
        "passed": passed,
        "confidence": conf,
        "calibration": cal,
        "evidence_anchored": bool((answer.get("evidence_quote") or "").strip()),
        "duration_sec": _clamp_duration(answer.get("duration_sec")),
        "rubric_version": answer.get("rubric_version") or content_version_hash(page),
    }
    if attempt_id is not None:
        payload["attempt_id"] = attempt_id
    return payload


def record_preview_event(dao, problem, page, answer, marks) -> dict:
    """Record preview telemetry without touching attempts, problems_status, or review_state."""
    payload = _self_check_payload(page, "preview", answer, marks)
    try:
        dao.emit_event(
            "self_check_previewed",
            lang="agent_dev",
            topic_id=getattr(problem, "topic", None),
            problem_id=problem.id,
            payload=payload,
            submitted_at=answer.get("ts"),
        )
    except Exception:
        logger.warning("self_check preview telemetry failed", exc_info=True)
    return payload


def _answer_code(page, answer):
    choice, reason, stamp = answer.get("choice"), answer.get("reason"), answer.get("ts")
    if (type(choice) is not int or not 0 <= choice < len(page["options"])
            or not isinstance(reason, str) or not isinstance(stamp, str)):
        return None
    return f"{page['options'][choice]}\n{reason}\n作答编号 {stamp}"


def _saved_results(dao, pid, stamp, code):
    return dao.conn.execute(
        "SELECT passed, ai_feedback, CASE WHEN COUNT(*)=1 THEN MIN(id) END "
        "FROM attempts WHERE lang='agent_dev' "
        "AND problem_id=? AND code=? AND (ts=? OR record_utc(ts)=record_utc(?)) "
        "GROUP BY passed, ai_feedback LIMIT 2",
        (pid, code, stamp, stamp),
    ).fetchall()


def saved_check(dao, pid, page, answer):
    """Recover the locked answer, even if another device used the same clock tick."""
    code = _answer_code(page, answer)
    if code is None:
        return None
    results = _saved_results(dao, pid, answer["ts"], code)
    return results[0][:2] if len(results) == 1 else None


def _saved_assessment(dao, pid, phase, attempt_id, passed):
    """Read evidence only from an identifiable saved attempt, including imported records."""
    if attempt_id is None:
        return None
    for raw, in dao.conn.execute(
        "SELECT payload_json FROM learning_events WHERE event_type='self_check_assessed' "
        "AND lang='agent_dev' AND problem_id=? ORDER BY record_utc(created_at), id",
        (pid,),
    ):
        try:
            payload = json.loads(raw or "{}")
        except (TypeError, ValueError, RecursionError):
            continue
        if (not isinstance(payload, dict) or type(payload.get("attempt_id")) is not int
                or payload["attempt_id"] != attempt_id or payload.get("phase") != phase
                or _mark(payload.get("passed")) is not passed):
            continue
        score, choice = payload.get("score"), _mark(payload.get("choice_correct"))
        if type(score) is not int or not 0 <= score <= 10 or choice is None:
            continue
        try:
            states = normalize_rubric_marks(payload.get("rubric_states"))
        except ValueError:
            continue
        confidence = normalize_confidence(payload.get("confidence"))
        calibration = payload.get("calibration")
        if calibration not in ("unrated", "calibrated", "overconfident", "underconfident",
                               "moderate_hit", "moderate_miss"):
            calibration = "unrated"
        return dict(score=score, choice_correct=choice, rubric_states=states,
                    uncertain_count=states.count("uncertain"), confidence=confidence, calibration=calibration,
                    history_only=_mark(payload.get("history_only")) is True)
    return None


def save_check(dao, problem, page, phase, answer, marks):
    if phase not in ("practice", "transfer") or ("transfer" in problem.checkpoint) != (phase == "transfer"):
        raise ValueError("当日预演不计入正式成绩")
    states = normalize_rubric_marks(marks)
    passed, score, feedback = assess(page, answer, states)
    # Distinguish an intentional new answer from a retry of the same submission.
    code = _answer_code(page, answer)
    if code is None:
        return JudgeResult(False, None, "无法核对本次回答，请刷新题面后重新锁定。", "", "", retryable=True)
    kind = "异日复测" if phase == "transfer" else "本机练习"
    with dao.conn:
        if not dao.conn.in_transaction:
            dao.conn.execute("BEGIN IMMEDIATE")
        previous = _saved_results(dao, problem.id, answer["ts"], code)
        if len(previous) > 1:
            return JudgeResult(False, None, "同一份旧作答有不同判定，请刷新题面后重新锁定。", "", "",
                               retryable=True)
        if previous:
            saved_passed, saved_feedback, attempt_id = previous[0]
            assessment = _saved_assessment(dao, problem.id, phase, attempt_id, bool(saved_passed))
            return JudgeResult(bool(saved_passed), None, saved_feedback or "", "", "", replayed=True,
                               attempt_id=attempt_id, history_only=bool(assessment and assessment["history_only"]),
                               self_check_grade=assessment)
        practice_passed_at = dao.submission_time() if passed and phase == "practice" else None
        result = JudgeResult(passed, None, f"{kind} · 自评 {score}/10 · {feedback}", "", "",
                             pending_save=PendingSave("agent_dev", problem.id, code, problem.difficulty,
                                                      submitted_at=answer["ts"],
                                                      practice_passed_at=practice_passed_at))
        saved = save_judgement(result, dao)
    if saved.pending_save is None and not saved.replayed:
        payload = _self_check_payload(page, phase, answer, states, attempt_id=saved.attempt_id)
        payload["history_only"] = saved.history_only
        saved.self_check_grade = payload
        try:
            dao.emit_event(
                "self_check_assessed",
                lang="agent_dev",
                topic_id=getattr(problem, "topic", None),
                problem_id=problem.id,
                payload=payload,
                submitted_at=answer["ts"],
            )
        except Exception:
            logger.warning("self_check_assessed telemetry failed", exc_info=True)
    return saved


def _mark(value):
    return bool(value) if type(value) in (bool, int) and value in (0, 1) else None


def _latest_transfer_marks(dao, lang, problem_id):
    """Bind both marks to one saved attempt. Delivery can lag or fail."""
    latest = dao.conn.execute(
        "SELECT id, record_utc(ts) AS stamp FROM attempts WHERE lang=? AND problem_id=? "
        "ORDER BY stamp DESC, id DESC LIMIT 1", (lang, problem_id),
    ).fetchone()
    if latest is None or latest[1] is None:
        return None, None
    for raw, in dao.conn.execute(
        "SELECT payload_json FROM learning_events WHERE event_type='self_check_assessed' "
        "AND lang=? AND problem_id=? ORDER BY record_utc(created_at) DESC, id DESC",
        (lang, problem_id),
    ):
        try:
            event = json.loads(raw or "{}")
        except (TypeError, ValueError, RecursionError):
            continue
        if not isinstance(event, dict) or event.get("phase") != "transfer":
            continue
        number = event.get("attempt_id")
        if type(number) is int and number == latest[0]:
            return _mark(event.get("choice_correct")), _mark(event.get("key_rubric_hit"))
    return None, None


def transfer_readiness(dao, now=None) -> list[dict]:
    """Single source of truth for all 48h delayed-transfer checkpoints."""
    from core.loader import load_language

    now = now or datetime.now(timezone.utc)
    out = []
    for lang in ("agent_dev", "python", "sql", "r"):
        for topic in load_language(lang):
            for idx, problem in enumerate(topic.problems):
                if problem.judge_mode != "self_check" or "transfer" not in (problem.checkpoint or {}):
                    continue
                prereqs_total = idx
                prereqs_done, due, hours_remaining = _transfer_window(
                    dao, lang, topic.problems[:idx], now
                )
                att_row = dao.conn.execute(
                    "SELECT COUNT(*), COALESCE(SUM(passed), 0) FROM attempts WHERE lang=? AND problem_id=?",
                    (lang, problem.id),
                ).fetchone()
                transfer_attempts = int(att_row[0] or 0)
                transfer_passed = int(att_row[1] or 0)

                preview_count = int(dao.conn.execute(
                    "SELECT COUNT(*) FROM learning_events WHERE event_type='self_check_previewed' "
                    "AND lang=? AND problem_id=?",
                    (lang, problem.id),
                ).fetchone()[0] or 0)

                latest_choice_correct, latest_key_rubric_hit = (
                    _latest_transfer_marks(dao, lang, problem.id)
                    if transfer_attempts else (None, None)
                )

                if transfer_passed > 0:
                    status = "completed"
                    hours_remaining = 0.0
                elif hours_remaining == 0:
                    status = "ready"
                elif due is not None:
                    status = "waiting_48h"
                else:
                    status = "locked_prereqs"

                out.append({
                    "lang": lang,
                    "topic_slug": topic.slug,
                    "topic_title": topic.title,
                    "problem_id": problem.id,
                    "title": problem.title,
                    "status": status,
                    "due_at": due.isoformat() if due else None,
                    "hours_remaining": hours_remaining,
                    "prereqs_done": prereqs_done,
                    "prereqs_total": prereqs_total,
                    "preview_count": preview_count,
                    "transfer_attempts": transfer_attempts,
                    "transfer_passed": transfer_passed,
                    "latest_choice_correct": latest_choice_correct,
                    "latest_key_rubric_hit": latest_key_rubric_hit,
                })
    return out
