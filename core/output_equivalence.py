"""Opt-in comparisons for exercises where presentation is not the objective."""

import re
from decimal import Decimal, InvalidOperation


_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,4})?")
_SEPARATOR = re.compile(r"([,:=\[\]()%])")


def numeric_equal(actual: str, expected: str) -> bool:
    """Compare decimal values exactly. Never round a wrong value into a match."""
    if len(actual) > 128 or len(expected) > 128:
        return False
    if not (_NUMBER.fullmatch(actual) and _NUMBER.fullmatch(expected)):
        return False
    try:
        return Decimal(actual) == Decimal(expected)
    except InvalidOperation:
        return False


def _fields(line: str, mode: str) -> list[str]:
    if mode == "structured":
        # Delimiters remain tokens. Never join two words, digits or signs.
        line = _SEPARATOR.sub(r" \1 ", line.replace("：", ":"))
    return re.split(r"[ \t]+", line.strip(" \t"))


def equivalent_tip(actual: str, expected: str, mode: str) -> str:
    """Empty means no equivalence was established. Caller handles exact matches."""
    if mode not in {"numeric", "structured", "fields", "category", "top_words"}:
        return ""
    if len(actual) > max(4096, 8 * len(expected)):
        return ""
    rows = actual.split("\n")
    targets = expected.split("\n")
    if len(rows) != len(targets):
        return ""
    numeric = category = tie = False
    for i, (row, target) in enumerate(zip(rows, targets)):
        got, want = _fields(row, mode), _fields(target, mode)
        if len(got) != len(want):
            return ""
        if mode == "top_words" and i == 2 and want == ["quick", "1"]:
            if got[0] in {"brown", "jumps", "over", "lazy", "dog"}:
                got[0] = want[0]
                tie = True
        for a, e in zip(got, want):
            if a == e:
                continue
            if mode in ("numeric", "structured") and numeric_equal(a, e):
                numeric = True
            elif mode == "category" and a.isascii() and a.lower() == e.lower():
                category = True
            else:
                return ""
    if tie:
        return "第三名的词频并列，你选的单词也符合要求。"
    if category:
        return "判断正确。这道题接受大小写不同的类别名称，建议沿用题面的写法。"
    if numeric:
        return "数值相同，写法不同。若题面指定了小数位数，可以对照参考输出统一格式。"
    return "内容和顺序都对。建议按参考输出留出间距，方便阅读。"
