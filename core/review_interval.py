"""Exact decimal review intervals and validation for SQLite-backed counters."""

from decimal import Context, Decimal, localcontext
from math import isnan

MAX_STREAK = (1 << 63) - 1

# Specific stored results of repeatedly subtracting binary 0.1 and 0.2 from
# 2.0 in the old scheduler. Do not round arbitrary imported factors to tenths.
_LEGACY_FACTORS = {
    1.7999999999999998: 1.8,
    1.6999999999999997: 1.7,
    1.5999999999999996: 1.6,
    1.5999999999999999: 1.6,
}


def _whole(value, maximum: int) -> bool:
    return (
        type(value) in (int, float)
        and 0 <= value <= maximum
        and int(value) == value
    )


def valid_review_numbers(interval, ease, streak) -> bool:
    """Accept integer-valued JSON numbers but not fractions or out-of-range counters."""
    return (
        _whole(interval, 30)
        and type(ease) in (int, float)
        and 1.5 <= ease <= 2.0
        and _whole(streak, MAX_STREAK)
    )


def _clamp(value, low, high):
    if type(value) not in (int, float) or (isinstance(value, float) and isnan(value)):
        return low
    return min(max(value, low), high)


def advance_review(interval, ease, streak, passed: bool, difficulty: int) -> tuple[int, float, int]:
    """Use the previous factor for growth, then apply the difficulty adjustment."""
    interval = int(_clamp(interval, 0, 30))
    streak = int(_clamp(streak, 0, MAX_STREAK))
    ease = _clamp(ease, 1.5, 2.0)
    factor = _LEGACY_FACTORS.get(ease, ease)
    # Binary64 input contributes up to 17 significant digits and interval <= 30.
    # Isolate the calculation from decimal contexts used by callers.
    with localcontext(Context(prec=28)):
        rate = Decimal(str(factor))
        if passed:
            interval = min(max(interval + 1, int(interval * rate)), 30)
            streak = min(streak + 1, MAX_STREAK)
            if difficulty >= 4:
                rate -= Decimal("0.1")
        else:
            interval = 1
            streak = 0
            rate -= Decimal("0.2")
        return interval, float(max(Decimal("1.5"), rate)), streak
