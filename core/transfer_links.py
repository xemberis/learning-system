"""只用同一份迁移文件里的记录解析提交引用，不能套用目标库的自增编号。"""
import hashlib
import json
import re
import sqlite3
from collections import Counter
from decimal import Decimal, InvalidOperation
from typing import Optional

from core.record_time import utc_key


HISTORY_TABLES = ("attempts", "rubric_scores", "learning_events")
HISTORY_COLUMNS = {
    "attempts": ("lang", "problem_id", "code", "passed", "ai_feedback", "ts"),
    "learning_events": ("event_type", "lang", "topic_id", "problem_id", "path_id",
                        "milestone_id", "payload_json", "created_at", "local_date"),
    "rubric_scores": ("lang", "problem_id", "attempt_id", "dimension", "dimension_id",
                      "score", "comment", "prompt_version", "model", "ts"),
}
_NUMERIC_SCORE = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def ensure_transfer_ids(conn: sqlite3.Connection):
    """只在首次升级时给历史行分配随机标识。旧程序照常读写原六表。"""
    def installed():
        return conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='transfer_ids'"
        ).fetchone()

    if installed():
        return
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if installed():
            return
        conn.execute("""
            CREATE TABLE transfer_ids (
                kind TEXT NOT NULL, local_id INTEGER NOT NULL, transfer_id TEXT NOT NULL,
                PRIMARY KEY(kind, local_id), UNIQUE(kind, transfer_id)
            ) WITHOUT ROWID
        """)
        for table in HISTORY_TABLES:
            conn.execute(f"INSERT INTO transfer_ids SELECT '{table}', id, lower(hex(randomblob(16))) FROM {table}")
            conn.execute(f"""
                CREATE TRIGGER transfer_insert_{table} AFTER INSERT ON {table}
                BEGIN
                    INSERT OR REPLACE INTO transfer_ids VALUES ('{table}', NEW.id, lower(hex(randomblob(16))));
                END
            """)
            conn.execute(f"""
                CREATE TRIGGER transfer_delete_{table} AFTER DELETE ON {table}
                BEGIN
                    DELETE FROM transfer_ids WHERE kind='{table}' AND local_id=OLD.id;
                END
            """)


def _equal_json(left, right):
    # JSON booleans are not numbers. An integral decimal and an integer may match.
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_equal_json(v, right[k]) for k, v in left.items())
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_equal_json(x, y) for x, y in zip(left, right))
    return left == right


def _event_text(value):
    """重新关联作答时保留 JSON 数字精度。字符串和对象键仍由标准库转义。"""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return "{" + ", ".join(json.dumps(k, ensure_ascii=False) + ": " + _event_text(v)
                              for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(map(_event_text, value)) + "]"
    return json.dumps(value, ensure_ascii=False)


def _attempt_passed(value):
    if isinstance(value, str) and value.strip() in ("0", "1"):
        return int(value.strip())
    return value


def _same_value(key, old, new):
    if old == new:
        return True
    if key in ("ts", "created_at"):
        stamp = utc_key(old)
        return stamp is not None and stamp == utc_key(new)
    if key == "passed":
        return _attempt_passed(old) == _attempt_passed(new)
    if key == "score" and type(old) in (int, float) and isinstance(new, str):
        text = new.strip(" \t\n\r\f\v")
        if len(text) <= 128 and _NUMERIC_SCORE.fullmatch(text):
            try:
                return Decimal(str(old)) == Decimal(text)
            except InvalidOperation:
                return False
    return False


def find_history(conn, table, token):
    if token is not None and (not isinstance(token, str) or not re.fullmatch("[a-f0-9]{32}", token)):
        raise ValueError(f"{table} 的迁移标识无效")
    fields = ",".join(HISTORY_COLUMNS[table])
    return token and conn.execute(
        f"SELECT id,{fields} FROM {table} JOIN transfer_ids ON local_id=id WHERE kind=? AND transfer_id=?",
        (table, token),
    ).fetchone()


def history_repair(conn, table, existing, row, *, contradictory=False):
    """只允许补全已清理作答的引用，其他内容冲突一律中止。体检和写入共用判断。"""
    repair = None
    if contradictory:
        raise ValueError(f"{table} 的作答引用与已有记录冲突，请核对源文件")
    for key, old in zip(HISTORY_COLUMNS[table], existing[1:]):
        new = row.get(key)
        if _same_value(key, old, new):
            continue
        conflict = ValueError(f"{table} 的迁移标识与已有记录内容冲突，请核对源文件")
        if key == "payload_json":
            try:
                left = json.loads(old, parse_float=Decimal)
                right = json.loads(new, parse_float=Decimal)
            except (TypeError, ValueError, InvalidOperation):
                raise conflict
            if _equal_json(left, right):
                continue
            if not all(isinstance(obj, dict) and "attempt_id" in obj for obj in (left, right)):
                raise conflict
            old, new = left.pop("attempt_id"), right.pop("attempt_id")
            if not _equal_json(left, right):
                raise conflict
        elif key != "attempt_id":
            raise conflict
        if new is None:
            continue
        if old is not None:
            # Only an actual, now-missing SQLite row ID proves that a link is repairable.
            previous = _positive_id(old)
            if previous is None or previous > 2**63 - 1:
                raise conflict
            if conn.execute("SELECT 1 FROM attempts WHERE id=?", (previous,)).fetchone():
                raise conflict
        repair = key
    return repair


def insert_history(conn, table, row, *, dedup, copy_parent=False, contradictory=False):
    """返回本地编号、是否新增、是否复制。老档不依据时间、答案或编号猜测重复。"""
    columns = HISTORY_COLUMNS[table]
    fields = ",".join(columns)
    if table == "attempts":
        row = {**row, "passed": _attempt_passed(row.get("passed"))}
    values = tuple(row.get(key) for key in columns)
    # 手工复制的作答及其整组子记录都需要新标识，包括此前未导入过的评分和事件。
    token = None if copy_parent else row.get("transfer_id")
    existing = find_history(conn, table, token)
    if existing and dedup:
        repair = history_repair(conn, table, existing, row, contradictory=contradictory)
        if repair:
            conn.execute(f"UPDATE {table} SET {repair}=? WHERE id=?", (row[repair], existing[0]))
        return existing[0], False, False
    cursor = conn.execute(f"INSERT INTO {table} ({fields}) VALUES ({','.join('?' for _ in columns)})", values)
    if token and not existing:
        # 主动追加已有记录时保留触发器新分配的标识，使两条历史下次都能独立迁移。
        conn.execute("UPDATE transfer_ids SET transfer_id=? WHERE kind=? AND local_id=?",
                     (token, table, cursor.lastrowid))
    return cursor.lastrowid, True, copy_parent or bool(existing)


def _positive_id(value):
    if isinstance(value, str) and value.isdecimal():
        try:
            value = int(value)
        except ValueError:
            return None
    return value if type(value) is int and value > 0 else None


class AttemptLinks:
    """旧版按自增编号升序导出但没有 id。只在题号、语言和可用证据吻合时沿用序号。"""

    def __init__(self, attempts: list, scores=(), events=()):
        self.by_source = {}
        self.destination = {}
        self.copied = set()
        self.legacy = Counter()
        self.proofs = {}
        self.legacy_gap = False
        for position, row in enumerate(attempts, 1):
            if not isinstance(row, dict):
                continue
            if "id" not in row:
                problem = (str(row.get("lang")), str(row.get("problem_id")))
                if isinstance(row.get("code"), str):
                    digest = hashlib.sha256(row["code"].encode("utf-8")).hexdigest()[:16]
                    self.legacy[problem, digest] += 1
            source = _positive_id(row.get("id", position))
            if source is None:
                continue
            # 重号时没有可信的唯一提交，但仍可保留作答和分数本身。
            self.by_source[source] = (position, row) if source not in self.by_source else None
        if self.legacy:
            # 即使只剩一个候选，越界引用也能证明原序号已不可信。
            def outside(row):
                return isinstance(row, dict) and (_positive_id(row.get("attempt_id")) or 0) > len(attempts)

            self.legacy_gap = any(outside(row) for row in scores)
            for event in events:
                if self.legacy_gap:
                    break
                if isinstance(event, dict):
                    try:
                        payload = json.loads(event.get("payload_json"))
                    except (TypeError, ValueError):
                        continue
                    self.legacy_gap = outside(payload)
                    if not isinstance(payload, dict) or not isinstance(payload.get("code_hash"), str):
                        continue
                    key = (str(event.get("lang")), str(event.get("problem_id"))), _positive_id(payload.get("attempt_id"))
                    digest = payload["code_hash"]
                    if self.proofs.setdefault(key, digest) != digest:
                        self.proofs[key] = None

    def match(self, row: dict, ref, code_hash=None) -> Optional[int]:
        match = self.by_source.get(_positive_id(ref))
        if not match:
            return None
        position, original = match
        if any(row.get(key) != original.get(key) for key in ("lang", "problem_id")):
            return None
        if "id" not in original:
            if self.legacy_gap:
                return None
            problem = (str(row.get("lang")), str(row.get("problem_id")))
            # 旧档可能只余一条同题同刻的其他作答，必须有同编号事件提供独立代码证据。
            proof = self.proofs.get((problem, _positive_id(ref)))
            if not proof or (code_hash and code_hash != proof) or self.legacy[problem, proof] != 1:
                return None
            if row.get("ts") and not _same_value("ts", row["ts"], original.get("ts")):
                return None
            code_hash = proof
        if code_hash:
            code = original.get("code")
            if not isinstance(code, str) or hashlib.sha256(code.encode("utf-8")).hexdigest()[:16] != code_hash:
                return None
        return position

    def remap(self, row: dict, *, event: bool = False):
        source = row
        if event:
            try:
                source = json.loads(row.get("payload_json"), parse_float=Decimal)
            except InvalidOperation as exc:
                raise ValueError("事件中的数值超出可读取范围，请核对源文件") from exc
            except (TypeError, ValueError):
                return row, False, False, False
        if not isinstance(source, dict) or source.get("attempt_id") is None:
            return row, False, False, False
        position = self.match(row, source["attempt_id"], source.get("code_hash"))
        target = self.destination.get(position)
        if target == source["attempt_id"] and type(source["attempt_id"]) is int:
            return row, False, position in self.copied, False
        rewritten = {**source, "attempt_id": target}
        if event:
            rewritten = {**row, "payload_json": _event_text(rewritten)}
        contradictory = position is None and _positive_id(source["attempt_id"]) in self.by_source
        return rewritten, target is None, position in self.copied, contradictory
