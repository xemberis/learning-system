"""本地课程检索与手动草稿入口。"""
import logging
import sqlite3

import streamlit as st

from core.catalog import catalog_results
from core.config import is_public_deploy
from core.loader import load_language
from core.progress import ProgressDAO, format_local_ts
from ui.components import (ALL_LANGS, LANG_META, hero, navigate_to_problem, render_empty_state,
                           render_notice)

logger = logging.getLogger(__name__)
PAGE_SIZE = 12
STATUSES = {"全部题目": "all", "未尝试": "unseen", "待改": "wrong", "已通过": "solved"}


def render_catalog():
    private = not is_public_deploy()
    hero("找题与草稿" if private else "查找练习",
         "搜索题名、专题、标签、题号或题面。多个词用空格分隔，所有词都会参与匹配。")
    if st.button("← 返回首页", key="catalog_home"):
        st.session_state.route = "home"
        st.rerun()
    dao = ProgressDAO()
    try:
        _render_catalog(dao, private)
    except sqlite3.Error:
        logger.warning("catalog data unavailable", exc_info=True)
        render_notice("暂时无法读取学习记录，已保存的内容不会被改动。")
        if st.button("重新加载", key="catalog_retry"):
            st.rerun()
    finally:
        dao.close()


def _reset_filters():
    for key in ("catalog_query", "catalog_lang", "catalog_state", "catalog_local",
                "_catalog_filters", "_catalog_page"):
        st.session_state.pop(key, None)


def _render_catalog(dao, private):
    drafts = dao.editor_draft_dates() if private else {}
    states = dict(STATUSES)
    if private:
        states["本机草稿"] = "draft"
    languages = {"全部课程": "", **{LANG_META[lang]["name"]: lang for lang in ALL_LANGS}}
    # Streamlit 离开页面后会移除控件键，单独保留用户上一次检索条件。
    previous = st.session_state.get("_catalog_filters", ("", "全部课程", "全部题目", False))
    if previous[2] not in states:
        previous = ("", "全部课程", "全部题目", False)
    for key, value in zip(("catalog_query", "catalog_lang", "catalog_state", "catalog_local"), previous):
        st.session_state.setdefault(key, value)
    query = st.text_input("搜索练习", placeholder="例如 递归、group by、列表 去重",
                          key="catalog_query", max_chars=120)
    col1, col2 = st.columns(2)
    with col1:
        course = st.selectbox("课程", list(languages), key="catalog_lang")
    with col2:
        selection = st.selectbox("学习状态", list(states), key="catalog_state")
    local_only = st.toggle("只看无需 AI 评分的题目", key="catalog_local")
    current = (query, course, selection, local_only)
    if previous != current:
        st.session_state["_catalog_page"] = 0
    st.session_state["_catalog_filters"] = current
    if any((query, languages[course], states[selection] != "all", local_only)):
        st.button("清除筛选", key="catalog_reset", on_click=_reset_filters)

    selected = languages[course]
    courses = {lang: load_language(lang) for lang in ([selected] if selected else ALL_LANGS)}
    if private and not selected and states[selection] == "draft":
        # 旧课程仅显示草稿，不把存档里的语言名当作文件路径。
        for lang, _ in drafts:
            courses.setdefault(lang, [])
    statuses = {}
    for lang, topics in courses.items():
        ids = (p.id for topic in topics for p in topic.problems)
        statuses.update({(lang, pid): value for pid, value in dao.statuses_for(lang, ids).items()})
    rows = catalog_results(courses, statuses, drafts, query=query,
                           state=states[selection], local_only=local_only)
    if states[selection] == "draft":
        st.caption("草稿按保存时间排列。打开原题后可预览并选择恢复，不会自动覆盖编辑区。")
    if not rows:
        render_empty_state("没有匹配的练习", "可以减少关键词、换个课程或清除筛选。")
        return
    pages = (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE
    page = min(max(0, st.session_state.get("_catalog_page", 0)), pages - 1)
    st.session_state["_catalog_page"] = page
    st.caption(f"共 {len(rows)} 项 · 第 {page + 1} / {pages} 页")
    if pages > 1:
        prev, following = st.columns(2)
        with prev:
            if st.button("上一页", key="catalog_prev", disabled=page == 0):
                st.session_state["_catalog_page"] = page - 1
                st.rerun()
        with following:
            if st.button("下一页", key="catalog_next", disabled=page + 1 == pages):
                st.session_state["_catalog_page"] = page + 1
                st.rerun()
    for item in rows[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]:
        _render_item(item, dao)


def _render_item(item, dao):
    course = LANG_META.get(item.lang, {}).get("name", item.lang)
    with st.container(border=True):
        if not item.available:
            st.text(f"{course} · {item.pid}")
            st.caption(f"题目已下架或暂时不可用 · {format_local_ts(item.saved_at)}")
            if st.toggle("查看保留的草稿", key=f"catalog_preview_{item.lang}_{item.pid}"):
                draft = dao.get_editor_draft(item.lang, item.pid)
                if draft:
                    st.code(draft[0], language="text", wrap_lines=True)
                else:
                    st.caption("这份草稿已不存在。")
            return
        label = {"solved": "已通过", "wrong": "待改"}.get(item.status, "未尝试")
        st.markdown(f"**{item.title}**")
        st.caption(f"{course} · {item.topic} · {label}" + (" · AI 评分" if item.is_open else ""))
        if item.excerpt:
            st.text(item.excerpt)
        if item.saved_at:
            st.caption(f"本机草稿 · {format_local_ts(item.saved_at)}")
        st.button("打开原题与草稿" if item.saved_at else "练习这道题", key=f"catalog_open_{item.pid}",
                  on_click=navigate_to_problem, args=(item.lang, item.slug, item.pid),
                  kwargs={"return_to": "catalog", "in_callback": True})
