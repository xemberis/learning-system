"""Exercise-level acceptance and near-miss checks without AI or learner state."""

from contextlib import closing
from types import SimpleNamespace

import pytest

from core import judge
from core.loader import load_language
from core.output_equivalence import numeric_equal
from core.progress import ProgressDAO
from core.runners.base import RunResult


def _problems(lang):
    return {p.id.split("/", 1)[1]: p for t in load_language(lang) for p in t.problems}


def _check(lang, p, output):
    if isinstance(output, tuple):
        outputs = iter(output)
        fake = SimpleNamespace(run=lambda *a, **kw: RunResult(True, next(outputs)))
    else:
        fake = SimpleNamespace(run=lambda *a, **kw: RunResult(True, output))
    return judge._run_test_cases(fake, lang, "", p.to_dict())[0]


@pytest.mark.parametrize("name,valid,wrong", [
    ("01_hello_and_vars/04_math_var", "7.0\n12.00", "7 12"),
    ("01_hello_and_vars/05_swap_vars", "a = 2,b=1", "a=2 b=1"),
    ("02_conditionals/01_odd_even", "Odd", "even"),
    ("04_functions/04_is_prime", (" True ", " False ", "False", "True"),
     ("1", "False", "False", "True")),
    ("06_strings/01_to_upper", "HELLO WORLD", "HELLO  WORLD"),
    ("13_scipy_stats/05_correlation", "9.3e-1", "0.9301"),
    ("13_scipy_stats/06_anova_one_way", "F = 39.5397  p=0.0000", "F=18.1373 p=0.0002"),
    ("15_ab_text/03_word_freq_top", "the 3\nfox 2\nbrown 1", "the 3\nfox 2\nfox 1"),
    ("18_generators_iter/05_iterator_class", "[5,4,3,2,1]", "[54,3,2,1]"),
    ("20_hr_pandas/02_turnover_rate", "24.40 %", "24.4"),
    ("20_numpy_basics/04_shape_and_sum", "形状：(5,)\n总件数:47", "形状: (5)\n总件数: 47"),
    ("21_datetime_ts/01_parse_date", "2024年03月15日", "2024年3月15日"),
    ("24_real_world_data/04_dept_avg", "Engineering: 2.0\nHr: 3.5\nSales: 4.33",
     "Engineering: 2.00\nHr: 3.50\nSales: 4.34"),
])
def test_python_contracts(name, valid, wrong):
    p = _problems("python")[name]
    assert _check("python", p, valid)
    assert not _check("python", p, wrong)


def test_prime_keeps_composite_and_unit_cases():
    p = _problems("python")["04_functions/04_is_prime"]
    assert not _check("python", p, ("True", "True", "False", "True"))
    assert not _check("python", p, ("True", "False", "True", "True"))
    assert not _check("python", p, ("True", "False", "False", "False"))


@pytest.mark.parametrize("output,passed,swapped", [
    ("0 0 0\t1 1 1", True, False),
    ("1 1 1 0 0 0", True, True),
    ("\t1 1 1\t0 0 0\t", True, True),
    ("1 1 1\n0 0 0", False, False),
    ("1 1 0\t1 0 0", False, False),
    ("01 1 1\t0 0 0", False, False),
    ("1 1 1\t00 0", False, False),
])
def test_python_cluster_labels_keep_the_same_field_spacing_rules(output, passed, swapped):
    problem = _problems("python")["14_sklearn_intro/05_kmeans"]
    fake = SimpleNamespace(run=lambda *a, **kw: RunResult(True, output))
    actual, _, hint = judge._run_test_cases(fake, "python", "", problem.to_dict())
    assert actual is passed
    if swapped:
        assert "两组的编号可以互换" in hint


def test_all_python_cases_reject_extra_output():
    for p in _problems("python").values():
        if p.judge_mode != "run":
            continue
        for case in p.tests or [{}]:
            expected = judge._expected_output(case, p.to_dict())
            problem = dict(p.to_dict(), tests=[case])
            for suffix, ok in [("", True), ("\nEXTRA", False)]:
                fake = SimpleNamespace(run=lambda *a, **kw: RunResult(True, expected.rstrip("\n") + suffix))
                assert judge._run_test_cases(fake, "python", "", problem)[0] is ok, p.id


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "0x8", "8+0", "8.0000000000000001",
                                 "8e9999999999", "８", "8_0", "8 kg", "8" * 200])
def test_decimal_comparison_does_not_parse_expressions_or_round(bad):
    assert not numeric_equal(bad, "8")


def test_r_preserves_raw_print_layout():
    p = _problems("r")["01_vectors_and_basics/01_hello_world"]
    assert _check("r", p, "Hello,World!\r\n")
    assert not _check("r", p, "Hello, World!\n\n")
    assert not _check("r", p, '[1] "Hello, World!"')
    _, displayed = judge._build_display("r", p.to_dict(), RunResult(True, "[2] 5"), False)
    assert displayed == "[2] 5"


def test_missing_course_package_is_retryable_but_typo_is_not(monkeypatch):
    p = _problems("r")["03_dplyr/01_filter"]
    with closing(ProgressDAO(":memory:")) as dao:
        for package, retry in [("dplyr", True), ("dpylr", False)]:
            error = f"Error in library({package}) : there is no package called '{package}'"
            fake = SimpleNamespace(run=lambda *a, **kw: RunResult(False, "", error))
            monkeypatch.setitem(judge._RUNNERS, "r", fake)
            r = judge.judge("r", p, f"library({package})", dao, pause_ai=True)
            assert r.retryable is retry
            assert dao.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == int(not retry)


def test_both_dataset_paths_read_the_same_course_copy():
    run = judge.PythonRunner().run(
        "from pathlib import Path\n"
        "a=Path('datasets/hr_employees.csv');b=Path('content/datasets/hr_employees.csv')\n"
        "print(a.read_bytes()==b.read_bytes(),b.is_symlink(),Path('core').exists())"
    )
    assert run.ok and run.stdout.strip() == "True False False"
