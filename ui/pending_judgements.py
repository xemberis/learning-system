"""判题完成而 SQLite 暂时不可写时，保留同一会话里的原判定。"""
import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from typing import TYPE_CHECKING

import streamlit as st

from core.config import is_public_deploy
from ui.components import LANG_META, judge_result_key, render_notice

if TYPE_CHECKING:
    from core.judge import JudgeResult, PendingSave


logger = logging.getLogger(__name__)
_SESSION_KEY = "_pending_judgements"


@dataclass(frozen=True)
class _Entry:
    title: str
    pending: "PendingSave"
    passed: bool
    feedback: str


def remember(result: "JudgeResult", title: str) -> None:
    """仅保留补存必要的数据。运行输出、测试输入和参考答案不随待存列表增长。"""
    pending = result.pending_save
    if pending is None or pending.pid.startswith("AI_VARIANT::") or is_public_deploy():
        return
    entries = st.session_state.setdefault(_SESSION_KEY, {})
    entries[(pending.lang, pending.pid)] = _Entry(title, pending, result.passed, result.ai_feedback)


def awaiting_save(lang: str, pid: str) -> bool:
    return not is_public_deploy() and (lang, pid) in st.session_state.get(_SESSION_KEY, {})


def forget(lang: str, pid: str) -> None:
    st.session_state.get(_SESSION_KEY, {}).pop((lang, pid), None)


def _retry(entry: _Entry) -> None:
    from core.judge import JudgeResult, save_judgement
    from core.progress import ProgressDAO

    pending = entry.pending
    original = JudgeResult(entry.passed, None, entry.feedback, "", "", pending_save=pending)
    try:
        with closing(ProgressDAO()) as dao:
            saved = save_judgement(original, dao)
    except (OSError, sqlite3.Error):
        logger.warning("pending judgement storage unavailable", exc_info=True)
        saved = original
    if saved.pending_save is not None:
        render_notice("仍然无法写入进度。判定已保留，请稍后再试。")
        return
    cached = st.session_state.get(judge_result_key(pending.pid))
    if getattr(cached, "pending_save", None) == pending:
        if saved.replayed:
            st.session_state[judge_result_key(pending.pid)] = saved
        else:
            cached.pending_save = None
            cached.history_only = saved.history_only
    forget(pending.lang, pending.pid)
    st.toast("已补入历史，保留了更新的学习进度" if saved.history_only else "已确认学习进度，不会重复计分")
    st.rerun()


def render_pending_judgements() -> None:
    entries = st.session_state.get(_SESSION_KEY)
    if not entries or is_public_deploy():
        return
    with st.container(key="pending_judgements_panel"), st.expander(f"待保存判定 · {len(entries)} 份 · 刷新或退出前请补存"):
        st.caption("切换题目或页面后仍可在这里补存。只写入原提交和反馈，不会重新执行代码或调用 AI。")
        keys = list(entries)

        def description(key):
            item = entries[key]
            course = LANG_META.get(key[0], {}).get("name", key[0])
            return f"{course} · {item.title} · {'通过' if item.passed else '未通过'}"

        if len(keys) > 1:
            labels = {f"{description(key)} · {key[1]}": key for key in keys}
            chosen = st.selectbox("选择待保存的判定", list(labels), key="pending_judgement_select")
            selected = labels[chosen]
        else:
            selected = keys[0]
            st.text(description(selected))
            st.caption(entries[selected].pending.pid)
        entry = entries[selected]
        if st.toggle("核对原提交", key=f"pending_show_{entry.pending.pid}"):
            st.code(entry.pending.code, language="text", wrap_lines=True)
        if st.button("补存这次判定", key=f"pending_retry_{entry.pending.pid}"):
            _retry(entry)
