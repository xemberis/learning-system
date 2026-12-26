"""学习数据可移植导出/导入（JSON 格式，跨机器迁移用）。

与 backup_data.py 的整库 zip 备份互补：zip 用于同机恢复，JSON 用于
换机器/换目录迁移（不依赖 sqlite 文件格式，导入时按业务键合并）。

格式：
{
  "format": "learning-system-export",
  "version": 1,
  "exported_at": "2026-08-15T...",
  "data": {
    "attempts": [{id, lang, problem_id, code, passed, ai_feedback, ts}, ...],
    "problems_status": [{lang, problem_id, status, last_attempt_ts}, ...],
    "review_state": [...], "rubric_scores": [...], "learning_events": [...],
    "meta": [{key, value, updated_ts}, ...]
  }
}
"""
import hashlib
import io
import json
import sqlite3
from contextlib import closing, contextmanager, nullcontext
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable, List, Optional

from core.progress import ProgressDAO
from core.transfer_links import AttemptLinks, insert_history

FORMAT_NAME = "learning-system-export"
FORMAT_VERSION = 1

_EXPORT_TABLES = {
    "attempts": "SELECT id, lang, problem_id, code, passed, ai_feedback, ts, transfer_id FROM attempts "
                "LEFT JOIN transfer_ids ON kind='attempts' AND local_id=id ORDER BY id",
    "problems_status": "SELECT lang, problem_id, status, last_attempt_ts FROM problems_status",
    "review_state": "SELECT lang, problem_id, interval_days, ease, review_streak, "
                    "next_due_date, last_result, updated_ts FROM review_state",
    "rubric_scores": "SELECT lang, problem_id, attempt_id, dimension, dimension_id, score, "
                     "comment, prompt_version, model, ts, transfer_id FROM rubric_scores "
                     "LEFT JOIN transfer_ids ON kind='rubric_scores' AND local_id=id ORDER BY id",
    "learning_events": "SELECT event_type, lang, topic_id, problem_id, path_id, milestone_id, "
                       "payload_json, created_at, local_date, transfer_id FROM learning_events "
                       "LEFT JOIN transfer_ids ON kind='learning_events' AND local_id=id ORDER BY id",
    "meta": "SELECT key, value, updated_ts FROM meta",
}


@contextmanager
def _transfer_scope(dao: ProgressDAO):
    """跨表操作共用一个事务。保存点既能单独使用，也不会提交调用方的外层事务。"""
    conn = dao.conn
    conn.execute("SAVEPOINT learning_transfer")
    try:
        yield
        conn.execute("RELEASE learning_transfer")
    except BaseException:
        # 磁盘错误、触发器等可能已让 SQLite 回滚整个事务。
        if conn.in_transaction:
            conn.execute("ROLLBACK TO learning_transfer")
            conn.execute("RELEASE learning_transfer")
        raise


def export_all(dao: ProgressDAO) -> dict:
    """在同一个读取快照内导出学习记录。编辑器草稿只保存在本机。"""
    with _transfer_scope(dao):
        data = {key: list(_export_rows(dao.conn, sql)) for key, sql in _EXPORT_TABLES.items()}
        return {**_archive_header(), "data": data}


def _export_rows(conn: sqlite3.Connection, sql: str):
    cursor = conn.execute(sql)
    columns = [d[0] for d in cursor.description]
    for row in cursor:
        yield dict(zip(columns, row))


def _archive_header() -> dict:
    return {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def export_file_bytes(db_path: Path) -> bytes:
    """供下载回调使用。独立只读连接，逐行写 UTF-8，不持有面板的连接和全部行对象。"""
    encoder = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"))
    output = io.BytesIO()

    def write(value):
        output.write(encoder.encode(value).encode("utf-8"))

    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        output.write(b"{")
        for key, value in _archive_header().items():
            write(key)
            output.write(b":")
            write(value)
            output.write(b",")
        output.write(b'"data":{')
        for index, (name, sql) in enumerate(_EXPORT_TABLES.items()):
            if index:
                output.write(b",")
            write(name)
            output.write(b":[")
            for i, row in enumerate(_export_rows(conn, sql)):
                if i:
                    output.write(b",")
                write(row)
            output.write(b"]")
        output.write(b"}}")
    return output.getvalue()


def _validate(payload: dict) -> Optional[str]:
    """校验导出文件结构，返回错误描述（None = 通过）。"""
    if not isinstance(payload, dict):
        return "不是合法的 JSON 对象"
    if payload.get("format") != FORMAT_NAME:
        return f"不是本系统的导出文件（format={payload.get('format')!r}）"
    version = payload.get("version")
    if isinstance(version, str):
        # 兼容旧工具传入字符串形式的版本号。
        try:
            version = int(version)
        except ValueError:
            version = None
    if type(version) is not int or version < 1:
        return "导出文件版本无效，请选择包含正整数版本号的学习数据文件"
    if version > FORMAT_VERSION:
        return f"导出文件版本过新（{payload.get('version')} > {FORMAT_VERSION}），请升级系统"
    data = payload.get("data")
    if not isinstance(data, dict):
        return "缺少 data 字段"
    for table in ("attempts", "problems_status", "review_state",
                  "rubric_scores", "learning_events", "meta"):
        if table not in data or not isinstance(data[table], list):
            return f"缺少表数据: {table}"
    return None


def _insert_rows(dao: ProgressDAO, table: str, columns: List[str], rows: Iterable[dict]) -> int:
    """按列名批量插入（列名来自导出文件的 key，防御性过滤未知列）。"""
    if not rows:
        return 0
    # table_info 返回 (cid, name, ...)：列名在索引 1
    known = {d[1] for d in dao.conn.execute(f"PRAGMA table_info({table})").fetchall()}
    cols = [c for c in columns if c in known]
    if not cols:
        return 0
    placeholders = ",".join("?" for _ in cols)
    sql = f"INSERT INTO {table} ({','.join(cols)}) VALUES ({placeholders})"
    prepared = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        prepared.append(tuple(r.get(c) for c in cols))
    if prepared:
        # 外层合并事务已开启时不能在这里提前提交。
        with nullcontext() if dao.conn.in_transaction else dao.conn:
            dao.conn.executemany(sql, prepared)
    return len(prepared)


def import_all(dao: ProgressDAO, payload: dict) -> dict:
    """把导出数据合并进当前库。返回导入统计。"""
    err = _validate(payload)
    if err:
        raise ValueError(err)
    with _transfer_scope(dao):
        stats = _merge_tables(dao, payload["data"])
    dao._clear_memo()
    return stats


def read_archive(text: str) -> dict:
    """只读解析并检查文件结构。UI 可以在写入前预览六张表的记录数。"""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"JSON 内容无效，请检查第 {error.lineno} 行第 {error.colno} 列附近的内容") from error
    err = _validate(payload)
    if err:
        raise ValueError(err)
    return payload["data"]


def import_archive_once(dao: ProgressDAO, data: dict) -> Optional[dict]:
    """合并 read_archive 校验过的表，跨会话防重。底层 import_all 仍可主动重复追加。"""
    # 忽略导出时刻和 JSON 排版。只保存散列，不在回执中复制代码、文件路径或评分。
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    with _transfer_scope(dao):
        inserted = dao.conn.execute(
            "INSERT INTO import_receipts (digest) VALUES (?) ON CONFLICT(digest) DO NOTHING",
            (digest,),
        ).rowcount
        if not inserted:
            return None
        stats = _merge_tables(dao, data, dedup=True)
    dao._clear_memo()
    return stats


def _valid_due_date(value):
    if value is None:
        return True
    try:
        return date.fromisoformat(value).isoformat() == value
    except (ValueError, TypeError):
        return False


def _merge_tables(dao: ProgressDAO, data: dict, *, dedup=False) -> dict:
    stats = {"attempts": 0, "learning_events": 0, "rubric_scores": 0,
             "problems_status": 0, "review_state": 0, "meta": 0}

    # 保留源库编号只作查找，每条作答用 SQLite 实际分配的主键。不能假设目标 id 连续。
    links = AttemptLinks(data["attempts"], data["rubric_scores"], data["learning_events"])
    for position, row in enumerate(data["attempts"], 1):
        if not isinstance(row, dict):
            continue
        links.destination[position], added, copied = insert_history(
            dao.conn, "attempts", row, dedup=dedup,
        )
        stats["attempts"] += added
        if copied:
            links.copied.add(position)

    for table in ("learning_events", "rubric_scores"):
        for row in data[table]:
            if not isinstance(row, dict):
                continue
            mapped, detached, copy_parent, contradictory = links.remap(row, event=table == "learning_events")
            _, added, _ = insert_history(dao.conn, table, mapped, dedup=dedup,
                                         copy_parent=copy_parent, contradictory=contradictory)
            if added and detached:
                stats["unlinked_attempts"] = stats.get("unlinked_attempts", 0) + 1
            stats[table] += added

    # 键控表：按业务 ts 归并（l1006-02/l1004-09 案①）——导入行仅在
    # 其 updated/last_attempt ts 更新（或本地 ts 为 NULL 视作最旧）时才覆盖，
    # 堵「旧事件冒充新事件」（导入方旧作答覆盖本地新结果）的跨设备合并病。
    # 导入行自身 ts 为 NULL ⇒ 比较恒假 ⇒ 不覆盖现有值（保守不丢本地现行值）。
    for r in data["problems_status"]:
        if not isinstance(r, dict):
            continue
        dao.conn.execute(
            "INSERT INTO problems_status (lang, problem_id, status, last_attempt_ts) "
            "VALUES (?,?,?,?) "
            "ON CONFLICT(lang, problem_id) DO UPDATE SET "
            "status=excluded.status, last_attempt_ts=excluded.last_attempt_ts "
            "WHERE julianday(excluded.last_attempt_ts) > julianday(problems_status.last_attempt_ts) "
            "OR (julianday(problems_status.last_attempt_ts) IS NULL AND julianday(excluded.last_attempt_ts) IS NOT NULL)",
            (r.get("lang"), r.get("problem_id"), r.get("status"), r.get("last_attempt_ts")))
        stats["problems_status"] += 1
    skipped_review = 0
    for r in data["review_state"]:
        if not isinstance(r, dict):
            continue
        iv = r.get("interval_days", 3)
        ez = r.get("ease", 2.0)
        st = r.get("review_streak", 0)
        # l1006-02/l1004-13 折中案：值域外行跳过不导入＋计数告警（不整份拒绝、
        # 不删数据——脏行仍留在导出文件中可人工修）；与写侧夹钳同域。
        if not (isinstance(iv, (int, float)) and not isinstance(iv, bool) and 0 <= iv <= 30
                and isinstance(ez, (int, float)) and not isinstance(ez, bool) and 1.5 <= ez <= 2.0
                and isinstance(st, (int, float)) and not isinstance(st, bool) and st >= 0
                and _valid_due_date(r.get("next_due_date"))):
            skipped_review += 1
            continue
        dao.conn.execute(
            "INSERT INTO review_state "
            "(lang, problem_id, interval_days, ease, review_streak, next_due_date, "
            " last_result, updated_ts) VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(lang, problem_id) DO UPDATE SET "
            "interval_days=excluded.interval_days, ease=excluded.ease, "
            "review_streak=excluded.review_streak, next_due_date=excluded.next_due_date, "
            "last_result=excluded.last_result, updated_ts=excluded.updated_ts "
            "WHERE julianday(excluded.updated_ts) > julianday(review_state.updated_ts) "
            "OR (julianday(review_state.updated_ts) IS NULL AND julianday(excluded.updated_ts) IS NOT NULL)",
            (r.get("lang"), r.get("problem_id"), iv, ez, st,
             r.get("next_due_date"), r.get("last_result"), r.get("updated_ts")))
        stats["review_state"] += 1
    if skipped_review:
        print(f"[import] review_state 跳过 {skipped_review} 行值域外数据"
              f"（interval∈[0,30], ease∈[1.5,2.0], streak≥0，到期日期需有效）——原始行保留在导出文件中")
        stats["review_state_skipped"] = skipped_review
    for r in data["meta"]:
        if not isinstance(r, dict) or not r.get("key"):
            continue
        dao.conn.execute(
            "INSERT INTO meta (key, value, updated_ts) VALUES (?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_ts=excluded.updated_ts "
            "WHERE julianday(excluded.updated_ts) > julianday(meta.updated_ts) "
            "OR (julianday(meta.updated_ts) IS NULL AND julianday(excluded.updated_ts) IS NOT NULL)",
            (r.get("key"), r.get("value"), r.get("updated_ts")))
        stats["meta"] += 1
    return stats


def export_json(dao: ProgressDAO) -> str:
    return json.dumps(export_all(dao), ensure_ascii=False, indent=2)


def import_json(dao: ProgressDAO, text: str) -> dict:
    return import_all(dao, json.loads(text))
