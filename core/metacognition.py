"""Metacognition, 3-state rubric normalization, and content version fingerprinting.

Pure, zero-UI helpers grounded in:
- 01 LLM Psychometrics (construct separation & validity)
- 02 GPV (evidence anchoring & separating unobserved/uncertain from missing/wrong)
- 04 AWARE (content/rubric version audit trail)
- 06 Meta-R1 (pre-reveal confidence calibration & Brier error)
"""
from __future__ import annotations

import hashlib
import json
from typing import Iterable, Optional, Sequence

CONFIDENCE_LEVELS = (
    ("unknown", "暂不评估", None),
    ("low", "低把握（≤40%）", 0.30),
    ("medium", "中把握（~65%）", 0.65),
    ("high", "高把握（≥85%）", 0.90),
)
CONFIDENCE_MAP = {key: prob for key, _, prob in CONFIDENCE_LEVELS}
CONFIDENCE_LABELS = {key: label for key, label, _ in CONFIDENCE_LEVELS}

RUBRIC_STATES = ("miss", "uncertain", "hit")
RUBRIC_STATE_LABELS = {
    "miss": "未写到",
    "uncertain": "不确定",
    "hit": "已写到",
}


def normalize_confidence(value: Optional[str]) -> str:
    """Coerce arbitrary confidence input to a canonical key."""
    if isinstance(value, str):
        key = value.strip().lower()
        if key in CONFIDENCE_MAP:
            return key
    return "unknown"


def content_version_hash(page: dict) -> str:
    """Stable 12-char SHA-256 fingerprint of a self-check page & rubric."""
    payload = {
        "statement": str(page.get("statement") or ""),
        "options": list(page.get("options") or []),
        "correct": page.get("correct"),
        "rubric": list(page.get("rubric") or []),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def normalize_rubric_marks(marks: Sequence, *, expected_len: int = 3) -> list[str]:
    """Accept legacy list[bool] or 3-state strings ('miss'|'uncertain'|'hit')."""
    if not isinstance(marks, (list, tuple)) or len(marks) != expected_len:
        raise ValueError("核对表不完整")
    out: list[str] = []
    for item in marks:
        if type(item) is bool:
            out.append("hit" if item else "miss")
        elif isinstance(item, str) and item in RUBRIC_STATES:
            out.append(item)
        else:
            raise ValueError("核对表不完整")
    return out


def calibration_outcome(confidence_key: Optional[str], passed: bool, *, has_uncertain: bool = False) -> str:
    """Classify pre-reveal confidence vs. observed outcome."""
    key = normalize_confidence(confidence_key)
    if key == "unknown":
        return "unrated"
    if key == "high":
        return "calibrated" if (passed and not has_uncertain) else "overconfident"
    if key == "low":
        return "underconfident" if (passed and not has_uncertain) else "calibrated"
    return "moderate_hit" if passed else "moderate_miss"


def summarize_calibration(records: Iterable[dict], *, min_samples: int = 5) -> dict:
    """Aggregate metacognitive calibration metrics with explicit sample-size guard."""
    rated = 0
    unrated = 0
    from decimal import Decimal

    losses = {(key, success): (Decimal(str(prob)) - int(success)) ** 2
              for key, prob in CONFIDENCE_MAP.items() if prob is not None
              for success in (True, False)}
    brier_sum = Decimal(0)
    overconfident = 0
    underconfident = 0
    calibrated = 0
    total_rubric_items = 0
    uncertain_items = 0
    anchored_count = 0
    total_with_anchor_field = 0

    for rec in records:
        if not isinstance(rec, dict):
            continue
        conf = normalize_confidence(rec.get("confidence"))
        passed = bool(rec.get("passed"))
        states = rec.get("rubric_states")
        has_uncertain = False
        if isinstance(states, list) and states:
            total_rubric_items += len(states)
            u_cnt = sum(1 for s in states if s == "uncertain")
            uncertain_items += u_cnt
            has_uncertain = u_cnt > 0
        elif rec.get("uncertain_count"):
            has_uncertain = True

        if "evidence_anchored" in rec:
            total_with_anchor_field += 1
            if rec.get("evidence_anchored"):
                anchored_count += 1

        prob = CONFIDENCE_MAP.get(conf)
        if prob is None:
            unrated += 1
            continue
        rated += 1
        brier_sum += losses[conf, passed and not has_uncertain]
        outcome = calibration_outcome(conf, passed, has_uncertain=has_uncertain)
        if outcome == "overconfident":
            overconfident += 1
        elif outcome == "underconfident":
            underconfident += 1
        elif outcome == "calibrated":
            calibrated += 1

    return {
        "rated_count": rated,
        "unrated_count": unrated,
        "sufficient": rated >= min_samples,
        "min_samples": min_samples,
        "brier_score": float(round(brier_sum / rated, 3)) if rated else None,
        "overconfident_count": overconfident,
        "underconfident_count": underconfident,
        "calibrated_count": calibrated,
        "uncertain_item_rate": round(uncertain_items / total_rubric_items, 3) if total_rubric_items else None,
        "anchor_count": anchored_count,
        "anchor_total": total_with_anchor_field,
        "evidence_anchor_rate": round(anchored_count / total_with_anchor_field, 3) if total_with_anchor_field else None,
    }
