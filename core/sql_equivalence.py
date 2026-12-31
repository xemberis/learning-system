"""Compare SQLite result tables using the exercise's output contract."""

from collections import Counter, deque
from decimal import Decimal
from itertools import groupby
import math
import re

from core.runners.sql_runner import has_outer_order_by


_DECIMAL_TEXT = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?")
_ORDER_HINT = (
    "本次结果恰好按题目要求排列。请在最外层查询加上 ORDER BY，"
    "否则数据库无法保证每次都按这个顺序返回。"
)


def _cell_equal(actual, expected, allow_decimal_text, require_text):
    if require_text:
        return (actual is None or isinstance(actual, str)) and actual == expected
    if actual == expected:
        return True
    if (type(actual) is float and type(expected) is float
            and math.isfinite(actual) and math.isfinite(expected)):
        return abs(actual - expected) <= 2 * min(math.ulp(actual), math.ulp(expected))
    if (allow_decimal_text and type(expected) in (int, float)
            and isinstance(actual, str) and _DECIMAL_TEXT.fullmatch(actual)):
        return Decimal(actual) == Decimal(str(expected))
    if isinstance(actual, str) and type(expected) in (int, float):
        return actual == str(expected)
    if isinstance(expected, str) and type(actual) in (int, float):
        return expected == str(actual)
    return False


def _first_difference(actual, expected, decimal_columns, text_columns):
    for column, (value, target) in enumerate(zip(actual, expected)):
        if not _cell_equal(value, target, column in decimal_columns, column in text_columns):
            return column
    if len(actual) != len(expected):
        return min(len(actual), len(expected))
    return None


def _same_bag(actual, expected, decimal_columns, text_columns):
    # The fast path handles exact matches and retains duplicate counts.
    if Counter(map(tuple, actual)) == Counter(map(tuple, expected)):
        return not text_columns or all(
            value is None or isinstance(value, str)
            for row in actual
            for column, value in enumerate(row)
            if column in text_columns
        )
    # Do not pre-assign exact pairs in the approximate comparison. A row can
    # be equivalent to multiple targets and a valid matching can reassign it.
    matched = {}
    for start in range(len(actual)):
        queue = deque([start])
        seen = {}
        while queue:
            row = queue.popleft()
            for target, expected_row in enumerate(expected):
                if target in seen:
                    continue
                if _first_difference(actual[row], expected_row, decimal_columns, text_columns) is not None:
                    continue
                seen[target] = row
                if target in matched:
                    queue.append(matched[target])
                    continue
                # Move earlier assignments back along the augmenting path.
                parents = {actual_row: key for key, actual_row in matched.items()}
                while target is not None:
                    row = seen[target]
                    matched[target] = row
                    target = parents.get(row)
                break
            else:
                continue
            break
        else:
            return False
    return True


def requires_outer_sort(order, row_count):
    """Use the same policy for grading and for the prompt shown before a query."""
    return order == "ordered" or (order == "auto" and row_count > 1)


def compare_sql_rows(actual_rows, expected_rows, code, *, order="auto",
                     tie_columns=(), decimal_columns=(), text_columns=()) -> tuple[bool, str]:
    """Return a verdict and feedback that contains no expected cell values.

    The legacy `auto` policy requires a final sort for multi-row results.
    Explicit `unordered` uses a multiset. `tie_columns` identify adjacent
    tied sort groups in an ordered result, using zero-based column indices.
    `text_columns` compare strings and NULL without numeric coercion.
    """
    if len(actual_rows) != len(expected_rows):
        return False, f"行数：实际 {len(actual_rows)} / 期望 {len(expected_rows)}"

    decimal_columns = frozenset(decimal_columns)
    text_columns = frozenset(text_columns)
    if order == "unordered":
        if not _same_bag(actual_rows, expected_rows, decimal_columns, text_columns):
            return False, "结果中的行或重复次数与期望不一致。请检查筛选条件与 SELECT 字段顺序。"
    elif tie_columns:
        start = 0
        for _, group in groupby(expected_rows, key=lambda row: tuple(row[i] for i in tie_columns)):
            targets = list(group)
            end = start + len(targets)
            if not _same_bag(actual_rows[start:end], targets, decimal_columns, text_columns):
                return False, "结果内容或排序与期望不一致。请检查 SELECT 字段顺序与 ORDER BY。"
            start = end
    else:
        for index, (actual, expected) in enumerate(zip(actual_rows, expected_rows), 1):
            if len(actual) != len(expected):
                return False, f"第 {index} 行的列数不符。请检查 SELECT 字段。"
            column = _first_difference(actual, expected, decimal_columns, text_columns)
            if column is not None:
                if (column in text_columns and isinstance(expected[column], str)
                        and actual[column] is not None and not isinstance(actual[column], str)):
                    return False, f"第 {index} 行第 {column + 1} 列应输出文本。请保留字符串类型。"
                label = {bool: "布尔", int: "整数", float: "小数", type(None): "空值"}.get(
                    type(expected[column]), "文本"
                )
                return False, (f"第 {index} 行第 {column + 1} 列与期望不一致（该列类型＝{label}）。"
                               "请检查 SELECT 字段顺序与 ORDER BY。")

    if requires_outer_sort(order, len(expected_rows)) and not has_outer_order_by(code):
        return False, _ORDER_HINT
    return True, ""
