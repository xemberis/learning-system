"""Read structured evidence attached to a particular saved submission."""
import json

from core.metacognition import calibration_outcome, normalize_confidence, normalize_rubric_marks


def linked_events(dao, owners, *, feedback=False, open_scores=False):
    """Stream newest first. IDs alone are not enough after an import."""
    kinds = ["self_check_assessed", "attempt_telemetry"]
    if feedback:
        kinds.append("feedback_verified")
    if open_scores:
        kinds.append("ai_open_scored")
    if not owners:
        return
    marks = ",".join("?" for _ in kinds)
    for kind, lang, problem, raw, clock in dao.conn.execute(
        "SELECT event_type, lang, problem_id, payload_json, record_utc(created_at) AS stamp "
        f"FROM learning_events WHERE event_type IN ({marks}) ORDER BY stamp DESC, id DESC", kinds
    ):
        try:
            event = json.loads(raw or "{}")
        except (TypeError, ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        number = event.get("attempt_id")
        if type(number) is not int or owners.get(number) != (lang, problem):
            continue
        yield number, kind, clock, event


def count_value(value, upper=None):
    if type(value) is int and value >= 0 and (upper is None or value <= upper):
        return value
    return ""


def assessed_attempt(passed, payload):
    """Use the stored result and validated marks instead of a cached label."""
    conf = normalize_confidence(payload.get("confidence"))
    try:
        states = normalize_rubric_marks(payload.get("rubric_states"))
    except ValueError:
        states = []
    uncertain = states.count("uncertain") if states else (count_value(payload.get("uncertain_count"), 3) or 0)
    return {
        "passed": bool(passed),
        "confidence": conf,
        "rubric_states": states,
        "calibration": calibration_outcome(conf, bool(passed), has_uncertain=bool(uncertain)),
        "duration_sec": count_value(payload.get("duration_sec"), 3600),
        "uncertain_count": uncertain,
    }
