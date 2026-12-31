"""Compare ISO calendar timestamps without rounding to a Julian day."""

from datetime import datetime, timedelta, timezone
import re


_ISO = re.compile(
    r"(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})"
    r"(?:[Tt ](?P<hm>[0-9]{2}:[0-9]{2})(?::(?P<sec>[0-9]{2})"
    r"(?:\.(?P<fraction>[0-9]+))?)?"
    r"(?P<zone>[Zz]|[+-](?:[01][0-9]|2[0-3]):?[0-5][0-9])?)?"
)


def utc_key(value):
    """Naive clocks in saved records are UTC. A missing or malformed date has no key."""
    if not isinstance(value, str):
        return None
    parts = _ISO.fullmatch(value.strip())
    if parts is None:
        return None
    try:
        whole = datetime.fromisoformat(
            parts["date"] + "T" + (parts["hm"] or "00:00") + ":" + (parts["sec"] or "00")
        )
        zone = parts["zone"] or "Z"
        if zone not in ("Z", "z"):
            minutes = int(zone[1:3])*60 + int(zone[-2:])
            whole -= timedelta(minutes=minutes if zone.startswith("+") else -minutes)
        # A common trailing zero does not change the instant. Keeping decimal
        # digits separately also preserves fractions longer than six places.
        return whole, (parts["fraction"] or "").rstrip("0")
    except (ValueError, OverflowError):
        return None


def strictly_newer(incoming, local):
    candidate = utc_key(incoming)
    if candidate is None:
        return False
    current = utc_key(local)
    return current is None or candidate > current


def local_stamp(previous=None, *, now=None):
    """Write UTC microseconds. Resolve short equal clock ticks on the same key."""
    current = (now if now is not None else datetime.now(timezone.utc)).astimezone(timezone.utc)
    current = current.replace(tzinfo=None)
    prior = utc_key(previous)
    if prior is not None:
        whole, fraction = prior
        last = whole.replace(microsecond=int((fraction[:6] + "000000")[:6]))
        # Avoid carrying a badly skewed imported clock into a new local update.
        if timedelta(0) <= last-current < timedelta(milliseconds=1) and last < datetime.max:
            current = last + timedelta(microseconds=1)
    return current.isoformat(sep=" ", timespec="microseconds")


def utc_sort_key(value, minutes=0):
    """Collation-safe UTC value for exact SQLite comparisons, preserving fractional digits."""
    parsed = utc_key(value)
    if parsed is None:
        return None
    whole, fraction = parsed
    try:
        if minutes:
            whole += timedelta(minutes=minutes)
    except (TypeError, ValueError, OverflowError):
        return None
    return whole.isoformat(sep=" ") + "." + (fraction or "0")


def day_span(start, end, column="ts"):
    """Indexed coarse date window with exact inclusive start and exclusive end.

    Only static SQL expressions are passed here. Both boundaries are UTC seconds.
    Dates just before midnight can round up when converted to a Julian day.
    """
    day = f"julianday({column})"
    lo = f"julianday({start})"
    hi = f"julianday({end})"
    precise = f"record_utc({column})"
    return (f"(({day} BETWEEN {lo} AND {hi} OR {day} IS NULL) "
            f"AND {precise} >= {start} AND {precise} < {end})")


def before_day(start, column="ts"):
    """Earlier records can round onto the first tick in a day."""
    day = f"julianday({column})"
    edge = f"julianday({start})"
    return (f"(({day} <= {edge} OR {day} IS NULL) AND record_utc({column}) < {start})")


# The cutoff must include every row on the boundary millisecond. The second
# branch also admits legacy ISO offsets which SQLite cannot parse itself.
LATEST_CANDIDATES = """(
    julianday(ts) >= COALESCE((
        SELECT julianday(ts) FROM attempts WHERE record_utc(ts) IS NOT NULL
        ORDER BY julianday(ts) DESC, id DESC
        LIMIT 1 OFFSET :edge
    ), 0) OR julianday(ts) IS NULL
)"""


def register_clock(conn):
    """Only the live connection needs these functions. No changes to the DB schema."""
    conn.create_function("record_newer", 2, strictly_newer, deterministic=True)
    conn.create_function("record_stamp", 1, local_stamp)
    conn.create_function("record_utc", 1, utc_sort_key, deterministic=True)
