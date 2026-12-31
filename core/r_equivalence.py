"""Compare the values displayed by the R exercises."""

import re
from decimal import Decimal, InvalidOperation

from .r_display import display_scalar, display_vectors


_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
_NUMBER_TOKEN = re.compile(_NUMBER)
_PRINT_INDEX = re.compile(r"^\[([1-9][0-9]*)\][ \t]+")
_APA_T = re.compile(
    rf"t\( *([0-9]+) *\) *= *({_NUMBER}) *, *p *(<|=) *({_NUMBER})"
)
_DEPT_AVERAGE = re.compile(rf"([a-z]+) *: *({_NUMBER})")

_BASICS = "r/01_vectors_and_basics/"
_APA = "r/06_mixed_apa/05_apa_t"
_GROUP_MEAN = "r/03_dplyr/05_groupby_summarize"
_DEPT_MEAN = "r/14_real_world_data/04_group_avg"
_LOGRANK = "r/11_survival/03_logrank"
_NAMED_SCALARS = {
    _BASICS + "04_vector_names": "Bob",
    "r/05_lm_anova/01_lm_coef": "x",
    "r/06_mixed_apa/01_lmer_fixef": "years",
    "r/07_glm/01_logistic_coef": "years",
    "r/07_glm/02_odds_ratio": "years",
    "r/07_glm/04_predict_prob": "1",
    "r/11_survival/04_cox_hr": "years",
}
_CLUSTER_SIZES = {
    "r/12_clustering/01_kmeans_basic",
    "r/12_clustering/02_scale_first",
    "r/12_clustering/04_hclust",
}
_NUMERIC_VECTORS = {
    _BASICS + "03_vector_ops",
    _BASICS + "05_vector_filter",
    "r/02b_dataframe/04_apply_rowsum",
    "r/09_purrr_map/01_map_sqrt",
    "r/09_purrr_map/02_map2",
    "r/09_purrr_map/04_keep",
}
_STRING_VECTORS = {
    "r/02_logic_and_summary/05_ifelse_vector",
    "r/10_stringr_lubridate/01_str_upper",
    "r/10_stringr_lubridate/05_str_detect",
}
_STRING_SCALARS = {
    "r/02b_dataframe/02_filter_rows",
    "r/03_dplyr/01_filter",
    "r/03_dplyr/04_arrange",
    "r/10_stringr_lubridate/06_date_parsing",
    "r/14_real_world_data/03_clean_dept",
    "r/08_tidyr/03_separate",
    "r/10_stringr_lubridate/02_str_replace",
    "r/13_rmarkdown/03_knit_expand",
    "r/13_rmarkdown/04_yaml_extract",
}


def _lines(output: str) -> list[str]:
    return output.replace("\r\n", "\n").rstrip("\n").split("\n")


def _decimal(token: str) -> Decimal:
    if not _NUMBER_TOKEN.fullmatch(token):
        raise ValueError("expected a decimal number")
    return Decimal(token)


def _numeric_rows(lines: list[str]) -> list[list[Decimal]]:
    return [[_decimal(token) for token in line.split()] for line in lines]


def _strip_index(line: str) -> str:
    match = _PRINT_INDEX.match(line)
    return line[match.end():] if match is not None and match[1] == "1" else line


def _match_rows(lines, pattern, transform):
    values = []
    for line in lines:
        match = pattern.fullmatch(line)
        if match is None:
            raise ValueError("unexpected R output row")
        values.append(transform(*match.groups()))
    return values


def _key(lines: list[str], problem_id: str):
    if problem_id in {_APA, _GROUP_MEAN, _DEPT_MEAN} or problem_id in _STRING_SCALARS:
        lines = [display_scalar(line) for line in lines]
    if problem_id == _APA:
        return _match_rows(
            lines, _APA_T,
            lambda df, t, operator, p: (int(df), _decimal(t), operator, _decimal(p)),
        )
    if problem_id == _DEPT_MEAN:
        return _match_rows(lines, _DEPT_AVERAGE, lambda dept, value: (dept, _decimal(value)))
    if problem_id == _GROUP_MEAN:
        return _match_rows(
            lines, re.compile(rf"(\S+)\s+({_NUMBER})"),
            lambda label, value: (label, _decimal(value)),
        )
    if problem_id == _LOGRANK:
        return [_decimal(display_scalar(line).strip()) for line in lines]
    if problem_id in _STRING_VECTORS:
        return display_vectors(lines, character=True)
    if problem_id in _STRING_SCALARS:
        return lines
    if problem_id in _CLUSTER_SIZES:
        table_lines = lines[1:] if lines[0] == "" else lines
        if len(table_lines) == 2 and table_lines[0].split() == ["1", "2"]:
            lines = table_lines[1:]
    if len(lines) == 2 and _NAMED_SCALARS.get(problem_id) == lines[0]:
        lines = lines[1:]
    if (problem_id == "r/11_survival/02_survfit_median" and len(lines) == 2
            and lines[0] in {"median", "50%"}):
        lines = lines[1:]
    if problem_id in _NUMERIC_VECTORS:
        return [[_decimal(token) for token in row] for row in display_vectors(lines)]
    lines = [_strip_index(line) for line in lines]
    try:
        return _numeric_rows(lines)
    except ValueError:
        return lines


def r_outputs_equivalent(actual: str, expected: str, problem_id: str) -> bool:
    """Accept R display variants while preserving required values and row order."""
    if problem_id == _BASICS + "01_hello_world":
        def greeting_key(output: str) -> str:
            output = output.replace("\r\n", "\n").removesuffix("\n").strip(" ")
            return re.sub(r", *", ", ", output)

        return greeting_key(actual) == greeting_key(expected)
    actual_lines = [line.strip(" \t") for line in _lines(actual)]
    expected_lines = [line.strip(" \t") for line in _lines(expected)]
    if actual_lines == expected_lines:
        return True
    try:
        return _key(actual_lines, problem_id) == _key(expected_lines, problem_id)
    except (InvalidOperation, ValueError):
        return False
