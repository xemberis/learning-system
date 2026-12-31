"""Mistakes, spaced-repetition due reviews, weak topics, and review-queue continuation."""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query

from api.deps import get_dao
from core.behavior_diag import problem_diagnostic_badges
from core.config import ai_disabled, is_public_deploy
from core.loader import find_problem, load_language
from core.progress import ProgressDAO, format_local_ts
from core.self_check import transfer_readiness
from ui.components import ALL_LANGS, LANG_META

router = APIRouter(prefix="/api/mistakes", tags=["mistakes"])


def _can_grade(problem, local_only: bool) -> bool:
    return bool(problem) and not (local_only and getattr(problem, "judge_mode", None) == "ai_open")


def _lookup_for_keys(keys):
    key_set = set(keys)
    langs = {lang for lang, _ in key_set if lang in ALL_LANGS}
    return {
        (lang, p.id): (topic, p)
        for lang in langs
        for topic in load_language(lang)
        for p in topic.problems
        if (lang, p.id) in key_set
    }


def _match_mistakes(mistakes, lang: Optional[str], query: str, only_available: bool, local_only: bool, lookup):
    terms = query.casefold().split()
    out = []
    for row in mistakes:
        if lang and row["lang"] != lang:
            continue
        topic, prob = lookup.get((row["lang"], row["problem_id"]), (None, None))
        if only_available and not _can_grade(prob, local_only):
            continue
        if terms:
            text = " ".join((
                row["lang"],
                LANG_META.get(row["lang"], {}).get("name", ""),
                row["problem_id"],
                topic.title if topic else "",
                prob.title if prob else "",
            )).casefold()
            if not all(term in text for term in terms):
                continue
        out.append(row)
    return out


def _wrong_candidates(rows, lookup, local_only: bool):
    for row in rows:
        lang, pid = row["lang"], row["problem_id"]
        topic, problem = lookup.get((lang, pid), (None, None))
        if topic and _can_grade(problem, local_only):
            yield lang, pid, topic, problem


def _due_candidates(dao: ProgressDAO, local_only: bool, scope: Optional[str] = None):
    lookup = {
        (lang, p.id): (topic, p)
        for lang in ALL_LANGS if scope is None or lang == scope
        for topic in load_language(lang)
        for p in topic.problems
        if _can_grade(p, local_only)
    }
    for lang, pid in dao.current_due_dates(lookup, exclude_wrong=True):
        topic, problem = lookup[lang, pid]
        yield lang, pid, topic, problem


def pick_next_review(
    dao: ProgressDAO,
    queue: str,
    current: Optional[tuple[str, str]] = None,
    *,
    scope: Optional[str] = None,
    previous_lane: Optional[str] = None,
    topic_slug: Optional[str] = None,
    query: str = "",
    pause_ai: bool = False,
) -> Optional[dict]:
    local_only = pause_ai or ai_disabled()
    lanes = ("wrong", "due") if (queue == "mixed" and previous_lane == "due") else (
        ("due", "wrong") if queue == "mixed" else (queue,)
    )
    for lane in lanes:
        if lane == "wrong":
            rows = dao.mistake_index()
            lookup = _lookup_for_keys((r["lang"], r["problem_id"]) for r in rows)
            if query:
                rows = _match_mistakes(rows, scope, query, False, local_only, lookup)
            candidates = _wrong_candidates(rows, lookup, local_only)
        else:
            candidates = _due_candidates(dao, local_only, scope)
        for l, pid, topic, prob in candidates:
            if (l, pid) == current or (scope is not None and l != scope):
                continue
            if topic_slug is None or topic.slug == topic_slug:
                return {
                    "lang": l,
                    "topic_slug": topic.slug,
                    "problem_id": pid,
                    "title": prob.title,
                    "lane": lane,
                }
    return None


@router.get("")
def get_mistakes(
    lang: str = "",
    query: str = "",
    only_available: bool = False,
    pause_ai: bool = False,
    wrong_page: int = Query(1, ge=1),
    wrong_page_size: int = Query(20, ge=1, le=50),
    due_page: int = Query(1, ge=1),
    due_page_size: int = Query(50, ge=1, le=100),
    dao: ProgressDAO = Depends(get_dao),
):
    local_only = pause_ai or ai_disabled()
    mistakes = dao.mistake_index()
    lookup = _lookup_for_keys((r["lang"], r["problem_id"]) for r in mistakes)
    matched = _match_mistakes(mistakes, lang or None, query, only_available, local_only, lookup)
    wrong_total = len(matched)
    wrong_pages = max(1, (wrong_total + wrong_page_size - 1) // wrong_page_size)
    wrong_page = min(wrong_page, wrong_pages)
    page_slice = matched[(wrong_page - 1) * wrong_page_size: wrong_page * wrong_page_size]
    if page_slice and not is_public_deploy():
        page_slice = dao.mistake_page(page_slice)

    badges_map = problem_diagnostic_badges(dao, [(m["lang"], m["problem_id"]) for m in page_slice])

    wrong_items = []
    for m in page_slice:
        topic, prob = lookup.get((m["lang"], m["problem_id"]), (None, None))
        wrong_items.append({
            "lang": m["lang"],
            "lang_name": LANG_META.get(m["lang"], {}).get("name", m["lang"]),
            "topic_slug": topic.slug if topic else None,
            "topic_title": topic.title if topic else "",
            "problem_id": m["problem_id"],
            "title": prob.title if prob else m["problem_id"],
            "ts": format_local_ts(m["ts"]),
            "available": bool(topic and prob),
            "can_grade": _can_grade(prob, local_only),
            "code": None if is_public_deploy() else m.get("code", ""),
            "ai_feedback": None if is_public_deploy() else m.get("ai_feedback", ""),
            "badges": badges_map.get((m["lang"], m["problem_id"]), []),
        })

    due_total = dao.get_due_reviews_total(exclude_wrong=True)
    due_pages = max(1, (due_total + due_page_size - 1) // due_page_size)
    due_page = min(due_page, due_pages)
    due_rows = dao.get_due_reviews(limit=due_page_size, exclude_wrong=True, offset=(due_page - 1) * due_page_size)
    today = date.today()
    due_items = []
    for r in due_rows:
        topic, prob = find_problem(r["lang"], r["problem_id"])
        overdue = 0
        if r.get("next_due_date"):
            try:
                overdue = max(0, (today - date.fromisoformat(r["next_due_date"])).days)
            except ValueError:
                overdue = 0
        due_items.append({
            "lang": r["lang"],
            "lang_name": LANG_META.get(r["lang"], {}).get("name", r["lang"]),
            "topic_slug": topic.slug if topic else None,
            "problem_id": r["problem_id"],
            "title": prob.title if prob else r["problem_id"],
            "interval_days": r.get("interval_days", 0),
            "next_due_date": r.get("next_due_date"),
            "overdue_days": overdue,
            "available": bool(topic and prob),
            "can_grade": _can_grade(prob, local_only),
        })

    # Weak topics + repeated misses
    repeated = []
    if lookup:
        for row in dao.repeated_mistakes(lookup)[:4]:
            topic, prob = lookup.get((row["lang"], row["problem_id"]), (None, None))
            if topic and prob:
                repeated.append({
                    "lang": row["lang"],
                    "lang_name": LANG_META.get(row["lang"], {}).get("name", row["lang"]),
                    "topic_slug": topic.slug,
                    "topic_title": topic.title,
                    "problem_id": row["problem_id"],
                    "title": prob.title,
                    "misses": row["misses"],
                    "has_lesson": bool((topic.lesson_md or "").strip()),
                })

    topic_stats = {}
    for m in mistakes:
        topic, prob = lookup.get((m["lang"], m["problem_id"]), (None, None))
        if topic and prob:
            key = (m["lang"], topic.slug)
            g = topic_stats.setdefault(key, {
                "lang": m["lang"],
                "lang_name": LANG_META.get(m["lang"], {}).get("name", m["lang"]),
                "topic_slug": topic.slug,
                "topic_title": topic.title,
                "count": 0,
                "first_problem_id": prob.id,
                "first_title": prob.title,
                "can_grade": False,
            })
            g["count"] += 1
            if not g["can_grade"] and _can_grade(prob, local_only):
                g["first_problem_id"] = prob.id
                g["first_title"] = prob.title
                g["can_grade"] = True

    weak_topics = sorted(topic_stats.values(), key=lambda x: -x["count"])
    ready_transfers = [t for t in transfer_readiness(dao) if t["status"] == "ready"]
    wrong_scopes = {lang for lang, _, _, _ in _wrong_candidates(mistakes, lookup, local_only)}
    due_scopes = {lang for lang, _, _, _ in _due_candidates(dao, local_only)}

    return {
        "counts": {
            "wrong_total": len(mistakes),
            "wrong_matched": wrong_total,
            "due_total": due_total,
            "ready_transfers": len(ready_transfers),
        },
        "queue_scopes": {"mixed": sorted(wrong_scopes | due_scopes), "due": sorted(due_scopes)},
        "available_langs": sorted({r["lang"] for r in mistakes}),
        "wrong": {"items": wrong_items, "page": wrong_page, "pages": wrong_pages},
        "due": {"items": due_items, "page": due_page, "pages": due_pages},
        "weak_topics": weak_topics,
        "repeated_misses": repeated,
        "ready_transfers": ready_transfers,
    }


@router.get("/next")
def get_next_review(
    queue: str = "mixed",
    current_lang: Optional[str] = None,
    current_pid: Optional[str] = None,
    scope: Optional[str] = None,
    lane: Optional[str] = None,
    topic_slug: Optional[str] = None,
    query: str = "",
    pause_ai: bool = False,
    dao: ProgressDAO = Depends(get_dao),
):
    current = (current_lang, current_pid) if (current_lang and current_pid) else None
    nxt = pick_next_review(
        dao, queue, current,
        scope=scope or None, previous_lane=lane or None, topic_slug=topic_slug or None,
        query=query, pause_ai=pause_ai,
    )
    return {"next": nxt}
