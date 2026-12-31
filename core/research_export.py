"""Learning validity summary & structured research export (compatible with psy-analysis).

Exclude code, free-text reasoning, evidence quotes and AI feedback prose.
Exact timestamps and local attempt IDs remain linkable. Review before sharing.
"""
from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from typing import Dict, List, Optional

from core.behavior_diag import diagnose_problem_state, evaluate_strategy_replay
from core.metacognition import summarize_calibration
from core.progress import ProgressDAO
from core.self_check import transfer_readiness

CSV_COLUMNS = [
    "attempt_id",
    "ts_utc",
    "local_date",
    "lang",
    "topic_slug",
    "problem_id",
    "judge_mode",
    "phase",
    "rubric_version",
    "passed",
    "choice_correct",
    "key_rubric_hit",
    "rubric_hit_n",
    "rubric_uncertain_n",
    "rubric_miss_n",
    "confidence",
    "calibration",
    "evidence_anchored",
    "duration_sec",
    "hints_viewed",
    "lesson_opened",
    "is_delayed_transfer",
    "diag_state",
    "feedback_source",
    "feedback_verified",
]


def build_validity_summary(dao: ProgressDAO, *, days: Optional[int] = 30) -> Dict:
    """Aggregate metacognitive calibration, 48h transfer return rate, uncertainty & replay."""
    from core.attempt_observations import linked_events, assessed_attempt
    from core.progress import _local_time_window, _event_window

    # Count each saved answer once, using the submission day, even if the
    # client submitted corrections after midnight. No browser page limits.
    window = _local_time_window(days) if days is not None else "1"
    attempts = dao.conn.execute(
        "SELECT id, lang, problem_id, passed FROM attempts "
        f"WHERE problem_id NOT GLOB 'AI_VARIANT::*' AND {window}"
    ).fetchall()
    owners = {n: (lang, pid) for n, lang, pid, _ in attempts}
    latest = {}
    for n, kind, _, event in linked_events(dao, owners, feedback=True, open_scores=True):
        latest.setdefault((n, kind), event)

    cal_records, open_events, fb_events = [], [], []
    for n, _, _, passed in attempts:
        sc = latest.get((n, "self_check_assessed"))
        tm = latest.get((n, "attempt_telemetry"))
        if sc or tm:
            answer = assessed_attempt(passed, sc or tm)
            anchor = _bit((sc or {}).get("evidence_anchored"))
            if anchor != "":
                answer["evidence_anchored"] = bool(anchor)
            cal_records.append(answer)
        graded = latest.get((n, "ai_open_scored"))
        if graded:
            open_events.append(graded)
        verified = latest.get((n, "feedback_verified"))
        if verified and _bit(verified.get("verified")) != "":
            fb_events.append(verified)
    calibration = summarize_calibration(cal_records, min_samples=5)

    transfers = transfer_readiness(dao)
    unlocked_or_done = [t for t in transfers if t["status"] in ("ready", "completed")]
    returned = [t for t in unlocked_or_done if t["transfer_attempts"] > 0]
    passed_transfers = [t for t in returned if t["transfer_passed"] > 0]
    choice = [t["latest_choice_correct"] for t in returned if t["latest_choice_correct"] is not None]
    rubric = [t["latest_key_rubric_hit"] for t in returned if t["latest_key_rubric_hit"] is not None]
    transfer_summary = {
        "items": transfers,
        "total_defined": len(transfers),
        "ready_count": sum(1 for t in transfers if t["status"] == "ready"),
        "waiting_count": sum(1 for t in transfers if t["status"] == "waiting_48h"),
        "completed_count": sum(1 for t in transfers if t["status"] == "completed"),
        "unlocked_total": len(unlocked_or_done),
        "returned_count": len(returned),
        "return_rate": round(len(returned) / len(unlocked_or_done), 3) if unlocked_or_done else None,
        "transfer_pass_rate": round(len(passed_transfers) / len(returned), 3) if returned else None,
        "option_hits": sum(choice),
        "option_total": len(choice),
        "option_accuracy": round(sum(choice) / len(choice), 3) if choice else None,
        "key_rubric_hits": sum(rubric),
        "key_rubric_total": len(rubric),
        "key_rubric_accuracy": round(sum(rubric) / len(rubric), 3) if rubric else None,
    }

    # Three-state rubric distribution + open-question boundary/uncertain ratio
    hit_n = uncertain_n = miss_n = 0
    for record in cal_records:
        states = record["rubric_states"]
        hit_n += states.count("hit")
        uncertain_n += states.count("uncertain")
        miss_n += states.count("miss")
    total_sc_items = hit_n + uncertain_n + miss_n
    open_boundary = sum(_bit(e.get("needs_review")) == 1 for e in open_events)
    open_must_fail = sum(_bit(e.get("must_pass_failed")) == 1 for e in open_events)

    by_source: Dict[str, Dict[str, int]] = defaultdict(lambda: {"verified": 0, "total": 0})
    for e in fb_events:
        src = _source(e.get("source")) or "unknown"
        by_source[src]["total"] += 1
        by_source[src]["verified"] += _bit(e.get("verified"))
    feedback_verification = {
        src: {
            "verified": v["verified"],
            "total": v["total"],
            "rate": round(v["verified"] / v["total"], 3) if v["total"] else None,
        }
        for src, v in by_source.items()
    }

    # Skip reasons distribution (explicitly tracking 'unknown')
    skip_reasons: Dict[str, int] = defaultdict(int)
    window, params = _event_window(days) if days is not None else ("1", ())
    for raw, in dao.conn.execute(
        f"SELECT payload_json FROM learning_events WHERE event_type='problem_skipped' AND {window}", params
    ):
        try:
            payload = json.loads(raw or "{}")
        except (TypeError, ValueError, RecursionError):
            payload = {}
        reason = payload.get("reason") if isinstance(payload, dict) else None
        if reason not in ("concept_gap", "expression_stuck", "no_time"):
            reason = "unknown"
        skip_reasons[reason] += 1

    strategy_replay = evaluate_strategy_replay(dao)

    has_observations = bool(
        calibration["rated_count"]
        or total_sc_items
        or open_events
        or fb_events
        or skip_reasons
        or transfer_summary["ready_count"]
        or transfer_summary["completed_count"]
        or transfer_summary["waiting_count"]
    )

    return {
        "has_observations": has_observations,
        "calibration": calibration,
        "transfers": transfer_summary,
        "uncertainty": {
            "self_check_hit": hit_n,
            "self_check_uncertain": uncertain_n,
            "self_check_miss": miss_n,
            "self_check_uncertain_rate": round(uncertain_n / total_sc_items, 3) if total_sc_items else None,
            "open_scored_total": len(open_events),
            "open_needs_review": open_boundary,
            "open_must_pass_failed": open_must_fail,
            "open_boundary_rate": round(open_boundary / len(open_events), 3) if open_events else None,
            "skip_total": sum(skip_reasons.values()),
            "skip_reasons": dict(skip_reasons),
        },
        "feedback_verification": feedback_verification,
        "strategy_replay": strategy_replay,
    }


def _problem_modes() -> Dict[tuple, str]:
    from core.loader import load_language
    modes = {}
    for lang in ("python", "sql", "r", "agent_dev"):
        for topic in load_language(lang):
            for p in topic.problems:
                modes[(lang, p.id)] = p.judge_mode
    return modes


_SOURCES = frozenset({"ai_review", "local_rule", "degraded", "unknown"})


def _source(value):
    return value if isinstance(value, str) and value in _SOURCES else ""


def _bit(value):
    return int(value) if type(value) in (int, bool) and value in (0, 1) else ""



def _export_clock(stamp):
    from datetime import timezone
    from core.record_time import utc_key

    parsed = utc_key(stamp)
    if parsed is None:
        return "", ""
    instant, fraction = parsed
    iso = instant.isoformat() + ("." + fraction if fraction else "") + "Z"
    try:
        day = instant.replace(tzinfo=timezone.utc).astimezone().date().isoformat()
    except (OverflowError, OSError, ValueError):
        day = ""
    return iso, day


def _latest_export_events(dao, attempts):
    from core.attempt_observations import linked_events

    selected = {}
    for number, kind, _stamp, event in linked_events(dao, attempts, feedback=True):
        selected.setdefault((number, kind), event)
    return selected


def build_research_rows(dao: ProgressDAO) -> List[Dict]:
    """One observation per non-variant attempt. Never copy arbitrary event text."""
    import re
    from core.attempt_observations import assessed_attempt, count_value

    modes = _problem_modes()
    attempts = dao.conn.execute(
        "SELECT id, lang, problem_id, passed, ts FROM attempts "
        "WHERE problem_id NOT GLOB 'AI_VARIANT::*' ORDER BY record_utc(ts) ASC, id ASC"
    ).fetchall()
    events = _latest_export_events(dao, {a: (lang, pid) for a, lang, pid, *_ in attempts})
    # The diagnostic uses at most two attempts for pass/fail classification,
    # the current duration, and the last rated confidence. Keep those separate.
    last_attempt = {}
    last_rated = {}
    unknown = {}
    rows: List[Dict] = []
    for att_id, lang, pid, passed_int, ts in attempts:
        passed = bool(passed_int)
        key = (lang, pid)
        sc = events.get((att_id, "self_check_assessed"), {})
        tm = events.get((att_id, "attempt_telemetry"), {})
        fb = events.get((att_id, "feedback_verified"), {})
        current = assessed_attempt(passed, sc or tm)
        conf = current["confidence"]
        states = current["rubric_states"]
        cal = current["calibration"]
        duration = current["duration_sec"]
        prior = [last_attempt[key]] if key in last_attempt else []
        rated = [last_rated[key]] if key in last_rated else []
        diag = diagnose_problem_state([current, *prior], [current, *rated])
        last_attempt[key] = current
        if conf != "unknown":
            last_rated[key] = current

        # Only catalog identifiers are safe to reproduce verbatim. Keep
        # retired / unknown items linkable within this export, not across files.
        if key in modes:
            lang_out, pid_out = key
            topic = pid.split("/")[1] if "/" in pid else ""
        else:
            lang_out = lang if lang in ("agent_dev", "r", "python", "sql") else "unknown"
            pid_out = unknown.setdefault(key, f"unknown/{len(unknown)+1}")
            topic = ""
        phase = sc.get("phase")
        if phase not in ("transfer", "practice"):
            phase = "" if modes.get(key) == "self_check" else "practice"
        version = sc.get("rubric_version")
        if not isinstance(version, str) or not re.fullmatch("[a-fA-F0-9]{12}", version):
            version = ""
        utc, local_date = _export_clock(ts)
        rows.append({
            "attempt_id": att_id,
            "ts_utc": utc,
            "local_date": local_date,
            "lang": lang_out,
            "topic_slug": topic,
            "problem_id": pid_out,
            "judge_mode": modes.get(key, "unknown"),
            "phase": phase,
            "rubric_version": version,
            "passed": int(passed),
            "choice_correct": _bit(sc.get("choice_correct")),
            "key_rubric_hit": _bit(sc.get("key_rubric_hit")),
            "rubric_hit_n": states.count("hit") if states else "",
            "rubric_uncertain_n": states.count("uncertain") if states else "",
            "rubric_miss_n": states.count("miss") if states else "",
            "confidence": conf,
            "calibration": cal,
            "evidence_anchored": _bit(sc.get("evidence_anchored")),
            "duration_sec": duration,
            "hints_viewed": count_value(tm.get("hints_viewed")),
            "lesson_opened": _bit(tm.get("lesson_opened")),
            "is_delayed_transfer": int(phase == "transfer"),
            "diag_state": diag["state"],
            "feedback_source": _source(fb.get("source")) or _source(tm.get("feedback_source")),
            "feedback_verified": _bit(fb.get("verified")),
        })
    return rows


def export_research_csv(dao: ProgressDAO) -> str:
    """Export structured long-format CSV (UTF-8 with BOM for Excel/R/psy-analysis)."""
    rows = build_research_rows(dao)
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


def export_research_jsonl(dao: ProgressDAO) -> str:
    """Export structured JSONL records (one JSON object per line)."""
    rows = build_research_rows(dao)
    return "\n".join(json.dumps(row, ensure_ascii=False, allow_nan=False) for row in rows) + ("\n" if rows else "")
