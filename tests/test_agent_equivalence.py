"""Agent answer equivalence and boundary cases, using only local fixtures."""

from contextlib import closing

import pytest

from core import ai_review
from core.agent_equivalence import equivalent_agent_output
from core.judge import judge
from core.loader import load_language
from core.progress import ProgressDAO


@pytest.fixture(scope="module")
def problems():
    return {
        p.id.removeprefix("agent_dev/"): p
        for topic in load_language("agent_dev")
        for p in topic.problems
    }


@pytest.mark.parametrize(("pid", "valid", "invalid"), [
    ("01_git_basics/01_init", "git  init .", "git init .."),
    ("01_git_basics/02_first_commit", "git add --all\ngit commit --message='init'",
     "git add -u\ngit commit -m init"),
    ("01_git_basics/03_log", "git log --abbrev-commit --pretty=oneline", "git log --pretty=oneline"),
    ("01_git_basics/04_diff", "git diff --", "git diff --cached"),
    ("02_debug_read/02_error_type", "builtins.KeyError", "IndexError"),
    ("04_review_agent/05_version_check", "structural pattern matching", "pattern matching"),
    ("05_modular_config/05_module_layers", "c.", "D"),
    ("06_frontier/01_mcp", "model context protocol", "Model Content Protocol"),
    ("06_frontier/02_tool_schema", "JSON Schema", "JSON"),
    ("06_frontier/03_orchestrator", "orchestrator-workers", "router"),
    ("06_frontier/04_rag_steps", "embedding\t retrieval generation", "retrieval embedding generation"),
    ("06_frontier/05_cot", "COT", "Chain of Thought"),
])
def test_topic_equivalence_keeps_wrong_answers_out(problems, pid, valid, invalid):
    p = problems[pid]
    expected = p.expected_output.rstrip("\n")
    assert equivalent_agent_output(p.id, expected, valid)
    assert not equivalent_agent_output(p.id, expected, invalid)


@pytest.mark.parametrize("actual", [
    "git commit -m init\ngit add -A",
    "git add -A; git commit -m init",
    "git add -A\ngit commit -m ' init '",
    "git add -A\ngit commit --amend -m init",
    "git add -A\ngit commit -m init && git status",
    "git add\ngit commit -m init",
])
def test_commit_requires_two_commands_in_order(actual):
    assert not equivalent_agent_output(
        "agent_dev/01_git_basics/02_first_commit", 'git add .\ngit commit -m "init"', actual
    )


@pytest.mark.parametrize(("pid", "valid", "invalid"), [
    ("01_git_basics/02_first_commit", 'print("git add -A\\ngit commit -m init")',
     'print("git add -u\\ngit commit -m init")'),
    ("03_spec_writing/02_check_complete", 'print("edge_cases   examples")',
     'print("examples edge_cases")'),
    ("03_spec_writing/03_score_spec", 'print("2.00")', 'print("2.01")'),
    ("05_modular_config/01_env_config",
     'import os; os.environ["MY_API_KEY"] = input(); print(os.getenv("MY_API_KEY"))',
     'print("sk-DEMO-12345")'),
    ("14_api_json/a04",
     'import json; r = json.loads(input()).get("result"); '
     's = r.get("score") if isinstance(r, dict) else None; '
     'print(s if type(s) is int and 0 <= s <= 4 else "MISSING")',
     'import json; r = json.loads(input()).get("result"); '
     's = r.get("score") if isinstance(r, dict) else None; '
     'print(s if type(s) in (int, float) and 0 <= s <= 4 else "MISSING")'),
    ("14_api_json/a05",
     'import json; print("  ".join("Y" if type(s) is int and 0 <= s <= 4 else "N" '
     'for s in json.loads(input())))',
     'import json; print(" ".join("Y" if isinstance(s, int) and 0 <= s <= 4 else "N" '
     'for s in json.loads(input())))'),
])
def test_real_agent_judge(problems, monkeypatch, pid, valid, invalid):
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.setenv("RUNNER_SECURITY_MODE", "local_only")
    monkeypatch.delenv("PUBLIC_DEPLOY", raising=False)
    with closing(ProgressDAO(":memory:")) as db:
        assert judge("agent_dev", problems[pid], valid, db).passed
        assert not judge("agent_dev", problems[pid], invalid, db).passed


def test_open_grader_receives_equivalence_and_evidence_policy(monkeypatch):
    captured = {}

    def fake_call(prompt, system, chain):
        captured.update(prompt=prompt, system=system)
        return '{"passed": true, "score": 90, "feedback": "命中评分标准"}', "fake"

    monkeypatch.setattr(ai_review, "_call_chain", fake_call)
    problem = {"statement": "描述修复", "rubric": "原因与修复各得分", "reference_answer": "参考写法"}
    assert ai_review.grade_open_answer("python", problem, "反例验证了修复。")["passed"]
    assert "参考写法" in captured["prompt"]
    assert "实质等价" in captured["system"]
    assert "重复同一观点" in captured["system"]
    assert "必达条件" in captured["system"]
    assert "不转述完整参考答案" in captured["system"]


