"""Behavior-sequence diagnosis and strategy replay (03 Behavior2Value + 04 AWARE + 06 Meta-R1).

Key principles:
- Diagnose from multi-signal observable traces (duration, retries, confidence, skips),
  never from a single skip or surface length.
- Explicitly allow 'insufficient_evidence' (keep unknown) instead of forcing labels.
- Report diagnosis coverage alongside accuracy, and never overclaim on small samples.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from core.metacognition import calibration_outcome, normalize_confidence
from core.progress import ProgressDAO

DIAG_STATES = (
    "overconfident_gap",
    "stuck_disambiguate",
    "rote_check_needed",
    "stable_progress",
    "insufficient_evidence",
)


def extract_behavior_signals(dao: ProgressDAO, *, days: Optional[int] = 30) -> Dict:
    """Load structured behavioral events grouped by (lang, problem_id)."""
    events = dao.events_by_type(
        ("attempt_telemetry", "self_check_assessed", "problem_skipped", "feedback_verified"),
        days=days,
    )
    telemetry_by_problem: Dict[Tuple[str, str], List[Dict]] = defaultdict(list)
    skips_by_problem: Dict[Tuple[str, str], List[Dict]] = defaultdict(list)
    feedback_events: List[Dict] = []

    for ev in events:
        etype = ev["event_type"]
        key = (ev.get("lang") or "", ev.get("problem_id") or "")
        if etype in ("attempt_telemetry", "self_check_assessed"):
            telemetry_by_problem[key].append(ev)
        elif etype == "problem_skipped":
            skips_by_problem[key].append(ev)
        elif etype == "feedback_verified":
            feedback_events.append(ev)

    return {
        "telemetry_by_problem": dict(telemetry_by_problem),
        "skips_by_problem": dict(skips_by_problem),
        "feedback_events": feedback_events,
    }


def diagnose_problem_state(
    history_rows: Sequence[Dict],
    telemetry_rows: Sequence[Dict] = (),
    skip_rows: Sequence[Dict] = (),
    *,
    has_unseen_sibling: bool = False,
) -> Dict:
    """Classify a problem's current learning state from observable behavior traces.

    history_rows: newest-first sequence of {'passed': bool, ...}
    telemetry_rows: newest-first sequence of event dicts or payload dicts
    skip_rows: newest-first sequence of skip event dicts
    """
    payloads = [row["payload"] if isinstance(row, dict) and "payload" in row else row for row in telemetry_rows]
    payloads = [p for p in payloads if isinstance(p, dict)]

    # 1. Overconfidence gap: latest rated attempt was high confidence yet failed / had uncertain items
    for p in payloads:
        conf = normalize_confidence(p.get("confidence"))
        if conf == "unknown":
            continue
        passed = bool(p.get("passed"))
        has_uncertain = bool(p.get("uncertain_count"))
        cal = p.get("calibration") or calibration_outcome(conf, passed, has_uncertain=has_uncertain)
        if cal == "overconfident":
            return {
                "state": "overconfident_gap",
                "evidence": ["最近一次高把握作答未通过或存在不确定项"],
                "action_hint": "先对照关键证据复核偏差，再决定立即重练或做同构题",
            }
        break

    # 2. Repeated failures or long duration failure -> stuck disambiguation
    consecutive_misses = 0
    for row in history_rows:
        if row.get("passed"):
            break
        consecutive_misses += 1
    if consecutive_misses >= 2:
        return {
            "state": "stuck_disambiguate",
            "evidence": [f"连续未通过 {consecutive_misses} 次"],
            "action_hint": "建议先做 10 秒定位：区分是概念理解、边界条件还是代码/表达组织卡点",
        }
    if history_rows and not history_rows[0].get("passed"):
        latest_dur = payloads[0].get("duration_sec") if payloads else None
        if isinstance(latest_dur, (int, float)) and latest_dur >= 300:
            return {
                "state": "stuck_disambiguate",
                "evidence": [f"单次用时较长（{int(latest_dur)} 秒）且未通过"],
                "action_hint": "可先核对讲义概念或用最小样例分段检查，避免反复盲试",
            }

    # 3. Fast repeat/review pass with unseen sibling -> rote memorization check
    if history_rows and history_rows[0].get("passed") and has_unseen_sibling:
        latest_dur = payloads[0].get("duration_sec") if payloads else None
        if len(history_rows) >= 2 and isinstance(latest_dur, (int, float)) and latest_dur <= 20:
            return {
                "state": "rote_check_needed",
                "evidence": [f"复做/复习仅用 {int(latest_dur)} 秒即通过"],
                "action_hint": "建议用一道同专题新题核验迁移，避免仅记住原题答案",
            }

    # 4. Stable progress: >= 2 valid attempts and latest passed without risk signals
    if len(history_rows) >= 2 and history_rows[0].get("passed"):
        return {
            "state": "stable_progress",
            "evidence": ["多次作答且最近一次稳定通过"],
            "action_hint": "可继续推进下一阶段或等待间隔复习检验保持",
        }

    # 5. Insufficient evidence: single skip, single observation, or sparse signals -> keep unknown
    evidence = []
    if len(skip_rows) == 1 and not history_rows:
        evidence.append("仅有一次跳过记录，保留原因未知")
    elif not history_rows and not payloads:
        evidence.append("尚无足够作答观测")
    else:
        evidence.append("观测次数较少，暂不作能力或动机推断")
    return {
        "state": "insufficient_evidence",
        "evidence": evidence,
        "action_hint": "保留未知状态，按常规顺序继续练习即可",
    }


def overconfident_problem_keys(dao: ProgressDAO, *, days: int = 30) -> set[Tuple[str, str]]:
    """Problems whose most recent rated attempt was high-confidence yet failed/uncertain."""
    signals = extract_behavior_signals(dao, days=days)
    flagged: set[Tuple[str, str]] = set()
    for key, evs in signals["telemetry_by_problem"].items():
        for ev in evs:
            p = ev["payload"]
            conf = normalize_confidence(p.get("confidence"))
            if conf == "unknown":
                continue
            cal = p.get("calibration") or calibration_outcome(
                conf, bool(p.get("passed")), has_uncertain=bool(p.get("uncertain_count"))
            )
            if cal == "overconfident":
                flagged.add(key)
            break
    return flagged


def rote_risk_topics(dao: ProgressDAO, *, days: int = 30) -> set[Tuple[str, str]]:
    """(lang, topic_slug) pairs where a fast repeat pass suggests offering an unseen sibling."""
    signals = extract_behavior_signals(dao, days=days)
    topics: set[Tuple[str, str]] = set()
    for (lang, pid), evs in signals["telemetry_by_problem"].items():
        if not evs:
            continue
        p = evs[0]["payload"]
        dur = p.get("duration_sec")
        if p.get("passed") and isinstance(dur, (int, float)) and dur <= 20:
            cnt = dao.attempt_count(lang, pid)
            if cnt >= 2 and "/" in pid:
                parts = pid.split("/")
                if len(parts) >= 2:
                    topics.add((lang, parts[1]))
    return topics


def problem_diagnostic_badges(
    dao: ProgressDAO,
    problem_keys: Iterable[Tuple[str, str]],
) -> Dict[Tuple[str, str], List[Dict]]:
    """Return compact diagnostic tags for mistake/review cards."""
    keys = list(dict.fromkeys(problem_keys))
    if not keys:
        return {}
    misses = dao.consecutive_failures_map(keys)
    overconf = overconfident_problem_keys(dao, days=60)
    signals = extract_behavior_signals(dao, days=60)
    badges: Dict[Tuple[str, str], List[Dict]] = {}
    for key in keys:
        tags: List[Dict] = []
        m = misses.get(key, 0)
        if m >= 2:
            tags.append({"code": "stuck", "label": f"连续未通过 {m} 次", "tone": "danger"})
        if key in overconf:
            tags.append({"code": "overconfident", "label": "高把握偏差", "tone": "warn"})
        evs = signals["telemetry_by_problem"].get(key) or []
        if evs and evs[0]["payload"].get("uncertain_count"):
            tags.append({"code": "uncertain", "label": "含不确定项", "tone": "info"})
        if tags:
            badges[key] = tags
    return badges


def evaluate_strategy_replay(dao: ProgressDAO, *, min_samples: int = 10) -> Dict:
    """Read-only historical replay: diagnosis coverage + naive vs. behavior-enhanced baseline."""
    rows = dao.conn.execute(
        "SELECT lang, problem_id, passed, ts FROM attempts "
        "WHERE problem_id NOT GLOB 'AI_VARIANT::*' ORDER BY julianday(ts) ASC, id ASC"
    ).fetchall()
    signals = extract_behavior_signals(dao, days=None)
    by_problem: Dict[Tuple[str, str], List[Dict]] = defaultdict(list)
    for lang, pid, passed, ts in rows:
        by_problem[(lang, pid)].append({"passed": bool(passed), "ts": ts})

    all_keys = set(by_problem) | set(signals["skips_by_problem"])
    determined = 0
    insufficient = 0
    state_counts: Dict[str, int] = defaultdict(int)
    for key in all_keys:
        hist = list(reversed(by_problem.get(key, [])))
        diag = diagnose_problem_state(
            hist,
            signals["telemetry_by_problem"].get(key, []),
            signals["skips_by_problem"].get(key, []),
        )
        st = diag["state"]
        state_counts[st] += 1
        if st == "insufficient_evidence":
            insufficient += 1
        else:
            determined += 1

    total_eval = determined + insufficient
    coverage_rate = round(determined / total_eval, 3) if total_eval else None

    # Replay next-item pass rate within same topic: baseline (last pass vs fail) vs behavior-flagged
    overconf_keys = overconfident_problem_keys(dao, days=3650)
    by_topic: Dict[Tuple[str, str], List[Tuple[str, bool]]] = defaultdict(list)
    for lang, pid, passed, _ts in rows:
        parts = pid.split("/")
        if len(parts) >= 2:
            by_topic[(lang, parts[1])].append((pid, bool(passed)))

    baseline_after_pass = [0, 0]   # [passed_next, total_next]
    baseline_after_fail = [0, 0]
    behavior_flagged_next = [0, 0]
    for (lang, _slug), seq in by_topic.items():
        for i in range(len(seq) - 1):
            pid_curr, ok_curr = seq[i]
            pid_next, ok_next = seq[i + 1]
            if pid_next == pid_curr:
                continue  # only evaluate transitions to a different problem in the same topic
            bucket = baseline_after_pass if ok_curr else baseline_after_fail
            bucket[1] += 1
            bucket[0] += int(ok_next)
            if (lang, pid_curr) in overconf_keys:
                behavior_flagged_next[1] += 1
                behavior_flagged_next[0] += int(ok_next)

    total_transitions = baseline_after_pass[1] + baseline_after_fail[1]
    return {
        "total_evaluated": total_eval,
        "determined_count": determined,
        "insufficient_evidence_count": insufficient,
        "coverage_rate": coverage_rate,
        "state_counts": dict(state_counts),
        "transitions_total": total_transitions,
        "sample_sufficient": total_transitions >= min_samples,
        "min_samples": min_samples,
        "baseline_after_pass": {
            "passed": baseline_after_pass[0],
            "total": baseline_after_pass[1],
            "rate": round(baseline_after_pass[0] / baseline_after_pass[1], 3) if baseline_after_pass[1] else None,
        },
        "baseline_after_fail": {
            "passed": baseline_after_fail[0],
            "total": baseline_after_fail[1],
            "rate": round(baseline_after_fail[0] / baseline_after_fail[1], 3) if baseline_after_fail[1] else None,
        },
        "behavior_flagged_next": {
            "passed": behavior_flagged_next[0],
            "total": behavior_flagged_next[1],
            "rate": round(behavior_flagged_next[0] / behavior_flagged_next[1], 3) if behavior_flagged_next[1] else None,
        },
        "honesty_note": (
            f"当前跨题迁移样本仅 {total_transitions} 次（不足 {min_samples} 次），区间仍宽，尚不足以对策略优劣下结论。"
            if total_transitions < min_samples
            else "基于本机同专题跨题历史回放，供观察基线与行为信号的区分度。"
        ),
    }
