"""Trusted, offline examples for the affected Python lessons."""

import json
from textwrap import dedent

import pytest

from core import ai_review
from core.judge import _evaluate_cases
from core.loader import find_problem
from core.runners.python_runner import PythonRunner


TEMPERATURE = """
class Temperature:
    @property
    def celsius(self):
        return self._c

    @celsius.setter
    def celsius(self, value):
{check}        self._c = value

temperature = Temperature()
try:
    temperature.celsius = float(input())
    print({display})
except ValueError:
    print("error")
"""


def temperature(check="", display="temperature.celsius"):
    return TEMPERATURE.format(check=check, display=display)


def lesson(slug):
    _, problem = find_problem("python", f"python/{slug}")
    assert problem is not None
    return problem.to_dict()


@pytest.mark.parametrize(("slug", "correct", "equivalent"), [
    (
        "02_conditionals/03_leap_year",
        """
        year = int(input())
        leap = year % 400 == 0 or (year % 4 == 0 and year % 100 != 0)
        print("yes" if leap else "no")
        """,
        """
        from calendar import isleap
        print("YES" if isleap(int(input())) else "NO")
        """,
    ),
    (
        "04_functions/04_is_prime",
        """
        def is_prime(n):
            if n < 2:
                return False
            for i in range(2, n):
                if n % i == 0:
                    return False
            return True
        print(is_prime(int(input())))
        """,
        """
        from math import isqrt
        def is_prime(n):
            return n >= 2 and all(n % i != 0 for i in range(2, isqrt(n) + 1))
        print(is_prime(int(input())))
        """,
    ),
    (
        "05_lists/02_reverse",
        """
        nums = [int(x) for x in input().split()]
        print(*nums[::-1])
        """,
        """
        nums = [int(x) for x in input().split()]
        print(*reversed(nums), sep="\t")
        """,
    ),
    (
        "08_files_exceptions/02_try_div",
        """
        a, b = map(int, input().split())
        try:
            print(a // b)
        except ZeroDivisionError:
            print("cannot divide by zero")
        """,
        """
        a, b = map(int, input().split())
        print(f"{a // b}.0" if b else "cannot divide by zero")
        """,
    ),
    (
        "17_decorators_props/04_setter",
        temperature('        if value < -273.15:\n            raise ValueError("too cold")\n'),
        temperature('        if not value >= -273.15:\n            raise ValueError("too cold")\n',
                    'format(temperature.celsius, "g")'),
    ),
    (
        "04_functions/03_circle_area",
        """
        def area_of_circle(radius):
            return 3.14159 * radius * radius
        print(f"{area_of_circle(float(input())):.2f}")
        """,
        """
        def area_of_circle(radius):
            return 3.14159 * radius ** 2
        print(round(area_of_circle(float(input())), 2))
        """,
    ),
], ids=["leap", "prime", "reverse", "division", "temperature", "circle"])
def test_python_boundary_cases_accept_correct_and_equivalent_solutions(slug, correct, equivalent):
    problem = lesson(slug)
    for source in (correct, equivalent):
        passed, run, hint, case, _ = _evaluate_cases(PythonRunner(), "python", dedent(source), problem)
        assert passed, (case, run.stdout, run.stderr, hint)
        assert case == len(problem["tests"])


@pytest.mark.parametrize(("slug", "wrong", "input_text", "actual", "expected"), [
    ("02_conditionals/03_leap_year", 'print("yes" if int(input()) % 4 == 0 else "no")',
     "1900", "yes", "no"),
    ("02_conditionals/03_leap_year", 'print("yes" if int(input()) % 100 != 0 else "no")',
     "2000", "no", "yes"),
    ("02_conditionals/03_leap_year",
     'year = int(input()); print("yes" if year % 400 == 0 or year % 100 != 0 else "no")',
     "2023", "yes", "no"),
    ("04_functions/04_is_prime", "print(int(input()) % 2 != 0)", "9", "True", "False"),
    ("04_functions/04_is_prime", "n = int(input()); print(all(n % i for i in range(2, n)))",
     "1", "True", "False"),
    ("05_lists/02_reverse", "print(*sorted(map(int, input().split()), reverse=True))",
     "3 1 2 1", "3 2 1 1", "1 2 1 3"),
    ("08_files_exceptions/02_try_div", "a, b = map(int, input().split()); print(a // b)",
     "10 0", "", "cannot divide by zero"),
    (
        "08_files_exceptions/02_try_div",
        """
        a, b = map(int, input().split())
        print(int(a / b) if b else "cannot divide by zero")
        """,
        "-10 3", "-3", "-4",
    ),
    ("17_decorators_props/04_setter", temperature(), "-300", "-300.0", "error"),
    (
        "17_decorators_props/04_setter",
        temperature('        if value <= -273.15:\n            raise ValueError("too cold")\n'),
        "-273.15", "error", "-273.15",
    ),
    (
        "17_decorators_props/04_setter",
        temperature('        if round(value, 2) < -273.15:\n            raise ValueError("too cold")\n'),
        "-273.151", "-273.151", "error",
    ),
    (
        "04_functions/03_circle_area",
        """
        from math import pi
        def area_of_circle(radius):
            return pi * radius ** 2
        print(f"{area_of_circle(float(input())):.2f}")
        """,
        "100", "31415.93", "31415.90",
    ),
], ids=[
    "non-leap-century", "leap-century", "ordinary-non-leap", "odd-composite", "one-is-not-prime",
    "reverse-is-not-sort", "divide-by-zero", "floor-is-not-truncation", "below-absolute-zero",
    "absolute-zero-is-valid", "check-unrounded-temperature", "use-stated-pi",
])
def test_python_boundary_cases_reject_common_wrong_solutions(slug, wrong, input_text, actual, expected):
    problem = lesson(slug)
    passed, run, hint, case, _ = _evaluate_cases(PythonRunner(), "python", dedent(wrong), problem)
    assert not passed, (slug, run.stdout, hint)
    assert problem["tests"][case - 1]["stdin"].strip() == input_text
    assert problem["tests"][case - 1]["expected_output"].strip() == expected
    assert run.stdout.strip() == actual


@pytest.mark.parametrize(("slug", "required"), [
    ("22_hr_model/01_logistic_turnover",
     ("hr_employees.csv", "salary", "performance_score", "satisfaction_score", "training_hours",
      "age", "random_state=42", "LogisticRegression", "测试集", "2 位小数")),
    ("21_hr_viz/02_salary_box",
     ("hr_employees.csv", "Salary Distribution by Department", "45 度", "output.png", "等效")),
    ("21_hr_viz/04_scatter_age_salary",
     ("hr_employees.csv", "age", "salary", "蓝色", "红色", "在职", "离职", "Age vs Salary", "output.png")),
], ids=["turnover-model", "salary-boxplot", "age-salary-scatter"])
def test_python_open_grade_receives_the_stated_requirements(slug, required, monkeypatch):
    problem = lesson(slug)
    received = []

    def offline_response(prompt, _system, _models):
        rubric = prompt.split("评分标准（rubric）：", 1)[1].split("参考答案：", 1)[0]
        received.append(rubric)
        return json.dumps({"passed": True, "score": 90, "feedback": "本机评分格式替身"}), "local-fixture"

    monkeypatch.setattr(ai_review, "_call_chain", offline_response)
    grade = ai_review.grade_open_answer("python", problem, "合成输入，只核对量规传入")
    assert grade["llm_ok"] and grade["model"] == "local-fixture"
    assert len(received) == 1
    assert [item for item in required if item not in received[0]] == []
