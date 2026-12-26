"""Check the existing exercises revised for the first trial batch."""

import pytest

from core.judge import _run_test_cases
from core.loader import find_problem
from core.runners.python_runner import PythonRunner
from core.runners.sql_runner import SQLRunner


def _problem(lang, rest):
    _, problem = find_problem(lang, f"{lang}/{rest}")
    return problem


@pytest.mark.parametrize(
    ("lang", "rest", "starter_fragment", "answer", "wrong"),
    [
        (
            "agent_dev", "01_git_basics/05_revert", None,
            'print(*{"A": (2, 2, True), "B": (1, 1, True)}[input().strip()])',
            'print("2 2 True")',
        ),
        (
            "agent_dev", "04_review_agent/01_fake_test", "assert result == result",
            "assert result == expected", None,
        ),
        (
            "python", "24_real_world_data/02_dedup", None,
            "print(len(df.drop_duplicates()))", "print(3)",
        ),
    ],
)
def test_revised_python_exercises_reject_an_observed_shortcut(
    lang, rest, starter_fragment, answer, wrong,
):
    problem = _problem(lang, rest)
    starter = problem.starter_code
    if starter_fragment:
        code = starter.replace(starter_fragment, answer)
        wrong = starter
    elif lang == "python":
        code = f"{starter}\n{answer}"
    else:
        code = answer
    runner = PythonRunner()
    passed, result, hint = _run_test_cases(runner, lang, code, problem.to_dict())
    assert passed, (hint, result.stderr)
    assert not _run_test_cases(runner, lang, wrong, problem.to_dict())[0]


def test_dedup_keeps_distinct_responses_from_one_employee():
    problem = _problem("python", "24_real_world_data/02_dedup")
    code = problem.starter_code + '\nprint(len(df.drop_duplicates(subset=["emp_id"])))'
    assert not _run_test_cases(PythonRunner(), "python", code, problem.to_dict())[0]


def test_sql_turnover_reference_on_lesson_and_second_data_set():
    problem = _problem("sql", "12_people_analytics/05_turnover_by_dept")
    code = (
        "SELECT department, "
        "ROUND(100.0 * SUM(CASE WHEN status = 'left' THEN 1 ELSE 0 END) / COUNT(*), 1)"
        " AS turnover_rate FROM employees GROUP BY department ORDER BY turnover_rate DESC"
    )
    first = problem.to_dict()
    second = {
        **first,
        "setup_sql": """
            CREATE TABLE employees (id INTEGER, department TEXT, status TEXT);
            INSERT INTO employees VALUES (1,'sales','active'),(2,'sales','active'),
                (3,'lab','left'),(4,'lab','active'),(5,'hr','left');
        """,
        "expected_rows": [["hr", 100.0], ["lab", 50.0], ["sales", 0.0]],
    }
    for data in (first, second):
        passed, result, hint = _run_test_cases(SQLRunner(), "sql", code, data)
        assert passed, (hint, result.stderr)
