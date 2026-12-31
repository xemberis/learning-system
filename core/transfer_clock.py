"""Exact 48-hour release times for ordered sets of prerequisites."""

from datetime import datetime, timedelta, timezone


DELAY = timedelta(hours=48)


def _deadline(key):
    """Accept a normalized record_utc key. Round up only at the datetime boundary."""
    if key is None:
        return None
    try:
        whole, fraction = key.split(".")
        first = datetime.fromisoformat(whole).replace(tzinfo=timezone.utc)
        micros = int(fraction[:6].ljust(6, "0"))
        if fraction[6:].strip("0"):
            micros += 1
        return first + DELAY + timedelta(microseconds=micros)
    except (OverflowError, ValueError):
        return None


def release_window(first_keys, now):
    """Return the valid count, earliest opening and actual hours left (zero if open)."""
    deadlines = [_deadline(key) for key in first_keys]
    valid = [due for due in deadlines if due is not None]
    if not valid or len(valid) != len(deadlines):
        return len(valid), None, None
    due = max(valid)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    wait = max(timedelta(0), due - now)
    return len(valid), due, wait.total_seconds() / 3600
