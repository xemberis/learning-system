import re
import sqlite3
import threading
import time
from typing import Optional

from core.runners.base import BaseRunner, RunResult


# setup_sql 只允许这几种语句（防 ATTACH / PRAGMA 文件读盘等）
_SETUP_ALLOWED_RE = re.compile(
    r"^\s*(CREATE\s+TABLE|INSERT\s+INTO|CREATE\s+INDEX|CREATE\s+VIEW)\b",
    re.IGNORECASE,
)


# 同一份词法规则用于语句计数和排序检查。只在引号、标识符及注释之外
# 解释分号与括号，保留空白供首词和 setup_sql 的白名单检查使用。
_SQL_TOKEN = re.compile(
    r"""--[^\n]*|/\*[\s\S]*?(?:\*/|\Z)"""
    r"""|'(?:''|[^'])*(?:'|\Z)|"(?:""|[^"])*(?:"|\Z)"""
    r"""|\x60(?:\x60\x60|[^\x60])*(?:\x60|\Z)|\[[^\]]*(?:\]|\Z)"""
    r"""|[\w$]+|\s+|."""
)


def _sql_tokens(sql: str):
    for match in _SQL_TOKEN.finditer(sql):
        token = match.group()
        # SELECT/*...*/1 中注释相当于一个空格，不能把两侧的词黏起来。
        yield " " if token.startswith(("--", "/*")) else token


def _split_sql_statements(sql: str) -> list:
    """按分号切分，忽略字符串、引用标识符和注释内的分号。"""
    out, buf = [], []
    for token in _sql_tokens(sql):
        if token == ";":
            out.append("".join(buf))
            buf = []
        else:
            buf.append(token)
    out.append("".join(buf))
    return [s.strip() for s in out if s.strip()]


def has_outer_order_by(sql: str) -> bool:
    """已由 SQLite 解析成功的查询是否对最终结果排序？排除窗口、CTE 和子查询。"""
    depth = 0
    after_order = False
    for token in _sql_tokens(sql):
        if token.isspace():
            continue
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
        if depth == 0 and after_order and token.upper() == "BY":
            return True
        after_order = depth == 0 and token.upper() == "ORDER"
    return False


def _validate_setup_sql(setup_sql: str) -> Optional[str]:
    """检查 setup_sql 只含白名单语句。返回错误描述（None = 通过）。"""
    for s in _split_sql_statements(setup_sql):
        if not _SETUP_ALLOWED_RE.match(s):
            return f"setup_sql 含不允许的语句：{s[:50]}..."
    return None


_QUERY_FIRST_WORD_RE = re.compile(r"^\s*(SELECT|WITH|EXPLAIN)\b", re.IGNORECASE)

_AUTHORIZER_DENY_MSG = (
    "本练习只允许查询（SELECT），不允许修改数据库结构或数据、"
    "访问本机文件或执行管理命令。请检查你的 SQL 是否为 SELECT 查询。"
)

# SQLite 英文报错 → 中文提示（LLM 离线时的兜底，SQL/C++ 此前只有英文原文）
# 词表已收进 core/runners/error_feedback（四语言共用一张表、统一大小写不敏感）；
# 本处保留 _SQL_FRIENDLY_HINTS 这个名字与同型文案，供既有引用面读取。
from core.runners.error_feedback import HINTS, friendly_hint, timeout_message

_SQL_FRIENDLY_HINTS = tuple(
    (pattern, tmpl) for pattern, tmpl, langs in HINTS
    if langs is None or "sql" in langs
)


def _friendly_sql_error(msg: str) -> str:
    return friendly_hint("sql", msg)


class SQLRunner(BaseRunner):
    timeout_sec = 2
    _MAX_ROWS = 10_000  # 结果集行数上限（防递归 CTE/笛卡尔积打爆内存与 UI）

    def run(self, code: str, stdin: str = "", expected: Optional[dict] = None) -> RunResult:
        blocked = self.check_security()
        if blocked:
            return blocked
        t0 = time.time()

        statements = _split_sql_statements(code or "")
        if not statements:
            return RunResult(
                ok=False, stdout="", stderr="请输入 SQL 查询再提交。",
                timed_out=False, exit_code=None, error_kind="runtime",
                elapsed_ms=int((time.time() - t0) * 1000),
            )

        # 检测多语句（识别字符串字面量/注释内的分号，避免误判）
        if len(statements) > 1:
            return RunResult(
                ok=False, stdout="", stderr="本练习只支持一条 SQL 语句，请去掉多余的分号。",
                timed_out=False, exit_code=None, error_kind="runtime",
                elapsed_ms=int((time.time() - t0) * 1000),
            )

        # 首词预检：明显非查询语句提前拒绝，给更友好的错误
        if not _QUERY_FIRST_WORD_RE.match(statements[0]):
            return RunResult(
                ok=False, stdout="", stderr=_AUTHORIZER_DENY_MSG,
                timed_out=False, exit_code=None, error_kind="runtime",
                elapsed_ms=int((time.time() - t0) * 1000),
            )

        # 验证 setup_sql 白名单
        if expected and expected.get("setup_sql"):
            err = _validate_setup_sql(expected["setup_sql"])
            if err:
                return RunResult(
                    ok=False, stdout="", stderr=err,
                    timed_out=False, exit_code=None, error_kind="sandbox",
                    elapsed_ms=int((time.time() - t0) * 1000),
                )

        conn = sqlite3.connect(":memory:")
        try:
            # SQLite authorizer：学生 SQL 只允许 SELECT/读操作
            def _authorizer(action, arg1, arg2, db_name, trigger):
                _ALLOWED = {
                    sqlite3.SQLITE_SELECT,
                    sqlite3.SQLITE_READ,
                    sqlite3.SQLITE_FUNCTION,
                    # 递归 CTE 的递归表引用（只读），缺它会误拒
                    # WITH RECURSIVE 类的合法查询（content/sql/07_cte/04_recursive_cte）
                    getattr(sqlite3, "SQLITE_RECURSIVE", 33),
                }
                if action in _ALLOWED:
                    return sqlite3.SQLITE_OK
                return sqlite3.SQLITE_DENY

            def _interrupt():
                # 竞态防护：close() 后 interrupt 会抛 "closed database"，吞掉即可
                try:
                    conn.interrupt()
                except Exception:
                    pass

            timer = threading.Timer(self.timeout_sec, _interrupt)
            timer.daemon = True
            timer.start()
            try:
                cur = conn.cursor()
                if expected and expected.get("setup_sql"):
                    cur.executescript(expected["setup_sql"])
                # setup 完成后启用 authorizer，限制学生 SQL 只能 SELECT
                conn.set_authorizer(_authorizer)
                cur.execute(code)
                rows = []
                headers = []
                truncated = False
                if cur.description:
                    headers = [d[0] for d in cur.description]
                    # 结果集上限：递归 CTE / 笛卡尔积可在 2 秒超时内产出百万行，
                    # fetchall 会把内存与回传 UI 一起打爆
                    rows = [list(r) for r in cur.fetchmany(self._MAX_ROWS + 1)]
                    if len(rows) > self._MAX_ROWS:
                        rows = rows[:self._MAX_ROWS]
                        truncated = True
                stdout = _render_table(headers, rows) if headers else "(查询执行成功，无返回行)"
                if truncated:
                    stdout += f"\n[... 结果集过大，仅显示前 {self._MAX_ROWS} 行]"
                from core.runners.python_runner import _truncate as _tr, MAX_STDOUT_BYTES
                stdout = _tr(stdout.encode("utf-8", errors="replace"), MAX_STDOUT_BYTES).decode("utf-8", errors="replace")
                res = RunResult(
                    ok=True,
                    stdout=stdout,
                    stderr="",
                    timed_out=False,
                    exit_code=None,
                    error_kind=None,
                    rows=rows,
                    elapsed_ms=int((time.time() - t0) * 1000),
                )
                # SQL-only metadata. Text clipping does not imply missing result rows.
                res._headers = headers
                res._rows_truncated = truncated
                return res
            finally:
                timer.cancel()
        except sqlite3.OperationalError as e:
            msg = str(e)
            if "interrupt" in msg.lower():
                return RunResult(
                    ok=False, stdout="", stderr=timeout_message("SQL 执行", self.timeout_sec, "已中断"),
                    timed_out=True, exit_code=None, error_kind="timeout",
                    elapsed_ms=int((time.time() - t0) * 1000),
                )
            if "not authorized" in msg.lower():
                return RunResult(
                    ok=False, stdout="", stderr=_AUTHORIZER_DENY_MSG,
                    timed_out=False, exit_code=None, error_kind="runtime",
                    elapsed_ms=int((time.time() - t0) * 1000),
                )
            return RunResult(
                ok=False, stdout="", stderr=_friendly_sql_error(msg),
                timed_out=False, exit_code=None, error_kind="runtime",
                elapsed_ms=int((time.time() - t0) * 1000),
            )
        except sqlite3.Error as e:
            return RunResult(
                ok=False, stdout="", stderr=_friendly_sql_error(str(e)),
                timed_out=False, exit_code=None, error_kind="runtime",
                elapsed_ms=int((time.time() - t0) * 1000),
            )
        finally:
            conn.close()


def _render_table(headers, rows) -> str:
    if not headers:
        return ""
    widths = [len(str(h)) for h in headers]
    for r in rows:
        for i, c in enumerate(r):
            widths[i] = max(widths[i], len(str(c)))
    def fmt_row(cells):
        return "| " + " | ".join(str(c).ljust(widths[i]) for i, c in enumerate(cells)) + " |"
    sep = "|" + "|".join("-" * (w + 2) for w in widths) + "|"
    lines = [fmt_row(headers), sep]
    for r in rows:
        lines.append(fmt_row(r))
    return "\n".join(lines)
