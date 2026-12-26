"""Local course checkpoints. Keep original answers separate from AI grades."""
from datetime import datetime, timedelta, timezone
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

DELAY = timedelta(hours=48)
logger = logging.getLogger(__name__)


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


def exercise_page(problem, topic, dao, now=None):
    """Use a different case for the delayed check. Previews never earn credit."""
    cp = problem.checkpoint
    page = dict(cp, statement=problem.statement, reference_answer=problem.reference_answer,
                rubric=[x.removeprefix("- ") for x in problem.rubric.splitlines() if x.strip()])
    if "transfer" not in cp:
        return page, "practice", None
    now = now or datetime.now(timezone.utc)
    dates = []
    for other in topic.problems:
        if other.id == problem.id:
            break
        row = dao.conn.execute(
            "SELECT min(julianday(ts)) FROM attempts WHERE lang=? AND problem_id=? AND passed=1",
            ("agent_dev", other.id),
        ).fetchone()
        if not row or row[0] is None:
            return page, "preview", None
        dates.append(datetime.fromtimestamp(round((row[0] - 2440587.5) * 86400, 3), timezone.utc))
    due = max(dates) + DELAY
    if now < due:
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
    key = f"pilot:first:{phase}:{pid}"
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


def saved_check(dao, pid, answer):
    """A locked answer keeps its original result, even after later attempts."""
    return dao.conn.execute(
        "SELECT passed, ai_feedback FROM attempts WHERE lang='agent_dev' "
        "AND problem_id=? AND ts=? LIMIT 1", (pid, answer["ts"]),
    ).fetchone()


def save_check(dao, problem, page, phase, answer, marks):
    if phase not in ("practice", "transfer") or ("transfer" in problem.checkpoint) != (phase == "transfer"):
        raise ValueError("当日预演不计入正式成绩")
    states = normalize_rubric_marks(marks)
    passed, score, feedback = assess(page, answer, states)
    # Distinguish an intentional new answer from a retry of the same submission.
    code = page["options"][answer["choice"]] + "\n" + answer["reason"] + "\n作答编号 " + answer["ts"]
    kind = "异日复测" if phase == "transfer" else "本机练习"
    result = JudgeResult(passed, None, f"{kind} · 自评 {score}/10 · {feedback}", "", "",
                         pending_save=PendingSave("agent_dev", problem.id, code, problem.difficulty,
                                                  submitted_at=answer["ts"]))
    with dao.conn:
        if not dao.conn.in_transaction:
            dao.conn.execute("BEGIN IMMEDIATE")
        previous = saved_check(dao, problem.id, answer)
        if previous is not None:
            return JudgeResult(bool(previous[0]), None, previous[1], "", "", replayed=True)
        saved = save_judgement(result, dao)
    if saved.pending_save is None and not saved.replayed:
        try:
            payload = _self_check_payload(page, phase, answer, states, attempt_id=saved.attempt_id)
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
                prereq_problems = topic.problems[:idx]
                prereqs_total = len(prereq_problems)
                prereqs_done = 0
                for other in prereq_problems:
                    row = dao.conn.execute(
                        "SELECT 1 FROM attempts WHERE lang=? AND problem_id=? AND passed=1 LIMIT 1",
                        (lang, other.id),
                    ).fetchone()
                    if row:
                        prereqs_done += 1

                _page, phase, due = exercise_page(problem, topic, dao, now=now)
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

                latest_choice_correct = None
                latest_key_rubric_hit = None
                ev_row = dao.conn.execute(
                    "SELECT payload_json FROM learning_events WHERE event_type='self_check_assessed' "
                    "AND lang=? AND problem_id=? ORDER BY julianday(created_at) DESC, id DESC LIMIT 1",
                    (lang, problem.id),
                ).fetchone()
                if ev_row and ev_row[0]:
                    try:
                        p = json.loads(ev_row[0])
                        if p.get("phase") == "transfer":
                            latest_choice_correct = p.get("choice_correct")
                            latest_key_rubric_hit = p.get("key_rubric_hit")
                    except (TypeError, ValueError):
                        pass

                if transfer_passed > 0:
                    status = "completed"
                    hours_remaining = 0.0
                elif phase == "transfer":
                    status = "ready"
                    hours_remaining = 0.0
                elif due is not None:
                    status = "waiting_48h"
                    hours_remaining = max(0.0, round((due - now).total_seconds() / 3600.0, 1))
                else:
                    status = "locked_prereqs"
                    hours_remaining = None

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
