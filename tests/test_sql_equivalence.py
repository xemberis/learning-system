import math

import pytest

from core.judge import _run_test_cases
from core.loader import load_language
from core.runners.sql_runner import SQLRunner
from core.sql_equivalence import compare_sql_rows


def _judge(slug, query):
    problem = next(
        problem for topic in load_language("sql") for problem in topic.problems
        if problem.id.endswith("/" + slug)
    )
    passed, result, hint = _run_test_cases(SQLRunner(), "sql", query, problem.to_dict())
    assert result.ok, result.stderr
    return passed, hint


def test_unordered_results_preserve_duplicates_and_column_positions():
    expected = [[1, None], [1, None], [2, "X"]]
    assert compare_sql_rows([[2, "X"], *expected[:2]], expected, "SELECT 1", order="unordered")[0]
    assert not compare_sql_rows([[2, "X"], [2, "X"], [1, None]], expected, "", order="unordered")[0]
    assert not compare_sql_rows([[None, 1], [1, None], [2, "X"]], expected, "", order="unordered")[0]


def test_roundoff_matches_real_values_and_keeps_integer_precision():
    assert compare_sql_rows([[0.1 + 0.2]], [[0.3]], "")[0]
    assert not compare_sql_rows([[87.33]], [[87.33333333333333]], "")[0]
    assert not compare_sql_rows([[2**53]], [[2**53 + 1]], "")[0]
    assert not compare_sql_rows([[None]], [[0]], "")[0]
    assert compare_sql_rows([["25"]], [[25]], "")[0]
    assert not compare_sql_rows([["025"]], [[25]], "")[0]


def test_unordered_float_matching_can_reassign_an_exact_pair():
    center = 1.5
    below = math.nextafter(math.nextafter(center, 0.0), 0.0)
    above = math.nextafter(math.nextafter(center, 2.0), 2.0)
    assert compare_sql_rows([[center], [below]], [[center], [above]], "", order="unordered")[0]
    assert not compare_sql_rows([[below], [below]], [[center], [above]], "", order="unordered")[0]


def test_decimal_text_is_column_specific_and_preserves_precision_requirement():
    expected = [["HR", 3.5]]
    assert compare_sql_rows([["HR", "3.50"]], expected, "", decimal_columns=[1])[0]
    assert not compare_sql_rows([["HR", "3.50"]], expected, "", decimal_columns=[0])[0]
    assert not compare_sql_rows([["HR", "3.49"]], expected, "", decimal_columns=[1])[0]
    assert not compare_sql_rows([["HR", "3.50001"]], expected, "", decimal_columns=[1])[0]
    assert not compare_sql_rows([["HR", "3.50x"]], expected, "", decimal_columns=[1])[0]


def test_ties_can_permute_within_their_own_group_only():
    expected = [["A", 10], ["B", 10], ["C", 8]]
    sql = "SELECT department, cnt FROM t ORDER BY cnt DESC"
    assert compare_sql_rows([expected[1], expected[0], expected[2]], expected, sql, tie_columns=[1])[0]
    assert not compare_sql_rows([expected[0], expected[2], expected[1]], expected, sql, tie_columns=[1])[0]
    assert not compare_sql_rows([expected[0], expected[0], expected[2]], expected, sql, tie_columns=[1])[0]
    assert not compare_sql_rows(expected, expected, "SELECT cnt FROM t", tie_columns=[1])[0]


def test_row_feedback_does_not_disclose_expected_values_and_handles_null_width():
    ok, hint = compare_sql_rows([["wrong"]], [["hidden answer"]], "")
    assert not ok and "第 1 行第 1 列" in hint and "hidden answer" not in hint
    ok, hint = compare_sql_rows([[3]], [[3, None]], "")
    assert not ok and "列数" in hint


def test_group_by_accepts_both_tie_orders():
    base = "SELECT department, COUNT(*) AS cnt FROM employees GROUP BY department ORDER BY cnt DESC"
    assert _judge("04_group_by", base + ", department ASC")[0]
    assert _judge("04_group_by", base + ", department DESC")[0]
    assert not _judge("04_group_by", base.replace("DESC", "ASC"))[0]


def test_where_and_accepts_either_order_but_keeps_both_inclusive_bounds():
    base = "SELECT * FROM students WHERE score BETWEEN 80 AND 95 AND LOWER(name) LIKE '%a%'"
    assert _judge("04_where_and", base)[0]
    assert _judge("04_where_and", base + " ORDER BY id DESC")[0]
    assert not _judge("04_where_and", base.replace("80", "81"))[0]
    assert not _judge("04_where_and", base.replace("95", "94"))[0]
    assert not _judge("04_where_and", base.replace("AND LOWER", "OR LOWER"))[0]


@pytest.mark.parametrize("slug,base,order", [
    ("05_order_two_cols", "SELECT id,name,score FROM students", "score DESC"),
    ("01_length", "SELECT name,length(name) FROM students", "length(name)"),
])
def test_explicit_tie_break_rejects_sorting_only_by_the_first_key(slug, base, order):
    assert _judge(slug, f"{base} ORDER BY {order}, id")[0]
    assert not _judge(slug, f"{base} ORDER BY {order}")[0]


def test_people_analytics_accepts_printf_and_round_but_rejects_wrong_precision():
    suffix = " FROM employees JOIN surveys USING(emp_id) GROUP BY department ORDER BY department"
    for expression in ("ROUND(AVG(engagement), 2)", "PRINTF('%.2f', AVG(engagement))"):
        assert _judge("01_avg_by_dept", "SELECT department, " + expression + suffix)[0]
    for expression in ("ROUND(AVG(engagement), 1)", "AVG(engagement)"):
        assert not _judge("01_avg_by_dept", "SELECT department, " + expression + suffix)[0]


def test_phone_preserves_text_even_when_only_some_numbers_start_with_zero():
    clean = "REPLACE(phone, '-', '')"
    assert _judge("04_replace", f"SELECT name,{clean} AS number FROM users ORDER BY id")[0]
    with_cleanup = f"WITH clean AS (SELECT id,name,{clean} AS number FROM users)"
    assert _judge("04_replace", with_cleanup + " SELECT name,CAST(number AS TEXT) FROM clean ORDER BY id")[0]
    assert not _judge("04_replace", with_cleanup + " SELECT name,CAST(number AS INTEGER) FROM clean ORDER BY id")[0]
    mixed = "CASE WHEN number LIKE '0%' THEN number ELSE CAST(number AS INTEGER) END"
    passed, hint = _judge("04_replace", with_cleanup + f" SELECT name,{mixed} FROM clean ORDER BY id")
    assert not passed and "第 1 行第 2 列应输出文本" in hint


def test_recent_hires_both_endpoints_and_future_record():
    base = "SELECT name FROM employees WHERE hire_date >= DATE('2026-05-29', '-365 days')"
    proper = base + " AND hire_date <= '2026-05-29' ORDER BY hire_date"
    assert _judge("05_recent_30_days", proper)[0]
    assert not _judge("05_recent_30_days", base + " ORDER BY hire_date")[0]
    assert not _judge("05_recent_30_days", proper.replace(">=", ">"))[0]
    assert not _judge("05_recent_30_days", proper.replace("<=", "<"))[0]
