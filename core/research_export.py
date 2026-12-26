"""Learning validity summary & anonymized research export (compatible with psy-analysis).

Strictly anonymized: NEVER exports user code, free-text reasoning, evidence quotes,
or AI feedback prose. Only exports structured behavioral & psychometric observations.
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
    sc_events = dao.events_by_type(("self_check_assessed",), days=days)
    telem_events = dao.events_by_type(("attempt_telemetry",), days=days)
    open_events = dao.events_by_type(("ai_open_scored",), days=days)
    fb_events = dao.events_by_type(("feedback_verified",), days=days)
    skip_events = dao.events_by_type(("problem_skipped",), days=days)

    cal_records = [e["payload"] for e in sc_events] + [e["payload"] for e in telem_events]
    calibration = summarize_calibration(cal_records, min_samples=5)

    transfers = transfer_readiness(dao)
    unlocked_or_done = [t for t in transfers if t["status"] in ("ready", "completed")]
    returned = [t for t in unlocked_or_done if t["transfer_attempts"] > 0]
    passed_transfers = [t for t in returned if t["transfer_passed"] > 0]
    choice_hits = [t for t in returned if t["latest_choice_correct"] is True]
    rubric_hits = [t for t in returned if t["latest_key_rubric_hit"] is True]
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
        "option_accuracy": round(len(choice_hits) / len(returned), 3) if returned else None,
        "key_rubric_accuracy": round(len(rubric_hits) / len(returned), 3) if returned else None,
    }

    # Three-state rubric distribution + open-question boundary/uncertain ratio
    hit_n = uncertain_n = miss_n = 0
    for e in sc_events:
        for state in (e["payload"].get("rubric_states") or []):
            if state == "hit":
                hit_n += 1
            elif state == "uncertain":
                uncertain_n += 1
            elif state == "miss":
                miss_n += 1
    total_sc_items = hit_n + uncertain_n + miss_n
    open_boundary = sum(1 for e in open_events if e["payload"].get("needs_review"))
    open_must_fail = sum(1 for e in open_events if e["payload"].get("must_pass_failed"))

    # Feedback evidence verification by source (07 AI Ageism)
    by_source: Dict[str, Dict[str, int]] = defaultdict(lambda: {"verified": 0, "total": 0})
    for e in fb_events:
        src = str(e["payload"].get("source") or "unknown")
        by_source[src]["total"] += 1
        if e["payload"].get("verified"):
            by_source[src]["verified"] += 1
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
    for e in skip_events:
        skip_reasons[str(e["payload"].get("reason") or "unknown")] += 1

    strategy_replay = evaluate_strategy_replay(dao)

    has_observations = bool(
        calibration["rated_count"]
        or total_sc_items
        or open_events
        or fb_events
        or skip_events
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
            "skip_total": len(skip_events),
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


def build_research_rows(dao: ProgressDAO) -> List[Dict]:
    """Build flat, strictly anonymized observation rows (zero code / zero free-text)."""
    modes = _problem_modes()
    attempts = dao.conn.execute(
        "SELECT id, lang, problem_id, passed, ts FROM attempts "
        "WHERE problem_id NOT GLOB 'AI_VARIANT::*' ORDER BY julianday(ts) ASC, id ASC"
    ).fetchall()

    sc_by_att: Dict[int, Dict] = {}
    telem_by_att: Dict[int, Dict] = {}
    fb_by_att: Dict[int, Dict] = {}
    for ev in dao.events_by_type(("self_check_assessed", "attempt_telemetry", "feedback_verified"), limit=10000):
        att_id = ev["payload"].get("attempt_id")
        if not isinstance(att_id, int):
            continue
        if ev["event_type"] == "self_check_assessed":
            sc_by_att[att_id] = ev["payload"]
        elif ev["event_type"] == "attempt_telemetry":
            telem_by_att[att_id] = ev["payload"]
        elif ev["event_type"] == "feedback_verified":
            fb_by_att[att_id] = ev["payload"]

    history_acc: Dict[tuple, List[Dict]] = defaultdict(list)
    telem_acc: Dict[tuple, List[Dict]] = defaultdict(list)
    rows: List[Dict] = []

    for att_id, lang, pid, passed_int, ts in attempts:
        passed = bool(passed_int)
        key = (lang, pid)
        parts = pid.split("/")
        topic_slug = parts[1] if len(parts) >= 2 else ""
        sc = sc_by_att.get(att_id, {})
        tm = telem_by_att.get(att_id, {})
        fb = fb_by_att.get(att_id, {})

        merged_telem = {**tm, **sc}
        history_acc[key].insert(0, {"passed": passed, "ts": ts})
        if merged_telem:
            telem_acc[key].insert(0, merged_telem)
        diag = diagnose_problem_state(history_acc[key], telem_acc[key])

        states = sc.get("rubric_states") if isinstance(sc.get("rubric_states"), list) else []
        phase = sc.get("phase") or ("practice" if modes.get(key) != "self_check" else "")
        local_date = str(ts)[:10] if ts else ""
        rows.append({
            "attempt_id": att_id,
            "ts_utc": ts or "",
            "local_date": local_date,
            "lang": lang,
            "topic_slug": topic_slug,
            "problem_id": pid,
            "judge_mode": modes.get(key, "unknown"),
            "phase": phase,
            "rubric_version": sc.get("rubric_version", ""),
            "passed": int(passed),
            "choice_correct": "" if "choice_correct" not in sc else int(bool(sc["choice_correct"])),
            "key_rubric_hit": "" if "key_rubric_hit" not in sc else int(bool(sc["key_rubric_hit"])),
            "rubric_hit_n": sum(1 for s in states if s == "hit") if states else "",
            "rubric_uncertain_n": sum(1 for s in states if s == "uncertain") if states else "",
            "rubric_miss_n": sum(1 for s in states if s == "miss") if states else "",
            "confidence": merged_telem.get("confidence", "unknown"),
            "calibration": merged_telem.get("calibration", "unrated"),
            "evidence_anchored": "" if "evidence_anchored" not in sc else int(bool(sc["evidence_anchored"])),
            "duration_sec": "" if merged_telem.get("duration_sec") is None else merged_telem["duration_sec"],
            "hints_viewed": "" if tm.get("hints_viewed") is None else tm["hints_viewed"],
            "lesson_opened": "" if "lesson_opened" not in tm else int(bool(tm["lesson_opened"])),
            "is_delayed_transfer": int(phase == "transfer"),
            "diag_state": diag["state"],
            "feedback_source": fb.get("source", ""),
            "feedback_verified": "" if "verified" not in fb else int(bool(fb["verified"])),
        })
    return rows


def export_research_csv(dao: ProgressDAO) -> str:
    """Export anonymized long-format CSV (UTF-8 with BOM for Excel/R/psy-analysis)."""
    rows = build_research_rows(dao)
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


def export_research_jsonl(dao: ProgressDAO) -> str:
    """Export anonymized JSONL records (one JSON object per line)."""
    rows = build_research_rows(dao)
    return "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + ("\n" if rows else "")
