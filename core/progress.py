import logging
import os
import sqlite3
import threading
import time
import weakref
from contextlib import nullcontext
from collections.abc import Iterable
from pathlib import Path
from typing import Dict, List, Optional

from core.record_time import LATEST_CANDIDATES, before_day, day_span, local_stamp, utc_key, utc_sort_key
from core.review_interval import advance_review
from core.streak_count import streak_query

logger = logging.getLogger(__name__)
PRACTICE_PASS_CLOCK_PREFIX = "pilot:passed-at:"

_submission_lock = threading.Lock()
_last_submission_time = None


def submission_day(utc_timestamp: Optional[str]):
    from datetime import date, datetime, timezone
    if utc_timestamp is None:
        return date.today()
    instant = datetime.fromisoformat(utc_timestamp)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return instant.astimezone().date()


class DuplicateAttempt(Exception):
    """Another session already saved this answer while grading was in progress."""

    def __init__(self, passed: bool, feedback: str, attempt_id: int | None = None, *, history_only: bool = False):
        super().__init__("attempt already recorded")
        self.passed = passed
        self.feedback = feedback
        self.attempt_id = attempt_id
        self.history_only = history_only


_DEFAULT_DB = str(Path(__file__).resolve().parent.parent / "data" / "progress.db")
_VALID_DUE_DATE = "next_due_date >= '0001-01-01' AND date(next_due_date, '+0 days') = next_due_date"
_EXCLUDE_WRONG_REDO = (
    " AND NOT EXISTS (SELECT 1 FROM problems_status AS ps "
    "WHERE ps.lang=review_state.lang AND ps.problem_id=review_state.problem_id "
    "AND ps.status='wrong') "
)


def _local_time_window(days: int) -> str:
    """最近 N 个本地日，含今天。先取各自的本地零点再转 UTC，兼容时区偏移。"""
    n = int(days)
    if n < 1:
        return "0"
    return day_span(
        f"datetime('now','localtime','start of day','-{n - 1} days','utc')",
        "datetime('now','localtime','start of day','+1 day','utc')",
    )


def daily_attempts_sql(days: int) -> str:
    """热力图和趋势图用同一个日界和时间索引。"""
    n = int(days)
    # 小窗口的日期数远少于提交数，只转换每个日格的两个边界。
    # 很长的任意窗口改用单次范围扫描，避免生成海量空日期。
    if 1 <= n <= 366:
        return f"""
            WITH RECURSIVE days(d) AS (
              SELECT date('now','localtime')
              UNION ALL SELECT date(d,'-1 day') FROM days LIMIT {n}
            )
            SELECT d, COUNT(*) AS n, SUM(passed) AS p FROM days CROSS JOIN attempts
            WHERE {day_span("datetime(d,'utc')", "datetime(d,'+1 day','utc')")}
            GROUP BY d ORDER BY d
        """
    return (
        "SELECT DATE(substr(record_utc(ts),1,19), 'localtime') AS d, COUNT(*) AS n, SUM(passed) AS p "
        f"FROM attempts WHERE {_local_time_window(days)} GROUP BY d ORDER BY d"
    )


def _event_window(days: int):
    from datetime import date, timedelta
    today = date.today()
    if int(days) < 1:
        return "0", ()
    start = today - timedelta(days=min(int(days) - 1, (today - date.min).days))
    return ("local_date BETWEEN ? AND ? AND date(local_date, '+0 days') = local_date",
            (start.isoformat(), today.isoformat()))


def _guard_default_db_in_tests(db_path: Optional[str], env_override: Optional[str]) -> None:
    """测试和验收脚本必须使用独立进度库。检查优先级与实际连接一致。"""
    if os.environ.get("LS_TEST_MODE") != "1" and not os.environ.get("PYTEST_CURRENT_TEST"):
        return
    target = db_path or env_override
    personal = Path(_DEFAULT_DB)
    if target == ":memory:":
        return
    if target:
        candidate = Path(target)
        if candidate.resolve() != personal.resolve():
            try:
                if not candidate.samefile(personal):
                    return
            except FileNotFoundError:
                return
    raise RuntimeError("测试态禁开个人进度库（A5 闸）。"
                       f"个人库为 {_DEFAULT_DB}。请设置独立的 LS_PROGRESS_DB 或传入 db_path。")


def format_local_ts(ts_str: Optional[str]) -> str:
    """把库里存的 UTC 时间戳转成本地 'YYYY-MM-DD HH:MM'（解析失败原样返回）。

    直接用 UTC 原文展示会差 8 小时，用户看到"昨晚的提交显示成今天下午"，反人类。
    """
    if not ts_str:
        return ""
    if not isinstance(ts_str, str):
        return str(ts_str)
    if len(ts_str) < 16 or ts_str[10] not in ("T", "t", " "):
        return ts_str
    parsed = utc_key(ts_str)
    if parsed is None:
        return ts_str
    try:
        from datetime import timezone
        dt = parsed[0].replace(tzinfo=timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d %H:%M")
    except (ValueError, OverflowError, OSError):
        return ts_str


_INITIALIZED_DBS: set[tuple[str, int, int]] = set()
_INIT_CACHE_LOCK = threading.Lock()
_INIT_LOCKS = weakref.WeakValueDictionary()


def _initialization_lock(path):
    # The file may not exist yet. Keep one lock per active path, including waiters.
    if not path or path == ":memory:":
        return nullcontext()
    key = os.path.normcase(os.path.realpath(path))
    with _INIT_CACHE_LOCK:
        lock = _INIT_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _INIT_LOCKS[key] = lock
        return lock


def _db_file_identity(path: str) -> Optional[tuple[str, int, int]]:
    if not path or path == ":memory:":
        return None
    try:
        resolved = os.path.abspath(path)
        st = os.stat(resolved)
        return (resolved, st.st_dev, st.st_ino)
    except OSError:
        return None


def reset_init_cache() -> None:
    """清空进程内已初始化数据库缓存（测试与显式重建场景使用）。"""
    with _INIT_CACHE_LOCK:
        _INITIALIZED_DBS.clear()


class ProgressDAO:
    def __init__(self, db_path: Optional[str] = None):
        # LS_PROGRESS_DB 环境变量覆盖默认库路径——AppTest 等集成测试用它隔离真实数据
        env_override = os.environ.get("LS_PROGRESS_DB")
        _guard_default_db_in_tests(db_path, env_override)
        self.db_path = db_path or env_override or _DEFAULT_DB
        parent = os.path.dirname(os.path.abspath(self.db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with _initialization_lock(self.db_path):
            self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
            try:
                self._initialize_connection()
            except BaseException:
                # Closing also rolls back any unfinished migration.
                self.conn.close()
                raise

    def _initialize_connection(self):
        from core.record_time import register_clock
        register_clock(self.conn)
        # 并发：WAL + 5s busy_timeout + synchronous=NORMAL 兼顾安全与 Windows NTFS 性能
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA temp_store=MEMORY")
        self.conn.execute("PRAGMA cache_size=-16000")
        self.conn.execute("PRAGMA busy_timeout=5000")
        # 单次渲染内重复查询去重（dashboard 一次渲染会多次调 daily_streak 等）
        self._memo: dict = {}

        in_test = os.environ.get("LS_TEST_MODE") == "1" or bool(os.environ.get("PYTEST_CURRENT_TEST"))
        ident = None if in_test else _db_file_identity(self.db_path)
        if ident is not None:
            with _INIT_CACHE_LOCK:
                already_ready = ident in _INITIALIZED_DBS
            if already_ready:
                try:
                    self.conn.execute("SELECT 1 FROM schema_meta LIMIT 1").fetchone()
                    return
                except sqlite3.Error:
                    with _INIT_CACHE_LOCK:
                        _INITIALIZED_DBS.discard(ident)

        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS attempts (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              lang TEXT NOT NULL,
              problem_id TEXT NOT NULL,
              code TEXT NOT NULL,
              passed INTEGER NOT NULL,
              ai_feedback TEXT,
              ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS problems_status (
              lang TEXT NOT NULL,
              problem_id TEXT NOT NULL,
              status TEXT NOT NULL,
              last_attempt_ts TEXT,
              PRIMARY KEY (lang, problem_id)
            );
            CREATE TABLE IF NOT EXISTS submission_recovery_receipts (
              receipt_id TEXT PRIMARY KEY,
              submitted_at TEXT,
              attempt_id INTEGER NOT NULL,
              history_only INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS editor_drafts (
              lang TEXT NOT NULL,
              problem_id TEXT NOT NULL,
              code TEXT NOT NULL,
              saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              PRIMARY KEY (lang, problem_id)
            );
            CREATE TABLE IF NOT EXISTS import_receipts (
              digest TEXT PRIMARY KEY,
              imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS meta (
              key TEXT PRIMARY KEY,
              value TEXT NOT NULL,
              updated_ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_attempts_lang_pid ON attempts(lang, problem_id);
            CREATE TABLE IF NOT EXISTS review_state (
              lang TEXT NOT NULL,
              problem_id TEXT NOT NULL,
              interval_days INTEGER NOT NULL DEFAULT 3,
              ease REAL NOT NULL DEFAULT 2.0,
              review_streak INTEGER NOT NULL DEFAULT 0,
              next_due_date TEXT,
              last_result TEXT,
              updated_ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              PRIMARY KEY (lang, problem_id)
            );
            CREATE INDEX IF NOT EXISTS idx_review_due ON review_state(next_due_date);
            CREATE TABLE IF NOT EXISTS rubric_scores (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              lang TEXT NOT NULL,
              problem_id TEXT NOT NULL,
              attempt_id INTEGER,
              dimension TEXT NOT NULL,
              score INTEGER NOT NULL,
              comment TEXT,
              prompt_version TEXT,
              model TEXT,
              ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_rubric_lang_pid ON rubric_scores(lang, problem_id);
            CREATE TABLE IF NOT EXISTS learning_events (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              event_type TEXT NOT NULL,
              lang TEXT,
              topic_id TEXT,
              problem_id TEXT,
              path_id TEXT,
              milestone_id TEXT,
              payload_json TEXT,
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              local_date TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_events_type ON learning_events(event_type);
            CREATE INDEX IF NOT EXISTS idx_events_date ON learning_events(local_date);
            CREATE INDEX IF NOT EXISTS idx_events_lang_pid ON learning_events(lang, problem_id);
        """)
        self.conn.commit()
        # 时间列索引：attempts_by_day / 热力图 / rubric 趋势 / 漏斗都按时间过滤，
        # 缺索引时全部 SCAN 全表（EXPLAIN 实测）。逐个容错创建：
        # 老库缺列（如 learning_events.created_at）时跳过而不是崩溃。
        for _index_ddl in (
            "CREATE INDEX IF NOT EXISTS idx_attempts_ts ON attempts(ts)",
            # 旧进度导入可能保留时区偏移，不能直接按时间字符串或新分配的 id 排序。
            "CREATE INDEX IF NOT EXISTS idx_attempts_clock ON attempts(julianday(ts) DESC, id DESC, lang, problem_id, passed)",
            "CREATE INDEX IF NOT EXISTS idx_attempts_problem_clock ON attempts(lang, problem_id, julianday(ts) DESC, id DESC, passed)",
            "CREATE INDEX IF NOT EXISTS idx_rubric_ts ON rubric_scores(ts)",
            "CREATE INDEX IF NOT EXISTS idx_rubric_clock ON rubric_scores(julianday(ts))",
            "CREATE INDEX IF NOT EXISTS idx_events_created ON learning_events(created_at)",
            "CREATE INDEX IF NOT EXISTS idx_status_status_ts ON problems_status(status, last_attempt_ts)",
        ):
            try:
                self.conn.execute(_index_ddl)
            except sqlite3.OperationalError as e:
                logger.warning("skip index (old schema?): %s — %s", _index_ddl, e)
        self.conn.commit()
        self._migrate()
        from core.transfer_links import ensure_transfer_ids
        ensure_transfer_ids(self.conn)
        if not in_test:
            new_ident = _db_file_identity(self.db_path)
            if new_ident is not None:
                with _INIT_CACHE_LOCK:
                    _INITIALIZED_DBS.add(new_ident)

    def _migrate(self):
        """Lightweight migrations for existing databases."""
        # Serialize the schema check and ALTER statements across SQLite connections.
        self.conn.execute("BEGIN IMMEDIATE")
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(rubric_scores)").fetchall()}
        if "prompt_version" not in cols:
            self.conn.execute("ALTER TABLE rubric_scores ADD COLUMN prompt_version TEXT")
        if "model" not in cols:
            self.conn.execute("ALTER TABLE rubric_scores ADD COLUMN model TEXT")
        if "dimension_id" not in cols:
            # 能力维度标准化：规范 id（correctness/completeness/…）跨题可比
            self.conn.execute("ALTER TABLE rubric_scores ADD COLUMN dimension_id TEXT")
        cur = self.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='schema_meta'")
        if not cur.fetchone():
            self.conn.execute(
                "CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT)")
            self.conn.execute(
                "INSERT OR REPLACE INTO schema_meta VALUES ('schema_version', '2')")
        self.conn.commit()

    def _memoized(self, key: str, fn, ttl: float = 3.0):
        """只复用已提交的快照。其他连接的提交由 data_version 检测，
        本连接直接写入则由 total_changes 检测。回滚前的读取不进入缓存。"""
        import time as _time
        if self.conn.in_transaction:
            return fn()
        version = (self.conn.total_changes, self.conn.execute("PRAGMA data_version").fetchone()[0])
        hit = self._memo.get(key)
        now = _time.monotonic()
        if hit is not None and hit[2] == version and 0 <= now - hit[1] < ttl:
            return hit[0]
        value = fn()
        self._memo[key] = (value, now, version)
        return value

    def _clear_memo(self) -> None:
        self._memo.clear()

    def get_editor_draft(self, lang: str, pid: str):
        """返回本机手动保存的内容，不混用历史提交和当前编辑器。"""
        return self.conn.execute(
            "SELECT code, saved_at FROM editor_drafts WHERE lang=? AND problem_id=?", (lang, pid)
        ).fetchone()

    def editor_draft_dates(self) -> Dict[tuple, str]:
        """找题只读取草稿时间，正文按需单独读取。"""
        rows = self.conn.execute(
            "SELECT lang, problem_id, saved_at FROM editor_drafts ORDER BY lang, problem_id"
        )
        return {(lang, pid): saved_at for lang, pid, saved_at in rows}

    def replace_editor_draft(self, lang: str, pid: str, code: str, expected: str | None) -> bool:
        """只有本次操作看到的版本仍存在时才替换，旧标签页不能覆盖新草稿。"""
        if not pid or pid.startswith("AI_VARIANT::") or not code.strip():
            raise ValueError("只能保存题库中已有练习的非空作答")
        with self.conn:
            if expected is None:
                cur = self.conn.execute(
                    "INSERT INTO editor_drafts (lang, problem_id, code) VALUES (?, ?, ?) "
                    "ON CONFLICT(lang, problem_id) DO NOTHING",
                    (lang, pid, code),
                )
            else:
                cur = self.conn.execute(
                    "UPDATE editor_drafts SET code=?, saved_at=CURRENT_TIMESTAMP "
                    "WHERE lang=? AND problem_id=? AND code=?",
                    (code, lang, pid, expected),
                )
            return cur.rowcount == 1

    def save_editor_draft(self, lang: str, pid: str, code: str) -> None:
        if not pid or pid.startswith("AI_VARIANT::") or not code.strip():
            raise ValueError("只能保存题库中已有练习的非空作答")
        with self.conn:
            self.conn.execute(
                "INSERT INTO editor_drafts (lang, problem_id, code) VALUES (?, ?, ?) "
                "ON CONFLICT(lang, problem_id) DO UPDATE SET code=excluded.code, saved_at=CURRENT_TIMESTAMP",
                (lang, pid, code),
            )

    def delete_editor_draft(self, lang: str, pid: str, expected_code: str) -> bool:
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM editor_drafts WHERE lang=? AND problem_id=? AND code=?",
                (lang, pid, expected_code),
            )
            return cur.rowcount == 1

    def submission_time(self) -> str:
        """判题前记录 UTC 微秒。同一进程内的等时提交按顺序细分。"""
        global _last_submission_time
        with _submission_lock:
            _last_submission_time = local_stamp(_last_submission_time)
            return _last_submission_time

    def recent_submission(self, lang: str, pid: str, code: str, minutes: int, *, submitted_at=None):
        """只重放本题最近一次提交。改过再提交旧版本时，需要重新更新错题和复习状态。"""
        recent = self._recent_submission(lang, pid, code, minutes, submitted_at=submitted_at)
        return recent[:2] if recent is not None else None

    def _recent_submission(self, lang: str, pid: str, code: str, minutes: int, *, submitted_at=None):
        # 相同墙钟刻度的本次顺序时间可前推不足 1ms；沿用写入时的有界规则，
        # 不能把它误当未来作答。真实超前的导入时间不会推动当前时间。
        now = local_stamp(submitted_at)
        anchor = submitted_at if submitted_at is not None else now
        low = utc_sort_key(anchor, -minutes)
        high = utc_sort_key(anchor, minutes)
        if low is None or high is None:
            return None
        return self.conn.execute(
            "SELECT passed, ai_feedback, id FROM ("
            "SELECT code, passed, ai_feedback, ts, id FROM attempts "
            "WHERE lang=? AND problem_id=? "
            "AND (julianday(ts) BETWEEN julianday(?) AND julianday(?) OR julianday(ts) IS NULL) "
            "AND record_utc(ts) BETWEEN ? AND ? "
            "ORDER BY record_utc(ts) DESC, id DESC LIMIT 1"
            ") WHERE code=? AND record_utc(ts) <= ?",
            (lang, pid, low, now, low, utc_sort_key(now), code, high),
        ).fetchone()

    def record_attempt_and_status(self, lang: str, pid: str, code: str,
                                  passed: bool, ai_feedback: str,
                                  update_review: bool = False,
                                  difficulty: int = 3, *,
                                  dedup_minutes: int = 0,
                                  rubric: Optional[Dict] = None) -> int:
        """单事务写入 attempts + problems_status，避免半成功导致两表不一致。

        l1012-02（决议#6 原子包，l1007-23 方案 §三）：可选 update_review=True 把
        review_state UPSERT 并入同一 with（attempt+status+review 三写原子——消除
        「attempt 落、review_state 失败」的排期缺失窗）；默认 False 逐位等价改前。
        """
        attempt_id, _ = self.record_judgement(
            lang, pid, code, passed, ai_feedback, update_review, difficulty,
            dedup_minutes=dedup_minutes, rubric=rubric,
        )
        return attempt_id

    def record_judgement(self, lang, pid, code, passed, ai_feedback, update_review, difficulty,
                         *, dedup_minutes, rubric, submitted_at=None, recovery_id=None,
                         practice_passed_at=None) -> tuple[int, bool]:
        """返回作答编号和是否仅写入历史。比较与写入共享事务，判题期间不占用写锁。"""
        with self.conn:
            if dedup_minutes > 0 or recovery_id:
                # 预查与写入之间可能隔着一次慢速判题。拿到写锁后复查，避免两个窗口同时结算。
                if not self.conn.in_transaction:
                    self.conn.execute("BEGIN IMMEDIATE")
            existing = self._find_judgement_replay(lang, pid, code, dedup_minutes, submitted_at, recovery_id)
            if existing is None:
                attempt_id, history_only = self._write_judgement(
                    lang, pid, code, passed, ai_feedback, update_review, difficulty, rubric, submitted_at,
                )
                if passed and practice_passed_at is not None:
                    # Keep the successful assessment clock with the attempt even if telemetry fails.
                    saved_clock = self.conn.execute(
                        "INSERT INTO meta (key, value, updated_ts) "
                        "SELECT ? || transfer_id, ?, ? FROM transfer_ids WHERE kind='attempts' AND local_id=?",
                        (PRACTICE_PASS_CLOCK_PREFIX, practice_passed_at, practice_passed_at, attempt_id),
                    )
                    if saved_clock.rowcount != 1:
                        raise sqlite3.IntegrityError("未保存自评通过时间")
                if recovery_id:
                    self._store_recovery_receipt(recovery_id, submitted_at, attempt_id, history_only)
                self._clear_memo()
                return attempt_id, history_only
            replay = DuplicateAttempt(bool(existing[0]), existing[1] or "", existing[2] if recovery_id else None,
                                      history_only=bool(existing[3]))
            if not recovery_id:
                raise replay
        # A recovery can reuse a recent submission. Commit that receipt before returning the replay.
        raise replay

    def _find_judgement_replay(self, lang, pid, code, dedup_minutes, submitted_at, recovery_id):
        if recovery_id:
            stored = self.conn.execute(
                "SELECT a.passed, a.ai_feedback, a.id, r.history_only, a.lang, a.problem_id, a.code, r.submitted_at "
                "FROM submission_recovery_receipts r LEFT JOIN attempts a ON a.id=r.attempt_id "
                "WHERE r.receipt_id=?", (recovery_id,),
            ).fetchone()
            if stored is not None:
                if stored[4:] != (lang, pid, code, submitted_at):
                    raise ValueError("补存回执与原作答不匹配")
                return stored[:4]
        if dedup_minutes <= 0:
            return None
        recent = self._recent_submission(lang, pid, code, dedup_minutes, submitted_at=submitted_at)
        if recent is None:
            return None
        if recovery_id:
            self._store_recovery_receipt(recovery_id, submitted_at, recent[2], history_only=False)
        return (*recent, False)

    def _store_recovery_receipt(self, recovery_id, submitted_at, attempt_id, history_only):
        self.conn.execute(
            "INSERT INTO submission_recovery_receipts(receipt_id,submitted_at,attempt_id,history_only) VALUES (?,?,?,?)",
            (recovery_id, submitted_at, attempt_id, history_only),
        )

    def _write_judgement(self, lang, pid, code, passed, ai_feedback, update_review, difficulty, rubric, submitted_at):
        status = "solved" if passed else "wrong"
        stamp = submitted_at or self.submission_time()
        cur = self.conn.execute(
            "INSERT INTO attempts (lang, problem_id, code, passed, ai_feedback, ts) "
            "VALUES (?,?,?,?,?,?)",
            (lang, pid, code, 1 if passed else 0, ai_feedback, stamp),
        )
        history_only = submitted_at is not None and self.conn.execute(
            "SELECT 1 FROM problems_status WHERE lang=?1 AND problem_id=?2 "
            "AND record_utc(last_attempt_ts)>?3 AND record_utc(last_attempt_ts)<=?4 UNION ALL "
            "SELECT 1 FROM review_state WHERE lang=?1 AND problem_id=?2 "
            "AND record_utc(updated_ts)>?3 AND record_utc(updated_ts)<=?4 LIMIT 1",
            (lang, pid, utc_sort_key(stamp), utc_sort_key(local_stamp())),
        ).fetchone() is not None
        if not history_only:
            self.conn.execute(
                "INSERT OR REPLACE INTO problems_status "
                "(lang, problem_id, status, last_attempt_ts) VALUES (?,?,?,?)",
                (lang, pid, status, stamp),
            )
            if update_review:
                self._upsert_review_state_locked(lang, pid, passed, difficulty, stamp)
        if rubric and rubric.get("dimensions"):
            self._insert_rubric_scores_locked(
                lang, pid, cur.lastrowid, rubric["dimensions"],
                rubric.get("prompt_version"), rubric.get("model"), stamp,
            )
        return cur.lastrowid, history_only

    def _upsert_review_state_locked(self, lang: str, pid: str,
                                    passed: bool, difficulty: int, submitted_at=None) -> None:
        """review_state 计算＋UPSERT 纯体（无 with——调用方持事务；l1012-02 拆段）。"""
        from datetime import timedelta
        row = self.conn.execute(
            "SELECT interval_days, ease, review_streak, updated_ts FROM review_state WHERE lang=? AND problem_id=?",
            (lang, pid),
        ).fetchone()

        if row:
            interval, ease, streak = row[0], row[1], row[2]
        else:
            interval, ease, streak = 3, 2.0, 0

        # 按原倍率计算整天数，之后才调整难度。历史异常值只在本题下次结算时处理。
        interval, ease, streak = advance_review(interval, ease, streak, passed, difficulty)

        if submitted_at is None:
            submitted_at = local_stamp(row[3] if row else None)
        next_due = (submission_day(submitted_at) + timedelta(days=interval)).isoformat()
        self.conn.execute(
            "INSERT INTO review_state (lang, problem_id, interval_days, ease, review_streak, next_due_date, last_result, updated_ts) "
            "VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(lang, problem_id) DO UPDATE SET "
            "interval_days=excluded.interval_days, ease=excluded.ease, "
            "review_streak=excluded.review_streak, next_due_date=excluded.next_due_date, "
            "last_result=excluded.last_result, updated_ts=excluded.updated_ts",
            (lang, pid, interval, ease, streak, next_due, "pass" if passed else "fail", submitted_at),
        )

    # 兼容旧 API（test_progress 等）
    # l1007-07 守卫告警（l1004-10 遗留 1 ③支，零破坏）：旧双 API 生产调用面=0
    # （l1004-10 取证），现存调用集中在测试。若生产面出现调用 ⇒ 告警（收口①删旧前置观察）。
    def record_attempt(self, lang: str, pid: str, code: str, passed: bool, ai_feedback: str) -> int:
        import logging
        logging.getLogger(__name__).warning(
            "[legacy-api-guard] record_attempt 被调用（lang=%s pid=%s）——旧双 API 收口③观察期，"
            "生产面应走 record_attempt_and_status 单事务正身", lang, pid)
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO attempts (lang, problem_id, code, passed, ai_feedback) VALUES (?,?,?,?,?)",
                (lang, pid, code, 1 if passed else 0, ai_feedback),
            )
            self._clear_memo()
            return cur.lastrowid

    def mark_status(self, lang: str, pid: str, status: str) -> None:
        import logging
        logging.getLogger(__name__).warning(
            "[legacy-api-guard] mark_status 被调用（lang=%s pid=%s status=%s）——旧双 API 收口③观察期，"
            "生产面应走 record_attempt_and_status 单事务正身", lang, pid, status)
        with self.conn:
            self.conn.execute(
                "INSERT INTO problems_status (lang, problem_id, status, last_attempt_ts) "
                "VALUES (?,?,?,record_stamp(NULL)) "
                "ON CONFLICT(lang,problem_id) DO UPDATE SET status=excluded.status, "
                "last_attempt_ts=record_stamp(problems_status.last_attempt_ts)",
                (lang, pid, status),
            )
        self._clear_memo()

    def get_status(self, lang: str, pid: str) -> str:
        row = self.conn.execute(
            "SELECT status FROM problems_status WHERE lang=? AND problem_id=?",
            (lang, pid),
        ).fetchone()
        return row[0] if row else "unseen"

    def mistake_index(self) -> List[Dict]:
        """错题筛选、计数和续练只需题号与时间，不读取代码或点评。"""
        def _query():
            rows = self.conn.execute("""
                SELECT lang, problem_id, last_attempt_ts
                FROM problems_status WHERE status='wrong'
                ORDER BY record_utc(last_attempt_ts) DESC, lang, problem_id
            """)
            return [{"lang": lang, "problem_id": pid, "ts": ts} for lang, pid, ts in rows]
        return self._memoized("mistake_index", _query)

    def _mistakes_with_attempts(self, selected: Optional[List[Dict]] = None) -> List[Dict]:
        criteria = ""
        params = []
        if selected is not None:
            if not selected:
                return []
            if len(selected) > 100:
                raise ValueError("单次最多读取 100 道错题的代码")
            marks = ",".join("(?, ?)" for _ in selected)
            criteria = f" AND (ps.lang, ps.problem_id) IN (VALUES {marks})"
            params = [part for row in selected for part in (row["lang"], row["problem_id"])]
        rows = self.conn.execute(f"""
            SELECT ps.lang, ps.problem_id, ps.last_attempt_ts, l.code, l.ai_feedback
            FROM problems_status ps
            LEFT JOIN attempts l ON l.id = (
              SELECT a.id FROM attempts a WHERE a.lang=ps.lang AND a.problem_id=ps.problem_id
              ORDER BY record_utc(a.ts) DESC, a.passed ASC, a.id DESC LIMIT 1
            )
            WHERE ps.status='wrong'{criteria}
            ORDER BY record_utc(ps.last_attempt_ts) DESC, ps.lang, ps.problem_id
        """, params)
        return [
            {"lang": r[0], "problem_id": r[1], "ts": r[2], "code": r[3] or "", "ai_feedback": r[4] or ""}
            for r in rows
        ]

    def mistake_page(self, selected: List[Dict]) -> List[Dict]:
        """只查询显示页仍需重做的题，沿用筛选结果原有顺序。其他窗口已解决的题自动跳过。"""
        found = {(row["lang"], row["problem_id"]): row for row in self._mistakes_with_attempts(selected)}
        return [found[key] for row in selected if (key := (row["lang"], row["problem_id"])) in found]

    def list_mistakes(self) -> List[Dict]:
        """完整列表保持旧调用约定。交互页面使用 mistake_index 和 mistake_page。"""
        return self._memoized("list_mistakes", self._mistakes_with_attempts)

    def problem_attempts(self, lang: str, pid: str, *, passed: bool | None = None,
                         before: int | None = None, limit: int = 10) -> List[Dict]:
        """本题历史的轻量摘要。游标限定于同一题，按实际作答时间/id 倒序。"""
        if not 1 <= limit <= 100:
            raise ValueError("每页可读取 1 至 100 条记录")
        params = [lang, pid]
        criteria = ["lang=?", "problem_id=?"]
        if passed is not None:
            criteria.append("passed=?")
            params.append(int(passed))
        if before is not None:
            cursor = self.conn.execute(
                "SELECT COALESCE(record_utc(ts), '') FROM attempts WHERE id=? AND lang=? AND problem_id=?",
                (before, lang, pid),
            ).fetchone()
            if cursor is None:
                return []
            criteria.append("(COALESCE(record_utc(ts), ''), id) < (?, ?)")
            params.extend((cursor[0], before))
        rows = self.conn.execute(
            "SELECT id, ts, passed FROM attempts WHERE " + " AND ".join(criteria) +
            " ORDER BY record_utc(ts) DESC, id DESC LIMIT ?", [*params, limit],
        )
        return [{"id": i, "ts": ts, "passed": bool(ok)} for i, ts, ok in rows]

    def problem_attempt(self, lang: str, pid: str, attempt_id: int):
        """只在学习者选中一条记录时载入代码和反馈，避免跨题展示。"""
        item = self.conn.execute(
            "SELECT code, ai_feedback FROM attempts WHERE lang=? AND problem_id=? AND id=?",
            (lang, pid, attempt_id),
        ).fetchone()
        return {"code": item[0], "feedback": item[1] or ""} if item else None

    def summary_by_lang(self) -> Dict[str, Dict[str, int]]:
        def _query():
            out: Dict[str, Dict[str, int]] = {}
            rows = self.conn.execute(
                "SELECT lang, status, COUNT(*) FROM problems_status GROUP BY lang, status"
            ).fetchall()
            for lang, status, n in rows:
                out.setdefault(lang, {"total": 0, "solved": 0, "wrong": 0})
                out[lang]["total"] += n
                if status in ("solved", "wrong"):
                    out[lang][status] += n
            return out
        return self._memoized("summary_by_lang", _query)

    def repeated_mistakes(self, available: Optional[Iterable[tuple[str, str]]] = None) -> List[Dict]:
        """Current wrong exercises with at least two failures after their most recent pass."""
        # In the review UI only current exercises are actionable. Avoid ranking attempts
        # from retired courses, even when the imported log is much larger than the catalog.
        if available is None:
            rows = self._failure_runs(None, current_wrong=True)
        else:
            ids = list(dict.fromkeys(available))
            rows = []
            for start in range(0, len(ids), 400):
                rows.extend(self._failure_runs(ids[start:start + 400], current_wrong=True))
            if len(ids) > 400:
                rows.sort(key=lambda row: (row[2], row[3] or "", row[4]), reverse=True)
        return [{"lang": lang, "problem_id": pid, "misses": misses} for lang, pid, misses, _, _ in rows]

    def _failure_runs(self, batch, *, current_wrong):
        # Both entry points count from the same attempt history. Only the
        # review ranking requires the exercise still to be marked wrong.
        if batch == []:
            return []
        events = ("SELECT a.lang AS bucket, a.problem_id AS item, a.passed AS success, "
                  "record_utc(a.ts) AS instant, a.id AS serial FROM attempts AS a")
        if current_wrong:
            events += (" JOIN problems_status AS s ON a.lang=s.lang AND a.problem_id=s.problem_id "
                       "WHERE s.status='wrong'")
        sql = streak_query(events, 2 if current_wrong else 1,
                           key_count=len(batch) if batch is not None else None)
        return self.conn.execute(sql, [part for key in batch or () for part in key]).fetchall()

    def attempt_count(self, lang: str, pid: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM attempts WHERE lang=? AND problem_id=?",
            (lang, pid),
        ).fetchone()
        return row[0] if row else 0

    def consecutive_failures(self, lang: str, pid: str) -> int:
        """Count every failure following the last recorded pass, including a single miss."""
        return self.consecutive_failures_map([(lang, pid)]).get((lang, pid), 0)

    def consecutive_failures_map(self, pairs: Iterable[tuple[str, str]]) -> Dict[tuple[str, str], int]:
        """Return nonzero run lengths. Missing keys have no current failures."""
        unique = list(dict.fromkeys(pairs))
        out: Dict[tuple[str, str], int] = {}
        for start in range(0, len(unique), 400):
            rows = self._failure_runs(unique[start:start + 400], current_wrong=False)
            for lang, pid, misses, _, _ in rows:
                out[(lang, pid)] = int(misses)
        return out

    def set_meta(self, key: str, value: str) -> None:
        self.set_meta_batch({key: value})

    def set_meta_batch(self, values: Dict[str, str]) -> None:
        """一次提交相互依赖的配置，任一键写入失败时回滚整组。"""
        with self.conn:
            self.conn.executemany(
                "INSERT INTO meta (key, value, updated_ts) VALUES (?, ?, record_stamp(NULL)) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_ts=record_stamp(meta.updated_ts)",
                values.items(),
            )

    def get_meta(self, key: str, default: Optional[str] = None) -> Optional[str]:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def compare_and_set_meta(self, key: str, previous: Optional[str], value: str) -> bool:
        """仅在同一版本上修改一项。None 表示没有记录，与空字符串不同。"""
        with self.conn:
            if previous is None:
                cursor = self.conn.execute(
                    "INSERT INTO meta(key,value,updated_ts) VALUES (?,?,record_stamp(NULL)) "
                    "ON CONFLICT(key) DO NOTHING", (key, value))
            else:
                cursor = self.conn.execute(
                    "UPDATE meta SET value=?, updated_ts=record_stamp(updated_ts) "
                    "WHERE key=? AND value=?", (value, key, previous))
            return cursor.rowcount == 1

    def get_meta_ts(self, key: str) -> Optional[str]:
        row = self.conn.execute("SELECT updated_ts FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def recent_attempts(self, limit: int = 20) -> List[Dict]:
        candidates = LATEST_CANDIDATES if limit >= 0 else "1"
        rows = self.conn.execute(
            "SELECT lang, problem_id, passed, ai_feedback, ts FROM attempts "
            f"WHERE {candidates} ORDER BY record_utc(ts) DESC, id DESC LIMIT :size",
            {"size": limit, "edge": max(0, limit - 1)},
        ).fetchall()
        return [
            {"lang": r[0], "problem_id": r[1], "passed": bool(r[2]),
             "ai_feedback": r[3] or "", "ts": r[4]}
            for r in rows
        ]

    def last_practiced(self, available: Optional[set[tuple[str, str]]] = None):
        """按时间索引找到最近一道正式题，可跳过已下架的题号，不读取代码和点评。"""
        if available is not None and not available:
            return None
        size = 32
        while True:
            rows = self.conn.execute(
                f"SELECT lang, problem_id, record_utc(ts) FROM attempts WHERE {LATEST_CANDIDATES} "
                "ORDER BY record_utc(ts) DESC, id DESC LIMIT :size",
                {"edge": size - 1, "size": size},
            ).fetchall()
            for lang, pid, stamp in rows:
                if stamp is None:
                    return None
                if not pid.startswith("AI_VARIANT::") and (available is None or (lang, pid) in available):
                    return lang, pid
            if len(rows) < size:
                return None
            size *= 4

    def attempts_by_day(self, days: int = 14) -> List[Dict]:
        rows = self.conn.execute(daily_attempts_sql(days)).fetchall()
        return [{"date": r[0], "attempts": r[1], "passed": r[2] or 0} for r in rows]

    def attempts_on_day(self, day: str, *, passed: bool | None = None,
                        limit: int = 20, offset: int = 0) -> List[Dict]:
        """回看当天的提交，不批量载入代码和点评。"""
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("提交记录分页范围无效")
        window = day_span("datetime(:day,'utc')", "datetime(:day,'+1 day','utc')")
        status_filter = "" if passed is None else " AND passed=:passed"
        rows = self.conn.execute(
            "SELECT id, lang, problem_id, ts, passed FROM attempts "
            f"WHERE {window} "
            f"{status_filter} ORDER BY record_utc(ts) DESC, id DESC LIMIT :size OFFSET :skip",
            {"day": day, "passed": passed, "size": limit, "skip": offset},
        )
        return [{"id": i, "lang": lang, "problem_id": pid, "ts": ts, "passed": bool(ok)}
                for i, lang, pid, ts, ok in rows]

    def report_activity(self, start_day: str, end_day: str) -> Dict:
        """Read submission counts and first recorded passes over inclusive local dates."""
        start = "datetime(:start_day,'utc')"
        window = day_span(start, "datetime(:end_day,'+1 day','utc')")
        rows = self.conn.execute(
            f"""
            WITH by_exercise AS (
              SELECT lang, problem_id, COUNT(*) AS submissions, SUM(passed = 1) AS pass_events
              FROM attempts
              WHERE {window} AND record_utc(ts) <= :as_of
              GROUP BY lang, problem_id
            )
            SELECT COALESCE(SUM(submissions), 0), COALESCE(SUM(pass_events), 0),
                   COUNT(*), COUNT(CASE WHEN pass_events > 0 AND NOT EXISTS (
                     SELECT 1 FROM attempts history
                     WHERE history.lang = period.lang AND history.problem_id = period.problem_id
                       AND {before_day(start, "history.ts")} AND history.passed = 1
                   ) THEN 1 END)
            FROM by_exercise period
            """,
            {"start_day": start_day, "end_day": end_day, "as_of": utc_sort_key(local_stamp())},
        ).fetchone()
        return dict(zip(("submissions", "pass_events", "exercises", "first_passes"), rows))

    def daily_streak(self) -> int:
        """今天尚未练习时从昨天开始。逐日查时间索引，遇到断档即止。"""
        from datetime import date
        today = date.today().isoformat()

        def _query():
            return self.conn.execute(f"""
                WITH RECURSIVE streak(day, n) AS (
                  SELECT :today, EXISTS (
                    SELECT 1 FROM attempts
                    WHERE {day_span("datetime(:today,'utc')", "datetime(:today,'+1 day','utc')")}
                  )
                  UNION ALL
                  SELECT date(day,'-1 day'), n + 1 FROM streak WHERE EXISTS (
                    SELECT 1 FROM attempts
                    WHERE {day_span("datetime(streak.day,'-1 day','utc')", "datetime(streak.day,'utc')")}
                  )
                )
                SELECT MAX(n) FROM streak
            """, {"today": today}).fetchone()[0]
        return self._memoized(f"daily_streak:{today}", _query)

    def all_problems_status(self) -> Dict[tuple, str]:
        """{(lang, problem_id): status}——给 recommend 等模块用。"""
        def _query():
            rows = self.conn.execute(
                "SELECT lang, problem_id, status FROM problems_status"
            ).fetchall()
            return {(r[0], r[1]): r[2] for r in rows}
        return self._memoized("all_status", _query)

    def statuses_for(self, lang: str, problem_ids: Iterable[str]) -> Dict[str, str]:
        """利用主键批量读取当前专题或课程，不按每题查询，也不载入旧题库的状态。"""
        ids = list(dict.fromkeys(problem_ids))
        result = {}
        for start in range(0, len(ids), 400):
            batch = ids[start:start + 400]
            marks = ",".join("?" for _ in batch)
            rows = self.conn.execute(
                f"SELECT problem_id, status FROM problems_status WHERE lang=? AND problem_id IN ({marks})",
                [lang, *batch],
            )
            result.update(rows)
        return result

    def solved_with_timestamps(self) -> List[Dict]:
        """返回所有 solved 状态的题目及其最后尝试时间，供间隔复习使用。"""
        rows = self.conn.execute(
            "SELECT lang, problem_id, last_attempt_ts FROM problems_status WHERE status='solved'"
        ).fetchall()
        return [{"lang": r[0], "problem_id": r[1], "last_attempt_ts": r[2]} for r in rows]

    def lang_attempt_counts(self) -> Dict[str, Dict[str, int]]:
        rows = self.conn.execute(
            "SELECT lang, COUNT(*) AS n, SUM(passed) AS p FROM attempts GROUP BY lang"
        ).fetchall()
        return {r[0]: {"attempts": r[1], "passed": r[2] or 0} for r in rows}

    def total_attempts(self) -> int:
        row = self.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()
        return row[0] if row else 0

    def milestone_progress(self, topic_problems: List[Dict],
                           status: Optional[Dict] = None) -> Dict:
        """Calculate progress for a set of problems.

        topic_problems: [{"lang": "python", "problem_id": "01_hello_world"}, ...]
        status: 可传 all_problems_status() 的 {(lang, pid): status} 快照，
                避免逐题回查数据库（推荐/成就/路径页每渲染要算数十个里程碑）。
        Returns: {"total": int, "solved": int, "pct": float}
        """
        total = len(topic_problems)
        if total == 0:
            return {"total": 0, "solved": 0, "pct": 0.0}
        solved = 0
        if status is None:
            status = self.all_problems_status()
        for p in topic_problems:
            if status.get((p["lang"], p["problem_id"])) == "solved":
                solved += 1
        return {"total": total, "solved": solved, "pct": solved / total}

    def update_review_state(self, lang: str, pid: str, passed: bool, difficulty: int = 3) -> None:
        """更新间隔复习状态。通过则间隔加长，失败则重置。

        l1012-02：计算＋UPSERT 纯体抽至 `_upsert_review_state_locked`（与原子包
        共享同一段实现——单源，防两份口径漂移）；本壳只持事务。
        """
        with self.conn:
            self._upsert_review_state_locked(lang, pid, passed, difficulty)


    def get_due_reviews(self, limit: int = 10, *, exclude_wrong: bool = False,
                        lang: Optional[str] = None, offset: int = 0) -> List[Dict]:
        """获取到期题；复习页面可排除已列在错题重做中的题。"""
        from datetime import date
        today = date.today().isoformat()
        wrong_filter = _EXCLUDE_WRONG_REDO if exclude_wrong else ""
        lang_filter = " AND lang = ?" if lang is not None else ""
        params = (today, lang, limit, offset) if lang is not None else (today, limit, offset)
        rows = self.conn.execute(
            "SELECT lang, problem_id, interval_days, review_streak, next_due_date "
            f"FROM review_state WHERE next_due_date <= ? {wrong_filter}{lang_filter} "
            f"AND {_VALID_DUE_DATE} "
            "ORDER BY next_due_date ASC, lang, problem_id LIMIT ? OFFSET ?",
            params,
        ).fetchall()
        return [
            {"lang": r[0], "problem_id": r[1], "interval_days": r[2],
             "review_streak": r[3], "next_due_date": r[4]}
            for r in rows
        ]

    def iter_due_reviews(self, limit: int = -1):
        """按到期时间流式读取，不让已下架的旧题占掉仍可复习的题额。"""
        from datetime import date
        today = date.today().isoformat()
        yield from self.conn.execute(
            "SELECT lang, problem_id, next_due_date FROM review_state WHERE next_due_date <= ? "
            f"AND {_VALID_DUE_DATE} "
            "ORDER BY next_due_date ASC, lang, problem_id LIMIT ?",
            (today, limit),
        )

    def current_due_dates(self, available: Iterable[tuple[str, str]], *,
                          exclude_wrong: bool = False) -> Dict[tuple[str, str], str]:
        """按在用题号查到期日，批量查询兼容旧版 SQLite 的参数数量限制。"""
        from datetime import date
        today = date.today().isoformat()
        wrong_filter = _EXCLUDE_WRONG_REDO if exclude_wrong else ""
        ids = list(dict.fromkeys(available))
        result = []
        for start in range(0, len(ids), 400):
            batch = ids[start:start + 400]
            marks = ",".join("(?, ?)" for _ in batch)
            result.extend(self.conn.execute(
                f"SELECT lang, problem_id, next_due_date FROM review_state "
                f"WHERE (lang, problem_id) IN (VALUES {marks}) AND next_due_date <= ? "
                f"AND {_VALID_DUE_DATE} {wrong_filter}",
                [part for pair in batch for part in pair] + [today],
            ))
        result.sort(key=lambda row: (row[2], row[0], row[1]))
        return {(lang, pid): due for lang, pid, due in result}

    def due_review_ids(self, limit: int = 1000) -> set:
        """到期复习标识集合，兼容只按编号查询的调用方。"""
        return {(lang, pid) for lang, pid, _ in self.iter_due_reviews(limit)}

    def _review_health_batch(self, today, keys):
        # The unrestricted archive query still reads review_state directly.
        scope = ""
        source = "review_state"
        args = [today]
        if keys is not None:
            marks = ",".join("(?, ?)" for _ in keys)
            args.extend(value for pair in keys for value in pair)
            # Drive the join from the course list, even for a large archive.
            scope = f"""
                wanted(lang, problem_id) AS (VALUES {marks}),
                active AS (
                    SELECT r.lang, r.problem_id, r.interval_days, r.review_streak,
                           r.next_due_date, r.last_result
                    FROM wanted w CROSS JOIN review_state r
                    WHERE r.lang=w.lang AND r.problem_id=w.problem_id
                ),
            """
            source = "active"
        return self.conn.execute(f"""
            WITH clock(today) AS (VALUES (?)), {scope}
            due AS (
                SELECT r.lang, r.problem_id,
                    CAST(julianday(today) - julianday(r.next_due_date) AS INTEGER) AS overdue,
                    coalesce(s.status = 'wrong', 0) AS redo,
                    coalesce(r.last_result = 'fail' AND r.review_streak = 0 AND r.next_due_date < today, 0) AS at_risk
                FROM clock CROSS JOIN {source} r LEFT JOIN problems_status s
                    ON r.lang=s.lang AND r.problem_id=s.problem_id
                WHERE r.next_due_date <= today AND {_VALID_DUE_DATE}
            ), pool AS (
                SELECT COUNT(*) AS size, TOTAL(interval_days) AS intervals FROM {source}
            ), counts AS (
                SELECT COUNT(*) AS total,
                    COUNT(*) FILTER (WHERE overdue = 0) AS today_count,
                    COUNT(*) FILTER (WHERE overdue BETWEEN 1 AND 3) AS early,
                    COUNT(*) FILTER (WHERE overdue BETWEEN 4 AND 7) AS mid,
                    COUNT(*) FILTER (WHERE overdue > 7) AS late,
                    COUNT(*) FILTER (WHERE redo) AS wrong_count,
                    COUNT(*) FILTER (WHERE at_risk) AS risk_count
                FROM due
            ), risky AS (
                SELECT lang, problem_id, overdue FROM due WHERE at_risk
                ORDER BY overdue DESC, lang, problem_id LIMIT 10
            )
            SELECT pool.*, counts.*, risky.lang, risky.problem_id, risky.overdue
            FROM pool CROSS JOIN counts LEFT JOIN risky ON 1
            ORDER BY risky.overdue DESC, risky.lang, risky.problem_id
        """, args).fetchall()

    def review_health_stats(self, available: Optional[Iterable[tuple[str, str]]] = None) -> Dict:
        """按本地日期汇总。传入在用题号时按课程匹配，不传时保留完整存档口径。"""
        from datetime import date
        today = date.today().isoformat()
        if available is None:
            batches = (None,)
        else:
            keys = list(dict.fromkeys(available))
            batches = (keys[i:i + 400] for i in range(0, len(keys), 400))
        totals = [0] * 9
        risks = []
        for batch in batches:
            rows = self._review_health_batch(today, batch)
            for i, value in enumerate(rows[0][:9]):
                totals[i] += value
            risks.extend((row[9], row[10], row[11]) for row in rows if row[10] is not None)
        pool, intervals, total, due_today, early, mid, late, wrong, risk_count = totals
        risks.sort(key=lambda r: (-r[2], r[0], r[1]))
        return {
            "total_pool": pool,
            "avg_interval": round(intervals / pool, 1) if pool else 0,
            "total_due": total,
            "due_today": due_today,
            "wrong_due": wrong,
            "buckets": {"1_3": early, "4_7": mid, "7_plus": late},
            "high_risk_count": risk_count,
            "high_risk": [
                {"lang": lang, "problem_id": pid, "overdue_days": days}
                for lang, pid, days in risks[:10]
            ],
        }

    def record_rubric_scores(self, lang: str, pid: str, attempt_id: int,
                             dimensions: List[Dict],
                             prompt_version: str = None, model: str = None) -> None:
        """Store per-dimension rubric scores for an open question attempt.

        dimension_id 由维度名标准化而来（core.rubric_dims），
        自由文本维度名因此可以跨题聚合比较。
        """
        if not dimensions:
            return
        with self.conn:
            self._insert_rubric_scores_locked(lang, pid, attempt_id, dimensions, prompt_version, model)

    def _insert_rubric_scores_locked(self, lang, pid, attempt_id, dimensions, prompt_version, model,
                                     submitted_at=None):
        from core.rubric_dims import canonical_dimension
        rows = []
        for d in dimensions:
            name = str(d.get("name", ""))
            dim_id, _canon = canonical_dimension(name)
            rows.append((lang, pid, attempt_id, name, d.get("score", 0),
                         d.get("comment", ""), prompt_version, model, dim_id, submitted_at))
        self.conn.executemany(
            "INSERT INTO rubric_scores "
            "(lang, problem_id, attempt_id, dimension, score, comment, "
            " prompt_version, model, dimension_id, ts) "
            "VALUES (?,?,?,?,?,?,?,?,?,coalesce(?,CURRENT_TIMESTAMP))",
            rows,
        )

    def rubric_history(self, lang: str, pid: str, limit: int = 10) -> List[Dict]:
        """Get rubric score history for a problem, grouped by attempt."""
        if limit <= 0:
            return []
        # 先按作答选择最近的组，再读全组维度。无法关联的评分各自保留，不能拼成一次作答。
        rows = self.conn.execute(
            """
            WITH scores AS (
                SELECT id, attempt_id, dimension, score, comment, ts, dimension_id,
                       COALESCE(attempt_id, -id) AS group_id, record_utc(ts) AS clock
                FROM rubric_scores WHERE lang=? AND problem_id=?
            ), latest AS (
                SELECT group_id FROM (
                    SELECT group_id, clock, id, ROW_NUMBER() OVER (
                        PARTITION BY group_id ORDER BY clock DESC, id DESC
                    ) AS position FROM scores
                ) WHERE position=1 ORDER BY clock DESC, id DESC LIMIT ?
            )
            SELECT attempt_id, dimension, score, comment, ts, dimension_id, group_id
            FROM scores WHERE group_id IN (SELECT group_id FROM latest) ORDER BY clock DESC, id DESC
            """,
            (lang, pid, limit),
        ).fetchall()
        by_attempt = {}
        for r in rows:
            group = by_attempt.setdefault(r[6], {"attempt_id": r[0], "dimensions": []})
            group["dimensions"].append(
                {"dimension": r[1], "score": r[2], "comment": r[3], "ts": r[4],
                 "dimension_id": r[5]}
            )
        return list(by_attempt.values())

    def _dimension_stats(self, days: Optional[int] = None):
        """先按存档名称汇总，再用各组总分和条数合并同一展示名。"""
        from core.rubric_dims import score_label
        window = _local_time_window(days) if days is not None else "1"
        rows = self.conn.execute(
            "SELECT dimension_id, dimension, TOTAL(score), COUNT(*) FROM rubric_scores "
            f"WHERE {window} AND typeof(score) IN ('integer','real') AND score BETWEEN 0 AND 100 "
            "GROUP BY dimension_id, dimension"
        )
        totals = {}
        for code, name, points, count in rows:
            label = score_label(code, name)
            if label:
                previous, size = totals.get(label, (0.0, 0))
                totals[label] = (previous + points, size + count)
        return [(label, total / n, n) for label, (total, n) in totals.items()]

    def dimension_averages(self) -> Dict[str, float]:
        """各维度按有效评分明细计算的总平均分。"""
        return {label: round(avg, 1) for label, avg, _ in self._dimension_stats()}

    def dimension_trends(self, days: int = 30) -> List[Dict]:
        """最近 N 天各能力维度平均分及有效评分条数。"""
        rows = sorted(self._dimension_stats(days), key=lambda row: (row[1], row[0]))
        return [{"label": label, "avg": avg, "count": count} for label, avg, count in rows]

    def emit_event(self, event_type: str, lang: str = None, topic_id: str = None,
                   problem_id: str = None, path_id: str = None,
                   milestone_id: str = None, payload: Dict = None,
                   dedup_code_hash: str = None, *, submitted_at=None, once_per_path: bool = False) -> int:
        """Record a learning event.
        l1006-03/l1004-07③：dedup_code_hash 非空时，当日同 (event_type, lang, problem_id,
        payload.code_hash) 已存在则跳过不写（报表 1:N→1:1；返回 -1）；attempts/SRS 不动。
        路径首次访问、里程碑首次完成使用原有 meta 标记，标记与事件一并提交。"""
        import json
        local_date = submission_day(submitted_at).isoformat()
        marker = None
        if once_per_path:
            if not path_id or dedup_code_hash is not None:
                raise ValueError("路径事件必须指定路径，不能同时按作答内容去重。")
            if event_type == "path_started" and milestone_id is None:
                marker = f"path_started:{path_id}"
            elif event_type == "path_milestone_completed" and milestone_id:
                marker = f"milestone_done:{path_id}:{milestone_id}"
            else:
                raise ValueError("请核对路径事件类型与里程碑。")
        if dedup_code_hash is not None:
            payload = dict(payload or {})
            if payload.setdefault("code_hash", dedup_code_hash) != dedup_code_hash:
                raise ValueError("事件中的作答标识与去重标识不一致。")
        payload_json = json.dumps(payload, ensure_ascii=False) if payload else None
        with self.conn:
            if marker is not None:
                claimed = self.conn.execute(
                    "INSERT INTO meta(key,value,updated_ts) VALUES (?,'1',record_stamp(NULL)) "
                    "ON CONFLICT(key) DO UPDATE SET value='1', updated_ts=record_stamp(meta.updated_ts) "
                    "WHERE meta.value=''", (marker,))
                if claimed.rowcount != 1:
                    return -1
            if dedup_code_hash is not None:
                if not self.conn.in_transaction:
                    self.conn.execute("BEGIN IMMEDIATE")
                rows = self.conn.execute(
                    "SELECT payload_json FROM learning_events "
                    "WHERE event_type=? AND lang IS ? AND problem_id IS ? AND local_date=?",
                    (event_type, lang, problem_id, local_date))
                for (pj,) in rows:
                    try:
                        previous = json.loads(pj or "{}")
                    except (TypeError, ValueError, RecursionError):
                        continue
                    if isinstance(previous, dict) and previous.get("code_hash") == dedup_code_hash:
                        return -1
            cur = self.conn.execute(
                "INSERT INTO learning_events "
                "(event_type, lang, topic_id, problem_id, path_id, milestone_id, payload_json, local_date, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,coalesce(?,CURRENT_TIMESTAMP))",
                (event_type, lang, topic_id, problem_id, path_id, milestone_id, payload_json, local_date, submitted_at),
            )
            if cur.rowcount != 1:
                raise sqlite3.IntegrityError("未写入学习事件。")
            return cur.lastrowid

    def events_by_date(self, days: int = 90) -> List[Dict]:
        """Get event counts grouped by local_date for heatmap."""
        window, params = _event_window(days)
        rows = self.conn.execute(
            "SELECT local_date, event_type, COUNT(*) "
            f"FROM learning_events WHERE {window} "
            "GROUP BY local_date, event_type ORDER BY local_date",
            params,
        ).fetchall()
        result: Dict[str, Dict] = {}
        for date_str, etype, count in rows:
            result.setdefault(date_str, {}).setdefault(etype, 0)
            result[date_str][etype] += count
        return [{"date": k, **v} for k, v in sorted(result.items())]

    def event_count(self, event_type: str = None) -> int:
        """Count events, optionally filtered by type."""
        if event_type:
            row = self.conn.execute(
                "SELECT COUNT(*) FROM learning_events WHERE event_type=?", (event_type,)
            ).fetchone()
        else:
            row = self.conn.execute("SELECT COUNT(*) FROM learning_events").fetchone()
        return row[0] if row else 0

    def events_by_type(self, event_types: Iterable[str], *, days: Optional[int] = None,
                       lang: Optional[str] = None, problem_id: Optional[str] = None,
                       limit: int = 2000) -> List[Dict]:
        """Read structured learning_events filtered by event_type and optional window."""
        return list(self.iter_events_by_type(
            event_types, days=days, lang=lang, problem_id=problem_id,
            limit=max(1, min(int(limit), 10000)),
        ))

    def iter_events_by_type(self, event_types: Iterable[str], *, days: Optional[int] = None,
                            lang: Optional[str] = None, problem_id: Optional[str] = None,
                            limit: Optional[int] = None) -> Iterable[Dict]:
        """Stream internal aggregates independently of the paged event list."""
        import json as _json
        types = list(dict.fromkeys(event_types))
        if not types:
            return
        marks = ",".join("?" for _ in types)
        clauses = [f"event_type IN ({marks})"]
        params: list = list(types)
        if days is not None:
            window, w_params = _event_window(days)
            clauses.append(window)
            params.extend(w_params)
        if lang is not None:
            clauses.append("lang=?")
            params.append(lang)
        if problem_id is not None:
            clauses.append("problem_id=?")
            params.append(problem_id)
        suffix = ""
        if limit is not None:
            suffix = " LIMIT ?"
            params.append(max(1, min(int(limit), 10000)))
        rows = self.conn.execute(
            "SELECT id, event_type, lang, topic_id, problem_id, path_id, milestone_id, "
            "payload_json, created_at, local_date FROM learning_events "
            "WHERE " + " AND ".join(clauses) + " ORDER BY record_utc(created_at) DESC, id DESC" + suffix,
            params,
        )
        for r in rows:
            payload = {}
            if r[7]:
                try:
                    parsed = _json.loads(r[7])
                    if isinstance(parsed, dict):
                        payload = parsed
                except (TypeError, ValueError, RecursionError):
                    payload = {}
            yield {
                "id": r[0], "event_type": r[1], "lang": r[2], "topic_id": r[3],
                "problem_id": r[4], "path_id": r[5], "milestone_id": r[6],
                "payload": payload, "created_at": r[8], "local_date": r[9],
            }

    def recommendation_funnel(self, days: int = None) -> Dict:
        """Get recommendation funnel counts (shown/clicked/completed).

        Args:
            days: limit to recent N days, or None for all time.
        """
        time_filter = ""
        params: tuple = ()
        if days is not None:
            window, params = _event_window(days)
            time_filter = "AND " + window
        rows = self.conn.execute(
            f"SELECT event_type, COUNT(*) FROM learning_events "
            f"WHERE event_type IN ('recommendation_shown','recommendation_clicked','recommendation_completed') "
            f"{time_filter} GROUP BY event_type", params
        ).fetchall()
        counts = {r[0]: r[1] for r in rows}
        return {
            "shown": counts.get("recommendation_shown", 0),
            "clicked": counts.get("recommendation_clicked", 0),
            "completed": counts.get("recommendation_completed", 0),
        }

    def recommendation_funnel_by_reason(self, days: int = None) -> Dict[str, Dict]:
        """Get recommendation funnel broken down by reason_code."""
        time_filter = ""
        params: tuple = ()
        if days is not None:
            window, params = _event_window(days)
            time_filter = "AND " + window
        rows = self.conn.execute(
            f"SELECT CASE WHEN json_valid(payload_json) THEN json_extract(payload_json, '$.reason_code') END AS rc, "
            f"event_type, COUNT(*) FROM learning_events "
            f"WHERE event_type IN ('recommendation_shown','recommendation_clicked','recommendation_completed') "
            f"AND payload_json IS NOT NULL {time_filter} "
            f"GROUP BY rc, event_type", params
        ).fetchall()
        result: Dict[str, Dict] = {}
        for rc, etype, cnt in rows:
            if not isinstance(rc, str) or not rc:
                continue
            result.setdefault(rc, {"shown": 0, "clicked": 0, "completed": 0})
            if etype == "recommendation_shown":
                result[rc]["shown"] = cnt
            elif etype == "recommendation_clicked":
                result[rc]["clicked"] = cnt
            elif etype == "recommendation_completed":
                result[rc]["completed"] = cnt
        return result

    def get_due_reviews_total(self, *, exclude_wrong: bool = False) -> int:
        """与 get_due_reviews 同口径的全量计数，不受列表上限影响。"""
        from datetime import date
        today = date.today().isoformat()
        wrong_filter = _EXCLUDE_WRONG_REDO if exclude_wrong else ""
        row = self.conn.execute(
            f"SELECT COUNT(*) FROM review_state WHERE next_due_date <= ? AND {_VALID_DUE_DATE} {wrong_filter}",
            (today,),
        ).fetchone()
        return row[0] if row else 0

    def checkpoint_wal(self, mode: str = "TRUNCATE") -> int:
        """把 WAL 里未合并的数据落盘并截断 WAL 文件。

        WAL 默认会在 1000 页时自动 checkpoint，单机场景足够；本方法供
        备份/清理等维护脚本在需要「此刻完整落盘」时显式调用。
        返回 busy 值（0 = 完全 checkpoint）。
        """
        try:
            row = self.conn.execute(f"PRAGMA wal_checkpoint({mode})").fetchone()
            return row[0] if row else 0
        except sqlite3.OperationalError:
            return 0


    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass
