"""FastAPI route integration tests (offline, isolated temp SQLite via LS_PROGRESS_DB)."""
from dataclasses import replace

from fastapi.testclient import TestClient
import pytest

from api.app import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_TEST_MODE", "1")
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "api_test.db"))
    monkeypatch.delenv("RUNNER_SECURITY_MODE", raising=False)
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    return TestClient(create_app())


def test_health_bootstrap_and_home(client):
    from core.recommend import current_course_ids

    assert client.get("/api/health").status_code == 200
    assert client.get("/_stcore/health").status_code == 200
    boot = client.get("/api/bootstrap").json()
    assert boot["ai_disabled"] is True
    assert len(boot["languages"]) == 4

    home = client.get("/api/home", headers={"Accept-Encoding": "gzip"})
    assert home.status_code == 200
    assert home.headers.get("content-encoding") == "gzip"
    home_data = home.json()
    expected_total = sum(len(ids) for ids in current_course_ids().values())
    assert home_data["totals"]["problems"] == expected_total
    assert expected_total >= 388
    assert len(home_data["transfers"]) == 3
    assert "ai_pulse" not in home_data
    assert client.post("/api/ai-pulse/complete", json={"kind": "quarterly"}).status_code in (404, 405)


def test_practice_judge_draft_history_and_telemetry(client):
    pid = "python/01_hello_and_vars/01_hello_world"
    detail = client.get(f"/api/problems/python/{pid}").json()
    assert detail["problem"]["id"] == pid

    # Draft save + optimistic concurrency conflict + delete
    s1 = client.post("/api/practice/draft", json={"lang": "python", "problem_id": pid, "code": "print('hi')", "expected_code": None})
    assert s1.status_code == 200
    conflict = client.post("/api/practice/draft", json={"lang": "python", "problem_id": pid, "code": "print('x')", "expected_code": "stale"})
    assert conflict.status_code == 409
    d1 = client.request("DELETE", "/api/practice/draft", json={"lang": "python", "problem_id": pid, "expected_code": "print('hi')"})
    assert d1.status_code == 200

    # Judge with confidence telemetry
    j = client.post("/api/practice/judge", json={
        "lang": "python", "problem_id": pid, "code": "print('Hello, World!')",
        "pause_ai": True, "confidence": "high", "duration_sec": 18,
    })
    assert j.status_code == 200
    jr = j.json()
    assert jr["passed"] is True
    assert jr["attempt_id"] is not None
    assert jr["calibration"] == "calibrated"

    # History & feedback verification
    hist = client.get(f"/api/practice/history?lang=python&problem_id={pid}").json()
    assert len(hist["items"]) == 1
    fv = client.post("/api/practice/telemetry/feedback-verify", json={
        "lang": "python", "problem_id": pid, "attempt_id": jr["attempt_id"],
        "source": jr["feedback_source"], "verified": True,
    })
    assert fv.status_code == 200


@pytest.mark.parametrize("sample, display, expected", [(0, "0", "0"), (None, "", "empty")])
def test_practice_uses_the_same_scalar_stdin_for_sample_run_and_all_judge_cases(
        client, monkeypatch, sample, display, expected):
    from api.routes import practice
    from core.loader import find_problem

    pid = "python/01_hello_and_vars/01_hello_world"
    topic, original = find_problem("python", pid)
    problem = replace(original, tests=[
        {"stdin": sample, "expected_output": expected},
        {"stdin": "second\n", "expected_output": "second"},
    ])
    monkeypatch.setattr(practice, "find_problem", lambda lang, problem_id: (topic, problem))
    body = {
        "lang": "python", "problem_id": pid, "pause_ai": True,
        "code": 'import sys\nprint(sys.stdin.read().strip() or "empty")',
    }
    preview = client.post("/api/practice/run", json=body).json()
    result = client.post("/api/practice/judge", json=body).json()
    assert result["passed"] and result["passed_count"] == result["test_count"] == 2
    assert preview["ok"] and preview["stdout"].strip() == expected
    assert preview["stdin_used"] == display
    detail = client.get(f"/api/problems/python/{pid}").json()
    assert detail["problem"]["sample_stdin"] == display


def test_self_check_lock_and_three_state_submit(client):
    pid = "agent_dev/16_scoring_rubric/e05"
    detail = client.get(f"/api/problems/agent_dev/{pid}").json()
    sc = detail["self_check"]
    assert sc["phase"] == "practice"

    lock = client.post("/api/self-check/lock", json={
        "problem_id": pid, "phase": "practice", "choice": 1,
        "reason": "甲缺③，乙缺②", "confidence": "high", "evidence_quote": "负强化会撤走厌恶刺激", "duration_sec": 42,
    })
    assert lock.status_code == 200
    locked = lock.json()
    assert locked["choice_correct"] is True

    sub = client.post("/api/self-check/submit", json={
        "problem_id": pid, "phase": "practice",
        "answer": locked["answer"], "marks": ["hit", "uncertain", "hit"],
    })
    assert sub.status_code == 200
    sr = sub.json()
    assert sr["passed"] is True
    assert sr["uncertain_count"] == 1
    assert sr["calibration"] == "overconfident"


def test_public_deploy_blocks_private_endpoints(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_TEST_MODE", "1")
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "pub.db"))
    monkeypatch.setenv("RUNNER_SECURITY_MODE", "public")
    pub = TestClient(create_app())
    assert pub.get("/api/data/export").status_code == 403
    assert pub.get("/api/data/research-export?format=csv").status_code == 403
    assert pub.get("/api/dashboard/day-attempts?day=2026-12-25").status_code == 403
    assert pub.post("/api/practice/draft", json={"lang": "python", "problem_id": "p", "code": "x"}).status_code == 403
    assert pub.post("/api/practice/run", json={"lang": "python", "problem_id": "python/01_hello_and_vars/01_hello_world", "code": "print(1)"}).status_code == 403


def test_practice_sandbox_run_sql_schema_and_error_line(client):
    # 1. Python sandbox run: returns stdout, zero DB side effects (attempt_count stays 0)
    py_pid = "python/01_hello_and_vars/01_hello_world"
    r1 = client.post("/api/practice/run", json={"lang": "python", "problem_id": py_pid, "code": "print('sandbox ok')"})
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["ok"] is True
    assert "sandbox ok" in d1["stdout"]
    assert d1["error_line"] is None
    detail_after = client.get(f"/api/problems/python/{py_pid}").json()
    assert detail_after["attempt_count"] == 0

    # 2. Python error line localization (line 2 after preamble subtraction)
    r2 = client.post("/api/practice/run", json={"lang": "python", "problem_id": py_pid, "code": "x = 1\nprint(undefined_var)"})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["ok"] is False
    assert d2["error_line"] == 2
    assert d2["error_headline"]

    # 3. SQL schema pills + structured headers & rows on sandbox run
    sql_topics = client.get("/api/courses/sql/topics").json()["topics"]
    sql_pid = sql_topics[0]["problems"][0]["id"]
    sql_detail = client.get(f"/api/problems/sql/{sql_pid}").json()
    assert len(sql_detail["problem"]["sql_tables"]) >= 1
    first_table = sql_detail["problem"]["sql_tables"][0]["name"]
    r3 = client.post("/api/practice/run", json={"lang": "sql", "problem_id": sql_pid, "code": f"SELECT * FROM {first_table} LIMIT 3"})
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["ok"] is True
    assert isinstance(d3["headers"], list) and len(d3["headers"]) >= 1
    assert isinstance(d3["rows"], list) and len(d3["rows"]) >= 1
