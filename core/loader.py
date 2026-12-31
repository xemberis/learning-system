import glob
import logging
import os
import re
import time
import threading
import weakref
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List, Optional

import yaml

_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

logger = logging.getLogger(__name__)

_DEFAULT_CONTENT = str(Path(__file__).resolve().parent.parent / "content")


def content_root() -> str:
    """内容根目录公开出口（l1002-85，l923-19 遗留：跨模块消费方不再摸 _DEFAULT_CONTENT 私有名）。

    返回现值而非拷贝——monkeypatch.setattr(loader, "_DEFAULT_CONTENT", …) 的测试手法
    仍生效（函数每次现读模块全局）。
    """
    return _DEFAULT_CONTENT



@dataclass
class Problem:
    id: str
    title: str
    topic: str
    difficulty: int
    tags: list
    statement: str
    starter_code: str
    expected_output: Optional[str] = None
    expected_rows: Optional[list] = None
    setup_sql: Optional[str] = None
    tests: Optional[list] = None
    hints: list = field(default_factory=list)
    judge_mode: str = "run"
    rubric: Optional[str] = None
    reference_answer: Optional[str] = None
    checkpoint: Optional[dict] = None
    output_spacing: str = "exact"
    sql_order: str = "auto"
    sql_tie_columns: list[int] = field(default_factory=list)
    sql_decimal_columns: list[int] = field(default_factory=list)
    sql_text_columns: list[int] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Topic:
    slug: str
    title: str
    lesson_md: str
    problems: List[Problem]


@dataclass
class LoadDiag:
    """单条坏文件诊断：路径 + 错误类型 + 消息摘要（隔离，不中断整批）。

    error_type 分组口径（l1007-32）：内容错 {YAMLError, UnicodeDecodeError, OSError}
    vs 结构错 {TypeError, ValueError, AttributeError}——新消费方按 error_type ∈ 两组
    分组，勿匹配 message 文本。"""
    path: str
    error_type: str
    message: str


_cache: dict = {}
_cache_key: dict = {}
_problem_index: dict = {}
_file_stamps: dict = {}
_last_load_errors: List[LoadDiag] = []
_diagnostics: dict = {}
_caller = threading.local()
_state_lock = threading.Lock()
_course_locks = weakref.WeakValueDictionary()
_generation = 0


def _course_lock(key):
    # Never hold the shared state lock across I/O or a wait for another reader.
    with _state_lock:
        lock = _course_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _course_locks[key] = lock
        return lock


def get_load_diagnostics() -> List[LoadDiag]:
    """最近一次 load_language 实际加载（缓存未命中）收集到的坏文件诊断。"""
    return list(getattr(_caller, "errors", _last_load_errors))


def _record_load_error(yaml_path: str, exc: BaseException) -> None:
    # l1007-02 同族（l1004-04 遗留）：[:200] 头切吃掉异常尾部（出错位置通常在 message 尾），
    # 改头尾保留——头＋省略标记＋尾总量 ≤200：头 115（异常类型/上下文）＋尾 60（出错点）＋标记。
    full = str(exc)
    if len(full) <= 200:
        message = full
    else:
        tail = full[-60:]
        head_n = 200 - len(tail) - 30  # 30 = 省略标记长度上限余量
        message = full[:head_n] + f"...[中段省略 {len(full) - head_n - 60} 字符]..." + tail
    getattr(_caller, "errors", _last_load_errors).append(
        LoadDiag(path=str(yaml_path), error_type=type(exc).__name__,
                 message=message)
    )
    logger.warning("Isolate broken content file %s: %s: %s",
                   yaml_path, type(exc).__name__, message)


_H1_RE = re.compile(r"^\s*#\s+(.+?)\s*$", re.MULTILINE)


def _topic_title(slug: str, lesson_md: str) -> str:
    """优先取 _lesson.md 第一个 # 标题；fallback 用 slug 人话化。"""
    if lesson_md:
        m = _H1_RE.search(lesson_md)
        if m:
            return m.group(1).strip()
    s = re.sub(r"^\d+[a-z]?_", "", slug)
    return s.replace("_", " ").strip().title()


_SIG_EXTENSIONS = {".yaml", ".yml", ".md"}

# 性能关键：_signature 的 os.walk 一次约 10-20ms，而单次页面渲染会通过
# load_language 触发上百次（推荐/成就/路径扫描各自循环调用）。
# 加一个 2 秒 TTL 的 memo：同一次渲染内所有调用共享一次扫描结果，
# 页面渲染时间因此从 1.2s+ 降到 ~100ms。2 秒的陈旧窗口对「改题后刷新」无感。
_SIG_TTL_SEC = 2.0
_sig_cache: dict = {}  # lang_dir -> (sig, monotonic_ts)


def _signature(lang_dir: str) -> tuple:
    """课件和题面使用纳秒时间与文件大小，同错题页的校验口径保持一致。"""
    now = time.monotonic()
    with _state_lock:
        generation = _generation
        hit = _sig_cache.get(lang_dir)
    if hit is not None and now - hit[1] < _SIG_TTL_SEC:
        return hit[0]
    sig = []

    def _walk(cur: str, prefix: str) -> None:
        dirs = []
        files = []
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            dirs.append(entry)
                        else:
                            name = entry.name
                            dot = name.rfind(".")
                            if dot != -1 and name[dot:].lower() in _SIG_EXTENSIONS:
                                files.append(entry)
                    except OSError:
                        pass
        except OSError:
            return
        files.sort(key=lambda e: e.name)
        for entry in files:
            try:
                info = entry.stat(follow_symlinks=False)
                rel = f"{prefix}/{entry.name}" if prefix else entry.name
                sig.append((rel, (info.st_mtime_ns, info.st_size)))
            except OSError:
                pass
        dirs.sort(key=lambda e: e.name)
        for d in dirs:
            _walk(d.path, f"{prefix}/{d.name}" if prefix else d.name)

    _walk(lang_dir, "")
    sig = tuple(sig)
    with _state_lock:
        if generation == _generation:
            _sig_cache[lang_dir] = (sig, now)
    return sig


def invalidate_cache() -> None:
    """清空题库缓存（含签名 memo）。测试与性能基线使用；正常运行时无需调用。"""
    global _generation
    with _state_lock:
        _generation += 1
        _cache.clear()
        _cache_key.clear()
        _problem_index.clear()
        _file_stamps.clear()
        _sig_cache.clear()
        _diagnostics.clear()


def valid_content_component(name: str) -> bool:
    """导入的课程名和题号分段只允许单个文件名，不能作为路径或通配模式使用。"""
    return (isinstance(name, str) and bool(name) and name not in {".", ".."}
            and not any(ch in name for ch in "/\\:*?[]\x00"))


def refresh_changed_problem(lang: str, problem_id: str, stamp) -> None:
    """页面已观察到文件变化时，避免在两秒签名缓存内把旧题重新挂到新时间戳。"""
    key = (_DEFAULT_CONTENT, lang)
    with _course_lock(key), _state_lock:
        stamps = _file_stamps.get(key)
        if stamps is None or not problem_id.startswith(f"{lang}/"):
            return
        relative_path = problem_id[len(lang) + 1:] + ".yaml"
        if stamps.get(relative_path) != stamp:
            _sig_cache.pop(os.path.join(_DEFAULT_CONTENT, lang), None)


def load_language(lang: str, content_dir: Optional[str] = None) -> List[Topic]:
    base = content_dir or _DEFAULT_CONTENT
    _caller.errors = []
    if not valid_content_component(lang):
        return []
    lang_dir = os.path.join(base, lang)
    if not os.path.isdir(lang_dir):
        return []

    key = (base, lang)
    with _course_lock(key):
        while True:
            with _state_lock:
                generation = _generation
            sig = _signature(lang_dir)
            with _state_lock:
                if generation != _generation:
                    continue
                if _cache_key.get(key) == sig and key in _cache:
                    _caller.errors = list(_diagnostics[key])
                    return _cache[key]

            _caller.errors = []
            topics = _read_topics(lang, lang_dir)
            index = {p.id: (topic, p) for topic in topics for p in topic.problems}
            stamps = dict(sig)
            with _state_lock:
                # An explicit invalidation during I/O must win over the old read.
                if generation != _generation:
                    continue
                _cache[key] = topics
                _cache_key[key] = sig
                _file_stamps[key] = stamps
                _problem_index[key] = index
                _diagnostics[key] = tuple(_caller.errors)
                _last_load_errors[:] = _caller.errors
                return topics


def _read_topics(lang: str, lang_dir: str) -> List[Topic]:
    topics: List[Topic] = []
    for topic_path in sorted(glob.glob(os.path.join(lang_dir, "*/"))):
        slug = os.path.basename(os.path.normpath(topic_path))
        lesson_path = os.path.join(topic_path, "_lesson.md")
        lesson_md = ""
        if os.path.exists(lesson_path):
            try:
                with open(lesson_path, "r", encoding="utf-8") as f:
                    lesson_md = f.read()
            except (OSError, UnicodeDecodeError) as e:
                # l1007-36（l1007-19 遗留·通道统一批第一件）：lesson 面接诊断通道——
                # 与 yaml 面同走 _record_load_error（error_type=OSError ∈ 内容错组，
                # 分组口径见 l1007-32 注记），UI 诊断面不再漏 lesson 读取失败。
                _record_load_error(lesson_path, e)

        problems: List[Problem] = []
        for yaml_path in sorted(glob.glob(os.path.join(topic_path, "*.yaml"))):
            # 错误分组口径（l1007-32 执行，l1007-18 遗留——新消费方分组按 error_type 勿匹配 message）：
            #   内容错组 = {YAMLError, UnicodeDecodeError, OSError}（yaml 语法/编码/IO——文件本身的问题）；
            #   结构错组 = {TypeError, ValueError, AttributeError}（yaml 可解析但字段形状/类型/缺键——内容对形态错）。
            # 两组对应下方三个 except 捕获段与 _record_load_error 的 error_type 记录面。
            try:
                with open(yaml_path, "r", encoding="utf-8") as f:
                    data = yaml.load(f, Loader=_YAML_LOADER) or {}
            except (yaml.YAMLError, OSError, UnicodeDecodeError) as e:
                _record_load_error(yaml_path, e)
                continue
            if not isinstance(data, dict):
                _record_load_error(
                    yaml_path,
                    TypeError(f"yaml root is {type(data).__name__}, expected mapping"))
                continue
            try:
                problem = _build_problem(lang, slug, yaml_path, data)
            except (TypeError, ValueError, AttributeError) as e:
                _record_load_error(yaml_path, e)
                continue
            problems.append(problem)
        topics.append(Topic(
            slug=slug,
            title=_topic_title(slug, lesson_md),
            lesson_md=lesson_md,
            problems=problems,
        ))

    return topics


def _build_problem(lang: str, slug: str, yaml_path: str, data: dict) -> Problem:
    """data → Problem 的字段转换；转换异常由调用方隔离为诊断记录。"""
    problem_slug = os.path.splitext(os.path.basename(yaml_path))[0]
    pid = f"{lang}/{slug}/{problem_slug}"
    # 防御：tags / hints 是字符串时不要当 iterable 拆字符
    raw_tags = data.get("tags") or []
    tags = list(raw_tags) if isinstance(raw_tags, list) else [str(raw_tags)]
    raw_hints = data.get("hints") or []
    hints = list(raw_hints) if isinstance(raw_hints, list) else [str(raw_hints)]
    # l1006-05/l1004-15：「1-3 条」契约的机器夹钳——超界行截断（内容源头已合并整改，
    # 此处防未来手写/AI 写越界；截断留档见 yaml 原文）
    hints = hints[:3]
    # difficulty=0 应保留 0（之前 `or 1` 把 0 强转 1）
    raw_diff = data.get("difficulty")
    difficulty = int(raw_diff) if raw_diff is not None else 1

    # rubric：list 转「- 」要点字符串；空 list -> None；字符串原样
    rubric_raw = data.get("rubric")
    if isinstance(rubric_raw, list):
        rubric = "\n".join("- " + str(item) for item in rubric_raw) or None
    elif rubric_raw is not None:
        rubric = str(rubric_raw)
    else:
        rubric = None

    if data.get("judge_mode") == "self_check":
        from core.self_check import validate_checkpoint
        validate_checkpoint(data)
    return Problem(
        id=pid,
        title=str(data.get("title") or problem_slug),
        topic=str(data.get("topic") or slug),
        difficulty=difficulty,
        tags=tags,
        statement=str(data.get("statement") or ""),
        starter_code=str(data.get("starter_code") or ""),
        expected_output=data.get("expected_output"),
        expected_rows=data.get("expected_rows"),
        setup_sql=data.get("setup_sql"),
        tests=data.get("tests"),
        hints=hints,
        judge_mode=str(data.get("judge_mode") or "run"),
        rubric=rubric,
        reference_answer=data.get("reference_answer"),
        checkpoint=data.get("checkpoint"),
        output_spacing=data.get("output_spacing", "exact"),
        sql_order=data.get("sql_order", "auto"),
        sql_tie_columns=data.get("sql_tie_columns") or [],
        sql_decimal_columns=data.get("sql_decimal_columns") or [],
        sql_text_columns=data.get("sql_text_columns") or [],
    )


def find_problem(lang: str, problem_id: str, content_dir: Optional[str] = None):
    topics = load_language(lang, content_dir)
    key = (content_dir or _DEFAULT_CONTENT, lang)
    with _state_lock:
        if topics is _cache.get(key) and key in _problem_index:
            return _problem_index[key].get(problem_id, (None, None))
    for t in topics:
        for p in t.problems:
            if p.id == problem_id:
                return t, p
    return None, None
