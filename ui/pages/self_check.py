"""Two-step case practice. A choice is graded locally and reasoning is self-assessed."""
import json
import sqlite3

import streamlit as st

from core.config import is_public_deploy
from core.self_check import FIRST_ANSWER_PREFIX, assess, exercise_page, freeze_answer, save_check, saved_check
from ui.components import lesson_box, section_title, render_notice, render_info_notice


def render_check(dao, topic, problem, on_pass):
    pid = problem.id
    page, phase, due = exercise_page(problem, topic, dao)
    slot = f"pilot:{phase}:{pid}"
    is_preview = phase == "preview"
    is_exam = phase == "transfer"
    if is_preview:
        when = "本节前置题全部通过满 48 小时后"
        if due is not None:
            try:
                when = due.astimezone().isoformat(sep=" ", timespec="seconds")
            except (OverflowError, OSError, ValueError):
                when = due.isoformat(sep=" ", timespec="seconds")
        render_info_notice(f"现在可预演，不计入通过数。独立复测将于 {when} 开放，届时更换材料。")
    elif is_exam:
        st.caption("异日复测 · 请独立完成，首答保留在本机。复测后再查看讲义。")
    with st.container(key="practice_workspace"):
        left, right = st.columns([43, 57], gap="medium")
    with left:
        with st.container(border=True):
            section_title(problem.title)
            st.markdown(page["statement"])
        if not is_exam:
            with st.expander("知识点讲解", expanded=st.session_state.pop("_focused_lesson", "") == pid):
                lesson_box(topic.lesson_md)
            with st.expander("需要一点提示？"):
                st.write(problem.hints[0])
    with right:
        if is_public_deploy():
            st.caption("公开模式仅展示本机试学题面。")
            return
        section_title("你的判断")
        st.caption("选项由本机核对，解释由你对照要点评分。全程不发送给模型。")
        try:
            _answer(dao, problem, page, phase, slot, on_pass)
        except sqlite3.Error:
            render_notice("本机暂时无法保存。请保留作答，稍后重试。")


def _answer(dao, problem, page, phase, slot, on_pass):
    pid = problem.id
    first_key = f"{FIRST_ANSWER_PREFIX}{phase}:{pid}"
    first = json.loads(dao.get_meta(first_key, "null"))
    answer = st.session_state.get(slot)
    first_result = saved_check(dao, pid, page, first) if first else None
    if first:
        with st.expander("查看本机首答"):
            st.write(page["options"][first["choice"]])
            st.text(first["reason"])
            if first_result is not None:
                st.write(first_result[1])
                st.caption("首答已保存。重新作答会生成一条新记录。")
    if not answer:
        draft = slot + ":text"
        choice = st.radio("选择一项", page["options"], index=None, key=slot + ":pick")
        reason = st.text_area("写下依据或验收步骤", key=draft, height=140,
                              placeholder="你依据哪条记录？换一种输入时，你预期发生什么？")
        if st.button("锁定回答并核对", key=slot + ":lock", type="primary"):
            if choice is None or not reason.strip():
                render_notice("请先选择一项，并写下你的判断依据。")
                return
            answer = freeze_answer(dao, pid, phase, page["options"].index(choice), reason)
            st.session_state[slot] = answer
            st.rerun()
        if first and first_result is None:
            if st.button("继续核对首答", key=slot + ":recall"):
                st.session_state[slot] = first
                st.rerun()
        return

    st.markdown("**已锁定的回答**")
    st.write(page["options"][answer["choice"]])
    st.text(answer["reason"])
    match = answer["choice"] == page["correct"]
    st.markdown("**选择正确 · 4 分**" if match else "**选择有误 · 0 分**")
    st.markdown(page["reference_answer"])
    st.caption("对照已写出的证据逐项自评，每项 2 分。选择正确、关键项达标且合计至少 8 分通过。")
    done = st.session_state.get(slot + ":done")
    marks = []
    attempt_id = "".join(c for c in answer["ts"] if c.isdigit())
    for i, label in enumerate(page["rubric"]):
        key = f"{slot}:mark:{attempt_id}:{i}"
        if done and done.get("replayed"):
            break
        if done:
            marks.append(done["marks"][i])
            st.write(("✓ " if marks[-1] else "○ ") + label)
        else:
            evidence = st.radio(("关键项 · " if i == 0 else "") + label,
                                ("未写到", "已写到"), horizontal=True, key=key)
            marks.append(evidence == "已写到")
    if not done:
        passed, score, comment = assess(page, answer, marks)
        st.caption(f"自评 {score}/10 · " + ("符合本题要求" if passed else "仍需补充"))
        preview = phase == "preview"
        if st.button("查看预演结果" if preview else "保存自评结果", key=slot + ":save", type="primary"):
            feedback = f"预演 {score}/10 · {comment}（不计进度）"
            if not preview:
                result = save_check(dao, problem, page, phase, answer, marks)
                if result.retryable:
                    render_notice(result.ai_feedback)
                    return
                if result.pending_save is not None:
                    render_notice("结果未保存，请稍后重试。")
                    return
                passed = result.passed
                feedback = result.ai_feedback
                if result.replayed:
                    feedback = "重复提交，沿用上次结果。 " + feedback
                if result.history_only:
                    feedback += " 本次只补入历史，当前进度不变。"
            st.session_state[slot + ":done"] = dict(marks=marks, passed=passed,
                                                     replayed=not preview and result.replayed,
                                                     feedback=feedback)
            st.rerun()
    else:
        st.write(done["feedback"])
        if done["passed"] and phase != "preview":
            on_pass()
    if st.button("重新作答", key=slot + ":retry"):
        st.session_state.pop(slot, None)
        st.session_state.pop(slot + ":done", None)
        st.rerun()
