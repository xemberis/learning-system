"""Achievement system: badges, streaks, milestones."""
import json
import logging
from dataclasses import dataclass
from typing import Dict, List, Optional

from core.progress import ProgressDAO

logger = logging.getLogger(__name__)


@dataclass
class Achievement:
    id: str
    title: str
    icon: str
    description: str
    category: str  # streak, language, path, special


ACHIEVEMENTS: List[Achievement] = [
    # Streak achievements
    Achievement("streak_3", "初露锋芒", "🔥", "连续打卡 3 天", "streak"),
    Achievement("streak_7", "一周不辍", "⚡", "连续打卡 7 天", "streak"),
    Achievement("streak_14", "半月坚持", "💪", "连续打卡 14 天", "streak"),
    Achievement("streak_30", "月度达人", "🏆", "连续打卡 30 天", "streak"),
    # Submission milestones
    Achievement("first_solve", "初窥门径", "🌱", "第一次通过一道题", "special"),
    Achievement("solve_10", "渐入佳境", "📗", "累计通过 10 道题", "special"),
    Achievement("solve_50", "半百突破", "📘", "累计通过 50 道题", "special"),
    Achievement("solve_100", "百题斩将", "📕", "累计通过 100 道题", "special"),
    Achievement("solve_200", "双百勇士", "🎖️", "累计通过 200 道题", "special"),
    # Language achievements
    Achievement("python_first", "Python 启程", "🐍", "通过第一道 Python 题", "language"),
    Achievement("sql_first", "SQL 起步", "🗃️", "通过第一道 SQL 题", "language"),
    Achievement("r_first", "R 入门", "📊", "通过第一道 R 题", "language"),
    Achievement("agent_first", "Agent 觉醒", "🤖", "通过第一道 Agent 开发题", "language"),
    Achievement("python_half", "Python 过半", "🐍", "完成 Python 题库 50%", "language"),
    Achievement("sql_half", "SQL 过半", "🗃️", "完成 SQL 题库 50%", "language"),
    Achievement("agent_half", "Agent 过半", "🤖", "完成 Agent 开发题库 50%", "language"),
    # Path achievements
    Achievement("path_first_milestone", "里程碑之始", "🏁", "完成任意一个路径里程碑", "path"),
    Achievement("path_agent_done", "Agent 指挥官", "🎯", "完成 Agent 指挥主线全部里程碑", "path"),
    Achievement("path_pa_done", "数据分析师", "📈", "完成 People Analytics 主线全部里程碑", "path"),
    # Special
    Achievement("no_mistakes", "完美主义", "✨", "清空所有错题", "special"),
    Achievement("multi_lang", "多面手", "🌍", "在 3 种以上语言中各通过至少 1 题", "special"),
]

_ACHIEVEMENT_MAP: Dict[str, Achievement] = {a.id: a for a in ACHIEVEMENTS}
EARNED_BADGES_KEY = "achievements_earned"


def get_achievement(aid: str) -> Optional[Achievement]:
    return _ACHIEVEMENT_MAP.get(aid)


def _half_progress(dao: ProgressDAO, lang: str) -> float:
    """旧题仍计入历史累计。课程半程只核对当前题号，奇数题库向上取整。"""
    from core.loader import load_language
    ids = {problem.id for topic in load_language(lang) for problem in topic.problems}
    if not ids:
        return 0.0
    solved = sum(value == "solved" for value in dao.statuses_for(lang, ids).values())
    return min(1.0, solved / ((len(ids) + 1) // 2))


def _has_mistakes(summary: Dict) -> bool:
    return any(row.get("wrong", 0) > 0 for row in summary.values())


def check_achievements(dao: ProgressDAO) -> List[str]:
    """Check all achievements and return newly earned IDs."""
    earned = _get_earned(dao)
    newly = []

    # Streak checks
    streak = dao.daily_streak()
    for threshold, aid in [(3, "streak_3"), (7, "streak_7"), (14, "streak_14"), (30, "streak_30")]:
        if streak >= threshold and aid not in earned:
            newly.append(aid)

    # Solve count checks
    summary = dao.summary_by_lang()
    total_solved = sum(s.get("solved", 0) for s in summary.values())
    for threshold, aid in [(1, "first_solve"), (10, "solve_10"), (50, "solve_50"),
                           (100, "solve_100"), (200, "solve_200")]:
        if total_solved >= threshold and aid not in earned:
            newly.append(aid)

    # Language first solve
    lang_map = {
        "python": "python_first", "sql": "sql_first",
        "r": "r_first", "agent_dev": "agent_first",
    }
    for lang, aid in lang_map.items():
        if summary.get(lang, {}).get("solved", 0) >= 1 and aid not in earned:
            newly.append(aid)

    # Language half completion
    half_map = {"python": "python_half", "sql": "sql_half", "agent_dev": "agent_half"}
    for lang, aid in half_map.items():
        if aid in earned:
            continue
        if _half_progress(dao, lang) >= 1:
            newly.append(aid)

    # Multi-language
    if "multi_lang" not in earned:
        langs_with_solve = sum(1 for s in summary.values() if s.get("solved", 0) >= 1)
        if langs_with_solve >= 3:
            newly.append("multi_lang")

    # No mistakes
    if "no_mistakes" not in earned:
        if total_solved >= 10 and not _has_mistakes(summary):
            newly.append("no_mistakes")

    # Path milestones
    if "path_first_milestone" not in earned or "path_agent_done" not in earned or "path_pa_done" not in earned:
        from core.paths import load_all_paths, milestone_topic_keys, resolve_milestone_exercises
        from core.loader import load_language as _load_lang
        paths = load_all_paths()
        try:
            status_snapshot = dao.all_problems_status()
        except AttributeError:
            status_snapshot = None
        lang_cache = {}
        any_milestone_done = False
        for p in paths:
            all_done = bool(p.milestones)
            for m in p.milestones:
                inventory = {}
                for lang_id, topic_slug in milestone_topic_keys(m):
                    if lang_id not in lang_cache:
                        lang_cache[lang_id] = {t.slug: t for t in _load_lang(lang_id)}
                    t = lang_cache[lang_id].get(topic_slug)
                    if t is not None:
                        inventory[lang_id, topic_slug] = [(lang_id, prob.id) for prob in t.problems]
                chosen, missing = resolve_milestone_exercises(m, inventory)
                topic_problems = [{"lang": lang_id, "problem_id": pid} for lang_id, pid in chosen]
                if not topic_problems or missing:
                    all_done = False
                    continue
                if status_snapshot is not None:
                    try:
                        progress = dao.milestone_progress(topic_problems, status=status_snapshot)
                    except TypeError:
                        progress = dao.milestone_progress(topic_problems)
                else:
                    progress = dao.milestone_progress(topic_problems)
                if progress["pct"] >= 1.0:
                    any_milestone_done = True
                else:
                    all_done = False

            if all_done and p.id == "agent_mastery" and "path_agent_done" not in earned:
                newly.append("path_agent_done")
            if all_done and p.id == "people_analytics" and "path_pa_done" not in earned:
                newly.append("path_pa_done")

        if any_milestone_done and "path_first_milestone" not in earned:
            newly.append("path_first_milestone")

    # Only the dashboard that actually added an ID may announce it.
    newly = _claim_earned(dao, newly)
    for aid in newly:
        try:
            dao.emit_event("achievement_unlocked", payload={"achievement_id": aid})
        except Exception:
            logger.debug("achievements: 解锁事件上报失败（不影响成就发放）", exc_info=True)

    return newly


def get_all_earned(dao: ProgressDAO) -> List[Achievement]:
    """Return all earned achievements as Achievement objects."""
    earned = _get_earned(dao)
    return [_ACHIEVEMENT_MAP[aid] for aid in earned if aid in _ACHIEVEMENT_MAP]


def get_progress_summary(dao: ProgressDAO) -> Dict:
    """Return achievement progress summary."""
    earned = _get_earned(dao)
    total = len(ACHIEVEMENTS)
    count = len(earned.intersection(_ACHIEVEMENT_MAP))
    return {"earned": count, "total": total, "pct": count / total if total else 0}


def get_all_with_state(dao: ProgressDAO) -> List[Dict]:
    """Return all achievements with state: earned / approaching / locked.

    approaching = progress >= 50% of the trigger threshold.
    """
    earned_ids = _get_earned(dao)
    summary = dao.summary_by_lang()
    total_solved = sum(s.get("solved", 0) for s in summary.values())
    streak = dao.daily_streak()
    langs_with_solve = sum(1 for s in summary.values() if s.get("solved", 0) >= 1)

    results = []
    for a in ACHIEVEMENTS:
        if a.id in earned_ids:
            results.append({"achievement": a, "state": "earned", "progress": 1.0})
            continue

        if a.id.endswith("_half"):
            lang = "agent_dev" if a.id == "agent_half" else a.id.removesuffix("_half")
            pct = _half_progress(dao, lang)
        else:
            pct = _estimate_progress(a, total_solved, streak, langs_with_solve, summary)
        state = "approaching" if pct >= 0.5 else "locked"
        results.append({"achievement": a, "state": state, "progress": pct})
    return results


def _estimate_progress(a, total_solved: int, streak: int, langs_count: int,
                       summary: Dict) -> float:
    """Estimate progress toward an achievement as 0.0-1.0."""
    thresholds = {
        "streak_3": (streak, 3), "streak_7": (streak, 7),
        "streak_14": (streak, 14), "streak_30": (streak, 30),
        "first_solve": (total_solved, 1), "solve_10": (total_solved, 10),
        "solve_50": (total_solved, 50), "solve_100": (total_solved, 100),
        "solve_200": (total_solved, 200),
        "multi_lang": (langs_count, 3),
    }
    if a.id in thresholds:
        current, target = thresholds[a.id]
        return min(1.0, current / target) if target > 0 else 0.0

    lang_first = {"python_first": "python", "sql_first": "sql",
                  "r_first": "r", "agent_first": "agent_dev"}
    if a.id in lang_first:
        solved = summary.get(lang_first[a.id], {}).get("solved", 0)
        return 1.0 if solved >= 1 else 0.0

    return 0.0


def _split_legacy(raw: str) -> set:
    """旧格式（l923-04 之前的裸逗号串）一次性兼容读：按逗号拆并**过滤空段**。

    旧实现 ``set(raw.split(","))`` 不过滤空段 ⇒ 值为 ``"a,,b"`` / ``","`` 时会产出
    幽灵成就 id ``""``（它不在 _ACHIEVEMENT_MAP 里，却会占掉集合位、被 get_progress_summary 计数）。
    """
    return {seg for seg in raw.split(",") if seg}


def _get_earned(dao: ProgressDAO) -> set:
    """读已解锁成就 id 集合。

    现役存储格式：JSON 数组（``_mark_earned`` 写 ``json.dumps(sorted(...))``）。
    兼容读：存量库里可能是旧裸逗号串 ⇒ 不以 ``[`` 开头的一律走 ``_split_legacy``；
    下次有新成就时将整份集合以 JSON 回写，旧值随写随升级。
    JSON 里非字符串或空串的条目一律丢弃（写侧只产出非空字符串，出现即脏数据）。
    """
    return _decode_earned(dao.get_meta(EARNED_BADGES_KEY, ""))


def _decode_earned(raw) -> set:
    if not isinstance(raw, str) or not raw:
        # 非字符串（含测试替身里 get_meta 返回的 MagicMock）沿用旧行为：视作"没有成就"
        return set()
    text = raw.strip()
    if text.startswith("["):
        try:
            data = json.loads(text)
        except ValueError:
            logger.warning("achievements: meta 里的 JSON 数组解析失败，退回逗号解析: %r", raw)
            return _split_legacy(raw)
        if isinstance(data, list):
            return {item for item in data if isinstance(item, str) and item.strip()}
    return _split_legacy(raw)


def _mark_earned(dao: ProgressDAO, aid: str) -> None:
    _claim_earned(dao, [aid])


def merge_earned_badges(local, incoming) -> str:
    """Combine all recorded unlocks, including legacy comma-separated values."""
    return json.dumps(sorted(_decode_earned(local) | _decode_earned(incoming)))


def _claim_earned(dao: ProgressDAO, candidates: List[str]) -> List[str]:
    """Merge an entire dashboard result without losing another window's badges."""
    if not candidates:
        return []
    key = EARNED_BADGES_KEY
    ordered = list(dict.fromkeys(candidates))
    raw = dao.get_meta(key)
    while True:
        earned = _decode_earned(raw)
        unlocked = [aid for aid in ordered if aid not in earned]
        if not unlocked:
            return []
        updated = json.dumps(sorted(earned.union(unlocked)))
        if dao.compare_and_set_meta(key, raw, updated):
            return unlocked
        # Retry a real concurrent change, but never spin on an ignored write.
        current = dao.get_meta(key)
        if current == raw:
            raise RuntimeError("成就保存未生效，请重试。")
        raw = current
