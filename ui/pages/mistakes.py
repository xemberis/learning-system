import os
from inspect import signature
from collections import Counter, OrderedDict
from threading import RLock
from typing import NamedTuple

import streamlit as st

from core import loader as content_loader
from core.config import ai_disabled, is_public_deploy
from core.loader import find_problem, load_language

# l930-16（l924-09 遗留 2/l927-44 收口）：到期复习页取数上限单源——
# 三处字面量 50（limit 实参/汇总行文案/打满判据）一并引用，口径不变仅单源化。
RECENT_LIMIT = 50
WRONG_PAGE_SIZE = 20
from core.progress import ProgressDAO, format_local_ts
from ui.components import render_empty_state, render_success_notice
from ui.components import ALL_LANGS, LANG_META, ai_feedback_block, code_highlight_lang, hero, navigate_to_problem, section_title

# find_problem 每次全量线性扫描该语言题库；错题本里每道错题都会调一次。
# 缓存查找结果：100 道错题从 O(M×P) 降为 O(M+P)。
# l923-19＋l1002-70：缓存键第三元是题面 yaml 的 (mtime_ns, size) 指纹 ⇒ 改了题面、下一帧就取新值，
# 不必重启进程；mtime 取不到（题已删、pid 形态不符）时该格退化成旧语义
# （一次写入、进程内不再失效）。陈旧窗口由 2 秒（core/loader 的签名 memo
# TTL）封顶，不再是「进程级永不失效」。详见 tests/test_mistakes_lookup_cache.py。
_LOOKUP_LIMIT = 2048
_problem_lookup_cache = OrderedDict()
_lookup_latest = {}
_lookup_lock = RLock()
_lookup_root = None


def _problem_yaml_stamp(lang: str, pid: str):
    """题面 yaml 的变更指纹 (mtime_ns, size) 二元组；任何一环取不到都返回 None（退化，不抛错）。

    l1002-70（l923-19 遗留升级）：单因子 mtime 存在 `touch -r`/同步盘/zip 解包保留时间戳
    的盲区（改内容不复原时间即不失效）——升 (mtime_ns, size) 二元组后，同尺寸改内容
    （ns 必变）与同 mtime 改尺寸（size 必变）都被抓；「同 mtime 同 size 改内容」仍属
    内容哈希级盲区（刻意不外扩，l923-19 原文）。

    pid 形如 `<lang>/<slug>/<stem>`（core/loader.py 的 `_build_problem` 是单源），
    故题面文件 = 内容根/<lang>/<slug>/<stem>.yaml，直接 stat、不扫全表。
    内容根单源取 core.loader 的默认目录，避免本文件再硬编码一份 content/ 路径。
    """
    parts = pid.split("/")
    if len(parts) != 3 or parts[0] != lang or not all(content_loader.valid_content_component(p) for p in parts):
        return None
    base = content_loader.content_root()
    if not base:
        return None
    try:
        st = os.stat(os.path.join(base, *parts) + ".yaml")
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _drop_stale_entries(key) -> None:
    """按题号定位上一个版本，避免每遇到一道下架题就扫描整张缓存。"""
    previous = _lookup_latest.get(key[:2])
    if previous is not None and previous != key:
        _problem_lookup_cache.pop(previous, None)
    _lookup_latest[key[:2]] = key
    if len(_problem_lookup_cache) > _LOOKUP_LIMIT:
        removed, _ = _problem_lookup_cache.popitem(last=False)
        _lookup_latest.pop(removed[:2], None)


def _lookup_problem(lang: str, pid: str):
    global _lookup_root
    with _lookup_lock:
        root = content_loader.content_root()
        if root != _lookup_root:
            _problem_lookup_cache.clear()
            _lookup_root = root
        if not _problem_lookup_cache:
            _lookup_latest.clear()
        key = (lang, pid, _problem_yaml_stamp(lang, pid))
        if key not in _problem_lookup_cache:
            content_loader.refresh_changed_problem(lang, pid, key[2])
            _problem_lookup_cache[key] = find_problem(lang, pid)
            _drop_stale_entries(key)
        else:
            _problem_lookup_cache.move_to_end(key)
        return _problem_lookup_cache[key]


class ReviewCandidate(NamedTuple):
    lang: str
    topic_slug: str
    problem_id: str
    title: str
    lane: str


def _local_only():
    return ai_disabled() or bool(st.session_state.get("pause_ai"))


def _can_grade(problem, local_only):
    return bool(problem) and not (local_only and getattr(problem, "judge_mode", None) == "ai_open")


def _current_problems(mistakes):
    """按课程一次取出当前错题，避免逐个检查已下架题目的文件。"""
    keys = {(m["lang"], m["problem_id"]) for m in mistakes}
    return {(lang, p.id): (topic, p)
            for lang in {key[0] for key in keys} if lang in ALL_LANGS
            for topic in load_language(lang) for p in topic.problems if (lang, p.id) in keys}


def _due_candidates(dao, scope, local_only):
    """只查现有课程，避免逐页略过大量历史复习记录。"""
    lookup = {(lang, problem.id): (topic, problem)
              for lang in ALL_LANGS if scope is None or lang == scope
              for topic in load_language(lang)
              for problem in topic.problems if _can_grade(problem, local_only)}
    return lookup, dao.current_due_dates(lookup, exclude_wrong=True)


def next_review_problem(dao, queue: str, current: tuple[str, str] | None = None,
                        *, scope: str | None = None, previous_lane: str | None = None,
                        topic_slug: str | None = None, query: str = "") -> ReviewCandidate | None:
    """Pick a current actionable task, alternating lanes only for mixed review."""
    local_only = _local_only()
    lanes = (queue,)
    if queue == "mixed":
        lanes = ("wrong", "due") if previous_lane == "due" else ("due", "wrong")
    for lane in lanes:
        if lane == "wrong":
            rows = dao.mistake_index()
            lookup = _current_problems(rows)
            if query:
                rows = _matching_mistakes(rows, scope, query, lookup=lookup)
            keys = ((row["lang"], row["problem_id"]) for row in rows)
        else:
            lookup, keys = _due_candidates(dao, scope, local_only)
        for lang, pid in keys:
            if (lang, pid) == current or (scope is not None and lang != scope):
                continue
            topic, problem = lookup.get((lang, pid), (None, None))
            if topic and (topic_slug is None or topic.slug == topic_slug) and _can_grade(problem, local_only):
                return ReviewCandidate(lang, topic.slug, pid, problem.title, lane)
    return None


def render_mistakes():
    hero("错题与复习", "集中处理到期复习、错题重做与薄弱专题")

    dao = ProgressDAO()
    try:
        # Display the mixed card first without registering its selector on a single-lane navigation rerun.
        mixed_slot = st.container()
        filters = _render_mistakes_body(dao)
        with mixed_slot:
            _render_mixed_review(dao)
        # 在所有跳转按钮之后注册筛选控件，避免切到练习页后遗留已销毁的输入框。
        if filters:
            slot, languages = filters
            with slot:
                if len(languages) > 1:
                    st.radio("错题课程", ["", *languages], horizontal=True, key="wrong_lang",
                             format_func=lambda item: LANG_META.get(item, {}).get("name", item) if item else "全部课程")
                st.text_input("搜索错题", placeholder="输入题名、专题或题号，可用空格组合关键词",
                              key="wrong_search")
                st.toggle("仅显示当前可重做的题目", key="wrong_available")
    finally:
        dao.close()


def _render_mixed_review(dao: ProgressDAO) -> None:
    if not dao.mistake_index() and not dao.get_due_reviews(limit=1, exclude_wrong=True):
        return
    with st.container(border=True):
        st.markdown("**混合复习**")
        st.caption("交替做一道到期题、一道错题。某类做完后，继续同一范围内剩下的题。")
        options = ["all", *ALL_LANGS]
        selected = st.session_state.get("mixed_review_language", st.session_state.get("mixed_review_scope"))
        if selected not in options:
            selected = "all"
        st.session_state["mixed_review_scope"] = selected
        # Render the scope before the button visually, but don't register a stale page widget on navigation.
        scope_slot = st.container()
        if st.button("开始混合复习 →", key="start_mixed_review"):
            scope = None if selected == "all" else selected
            candidate = next_review_problem(dao, "mixed", scope=scope)
            if candidate is None:
                st.caption("这个范围没有可开始的复习题，试试换一个范围。")
            else:
                navigate_to_problem(candidate.lang, candidate.topic_slug, candidate.problem_id,
                                    review_queue="mixed", review_scope=scope, review_lane=candidate.lane)
        with scope_slot:
            st.selectbox("复习范围", options, index=options.index(selected), key="mixed_review_language",
                         format_func=lambda lang: "全部课程" if lang == "all" else LANG_META[lang]["name"])


def _render_mistakes_body(dao: ProgressDAO):
    return_tab = st.session_state.pop("_review_return_tab", None)
    mistakes = dao.mistake_index()
    # 只有已经翻页或第一页满额时才需要 COUNT。完成最后几题后页数可能缩小，先校正再读。
    page = max(0, int(st.session_state.get("due_review_page", 0)))
    total = dao.get_due_reviews_total(exclude_wrong=True) if page else None
    if total is not None:
        page = min(page, max(0, (total - 1) // RECENT_LIMIT))
        st.session_state["due_review_page"] = page
    if page:
        due_reviews = dao.get_due_reviews(limit=RECENT_LIMIT, exclude_wrong=True, offset=page * RECENT_LIMIT)
    else:
        due_reviews = dao.get_due_reviews(limit=RECENT_LIMIT, exclude_wrong=True)
    overdue_count = len(due_reviews)
    wrong_count = len(mistakes)
    if total is None:
        total = dao.get_due_reviews_total(exclude_wrong=True) if overdue_count == RECENT_LIMIT else overdue_count
    if page:
        st.markdown(f"**错题 {wrong_count} 道 · 本页到期复习 {overdue_count} 道**")
        first = page * RECENT_LIMIT + 1
        st.caption(f"实际到期共 {total} 道 · 当前显示第 {first} 至 {first + overdue_count - 1} 道")
    else:
        st.markdown(f"**错题 {wrong_count} 道 · 最近 {RECENT_LIMIT} 条内到期复习 {overdue_count} 道**")
        if total > overdue_count:
            st.caption(f"实际到期共 {total} 道 · 上面只列出最先到期的 {overdue_count} 道")

    if wrong_count == 0 and overdue_count == 0:
        render_success_notice("没有错题也没有到期复习，做得不错！")
        return

    tab_labels = []
    if overdue_count:
        tab_labels.append(f"到期复习 ({overdue_count} · 至多)")
    if wrong_count:
        tab_labels.append(f"错题重做 ({wrong_count})")
    tab_labels.append("弱项专练")

    # 练习页没有挂载 tabs，返回时按来源恢复；若最后一道已通过，则显示剩余队列。
    # 早期 Streamlit 没有 default 参数，保留原有的首项行为。
    if wrong_count and return_tab in ("wrong", "weak") and "default" in signature(st.tabs).parameters:
        default = tab_labels[-1] if return_tab == "weak" else tab_labels[-2]
        tabs = st.tabs(tab_labels, default=default)
    else:
        tabs = st.tabs(tab_labels)
    tab_idx = 0

    if overdue_count:
        with tabs[tab_idx]:
            if total > RECENT_LIMIT:
                _due_pagination(page, total)
            _render_due_reviews(dao, due_reviews)
        tab_idx += 1

    filters = None
    if wrong_count:
        with tabs[tab_idx]:
            if wrong_count > 1:
                languages = sorted({row["lang"] for row in mistakes})
                filters = st.container(), languages
                # Streamlit removes widget state on page changes. Restore the filter
                # before computing the page, including after a successful retry.
                saved = st.session_state.get("wrong_filter", (None, "", False))
                lang = st.session_state.get("wrong_lang", saved[0])
                if len(languages) == 1 or lang not in languages:
                    lang = None
                if len(languages) > 1 and st.session_state.get("wrong_lang") != (lang or ""):
                    st.session_state["wrong_lang"] = lang or ""
                query = st.session_state.setdefault("wrong_search", saved[1])
                only_available = st.session_state.setdefault("wrong_available", len(saved) > 2 and saved[2])
                shown = _wrong_page(mistakes, lang, query, only_available)
            else:
                st.session_state.pop("wrong_filter", None)
                shown = mistakes
            if shown and not is_public_deploy():
                shown = dao.mistake_page(shown)
            _render_wrong_problems(shown)
        tab_idx += 1

    with tabs[tab_idx]:
        _render_weak_topics(dao, mistakes)
    return filters


def _matching_mistakes(mistakes, lang: str | None, query: str, only_available=False, *, lookup=None):
    """只搜索公开题目信息。粘贴的代码和 AI 反馈不参与匹配。"""
    terms = query.casefold().split()
    local_only = _local_only() if only_available else False
    if lookup is None and (terms or only_available):
        lookup = _current_problems(mistakes)
    matches = []
    for row in mistakes:
        if lang and row["lang"] != lang:
            continue
        if terms or only_available:
            topic, problem = lookup.get((row["lang"], row["problem_id"]), (None, None))
            if only_available and not _can_grade(problem, local_only):
                continue
        if terms:
            text = " ".join((row["lang"], LANG_META.get(row["lang"], {}).get("name", ""),
                             row["problem_id"], topic.title if topic else "",
                             problem.title if problem else "")).casefold()
            if not all(term in text for term in terms):
                continue
        matches.append(row)
    return matches


def _wrong_page(mistakes, lang: str | None, query: str, only_available: bool = False):
    matches = _matching_mistakes(mistakes, lang, query, only_available)
    criteria = (lang, query, only_available)
    if st.session_state.get("wrong_filter") != criteria:
        st.session_state["wrong_filter"] = criteria
        st.session_state["wrong_page"] = 0
    if not matches:
        st.caption("没有匹配的错题，请清空关键词或调整筛选条件。")
        return []
    pages = (len(matches) + WRONG_PAGE_SIZE - 1) // WRONG_PAGE_SIZE
    page = min(pages - 1, max(0, st.session_state.get("wrong_page", 0)))
    st.session_state["wrong_page"] = page
    if pages > 1:
        previous, info, following = st.columns([2, 3, 2])
        with previous:
            if st.button("上一页", key="wrong_previous", disabled=page == 0, use_container_width=True):
                st.session_state["wrong_page"] = page - 1
                st.rerun()
        with info:
            st.caption(f"共 {len(matches)} 道 · 第 {page + 1} / {pages} 页")
        with following:
            if st.button("下一页", key="wrong_next", disabled=page + 1 >= pages, use_container_width=True):
                st.session_state["wrong_page"] = page + 1
                st.rerun()
    elif len(matches) != len(mistakes):
        st.caption(f"找到 {len(matches)} 道错题")
    return matches[page * WRONG_PAGE_SIZE:(page + 1) * WRONG_PAGE_SIZE]


def _due_pagination(page: int, total: int):
    pages = (total + RECENT_LIMIT - 1) // RECENT_LIMIT
    before, info, after = st.columns([2, 3, 2])
    with before:
        if st.button("上一页", key="review_previous_page", disabled=page == 0, use_container_width=True):
            st.session_state["due_review_page"] = max(0, page - 1)
            st.rerun()
    with info:
        st.caption(f"第 {page + 1} / {pages} 页，每页最多 {RECENT_LIMIT} 道")
    with after:
        if st.button("下一页", key="review_next_page", disabled=page + 1 >= pages, use_container_width=True):
            st.session_state["due_review_page"] = min(pages - 1, page + 1)
            st.rerun()


def _render_due_reviews(dao, reviews):
    section_title("到期复习")
    lookup, dates = _due_candidates(dao, None, _local_only())
    count = len(dates)
    if count:
        lang, pid = next(iter(dates))
        topic, problem = lookup[(lang, pid)]
        st.caption(f"所有页面中有 {count} 道可以开始复习，优先「{problem.title}」。")
        if st.button("从最早到期的可练题开始 →", key="start_due_review"):
            navigate_to_problem(lang, topic.slug, pid, review_queue="due")
    else:
        st.caption("当前没有可判题的到期练习。下方保留旧题记录和需要 AI 判题的开放题。")
    for r in reviews:
        meta = LANG_META.get(r["lang"], {"name": r["lang"], "icon": "·"})
        topic_obj, problem_obj = _lookup_problem(r["lang"], r["problem_id"])
        title = problem_obj.title if problem_obj else r["problem_id"]
        with st.container(border=True):
            col_l, col_r = st.columns([4, 1])
            with col_l:
                st.markdown(f"**{meta['icon']} {meta['name']} · {title}**")
                days_overdue = ""
                if r.get("next_due_date"):
                    from datetime import date
                    delta = (date.today() - date.fromisoformat(r["next_due_date"])).days
                    if delta > 0:
                        days_overdue = f" · 逾期 {delta} 天"
                st.caption(f"复习间隔 {r.get('interval_days', '?')} 天{days_overdue}")
            with col_r:
                missing = not (topic_obj and problem_obj)
                if st.button("复习 →", key=f"review_{r['lang']}_{r['problem_id']}",
                             type="primary", use_container_width=True,
                             disabled=missing):
                    navigate_to_problem(r["lang"], topic_obj.slug, r["problem_id"], review_queue="due")
            if missing:
                st.caption("该题已不在题库中，可以忽略。")


# l1002-69（l922-119 遗留清理）：dao 死形参移除——函数体只读 mistakes（k921 系缓存重构后不再触 DAO），
# 前置桩语义同步退役（tests/test_mistakes_lookup_cache.py 的 _Dao 改为显式 None 传入形态）。
def _render_wrong_problems(mistakes):
    section_title("错题重做")
    st.caption("做错的题在这里汇总，重做通过后就能移除。")
    occurrences = Counter(m["problem_id"] for m in mistakes)
    scope, query = st.session_state.get("wrong_filter", (None, ""))[:2]
    for m in mistakes:
        meta = LANG_META.get(m["lang"], {"name": m["lang"], "icon": "·"})
        topic_obj, problem_obj = _lookup_problem(m["lang"], m["problem_id"])
        title = problem_obj.title if problem_obj else m["problem_id"]
        with st.container(border=True):
            col_l, col_r = st.columns([4, 1])
            with col_l:
                st.markdown(f"**{meta['icon']} {meta['name']} · {title}**")
                st.caption(f"上次提交：{format_local_ts(m['ts'])}")
            with col_r:
                missing = not (topic_obj and problem_obj)
                redo_id = m["problem_id"] if occurrences[m["problem_id"]] == 1 else (m["lang"], m["problem_id"])
                if st.button("再做 →", key=f"redo_{redo_id}",
                             type="primary", use_container_width=True,
                             disabled=missing):
                    navigate_to_problem(m["lang"], topic_obj.slug, m["problem_id"], review_queue="wrong",
                                        review_scope=scope, review_query=query)
            if missing:
                st.caption("该题已不在题库中，可以忽略。")
            if is_public_deploy():
                continue
            with st.expander("上次代码与点评"):
                st.code(m["code"], language=code_highlight_lang(m["lang"]))
                if m["ai_feedback"]:
                    ai_feedback_block(m["ai_feedback"])
                if not missing and m["code"].strip() and st.button(
                    "带上这次提交去重做 →", key=f"redo_from_attempt_{m['lang']}_{m['problem_id']}"
                ):
                    navigate_to_problem(m["lang"], topic_obj.slug, m["problem_id"],
                                        review_queue="wrong", previous_submission=m["code"],
                                        review_scope=scope, review_query=query)


def _render_weak_topics(dao, mistakes):
    section_title("弱项专练")
    st.caption("从最近做错的题开始。每次通过后，继续本专题的下一道错题。")
    lookup = _current_problems(mistakes)
    if lookup:
        _render_repeated_misses(dao, lookup)

    topic_stats = {}
    local_only = _local_only()
    for m in mistakes:
        topic_obj, problem = lookup.get((m["lang"], m["problem_id"]), (None, None))
        if topic_obj:
            key = (m["lang"], topic_obj.slug)
            group = topic_stats.setdefault(key, {"topic": topic_obj, "first": problem, "count": 0, "next": None})
            group["count"] += 1
            if group["next"] is None and _can_grade(problem, local_only):
                group["next"] = problem

    if not topic_stats:
        render_empty_state("暂无可分组的弱项", "再多积累几道错题，智能分组会自动出现")
        return

    sorted_topics = sorted(topic_stats.items(), key=lambda item: -item[1]["count"])
    for (lang, slug), group in sorted_topics:
        topic = group["topic"]
        can_grade = group["next"] is not None
        first = group["next"] or group["first"]
        meta = LANG_META.get(lang, {"name": lang, "icon": "·"})
        with st.container(border=True):
            col_l, col_r = st.columns([4, 1])
            with col_l:
                st.markdown(f"**{meta['icon']} {meta['name']} · {topic.title}**")
                hint = f"从「{first.title}」开始" if can_grade else "开放题需要 AI 判题，可先阅读学习内容"
                st.caption(f"{group['count']} 道错题 · {hint}")
            with col_r:
                label = "练习 →" if can_grade else "先学习 →"
                if st.button(label, key=f"weak_{lang}_{slug}", use_container_width=True):
                    navigate_to_problem(lang, slug, first.id, review_queue="wrong", review_scope=lang,
                                        review_topic=slug, open_lesson=not can_grade)


def _render_repeated_misses(dao: ProgressDAO, lookup) -> None:
    items = []
    for row in dao.repeated_mistakes(lookup):
        lang, pid = row["lang"], row["problem_id"]
        topic, problem = lookup[(lang, pid)]
        if topic and problem:
            items.append((lang, pid, topic, problem.title, row["misses"]))
            if len(items) == 4:
                break
    if not items:
        return
    with st.container(border=True):
        st.markdown("**反复卡住**")
        st.caption("只看目前仍待改的题；通过后重新计数。")
        for lang, pid, topic, title, misses in items:
            st.caption(f"{title} · {topic.title} · 连续未通过 {misses} 次")
            has_lesson = bool((topic.lesson_md or "").strip())
            label = "看讲解并重做 →" if has_lesson else "重做这道题 →"
            if st.button(label, key=f"stuck_{lang}_{pid}"):
                navigate_to_problem(lang, topic.slug, pid, review_queue="wrong", open_lesson=has_lesson)
