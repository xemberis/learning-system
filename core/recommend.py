from typing import Dict, List, Optional, Tuple

from core.config import ai_disabled
from core.loader import load_language
from core.progress import ProgressDAO
from ui.components import ALL_LANGS

_problems_cache: Optional[List[Dict]] = None
_problems_cache_sig: Optional[object] = None


def all_problems() -> List[Dict]:
    """加载所有题目元数据（带模块级缓存，避免重复扫描）。"""
    global _problems_cache, _problems_cache_sig
    from core.loader import _signature, content_root
    import os
    sig = tuple(
        (content_root(), lang, _signature(os.path.join(content_root(), lang)))
        for lang in ALL_LANGS
        if os.path.isdir(os.path.join(content_root(), lang))
    )
    if _problems_cache is not None and _problems_cache_sig == sig:
        return _problems_cache
    out = []
    for lang in ALL_LANGS:
        for topic in load_language(lang):
            for p in topic.problems:
                out.append({
                    "lang": lang,
                    "topic_slug": topic.slug,
                    "topic_title": topic.title,
                    "problem_id": p.id,
                    "title": p.title,
                    "difficulty": p.difficulty,
                    "judge_mode": p.judge_mode,
                })
    _problems_cache = out
    _problems_cache_sig = sig
    return out


def current_course_ids() -> Dict[str, List[str]]:
    """同一题库快照用于首页和学习面板，不计已下架题目和临时变式。"""
    return {lang: [p.id for t in load_language(lang) for p in t.problems] for lang in ALL_LANGS}


def course_counts(dao: ProgressDAO, courses: Dict[str, List[str]], history: Dict) -> Dict:
    current = {}
    for lang, ids in courses.items():
        values = dao.statuses_for(lang, ids).values() if lang in history else ()
        current[lang] = {"solved": sum(s == "solved" for s in values),
                         "wrong": sum(s == "wrong" for s in values), "total": len(values)}
    return current


def _topic_weakness(items: List[Dict], status: Dict) -> Dict[str, float]:
    """Per-topic weakness score: higher = weaker (more wrong, fewer solved)."""
    topic_stats: Dict[str, Dict[str, int]] = {}
    for p in items:
        key = f"{p['lang']}/{p['topic_slug']}"
        s = topic_stats.setdefault(key, {"total": 0, "solved": 0, "wrong": 0})
        s["total"] += 1
        st = status.get((p["lang"], p["problem_id"]))
        if st == "solved":
            s["solved"] += 1
        elif st == "wrong":
            s["wrong"] += 1

    weakness = {}
    for key, s in topic_stats.items():
        pass_rate = s["solved"] / s["total"]
        fail_rate = s["wrong"] / s["total"]
        weakness[key] = fail_rate * 2 + (1 - pass_rate)
    return weakness


def _due_reviews_from_state(dao: ProgressDAO, available: Optional[set] = None) -> Dict[Tuple[str, str], str]:
    """先按真实间隔排序，再筛现有题号，不限制旧版题库的历史记录数量。"""
    if available is not None:
        return dao.current_due_dates(available)
    return {(lang, pid): due for lang, pid, due in dao.iter_due_reviews()}


def _available_problems(pause_ai: bool, items: Optional[List[Dict]] = None) -> List[Dict]:
    if items is None:
        items = all_problems()
    if pause_ai or ai_disabled():
        return [p for p in items if p.get("judge_mode") != "ai_open"]
    return items


def _current_status(dao: ProgressDAO, items: List[Dict]) -> Dict[Tuple[str, str], str]:
    """只取本次会展示的课程状态，不为每次推荐加载整份历史题库。"""
    grouped = {}
    for item in items:
        grouped.setdefault(item["lang"], []).append(item["problem_id"])
    return {(lang, pid): state for lang, pids in grouped.items()
            for pid, state in dao.statuses_for(lang, pids).items()}


def _path_exercises(
    items: List[Dict], *, require_all_selected: bool = False
) -> Dict[Tuple[str, str], List[Tuple[str, str]]]:
    """按已加载题库映射路径，保留阶段、专题和题目顺序。"""
    from core.paths import load_all_paths, resolve_milestone_exercises
    topics = {}
    for p in items:
        topics.setdefault((p["lang"], p["topic_slug"]), []).append((p["lang"], p["problem_id"]))
    result = {}
    for path in load_all_paths():
        for milestone in path.milestones:
            exercises, missing = resolve_milestone_exercises(milestone, topics)
            if not require_all_selected or not missing:
                result[path.id, milestone.id] = exercises
    return result


def _continue_course(items, latest, status, candidates):
    """同专题先向后，再查漏，最后才进入同语言下一专题。"""
    current = next((i for i, p in enumerate(items)
                    if (p["lang"], p["problem_id"]) == latest), None)
    if current is None:
        return []
    last = items[current]
    pending = [p for p in items[current + 1:] + items[:current] if p["lang"] == last["lang"]
               and (key := (p["lang"], p["problem_id"])) in candidates and status.get(key) is None]
    same_topic = [p for p in pending if p["topic_slug"] == last["topic_slug"]]
    return (same_topic or pending)[:1]


def recommend(n: int = 5, dao: Optional[ProgressDAO] = None, *, pause_ai: bool = False) -> List[Dict]:
    """Smart recommender with priority:
    阻塞路径错题 → 到期复习 → 普通错题 → 继续上次课程 → 当前路径下一题 → 弱项巩固 → 探索新题.

    Each item has a 'reason' field explaining why it's recommended.
    """
    if n <= 0:
        return []
    own = dao is None
    d = dao or ProgressDAO()
    try:
        full_course = all_problems()
        items = _available_problems(pause_ai, full_course)
        status = _current_status(d, items)
        wrong_ids = {key for key, value in status.items() if value == "wrong"}
        weakness = _topic_weakness(items, status)
        available = {(p["lang"], p["problem_id"]) for p in items}
        due_review = _due_reviews_from_state(d, available - wrong_ids)
        # 关闭开放题推荐后，仍按全部作答记录定位同一课程的续练位置。
        latest = d.last_practiced({(p["lang"], p["problem_id"]) for p in full_course})
        continuation = _continue_course(full_course, latest, status, available - due_review.keys())
        paths = _current_stages(_path_exercises(items), status)
        path_next = _path_next_problems(paths, status)
        path_blocking = _path_blocking_wrong(paths, wrong_ids)
        try:
            from core.self_check import transfer_readiness
            ready_transfer_keys = {
                (t["lang"], t["problem_id"])
                for t in transfer_readiness(d)
                if t["status"] == "ready"
            }
        except Exception:
            ready_transfer_keys = set()
        try:
            from core.behavior_diag import overconfident_problem_keys, rote_risk_topics
            overconf_keys = overconfident_problem_keys(d) if wrong_ids else set()
            rote_topics = rote_risk_topics(d)
        except Exception:
            overconf_keys = set()
            rote_topics = set()
    finally:
        if own:
            d.close()

    # 0. Ready 48h delayed transfers (满 48 小时开放的异日复测)
    ready_transfers = [p for p in items if (p["lang"], p["problem_id"]) in ready_transfer_keys]

    # 1. Path-blocking wrong (错题阻碍路径推进；高把握偏差优先)
    blocking = [
        {**p, "behavior_cue": "上次高把握未通过，建议优先复核依据"} if (p["lang"], p["problem_id"]) in overconf_keys else p
        for p in items if (p["lang"], p["problem_id"]) in path_blocking
    ]
    blocking.sort(key=lambda x: (
        (x["lang"], x["problem_id"]) not in overconf_keys,
        (x["lang"], x["problem_id"]) != latest,
        -weakness.get(f"{x['lang']}/{x['topic_slug']}", 0),
    ))

    # 2. Due reviews
    review = [{**p, "due_date": due_review[key]} for p in items
              if (key := (p["lang"], p["problem_id"])) in due_review]
    review.sort(key=lambda x: (x["due_date"], x["difficulty"], x["problem_id"]))

    # 3. Path next (当前路径下一题)
    path_items = [p for p in items if (key := (p["lang"], p["problem_id"])) in path_next
                  and key not in due_review]

    # 4. Weak topic unseen
    weak_topics = {f"{p['lang']}/{p['topic_slug']}" for p in items
                   if (p["lang"], p["problem_id"]) in wrong_ids}
    unseen = [
        {**p, "behavior_cue": "同专题新题核验（确认迁移而非记住原题）"}
        if (p["lang"], p["topic_slug"]) in rote_topics else p
        for p in items if status.get(key := (p["lang"], p["problem_id"])) is None
        and key not in due_review
    ]
    unseen_weak = [p for p in unseen if f"{p['lang']}/{p['topic_slug']}" in weak_topics
                   and (p["lang"], p["problem_id"]) not in path_next]
    unseen_weak.sort(key=lambda x: (
        -weakness.get(f"{x['lang']}/{x['topic_slug']}", 0), x["difficulty"]))

    # 5. Non-blocking wrong
    other_wrong = [
        {**p, "behavior_cue": "上次高把握未通过，建议优先复核依据"} if (p["lang"], p["problem_id"]) in overconf_keys else p
        for p in items if (p["lang"], p["problem_id"]) in wrong_ids
        and (p["lang"], p["problem_id"]) not in path_blocking
    ]
    other_wrong.sort(key=lambda x: (
        (x["lang"], x["problem_id"]) not in overconf_keys,
        -weakness.get(f"{x['lang']}/{x['topic_slug']}", 0),
    ))

    # 6. Explore new
    unseen_new = [p for p in unseen if f"{p['lang']}/{p['topic_slug']}" not in weak_topics
                  and (p["lang"], p["problem_id"]) not in path_next]
    unseen_new.sort(key=lambda x: x["difficulty"])

    plan: List[Dict] = []
    seen_ids: set = set()

    def _fill(source, reason, reason_code, limit=None):
        count = 0
        for p in source:
            if len(plan) >= n:
                break
            if limit and count >= limit:
                break
            key = (p["lang"], p["problem_id"])
            if key in seen_ids:
                continue
            seen_ids.add(key)
            plan.append({**p, "reason": reason, "reason_code": reason_code})
            count += 1

    _fill(ready_transfers, "异日复测已开放", "transfer_ready", 2)
    _fill(blocking, "路径阻塞错题", "path_blocking", 2)
    _fill(review, "到期复习", "review_due", 2)
    _fill(other_wrong, "错题复习", "wrong_retry", 1)
    _fill(continuation, "继续上次课程", "course_continue", 1)
    _fill(path_items, "路径下一题", "path_next", 2)
    _fill(unseen_weak, "弱项巩固", "weak_topic")
    _fill(other_wrong, "错题复习", "wrong_retry")
    _fill(unseen_new, "探索新题", "explore")
    # 前两题的限额用来混排。若只剩到期题或错题，继续按原优先级补满，保留各自的复习入口。
    _fill(blocking, "路径阻塞错题", "path_blocking")
    _fill(review, "到期复习", "review_due")
    _fill(path_items, "路径下一题", "path_next")
    return plan[:n]


def _current_stages(paths: Dict, status: Dict) -> Dict:
    """每条路径只取首个还有可练题的阶段，后续阶段的错题可正常复习。"""
    current = {}
    for (path_id, _), exercises in paths.items():
        if path_id not in current:
            pending = [key for key in exercises if status.get(key) in (None, "wrong")]
            if pending:
                current[path_id] = pending
    return current


def _path_next_problems(paths: Dict, status: Dict) -> set:
    """当前阶段首题若是错题，走错题入口，避免再推荐一道新题。"""
    return {exercises[0] for exercises in paths.values() if status.get(exercises[0]) is None}


def _path_blocking_wrong(paths: Dict, wrong_ids: set) -> set:
    """只标记会阻碍当前阶段完成的错题。"""
    return {key for exercises in paths.values() for key in exercises if key in wrong_ids}


# ===== 多路径交叉推荐 =====

_CROSS_LINKS: List[Dict] = [
    # Agent 路径用户 → 推荐 Python 进阶（帮助读懂 agent 代码）
    {"from_path": "agent_mastery", "from_milestone": "a2",
     "suggest_topics": ["python/07_dicts_sets", "python/08_files_exceptions"],
     "reason": "读代码时常见字典和文件操作"},
    {"from_path": "agent_mastery", "from_milestone": "a3",
     "suggest_topics": ["python/06_strings", "python/19_regex"],
     "reason": "写 Spec 时需要处理文本和格式"},
    {"from_path": "agent_mastery", "from_milestone": "a5",
     "suggest_topics": ["python/16_classes_oop"],
     "reason": "理解模块化设计的面向对象基础"},
    # People Analytics 路径用户 → 推荐 Agent 技能（自动化分析流程）
    {"from_path": "people_analytics", "from_milestone": "m3",
     "suggest_topics": ["agent_dev/01_git_basics"],
     "reason": "版本管理保护你的分析脚本"},
    {"from_path": "people_analytics", "from_milestone": "m6",
     "suggest_topics": ["agent_dev/03_spec_writing"],
     "reason": "学会写需求让 AI 帮你生成 SQL"},
    {"from_path": "people_analytics", "from_milestone": "m10",
     "suggest_topics": ["agent_dev/09_decompose", "agent_dev/10_debug_logs"],
     "reason": "让 AI 帮你自动化重复的分析工作"},
    # 统计速成线用户 → 推荐数据处理补充
    {"from_path": "quick_stats", "from_milestone": "s3",
     "suggest_topics": ["python/13_scipy_stats"],
     "reason": "Python 也能跑统计，多一条路"},
    {"from_path": "quick_stats", "from_milestone": "s4",
     "suggest_topics": ["sql/01_select_where", "sql/02_aggregate"],
     "reason": "从数据库取数据比手动导入快得多"},
    # AI 产品试学路径 → 推荐互补工程与分析专题
    {"from_path": "ai_product", "from_milestone": "api_json",
     "suggest_topics": ["python/07_dicts_sets", "python/08_files_exceptions"],
     "reason": "处理接口 JSON 与异常边界的 Python 实操"},
    {"from_path": "ai_product", "from_milestone": "retry_review",
     "suggest_topics": ["sql/11_null_handling", "agent_dev/08_review_pr"],
     "reason": "巩固去重统计与提交验收视角"},
    {"from_path": "ai_product", "from_milestone": "scoring_rubric",
     "suggest_topics": ["agent_dev/07_write_spec", "r/14_sem_basics"],
     "reason": "把量规思路延伸到需求规格与心理测量分析"},
]


def cross_recommend(n: int = 3, dao: Optional[ProgressDAO] = None, *, pause_ai: bool = False) -> List[Dict]:
    """跨路径推荐：根据用户已完成的里程碑，推荐其他路径/语言的互补内容。

    Returns items with extra 'cross_reason' field explaining why.
    """
    if n <= 0:
        return []
    own = dao is None
    d = dao or ProgressDAO()
    try:
        # 统计里程碑必须保留全部应完成题目，离线模式仅影响候选，不降低完成标准。
        full_course = all_problems()
        status = _current_status(d, full_course)
        completed_milestones = _detect_completed_milestones(d, items=full_course, status=status)

        if not completed_milestones:
            return []

        suggestions = {}
        for link in _CROSS_LINKS:
            if (link["from_path"], link["from_milestone"]) in completed_milestones:
                for topic_ref in link["suggest_topics"]:
                    suggestions.setdefault(topic_ref, link["reason"])
        if not suggestions:
            return []

        # 只查有补充建议的专题。旧存档有时仅有复习计划，已到期题仍走复习入口。
        topics = {ref: [] for ref in suggestions}
        for p in _available_problems(pause_ai, full_course):
            ref = f"{p['lang']}/{p['topic_slug']}"
            if ref in topics and (p["lang"], p["problem_id"]) not in status:
                topics[ref].append(p)
        due = _due_reviews_from_state(d, {(p["lang"], p["problem_id"])
                                          for group in topics.values() for p in group})
        candidates = []
        for ref, group in topics.items():
            unseen = (p for p in group if (p["lang"], p["problem_id"]) not in due)
            pick = min(unseen, key=lambda x: x["difficulty"], default=None)
            if pick:
                candidates.append({**pick, "cross_reason": suggestions[ref]})
                if len(candidates) == n:
                    break
        return candidates
    finally:
        if own:
            d.close()


def _detect_completed_milestones(dao: ProgressDAO, *, items=None, status=None) -> set:
    """检测用户已完成哪些路径里程碑。返回 {(path_id, milestone_id), ...}。"""
    if items is None:
        items = all_problems()
    if status is None:
        status = _current_status(dao, items)
    return {key for key, exercises in _path_exercises(items, require_all_selected=True).items()
            if exercises and all(status.get(problem) == "solved" for problem in exercises)}
