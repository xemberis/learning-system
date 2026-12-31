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


def extract_behavior_signals(
    dao: ProgressDAO, *, days: Optional[int] = 30, problem_key=None, ratings_only=False,
) -> Dict:
    """Return one observation per saved attempt, newest submission first."""
    from datetime import datetime
    from core.attempt_observations import assessed_attempt
    from core.progress import _local_time_window
    from core.record_time import utc_sort_key

    window = _local_time_window(days) if days is not None else "record_utc(ts) IS NOT NULL"
    where = " AND lang=? AND problem_id=?" if problem_key else ""
    attempts = dao.conn.execute(
        "SELECT id, lang, problem_id, passed, record_utc(ts) AS stamp FROM attempts "
        f"WHERE problem_id NOT GLOB 'AI_VARIANT::*' AND {window}{where} "
        "ORDER BY stamp DESC, id DESC", problem_key or (),
    ).fetchall()
    owners = {n: (lang, pid) for n, lang, pid, _, _ in attempts}
    telemetry = defaultdict(list)
    skips = defaultdict(list)
    feedback = []
    latest, legacy = {}, {}
    kinds = ["attempt_telemetry", "self_check_assessed"]
    if not ratings_only:
        kinds.extend(["problem_skipped", "feedback_verified"])
    lang, pid = problem_key or (None, None)
    for ev in dao.iter_events_by_type(kinds, days=days, lang=lang, problem_id=pid):
        key = (ev["lang"] or "", ev["problem_id"] or "")
        kind = ev["event_type"]
        if kind == "problem_skipped":
            skips[key].append(ev)
        elif kind == "feedback_verified":
            feedback.append(ev)
        else:
            payload = ev["payload"]
            n = payload.get("attempt_id")
            if type(n) is int and owners.get(n) == key:
                latest.setdefault((n, kind), ev)
            elif "attempt_id" not in payload and type(payload.get("passed")) is bool:
                legacy.setdefault(key, ev)

    for n, lang, pid, passed, stamp in attempts:
        key = (lang, pid)
        event = latest.get((n, "self_check_assessed")) or latest.get((n, "attempt_telemetry"))
        if event is None and not telemetry[key] and key in legacy:
            # Pre-ID clients used whole seconds. A synchronous notification
            # can fall in the saved second or cross the next clock tick.
            prev = legacy[key]
            clock = utc_sort_key(prev["created_at"])
            if clock and prev["payload"]["passed"] == bool(passed):
                delta = datetime.fromisoformat(clock[:19]) - datetime.fromisoformat(stamp[:19])
                if delta.total_seconds() in (0, 1):
                    event = prev
        # Keep a blank observation when telemetry failed. Otherwise the prior
        # attempt's duration and uncertainty would look like current evidence.
        payload = (event or {}).get("payload", {})
        telemetry[key].append({**(event or {}), "payload": {
            **assessed_attempt(passed, payload), "attempt_id": n,
        }})
    return {
        "telemetry_by_problem": dict(telemetry),
        "skips_by_problem": dict(skips),
        "feedback_events": feedback,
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


def _overconfident(telemetry):
    """Use the last rated submission for confidence, not the last packet."""
    flagged = set()
    for key, events in telemetry.items():
        for event in events:
            payload = event["payload"]
            if payload["confidence"] == "unknown":
                continue
            if payload["calibration"] == "overconfident":
                flagged.add(key)
            break
    return flagged


def _fast_topics(dao, telemetry):
    topics = set()
    for (lang, pid), events in telemetry.items():
        current = events[0]["payload"]
        duration = current["duration_sec"]
        if not current["passed"] or type(duration) is not int or duration > 20:
            continue
        if "/" in pid and (len(events) >= 2 or dao.attempt_count(lang, pid) >= 2):
            topics.add((lang, pid.split("/")[1]))
    return topics


def recommendation_signals(dao: ProgressDAO, *, days: int = 30):
    rows = extract_behavior_signals(dao, days=days, ratings_only=True)["telemetry_by_problem"]
    return _overconfident(rows), _fast_topics(dao, rows)


def overconfident_problem_keys(dao: ProgressDAO, *, days: int = 30) -> set[Tuple[str, str]]:
    rows = extract_behavior_signals(dao, days=days, ratings_only=True)["telemetry_by_problem"]
    return _overconfident(rows)


def rote_risk_topics(dao: ProgressDAO, *, days: int = 30) -> set[Tuple[str, str]]:
    rows = extract_behavior_signals(dao, days=days, ratings_only=True)["telemetry_by_problem"]
    return _fast_topics(dao, rows)


def problem_diagnostic_badges(
    dao: ProgressDAO,
    problem_keys: Iterable[Tuple[str, str]],
) -> Dict[Tuple[str, str], List[Dict]]:
    """Return compact diagnostic tags for mistake/review cards."""
    keys = list(dict.fromkeys(problem_keys))
    if not keys:
        return {}
    # A raw streak can exist in an old log even after a separate status update.
    # The review badge is reserved for currently wrong exercises.
    misses = {(row["lang"], row["problem_id"]): row["misses"]
              for row in dao.repeated_mistakes(keys)}
    signals = extract_behavior_signals(dao, days=60, ratings_only=True)
    overconf = _overconfident(signals["telemetry_by_problem"])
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
    """Separate present-day diagnosis from evidence available before each switch."""
    from collections import Counter
    from core.attempt_observations import assessed_attempt, linked_events

    rows = dao.conn.execute(
        "SELECT id, lang, problem_id, passed, record_utc(ts) AS stamp FROM attempts "
        "WHERE problem_id NOT GLOB 'AI_VARIANT::*' ORDER BY stamp ASC, id ASC"
    ).fetchall()
    valid = [row for row in rows if row[4] is not None]
    owners = {number: (lang, pid) for number, lang, pid, _, _ in valid}
    topics = defaultdict(list)
    for number, lang, pid, ok, stamp in valid:
        parts = pid.split("/")
        if len(parts) >= 2:
            topics[lang, parts[1]].append((number, pid, bool(ok), stamp))

    # A tied group has no defensible first/last record after cross-device import.
    # Omit transitions touching it rather than inventing an order or bridging it.
    intervals = {}
    ambiguous = 0
    for seq in topics.values():
        times = Counter(item[3] for item in seq)
        for source, target in zip(seq, seq[1:]):
            number, pid, passed, start = source
            _, other, next_passed, end = target
            if pid == other:
                continue
            if times[start] > 1 or times[end] > 1:
                ambiguous += 1
                continue
            intervals[number] = (start, end, passed, next_passed)

    latest, before_switch = {}, {}
    for number, kind, stamp, event in linked_events(dao, owners):
        if stamp is None:
            continue
        latest.setdefault((number, kind), event)
        if number in intervals:
            start, end, _, _ = intervals[number]
            # SQLite CURRENT_TIMESTAMP in older telemetry has whole seconds.
            if (stamp >= start or stamp == start[:19] + ".0") and stamp < end:
                before_switch.setdefault((number, kind), event)

    def observation(events, number, passed):
        payload = (events.get((number, "self_check_assessed"))
                   or events.get((number, "attempt_telemetry")) or {})
        return assessed_attempt(passed, payload)

    # Coverage describes the latest state, not a historical predictor.
    history = defaultdict(list)
    for number, lang, pid, passed, _ in valid:
        history[lang, pid].append(observation(latest, number, passed))
    skipped = set(dao.conn.execute(
        "SELECT DISTINCT lang, problem_id FROM learning_events WHERE event_type='problem_skipped' "
        "AND lang IS NOT NULL AND problem_id NOT GLOB 'AI_VARIANT::*'"
    ))
    state_counts = Counter()
    for key in set(history) | skipped:
        past = history[key][::-1]
        state_counts[diagnose_problem_state(past, past)["state"]] += 1
    total_eval = sum(state_counts.values())
    insufficient = state_counts["insufficient_evidence"]
    determined = total_eval - insufficient
    coverage_rate = round(determined / total_eval, 3) if total_eval else None

    baseline_after_pass, baseline_after_fail, behavior_flagged_next = [0, 0], [0, 0], [0, 0]
    rated = 0
    for number, (_, _, passed, next_passed) in intervals.items():
        bucket = baseline_after_pass if passed else baseline_after_fail
        bucket[0] += int(next_passed)
        bucket[1] += 1
        source = observation(before_switch, number, passed)
        if source["confidence"] != "unknown":
            rated += 1
        if source["calibration"] == "overconfident":
            behavior_flagged_next[0] += int(next_passed)
            behavior_flagged_next[1] += 1

    total_transitions = len(intervals)
    note = (f"同专题跨题 {total_transitions} 次，其中 {rated} 次在换题前有把握度记录，"
            f"高把握但未通过或含不确定项的有 {behavior_flagged_next[1]} 次。")
    if behavior_flagged_next[1] < min_samples:
        note += f"该组不足 {min_samples} 次，暂不据此比较策略。"
    else:
        note += "历史结果仅供观察，不能据此推断策略效果。"
    if ambiguous or len(rows) != len(valid):
        note += f"另有 {len(rows)-len(valid)} 条时间无效，{ambiguous} 次换题先后不明，未计入回放。"
    return {
        "total_evaluated": total_eval,
        "determined_count": determined,
        "insufficient_evidence_count": insufficient,
        "coverage_rate": coverage_rate,
        "state_counts": dict(state_counts),
        "transitions_total": total_transitions,
        "rated_transitions": rated,
        "invalid_clock_count": len(rows)-len(valid),
        "ambiguous_transitions": ambiguous,
        "flagged_sample_sufficient": behavior_flagged_next[1] >= min_samples,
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
        "honesty_note": note,
    }
