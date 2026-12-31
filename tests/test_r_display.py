"""Exercise-level regression cases for wrapped vectors and per-line output."""
import pytest

from core.judge import judge
from core.loader import load_language
from core.progress import ProgressDAO
from core.r_display import display_vectors
from core.r_equivalence import r_outputs_equivalent
from core.runners.base import RunResult
from core.runners.r_runner import RRunner


@pytest.fixture(scope="module")
def problems():
    return {p.id: p for t in load_language("r") for p in t.problems}


@pytest.mark.parametrize("key,good,bad", [
    ("01_vectors_and_basics/03_vector_ops",
     "[1] 30\n[1] 40 50\n[1] 100 400\n[3] 900 1600\n[5] 2500",
     "[1] 30\n[2] 40 50\n[1] 100 400 900 1600 2500"),
    ("02b_dataframe/04_apply_rowsum", "[1] 22 26\n [3] 30", "22 26\n30"),
    ("09_purrr_map/01_map_sqrt", "[1] 1 2 3\n[4] 4 5", "[1] 1 2 3\n[1] 4 5"),
    ("09_purrr_map/02_map2", "[1] 11 22\r\n[3] 33 44", "[1] 11 22\n[2] 33 44"),
    ("09_purrr_map/04_keep", "[1] 2 4 6\n[4] 8 1e1", "[1] 2 4\n[3] 6 10 8"),
    ("10_stringr_lubridate/01_str_upper", '[1] "ALICE"\n[2] "BOB" "CATHY"',
     '[1] "ALICE" BOB "CATHY"'),
    ("10_stringr_lubridate/05_str_detect", "apple banana grape", '[1] "apple"\n[2] banana grape'),
    ("03_dplyr/05_groupby_summarize", '[1] "A 86.00"\n[1] "B 90"', '[1] "A" "86"\n[1] "B 90"'),
    ("14_real_world_data/04_group_avg", '[1] "engineering: 2"\n[1] "hr: 3.5"\n[1] "sales: 4.33"',
     'engineering: 2\nhr: 3.5\nsales: 4.34'),
])
def test_r_print_groups(problems, key, good, bad):
    p = problems["r/" + key]
    assert r_outputs_equivalent(good, p.expected_output, p.id)
    assert not r_outputs_equivalent(bad, p.expected_output, p.id)


@pytest.mark.parametrize("key", [
    "02b_dataframe/02_filter_rows", "03_dplyr/01_filter", "03_dplyr/04_arrange",
    "10_stringr_lubridate/06_date_parsing", "14_real_world_data/03_clean_dept",
])
def test_one_printed_string_per_row(problems, key):
    p = problems["r/" + key]
    names = p.expected_output.strip().splitlines()
    rows = [f'[1] "{value}"' for value in names]
    assert r_outputs_equivalent("\n".join(rows), p.expected_output, p.id)
    for bad in ["\n".join(reversed(rows)), "\n".join(rows).replace("[1]", "[2]", 1),
                "\n".join(rows) + ' "extra"', "[1] " + " ".join(f'"{v}"' for v in names),
                "\n\n".join(rows), "\n".join(rows[:-1])]:
        assert not r_outputs_equivalent(bad, p.expected_output, p.id)


def test_string_boundaries_and_indices():
    assert display_vectors([r'[1] "a b" "c\"d"', r'[3] "" "山"'], character=True) == [
        ["a b", 'c"d', "", "山"]
    ]
    for malformed in [['[1] "a""b"'], ['[1] "a"b'], ['[1] "x'], ["a", "[2] b"]]:
        with pytest.raises(ValueError):
            display_vectors(malformed, character=True)


@pytest.mark.parametrize("output,passed", [
    ("[1] 0.94", True),
    ('[1] "0.94"', True),
    ('[1] "9.4e-1"', True),
    ('"0.94"', False),
    ('[1] "0.941"', False),
    ('[1] "NA"', False),
    ('[1] "NaN"', False),
    ('[1] "[1] 0.94"', False),
    ('[1] "0.94" "0.94"', False),
    ('[2] "0.94"', False),
])
def test_r_logrank_formatted_scalar(problems, output, passed):
    p = problems["r/11_survival/03_logrank"]
    assert r_outputs_equivalent(output, p.expected_output, p.id) is passed


@pytest.mark.parametrize("out,passed", [
    ("[1] 11 22\n[3] 33 44", True), ("[1] 11 22\n[4] 33 44", False),
    ("[1] 11 22\n[1] 33 44", False), ("[1] 11 22\n[3] 33 44\nwrong", False),
])
def test_raw_stdout_reaches_judge(monkeypatch, problems, out, passed):
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    monkeypatch.setattr(RRunner, "run", lambda *a, **kw: RunResult(ok=True, stdout=out))
    p = problems["r/09_purrr_map/02_map2"]
    assert judge("r", p, "print(11 * (1:4))", dao=ProgressDAO(":memory:")).passed is passed
