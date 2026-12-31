"""Build a grouped run-length query over an ordered stream of binary results."""


def streak_query(source, minimum=1, *, key_count=None):
    """source is fixed program SQL exposing group keys, outcome, instant and serial.

    Named columns are bucket, item, success, instant and serial. A null instant
    sorts behind every timestamp. The serial resolves exact ties. Only rows
    newer than the most recent success count toward the unfinished run.
    """
    if minimum not in (1, 2):
        raise ValueError("expected a one- or two-event threshold")
    if key_count is not None:
        if type(key_count) is not int or not 1 <= key_count <= 400:
            raise ValueError("expected a batch of one to 400 distinct keys")
        # Set membership avoids a temporary covering index on the event
        # table when a large VALUES relation drives the join.
        marks = ",".join(["(?, ?)"] * key_count)
        source = f"SELECT * FROM ({source}) WHERE (bucket, item) IN (VALUES {marks})"
    return f"""
        WITH events AS ({source}),
        ranked AS (
            SELECT bucket, item, success, instant, serial,
                   ROW_NUMBER() OVER seq AS position,
                   SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END) OVER seq AS hits
            FROM events
            WINDOW seq AS (
                PARTITION BY bucket, item ORDER BY instant DESC, serial DESC
                ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
            )
        )
        SELECT bucket, item, COUNT(*) AS misses, MAX(instant) AS latest,
               MAX(CASE WHEN position = 1 THEN serial END) AS latest_serial
        FROM ranked
        WHERE success = 0 AND hits = 0
        GROUP BY bucket, item
        HAVING COUNT(*) >= {int(minimum)}
        ORDER BY misses DESC, latest DESC, latest_serial DESC
    """
