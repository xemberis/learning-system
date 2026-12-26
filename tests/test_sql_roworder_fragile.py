"""SQL 题库逐题用内存 SQLite 判分；不需要学习进度库或 AI。"""
import pytest

from core.judge import _run_test_cases
from core.loader import load_language
from core.runners.sql_runner import SQLRunner, has_outer_order_by


# 用题面条件独立推导查询，不能用 expected_rows 拼 SELECT 来“证明”期望正确。
QUERIES = {
    "01_select_all": "SELECT * FROM students ORDER BY id",
    "02_score_filter": "SELECT name FROM students WHERE score >= 80 ORDER BY id",
    "03_where_gt": "SELECT name, score FROM students WHERE score > 80 ORDER BY id",
    "04_where_and": "SELECT * FROM students WHERE score BETWEEN 80 AND 95 AND name LIKE '%a%'",
    "05_order_limit": "SELECT name, score FROM students ORDER BY score DESC LIMIT 3",
    "01_average_score": "SELECT AVG(score) AS avg_score FROM students",
    "02_max_score": "SELECT MAX(score) FROM students",
    "03_pass_fail_count": "SELECT CASE WHEN score>=60 THEN 'pass' ELSE 'fail' END AS category, COUNT(*) AS cnt "
                          "FROM students GROUP BY category ORDER BY category",
    "04_group_by": "SELECT department, COUNT(*) AS cnt FROM employees GROUP BY department ORDER BY cnt DESC",
    "05_having_avg": "SELECT department, AVG(salary) AS avg_salary FROM employees GROUP BY department "
                     "HAVING AVG(salary)>100 ORDER BY avg_salary DESC",
    "01_order_desc": "SELECT id,name,score FROM students ORDER BY score DESC",
    "02_lowest_2": "SELECT name,score FROM students ORDER BY score LIMIT 2",
    "03_distinct_grades": "SELECT DISTINCT grade FROM students ORDER BY grade",
    "04_union_names": "SELECT name FROM students UNION SELECT name FROM alumni ORDER BY name",
    "05_order_two_cols": "SELECT id,name,score FROM students ORDER BY score DESC,id",
    "01_inner_join": "SELECT s.name,d.name FROM students s JOIN departments d ON s.dept_id=d.id ORDER BY s.id",
    "02_left_join_null": "SELECT s.name FROM students s LEFT JOIN departments d ON s.dept_id=d.id WHERE d.id IS NULL",
    "03_join_filter": "SELECT s.name FROM students s JOIN departments d ON s.dept_id=d.id WHERE d.name='HR' ORDER BY s.id",
    "04_three_table_join": "SELECT s.name,d.name,c.name FROM students s JOIN departments d ON s.dept_id=d.id "
                           "JOIN courses c ON s.course_id=c.id ORDER BY s.id",
    "05_join_groupby": "SELECT d.name,COUNT(*) FROM students s JOIN departments d ON s.dept_id=d.id "
                       "GROUP BY d.name ORDER BY d.name",
    "01_above_avg": "SELECT name FROM students WHERE score>(SELECT AVG(score) FROM students) ORDER BY id",
    "02_in_subquery": "SELECT name FROM students WHERE dept_id IN (SELECT id FROM departments WHERE name='HR') ORDER BY id",
    "03_from_derived": "SELECT MAX(avg_score) FROM (SELECT AVG(score) AS avg_score FROM students GROUP BY class)",
    "04_case_grade": "SELECT name, CASE WHEN score>=90 THEN 'A' WHEN score>=80 THEN 'B' WHEN score>=60 THEN 'C' "
                     "ELSE 'F' END AS grade FROM students ORDER BY id",
    "05_case_count": "SELECT SUM(CASE WHEN score>=60 THEN 1 ELSE 0 END),"
                     "SUM(CASE WHEN score<60 THEN 1 ELSE 0 END) FROM students",
    "01_rank_in_class": "SELECT class,name,score,ROW_NUMBER() OVER (PARTITION BY class ORDER BY score DESC) AS rn "
                        "FROM students ORDER BY class,rn",
    "02_class_avg": "SELECT name,class,score,AVG(score) OVER (PARTITION BY class) FROM students ORDER BY id",
    "03_running_sum": "SELECT id,name,score,SUM(score) OVER (ORDER BY id) FROM students ORDER BY id",
    "04_lag": "SELECT date,sales,LAG(sales) OVER (ORDER BY date) FROM daily ORDER BY date",
    "05_top2_per_class": "SELECT class,name,score FROM (SELECT *, ROW_NUMBER() OVER "
                         "(PARTITION BY class ORDER BY score DESC) AS rn FROM students) "
                         "WHERE rn<=2 ORDER BY class,score DESC",
    "01_simple_cte": "WITH high_scorers AS (SELECT * FROM students WHERE score>=80) SELECT name FROM high_scorers ORDER BY id",
    "02_chained_cte": "WITH pass_s AS (SELECT * FROM students WHERE score>=60), "
                      "cnt AS (SELECT class,COUNT(*) FROM pass_s GROUP BY class) SELECT * FROM cnt ORDER BY class",
    "03_cte_window": "WITH ranked AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY class ORDER BY score DESC) rn "
                     "FROM students) SELECT class,name,score FROM ranked WHERE rn=1 ORDER BY class",
    "04_recursive_cte": "WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM seq WHERE n<5) "
                        "SELECT n FROM seq ORDER BY n",
    "05_cte_alias": "WITH scores(id,name,final_score) AS (SELECT id,name,score FROM students) "
                    "SELECT name,final_score FROM scores ORDER BY id",
    "01_basic_exists": "SELECT name FROM departments d WHERE EXISTS (SELECT 1 FROM students WHERE dept_id=d.id) ORDER BY id",
    "02_not_exists": "SELECT name FROM departments d WHERE NOT EXISTS (SELECT 1 FROM students WHERE dept_id=d.id)",
    "03_correlated_count": "SELECT name,(SELECT COUNT(*) FROM students WHERE dept_id=d.id) FROM departments d ORDER BY id",
    "04_exists_and": "SELECT name FROM departments d WHERE EXISTS (SELECT 1 FROM students WHERE dept_id=d.id AND score>=90) "
                     "ORDER BY id",
    "05_except_via_not_exists": "SELECT name FROM students s WHERE NOT EXISTS (SELECT 1 FROM alumni WHERE name=s.name) "
                               "ORDER BY name",
    "01_length": "SELECT name,LENGTH(name) FROM students ORDER BY LENGTH(name),id",
    "02_substr_initial": "SELECT name,UPPER(SUBSTR(name,1,1)) FROM students ORDER BY id",
    "03_like": "SELECT name FROM students WHERE name LIKE '%a%' ORDER BY id",
    "04_replace": "SELECT name,REPLACE(phone,'-','') FROM users ORDER BY id",
    "05_upper_concat": "SELECT UPPER(s.name)||' @ '||d.name FROM students s JOIN departments d ON s.dept_id=d.id ORDER BY s.id",
    "01_today": "SELECT DATE('2026-05-29','+7 days')",
    "02_strftime_month": "SELECT name,STRFTIME('%Y-%m',hire_date) FROM employees ORDER BY id",
    "03_julianday_diff": "SELECT name,CAST(JULIANDAY('2026-05-29')-JULIANDAY(hire_date) AS INTEGER) FROM employees ORDER BY id",
    "04_group_by_month": "SELECT STRFTIME('%Y-%m',hire_date) AS month,COUNT(*) FROM employees GROUP BY month ORDER BY month",
    "05_recent_30_days": "SELECT name FROM employees WHERE hire_date BETWEEN DATE('2026-05-29','-365 days') "
                         "AND '2026-05-29' ORDER BY hire_date",
    "01_is_null": "SELECT name FROM employees WHERE leave_date IS NULL ORDER BY id",
    "02_coalesce": "SELECT name,COALESCE(salary,0) FROM employees ORDER BY id",
    "03_nullif": "SELECT name,total/NULLIF(count,0) FROM stats ORDER BY id",
    "04_count_compare": "SELECT COUNT(*),COUNT(salary) FROM employees",
    "05_order_null": "SELECT name,salary FROM employees ORDER BY CASE WHEN salary IS NULL THEN 1 ELSE 0 END,salary",
    "01_avg_by_dept": "SELECT department,ROUND(AVG(engagement),2) FROM employees JOIN surveys USING(emp_id) "
                      "GROUP BY department ORDER BY department",
    "02_having_high": "SELECT department,ROUND(AVG(engagement),2) FROM employees JOIN surveys USING(emp_id) "
                      "GROUP BY department HAVING AVG(engagement)>=4 ORDER BY department",
    "03_headcount": "SELECT department,COUNT(*) FROM employees GROUP BY department ORDER BY department",
    "04_never_submitted": "SELECT name FROM employees e LEFT JOIN surveys s ON e.emp_id=s.emp_id "
                          "WHERE s.emp_id IS NULL ORDER BY name",
    "05_turnover_by_dept": "SELECT department,ROUND(100.0*SUM(status='left')/COUNT(*),1) AS turnover_rate "
                           "FROM employees GROUP BY department ORDER BY turnover_rate DESC",
}


def _problems():
    return [p for topic in load_language("sql") for p in topic.problems]


def test_reference_coverage():
    slugs = [p.id.split("/")[-1] for p in _problems()]
    assert len(QUERIES) == len(slugs) == 60
    assert set(QUERIES) == set(slugs)


@pytest.mark.parametrize("problem", _problems(), ids=lambda p: p.id)
def test_sql_curriculum_order(problem):
    sql = QUERIES[problem.id.split("/")[-1]]
    passed, result, hint = _run_test_cases(SQLRunner(), "sql", "-- 写在这里\n" + sql, problem.to_dict())
    assert passed, (result.stderr, hint, result.rows, problem.expected_rows)
    if len(problem.expected_rows) > 1 and problem.sql_order != "unordered":
        # 只删除最后的外层排序，保留窗口内排序和 LIMIT。
        query, marker, tail = sql.rpartition(" ORDER BY ")
        assert marker
        _, limit, n = tail.partition(" LIMIT ")
        passed, result, hint = _run_test_cases(SQLRunner(), "sql", query + limit + n, problem.to_dict())
        assert result.ok and not passed, (result.stderr, result.rows)
        if result.rows == problem.expected_rows:
            assert "最外层" in hint and "ORDER BY" in hint


@pytest.mark.parametrize("fragment", [
    "/* ORDER BY id */", "-- ORDER BY id", "WHERE 'its'' ORDER BY' <> ''",
    'AS "ORDER BY"', "AS [ORDER BY]", "AS \x60ORDER BY\x60",
    "WHERE EXISTS (SELECT 1 ORDER BY 1)", "WHERE (SELECT ROW_NUMBER() OVER (ORDER BY 1))=1",
])
def test_order_by_must_control_final_rows(fragment):
    sql = "SELECT x FROM t " + fragment
    problem = {"setup_sql": "CREATE TABLE t(x); INSERT INTO t VALUES (1),(2);", "expected_rows": [[1], [2]]}
    passed, result, hint = _run_test_cases(SQLRunner(), "sql", sql, problem)
    assert result.ok and not passed and "最外层" in hint


def test_outer_order_after_cte_and_comments():
    sql = "/* 练习 */ WITH t(x) AS (SELECT/* ; */1) SELECT x AS \x60a;b\x60 FROM t oRdEr/* 注释 */\nBY x"
    assert SQLRunner().run(sql).rows == [[1]]
    assert has_outer_order_by(sql)
    assert not has_outer_order_by("WITH t(x) AS (SELECT 1 ORDER BY 1) SELECT x FROM t")
    assert "请输入" in SQLRunner().run("-- 只有注释\n/* ; */").stderr
    assert not SQLRunner().run("-- 注释\nDROP TABLE students").ok
