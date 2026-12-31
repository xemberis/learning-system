"""Archived-course history and actionable queues, using two disposable SQLite stores."""

from contextlib import closing
from datetime import date
from hashlib import sha256
import json

from fastapi.testclient import TestClient
import pytest

from api.app import create_app
from core.loader import load_language
from core.progress import ProgressDAO


ARCHIVE_DUE = ("cpp", "cpp/retired/synthetic_passed")
ARCHIVE_WRONG = ("cpp", "cpp/retired/synthetic_wrong")
RETIRED_PYTHON = ("python", "python/retired/synthetic_removed")
PYTHON = ("python", "python/01_hello_and_vars/01_hello_world")
SQL = ("sql", "sql/01_select_where/01_select_all")
R = ("r", "r/01_vectors_and_basics/01_hello_world")
AGENT = ("agent_dev", "agent_dev/01_git_basics/01_init")
OPEN_PYTHON = ("python", "python/22_hr_model/01_logistic_turnover")


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    path = tmp_path / "source.sqlite3"
    assert not path.exists()
    monkeypatch.setenv("LS_TEST_MODE", "1")
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.setenv("LS_PROGRESS_DB", str(path))
    return path


def _seed(path, rows, due=()):
    with closing(ProgressDAO(str(path))) as db, db.conn:
        for key, passed in rows:
            code = f"合成作答 {key[1]}"
            rubric = {"dimensions": [{"name": "正确性", "score": 86}]} if key == ARCHIVE_DUE else None
            attempt = db.record_attempt_and_status(*key, code, passed, "合成点评", update_review=True, rubric=rubric)
            if key == ARCHIVE_DUE:
                db.emit_event("ai_open_scored", lang=key[0], problem_id=key[1],
                              payload={"attempt_id": attempt, "score": 86,
                                       "code_hash": sha256(code.encode()).hexdigest()[:16]})
            if key in due:
                db.conn.execute("UPDATE review_state SET next_due_date='2000-01-01' WHERE lang=? AND problem_id=?", key)


def _get(client, route, **params):
    response = client.get(f"/api/{route}", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _key(item):
    return item["lang"], item["problem_id"]


def test_archive_rows_remain_visible_without_launchable_queues(isolated):
    _seed(isolated, [(ARCHIVE_DUE, True), (ARCHIVE_WRONG, False), (OPEN_PYTHON, False)], due=[ARCHIVE_DUE])
    with TestClient(create_app()) as client:
        data = _get(client, "mistakes")
        assert (data["counts"]["wrong_total"], data["counts"]["due_total"]) == (2, 1)
        assert {_key(row) for row in data["wrong"]["items"]} == {ARCHIVE_WRONG, OPEN_PYTHON}
        assert all(not row["can_grade"] for row in data["wrong"]["items"])
        assert _key(data["due"]["items"][0]) == ARCHIVE_DUE
        assert _get(client, "mistakes", only_available="true")["wrong"]["items"] == []
        assert _get(client, "mistakes/next", queue="mixed")["next"] is None
        assert _get(client, "mistakes/next", queue="due")["next"] is None
        assert data["queue_scopes"] == {"mixed": [], "due": []}


def test_inventory_metrics_history_and_review_continuation_are_distinct(isolated):
    rows = [(PYTHON, False), (SQL, True), (R, True), (AGENT, True),
            (ARCHIVE_DUE, True), (ARCHIVE_WRONG, False), (RETIRED_PYTHON, True)]
    _seed(isolated, rows, due=[SQL, ARCHIVE_DUE, RETIRED_PYTHON])
    course_sizes = {lang: sum(len(t.problems) for t in load_language(lang)) for lang in ("python", "sql", "r", "agent_dev")}
    with TestClient(create_app()) as client:
        bootstrap = _get(client, "bootstrap")
        assert {row["id"]: row["total"] for row in bootstrap["languages"]} == course_sizes
        assert bootstrap["counts"]["wrong"] == bootstrap["counts"]["due"] == 1
        home = _get(client, "home")
        assert home["totals"] == {"problems": sum(course_sizes.values()), "solved": 3,
                                  "wrong": 1, "attempted": 4, "historical_attempted": 7,
                                  "saved_wrong": 2, "due": 1}
        assert _key(home["next_action"]) in {PYTHON, SQL, R, AGENT}
        assert client.get("/api/courses/cpp/topics").status_code == 404
        assert client.get(f"/api/problems/cpp/{ARCHIVE_DUE[1]}").status_code == 404
        for endpoint in ("practice/run", "practice/judge"):
            response = client.post(f"/api/{endpoint}", json={
                "lang": ARCHIVE_DUE[0], "problem_id": ARCHIVE_DUE[1], "code": "不执行的合成内容",
            })
            assert response.status_code == 404

        day = date.today().isoformat()
        dashboard = _get(client, "dashboard")
        assert dashboard["overview"]["grand_solved"] == 3
        assert dashboard["overview"]["total_attempts"] == dashboard["overview"]["history_total"] == 7
        assert dashboard["review_health"]["total_pool"] == 4
        assert dashboard["review_health"]["total_due"] == 1
        heat = next(point for point in dashboard["heatmap"] if point["date"] == day)
        assert (heat["attempts"], heat["passed"]) == (7, 5)
        day_rows = _get(client, "dashboard/day-attempts", day=day)["items"]
        assert {(_key(row), row["available"]) for row in day_rows} == {
            (key, key in {PYTHON, SQL, R, AGENT}) for key, _ in rows
        }
        archive = next(row for row in day_rows if _key(row) == ARCHIVE_DUE)
        history = _get(client, f"practice/history/{archive['id']}", lang=archive["lang"], problem_id=archive["problem_id"])
        assert history == {"code": f"合成作答 {ARCHIVE_DUE[1]}", "feedback": "合成点评"}

        report_payload = _get(client, "reports", days=1)
        report = report_payload["report"]
        assert (report["period_attempts"], report["period_first_passes"], report["grand_solved"]) == (7, 5, 5)
        assert (report["course_solved"], report["course_wrong"], report["course_due_reviews"]) == (3, 1, 1)
        assert {lang: value["total"] for lang, value in report["lang_progress"].items()} == course_sizes
        for form in ("markdown", "html"):
            assert "累计数据包含旧题" in report_payload[form]

        data = _get(client, "mistakes", lang="cpp", only_available="true", due_page_size=1)
        assert _key(data["due"]["items"][0]) != SQL and data["due"]["pages"] == 3
        assert _key(_get(client, "mistakes/next", queue="mixed")["next"]) == SQL
        assert _key(_get(client, "mistakes/next", queue="mixed", lane="due", current_lang=SQL[0],
                         current_pid=SQL[1])["next"]) == PYTHON
        assert _get(client, "mistakes/next", queue="due", scope="python")["next"] is None
        assert _get(client, "mistakes/next", queue="mixed", scope="cpp")["next"] is None
        assert data["queue_scopes"] == {"mixed": ["python", "sql"], "due": ["sql"]}


@pytest.mark.parametrize("format", ["current", "legacy_proof", "legacy_unlinked"])
def test_archive_replay_preserves_old_grades_and_distinct_device_attempts(isolated, tmp_path, monkeypatch, format):
    _seed(isolated, [(ARCHIVE_DUE, True), (ARCHIVE_WRONG, False), (PYTHON, True)], due=[ARCHIVE_DUE])
    with TestClient(create_app()) as source:
        archive = _get(source, "data/export")
    if format != "current":
        for table in ("attempts", "learning_events", "rubric_scores"):
            for row in archive["data"][table]:
                row.pop("transfer_id", None)
                if table == "attempts":
                    row.pop("id", None)
    if format == "legacy_unlinked":
        for event in archive["data"]["learning_events"]:
            if event["event_type"] == "ai_open_scored":
                payload = json.loads(event["payload_json"])
                payload.pop("code_hash")
                event["payload_json"] = json.dumps(payload)
    target = tmp_path / "target.sqlite3"
    _seed(target, [(R, True)])
    monkeypatch.setenv("LS_PROGRESS_DB", str(target))
    with TestClient(create_app()) as client:
        payload = {"content": json.dumps(archive)}
        preview = client.post("/api/data/import/preview", json=payload)
        assert preview.status_code == 200 and preview.json()["counts"]["attempts"] == 3
        first = client.post("/api/data/import/confirm", json=payload)
        repeat = client.post("/api/data/import/confirm", json=payload)
        assert first.status_code == repeat.status_code == 200
        assert first.json()["stats"]["attempts"] == 3 and repeat.json()["duplicate"]
        restored = _get(client, "data/export")["data"]
        attempts = {_key(row): row for row in restored["attempts"]}
        assert set(attempts) == {R, PYTHON, ARCHIVE_DUE, ARCHIVE_WRONG}
        assert attempts[ARCHIVE_DUE]["id"] != attempts[R]["id"]
        assert attempts[ARCHIVE_DUE]["passed"] == 1 and attempts[ARCHIVE_WRONG]["passed"] == 0
        assert len(restored["review_state"]) == len(restored["problems_status"]) == 4
        expected_link = None if format == "legacy_unlinked" else attempts[ARCHIVE_DUE]["id"]
        if expected_link is None:
            assert first.json()["stats"]["unlinked_attempts"] == 2
        assert restored["rubric_scores"][0]["attempt_id"] == expected_link
        assert restored["rubric_scores"][0]["score"] == 86
        scores = [row for row in restored["learning_events"] if row["event_type"] == "ai_open_scored"]
        assert len(scores) == 1 and json.loads(scores[0]["payload_json"])["attempt_id"] == expected_link
        assert _get(client, "mistakes/next", queue="mixed")["next"] is None
