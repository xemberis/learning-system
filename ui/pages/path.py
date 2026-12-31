"""Learning path UI — shows milestones, progress, and navigation."""

import logging

import streamlit as st

from core.config import ai_disabled
from core.loader import find_problem, load_language
from core.paths import (
    LearningPath, Milestone, get_milestone_topics_flat, load_all_paths, load_path,
    milestone_topic_keys, resolve_milestone_exercises,
)
from core.progress import ProgressDAO
from ui.components import render_empty_state, render_error_notice, render_info_notice, render_success_notice
from ui.components import LANG_META, hero, navigate_to_problem

logger = logging.getLogger(__name__)



def _cached_load_language(lang: str):
    # loader 已按文件签名缓存。额外缓存 5 分钟会让路径和练习页显示不同题库。
    return load_language(lang)


def render_path_list():
    """Render the path selection page."""
    hero("学习路径", "按阶段推进，每次只关注一个清晰的里程碑")

    paths = load_all_paths()
    if not paths:
        render_empty_state("暂无学习路径定义", "做完题目或导入内容后，路径会自动出现在这里")
        return

    dao = ProgressDAO()
    try:
        _render_diagnostic_prompt(dao)
        for p in paths:
            _render_path_card(p, dao)
    finally:
        dao.close()

    st.markdown("---")
    st.caption("也可以从侧栏「按语言刷题」自由练习，不受路径约束。")


def _render_diagnostic_prompt(dao: ProgressDAO):
    """首次用户显示诊断入口；老用户显示诊断结果摘要。"""
    from core.config import is_public_deploy
    from core.diagnostic import get_diagnostic_result
    from ui.pages.diagnostic import SESSION_RESULT_KEY
    result = st.session_state.get(SESSION_RESULT_KEY) if is_public_deploy() else get_diagnostic_result(dao)
    if result:
        rec = result["recommendation"]
        render_success_notice(f"📋 诊断推荐：{rec['message']}")
        if st.button("查看诊断与逐题解析", key="path_diagnostic_review"):
            st.session_state.route = "diagnostic"
            st.rerun()
    else:
        with st.container(border=True):
            st.markdown("**不确定从哪开始？** 做个 2 分钟诊断，帮你找到最适合的路径。")
            if st.button("开始诊断", type="primary"):
                st.session_state.route = "diagnostic"
                st.rerun()


def _render_path_card(path: LearningPath, dao: ProgressDAO):
    """Render a single path as an expandable card."""
    total_problems, solved_problems = _path_overall_progress(path, dao)
    pct = solved_problems / total_problems if total_problems else 0

    has_missing = any(_missing_selected_ids(m, _get_milestone_problems(m))
                      for m in path.milestones if m.problem_ids)
    status_emoji = "⚠️" if has_missing else ("✅" if pct >= 1.0 else ("🔄" if pct > 0 else "⬜"))

    with st.container(border=True):
        col1, col2 = st.columns([4, 1])
        with col1:
            st.markdown(f"### {path.icon} {path.title}")
            st.caption(f"{path.subtitle} · 预计 {path.estimated_hours}h · {len(path.milestones)} 个里程碑")
        with col2:
            st.markdown(f"**{status_emoji} {solved_problems}/{total_problems}**")

        if total_problems:
            st.progress(pct, text=f"总进度 {solved_problems}/{total_problems} 题")
        if has_missing:
            st.caption("部分题目暂不可用。进入路径可查看题号。")

        if st.button(f"进入 {path.title}", key=f"enter_path_{path.id}", use_container_width=True):
            st.session_state.route = "path_detail"
            st.session_state.selected_path_id = path.id
            st.rerun()

def render_path_detail():
    """Render a single path's milestone list with progress."""
    path_id = st.session_state.get("selected_path_id")
    if not path_id:
        st.session_state.route = "paths"
        st.rerun()
        return

    path = load_path(path_id)
    if not path:
        render_error_notice(
            "路径不存在",
            reason=f"path_id={path_id} 不在路径表中",
            next_action="回到主页重新进入，或重新生成学习路径",
        )
        return

    if st.button("← 返回路径列表", use_container_width=False):
        st.session_state.route = "paths"
        st.rerun()

    hero(f"{path.icon} {path.title}", path.subtitle)

    dao = ProgressDAO()
    try:
        _emit_path_started(dao, path_id)
        for i, milestone in enumerate(path.milestones):
            _render_milestone(path, milestone, i, dao)
        if path.optional_problem_ids:
            with st.expander("补基础 · 选练题"):
                st.caption("按需练习。这里的作答会保留在原课程，路径进度只统计上方试学必做题。")
                _render_selected_exercise_links(path.optional_problem_ids, f"{path.id}_optional")
    finally:
        dao.close()


def _render_milestone(path: LearningPath, milestone: Milestone, idx: int, dao: ProgressDAO):
    """Render a single milestone with its progress and topics."""
    topic_problems = _get_milestone_problems(milestone)
    progress = dao.milestone_progress(topic_problems)
    missing = _missing_selected_ids(milestone, topic_problems)

    is_complete = progress["pct"] >= 1.0 and not missing
    is_started = progress["pct"] > 0
    status_icon = "⚠️" if missing else ("✅" if is_complete else ("🔄" if is_started else f"**{idx + 1}**"))

    if is_complete:
        _emit_milestone_completed(dao, path.id, milestone.id)

    prereqs_met = _check_prereqs(path, milestone, dao)

    # 诊断推荐跳转时定位到指定里程碑（默认展开它）
    focus_id = st.session_state.get("selected_milestone_id", "")
    if focus_id == milestone.id:
        st.session_state.pop("selected_milestone_id", None)  # 一次性定位，下次进入恢复正常
    with st.expander(
        f"{status_icon} {milestone.title} — {progress['solved']}/{progress['total']} 题 · ~{milestone.estimated_hours}h",
        expanded=(focus_id == milestone.id) or (not is_complete and prereqs_met),
    ):
        st.markdown(milestone.description)

        if not prereqs_met:
            prereq_names = [m.title for m in path.milestones if m.id in milestone.prereqs]
            render_info_notice(f"建议先完成：{', '.join(prereq_names)}（可跳过）")

        if progress["total"]:
            st.progress(progress["pct"])
        if missing:
            st.warning("以下题目暂不可用，请检查路径配置。")
            for pid in missing:
                st.code(pid, language=None)
        if topic_problems and not is_complete:
            _render_milestone_next(dao, path.id, milestone.id, topic_problems)

        if milestone.topics:
            st.markdown("**包含的知识点**")
        topics_by_lang = {}
        for lang, topic_slug in get_milestone_topics_flat(milestone):
            topics_by_lang.setdefault(lang, []).append(topic_slug)

        for lang, slugs in topics_by_lang.items():
            course = LANG_META.get(lang, {}).get("name", lang)
            try:
                topics = {topic.slug: topic for topic in _cached_load_language(lang)}
            except OSError:
                topics = {}
            for slug in slugs:
                topic = topics.get(slug)
                if not topic or not topic.problems:
                    st.caption(f"{course} · {topic.title if topic else slug}（暂无练习）")
                    continue
                if st.button(f"{course} · {topic.title} →", key=f"goto_{path.id}_{milestone.id}_{lang}_{slug}"):
                    navigate_to_problem(lang, slug, topic.problems[0].id,
                                        return_to="path_detail", milestone_id=milestone.id)

        if milestone.problem_ids:
            st.markdown("**精选练习**")
            _render_selected_exercise_links(
                [pid for pid in milestone.problem_ids if pid not in missing],
                f"{path.id}_{milestone.id}", milestone.id,
            )

        if milestone.graduation_project:
            st.markdown(f"**毕业项目：** {milestone.graduation_project}")


def _render_milestone_next(dao, path_id: str, milestone_id: str, problems: list[dict]) -> None:
    """Use the same ordered exercises and progress as the milestone counter."""
    statuses = dao.all_problems_status()
    local_only = ai_disabled() or bool(st.session_state.get("pause_ai"))
    open_topics = []
    for row in problems:
        lang, pid = row["lang"], row["problem_id"]
        status = statuses.get((lang, pid))
        if status == "solved":
            continue
        topic, problem = find_problem(lang, pid)
        if not topic or not problem:
            continue
        if local_only and problem.judge_mode == "ai_open":
            open_topics.append((lang, topic.slug, pid))
            continue
        st.caption(f"下一题：{problem.title} · {'上次未通过' if status == 'wrong' else '尚未作答'}")
        label = "重做这道题 →" if status == "wrong" else "开始下一题 →"
        if st.button(label, type="primary", key=f"milestone_next_{path_id}_{milestone_id}_{lang}_{pid}"):
            navigate_to_problem(lang, topic.slug, pid, return_to="path_detail", milestone_id=milestone_id)
        return
    if open_topics:
        st.caption(f"还剩 {len(open_topics)} 道开放题需要 AI 评分。可以先看讲义、保存草稿，恢复 AI 后再提交。")
        if st.button("先看开放题讲义 →", key=f"milestone_read_{path_id}_{milestone_id}"):
            navigate_to_problem(*open_topics[0], open_lesson=True, return_to="path_detail", milestone_id=milestone_id)


def render_selected_path_continuation(dao: ProgressDAO, target) -> bool:
    """Offer the next selected path exercise after a successful submission."""
    if target.route != "path_detail" or not target.milestone_id:
        return False
    path = load_path(st.session_state.get("selected_path_id", ""))
    if not path:
        return False
    milestone = next((m for m in path.milestones if m.id == target.milestone_id), None)
    if not milestone or not milestone.problem_ids:
        return False
    problems = _get_milestone_problems(milestone)
    _render_milestone_next(dao, path.id, milestone.id, problems)
    if dao.milestone_progress(problems)["pct"] >= 1.0:
        st.caption("本里程碑现有练习均已通过，可返回路径查看后续内容。")
    return True


def _render_selected_exercise_links(problem_ids: list[str], prefix: str, milestone_id=None):
    for pid in problem_ids:
        lang, _, _ = pid.split("/", 2)
        topic, problem = find_problem(lang, pid)
        if not topic or not problem:
            st.caption(f"{pid}（暂不可用）")
            continue
        course = LANG_META.get(lang, {}).get("name", lang)
        if st.button(f"{course} · {problem.title} →", key=f"path_problem_{prefix}_{pid}"):
            navigate_to_problem(lang, topic.slug, pid, return_to="path_detail", milestone_id=milestone_id)


def _missing_selected_ids(milestone: Milestone, problems: list[dict]) -> list[str]:
    available = {p["problem_id"] for p in problems}
    return [pid for pid in getattr(milestone, "problem_ids", ()) if pid not in available]


def _get_milestone_problems(milestone: Milestone):
    """Get all problems in a milestone as [{lang, problem_id}, ...]"""
    topics_by_lang = {}
    inventory = {}
    for lang, topic_slug in milestone_topic_keys(milestone):
        try:
            if lang not in topics_by_lang:
                topics_by_lang[lang] = {t.slug: t for t in _cached_load_language(lang)}
        except (FileNotFoundError, OSError):
            topics_by_lang[lang] = {}
            continue
        topic = topics_by_lang[lang].get(topic_slug)
        if topic:
            inventory[(lang, topic_slug)] = [(lang, p.id) for p in topic.problems]
    exercises, _ = resolve_milestone_exercises(milestone, inventory)
    return [{"lang": lang, "problem_id": pid} for lang, pid in exercises]


def _check_prereqs(path: LearningPath, milestone: Milestone, dao: ProgressDAO) -> bool:
    """Check if all prerequisite milestones are complete."""
    if not milestone.prereqs:
        return True
    for prereq_id in milestone.prereqs:
        prereq_m = next((m for m in path.milestones if m.id == prereq_id), None)
        if prereq_m:
            problems = _get_milestone_problems(prereq_m)
            progress = dao.milestone_progress(problems)
            if progress["pct"] < 1.0 or _missing_selected_ids(prereq_m, problems):
                return False
    return True


def _path_overall_progress(path: LearningPath, dao: ProgressDAO):
    """里程碑可以复用专题，整条路径按课程和题号只计一次。"""
    unique = {(p["lang"], p["problem_id"]): p
              for m in path.milestones for p in _get_milestone_problems(m)}
    progress = dao.milestone_progress(list(unique.values()))
    return progress["total"], progress["solved"]


def _emit_path_started(dao: ProgressDAO, path_id: str):
    """Emit path_started once per path (dedup via meta table)."""
    key = f"path_started:{path_id}"
    if dao.get_meta(key):
        return
    try:
        dao.emit_event("path_started", path_id=path_id, once_per_path=True)
    except Exception:  # l930-01：埋点失败不炸整页（甲案 per-item 守卫）
        logger.exception("path_started 埋点失败 path_id=%s", path_id)
        return


def _emit_milestone_completed(dao: ProgressDAO, path_id: str, milestone_id: str):
    """Emit path_milestone_completed once per milestone (dedup via meta table)."""
    key = f"milestone_done:{path_id}:{milestone_id}"
    if dao.get_meta(key):
        return
    try:
        dao.emit_event("path_milestone_completed", path_id=path_id, milestone_id=milestone_id,
                       once_per_path=True)
    except Exception:  # l930-01：埋点失败不炸整页（甲案 per-item 守卫）
        logger.exception("path_milestone_completed 埋点失败 path_id=%s milestone_id=%s", path_id, milestone_id)
        return
