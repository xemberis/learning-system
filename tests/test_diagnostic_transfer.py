"""Diagnostic recovery uses the same data shown by diagnosis, home, and paths."""
from contextlib import closing
import json

import pytest

from api.routes.dashboard import confirm_import, export_data, preview_import
from api.routes.diagnostic import get_diagnostic, submit_diagnostic
from api.routes.paths import list_paths
from api.routes.system import get_home
from api.schemas import DiagnosticSubmitRequest, ImportPayloadRequest
from core.diagnostic import DIAGNOSTIC_QUESTIONS, RECOMMENDATIONS
from core.progress import ProgressDAO


RESULT = "diagnostic_result"
RECOMMENDATION = "diagnostic_recommendation"
DEST_TIME = "2026-01-02T00:30:00Z"
LATER = "2026-01-01T19:45:00-05:00"
EARLIER = "2026-01-02T08:15:00+08:00"
TIE = "2026-01-02T08:30:00+08:00"


@pytest.fixture
def two_devices(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_TEST_MODE", "1")
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "never-opened.sqlite3"))
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.delenv("RUNNER_SECURITY_MODE", raising=False)
    with closing(ProgressDAO(str(tmp_path / "source.sqlite3"))) as source, \
         closing(ProgressDAO(str(tmp_path / "target.sqlite3"))) as dest:
        yield source, dest


def _mark_clock(db, stamp):
    with db.conn:
        db.conn.execute("UPDATE meta SET updated_ts=? WHERE key IN (?,?)", (stamp, RESULT, RECOMMENDATION))


def _submit(db, stamp, correct=True):
    choices = {q["id"]: q["answer"] if correct else (q["answer"] + 1) % len(q["options"])
               for q in DIAGNOSTIC_QUESTIONS}
    response = submit_diagnostic(DiagnosticSubmitRequest(answers=choices), dao=db)
    _mark_clock(db, stamp)
    return response


def _visible(db):
    diagnostic = get_diagnostic(dao=db)
    assert get_home(dao=db)["diagnostic"] == diagnostic["result"]
    assert list_paths(dao=db)["diagnostic"] == diagnostic["result"]
    return diagnostic["result"], diagnostic["review"]


def _backup(db):
    return ImportPayloadRequest(content=export_data(dao=db).body.decode("utf-8"))


def _transfer(dest, archive):
    before = _visible(dest)
    expected = preview_import(archive)["counts"]
    assert _visible(dest) == before
    assert expected["meta"] == len(json.loads(archive.content)["data"]["meta"])
    outcome = confirm_import(archive, dao=dest)
    if outcome["stats"] is not None:
        assert outcome["stats"]["meta"] == expected["meta"]
    return outcome


def _overlap(db, label):
    db.record_judgement("python", "python/01_hello_and_vars/01_hello_world", label, True, "",
                        update_review=True, difficulty=1, dedup_minutes=0, rubric=None)


@pytest.mark.parametrize("source_stamp,source_wins", [(EARLIER, False), (TIE, False), (LATER, True)])
def test_two_devices_choose_diagnostic_by_business_time(two_devices, source_stamp, source_wins):
    source, dest = two_devices
    other = _submit(source, source_stamp, correct=False)
    local = _submit(dest, DEST_TIME)
    _overlap(source, "source synthetic answer")
    _overlap(dest, "target synthetic answer")
    assert _transfer(dest, _backup(source))["stats"]["attempts"] == 1
    chosen = other if source_wins else local
    assert _visible(dest) == (chosen["result"], chosen["review"])
    assert dest.get_meta(RECOMMENDATION) == chosen["result"]["recommendation_key"]
    assert dest.total_attempts() == 2
    assert _visible(source) == (other["result"], other["review"])


def test_self_import_and_different_export_timestamp_keep_same_diagnosis(two_devices):
    source, _ = two_devices
    local = _submit(source, DEST_TIME)
    _overlap(source, "same-machine synthetic answer")
    archive = _backup(source)
    payload = json.loads(archive.content)
    stored = {row["key"]: row["value"] for row in payload["data"]["meta"]}
    assert json.loads(stored[RESULT])["choices"] == local["result"]["choices"]
    assert json.loads(stored[RESULT])["quiz_version"] == local["result"]["quiz_version"]
    assert _transfer(source, archive)["stats"]["attempts"] == 0
    payload["exported_at"] = "2040-01-01"
    repeated = _transfer(source, ImportPayloadRequest(content=json.dumps(payload, indent=2)))
    assert repeated["duplicate"] and repeated["stats"] is None
    assert source.total_attempts() == 1
    assert _visible(source) == (local["result"], local["review"])


@pytest.mark.parametrize("legacy,stamp", [
    ({"total_correct": 3, "total_questions": 6,
      "recommendation": {"path": "agent_mastery", "milestone": "a1", "message": "archived wording"}}, None),
    ({"total_correct": 3, "total_questions": 6, "recommendation_key": "has_python",
      "quiz_version": "a version not available here", "choices": {"old_question": 1}}, LATER),
])
def test_readable_legacy_score_restores_without_inventing_review(two_devices, legacy, stamp):
    source, dest = two_devices
    if stamp is not None:
        _submit(dest, DEST_TIME)
    source.set_meta(RESULT, json.dumps(legacy))
    if stamp is not None:
        _mark_clock(source, stamp)
    payload = json.loads(_backup(source).content)
    if stamp is None:
        for row in payload["data"]["meta"]:
            if row["key"] == RESULT:
                row.pop("updated_ts")
    assert not _transfer(dest, ImportPayloadRequest(content=json.dumps(payload)))["duplicate"]
    result, review = _visible(dest)
    assert result["total_correct"] == 3
    assert result["recommendation"] == RECOMMENDATIONS["has_python"]
    assert review == []
    if stamp is None:
        local = _submit(dest, DEST_TIME)
        payload["data"]["meta"].append({"key": "old_format_marker", "value": "fixture",
                                        "updated_ts": ""})
        assert not _transfer(dest, ImportPayloadRequest(content=json.dumps(payload)))["duplicate"]
        assert _visible(dest) == (local["result"], local["review"])
    else:
        assert dest.get_meta(RECOMMENDATION) == "has_python"


@pytest.mark.parametrize("unreadable", [
    "not JSON",
    '{"total_correct": 7, "total_questions": 6, "recommendation_key": "zero_base"}',
    '{"total_correct": 3, "total_questions": 6, "recommendation_key": "future", '
    '"recommendation": {"path": "future_path", "milestone": "future_stage"}}',
])
def test_unreadable_newer_archive_keeps_readable_local_result(two_devices, unreadable):
    source, dest = two_devices
    local = _submit(dest, DEST_TIME)
    source.set_meta_batch({RESULT: unreadable, RECOMMENDATION: "zero_base", "another_setting": "preserved"})
    _mark_clock(source, LATER)
    _overlap(source, "other useful history")
    archive = _backup(source)
    assert _transfer(dest, archive)["stats"]["attempts"] == 1
    assert _visible(dest) == (local["result"], local["review"])
    assert dest.get_meta(RECOMMENDATION) == "all_good"
    assert dest.get_meta("another_setting") == "preserved"
    assert source.get_meta(RESULT) == unreadable
    assert _transfer(dest, archive)["duplicate"]


def test_older_readable_archive_repairs_unreadable_local_entry(two_devices):
    source, dest = two_devices
    other = _submit(source, EARLIER, correct=False)
    dest.set_meta_batch({RESULT: "broken legacy value", RECOMMENDATION: "all_good"})
    _mark_clock(dest, DEST_TIME)
    assert _visible(dest) == (None, [])
    assert not _transfer(dest, _backup(source))["duplicate"]
    assert _visible(dest) == (other["result"], other["review"])
    assert dest.get_meta(RECOMMENDATION) == "zero_base"


def test_archive_without_any_readable_diagnosis_keeps_opaque_meta(two_devices):
    source, dest = two_devices
    future = '{"total_correct": 3, "total_questions": 6, "recommendation_key": "future"}'
    source.set_meta_batch({RESULT: future, RECOMMENDATION: "future"})
    _mark_clock(source, LATER)
    dest.set_meta(RESULT, "broken legacy value")
    _mark_clock(dest, DEST_TIME)
    assert not _transfer(dest, _backup(source))["duplicate"]
    assert dest.get_meta(RESULT) == future
    assert _visible(dest) == (None, [])
