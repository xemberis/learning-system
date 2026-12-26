"""Finite, question-specific alternatives for Agent exercises."""

import re


_GIT_COMMANDS = {
    "01_git_basics/01_init": (r"git init(?: (?:-- )?\.)?",),
    "01_git_basics/02_first_commit": (
        r"git add (?:(?:-- )?\.|(?:-A|--all)(?: (?:-- )?\.)?)",
        r"""git commit (?:-m ?|--message[ =])(?:init|'init'|"init")""",
    ),
    "01_git_basics/03_log": (
        r"git log (?:--oneline|--pretty=oneline --abbrev-commit|--abbrev-commit --pretty=oneline)",
    ),
    "01_git_basics/04_diff": (r"git diff(?: --)?",),
}

_TERM_ANSWERS = {
    "02_debug_read/02_error_type": {"KeyError", "builtins.KeyError"},
    "04_review_agent/05_version_check": {"match-case", "match case", "structural pattern matching", "结构化模式匹配"},
    "05_modular_config/05_module_layers": {"C", "c", "C.", "c."},
    "06_frontier/01_mcp": {"model context protocol"},
    "06_frontier/02_tool_schema": {"B", "b", "B.", "b.", "JSON Schema"},
    "06_frontier/03_orchestrator": {"orchestrator", "orchestrator-worker", "orchestrator-workers"},
    "06_frontier/05_cot": {"CoT", "COT"},
}


def equivalent_agent_output(problem_id: str, expected: str, actual: str) -> bool:
    """Compare alternative commands and terminology without executing them."""
    topic_answer = problem_id.removeprefix("agent_dev/")
    lines = actual.split("\n")
    if len(lines) != len(expected.split("\n")):
        return False

    commands = _GIT_COMMANDS.get(topic_answer)
    if commands is not None:
        return len(lines) == len(commands) and all(
            re.fullmatch(pattern, re.sub(r"[ \t]+", " ", line.strip(" \t")))
            for pattern, line in zip(commands, lines)
        )

    if len(lines) != 1:
        return False
    answer = re.sub(r"[ \t]+", " ", actual.strip(" \t"))
    if topic_answer == "06_frontier/04_rag_steps":
        return re.fullmatch(r"(?:embed|embedding) (?:retrieve|retrieval) (?:generate|generation)", answer) is not None
    if topic_answer == "06_frontier/01_mcp":
        answer = answer.lower()
    return answer in _TERM_ANSWERS.get(topic_answer, ())
