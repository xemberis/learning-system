import streamlit as st

from ui.styles import inject as inject_css
from ui.pending_judgements import render_pending_judgements
from ui.components import (LANG_META, REVIEW_TARGET_KEY, nav_button, nav_is_active,
                           navigate_to_problem, preserve_editor_draft, render_error_notice)

from core.version import VERSION as APP_VERSION
from core.config import ai_disabled

# 注意：4 个页面用 lazy import（在 main() 里按路由命中时再 import）。
# 实测 home 之外 3 个页面的 import 链一共 ~2.6 秒（streamlit_ace 等组件初始化）。
# 用户首屏永远是 home，把这 2.6 秒挪到「真正点进去」时再付费，启动看起来快得多。
# ui/components 里的 streamlit_ace 同样做了惰性加载（~0.5s 挪到首次渲染编辑器时）。


def _init_state():
    if "route" not in st.session_state:
        requested = getattr(st, "query_params", {}).get("trial")
        if requested in ("start", "api", "retry", "rubric"):
            st.session_state.selected_path_id = "ai_product"
            st.session_state.route = "path_detail"
            st.session_state.pause_ai = True
            if requested != "start":
                from core.paths import load_path
                path = load_path("ai_product")
                mid = {"api": "api_json", "retry": "retry_review", "rubric": "scoring_rubric"}[requested]
                step = next((m for m in path.milestones if m.id == mid), None) if path else None
                if step and step.problem_ids:
                    pid = step.problem_ids[0]
                    lang, slug, _ = pid.split("/")
                    navigate_to_problem(lang, slug, pid, open_lesson=True, return_to="path_detail",
                                        milestone_id=mid, in_callback=True)
    st.session_state.setdefault("route", "home")
    st.session_state.setdefault("selected_lang", None)
    st.session_state.setdefault("selected_topic_idx", 0)
    st.session_state.setdefault("selected_problem_idx", 0)


def _sidebar():
    with st.sidebar:
        route = st.session_state.get("route", "home")
        st.markdown(
            '<div class="sidebar-brand">'
            '<div class="sidebar-brand-mark" aria-hidden="true">&gt;_</div>'
            '<div><div class="sidebar-brand-name">学习工作台</div>'
            f'<div class="sidebar-brand-meta">v{APP_VERSION} · {len(LANG_META)} 门课程</div></div></div>',
            unsafe_allow_html=True,
        )
        # 导航会在点击后立刻 rerun，需要先挂载开关，避免页面切换时控件状态被清理。
        if ai_disabled():
            st.caption("已禁用 AI · 代码题仍可本机判题")
        else:
            st.toggle("暂停 AI 服务", key="pause_ai",
                      help="仅本会话生效。保留本机判题和草稿，暂停自动点评、开放题评分、变式题和提问。")
        st.markdown('<div class="sidebar-label">学习导航</div>', unsafe_allow_html=True)
        nav_button("🏠 主页", active=nav_is_active(route, "home"),
                   on_activate=lambda: (setattr(st.session_state, "route", "home"), st.rerun()))
        nav_button("🔎 查找练习", active=nav_is_active(route, "catalog"),
                   on_activate=lambda: (setattr(st.session_state, "route", "catalog"), st.rerun()))
        nav_button("🛤️ 学习路径", active=nav_is_active(route, {"paths", "path_detail"}),
                   on_activate=lambda: (setattr(st.session_state, "route", "paths"), st.rerun()))
        nav_button("🧪 学习诊断", active=nav_is_active(route, "diagnostic"),
                   on_activate=lambda: (setattr(st.session_state, "route", "diagnostic"), st.rerun()))
        nav_button("📒 错题本", active=nav_is_active(route, "mistakes"),
                   on_activate=lambda: (setattr(st.session_state, "route", "mistakes"), st.rerun()))
        nav_button("📊 学习面板", active=nav_is_active(route, "dashboard"),
                   on_activate=lambda: (setattr(st.session_state, "route", "dashboard"), st.rerun()))
        st.markdown('<div class="sidebar-label">按语言练习</div>', unsafe_allow_html=True)
        selected_lang = st.session_state.get("selected_lang")
        for lang, meta in LANG_META.items():
            nav_button(
                f"{meta['icon']}  {meta['name']}", key=f"side_{lang}",
                active=nav_is_active(route, "language", extra_condition=selected_lang == lang),
                on_activate=lambda lang=lang: navigate_to_problem(lang),
            )
        st.markdown(
            '<div class="sidebar-foot"><strong>● 本机学习</strong><br>学习进度保存在当前设备</div>',
            unsafe_allow_html=True,
        )


def main():
    st.set_page_config(
        page_title="编程学习平台",
        page_icon="📚",
        layout="wide",
        # 手机首屏让正文和复习按钮直接可用，保留桌面侧栏。
        initial_sidebar_state="auto",
    )
    inject_css()
    _init_state()
    preserve_editor_draft()
    _sidebar()
    render_pending_judgements()

    route = st.session_state.route
    if route != "language":
        st.session_state.pop(REVIEW_TARGET_KEY, None)
        st.session_state.pop("_catalog_target", None)
    if route == "home":
        from ui.pages.home import render_home
        render_home()
    elif route == "catalog":
        from ui.pages.catalog import render_catalog
        render_catalog()
    elif route == "paths":
        from ui.pages.path import render_path_list
        render_path_list()
    elif route == "path_detail":
        from ui.pages.path import render_path_detail
        render_path_detail()
    elif route == "language":
        from ui.pages.language import render_language
        render_language()
    elif route == "mistakes":
        from ui.pages.mistakes import render_mistakes
        render_mistakes()
    elif route == "diagnostic":
        from ui.pages.diagnostic import render_diagnostic
        render_diagnostic()
    elif route == "dashboard":
        from ui.pages.dashboard import render_dashboard
        render_dashboard()
    else:
        render_error_notice(
            "未知路由",
            reason=f"route={route} 没有对应的页面渲染器",
            next_action="从侧边栏导航重新选择页面",
        )
    _reset_view_scroll(route)


def _reset_view_scroll(route):
    """仅切换页面或练习课程时回到开头，保留同页输入、筛选时的位置。"""
    from inspect import signature

    view = (route, st.session_state.get("selected_lang") if route == "language" else None)
    previous = st.session_state.get("_last_rendered_view")
    st.session_state["_last_rendered_view"] = view
    if previous is None or previous == view:
        return
    if hasattr(st, "html") and "unsafe_allow_javascript" in signature(st.html).parameters:
        # 独立 key 让同布局的跨课程跳转也能触发。脚本固定，不拼接题库、表单或路由。
        with st.container(key=f"view_start_{view[0]}_{view[1]}"):
            st.html("""<script>
                document.querySelector('[data-testid="stMain"]')?.scrollTo({top: 0, behavior: "instant"});
            </script>""", unsafe_allow_javascript=True)


if __name__ == "__main__":
    main()
