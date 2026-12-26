"""Diagnostic test UI — 首次诊断 + 路径推荐。"""

import math
import sqlite3
import time

import streamlit as st

from core.config import is_public_deploy
from core.loader import load_language
from core.diagnostic import (
    DIAGNOSTIC_QUESTIONS,
    diagnostic_review,
    evaluate_diagnostic,
    get_diagnostic_result,
    save_diagnostic_result,
)
from core.progress import ProgressDAO
from ui.components import hero, navigate_to_problem, render_info_notice, render_notice, render_success_notice

SESSION_RESULT_KEY = "_session_diagnostic_result"

# l923-14（授权出处：docs/insights 之外的信箱档 zcode-bridge/done/l922-112-diag-retake-state.result.md
# 的「改动留授权」出口，由主班派单 l923-14 放行）：
# retake_diagnostic 从「布尔标志」升级为**带时间戳的一次性意图**——点「重新测试」记时间戳，
# 结果页一到手即消费清除，超时（10 分钟）自动失效。修的是「点了重测又中途切走 ⇒ 旧答案已被清、
# 标志无人复位 ⇒ 下次进页直落问卷，看起来像从没测过」这条在册中断残留。
RETAKE_INTENT_TTL_SECONDS = 600.0


def _now() -> float:
    """时间戳源；单独抽一层是为了让超时夹具可 monkeypatch，而不动全局 time 模块。"""
    return time.time()


def _retake_intent_state() -> str:
    """重测意图的现状：none / active / expired / invalid。

    取值口径（四处站点见 tests/test_diagnostic_retake_state.py 的源码形状桩）：
      None / False → none（未点过、或提交后复位过）
      True         → active（**旧布尔协议兼容**：无时间戳可依，放行一次；生产码已不再写 True，
                     只有历史会话与既有测试夹具会造出这形态，结果页一到手即被 pop）
      数值时间戳    → 距 _now() 在 TTL 内为 active，超时为 expired
      其它/不可解析 → invalid（脏值，按无意图处理）
    本函数**只读不写**：清除统一由路由层 `_consume_retake_intent` 做，保证「一处理一次」。
    """
    raw = st.session_state.get("retake_diagnostic")
    if raw is None or raw is False:
        return "none"
    if raw is True:
        return "active"
    try:
        age = _now() - float(raw)
    except (TypeError, ValueError, OverflowError):
        return "invalid"
    if not math.isfinite(age) or age < 0:
        return "invalid"
    return "expired" if age > RETAKE_INTENT_TTL_SECONDS else "active"


def _consume_retake_intent() -> None:
    """结果页已渲染＝意图用完：连 expired/invalid/False 一起清干净，不留陈旧形态。"""
    st.session_state.pop("retake_diagnostic", None)


def render_diagnostic():
    hero("学习诊断", "2 分钟快速测试，帮你找到最适合的学习起点")

    dao = None if is_public_deploy() else ProgressDAO()
    try:
        existing = st.session_state.get(SESSION_RESULT_KEY) if dao is None else get_diagnostic_result(dao)

        if existing and _retake_intent_state() != "active":
            _consume_retake_intent()
            _render_result(existing, dao)
        else:
            _render_quiz(dao)
    finally:
        if dao is not None:
            dao.close()


def _question_text(question):
    title, _, code = question["question"].partition("\n```python\n")
    st.markdown(f"**{title}**")
    if code:
        st.code(code.removesuffix("\n```"), language="python")


def _render_quiz(dao):
    render_info_notice("按第一感觉选择即可。诊断只推荐学习起点，不限制后续课程。")
    if is_public_deploy():
        st.caption("本次选择和结果只保留在当前会话中。")
    else:
        st.caption("提交后可逐题回顾。本机保存最近一次选择与结果，学习记录导出时一并包含。")

    answers = {}
    for i, q in enumerate(DIAGNOSTIC_QUESTIONS):
        with st.container(border=True):
            st.caption(f"第 {i+1} / {len(DIAGNOSTIC_QUESTIONS)} 题")
            _question_text(q)
            key = f"diag_{q['id']}"
            choice = st.radio(
                f"第 {i+1} 题选择答案",
                options=list(range(len(q["options"]))),
                format_func=lambda x, opts=q["options"]: opts[x],
                key=key,
                label_visibility="collapsed",
                index=None,  # 不预选第一项，避免用户没看题就误提交
            )
        answers[q["id"]] = choice

    unanswered = [i + 1 for i, q in enumerate(DIAGNOSTIC_QUESTIONS)
                  if answers.get(q["id"]) is None]

    col1, col2 = st.columns(2)
    with col1:
        if st.button("提交诊断", type="primary", use_container_width=True):
            if unanswered:
                render_notice(f"还有 {len(unanswered)} 题未作答：第 {', '.join(map(str, unanswered))} 题。")
            else:
                result = evaluate_diagnostic(answers)
                if is_public_deploy():
                    st.session_state[SESSION_RESULT_KEY] = result
                else:
                    try:
                        save_diagnostic_result(dao, result)
                    except sqlite3.Error:
                        render_notice("保存诊断失败，已保留当前选择和上次结果。请稍后再次点击「提交诊断」。")
                        return
                st.session_state["retake_diagnostic"] = False
                st.rerun()
    with col2:
        if st.button("跳过诊断", use_container_width=True):
            st.session_state.route = "paths"
            st.rerun()


def _open_review_topic(lang, slug):
    topic = next((item for item in load_language(lang) if item.slug == slug), None)
    if not topic or not topic.problems:
        st.session_state["_diagnostic_topic_error"] = True
        return
    navigate_to_problem(lang, slug, topic.problems[0].id, open_lesson=True,
                        return_to="diagnostic", in_callback=True)


def _render_result(result, dao):
    score = result["total_correct"]
    total = result["total_questions"]
    rec = result["recommendation"]

    render_success_notice(f"诊断完成！答对 {score}/{total} 题")

    st.markdown("### 推荐学习路径")
    render_info_notice(rec["message"])

    col1, col2 = st.columns(2)
    with col1:
        if st.button("按推荐开始学习", type="primary", use_container_width=True):
            st.session_state.route = "path_detail"
            st.session_state.selected_path_id = rec["path"]
            # 定位到推荐的里程碑，路径页会自动展开它
            st.session_state.selected_milestone_id = rec.get("milestone", "")
            st.rerun()
    with col2:
        if st.button("我自己选路径", use_container_width=True):
            st.session_state.route = "paths"
            st.rerun()

    rows = diagnostic_review(result)
    if rows:
        st.markdown("### 逐题回顾")
        if st.session_state.pop("_diagnostic_topic_error", False):
            render_notice("这个专题暂时没有可用练习。你仍可查看解析，或到「查找练习」里找同类题。")
        st.caption("先看答错的题。打开对应专题可以直接看讲义、做练习。")
        for index, row in enumerate(rows):
            question = row["question"]
            lang, slug, topic = question["topic"]
            outcome = "答对" if row["correct"] else "答错"
            with st.expander(f"第 {row['number']} 题 · {topic} · {outcome}", expanded=index == 0):
                _question_text(question)
                st.write(f"我的选择　{row['selected']}")
                if not row["correct"]:
                    st.write(f"正确选项　{row['expected']}")
                st.markdown(question["explanation"])
                st.button(f"去学「{topic}」", key=f"study_diag_{question['id']}",
                          on_click=_open_review_topic, args=(lang, slug))
    else:
        st.caption("这份诊断没有可核对的逐题记录。重新测试后可查看每题解析。")

    st.markdown("---")
    if st.button("重新测试"):
        # 清空旧答案，避免重测时旧选项仍是选中态
        for q in DIAGNOSTIC_QUESTIONS:
            st.session_state.pop(f"diag_{q['id']}", None)
        # l923-14：写**时间戳**而不是 True —— 一次性意图，超时自动失效，
        # 中途切走不再把用户永久留在问卷页（旧答案已被清，见模块头注）。
        st.session_state["retake_diagnostic"] = _now()
        st.rerun()
