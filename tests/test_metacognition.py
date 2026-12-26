"""Unit tests for core/metacognition.py (01/02/04/06 papers)."""
import pytest

from core.metacognition import (
    calibration_outcome,
    content_version_hash,
    normalize_confidence,
    normalize_rubric_marks,
    summarize_calibration,
)


def test_content_version_hash_changes_on_rubric_or_statement_edit():
    page_a = {"statement": "S1", "options": ["A", "B"], "correct": 0, "rubric": ["r1", "r2", "r3"]}
    page_b = {**page_a, "rubric": ["r1", "r2_revised", "r3"]}
    h1 = content_version_hash(page_a)
    h2 = content_version_hash(page_b)
    assert len(h1) == 12
    assert h1 == content_version_hash(page_a)
    assert h1 != h2


def test_normalize_rubric_marks_supports_bool_and_three_state():
    assert normalize_rubric_marks([True, False, True]) == ["hit", "miss", "hit"]
    assert normalize_rubric_marks(["hit", "uncertain", "miss"]) == ["hit", "uncertain", "miss"]
    with pytest.raises(ValueError):
        normalize_rubric_marks(["hit", "invalid", "miss"])
    with pytest.raises(ValueError):
        normalize_rubric_marks([True, True])


def test_calibration_outcome_classifications():
    assert calibration_outcome("unknown", True) == "unrated"
    assert calibration_outcome("high", False) == "overconfident"
    assert calibration_outcome("high", True, has_uncertain=True) == "overconfident"
    assert calibration_outcome("high", True) == "calibrated"
    assert calibration_outcome("low", True) == "underconfident"
    assert calibration_outcome("low", False) == "calibrated"
    assert calibration_outcome("medium", True) == "moderate_hit"
    assert calibration_outcome("medium", False) == "moderate_miss"
    assert normalize_confidence("HIGH") == "high"
    assert normalize_confidence("invalid") == "unknown"


def test_summarize_calibration_enforces_min_sample_guard():
    records = [
        {"confidence": "high", "passed": False, "rubric_states": ["miss", "uncertain", "hit"], "evidence_anchored": True},
        {"confidence": "low", "passed": True, "rubric_states": ["hit", "hit", "hit"], "evidence_anchored": False},
        {"confidence": "unknown", "passed": True, "rubric_states": ["hit", "hit", "miss"], "evidence_anchored": True},
    ]
    summary = summarize_calibration(records, min_samples=5)
    assert summary["rated_count"] == 2
    assert summary["unrated_count"] == 1
    assert summary["sufficient"] is False
    assert summary["overconfident_count"] == 1
    assert summary["underconfident_count"] == 1
    assert summary["brier_score"] is not None
    assert summary["uncertain_item_rate"] == round(1 / 9, 3)
    assert summary["evidence_anchor_rate"] == round(2 / 3, 3)
