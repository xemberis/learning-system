"""Check the numerical examples and the inference contract in the R lessons."""

import re
from math import comb, log, sqrt
from pathlib import Path
from statistics import mean, variance

import pytest
import yaml

from core.r_equivalence import r_outputs_equivalent


R = Path(__file__).resolve().parents[1] / "content" / "r"


def _lesson(chapter):
    return (R / chapter / "_lesson.md").read_text(encoding="utf-8")


def _problem(chapter, name):
    return yaml.safe_load((R / chapter / f"{name}.yaml").read_text(encoding="utf-8"))


def _groups(code):
    return [
        [int(item) for item in body.split(",")]
        for body in re.findall(r"(?:^|\n)[ab] <- c\(([0-9, ]+)\)", code)
    ]


def test_apa_lesson_and_exercise_use_one_numerical_example():
    chapter, name = "06_mixed_apa", "05_apa_t"
    problem = _problem(chapter, name)
    left, right = _groups(problem["starter_code"])
    assert _groups(_lesson(chapter)) == [left, right]
    n, m = len(left), len(right)
    df = n + m - 2
    pooled = sqrt(((n - 1) * variance(left) + (m - 1) * variance(right)) / df)
    d = (mean(left) - mean(right)) / pooled
    t = d / sqrt(1 / n + 1 / m)
    line = f"t({df}) = {t:.2f}, p < .001"
    assert f"{line}, d = {d:.2f}" in _lesson(chapter)
    assert "tt$p.value" in problem["hints"][-1]
    assert r_outputs_equivalent(f'[1] "{line}"', problem["expected_output"], f"r/{chapter}/{name}")
    assert not r_outputs_equivalent(line.replace(" < ", " = "), problem["expected_output"], f"r/{chapter}/{name}")


def test_mcfadden_example_limits_the_deviance_shortcut_to_bernoulli():
    chapter, name = "07_glm", "05_pseudo_r2"
    lesson = _lesson(chapter)
    problem = _problem(chapter, name)
    # For grouped binary counts the saturated model is not a zero log-likelihood.
    def log_likelihood(successes, p):
        return log(comb(10, successes)) + successes * log(p) + (10 - successes) * log(1 - p)

    ll_fit = log_likelihood(4, .4) + log_likelihood(6, .6)
    ll_null = log_likelihood(4, .5) + log_likelihood(6, .5)
    mcfadden = 1 - ll_fit / ll_null
    assert mcfadden == pytest.approx(.1271, abs=.00005)
    assert f"{mcfadden:.4f}" in lesson
    assert "Bernoulli" in problem["statement"] and "饱和模型" in problem["statement"]
    assert "model.frame(fit)" in lesson and "logLik" in lesson
    assert r_outputs_equivalent("1.80e-1", problem["expected_output"], f"r/{chapter}/{name}")


def test_survival_lesson_separates_time_validation_and_hazard_from_causality():
    chapter, name = "11_survival", "04_cox_hr"
    lesson = _lesson(chapter)
    problem = _problem(chapter, name)
    assert "瞬时风险" in lesson and "零或负时间坐标" in lesson
    assert "瞬时风险" in problem["hints"][-1]
    assert "保护因子" not in problem["hints"][-1]
    assert r_outputs_equivalent("years\n0.110", problem["expected_output"], f"r/{chapter}/{name}")
    assert not r_outputs_equivalent("-0.11", problem["expected_output"], f"r/{chapter}/{name}")


def test_mediation_lesson_does_not_turn_a_nonsignificant_direct_effect_into_zero():
    chapter = "16_mediation"
    lesson = _lesson(chapter)
    explain = _problem(chapter, "05_explain_mediation")
    moderation = _problem(chapter, "04_moderated_mediation")
    assert "直接效应未达显著，不能据此断定直接效应为零" in lesson
    assert 'se = "bootstrap"' in lesson
    assert "不要求使用「部分中介」" in explain["rubric"]
    assert "不能确定其他具体路径" in explain["reference_answer"]
    assert any("一个显著、另一个不显著" in item for item in moderation["rubric"])
