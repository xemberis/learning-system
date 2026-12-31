"""Check the revised SQL lesson contracts against their own in-memory fixtures."""

from pathlib import Path
import sqlite3
from contextlib import closing

import pytest
import yaml

from core.runners.sql_runner import SQLRunner
from core.sql_equivalence import compare_sql_rows


CONTENT = Path(__file__).resolve().parents[1] / "content" / "sql"


@pytest.mark.parametrize(("exercise", "correct", "wrong", "equivalent"), [
    (
        "02_aggregate/05_having_avg",
        "SELECT department,AVG(salary) a FROM employees GROUP BY department HAVING a>100 ORDER BY a DESC",
        "SELECT department,AVG(salary) a FROM employees GROUP BY department HAVING a>=100 ORDER BY a DESC",
        "WITH g AS (SELECT department, AVG(salary) a FROM employees GROUP BY department) "
        "SELECT department,a FROM g WHERE a>100 ORDER BY a DESC",
    ),
    (
        "05_subqueries_case/04_case_grade",
        "SELECT name,CASE WHEN score>=90 THEN 'A' WHEN score>=80 THEN 'B' WHEN score>=60 THEN 'C' ELSE 'F' END "
        "FROM students ORDER BY id",
        "SELECT name,CASE WHEN score>=90 THEN 'A' WHEN score>=80 THEN 'B' WHEN score>60 THEN 'C' ELSE 'F' END "
        "FROM students ORDER BY id",
        "SELECT name,CASE WHEN score<60 THEN 'F' WHEN score<80 THEN 'C' WHEN score<90 THEN 'B' ELSE 'A' END "
        "FROM students ORDER BY id",
    ),
    (
        "05_subqueries_case/05_case_count",
        "SELECT SUM(CASE WHEN score>=60 THEN 1 ELSE 0 END),SUM(CASE WHEN score<60 THEN 1 ELSE 0 END) FROM students",
        "SELECT SUM(CASE WHEN score>60 THEN 1 ELSE 0 END),SUM(CASE WHEN score<60 THEN 1 ELSE 0 END) FROM students",
        "SELECT COUNT(CASE WHEN score>=60 THEN 1 END),COUNT(CASE WHEN score<60 THEN 1 END) FROM students",
    ),
    (
        "06_window_functions/04_lag",
        "SELECT date,sales,LAG(sales) OVER(ORDER BY date) FROM daily ORDER BY date",
        "SELECT d.date,d.sales,p.sales FROM daily d LEFT JOIN daily p ON p.date=date(d.date,'-1 day') ORDER BY d.date",
        "SELECT d.date,d.sales,(SELECT p.sales FROM daily p WHERE p.date<d.date ORDER BY p.date DESC LIMIT 1) "
        "FROM daily d ORDER BY d.date",
    ),
    (
        "08_exists/02_not_exists",
        "SELECT d.name FROM departments d WHERE NOT EXISTS (SELECT 1 FROM students s WHERE s.dept_id=d.id)",
        "SELECT name FROM departments WHERE id NOT IN (SELECT dept_id FROM students)",
        "SELECT name FROM departments WHERE id NOT IN (SELECT dept_id FROM students WHERE dept_id IS NOT NULL)",
    ),
    (
        "08_exists/04_exists_and",
        "SELECT d.name FROM departments d WHERE EXISTS (SELECT 1 FROM students s WHERE s.dept_id=d.id AND s.score>=90) "
        "ORDER BY d.id",
        "SELECT d.name FROM departments d WHERE EXISTS (SELECT 1 FROM students s WHERE s.dept_id=d.id AND s.score>90) "
        "ORDER BY d.id",
        "SELECT name FROM departments WHERE id IN (SELECT dept_id FROM students WHERE score>=90) ORDER BY id",
    ),
    (
        "09_string_funcs/04_replace",
        "SELECT name,REPLACE(phone,'-','') FROM users ORDER BY id",
        "SELECT name,CAST(REPLACE(phone,'-','') AS INTEGER) FROM users ORDER BY id",
        "SELECT name,REPLACE(phone,CHAR(45),'') AS clean FROM users ORDER BY id",
    ),
    (
        "10_date_funcs/03_julianday_diff",
        "SELECT name,CAST(JULIANDAY('2026-05-29')-JULIANDAY(hire_date) AS INTEGER) FROM employees ORDER BY id",
        "SELECT name,CAST(JULIANDAY(hire_date)-JULIANDAY('2026-05-29') AS INTEGER) FROM employees ORDER BY id",
        "SELECT name,(STRFTIME('%s','2026-05-29')-STRFTIME('%s',hire_date))/86400 FROM employees ORDER BY id",
    ),
    (
        "11_null_handling/03_nullif",
        "SELECT name,total/NULLIF(count,0) FROM stats ORDER BY id",
        "SELECT name,COALESCE(total/count,0) FROM stats ORDER BY id",
        "SELECT name,CASE WHEN count=0 THEN NULL ELSE total/count END FROM stats ORDER BY id",
    ),
    (
        "11_null_handling/05_order_null",
        "SELECT name,salary FROM employees ORDER BY CASE WHEN salary IS NULL THEN 1 ELSE 0 END,salary,id",
        "SELECT name,salary FROM employees ORDER BY salary NULLS FIRST,id",
        "SELECT name,salary FROM employees ORDER BY salary NULLS LAST,id DESC",
    ),
    (
        "12_people_analytics/02_having_high",
        "SELECT department,ROUND(AVG(engagement),2) FROM employees JOIN surveys USING(emp_id) "
        "GROUP BY department HAVING AVG(engagement)>=4 ORDER BY department",
        "SELECT department,ROUND(AVG(engagement),2) a FROM employees JOIN surveys USING(emp_id) "
        "GROUP BY department HAVING a>=4 ORDER BY department",
        "WITH means AS (SELECT department,AVG(engagement) a FROM employees JOIN surveys USING(emp_id) GROUP BY department) "
        "SELECT department,PRINTF('%.2f',a) FROM means WHERE a>=4 ORDER BY department",
    ),
    (
        "12_people_analytics/04_never_submitted",
        "SELECT e.name FROM employees e LEFT JOIN surveys s ON s.emp_id=e.emp_id WHERE s.emp_id IS NULL ORDER BY e.name",
        "SELECT e.name FROM employees e LEFT JOIN surveys s ON s.emp_id=e.emp_id WHERE s.engagement IS NULL ORDER BY e.name",
        "SELECT e.name FROM employees e WHERE NOT EXISTS(SELECT 1 FROM surveys s WHERE s.emp_id=e.emp_id) ORDER BY e.name",
    ),
    (
        "12_people_analytics/05_turnover_by_dept",
        "SELECT department,ROUND(100.0*AVG(status='left'),1) a FROM employees GROUP BY department ORDER BY a DESC,department",
        "SELECT department,PRINTF('%.1f',100.0*AVG(status='left')) a FROM employees GROUP BY department ORDER BY a DESC",
        "SELECT department,PRINTF('%.1f',100.0*SUM(CASE WHEN status='left' THEN 1 ELSE 0 END)/COUNT(*)) a "
        "FROM employees GROUP BY department ORDER BY CAST(a AS REAL) DESC,department DESC",
    ),
], ids=[
    "02.05-threshold", "05.04-grade", "05.05-count", "06.04-previous-record", "08.02-null-in-subquery",
    "08.04-score-at-threshold", "09.04-leading-zero", "10.03-day-difference", "11.03-zero-divisor",
    "11.05-null-and-salary-ties", "12.02-unrounded-threshold", "12.04-record-with-null", "12.05-numeric-order-and-ties",
])
def test_revised_lesson_results(exercise, correct, wrong, equivalent):
    item = yaml.safe_load((CONTENT / f"{exercise}.yaml").read_text(encoding="utf-8"))
    for label, query, expected_pass in (("correct", correct, True), ("wrong", wrong, False),
                                        ("equivalent", equivalent, True)):
        result = SQLRunner().run(query, expected={"setup_sql": item["setup_sql"]})
        assert result.ok and result.rows is not None, (label, result.stderr)
        passed, hint = compare_sql_rows(
            [list(row) for row in result.rows], item["expected_rows"], query,
            order=item.get("sql_order", "auto"),
            tie_columns=item.get("sql_tie_columns", ()),
            decimal_columns=item.get("sql_decimal_columns", ()),
        )
        assert passed is expected_pass, (label, result.rows, hint)


def test_sqlite_examples_used_in_the_lessons():
    with closing(sqlite3.connect(":memory:")) as db:
        assert db.execute("SELECT 5/2, 5*1.0/2, 1/0, 1/NULLIF(0,0)").fetchone() == (2, 2.5, None, None)
        assert db.execute("SELECT CAST(-1.5 AS INTEGER), SUBSTR(STRFTIME('%Y','2026-05-29'),3,2)").fetchone() == (-1, "26")
        assert db.execute("""
            WITH d(s) AS (VALUES(100),(120)), rates AS (
                SELECT s,LAG(s) OVER(ORDER BY s) prev FROM d
            ) SELECT (s-prev)*1.0/NULLIF(prev,0) FROM rates WHERE prev IS NOT NULL
        """).fetchone() == (0.2,)
        assert db.execute("""
            WITH s(k) AS (VALUES(1),(2)), d(k,name) AS (VALUES(1,'HR'))
            SELECT (SELECT COUNT(*) FROM s LEFT JOIN d ON s.k=d.k WHERE d.name='HR'),
                   (SELECT COUNT(*) FROM s LEFT JOIN d ON s.k=d.k AND d.name='HR')
        """).fetchone() == (1, 2)
