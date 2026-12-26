import re

import pytest

from core.judge import judge
from core.loader import load_language
from core.progress import ProgressDAO
from core.r_equivalence import r_outputs_equivalent
from core.runners.r_runner import RRunner


def _equivalent(problem, expected, actual):
    return r_outputs_equivalent(actual, expected, f"r/{problem}")


@pytest.mark.parametrize(
    "problem,expected,accepted,rejected",
    [
        (
            "01_vectors_and_basics/01_hello_world", "Hello, World!\n",
            [" Hello,World! \r\n", "Hello,  World!"],
            ['[1] "Hello, World!"', '"Hello, World!"', "Hello, World!\n\n"],
        ),
        (
            "01_vectors_and_basics/03_vector_ops", "[1] 30\n[1] 40 50\n[1] 100 400 900 1600 2500\n",
            ["30\n40\t50\n100 400 900 1600 2.5e3"],
            ["30\n50 40\n100 400 900 1600 2500", "30 40 50 100 400 900 1600 2500", "[2] 30\n40 50\n100 400 900 1600 2500"],
        ),
        (
            "01_vectors_and_basics/04_vector_names", "Bob\n 92\n",
            ["92\n", "  Bob \n9.2e1 "],
            ["Alice\n92", "[2] 92", "Bob\n93", "92\nBob"],
        ),
        (
            "01_vectors_and_basics/05_vector_filter", "[1] 15 22 17",
            ["15 22 17", "[1] 15 22\n[3] 17", "[1] 15 22\n [3]\t17.0"],
            ["[1] 15 22\n[2] 17", "[1] 15 22\n[1] 17", "15\n22\n17", "15 17 22"],
        ),
        (
            "02_logic_and_summary/05_ifelse_vector", '[1] "Fail" "Pass" "Fail"',
            ['Fail Pass Fail', '[1] "Fail"\n[2] "Pass" "Fail"'],
            ['[1] "Fail Pass" "Fail"', '[2] "Fail" "Pass" "Fail"', 'Fail pass Fail'],
        ),
        (
            "03_dplyr/05_groupby_summarize", "A 86\nB 90",
            ["A\t86.00\nB 9e1"],
            ["B 90\nA 86", "A 860\nB 90", "A86\nB90", "A 86 B 90"],
        ),
        (
            "06_mixed_apa/05_apa_t", "t(8) = 5.46, p < .001",
            ['t(8)=5.46,p < 0.001', '[1] "t(8) = 5.46, p < .001"'],
            ["t(7)=5.46,p<.001", "t(8)=5.46,p=.001", "t(8)=-5.46,p<.001", "t(8)=5.4601,p<.001"],
        ),
        (
            "10_stringr_lubridate/02_str_replace", "Phone: ***-****-****",
            ['[1] "Phone: ***-****-****"'],
            ['"Phone: ***-****-****"', "Phone: **-****-****", "Phone:  ***-****-****"],
        ),
        (
            "11_survival/02_survfit_median", "15",
            ["median\n15", " 50% \n 15.0"],
            ["mean\n15", "median\n12", "1\n15"],
        ),
        (
            "12_clustering/01_kmeans_basic", "3 3",
            ["\n1 2\n3 3\n", "[1] 3 3.0"],
            ["\n2 3\n3 3\n", "3\n3", "3 3 0"],
        ),
        (
            "14_real_world_data/04_group_avg", "engineering: 2\nhr: 3.5\nsales: 4.33",
            ["engineering:2.00\nhr : 3.50\nsales:4.33"],
            ["engineering 2\nhr 3.5\nsales 4.33", "hr: 3.5\nengineering: 2\nsales: 4.33"],
        ),
        (
            "05_lm_anova/03_anova_p", "0.00016",
            ["[1] 1.6e-04", "0.0001600"],
            ["0.00015999", "0,00016", "NaN", "1.6e-05", "0x1", "1_6e-05"],
        ),
    ],
)
def test_r_output_variants(problem, expected, accepted, rejected):
    for output in accepted:
        assert _equivalent(problem, expected, output), output
    for output in rejected:
        assert not _equivalent(problem, expected, output), output


def _r_run_problems():
    return [
        problem
        for topic in load_language("r")
        for problem in topic.problems
        if problem.judge_mode == "run"
    ]


@pytest.mark.parametrize("problem", _r_run_problems(), ids=lambda problem: problem.id)
def test_real_r_expected_output_and_extra_row(problem):
    expected = problem.expected_output
    assert r_outputs_equivalent(expected, expected, problem.id)
    assert not r_outputs_equivalent(expected.rstrip("\n") + "\nwrong", expected, problem.id)


def test_revised_glm_data_give_finite_model_and_expected_results():
    runner = RRunner()
    if not runner._resolve_rscript():
        pytest.skip("Rscript unavailable")
    glm = [problem for problem in _r_run_problems() if "/07_glm/" in problem.id]
    data = re.match(r"df <- data\.frame\([\s\S]+?\n\)", glm[0].starter_code)[0]
    assert all(problem.starter_code.startswith(data) for problem in glm)
    run = runner.run(data + """
fit <- glm(leave ~ years, family=binomial, data=df)
stopifnot(fit$converged, all(is.finite(coef(fit))))
cat(round(c(coef(fit)["years"], exp(coef(fit)["years"]), AIC(fit),
            predict(fit, data.frame(years=5), type="response"),
            1-fit$deviance / fit$null.deviance), 2), sep="\n")
""")
    assert run.ok and not run.stderr, run
    actual = run.stdout.splitlines()
    assert len(actual) == len(glm) == 5
    for problem, output in zip(glm, actual):
        assert r_outputs_equivalent(output, problem.expected_output, problem.id)


def test_judge_uses_r_equivalence_for_actual_submissions(monkeypatch):
    if not RRunner()._resolve_rscript():
        pytest.skip("Rscript unavailable")
    monkeypatch.setenv("LS_AI_OFFLINE", "1")
    dao = ProgressDAO(":memory:")
    problems = {problem.id: problem for problem in _r_run_problems()}
    cases = [
        ("01_vectors_and_basics/01_hello_world", 'cat(" Hello,World! ")', True),
        ("01_vectors_and_basics/01_hello_world", 'print("Hello, World!")', False),
        ("14_real_world_data/04_group_avg", 'cat("engineering: 2.00\nhr:3.50\nsales:4.33")', True),
        ("14_real_world_data/04_group_avg", 'cat("hr:3.50\nengineering: 2.00\nsales:4.33")', False),
    ]
    for problem, code, passed in cases:
        assert judge("r", problems[f"r/{problem}"], code, dao=dao).passed is passed
