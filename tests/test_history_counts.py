"""Synthetic histories for course, detail and review count consistency."""

from contextlib import closing

import pytest

from core.behavior_diag import problem_diagnostic_badges
from core.loader import Problem, Topic
from core.progress import ProgressDAO


@pytest.fixture
def dao():
    with closing(ProgressDAO(":memory:")) as conn:
        yield conn


def test_course_and_detail_agree_for_one_or_over_fifty_misses(dao, monkeypatch):
    from fastapi import BackgroundTasks
    from api.routes import practice

    problem = Problem("demo", "demo", "t", 1, [], "synthetic", "")
    topic = Topic("t", "t", "", [problem])
    monkeypatch.setattr(practice, "load_language", lambda _: [topic])
    monkeypatch.setattr(practice, "find_problem", lambda *args: (topic, problem))
    key = ("python", problem.id)

    def check(n):
        saved = practice.get_course_topics("python", dao)["topics"][0]["problems"][0]
        detail = practice.get_problem_detail("python", problem.id, BackgroundTasks(), dao)
        assert (saved["consecutive_failures"], detail["consecutive_failures"]) == (n, n)
        assert dao.repeated_mistakes() == ([{"lang": key[0], "problem_id": key[1], "misses": n}] if n >= 2 else [])
        tags = problem_diagnostic_badges(dao, [key]).get(key, [])
        assert [t["label"] for t in tags if t["code"] == "stuck"] == ([f"连续未通过 {n} 次"] if n >= 2 else [])

    check(0)
    dao.record_attempt_and_status(*key, "", False, "")
    check(1)
    with dao.conn:
        dao.conn.executemany("INSERT INTO attempts(lang,problem_id,code,passed,ts) "
                             "VALUES('python','demo','',0,?)",
                             [(f"2001-02-01 00:00:{i:02d}",) for i in range(52)])
    check(53)
    dao.record_attempt_and_status(*key, "", True, "")
    check(0)
    dao.record_attempt_and_status(*key, "", False, "")
    check(1)


def test_current_wrong_filter_is_specific_to_review(dao):
    key = ("sql", "x")
    for _ in range(2):
        dao.record_attempt_and_status(*key, "", False, "")
    dao.mark_status(*key, "solved")
    assert dao.consecutive_failures(*key) == 2
    assert dao.consecutive_failures_map([key, key]) == {key: 2}
    assert dao.repeated_mistakes() == dao.repeated_mistakes([key]) == []
    assert not problem_diagnostic_badges(dao, [key])


def test_out_of_order_insertions_do_not_win_a_tie_by_unrelated_row_id(dao):
    # Primary timestamps tie. B's last failure was written after A's.
    # An old attempt imported later for A must not change the tiebreak.
    with dao.conn:
        dao.conn.executemany("INSERT INTO attempts(lang,problem_id,ts,passed,code) VALUES('r',?,?,0,'')", [
            ("b", "2024-01-01 08:00:00+0800"),
            ("a", "2024-01-01 00:00:00.0002"),
            ("b", "2024-01-01T00:00:00.000200Z"),
            ("a", "2024-01-01 00:00:00.0001"),
        ])
        dao.conn.executemany("INSERT INTO problems_status(lang,problem_id,status) VALUES('r',?,'wrong')",
                             [("a",), ("b",)])
    keys = [("r", "a")] + [("r", str(n)) for n in range(405)] + [("r", "b")]
    assert dao.repeated_mistakes(keys) == dao.repeated_mistakes()
    assert [m["problem_id"] for m in dao.repeated_mistakes(keys)] == ["b", "a"]


def test_batches_do_not_count_duplicates_or_mix_courses_and_never_read_answer_text(dao):
    keys = [("python", str(n)) for n in range(801)] + [("cpp", "0")]
    for i in (0, 400, 800, 801):
        dao.record_attempt_and_status(*keys[i], "synthetic", False, "")
    dao.record_attempt_and_status(*keys[801], "", True, "")
    queries = []
    dao.conn.set_trace_callback(queries.append)
    assert dao.consecutive_failures_map([]) == {}
    assert dao.consecutive_failures_map(iter(keys + keys)) == {keys[i]: 1 for i in (0, 400, 800)}
    dao.conn.set_trace_callback(None)
    assert len(queries) == 3
    assert all("code" not in statement and "feedback" not in statement for statement in queries)
    for query in queries:
        access = [r[3] for r in dao.conn.execute("EXPLAIN QUERY PLAN " + query)]
        assert any("SEARCH a USING" in row and "idx_attempts_" in row
                   and "lang=?" in row and "problem_id=?" in row for row in access)
        assert not any("AUTOMATIC" in row for row in access)
