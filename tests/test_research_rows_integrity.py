"""Synthetic attempts only. Verify exported research data, not free-text backups."""
import csv
from datetime import datetime
import io
import json

import pytest

from core.progress import ProgressDAO
from core import research_export as export

PID = "python/01_hello_and_vars/01_hello_world"
SC = "agent_dev/16_scoring_rubric/e05"


@pytest.fixture
def dao(tmp_path):
    d = ProgressDAO(str(tmp_path / "obs.db"))
    yield d
    d.close()


def submit(d, pid=PID, lang="python", stamp="2026-03-01 23:01:00", passed=1):
    return d.conn.execute(
        "INSERT INTO attempts(lang, problem_id, code, passed, ts) VALUES (?,?,?,?,?)",
        (lang, pid, "PRIVATE_CODE", passed, stamp),
    ).lastrowid


def event(d, key, *, kind="attempt_telemetry", pid=PID, lang="python",
          stamp="2026-03-01 23:01:02", **fields):
    d.emit_event(kind, lang=lang, problem_id=pid, submitted_at=stamp,
                 payload={"attempt_id": key, **fields})


def test_research_latest_by_utc_then_id_and_source_fallback(dao):
    first = submit(dao)
    second = submit(dao)
    event(dao, first, kind="feedback_verified", source="local_rule", verified=False)
    event(dao, first, kind="feedback_verified", source="ai_review", verified=True)
    event(dao, first, kind="feedback_verified", source="degraded", verified=False,
          stamp="2026-03-02T02:01:00+06:00")
    event(dao, second, feedback_source="degraded", confidence="high", duration_sec=0)
    a,b = export.build_research_rows(dao)
    assert (a["feedback_source"],a["feedback_verified"]) == ("ai_review",1)
    assert b["feedback_source"] == "degraded" and b["feedback_verified"] == ""
    assert b["diag_state"] == "stable_progress"
    assert b["calibration"] == "calibrated" and b["duration_sec"] == 0


@pytest.mark.parametrize("key,lang,pid", [(True,"python",PID),(1,"r",PID),
                                           (1,"python",SC),("1","python",PID)])
def test_research_ignores_unrelated_events(dao,key,lang,pid):
    submit(dao)
    event(dao,key,lang=lang,pid=pid,confidence="high",duration_sec=12)
    assert export.build_research_rows(dao)[0]["confidence"] == "unknown"


@pytest.mark.parametrize("stamp,utc", [
    ("2026-03-01T00:01:00+14:00","2026-02-28T10:01:00Z"),
    ("2026-03-01 20:00:00.0000009Z","2026-03-01T20:00:00.0000009Z"),
    ("2026-03-01 23:59:59","2026-03-01T23:59:59Z"),
    ("PRIVATE_BAD_TS",""),
])
def test_research_clocks(dao,stamp,utc):
    submit(dao,stamp=stamp)
    row = export.build_research_rows(dao)[0]
    assert row["ts_utc"] == utc
    date = datetime.fromisoformat(utc.replace("Z","+00:00")).astimezone().date().isoformat() if utc else ""
    assert row["local_date"] == date


def test_no_free_text_in_either_format_and_unknown_topics_are_distinct(dao):
    first = submit(dao,SC,"agent_dev")
    event(dao,first,kind="self_check_assessed",lang="agent_dev",pid=SC,
          phase="PRIVATE_PHASE", rubric_version="PRIVATE_RUBRIC",confidence="PRIVATE_CONF",
          calibration="PRIVATE_CONF",duration_sec=["PRIVATE_TIME"],key_rubric_hit="false",
          choice_correct=None,rubric_states=["unknown","miss"],evidence_anchored="true")
    event(dao,first,kind="feedback_verified",lang="agent_dev",pid=SC,
          source="PRIVATE_NOTE",verified="no")
    for name in ("PRIVATE_A","PRIVATE_A","PRIVATE_B"):
        x = submit(dao,"misc/PRIVATE_TOPIC/"+name,"PRIVATE_LANG")
        event(dao,x,pid="misc/PRIVATE_TOPIC/"+name,lang="PRIVATE_LANG",
              hints_viewed={"text":"PRIVATE_HINT"},duration_sec=float("inf"),lesson_opened="no")
    text = export.export_research_jsonl(dao)
    csv_text = export.export_research_csv(dao)
    assert "PRIVATE_" not in text+csv_text and "Infinity" not in text
    a,b,c,d = [json.loads(line) for line in text.splitlines()]
    assert b["problem_id"] == c["problem_id"] != d["problem_id"]
    assert a["problem_id"] == SC and a["confidence"] == "unknown"
    for field in ("rubric_version","choice_correct","evidence_anchored","feedback_verified",
                  "key_rubric_hit","rubric_hit_n","rubric_miss_n","duration_sec"):
        assert a[field] == ""
    assert b["hints_viewed"] == b["duration_sec"] == b["lesson_opened"] == ""


def test_older_attempt_does_not_lend_its_duration_to_latest(dao):
    first = submit(dao)
    submit(dao,passed=0)
    event(dao,first,duration_sec=310,confidence="medium",passed=True)
    assert export.build_research_rows(dao)[1]["diag_state"] == "insufficient_evidence"


def test_export_not_limited_by_event_list_page(dao,monkeypatch):
    first = submit(dao)
    event(dao,first,confidence="low",passed=True)
    original = dao.events_by_type
    def one(*args,**kwargs):
        kwargs["limit"] = 1
        return original(*args,**kwargs)
    monkeypatch.setattr(dao,"events_by_type",one)
    second = submit(dao)
    event(dao,second,confidence="medium",passed=True)
    assert [r["confidence"] for r in export.build_research_rows(dao)] == ["low","medium"]


def test_offline_downloads_match_and_leave_database_unchanged(dao,monkeypatch):
    from api.app import create_app
    from api.deps import get_dao
    from fastapi.testclient import TestClient
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.delenv("RUNNER_SECURITY_MODE", raising=False)
    key = submit(dao,SC,"agent_dev")
    event(dao,key,kind="self_check_assessed",pid=SC,lang="agent_dev",
          rubric_version="000abcde9123",phase="transfer",passed=True,
          confidence="high",rubric_states=["hit","uncertain","hit"],
          evidence_anchored=True,choice_correct=False,key_rubric_hit=True)
    submit(dao,"AI_VARIANT::skip")
    app = create_app()
    app.dependency_overrides[get_dao] = lambda: dao
    changed = dao.conn.total_changes
    with TestClient(app) as client:
        csv_data, lines = [client.get("/api/data/research-export?format="+fmt) for fmt in ("csv","jsonl")]
    assert dao.conn.total_changes == changed and csv_data.status_code == lines.status_code == 200
    csv_row, = csv.DictReader(io.StringIO(csv_data.content.decode("utf-8-sig")))
    item = json.loads(lines.content)
    assert csv_row == {k:str(v) for k,v in item.items()}
    assert item["choice_correct"] == 0 and item["key_rubric_hit"] == 1
    assert item["rubric_version"] == "000abcde9123" and item["is_delayed_transfer"] == 1
    assert item["calibration"] == "overconfident"
