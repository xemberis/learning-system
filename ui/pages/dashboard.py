import html
import logging
import sqlite3
from datetime import date, timedelta
from functools import partial
from pathlib import Path

import pandas as pd
import streamlit as st

logger = logging.getLogger(__name__)

from core.achievements import check_achievements, get_all_earned, get_all_with_state, get_progress_summary, get_achievement
from core.config import is_public_deploy
from core.progress import ProgressDAO, daily_attempts_sql, format_local_ts
from ui.components import render_empty_state, render_error_notice, render_info_notice, render_notice, render_success_notice
from core.recommend import course_counts, current_course_ids, cross_recommend, recommend
from ui.components import recommendation_details, recommendation_navigation
from core.report import CALIBER_NOTE, generate_report, report_to_html, report_to_markdown
from ui.components import ALL_LANGS, LANG_META, code_highlight_lang, hero, metric_grid, metric_tile, navigate_to_problem, section_title

# 本仓锁定的 Streamlit 1.59 支持点击后生成下载内容。旧安装保留缓存导出。
_DEFER_DOWNLOAD = tuple(int(x) for x in st.__version__.split(".")[:2]) >= (1, 59)


def _make_rec_id(surface: str, reason_code: str, lang: str, pid: str, rank: int) -> str:
    today = date.today().isoformat().replace("-", "")
    return f"{today}_{surface}_{reason_code}_{lang}_{pid.split('/')[-1]}_{rank}"


def _streak_html(streak: int) -> str:
    flame = "🔥" if streak >= 3 else ("⭐" if streak >= 1 else "·")
    return (
        f'<div class="metric-tile streak"><div class="num">{flame} {streak}</div>'
        f'<div class="lbl">连续打卡（天）</div></div>'
    )


def _build_chart_data(daily, days: int = 14):
    """覆盖最近 N 天的 zero-fill 字典。"""
    today = date.today()
    series = {(today - timedelta(days=i)).isoformat(): 0 for i in range(days - 1, -1, -1)}
    pass_series = dict(series)
    for row in daily:
        if row["date"] in series:
            series[row["date"]] = row["attempts"]
            pass_series[row["date"]] = row["passed"]
    return series, pass_series


# l1002-64（l922-104 遗留收口）：六表「行数＋MAX(时戳)」合并为单条子查询 SELECT——
# 一次 execute 取全部 12 个键组件（原 12 次往返）；COUNT 恒非 NULL、MAX 已 COALESCE，
# 12 列全非空，语义与逐条执行逐位等价。
_EXPORT_KEY_SQL = """
SELECT
  (SELECT COUNT(*) FROM attempts),
  (SELECT COALESCE(MAX(ts), '') FROM attempts),
  (SELECT COUNT(*) FROM problems_status),
  (SELECT COALESCE(MAX(last_attempt_ts), '') FROM problems_status),
  (SELECT COUNT(*) FROM review_state),
  (SELECT COALESCE(MAX(updated_ts), '') FROM review_state),
  (SELECT COUNT(*) FROM rubric_scores),
  (SELECT COALESCE(MAX(ts), '') FROM rubric_scores),
  (SELECT COUNT(*) FROM learning_events),
  (SELECT COALESCE(MAX(created_at), '') FROM learning_events),
  (SELECT COUNT(*) FROM meta),
  (SELECT COALESCE(MAX(updated_ts), '') FROM meta)
"""


def _import_feedback_text(stats: dict) -> str:
    """导入完成文案的**单一来源**。

    成功当场不再直接 st.success——紧接着的 st.rerun() 会把那一帧整体丢掉（l922-105），
    文案改由下一次渲染首行回显，所以抽成函数供两处共用。
    """
    return (f"导入完成：答题 {stats['attempts']} 条 · 事件 {stats['learning_events']} 条 · "
            f"状态 {stats['problems_status']} 题 · 复习 {stats['review_state']} 题 · "
            f"元数据 {stats['meta']} 项")


def _report_file_tag(days: int) -> str:
    """下载文件名的期别标记（l923-11：消化 l922-121 登记的 :244 死局部量 `days`）。

    面板只有两个生成入口，写进 session_state 的 days 只可能是 7（:242）或 30（:251），
    映射成 week/month 让用户在下载目录里一眼分得清周报还是月报；
    其它值（未来若加「自定义区间」，或脚本直接调 generate_report）退回 `d<days>` 原样标数，
    **不静默归类**——把 14 天叫 week 会比不标更坏。
    """
    return {7: "week", 30: "month"}.get(days, f"d{days}")


# 「各语言通过情况」的分行参数（l922-120）：每行最多 3 张卡。
# 取 3 而非 4：5 门语言在每行 4 张下必然排成 4+1，每行 3 张正好 3+2；
# 卡宽也从 1/4 行宽回到 1/3（1366 下更宽松）。上限仍守着 h912-13 修复② 的「每行 ≤4 列」，
# 该意图现由 tests/test_ergo_h912_13.py::test_dashboard_column_cap_and_1280_breakpoint
# 以「扫描所有 st.columns 字面量槽位数 ≤4」的机械断言把守。
_CARDS_PER_ROW = 3


def _lang_card_rows(langs, per_row: int = _CARDS_PER_ROW):
    """按每行最多 per_row 张切块，逐行返回 (st.columns 槽位权重, 首张卡的槽位下标, 该行语言列表)。

    末行不满时左右各补 (per_row - count) / 2 的等宽空槽，把卡片**居中**，同时保证每张卡
    宽度恒为 1/per_row 行宽（左右空槽之和 + count 张卡 = per_row，故归一化后每卡仍是 1/per_row）。
    count == per_row 时不补空槽——st.columns 拒绝权重 ≤ 0。langs 为空则一行都不产。
    """
    for i in range(0, len(langs), per_row):
        chunk = langs[i:i + per_row]
        count = len(chunk)
        if count == per_row:
            yield [1] * per_row, 0, chunk
        else:
            pad = (per_row - count) / 2
            yield [pad] + [1] * count + [pad], 1, chunk


def render_dashboard():
    hero("学习面板", "从提交趋势、复习情况和可导出的报告了解学习进展。", kicker="PROGRESS / 学习记录")
    st.markdown(
        '<nav class="section-nav" aria-label="学习面板目录">'
        '<a href="#study-trends">提交趋势</a><a href="#study-review">复习情况</a>'
        '<a href="#study-report">报告导出</a><a href="#study-data">学习数据</a></nav>',
        unsafe_allow_html=True,
    )

    dao = ProgressDAO()
    try:
        _render_dashboard_body(dao)
    finally:
        dao.close()


def _render_dashboard_body(dao):
    # 上一次导入成功的反馈：只回显一帧，pop 掉即自动清除（想立刻清就是再触发一次 rerun）。
    _feedback = st.session_state.pop("_import_feedback", None)
    if _feedback:
        render_success_notice(_import_feedback_text(_feedback))
        if _feedback.get("rubric_scores"):
            st.caption(f"新增评分明细 {_feedback['rubric_scores']} 条。")
        if _feedback.get("unlinked_attempts"):
            render_info_notice(
                f"有 {_feedback['unlinked_attempts']} 条评分或事件无法确认原作答，"
                "内容已独立保留。旧档缺少作答编号或代码证据时，请对照原始导出文件手动核对。"
            )
        if _feedback.get("review_state_skipped"):
            render_notice(
                f"已跳过 {_feedback['review_state_skipped']} 条日期或间隔无效的复习记录。"
                "请保留原始导出文件。"
            )

    streak = dao.daily_streak()
    history = dao.summary_by_lang()
    courses = current_course_ids()
    summary = course_counts(dao, courses, history)
    total_attempts = dao.total_attempts()
    lang_counts = dao.lang_attempt_counts()
    daily = dao.attempts_by_day(days=14)
    recent = dao.recent_attempts(limit=15)

    grand_solved = sum(s.get("solved", 0) for s in summary.values())
    grand_wrong = sum(s.get("wrong", 0) for s in summary.values())

    section_title("总览")
    history_total = sum(row.get("total", 0) for row in history.values())
    current_total = sum(row["total"] for row in summary.values())
    if history_total > current_total:
        st.caption(f"通过和错题只计当前题库。另有 {history_total - current_total} 道旧题仍保留在历史记录中，"
                   "提交次数和复习池包含旧题。")
    metric_grid(
        _streak_html(streak), metric_tile(total_attempts, "累计提交次数"),
        metric_tile(grand_solved, "已通过题数"), metric_tile(grand_wrong, "错题待复习"),
    )

    section_title("最近 14 天提交趋势", anchor="study-trends")
    if total_attempts == 0:
        render_empty_state("还没有任何提交记录", "先去做几道题，回来看看学习图")
    else:
        attempts_map, passed_map = _build_chart_data(daily, days=14)
        df = pd.DataFrame({
            "提交": list(attempts_map.values()),
            "通过": list(passed_map.values()),
        }, index=list(attempts_map.keys()))
        st.bar_chart(df, height=240)

    section_title("各语言通过情况")
    # l922-120：旧写法 st.columns(min(n, 4)) ＋ cols[i % len(cols)] 把第 5 张卡塞回第 1 列的
    # 纵向堆叠里——st.columns 一行就是一个 flex 容器、不会自动折行，取模只是复用同一列，
    # 结果是第 5 卡缩在 1/4 行宽、右侧 3/4 留白，1366 下视觉断裂。改为 3 张一行＋末行居中。
    for spec, offset, chunk in _lang_card_rows(list(ALL_LANGS)):
        slots = st.columns(spec)
        for j, lang in enumerate(chunk):
            meta = LANG_META[lang]
            s = summary.get(lang, {"solved": 0, "wrong": 0, "total": 0})
            attempts = lang_counts.get(lang, {}).get("attempts", 0)
            with slots[offset + j]:
                with st.container(border=True):
                    st.markdown(f"### {meta['icon']} {meta['name']}")
                    st.metric("通过", f"{s.get('solved', 0)} / {len(courses[lang])}")
                    st.caption(f"错题 {s.get('wrong', 0)} · 累计提交 {attempts} 次")

    _render_recommendation_funnel(dao)
    _render_review_health(dao, courses)
    _render_rubric_trends(dao)

    section_title("今日推荐（优先错题，再做新题）")
    local_only = bool(st.session_state.get("pause_ai"))
    plan = recommend(n=5, dao=dao, pause_ai=True) if local_only else recommend(n=5, dao=dao)
    if not plan:
        render_info_notice("题库还没加载到推荐项；试着进入语言主页直接选题。")
    else:
        shown_key = "_rec_shown_ids"
        impressions_key = "_rec_impressions"
        if shown_key not in st.session_state:
            st.session_state[shown_key] = set()
        if impressions_key not in st.session_state:
            st.session_state[impressions_key] = {}
        # l924-01：本区批级 try 下沉为循环体内 per-item try，与 `_render_cross_recommend`
        # 的记账循环同型（两区 except 语义自此拉齐）。旧形态 `try:` 包整个 for ⇒ 一条
        # emit_event 失败即出循环，本帧**后续条连试都不试**（一条坏项吃掉整区记账）；
        # 现收在单条循环体内 ⇒ 坏一项只掉一项。
        # 🔴 掉的那一项怎么落（=跨路径区那一案，不自创第三案）：**跳过该项、其余照常**，
        #    按项各记一条 DEBUG（带栈、不静默）；不计数、不汇总提示、不在面板上报警告。
        # ⚠️ 写序未动（add → impressions → emit 仍在送达之前，属 A2 裁决域，本单不越界）：
        #    失败那条本地已记账、事件库永无 ⇒ 下次渲染被 shown 门控挡掉。下沉后一次故障帧
        #    的「本地−事件库」差额从固定 1 条变成**本帧失败条数**（每项各丢各的），
        #    试过的条数从「首抛为止」变成全量——推演见 l923-07 结果「证据 3」。
        # 🔴 l927-49：**预检形态**收口 `pid_key` 的 try 外暴露面（l924-01 遗留那一格）。
        #    改前 :192 的 `pid_key = (it["lang"], it["problem_id"])` 在 try **外** ⇒ 推荐字典缺
        #    lang／problem_id 的畸形项当场 KeyError 窜出本 else 块，一条坏项吃掉**整区**
        #    （连记账带渲染；`_render_dashboard_body` 上层只 try/finally 不 catch）。
        #    只把那一行挪进 try 挡不住：渲染循环（现 :227 `LANG_META[it["lang"]]`）同格裸奔，
        #    坏项照样能把整区带走 ⇒ 故按卷宗许可的「预检形态」在两循环**之前**一次筛清，
        #    缺键项按项各记一条 DEBUG 后跳过（不计数、不汇总提示，沿用 l924-01 那一案）。
        #    ⚠ 两件事本单**有意**没做，见 docs/insights/l927-49-note.md §四／§五：
        #      ① rank 仍取 `enumerate` 的原序（坏项占掉它自己的序号，其余不重新编号）
        #         ⇒ `_make_rec_id` 生成的 rid 不随坏项出现而漂移，归因链跨帧可比；
        #      ② 跨路径区 `:430`（原 :410）那格同型暴露面**未动**（卷宗只点名推荐项，w42 §B.1 禁顺手一致）
        #         ⇒ 两区对畸形项的容错自此不一致。
        # l930-05（l927-49 遗留「未点名残面」收口）：预检键域从两键扩到渲染必需六键
        # （+title/topic_title/difficulty/topic_slug）、lang∈LANG_META 成员校验、
        # 非 dict 项 isinstance 校验——三类都会在渲染体 KeyError/TypeError 走带整区，
        # 全部在预检一次筛清（跳过面与 l927-49 同案：按项 DEBUG、不计数不重编号）。
        REQUIRED_RECO_KEYS = ("lang", "problem_id", "title", "topic_title", "difficulty", "topic_slug")
        checked = []
        for rank, it in enumerate(plan, 1):
            if not isinstance(it, dict):
                logger.debug("dashboard: 推荐项非 dict（%s），跳过该项", type(it).__name__)
                continue
            missing = [k for k in REQUIRED_RECO_KEYS if k not in it]
            if missing:
                logger.debug("dashboard: 推荐项缺 %s 键，跳过该项（现有键 %s）",
                             "+".join(missing), sorted(it))
                continue
            if it["lang"] not in LANG_META:
                logger.debug("dashboard: 推荐项 lang=%r 不在 LANG_META，跳过该项", it["lang"])
                continue
            checked.append((rank, it))
        for rank, it in checked:
            pid_key = (it["lang"], it["problem_id"])
            if pid_key not in st.session_state[shown_key]:
                # l930-02（k930-88 系写序拉齐，A2 落地）：写序由 `add → impressions → emit`
                # 换成 **emit 先、成功后才落本地账**——与跨路径区 :447-456 逐字同型（旧向新看齐）。
                # 旧写序后果＝失败那条本地已记、事件库永无、shown 门控挡住重试 ⇒ 恒差 1 不自愈；
                # 换序后失败那条不进 shown ⇒ 恢复帧重试同一条（rid 确定性生成，归因链自动接上）。
                # 5 处桩同步与自愈例见 tests/test_dashboard_event_failures.py l930-02 段。
                rc = it.get("reason_code", "")
                rec_id = _make_rec_id("dashboard", rc, it["lang"], it["problem_id"], rank)
                payload = {"reason_code": rc, "surface": "dashboard",
                           "rank": rank, "recommendation_id": rec_id}
                try:
                    dao.emit_event("recommendation_shown", lang=it["lang"], problem_id=it["problem_id"],
                                   payload=payload)
                    st.session_state[shown_key].add(pid_key)
                    st.session_state[impressions_key][(it["lang"], it["problem_id"], "dashboard")] = {
                        "recommendation_id": rec_id, "reason_code": rc, "rank": rank,
                    }
                except Exception:
                    logger.debug("dashboard: 推荐展示数据异常", exc_info=True)
        for _rank, it in checked:  # l927-49：渲染循环同吃预检结果（改前坏项在此的 LANG_META 取值处二次裸奔）
            meta = LANG_META[it["lang"]]
            with st.container(border=True):
                cols2 = st.columns([3, 1])
                with cols2[0]:
                    st.markdown(
                        f"**{meta['icon']} {meta['name']} · {html.escape(it['title'])}**"
                        f"  <span style='color:#64748B;'>难度 {it['difficulty']} · {html.escape(it['topic_title'])}</span>",
                        unsafe_allow_html=True,
                    )
                    if it.get("reason"):
                        st.caption(recommendation_details(it))
                with cols2[1]:
                    if st.button("去做 →", key=f"reco_{it['problem_id']}", type="primary", use_container_width=True):
                        # l927-29 写序裁决（方向＝档内 l922-102 遗留问题点名留的那个冲突点）：
                        # **emit_event 送达成功之后才做跳转变更**——上报失败就不跳。
                        # l930-03（点击语义拉齐，旧向新看齐＝与跨路径区 :490-497 逐字同型）：
                        # l927-29 的 `reported` 旗标门控（失败不跳）在此翻面——失败**仍跳**，
                        # 上报异常只落 DEBUG 日志。拉齐依据：跳转是用户已明示的意图，事件库故障
                        # 不该把「去做 →」变死键（跨路径区自 l923-07 起的形态，零死键事故在册）；
                        # 两区不一致本身是 l927-29 遗留的开放面（本单出口）。A2 写序残余
                        # （故障帧 clicked 带空 rid）由曝光例试重自愈兜底，点击侧不再叠加门控。
                        try:
                            imp = st.session_state.get(impressions_key, {}).get(
                                (it["lang"], it["problem_id"], "dashboard"), {})
                            dao.emit_event("recommendation_clicked", lang=it["lang"],
                                           problem_id=it["problem_id"],
                                           payload={
                                               "recommendation_id": imp.get("recommendation_id", ""),
                                               "reason_code": it.get("reason_code", ""),
                                               "surface": "dashboard",
                                               "rank": imp.get("rank", 0),
                                           })
                        except Exception:
                            logger.debug("dashboard: 推荐事件上报异常", exc_info=True)
                        navigate_to_problem(it["lang"], it["topic_slug"], it["problem_id"],
                                            **recommendation_navigation(it))

    _render_cross_recommend(dao)
    _render_achievements(dao)
    _render_heatmap(dao)

    section_title("📄 学习报告导出", anchor="study-report")
    # a-47/c-04：周报卡常驻口径提示（纯文案；p912-40 遗留——任务条数口径随阅读合并规则变更，跨期直比会失真）
    # l923-10：文案改引 core.report.CALIBER_NOTE 单源（与 .md/.html 导出注记同一常量），
    #          面板这一行的字面副本被消灭——两处各写一遍时改一处就漂移（l922-106 当初就是靠
    #          tests/test_report_markdown_contract.py 的正则比同句兜住，现由构造保证）。
    st.caption(CALIBER_NOTE)
    rpt_col1, rpt_col2, _ = st.columns([1, 1, 3])
    with rpt_col1:
        if st.button("生成周报", use_container_width=True, key="gen_weekly"):
            with st.spinner("正在生成报告…"):
                report = generate_report(dao, days=7)
                md = report_to_markdown(report)
                html_report = report_to_html(report)
            st.session_state["last_report_md"] = md
            st.session_state["last_report_html"] = html_report
            st.session_state["last_report_days"] = 7
    with rpt_col2:
        if st.button("生成月报", use_container_width=True, key="gen_monthly"):
            with st.spinner("正在生成报告…"):
                report = generate_report(dao, days=30)
                md = report_to_markdown(report)
                html_report = report_to_html(report)
            st.session_state["last_report_md"] = md
            st.session_state["last_report_html"] = html_report
            st.session_state["last_report_days"] = 30

    if st.session_state.get("last_report_md"):
        dl_col1, dl_col2, _ = st.columns([1, 1, 3])
        days = st.session_state.get("last_report_days", 7)
        # l923-11：上面这行读到的 days 原本整块再没被引用（l922-121 登记的死局部量），
        # 于是周报与月报的下载区四项（文案/文件名/mime/help）逐项相等、用户分不出拿的是哪期。
        # 现把期别并进**文件名**（另一条出口「下载区加 caption 标近 N 天」未选：
        # 文件名会落盘、跨机器跨时间都留痕，caption 只在面板那一帧有效）。
        period_tag = _report_file_tag(days)
        with dl_col1:
            st.download_button(
                "⬇️ 下载报告 (.md)",
                data=st.session_state["last_report_md"],
                file_name=f"learning_report_{period_tag}_{date.today().isoformat()}.md",
                mime="text/markdown",
                use_container_width=True,
            )
        with dl_col2:
            st.download_button(
                "🖨️ 打印版 (.html)",
                data=st.session_state.get("last_report_html", ""),
                file_name=f"learning_report_{period_tag}_{date.today().isoformat()}.html",
                mime="text/html",
                use_container_width=True,
                help="下载后用浏览器打开，Ctrl+P 即可打印或另存为 PDF",
            )
        with st.expander("预览报告", expanded=False):
            st.markdown(st.session_state["last_report_md"])

    section_title("📦 学习数据", anchor="study-data")
    if is_public_deploy():
        st.session_state.pop("_export_cache_json", None)
        st.session_state.pop("_export_cache_key", None)
        st.session_state.pop("_export_cache_db", None)
        st.caption("公开部署模式下不提供本机进度导入和导出。")
    else:
        _render_learning_transfer(dao)

    _render_recent_activity(recent)


def _download_data(dao):
    from core.data_portability import export_file_bytes, export_json
    db_path = getattr(dao, "db_path", None)
    if _DEFER_DOWNLOAD and isinstance(db_path, (str, Path)) and db_path and db_path != ":memory:":
        st.session_state.pop("_export_cache_json", None)
        st.session_state.pop("_export_cache_key", None)
        st.session_state.pop("_export_cache_db", None)
        # 只捕获已解析的数据库路径。页面结束后 DAO 会关闭，下载线程不能复用它。
        return partial(export_file_bytes, Path(db_path).resolve())
    # 旧版和内存库无法按需重开。缓存覆盖所有六表和库名，避免切库后复用旧数据。
    key = "_".join(str(v) for v in dao.conn.execute(_EXPORT_KEY_SQL).fetchone())
    if (st.session_state.get("_export_cache_key") != key
            or st.session_state.get("_export_cache_db") != db_path
            or "_export_cache_json" not in st.session_state):
        st.session_state["_export_cache_json"] = export_json(dao)
        st.session_state["_export_cache_key"] = key
        st.session_state["_export_cache_db"] = db_path
    return st.session_state["_export_cache_json"]


def _render_learning_transfer(dao):
    exp_col, imp_col = st.columns([1, 2])
    with exp_col:
        data = _download_data(dao)
        st.download_button(
            "⬇️ 导出全部学习数据 (.json)",
            data=data,
            file_name=f"learning_data_{date.today().isoformat()}.json",
            mime="application/json",
            use_container_width=True,
            help="包含答题记录、错题、复习状态、成就与事件——可导入到另一台机器",
            **({"on_click": "ignore"} if callable(data) else {}),
        )
    with imp_col:
        # 上传触发整页重绘，保留展开态，避免确认按钮或失败提示被收回折叠区。
        with st.expander("📥 导入学习数据（换机器迁移）",
                         expanded=st.session_state.get("data_import_uploader") is not None):
            st.caption("同一份数据只导入一次。新版文件只补缺少的作答、评分和事件。"
                       "旧版文件缺少记录标识，多份文件有重叠时请只选最新完整的一份。"
                       "状态和复习按较新时间合并，草稿保留在本机。导入前可先导出备份。")
            uploaded = st.file_uploader("选择之前导出的 .json 文件", type=["json"],
                                        key="data_import_uploader")
            if uploaded is not None and hasattr(uploaded, "getvalue"):
                from core.data_portability import import_archive_once, read_archive
                try:
                    data = read_archive(uploaded.getvalue().decode("utf-8-sig"))
                    st.caption(f"文件内有 {len(data['attempts'])} 条作答、{len(data['review_state'])} 条复习记录、"
                               f"{len(data['rubric_scores'])} 条评分和 {len(data['learning_events'])} 条事件。")
                    if st.button("确认导入", type="primary", key="data_import_confirm"):
                        stats = import_archive_once(dao, data)
                        if stats is None:
                            render_notice(
                                "这个进度库已导入过相同内容，**已跳过重复导入**。"
                                "当前的答题记录、学习事件和评分明细都没有变动。",
                            )
                        else:
                            st.session_state["_import_feedback"] = stats
                            st.session_state["_export_cache_key"] = None
                            st.rerun()
                except Exception as exc:
                    render_error_notice(
                        "导入失败",
                        reason=f"{exc}",
                        next_action="当前数据未受影响，可修正文件后重试导入",
                    )


def _render_recent_activity(recent):
    section_title("最近活动")
    if not recent:
        render_empty_state("还没有提交记录", "做完第一道题后这里开始统计", compact=True)
    else:
        targets = _activity_targets(recent)
        for r in recent:
            meta = LANG_META.get(r["lang"], {"name": r["lang"], "icon": "·"})
            badge = "✅" if r["passed"] else "❌"
            _, problem = targets.get((r["lang"], r["problem_id"]), (None, None))
            title = problem.title if problem else r["problem_id"]
            st.markdown(
                f'<div style="padding:8px 12px;border-bottom:1px solid #E2E8F0;display:flex;justify-content:space-between;">'
                f'<span style="overflow-wrap:anywhere">{badge} {meta["icon"]} {html.escape(meta["name"])} · {html.escape(title)}</span>'
                f'<span style="color:#64748B;font-size:12px;">{html.escape(format_local_ts(r["ts"]))}</span></div>',
                unsafe_allow_html=True,
            )


def _render_cross_recommend(dao):
    """跨路径推荐区：完成某里程碑后，推荐其他路径的互补内容。"""
    local_only = bool(st.session_state.get("pause_ai"))
    cross = cross_recommend(n=3, dao=dao, pause_ai=True) if local_only else cross_recommend(n=3, dao=dao)
    if not cross:
        return

    section_title("🔀 跨路径推荐（拓宽视野）")
    impressions_key = "_rec_impressions"
    if impressions_key not in st.session_state:
        st.session_state[impressions_key] = {}
    cross_shown_key = "_cross_rec_shown_ids"
    if cross_shown_key not in st.session_state:
        st.session_state[cross_shown_key] = set()
    # l930-04（l927-49 note §五-1 半件收口）：跨路径区 pid_key 同型格预检——与今日推荐区
    # l927-49 段同型（在两循环之前一次筛清，缺 lang/problem_id 的畸形项按项各记一条 DEBUG 后
    # 跳过，不计数不汇总提示）。⚠ 该区是 A2 写序、rec_id/payload 在 try 外先算 ⇒ 不能照抄
    # 推荐区的 try 内移，预检独立成段。渲染循环（原 :466 LANG_META 裸奔格）同吃预检结果。
    checked_cross = []
    for rank, it in enumerate(cross, 1):
        missing = [k for k in ("lang", "problem_id") if k not in it]
        if missing:
            logger.debug("dashboard: 跨路径推荐项缺 %s 键，跳过该项（现有键 %s）",
                         "+".join(missing), sorted(it))
            continue
        checked_cross.append((rank, it))
    for rank, it in checked_cross:
        pid_key = (it["lang"], it["problem_id"])
        if pid_key not in st.session_state[cross_shown_key]:
            # 🔴 l923-07：本区原先整段裸奔——emit 一抛就窜出 _render_cross_recommend，
            # 而 render_dashboard(:94-97) 只 try/finally 不 catch ⇒ 后半页（成就/热力图/
            # 报告导出/学习数据/最近活动）全部不渲染。改成 per-item try 后一条失败只影响一条，
            # 与 dashboard 区 :169-183 同型（含 logger.debug 不静默）。
            # l927-37（A2 落地，设计稿 docs/insights/learn-shown-writeorder-design-20260923.md §三 A2／§七）：
            # 写序由 `add → impressions → emit` 换成 **emit 先、成功后才落本地账**（`add` 成功后再记
            # impressions）。旧写序的后果是「失败那条曝光永久丢失且不自愈」：本地 shown 已记下它，
            # 下一次渲染被上面那道 `not in cross_shown_key` 门控跳过 ⇒ 事件库永远补不回来，
            # 本地口径与 DB 漏斗从此恒差 1（l922-101 实测）。换序后失败那条不进 shown ⇒ 恢复帧会
            # 重试同一条；rid 由 `_make_rec_id` 确定性生成，补报带的是同一个 rid，归因链自动接上。
            # emit 的前置条件（rid 与 payload）在 try 外算齐，失败帧压根不进本地账，
            # 于是点击侧 `imp.get(...)` 回退分支生效 ⇒ **故障帧那一条 clicked 带空 rid/rank=0**，
            # 这是 A2 的已知残余风险（设计稿 §八 待裁决 1，形态＝肉眼可辨的缺口，比旧写序的
            # 「悬空 rid」可查，旧形态的 rid 在事件库里永不出现）。
            # ⚠️ 本单只换跨路径区：今日推荐区 `:191-205` 的曝光写序**未动**（卷宗只点名本区，
            #    w42 §B.1 禁"顺手一致"）⇒ 两区曝光写序自本单起不一致，见
            #    docs/insights/l927-37-writeseq.md §三。拉齐方向别照抄 l924-01——那单在 except
            #    粒度上把今日推荐"照跨路径那一案"改（新向旧看齐），本单方向相反（旧形态该向本区看齐）。
            rec_id = _make_rec_id("cross_path", "cross_path", it["lang"], it["problem_id"], rank)
            payload = {"reason_code": "cross_path", "surface": "cross_path",
                       "rank": rank, "recommendation_id": rec_id}
            try:
                dao.emit_event("recommendation_shown", lang=it["lang"],
                               problem_id=it["problem_id"], payload=payload)
                st.session_state[cross_shown_key].add(pid_key)
                st.session_state[impressions_key][(it["lang"], it["problem_id"], "cross_path")] = {
                    "recommendation_id": rec_id, "reason_code": "cross_path", "rank": rank,
                }
            except Exception:
                logger.debug("dashboard: 跨路径推荐展示数据异常", exc_info=True)  # l1002-86：「数据异常」用词与主区统一；跨路径前缀保两区可辨识

    for _rank, it in checked_cross:  # l930-04：渲染循环同吃预检结果（LANG_META 取值处不再裸奔）
        meta = LANG_META[it["lang"]]
        cols2 = st.columns([3, 1])
        with cols2[0]:
            with st.container(border=True):
                st.markdown(
                    f"**{meta['icon']} {meta['name']} · {html.escape(it['title'])}**"
                    f"  <span style='color:#64748B;'>难度 {it['difficulty']} · {html.escape(it['topic_title'])}</span>"
                    f"<br><span style='color:#5B5BD6;font-size:13px;'>💡 {html.escape(it['cross_reason'])}</span>",
                    unsafe_allow_html=True,
                )
        with cols2[1]:
            if st.button("去做 →", key=f"cross_{it['problem_id']}", type="secondary", use_container_width=True):
                try:
                    imp = st.session_state.get(impressions_key, {}).get(
                        (it["lang"], it["problem_id"], "cross_path"), {})
                    dao.emit_event("recommendation_clicked", lang=it["lang"], problem_id=it["problem_id"],
                                   payload={
                                       "recommendation_id": imp.get("recommendation_id", ""),
                                       "reason_code": "cross_path",
                                       "surface": "cross_path",
                                       "rank": imp.get("rank", 0),
                                   })
                except Exception:
                    # l923-07 名实订正：这个 except 包的是 recommendation_clicked 上报，
                    # 原文案写「展示异常」会把排障指向错误站点（展示侧现在有自己的 except 了）。
                    logger.debug("dashboard: 跨路径推荐点击上报异常", exc_info=True)
                navigate_to_problem(it["lang"], it["topic_slug"], it["problem_id"])


def _render_achievements(dao):
    """成就徽章展示区：已获得 / 接近达成 / 未获得三态。"""
    newly = check_achievements(dao)
    progress = get_progress_summary(dao)
    all_states = get_all_with_state(dao)

    section_title(f"🏅 成就徽章（{progress['earned']}/{progress['total']}）")

    if newly:
        for aid in newly:
            a = get_achievement(aid)
            if a:
                render_success_notice(f"🎉 解锁新成就：**{a.icon} {a.title}** — {a.description}")

    if progress["earned"] == 0:
        render_empty_state("还没有解锁任何成就", "开始做题即可获得第一枚徽章")

    cols_per_row = 4
    # 末行居中：复用 _lang_card_rows（l922-120 语言卡同款修法），余数行左右各补等宽空槽 ⇒ 整行居中且每卡仍 1/4 行宽
    for spec, offset, chunk in _lang_card_rows(all_states, cols_per_row):
        cols = st.columns(spec)
        for j, item in enumerate(chunk):
            a = item["achievement"]
            state = item["state"]
            pct = item["progress"]
            with cols[j + offset]:
                if state == "earned":
                    bg = "#FAFAFA"
                    border = "#5B5BD6"
                    opacity = "1"
                    extra = ""
                elif state == "approaching":
                    bg = "#FFFBEB"
                    border = "#F59E0B"
                    opacity = "0.85"
                    extra = f'<div style="font-size:10px;color:#D97706;margin-top:2px;">{int(pct*100)}%</div>'
                else:
                    bg = "#F1F5F9"
                    border = "#E2E8F0"
                    opacity = "0.4"
                    extra = ""
                st.markdown(
                    f'<div style="text-align:center;padding:12px;border:2px solid {border};'
                    f'border-radius:12px;background:{bg};opacity:{opacity};">'
                    f'<div style="font-size:28px;">{a.icon}</div>'
                    f'<div style="font-size:13px;font-weight:600;margin-top:4px;">{html.escape(a.title)}</div>'
                    f'<div style="font-size:12px;color:#475569;">{html.escape(a.description)}</div>'
                    f'{extra}</div>',
                    unsafe_allow_html=True,
                )


# l1002-65（l922-110 遗留同源化）：热力图 SQL 单源——tests/test_heatmap.py 引用同一常量，
# 本侧改口径（localtime/91 天）时测试编译即知，杜绝"测试测自己那份拷贝"的假绿。
HEATMAP_SQL = daily_attempts_sql(91)


def _render_heatmap(dao):
    """13 周（91 个日格）学习热力图。"""
    section_title("📅 学习热力图（最近 13 周）")

    rows = dao.conn.execute(HEATMAP_SQL).fetchall()
    if not rows:
        render_empty_state("近 13 周没有提交记录", "完成练习后可以在这里按日期回看")
        return

    activity = {r[0]: {"attempts": r[1], "passed": r[2] or 0} for r in rows}
    today = date.today()

    weeks_html = []
    for week_offset in range(12, -1, -1):
        week_cells = []
        for dow in range(7):
            d = today - timedelta(days=week_offset * 7 + (6 - dow))
            ds = d.isoformat()
            count = activity.get(ds, {}).get("attempts", 0)
            if count == 0:
                color = "#EBEDF0"
            elif count <= 2:
                color = "#C6E48B"
            elif count <= 5:
                color = "#7BC96F"
            elif count <= 10:
                color = "#239A3B"
            else:
                color = "#196127"
            week_cells.append(
                f'<div title="{ds}: {count}次提交" style="width:12px;height:12px;'
                f'background:{color};border-radius:2px;margin:1px;"></div>'
            )
        weeks_html.append(
            '<div style="display:flex;flex-direction:column;">' + "".join(week_cells) + '</div>'
        )

    legend = (
        '<div style="display:flex;align-items:center;gap:4px;margin-top:8px;font-size:12px;color:#475569;">'
        '<span>少</span>'
        '<div style="width:12px;height:12px;background:#EBEDF0;border-radius:2px;"></div>'
        '<div style="width:12px;height:12px;background:#C6E48B;border-radius:2px;"></div>'
        '<div style="width:12px;height:12px;background:#7BC96F;border-radius:2px;"></div>'
        '<div style="width:12px;height:12px;background:#239A3B;border-radius:2px;"></div>'
        '<div style="width:12px;height:12px;background:#196127;border-radius:2px;"></div>'
        '<span>多</span></div>'
    )

    st.markdown(
        '<div style="display:flex;gap:2px;overflow-x:auto;">'
        + "".join(weeks_html)
        + '</div>' + legend,
        unsafe_allow_html=True,
    )
    if activity and not is_public_deploy():
        try:
            _render_day_review(dao, activity)
        except sqlite3.Error:
            logger.warning("day review unavailable", exc_info=True)
            render_notice("暂时无法读取这天的提交，请稍后再试。")


def _activity_targets(rows):
    """一页内每门课程只校验一次资源签名，旧存档的未知课程跳过。"""
    from core.loader import load_language
    return {(lang, p.id): (topic, p) for lang in {row["lang"] for row in rows} & set(LANG_META)
            for topic in load_language(lang) for p in topic.problems}


def _render_day_review(dao, activity):
    """只在选中日期后拉取一页提交，选中版本才读取代码。"""
    day_labels = {day: f"{day} · {row['attempts']} 次提交 · {row['passed']} 次通过"
                  for day, row in reversed(activity.items())}
    day = st.selectbox("按日期回看提交", list(day_labels), format_func=day_labels.get,
                       index=None, placeholder="选择有练习记录的日期", key="activity_day")
    if day not in activity:
        return
    choices = {"全部": None, "未通过": False, "通过": True}
    choice = st.radio("提交结果", list(choices), horizontal=True, key="activity_outcome")
    passed = choices[choice]
    counts = activity[day]
    total = counts["attempts"]
    if passed is not None:
        total = counts["passed"] if passed else total - counts["passed"]
    if not total:
        st.caption("这天没有符合条件的提交。")
        return
    size = 20
    pages = (total + size - 1) // size
    page = 1
    if pages > 1:
        page = st.number_input(f"页码（共 {pages} 页）", min_value=1, max_value=pages,
                               step=1, key=f"activity_page_{day}_{choice}")
    rows = dao.attempts_on_day(day, passed=passed, limit=size, offset=(page - 1) * size)
    if not rows:
        st.caption("记录已变化，请重新选择日期。")
        return
    labels = {}
    targets = _activity_targets(rows)
    for row in rows:
        lang, pid = row["lang"], row["problem_id"]
        _, problem = targets.get((lang, pid), (None, None))
        title = problem.title if problem else pid
        course = LANG_META.get(lang, {}).get("name", lang)
        status = "通过" if row["passed"] else "未通过"
        labels[row["id"]] = f"{format_local_ts(row['ts'])[11:]} · {status} · {course} · {title} · #{row['id']}"
    selected = st.selectbox("选择当日提交", list(labels), format_func=labels.get,
                            key=f"activity_attempt_{day}_{choice}_{page}")
    row = next((item for item in rows if item["id"] == selected), None)
    if not row:
        return
    lang, pid = row["lang"], row["problem_id"]
    topic, problem = targets.get((lang, pid), (None, None))
    if st.toggle("查看提交内容和反馈", key=f"activity_preview_{selected}"):
        detail = dao.problem_attempt(lang, pid, selected)
        if detail is None:
            st.caption("这条提交已不存在。")
        else:
            st.code(detail["code"], language=code_highlight_lang(lang), wrap_lines=True)
            if detail["feedback"]:
                st.code(detail["feedback"], language="text", wrap_lines=True)
    if problem and topic:
        if st.button("回到这道题", key=f"activity_open_{selected}",
                     help="保留现有编辑内容，可在练习页对比历史版本。"):
            navigate_to_problem(lang, topic.slug, pid)
    else:
        st.caption("当前课程未收录这道题，仍可回看提交。")


def _render_recommendation_funnel(dao):
    """推荐效果漏斗：shown → clicked → completed，含 reason_code 分组。"""
    section_title("📈 推荐效果")

    window_options = {"7 天": 7, "30 天": 30, "全部": None}
    sel = st.radio("时间窗口", list(window_options.keys()), horizontal=True, key="_rec_window", label_visibility="collapsed")
    days = window_options[sel]

    funnel = dao.recommendation_funnel(days=days)
    shown, clicked, completed = funnel["shown"], funnel["clicked"], funnel["completed"]

    if shown == 0:
        render_empty_state("还没有推荐数据", "做几天题后这里会展示推荐效果漏斗", compact=True)
        return

    ctr = (clicked / shown * 100) if shown else 0
    completion = (completed / shown * 100) if shown else 0

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric("曝光", shown)
    with c2:
        st.metric("点击", clicked, f"{ctr:.0f}%")
    with c3:
        st.metric("完成", completed, f"{completion:.0f}%")
    with c4:
        click_to_complete = (completed / clicked * 100) if clicked else 0
        st.metric("点击→完成", f"{click_to_complete:.0f}%")

    rc_data = dao.recommendation_funnel_by_reason(days=days)
    if rc_data:
        with st.expander("按推荐策略分组"):
            header = "| 策略 | 曝光 | 点击 | 完成 | CTR |\n|---|---|---|---|---|\n"
            rows_md = []
            for rc, d in sorted(rc_data.items(), key=lambda x: -x[1]["shown"]):
                s, cl, co = d["shown"], d["clicked"], d["completed"]
                r_ctr = f"{cl/s*100:.0f}%" if s else "—"
                rows_md.append(f"| {rc} | {s} | {cl} | {co} | {r_ctr} |")
            st.markdown(header + "\n".join(rows_md))


def _render_review_health(dao, courses=None):
    """复习健康度 v2：逾期分桶、高风险题、平均间隔。"""
    section_title("💊 复习健康度", anchor="study-review")
    if courses is None:
        courses = current_course_ids()
    stats = dao.review_health_stats((lang, pid) for lang, ids in courses.items() for pid in ids)
    risk_count = stats.get("high_risk_count", len(stats["high_risk"]))
    if stats["total_pool"] == 0:
        render_empty_state("还没有进入复习循环的题目", "做对题后会自动加入间隔复习", compact=True)
        return

    avg_interval = stats.get("avg_interval", 0)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric("复习池", stats["total_pool"])
    with c2:
        color = "🟢" if stats["total_due"] == 0 else ("🟡" if stats["total_due"] < 5 else "🔴")
        st.metric(f"{color} 到期待复习", stats["total_due"])
    with c3:
        st.metric("高风险题", risk_count)
    with c4:
        st.metric("平均间隔", f"{avg_interval:g} 天")

    if stats["total_due"] > 0:
        b = stats["buckets"]
        if stats.get("due_today"):
            st.markdown(f"**今天到期** {stats['due_today']} 道")
        if sum(b.values()):
            st.markdown(
                f"逾期分桶：**1-3天** {b['1_3']} · **4-7天** {b['4_7']} · **>7天** {b['7_plus']}"
            )
        wrong_due = stats.get("wrong_due", 0)
        st.caption(f"有 {stats['total_due']} 道题已到期待复习。"
                   f"「到期复习」有 {stats['total_due'] - wrong_due} 道，「错题重做」有 {wrong_due} 道。")

    if stats["high_risk"]:
        with st.expander(f"⚠️ 上次失败且逾期，共 {risk_count} 题"):
            if risk_count > len(stats["high_risk"]):
                st.caption(f"这里列出逾期最久的 {len(stats['high_risk'])} 题。")
            for hr in stats["high_risk"]:
                st.markdown(f"- `{hr['problem_id']}` — 逾期 {hr['overdue_days']} 天")


def _render_rubric_trends(dao):
    """能力维度趋势：最近 30 天各维度平均分（按规范维度聚合，跨题可比）。"""
    section_title("🎯 能力维度趋势（近 30 天）")
    rows = dao.dimension_trends(days=30)
    if not rows:
        render_empty_state("还没有开放题维度评分数据", "做几道开放题后这里会展示能力趋势", compact=True)
        return

    for item in rows:
        label, avg, cnt = item["label"], item["avg"], item["count"]
        pct = min(avg / 100.0, 1.0)
        bar_color = "#EF4444" if avg < 50 else ("#F59E0B" if avg < 70 else "#10B981")
        st.markdown(
            f'<div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;">'
            f'<span style="min-width:80px;font-size:13px;">{html.escape(label)}</span>'
            f'<div style="flex:1;background:#E2E8F0;border-radius:4px;height:14px;">'
            f'<div style="width:{pct*100:.0f}%;background:{bar_color};border-radius:4px;height:14px;"></div></div>'
            f'<span style="min-width:60px;font-size:13px;color:#475569;">{avg:.0f} 分 ({cnt} 条评分)</span>'
            f'</div>',
            unsafe_allow_html=True,
        )
    weakest = rows[0]
    st.caption(f"最薄弱维度：**{weakest['label']}**（{weakest['avg']:.0f} 分），建议针对性练习。")
