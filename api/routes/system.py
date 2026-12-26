"""System bootstrap, home workbench, and cross-course catalog routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from api.deps import get_dao, runtime_flags
from core.achievements import get_progress_summary
from core.catalog import catalog_results
from core.config import is_public_deploy
from core.diagnostic import get_diagnostic_result
from core.loader import load_language
from core.paths import load_all_paths, milestone_topic_keys, resolve_milestone_exercises
from core.progress import ProgressDAO, format_local_ts
from core.recommend import course_counts, current_course_ids, recommend
from core.self_check import transfer_readiness
from ui.components import ALL_LANGS, LANG_META, recommendation_details

router = APIRouter(prefix="/api", tags=["system"])


def _summarize_paths(dao: ProgressDAO, paths, status_snapshot: dict, lang_cache: dict) -> list[dict]:
    """Single-pass summary of all learning paths reusing loaded language caches."""
    path_cards: list[dict] = []
    for path in paths:
        unique = {}
        for m in path.milestones:
            inv = {}
            for lang, slug in milestone_topic_keys(m):
                if lang not in lang_cache:
                    lang_cache[lang] = {t.slug: t for t in load_language(lang)}
                topic = lang_cache[lang].get(slug)
                if topic:
                    inv[(lang, slug)] = [(lang, p.id) for p in topic.problems]
            chosen, _missing = resolve_milestone_exercises(m, inv)
            for lang, pid in chosen:
                unique[(lang, pid)] = {"lang": lang, "problem_id": pid}
        prog = dao.milestone_progress(list(unique.values()), status=status_snapshot)
        path_cards.append({
            "id": path.id,
            "title": path.title,
            "subtitle": path.subtitle,
            "icon": path.icon,
            "estimated_hours": path.estimated_hours,
            "milestone_count": len(path.milestones),
            "solved": prog["solved"],
            "total": prog["total"],
            "pct": round(prog["pct"] * 100, 1),
        })
    return path_cards


@router.get("/bootstrap")
def bootstrap(dao: ProgressDAO = Depends(get_dao)):
    flags = runtime_flags()
    courses = current_course_ids()
    history = dao.summary_by_lang()
    current = course_counts(dao, courses, history)
    keys = ((lang, pid) for lang, ids in courses.items() for pid in ids)
    due_count = len(dao.current_due_dates(keys, exclude_wrong=True))
    wrong_count = sum(row["wrong"] for row in current.values())
    transfers = transfer_readiness(dao)
    ready_transfers = sum(1 for t in transfers if t["status"] == "ready")
    return {
        **flags,
        "security_notice_seen": bool(dao.get_meta_ts("security_notice_seen")),
        "languages": [
            {"id": lang, **LANG_META[lang], "total": len(courses.get(lang, []))}
            for lang in ALL_LANGS
        ],
        "counts": {
            "due": due_count,
            "wrong": wrong_count,
            "ready_transfers": ready_transfers,
        },
    }


@router.post("/security-notice/dismiss")
def dismiss_security_notice(dao: ProgressDAO = Depends(get_dao)):
    if not is_public_deploy():
        dao.set_meta("security_notice_seen", "done")
    return {"ok": True}


@router.get("/home")
def get_home(pause_ai: bool = False, dao: ProgressDAO = Depends(get_dao)):
    history = dao.summary_by_lang()
    courses = current_course_ids()
    current = course_counts(dao, courses, history)
    grand_problems = sum(map(len, courses.values()))
    grand_solved = sum(row["solved"] for row in current.values())
    grand_wrong = sum(row["wrong"] for row in current.values())
    grand_attempted = sum(row["total"] for row in current.values())
    historical_attempted = sum(row.get("total", 0) for row in history.values())
    saved_wrong = sum(row.get("wrong", 0) for row in history.values())

    keys = ((lang, pid) for lang, ids in courses.items() for pid in ids)
    due_count = len(dao.current_due_dates(keys, exclude_wrong=True))
    plan = recommend(n=1, dao=dao, pause_ai=pause_ai)
    next_item = None
    if plan:
        it = dict(plan[0])
        it["reason_detail"] = recommendation_details(it)
        next_item = it

    status_snapshot = dao.all_problems_status()
    lang_cache: dict = {}
    paths = load_all_paths()
    path_cards = _summarize_paths(dao, paths, status_snapshot, lang_cache)
    pilot_card = next((c for c in path_cards if c["id"] == "ai_product"), None)
    transfers = transfer_readiness(dao)
    diag = None if is_public_deploy() else get_diagnostic_result(dao)

    languages = []
    for lang in ALL_LANGS:
        stats = current[lang]
        total = len(courses.get(lang, []))
        solved = stats.get("solved", 0)
        attempted = stats.get("total", 0)
        languages.append({
            "id": lang,
            **LANG_META[lang],
            "total": total,
            "solved": solved,
            "wrong": stats.get("wrong", 0),
            "attempted": attempted,
            "historical_solved": history.get(lang, {}).get("solved", 0),
            "pass_rate_attempted": round(solved / attempted * 100) if attempted else 0,
            "pct": round(solved / total * 100, 1) if total else 0.0,
        })

    return {
        "totals": {
            "problems": grand_problems,
            "solved": grand_solved,
            "wrong": grand_wrong,
            "attempted": grand_attempted,
            "historical_attempted": historical_attempted,
            "saved_wrong": saved_wrong,
            "due": due_count,
        },
        "next_action": next_item,
        "diagnostic": diag,
        "streak": dao.daily_streak(),
        "achievements": get_progress_summary(dao),
        "pilot": pilot_card,
        "transfers": transfers,
        "paths": path_cards,
        "languages": languages,
    }


@router.get("/catalog")
def search_catalog(
    query: str = "",
    lang: str = "",
    state: str = "all",
    local_only: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=50),
    dao: ProgressDAO = Depends(get_dao),
):
    private = not is_public_deploy()
    if state == "draft" and not private:
        state = "all"
    drafts = dao.editor_draft_dates() if private else {}
    target_langs = [lang] if (lang and lang in ALL_LANGS) else list(ALL_LANGS)
    courses = {l: load_language(l) for l in target_langs}
    if private and not lang and state == "draft":
        for d_lang, _ in drafts:
            courses.setdefault(d_lang, [])
    statuses = {}
    for l, topics in courses.items():
        ids = (p.id for t in topics for p in t.problems)
        statuses.update({(l, pid): val for pid, val in dao.statuses_for(l, ids).items()})
    rows = catalog_results(courses, statuses, drafts, query=query, state=state, local_only=local_only)
    total = len(rows)
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, pages)
    slice_rows = rows[(page - 1) * page_size: page * page_size]
    return {
        "total": total,
        "page": page,
        "pages": pages,
        "page_size": page_size,
        "items": [
            {
                "lang": item.lang,
                "lang_name": LANG_META.get(item.lang, {}).get("name", item.lang),
                "problem_id": item.pid,
                "title": item.title,
                "topic": item.topic,
                "topic_slug": item.slug,
                "status": item.status,
                "saved_at": format_local_ts(item.saved_at) if item.saved_at else None,
                "excerpt": item.excerpt,
                "is_open": item.is_open,
                "available": item.available,
            }
            for item in slice_rows
        ],
    }


@router.get("/catalog/draft")
def get_catalog_draft(lang: str, problem_id: str, dao: ProgressDAO = Depends(get_dao)):
    if is_public_deploy():
        raise HTTPException(status_code=403, detail="公开部署模式不提供本机草稿")
    draft = dao.get_editor_draft(lang, problem_id)
    if not draft:
        raise HTTPException(status_code=404, detail="草稿不存在")
    return {"code": draft[0], "saved_at": format_local_ts(draft[1])}
