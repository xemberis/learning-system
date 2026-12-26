"""Tests for core/research_export.py: anonymization, validity summary, and cross-machine transfer."""
import csv
import io
import json

import pytest

from core.data_portability import export_all, import_archive_once
from core.loader import find_problem
from core.progress import ProgressDAO
from core.research_export import (
    CSV_COLUMNS,
    build_validity_summary,
    export_research_csv,
    export_research_jsonl,
)
from core.self_check import exercise_page, freeze_answer, save_check


@pytest.fixture
def dao(tmp_path):
    d = ProgressDAO(str(tmp_path / "exp.db"))
    yield d
    d.close()


def test_research_export_is_strictly_anonymized_and_parseable(dao):
    secret_code = "SECRET_PRIVATE_CODE_TOKEN_9981"
    secret_reason = "SECRET_STUDENT_REASON_TEXT_7742"
    dao.record_judgement("python", "python/01_hello_and_vars/01_hello_world", secret_code, True, "SECRET_FEEDBACK_5512",
                         True, 1, dedup_minutes=0, rubric=None)

    topic, e05 = find_problem("agent_dev", "agent_dev/16_scoring_rubric/e05")
    page, phase, _ = exercise_page(e05, topic, dao)
    ans = freeze_answer(dao, e05.id, phase, page["correct"], secret_reason,
                        confidence="high", evidence_quote="SECRET_QUOTE_3319", duration_sec=35)
    save_check(dao, e05, page, phase, ans, ["hit", "uncertain", "miss"])

    csv_text = export_research_csv(dao)
    jsonl_text = export_research_jsonl(dao)

    for leaked in (secret_code, secret_reason, "SECRET_FEEDBACK_5512", "SECRET_QUOTE_3319"):
        assert leaked not in csv_text
        assert leaked not in jsonl_text

    assert csv_text.startswith("\ufeff")
    rows = list(csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff"))))
    assert list(rows[0].keys()) == CSV_COLUMNS
    assert len(rows) == 2

    json_rows = [json.loads(line) for line in jsonl_text.strip().splitlines()]
    assert len(json_rows) == 2
    sc_row = next(r for r in json_rows if r["problem_id"] == e05.id)
    assert sc_row["rubric_uncertain_n"] == 1
    assert sc_row["confidence"] == "high"
    assert sc_row["evidence_anchored"] == 1

    validity = build_validity_summary(dao, days=30)
    assert validity["has_observations"] is True
    assert validity["calibration"]["overconfident_count"] == 1
    assert validity["uncertainty"]["self_check_uncertain"] == 1


def test_self_check_events_remap_attempt_id_across_machines(tmp_path):
    src = ProgressDAO(str(tmp_path / "src.db"))
    dst = ProgressDAO(str(tmp_path / "dst.db"))
    try:
        # Pre-seed dst with 2 attempts so transferred attempt gets id=3
        dst.record_judgement("python", "python/01_hello_and_vars/01_hello_world", "a", True, "", False, 1, dedup_minutes=0, rubric=None)
        dst.record_judgement("python", "python/01_hello_and_vars/02_variables", "b", True, "", False, 1, dedup_minutes=0, rubric=None)

        topic, e05 = find_problem("agent_dev", "agent_dev/16_scoring_rubric/e05")
        page, phase, _ = exercise_page(e05, topic, src)
        ans = freeze_answer(src, e05.id, phase, page["correct"], "原句依据", confidence="medium")
        res = save_check(src, e05, page, phase, ans, ["hit", "hit", "hit"])
        assert res.attempt_id == 1

        archive = export_all(src)
        stats = import_archive_once(dst, archive["data"])
        assert stats is not None and stats["attempts"] == 1

        evs = dst.events_by_type(("self_check_assessed",), lang="agent_dev", problem_id=e05.id)
        assert len(evs) == 1
        assert evs[0]["payload"]["attempt_id"] == 3  # remapped from 1 -> 3!
    finally:
        src.close()
        dst.close()
