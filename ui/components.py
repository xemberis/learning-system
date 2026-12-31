import html
from typing import TYPE_CHECKING, NamedTuple


# 网页接口只用课程常量和推荐文案。旧界面首次取属性时再由 Python 导入，
# 沿用解释器的导入锁和缓存，并保留测试直接替换 components.st 的用法。
if TYPE_CHECKING:
    import streamlit as st
else:
    class _LazyStreamlit:
        def __getattr__(self, name):
            import streamlit
            return getattr(streamlit, name)

    st = _LazyStreamlit()


# streamlit_ace 的 import 链实测 ~0.5s：惰性加载，把成本挪到第一次
# 真正渲染编辑器时（语言页），首页/首屏不再替它付费。
_HAS_ACE = False
_ACE_LOADED = False
st_ace = None


def _ensure_ace():
    global _HAS_ACE, _ACE_LOADED, st_ace
    if _ACE_LOADED:
        return
    _ACE_LOADED = True
    try:
        from streamlit_ace import st_ace as _ace
        st_ace = _ace
        _HAS_ACE = True
    except Exception:
        st_ace = None
        _HAS_ACE = False


# 当前可练课程。下架课程的历史记录不从数据库移除。
LANG_META = {
    "python":    {"name": "Python",    "icon": "🐍",  "tagline": "通用编程入门首选",                          "ace": "python"},
    "sql":       {"name": "SQL",       "icon": "🗃️", "tagline": "和数据库对话的语言",                        "ace": "sql"},
    "r":         {"name": "R",         "icon": "📊",  "tagline": "统计分析与数据可视化",                      "ace": "r"},
    "agent_dev": {"name": "Agent 开发", "icon": "🤖", "tagline": "读懂代码、审查 AI 交付、评估评分质量", "ace": "python"},
}

# 单一真实来源——所有页面 import 这个，避免列表多处定义不一致
ALL_LANGS = list(LANG_META.keys())


def recommendation_details(item: dict) -> str:
    """让首页与面板给出同一推荐理由。"""
    reason = item.get("reason", "推荐")
    if item.get("reason_code") == "review_due" and item.get("due_date"):
        return f"{reason}（应复习日期 {item['due_date']}）"
    return reason


def recommendation_navigation(item: dict) -> dict:
    """推荐的复习题沿用原来的复习队列，做完后可接着复习。"""
    code = item.get("reason_code")
    if code == "review_due":
        return {"review_queue": "due"}
    if code in {"wrong_retry", "path_blocking"}:
        return {"review_queue": "wrong"}
    return {}


# 「某道题的最近评判结果」在 session_state 里的键前缀（l923-16）。
# 键名跨 ui/components 与 ui/pages/language 两个模块读写，字面量只能有这一处。
JUDGE_RESULT_PREFIX = "last_judge_result::"


def judge_result_key(pid: str) -> str:
    """某道题（含 AI 变式题）的「最近评判结果」缓存键。

    这以前是一个**裸全局键** `last_judge_result`：容量 1，任何一道题触发重置／
    切专题／切题目／生成变式，pop 的都是同一格，于是 A 题的动作会把 B 题刚拿到的
    结果一起抹掉（l922-114 遗留问题 1）。改成 per-pid 后每道题各占一格，
    pop 只作用于自己那一格——「A 的动作销毁 B 的结果」在数据模型上不再可能。
    """
    return JUDGE_RESULT_PREFIX + pid


def drop_shown_judge_result() -> None:
    """清掉「当前展示中的那一份」评判结果。

    切专题／切题目／跨页导航这些调用点手上没有 active_id（要清的是**正要离开**
    的那道题），承载者是 `last_judge_pid`——每次判题都会和结果一起写，故按它定位。
    拿得到 active_id 的站点（重置／生成变式／回到原题）请直接
    `pop(judge_result_key(active_id), None)`，别绕这一圈。
    """
    owner = st.session_state.get("last_judge_pid")
    if owner:
        st.session_state.pop(judge_result_key(owner), None)


REVIEW_TARGET_KEY = "review_target"
RETURN_TARGET_KEY = "_practice_return_target"
RETURN_DESTINATIONS = {"catalog": "找题结果", "diagnostic": "诊断解析", "path_detail": "当前学习路径"}


class ReturnTarget(NamedTuple):
    route: str
    lang: str
    problem_id: str
    milestone_id: str | None = None


def get_return_target() -> ReturnTarget | None:
    value = st.session_state.get(RETURN_TARGET_KEY)
    if isinstance(value, tuple) and len(value) in (3, 4) and value[0] in RETURN_DESTINATIONS:
        return ReturnTarget(*value)
    return None


class ReviewTarget(NamedTuple):
    queue: str
    lang: str
    problem_id: str
    scope: str | None = None
    lane: str | None = None
    topic: str | None = None
    query: str = ""


def get_review_target() -> ReviewTarget | None:
    target = st.session_state.get(REVIEW_TARGET_KEY)
    if not isinstance(target, tuple) or len(target) not in (3, 5, 7) or target[0] not in ("due", "wrong", "mixed"):
        return None
    return ReviewTarget(*target)  # A live session may still have the older three fields.


def navigate_to_problem(lang: str, topic_slug: str | None = None, problem_id: str | None = None,
                        *, review_queue: str | None = None, previous_submission: str | None = None,
                        review_scope: str | None = None, review_lane: str | None = None,
                        review_topic: str | None = None, review_query: str = "",
                        open_lesson: bool = False, return_to: str | None = None,
                        milestone_id: str | None = None, in_callback: bool = False):
    """Unified navigation helper — all pages use this to jump to a problem.

    不带 topic_slug（如侧栏「按语言刷题」）时重置专题/题目索引：
    否则残留的旧索引 + 持久化选择状态会把用户带回上一语言的任意位置。
    """
    st.session_state.route = "language"
    st.session_state.selected_lang = lang
    if return_to in RETURN_DESTINATIONS and problem_id is not None:
        st.session_state[RETURN_TARGET_KEY] = ReturnTarget(return_to, lang, problem_id, milestone_id)
    else:
        st.session_state.pop(RETURN_TARGET_KEY, None)
    if review_queue in ("due", "wrong", "mixed") and problem_id is not None:
        st.session_state[REVIEW_TARGET_KEY] = ReviewTarget(
            review_queue, lang, problem_id, review_scope, review_lane, review_topic, review_query,
        )
    else:
        st.session_state.pop(REVIEW_TARGET_KEY, None)
    if topic_slug is None:
        st.session_state.selected_topic_idx = 0
        st.session_state.selected_problem_idx = 0
        # 清掉该语言的专题控件持久状态，让它按 selected_topic_idx=0 重建
        st.session_state.pop(f"topic_radio_{lang}", None)  # 清理旧版本遗留状态
        st.session_state.pop(f"topic_select_{lang}", None)
        for state_key in list(st.session_state.keys()):
            if state_key.startswith(f"problem_select_{lang}_"):
                st.session_state.pop(state_key, None)
    st.session_state.selection = {
        "lang": lang,
        "topic_slug": topic_slug,
        "problem_id": problem_id,
    }
    if previous_submission is not None:
        st.session_state.selection["previous_submission"] = previous_submission
    if open_lesson:
        st.session_state.selection["open_lesson"] = True
    drop_shown_judge_result()
    # 按钮回调执行后框架会主动重跑，回调内再 rerun 会让两页的控件短暂混在一起。
    if not in_callback:
        st.rerun()


def code_highlight_lang(lang: str) -> str:
    """st.code(...) / Pygments 用的语言名（和 ace 体系不同）。"""
    return {
        "python": "python",
        "sql": "sql",
        "cpp": "cpp",
        "r": "r",
        "agent_dev": "python",
    }.get(lang, "text")


def code_editor(value: str, lang: str, key: str, height: int = 340) -> str:
    _ensure_ace()
    if _HAS_ACE:
        ace_lang = LANG_META.get(lang, {}).get("ace", "text")
        return st_ace(
            value=value,
            language=ace_lang,
            theme="tomorrow_night",
            keybinding="vscode",
            font_size=15,
            tab_size=4,
            # SQL 常整句输入。窄屏自动折行只改变显示，不修改提交文本。
            wrap=lang == "sql",
            show_gutter=True,
            show_print_margin=False,
            auto_update=True,
            min_lines=13,
            max_lines=26,
            key=key,
        )
    return st.text_area("code", value=value, height=height, key=key, label_visibility="collapsed")


_ACTIVE_DRAFT_EDITOR = "_active_draft_editor"


def track_draft_editor(draft_key: str, widget_key: str) -> None:
    st.session_state[_ACTIVE_DRAFT_EDITOR] = (draft_key, widget_key)


def preserve_editor_draft() -> None:
    """Save a server-received edit before navigation can rerun without the editor."""
    binding = st.session_state.pop(_ACTIVE_DRAFT_EDITOR, None)
    if binding is not None:
        draft_key, widget_key = binding
        value = st.session_state.get(widget_key)
        if isinstance(value, str):
            st.session_state[draft_key] = value


def hero(title: str, subtitle: str = "", *, kicker: str = "CODE STUDIO / 学习工作台"):
    st.markdown(
        f'<header class="hero"><div class="hero-kicker">{html.escape(kicker)}</div><h1>{html.escape(title)}</h1>'
        f'<p>{html.escape(subtitle)}</p></header>',
        unsafe_allow_html=True,
    )


def lang_card_html(lang: str, total: int, solved: int, wrong: int) -> str:
    meta = LANG_META[lang]
    pct = int(round(solved / total * 100)) if total else 0
    return (
        f'<div class="lang-card">'
        f'<div class="head"><div class="icon">{meta["icon"]}</div>'
        f'<div class="title">{html.escape(meta["name"])}</div></div>'
        f'<div class="subtitle">{html.escape(meta["tagline"])}</div>'
        f'<div class="stat-row">'
        f'<span>已通过 <b>{solved}</b></span>'
        f'<span>错题 <b>{wrong}</b></span>'
        f'<span>已尝试 <b>{total}</b></span>'
        f'<span>已尝试题通过率 <b>{pct}%</b></span>'
        f'</div></div>'
    )


def metric_tile(num, lbl: str) -> str:
    return (
        f'<div class="metric-tile"><div class="num">{html.escape(str(num))}</div>'
        f'<div class="lbl">{html.escape(lbl)}</div></div>'
    )


def section_title(text: str, *, anchor: str | None = None):
    if anchor:
        # The Markdown renderer replaces IDs on headings; plain HTML preserves link targets.
        st.html(f'<h2 class="section-title" id="{html.escape(anchor, quote=True)}">{html.escape(text)}</h2>')
    else:
        st.markdown(f'<h2 class="section-title">{html.escape(text)}</h2>', unsafe_allow_html=True)


def metric_grid(*tiles: str) -> None:
    """Static metrics share one responsive track, not nested Streamlit columns."""
    st.markdown(f'<div class="metric-grid">{"".join(tiles)}</div>', unsafe_allow_html=True)


def lesson_box(md: str):
    """讲解框：用 streamlit container（带 border）+ 内部 markdown，CSS 真正包住内容。"""
    with st.container(border=True):
        st.markdown(md)


def verdict_banner(passed: bool, elapsed_ms: int = 0, *, tip: str = ""):
    if tip:
        style, title = ("pass", "通过！") if passed else ("near", "还差一点，暂未通过。")
        st.markdown(
            f'<div class="verdict {style}"><div><b>{title}</b> {html.escape(tip)}</div></div>',
            unsafe_allow_html=True,
        )
        return
    if passed:
        timing = f" 用时 {elapsed_ms} 毫秒。" if elapsed_ms > 0 else ""
        st.markdown(
            f'<div class="verdict pass"><span class="ico">✅</span>'
            f'<div><b>通过！</b>{timing}继续保持～</div></div>',
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f'<div class="verdict fail"><span class="ico">❌</span>'
            f'<div><b>未通过</b> 别灰心，看下面的对比和点评，再试一次。</div></div>',
            unsafe_allow_html=True,
        )


def io_block(content: str, kind: str = "actual"):
    safe = html.escape(content) if content else "(空)"
    cls = "io-box expected" if kind == "expected" else "io-box"
    st.markdown(f'<div class="{cls}">{safe}</div>', unsafe_allow_html=True)


def ai_feedback_block(text: str):
    """AI 评语用 st.markdown 渲染——保留 **加粗**、`代码`、列表等 Markdown 格式。"""
    if not text:
        return
    st.markdown(
        '<div class="ai-feedback"><span class="label">AI 老师点评</span></div>',
        unsafe_allow_html=True,
    )
    st.markdown(text)


def stderr_block(text: str):
    """l1007-03 案3（l1004-02 材料档）：裸 stderr → 摘要首行＋<details> 展开全文。

    摘要取首个非空行（通常是异常类型行）；全文折叠进 details，零信息丢失。
    渲染面变更：io-box 红底逐字块 → 摘要行＋可展开全文。"""
    safe_full = html.escape(text)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    head = lines[0] if lines else "（stderr 为空）"
    if len(lines) <= 1 and len(text) <= 200:
        st.markdown(f'<div class="io-box" style="background:#7F1D1D;">{html.escape(text)}</div>',
                    unsafe_allow_html=True)
        return
    st.markdown(
        f'<div class="io-box" style="background:#7F1D1D;">{html.escape(head)}'
        f'<br><details style="margin-top:6px;"><summary style="cursor:pointer;">展开完整 stderr'
        f'（{len(text)} 字符 / {len(lines)} 行）</summary>'
        f'<pre style="white-space:pre-wrap;">{safe_full}</pre></details></div>',
        unsafe_allow_html=True,
    )


def render_error_notice(title: str, reason: str = "", next_action: str = ""):
    """统一错误提示（plan.md 固化目标第 3 条）：标题＋原因＋下一步动作三要素。

    所有页面级 st.error 收口到此；触发条件与事实内容由调用方保留，
    本函数只负责三要素的排版结构。
    """
    parts = [f"**{title}**"]
    if reason:
        parts.append(f"原因：{reason}")
    if next_action:
        parts.append(f"下一步：{next_action}")
    st.error("\n\n".join(parts))


def render_empty_state(message: str, next_action: str = "", compact: bool = False):
    """统一空态（plan.md 固化目标）：一句话说明＋下一步动作。

    compact=False 用 st.info 档（页面级空态），True 用 st.caption 档（卡片内微空态）；
    色号与间距沿用设计系统对 st.info/st.caption 的既有主题，不引入新常量。
    """
    text = f"{message} 下一步：{next_action}" if next_action else message
    if compact:
        st.caption(text)
    else:
        st.info(text)


def nav_is_active(current_route: str, routes: "str | set[str] | list[str]", extra_condition: bool = True) -> bool:
    """导航当前项高亮判定单源（d913c-09）：routes 支持单路由或别名集合，
    extra_condition 承载语言项等附加条件（route 命中 + 语言匹配）。"""
    if isinstance(routes, str):
        routes = {routes}
    return bool(extra_condition) and current_route in set(routes)


def nav_button(label: str, *, key: str | None = None, active: bool, on_activate) -> None:
    """侧栏导航项渲染：active 决定 primary/secondary，点击触发 on_activate。
    高亮判定一律先经 nav_is_active，勿在本函数外再写 type 三元式。"""
    if st.button(label, key=key, use_container_width=True,
                 type="primary" if active else "secondary"):
        on_activate()


def render_notice(message: str):
    """统一通知条（d914-21，循 c-07 render_error_notice 范式）：st.warning 单形态收口。

    通知类（提醒/等待/复核类提示）用本函数；强调性决策提示（需用户当场取舍、
    带动态枚举清单）仍留页面内联，见各调用点注释。文案语义由调用方保留。
    """
    st.warning(message)


def render_info_notice(message: str):
    """统一信息条（l923-21，循 d914-21 render_notice 范式）：st.info 单形态收口。

    补的是 l922-130 登记的组件面缺口——本仓此前只有 warning/error/空态三档 helper，
    info 档散在各页面裸调。注意与 render_empty_state(compact=False) 的分工：
    那条承载的是「这里没有数据」的空态语义并自带「下一步：」拼接，本函数只承载
    「一条纯信息提示」（安全须知、事件播报），形参风格与 render_notice 逐字对齐。
    """
    st.info(message)


def render_success_notice(message: str):
    """统一成功条（l923-21，循 d914-21 render_notice 范式）：st.success 单形态收口。

    只收口「无事可做/已跟上」这类纯确认文案；判题通过的即时反馈走
    `verdict_banner`（它是 HTML 卡片不是 streamlit 通知块），两者不得混用。
    """
    st.success(message)
