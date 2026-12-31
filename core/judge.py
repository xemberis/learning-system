import logging
import sqlite3
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any, Optional
from uuid import uuid4

from core.ai_review import review, grade_open_answer, is_degraded_feedback, local_feedback
from core.config import ai_disabled
from core.progress import DuplicateAttempt, ProgressDAO, submission_day
from core.runners import error_feedback
from core.runners.python_runner import PythonRunner
from core.runners.r_runner import RRunner
from core.runners.sql_runner import SQLRunner
from core.sql_equivalence import compare_sql_rows
from core.agent_equivalence import equivalent_agent_output
from core.r_equivalence import r_outputs_equivalent
from core.output_equivalence import equivalent_tip
import hashlib
import re

# 同一课程、同一道题在窗口内连续提交相同内容时，重放上次判定，不重复计分。
SUBMISSION_IDEMPOTENCY_WINDOW_MIN = 10



logger = logging.getLogger(__name__)


_RUNNERS = {
    "python": PythonRunner(),
    "sql": SQLRunner(),
    "r": RRunner(),
    "agent_dev": PythonRunner(),
}


@dataclass(frozen=True)
class PendingSave:
    lang: str
    pid: str
    code: str
    difficulty: int
    grade: Optional[dict] = None
    submitted_at: Optional[str] = None
    recovery_id: Optional[str] = None
    practice_passed_at: Optional[str] = None


@dataclass
class JudgeResult:
    passed: bool
    run_result: Any
    ai_feedback: str
    expected_display: str
    actual_display: str
    diff_hint: str = ""
    retryable: bool = False  # 未评判也未计分，允许原样重试。
    pending_save: Optional[PendingSave] = None  # 评判已完成，只需补存，不重复运行代码。
    replayed: bool = False
    test_count: int = 0
    passed_count: int = 0
    retry_notice: str = ""
    history_only: bool = False
    attempt_id: Optional[int] = None
    open_grade: Optional[dict] = None  # 本次结构化评分。历史重放不能从共享缓存补分。
    self_check_grade: Optional[dict] = None


def _to_problem_dict(problem) -> dict:
    if isinstance(problem, dict):
        return problem
    if hasattr(problem, "to_dict"):
        return problem.to_dict()
    return {
        k: getattr(problem, k, None)
        for k in (
            "id", "title", "statement", "expected_output",
            "expected_rows", "setup_sql", "tests", "starter_code",
            "difficulty", "topic", "hints",
            "judge_mode", "rubric", "reference_answer", "output_spacing",
            "sql_order", "sql_tie_columns", "sql_decimal_columns", "sql_text_columns",
        )
    }


def _format_rows(rows) -> str:
    if not rows:
        return "(空)"
    return "\n".join(" | ".join(str(c) for c in row) for row in rows)


def _normalize(s: str, lang: str = "") -> str:
    """输出归一化契约（q914-33 同类显式化；现状描述，零行为改动）。

    - 仅做：``\\r\\n → \\n``、去掉尾部换行；None → ``""``；
    - **反直觉点：不做空白去除/折叠**——中间空格、行首缩进原样保留
      （实证见 tests/test_judge_pure.py「_normalize 不做去除」用例）；
    - 仅 ``lang == "r"`` 时额外处理：去除 R ``print()`` 的 ``[1]`` 行前缀、
      行内空白折叠为单空格并去首尾（兼容 ``cat()`` 输出）。
    """
    if s is None:
        return ""
    s = s.replace("\r\n", "\n").rstrip("\n")
    # R 的 print() 会产生 [1] 前缀与列对齐空格，归一化以兼容 cat() 和 print()
    if lang == "r":
        import re
        lines = []
        for line in s.split("\n"):
            line = re.sub(r"^\s*\[\d+\]\s*", "", line)
            line = re.sub(r"\s+", " ", line).strip()
            lines.append(line)
        return "\n".join(lines).rstrip("\n")
    return s


def _cell_eq(a, b) -> bool:
    """宽松单元格比较：数值 1 与 1.0 视为相等；None 只与 None 相等；其余按字符串。

    反直觉点（实测校正 916-02）：bool 分支按真值比较——True 与 1 相等
    （bool(1)==bool(True)）；字符串路径**严格相等、含空白差异**——"1 " 与 "1"
    不等，交给上游 _normalize 的责任（而 _normalize 本身不做空白去除）。
    """
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return float(a) == float(b)
    if a is None or b is None:
        return a is None and b is None
    return str(a) == str(b)


def _rows_equal(actual_rows, expected_rows) -> bool:
    if len(actual_rows) != len(expected_rows):
        return False
    return all(len(a) == len(e) and all(_cell_eq(x, y) for x, y in zip(a, e))
               for a, e in zip(actual_rows, expected_rows))


def _first_diff_cell(actual_rows, expected_rows):
    """返回 (行号, 列号, 实际值, 期望值)——行数/列数不同时用 None 表示缺失。"""
    for i in range(max(len(actual_rows), len(expected_rows))):
        a = actual_rows[i] if i < len(actual_rows) else None
        e = expected_rows[i] if i < len(expected_rows) else None
        width = max(len(a) if a is not None else 0, len(e) if e is not None else 0)
        for j in range(width):
            av = a[j] if a is not None and j < len(a) else None
            ev = e[j] if e is not None and j < len(e) else None
            if not _cell_eq(av, ev):
                return i + 1, j + 1, av, ev
    return None


def _error_summary(stderr: str) -> str:
    """从 stderr 提取最有信息量的一行作为 diff 提示。

    Python 的 traceback 第一行恒为 "Traceback (most recent call last):"，
    真正错误在最后一行；g++ 的编译错误含 "error:" 关键字。逐个过滤。

    反直觉点（q914-33 显式化）：**空 stderr（或全空行）返回字面量「运行失败」**，
    不是空串——进程失败但无 stderr 时 diff 提示仍非空；命中含 "error:" 的行
    优先返回（截 120 字符），否则取过滤 Traceback/File 行后的最后一行（截 120）。
    """
    if not stderr:
        return "运行失败"
    lines = [l.strip() for l in stderr.splitlines() if l.strip()]
    if not lines:
        return "运行失败"
    # l1007-21（l1007-03 遗留 2）：stderr 首行可能是空行后的进度噪声（加载条/版本横幅），
    # 异常类型行（*Error* 形态）才是摘要应取的——优先取首个 *Error* 行，无则回退既有逻辑。
    for l in lines:
        if re.search(r"\b\w+(Error|Exception)\b", l) and not l.startswith("Traceback"):
            return l[:120]
    for l in lines:
        if "error:" in l.lower() and not l.lower().startswith("traceback"):
            return l[:120]
    meaningful = [l for l in lines
                  if not (l.startswith("Traceback") or l.startswith(("File ", "  File ", "    ")))]
    if meaningful:
        return meaningful[-1][:120]
    return lines[-1][:120]


def _row_feedback(lang: str, run_result, detail: Optional[str] = None) -> str:
    """执行器错误 → 学生可读的**行级**反馈：「第 N 行：<要点>——<中文提示>」。

    只做映射，**不改判题**：不读也不写 `ok`/`passed`/`exit_code`/`error_kind`。
    原始诊断仍由 `run_result.stderr` 逐字呈现（UI 的「错误信息」块），这里只补两件事：
      · 行号折算——Python 的 traceback 行号含 runner 注入的引导段，直接报给学生
        会指着编辑器里不存在的行（`core/runners/error_feedback` 统一折算）；
      · 四语言共用一张提示表——同一类错误不再一个有中文兜底、一个只有英文原文。
    提示与要点重复时只留一份（SQL 侧 runner 已把提示写进 stderr）。
    """
    stderr = getattr(run_result, "stderr", "") or ""
    base = detail if detail is not None else _error_summary(stderr)
    where = error_feedback.where_phrase(lang, stderr)
    hint = error_feedback.hint_only(lang, stderr)
    out = f"{where}{base}" if where else base
    if hint and hint not in out:
        out = f"{out}——{hint}"
    return out


def _check_recommendation_completed(d: ProgressDAO, lang: str, pid: str, submitted_at=None) -> None:
    """If this problem was previously recommended, emit recommendation_completed with full attribution."""
    try:
        row = d.conn.execute(
            "SELECT payload_json FROM learning_events "
            "WHERE event_type='recommendation_shown' AND lang=? AND problem_id=? "
            "AND (? IS NULL OR record_utc(created_at) <= record_utc(?)) "
            "ORDER BY record_utc(created_at) DESC, rowid DESC LIMIT 1",
            (lang, pid, submitted_at, submitted_at)
        ).fetchone()
        if row:
            import json
            # ③（l1006-03/l1004-07 D3 面）：当日同题已有 completed 则跳过——1 shown : 1 completed
            already = d.conn.execute(
                "SELECT COUNT(*) FROM learning_events WHERE event_type='recommendation_completed' "
                "AND lang=? AND problem_id=? AND local_date=?",
                (lang, pid, submission_day(submitted_at).isoformat())).fetchone()[0]
            if already:
                return
            payload = json.loads(row[0]) if row[0] else {}
            d.emit_event("recommendation_completed", lang=lang, problem_id=pid, submitted_at=submitted_at,
                         payload={
                             "recommendation_id": payload.get("recommendation_id", ""),
                             "reason_code": payload.get("reason_code", ""),
                             "surface": payload.get("surface", ""),
                             "rank": payload.get("rank", 0),
                         })
    except Exception:
        # keep the control-flow semantics (best-effort telemetry) but make
        # the failure visible instead of silently swallowing it
        logger.warning("judge telemetry post failed", exc_info=True)


def _replayed_result(passed: bool, feedback: str, attempt_id: Optional[int] = None, *,
                     history_only: bool = False) -> JudgeResult:
    hint = (f"重复提交未重复计分（与本题 {SUBMISSION_IDEMPOTENCY_WINDOW_MIN} 分钟内的上次提交相同）"
            if attempt_id is None else "这次判定已保存，未重复计分。")
    return JudgeResult(
        passed=passed, run_result=None, replayed=True,
        ai_feedback=feedback or "与刚才的提交相同（未重复计分）",
        expected_display="", actual_display="", attempt_id=attempt_id, diff_hint=hint, history_only=history_only,
    )


def _record_attempt(lang: str, pid: str, code: str, passed: bool,
                    feedback: str, dao: Optional[ProgressDAO],
                    difficulty: int = 3, llm_degraded: bool = False,
                    *, grade: Optional[dict] = None, dedup_minutes: int = 0,
                    submitted_at=None) -> tuple[bool, bool]:
    saved, history_only, _attempt_id = _record_attempt_with_id(
        lang, pid, code, passed, feedback, dao, difficulty, llm_degraded,
        grade=grade, dedup_minutes=dedup_minutes, submitted_at=submitted_at,
    )
    return saved, history_only


def _record_attempt_with_id(lang: str, pid: str, code: str, passed: bool,
                            feedback: str, dao: Optional[ProgressDAO],
                            difficulty: int = 3, llm_degraded: bool = False,
                            *, grade: Optional[dict] = None, dedup_minutes: int = 0,
                            submitted_at=None, recovery_id=None,
                            practice_passed_at=None) -> tuple[bool, bool, Optional[int]]:
    """保存判题、题目进度、复习排期与评分维度。统计事件失败不能误报为进度丢失。"""
    if not pid or pid.startswith("AI_VARIANT::"):
        return True, False, None
    own_dao = dao is None
    d = dao or ProgressDAO()
    try:
        attempt_id, history_only = d.record_judgement(
            lang, pid, code, passed, feedback, update_review=True, difficulty=difficulty,
            rubric=grade, dedup_minutes=dedup_minutes, submitted_at=submitted_at, recovery_id=recovery_id,
            practice_passed_at=practice_passed_at,
        )
    except DuplicateAttempt:
        if own_dao:
            d.close()
        raise
    except Exception:
        if own_dao:
            d.close()
        logger.warning("record_judgement failed", exc_info=True)
        return False, False, None
    try:
        if grade is not None:
            score = grade.get("score")
            dims = grade.get("dimensions") or []
            uncertain_dims = sum(1 for item in dims if isinstance(item, dict) and item.get("status") == "uncertain")
            # An uncertain dimension may have no usable numeric score.
            reported = grade.get("uncertain_dimensions")
            if type(reported) is int:
                uncertain_dims = max(uncertain_dims, reported)
            evidence_dims = sum(1 for item in dims if isinstance(item, dict) and str(item.get("evidence") or "").strip())
            payload = {
                "passed": passed,
                "degraded": score is None or not dims,
                "attempt_id": attempt_id,
                "needs_review": bool(grade.get("needs_review")),
                "must_pass_failed": bool(grade.get("must_pass_failed")),
                "uncertain_dimensions": uncertain_dims,
                "evidence_grounded_dims": evidence_dims,
            }
            if grade.get("prompt_version"):
                payload["prompt_version"] = grade["prompt_version"]
            if score is not None:
                payload["score"] = score
            d.emit_event("ai_open_scored", lang=lang, problem_id=pid, payload=payload, submitted_at=submitted_at)
            return True, history_only, attempt_id
        code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()[:16]
        d.emit_event("attempt_submitted", lang=lang, problem_id=pid,
                     payload={"passed": passed, "attempt_id": attempt_id, "code_hash": code_hash,
                              "llm_degraded": llm_degraded},
                     dedup_code_hash=code_hash, submitted_at=submitted_at)
        event_type = "problem_passed" if passed else "problem_failed"
        d.emit_event(event_type, lang=lang, problem_id=pid,
                     payload={"attempt_id": attempt_id, "code_hash": code_hash},
                     dedup_code_hash=code_hash, submitted_at=submitted_at)
        if passed:
            _check_recommendation_completed(d, lang, pid, submitted_at)
    except Exception:
        logger.warning("judge telemetry failed after progress was saved", exc_info=True)
    finally:
        if own_dao:
            d.close()
    return True, history_only, attempt_id


def save_judgement(result: JudgeResult, dao: Optional[ProgressDAO]) -> JudgeResult:
    """只重试保存原判定，不再运行提交的代码或请求 AI。"""
    pending = result.pending_save
    if pending is None:
        return result
    try:
        saved, result.history_only, attempt_id = _record_attempt_with_id(
            pending.lang, pending.pid, pending.code, result.passed, result.ai_feedback, dao,
            pending.difficulty, llm_degraded=is_degraded_feedback(result.ai_feedback),
            grade=pending.grade, dedup_minutes=SUBMISSION_IDEMPOTENCY_WINDOW_MIN if dao is not None else 0,
            submitted_at=pending.submitted_at, recovery_id=pending.recovery_id,
            practice_passed_at=pending.practice_passed_at,
        )
    except DuplicateAttempt as replay:
        return _replayed_result(replay.passed, replay.feedback, replay.attempt_id, history_only=replay.history_only)
    if saved:
        result.pending_save = None
        result.attempt_id = attempt_id
    elif pending.recovery_id is None:
        result.pending_save = replace(pending, recovery_id=uuid4().hex)
    return result


def _run_test_cases(runner, lang: str, code: str, pdict: dict) -> tuple:
    """兼容现有三元组调用方，判题页另外展示本次实际执行的测试组。"""
    return _evaluate_cases(runner, lang, code, pdict)[:3]


def _expected_output(case: dict, problem: dict) -> str:
    value = case.get("expected_output")
    if value is None:
        value = problem.get("expected_output")
    return "" if value is None else str(value)


def case_stdin(case: dict) -> str:
    """Use the same input when showing, running, and grading a test case."""
    value = case.get("stdin")
    return "" if value is None else str(value)


LOCAL_TIP_PREFIX = "本机提示："


def _spacing_key(text: str, mode: str) -> str:
    """只处理题目允许的横向间距。保留换行、字段边界和所有非空格字符。"""
    if mode == "after_comma":
        return re.sub(r", *", ",", text.strip(" "))
    if mode == "fields":
        return "\n".join(re.sub(r"[ \t]+", " ", line.strip(" \t")) for line in text.split("\n"))
    return text


def _output_difference(expected: str, actual: str, mode: str) -> tuple[bool, str, bool]:
    """仅在运行成功且文本不同时调用。返回是否通过、提示和是否只需本地提示。"""
    target, got = _spacing_key(expected, mode), _spacing_key(actual, mode)
    if target == got:
        if mode == "after_comma":
            if actual.strip(" ") == expected.strip(" "):
                return True, "行首或行尾多了空格，去掉后会更整齐。", True
            tip = "少了一个空格" if ", " not in actual else "多了空格"
            return True, f"逗号后{tip}。英文逗号后通常留一个空格，读起来更自然。", True
        return True, "内容和顺序都对。每项之间留一个空格就够了，行首和行尾不用加空格。", True
    if target.isascii() and got.isascii() and target.lower() == got.lower():
        if mode == "after_comma":
            letter = next(a for a, b in zip(got, target) if a != b)
            change = "大写" if letter.islower() else "小写"
            return False, f"单词拼对了。先把字母 {letter} 改成{change}，再对照两个单词的大小写。", True
        return False, "请对照题面检查英文字母的大小写。", True
    if mode == "after_comma":
        if _spacing_key(actual.replace("，", ",").replace("！", "!"), mode) == target:
            return False, "请把中文全角标点换成英文半角标点。", True
        if got + "!" == target:
            return False, "文字写对了，末尾还需要一个英文感叹号。", True
        if got == target.replace(",", "") or got == target.replace(",", " "):
            return False, "两个词之间还需要一个英文逗号。", True
        if got.replace(" ", "") == target:
            return False, "文字和标点都对。单词中间和标点前不需要空格。", True
    if expected.split() == actual.split():
        if [line.split() for line in expected.split("\n")] != [line.split() for line in actual.split("\n")]:
            return False, "内容顺序正确，请检查每行在哪里换行。", True
        return False, "各项内容相同，请检查行首、行尾和各项之间的空白。", True
    if not actual and expected:
        return False, "程序运行结束了，但没有输出。请检查是否打印了结果。", False
    if mode == "after_comma":
        return False, "输出与期望不一致。请对照题面检查单词拼写和标点。", False
    return False, "输出与期望不一致。请用题目示例检查计算结果和输出顺序。", False


def _evaluate_cases(runner, lang: str, code: str, pdict: dict) -> tuple:
    """返回判定、最后输出、差异提示、组号（从 1 开始）和是否只需本地提示。

    防踩注记（l1010-32，l1007-01 遗留登记）：stdin 超 _MAX_STDIN_BYTES（1MB）时
    runner 侧 _safe_stdin 会在截断流尾部追加可见标记行——标记行进学生程序 stdin
    是可见化语义的一部分。现库 97 个 stdin 用例实测全部远低于该阈值（零实际影响）；
    未来若新增 1MB 级 stdin 题面且判读做严格字节级比对，须把标记行计入比对口径
    （或改用 exit-side 信号），勿默认截断流与原流逐字节相等。
    """
    expected = {}
    if pdict.get("setup_sql"):
        expected["setup_sql"] = pdict["setup_sql"]
    if pdict.get("expected_rows") is not None:
        expected["expected_rows"] = pdict["expected_rows"]

    test_cases = pdict.get("tests") or [{}]
    passed = True
    last_run_result = None
    diff_hint = ""
    local_tip = False
    mode = pdict.get("output_spacing") or "exact"

    for ti, tc in enumerate(test_cases):
        tc = tc or {}
        stdin = case_stdin(tc)
        case_expected = expected.copy()
        case_run = runner.run(code, stdin=stdin, expected=case_expected)
        last_run_result = case_run

        if lang == "sql" and getattr(case_run, "_rows_truncated", False):
            passed = False
            local_tip = True
            diff_hint = f"查询结果超过 {len(case_run.rows)} 行，无法完整比对。请检查筛选或连接条件。"
            break
        if pdict.get("expected_rows") is not None:
            if case_run.ok and case_run.rows is not None:
                actual_rows = [list(r) for r in case_run.rows]
                expected_rows = [list(r) for r in pdict["expected_rows"]]
                passed, diff_hint = compare_sql_rows(
                    actual_rows, expected_rows, code,
                    order=pdict.get("sql_order") or "auto",
                    tie_columns=pdict.get("sql_tie_columns") or (),
                    decimal_columns=pdict.get("sql_decimal_columns") or (),
                    text_columns=pdict.get("sql_text_columns") or (),
                )
                if not passed:
                    break
                if actual_rows != expected_rows:
                    local_tip = True
                    diff_hint = "查询结果符合本题要求。数值的显示方式或允许并列的行序可以不同。"
            else:
                passed = False
                diff_hint = "SQL 执行失败：" + _row_feedback(lang, case_run)
                break
        else:
            # R 的下标、引号和向量续行需要在原始输出上判断。
            expected_out = _normalize(_expected_output(tc, pdict))
            actual_out = _normalize(case_run.stdout)
            if not case_run.ok:
                passed, local_tip = False, False
                diff_hint = f"运行错误：{_row_feedback(lang, case_run)}"
            elif lang == "r":
                passed = r_outputs_equivalent(case_run.stdout or "", _expected_output(tc, pdict), pdict.get("id") or "")
                if passed and actual_out == expected_out:
                    continue
                local_tip = passed
                diff_hint = ("结果相同。R 的打印前缀、对齐或数值写法可以不同。" if passed else
                             "输出与期望不一致。请检查数值、分组顺序和题目要求的输出行数。")
                if pdict.get("id") == "r/01_vectors_and_basics/01_hello_world":
                    diff_hint = ("问候语正确。英文逗号后通常留一个空格。" if passed else
                                 "请用 cat 输出一行问候语，检查大小写和标点，避免额外的空行、引号或 [1] 前缀。")
            elif actual_out == expected_out:
                continue
            elif lang == "agent_dev" and equivalent_agent_output(pdict.get("id") or "", expected_out, actual_out):
                passed, local_tip = True, True
                diff_hint = "你的写法也符合本题要求，可以和参考写法对照。"
            elif (lang == "python" and isinstance(tc.get("equivalent_output"), str)
                  and _spacing_key(actual_out, mode) == _spacing_key(_normalize(tc["equivalent_output"]), mode)):
                passed, local_tip = True, True
                diff_hint = tc.get("equivalent_hint") or "你的输出是本题接受的另一种答案。"
            elif lang in ("python", "agent_dev") and (tip := equivalent_tip(actual_out, expected_out, mode)):
                passed, diff_hint, local_tip = True, tip, True
            elif lang == "python":
                passed, diff_hint, local_tip = _output_difference(expected_out, actual_out, mode)
            else:
                passed, local_tip = False, False
                diff_hint = "输出与期望不一致，注意空格、大小写、标点和换行。"
            if not passed:
                if len(test_cases) > 1:
                    diff_hint = f"第 {ti+1} 组测试未通过——" + diff_hint
                break
            if len(test_cases) > 1:
                diff_hint = f"第 {ti+1} 组：" + diff_hint

    return passed, last_run_result, diff_hint, ti + 1, local_tip


def _type_cn(v) -> str:
    """期望单元格值的类型中文名（K-3：定位给类型，不给值）。"""
    if isinstance(v, bool):
        return "布尔"
    if isinstance(v, int):
        return "整数"
    if isinstance(v, float):
        return "小数"
    if v is None:
        return "空值"
    return "文本"


def _build_display(lang: str, pdict: dict, run_result, passed: bool = True) -> tuple:
    """构造 expected_display 和 actual_display。
    K-2（154241 验收③）：未通过只下发规模差异（行数差/行数+字符数），通过后才全量对照
    （earned reveal，与开放题「写完再看」同构）；学生自己的 actual_display 不是泄漏面，原样。"""
    if pdict.get("expected_rows") is not None:
        if passed:
            expected_display = _format_rows(pdict["expected_rows"])
        else:
            expected_display = (f"期望 {len(pdict['expected_rows'])} 行"
                                f"（未通过时只显示行数差异，答对后展示全量对照）")
        actual_display = (
            _format_rows(run_result.rows) if run_result and run_result.rows is not None
            else ((run_result.stdout or "") if run_result else "(空)")
        ) or "(空)"
        if getattr(run_result, "_rows_truncated", False):
            actual_display += f"\n（仅显示前 {len(run_result.rows)} 行）"
    else:
        expected_text = _normalize(_expected_output({}, pdict))
        if passed:
            expected_display = expected_text or "(空)"
        else:
            n_lines = len(expected_text.splitlines())
            expected_display = (f"期望 {n_lines} 行 / {len(expected_text)} 字符"
                                f"（未通过时只显示规模，答对后展示全量对照）")
        actual_display = _normalize(run_result.stdout if run_result else "") or "(空)"
    return expected_display, actual_display


def _r_dependency_notice(problem: dict, result) -> str:
    """A missing course dependency is not a failed student attempt."""
    stderr = result.stderr or ""
    if getattr(result, "error_kind", "") == "sandbox" and "未检测到 Rscript" in stderr:
        return "本机未找到 Rscript，暂时无法运行。这次不记错，配置好 R 后可原样重试。"
    missing = re.search(
        r"(?:there is no package called|不存在叫|没有叫)\s*['‘“\"]([A-Za-z][\w.]*)['’”\"]", stderr
    )
    if missing:
        name = missing[1]
        if re.search(r"\blibrary\s*\(\s*['\"]?" + re.escape(name) + r"['\"]?\s*\)",
                     problem.get("starter_code") or ""):
            return f"本机缺少题目使用的 R 包 {name}。本次未计分，安装该包后可原样重试。"
    return ""


def judge(lang: str, problem, code: str, dao: Optional[ProgressDAO] = None, *,
          pause_ai: bool = False) -> JudgeResult:
    pdict = _to_problem_dict(problem)
    pause_ai = pause_ai or ai_disabled()

    if not (code or "").strip():
        # 空代码：直接友好拒绝，四语言行为统一（此前 Python/R 空代码会"通过"）。
        # K-1（154241 验收③）：不构造期望显示——零努力提交从「即得答案」变为「只得到拒绝话术」
        return JudgeResult(
            passed=False, run_result=None,
            ai_feedback="代码为空：请在编辑器中写下你的解答，再点「提交」。",
            expected_display="", actual_display="(空)",
            diff_hint="代码为空",
        )

    pid = pdict.get("id") or ""
    if pdict.get("judge_mode") == "self_check":
        # 文字解释不能交给 Python 运行器，也不调用模型代替学员自评。
        return JudgeResult(False, None, "请在本题核对表中完成自评。", "", "", retryable=True)
    if "本机试学" in (pdict.get("tags") or []):
        pause_ai = True
    submitted_at = None
    if dao is not None and pid and not pid.startswith("AI_VARIANT::"):
        # 幂等查询仅在调用方显式传 dao 时启用（生产 UI 主路传 dao；
        # dao=None 的测试/脚本路径不自开库——A5①闸），
        try:
            submitted_at = dao.submission_time()
            recent = dao.recent_submission(lang, pid, code, SUBMISSION_IDEMPOTENCY_WINDOW_MIN,
                                           submitted_at=submitted_at)
        except sqlite3.Error:
            logger.warning("submission history unavailable before judging", exc_info=True)
            notice = "暂时无法核对最近提交。本次没有执行代码或请求 AI，原作答可稍后重试。"
            return JudgeResult(
                passed=False, run_result=None, retryable=True, expected_display="", actual_display="",
                ai_feedback=notice, retry_notice=notice,
            )
        if recent is not None:
            return _replayed_result(bool(recent[0]), recent[1])

    if pdict.get("judge_mode") == "ai_open":
        if pause_ai:
            return JudgeResult(
                passed=False, run_result=None, retryable=True, expected_display="", actual_display="",
                ai_feedback="开放题需要 AI 评分。本次未提交，恢复 AI 后可继续。",
            )
        return _judge_open(lang, pdict, answer=code, dao=dao, submitted_at=submitted_at)

    if lang not in _RUNNERS:
        return JudgeResult(
            passed=False, run_result=None,
            ai_feedback=f"暂不支持的语言：{lang}",
            expected_display="", actual_display="",
            diff_hint=f"支持：{', '.join(_RUNNERS.keys())}",
        )

    runner = _RUNNERS[lang]
    passed, run_result, diff_hint, case_number, local_tip = _evaluate_cases(runner, lang, code, pdict)
    if lang == "r" and not passed and not run_result.ok:
        notice = _r_dependency_notice(pdict, run_result)
        if notice:
            return JudgeResult(False, run_result, notice, "", "", retryable=True, retry_notice=notice)
    cases = pdict.get("tests") or [{}]
    last_case = cases[case_number - 1] or {}
    shown_problem = {**pdict, "expected_output": _expected_output(last_case, pdict)}
    expected_display, actual_display = _build_display(lang, shown_problem, run_result, passed)
    if local_tip:
        feedback = LOCAL_TIP_PREFIX + diff_hint
    elif pause_ai:
        feedback = local_feedback(lang, passed, getattr(run_result, "stderr", "") or "")
    else:
        feedback = review(lang, pdict, code, run_result, passed)
    difficulty = int(pdict.get("difficulty") or 3)
    return save_judgement(JudgeResult(
        passed=passed,
        run_result=run_result,
        ai_feedback=feedback,
        expected_display=expected_display,
        actual_display=actual_display,
        diff_hint=diff_hint,
        pending_save=PendingSave(lang, pid, code, difficulty, submitted_at=submitted_at),
        test_count=len(cases),
        passed_count=case_number if passed else case_number - 1,
    ), dao)


def _judge_open(lang: str, pdict: dict, answer: str, dao: Optional[ProgressDAO] = None,
                submitted_at=None) -> JudgeResult:
    """开放题：交 LLM 按 rubric 评分。LLM 不可用时不记录 attempt（不把基础设施故障算成用户失败）。"""
    res = grade_open_answer(lang, pdict, answer)
    feedback = res["feedback"]
    if res.get("verdict_reason"):
        final_verdict = "通过" if res["passed"] else "未通过"
        reported_verdict = "通过" if res["reported_passed"] else "未通过"
        feedback = (
            f"**系统最终判定：{final_verdict}。** {res['verdict_reason']}\n\n"
            f"**AI 原评建议：{reported_verdict}。** 以下为 AI 点评。\n\n"
            f"{feedback}"
        )
    result = JudgeResult(
        passed=res["passed"],
        run_result=None,
        ai_feedback=feedback,
        expected_display=(pdict.get("reference_answer") or "（开放题，无标准答案）") if res.get("llm_ok") else "",
        actual_display=answer or "(空)",
        diff_hint="",
        retryable=not res.get("llm_ok"),
        open_grade=deepcopy(res) if res.get("llm_ok") and (
            "dimensions" in res or res.get("score") is not None
        ) else None,
    )
    _pid = str(pdict.get("id") or "")
    if result.retryable and dao is not None and _pid and not _pid.startswith("AI_VARIANT::"):
        # ②l1006-04/l1004-08 C 案：开放题断线发降级事件（不写 attempt——不把基础设施故障
        # 算成用户失败），断线事故在事件层可对账，与 run 臂口径统一为「可见但不混入计分」。
        try:
            dao.emit_event("ai_open_degraded", lang=lang, problem_id=_pid,
                           payload={"reason": "llm_unavailable"})
        except Exception:
            logger.warning("ai_open_degraded emit failed", exc_info=True)
    if not result.retryable and _pid and not _pid.startswith("AI_VARIANT::"):
        result.pending_save = PendingSave(lang, _pid, answer, int(pdict.get("difficulty") or 3), res, submitted_at)
        return save_judgement(result, dao)
    return result
