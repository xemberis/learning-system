"""A preview prefix cannot decide a grade or expose a failed exercise's answer."""
import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from core.judge import _run_test_cases
from core.runners.sql_runner import SQLRunner

PID = "sql/01_select_where/04_where_and"
QUERY = "SELECT * FROM students WHERE score BETWEEN 80 AND 95 AND lower(name) LIKE '%a%'"


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "sql.db"))
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.delenv("RUNNER_SECURITY_MODE", raising=False)
    return TestClient(create_app())


def _request(api, code, action="judge"):
    response = api.post("/api/practice/" + action, json={
        "lang": "sql", "problem_id": PID, "code": code, "pause_ai": True,
    })
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize("policy", ["ordered", "unordered", "auto"])
def test_matching_prefix_is_not_a_solution(policy):
    runner = SQLRunner()
    runner._MAX_ROWS = 2
    tpl = {"expected_rows": [[1], [2]], "sql_order": policy}
    prefix = "SELECT 1 AS n UNION ALL SELECT 2"
    good, _, _ = _run_test_cases(runner, "sql", prefix + " ORDER BY n", tpl)
    assert good
    bad, preview, hint = _run_test_cases(runner, "sql", prefix + " UNION ALL SELECT 3 ORDER BY n", tpl)
    assert preview.ok and preview.rows == [[1], [2]]
    assert not bad
    assert "超过" in hint and "2" in hint


def test_incomplete_result_is_never_graded_as_exact(api, monkeypatch):
    monkeypatch.setattr(SQLRunner, "_MAX_ROWS", 3)
    extra = QUERY + " OR id=8 ORDER BY id"
    preview = _request(api, extra, "run")
    assert preview["ok"] and preview["truncated"] and len(preview["rows"]) == 3
    assert preview["row_count_is_lower_bound"] and preview["row_count"] == 4
    result = _request(api, extra)
    assert not result["passed"] and "超过" in result["diff_hint"]
    assert result["actual_row_count"] == 4 and result["row_count_is_lower_bound"]
    assert result["expected_rows"] is None


def test_order_advice_and_matching_use_the_same_policy(api):
    detail = api.get(f"/api/problems/sql/{PID}").json()["problem"]
    assert detail["multi_row_sql"] and not detail["sql_requires_order"]
    assert _request(api, QUERY)["passed"]
    assert _request(api, QUERY + " ORDER BY id DESC")["passed"]
    grouped = api.get("/api/problems/sql/sql/02_aggregate/04_group_by").json()["problem"]
    assert grouped["sql_requires_order"]


@pytest.mark.parametrize("query", ["SELECT 9", "SELECT 9, 2 WHERE 0", "SELECT invalid_field"])
def test_wrong_results_do_not_return_reference_cells(api, query):
    wrong = _request(api, query)
    assert not wrong["passed"]
    assert wrong["expected_rows"] is None
    assert "Aaron" not in wrong["expected_display"] + wrong["diff_hint"]
    good = _request(api, QUERY)
    assert good["passed"] and len(good["expected_rows"]) == 3


def test_presentation_limit_does_not_change_validation(api):
    result = _request(api, "WITH RECURSIVE t(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM t WHERE i<201) SELECT i FROM t", "run")
    assert len(result["rows"]) == 200 and result["row_count"] == 201
    assert result["truncated"] and not result["row_count_is_lower_bound"]
    empty = _request(api, "SELECT id,name FROM students WHERE 0", "run")
    assert empty["rows"] == [] and empty["headers"] == ["id", "name"]
    assert empty["row_count"] == 0 and not empty["truncated"]
