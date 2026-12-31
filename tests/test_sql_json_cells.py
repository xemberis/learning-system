"""Exercise JSON responses with SQLite values outside safe browser primitives."""
import pytest
from fastapi.testclient import TestClient

from api.app import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "display.db"))
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    monkeypatch.delenv("RUNNER_SECURITY_MODE", raising=False)
    return TestClient(create_app(), raise_server_exceptions=False)


def _query(client, endpoint, expr, **options):
    request = dict(lang="sql", code="SELECT " + expr, problem_id="sql/01_select_where/04_where_and", pause_ai=True)
    response = client.post("/api/practice/" + endpoint, json={**request, **options})
    assert response.status_code == 200, response.text[:160]
    return response.json()


@pytest.mark.parametrize("expr,expected", [
    ("x'00FF', x'', x'4142', 'AB'", [
        {"sql_type": "BLOB", "text": "X'00FF'"}, {"sql_type": "BLOB", "text": "X''"},
        {"sql_type": "BLOB", "text": "X'4142'"}, "AB",
    ]),
    ("1e999, -1e999, NULL, 'Infinity'", [
        {"sql_type": "REAL", "text": "Infinity"}, {"sql_type": "REAL", "text": "-Infinity"},
        None, "Infinity",
    ]),
    ("9007199254740993, -9223372036854775808, 9223372036854775807", [
        {"sql_type": "INTEGER", "text": str(n)} for n in (9007199254740993, -(2**63), 2**63-1)
    ]),
    ("9007199254740991,-9007199254740991,0,0.25,'001','',NULL", [
        2**53-1, -(2**53-1), 0, 0.25, "001", "", None,
    ]),
])
def test_response_round_trip(client, expr, expected):
    preview = _query(client, "run", expr)
    assert preview["rows"] == [expected]
    judged = _query(client, "judge", expr)
    assert not judged["passed"] and judged["actual_rows"] == [expected]
    assert judged["expected_rows"] is None


@pytest.mark.parametrize("actual", [2**53+1, 2**53+2])
def test_numeric_grade_precedes_display_encoding(client, actual):
    target = 2**53+1
    variant = {"id": "AI_VARIANT::demo", "expected_rows": [[target]]}
    result = _query(client, "judge", str(actual), is_variant=True, variant_problem=variant)
    assert result["passed"] == (actual == target)
    assert result["actual_rows"] == [[{"sql_type": "INTEGER", "text": str(actual)}]]
    assert result["expected_rows"] == (result["actual_rows"] if actual == target else None)


def test_binary_input_never_scores_as_text(client):
    variant = {"id": "AI_VARIANT::demo", "expected_rows": [["AB"]]}
    result = _query(client, "judge", "x'4142'", is_variant=True, variant_problem=variant)
    assert not result["passed"] and result["actual_rows"][0][0] != "AB"
