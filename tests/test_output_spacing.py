"""真实题库的等价输出与反例。所有提交仅写临时库。"""
from types import SimpleNamespace

import pytest

from core.judge import _run_test_cases
from core.loader import load_language
from core.runners.base import RunResult


@pytest.fixture(scope="module")
def problems():
    return {p.id.split("/", 1)[1]: p.to_dict()
            for t in load_language("python") for p in t.problems}


def check(problem, *outputs, lang="python"):
    results = iter(outputs)
    runner = SimpleNamespace(run=lambda *a, **kw: RunResult(True, next(results)))
    return _run_test_cases(runner, lang, "", problem)


@pytest.mark.parametrize("output,ok,tip", [
    ("Hello, World!", True, ""),
    ("Hello,World!", True, "少了一个空格"),
    (" Hello,   World! ", True, "多了空格"),
    ("Hello, World! ", True, "行尾"),
    ("hello,World!", False, "大小写"),
    ("Hello，World！", False, "全角"),
    ("Hello World!", False, "逗号"),
    ("Hello,World", False, "感叹号"),
    ("Hello,\nWorld!", False, "换行"),
    ("Hello, Wo rld!", False, "单词中间"),
    ("Hello, Wrold!", False, "单词拼写"),
])
def test_greeting(problems, output, ok, tip):
    passed, _, hint = check(problems["01_hello_and_vars/01_hello_world"], output)
    assert passed is ok
    assert tip in hint if tip else not hint


def test_only_opted_in_problems(problems):
    assert check(problems["01_hello_and_vars/03_greeting_var"], "Hello,Python!")[0]
    assert not check(problems["08_files_exceptions/03_write_then_read"], "Hello,World!")[0]
    assert not check(problems["01_hello_and_vars/01_hello_world"], "Hello,World!", lang="agent_dev")[0]


def test_fields_preserve_boundaries_and_lines(problems):
    p = problems["07_dicts_sets/01_word_freq"]
    assert check(p, " apple   3 \nbanana  2\ncherry 1 ")[0]
    for out in ["apple3\nbanana 2\ncherry 1", "apple 3 banana 2 cherry 1",
                "banana 2\napple 3\ncherry 1", "apple 3\nbanana 2\ncherry 2"]:
        assert not check(p, out)[0]
    p = problems["05_lists/02_reverse"]
    assert not check(p, "5 4 3 21")[0]
    assert check(p, "5  4 3 2 1 ", "1  2 1 3 ")[0]
    assert not check(p, "5  4 3 2 1 ", "1 2 3 1")[0]


def test_kmeans_accepts_label_swap_only(problems):
    p = problems["14_sklearn_intro/05_kmeans"]
    assert check(p, "0 0 0 1 1 1")[0]
    assert check(p, "1 1 1  0 0 0")[0]
    assert not check(p, "1 0 1 1 0 0")[0]


def test_later_case_overrides_earlier_tip():
    p = {"output_spacing": "fields", "tests": [{"expected_output": "1 2"}, {"expected_output": "3 4"}]}
    ok, _, hint = check(p, "1  2", "3 4")
    assert ok and "第 1 组" in hint
    ok, _, hint = check(p, "1  2", "3 5")
    assert not ok and "第 2 组" in hint and "顺序都对" not in hint
    runner = SimpleNamespace(run=lambda *a, **kw: RunResult(False, "1  2", "ValueError"))
    ok, _, hint = _run_test_cases(runner, "python", "", p)
    assert not ok and "运行错误" in hint
