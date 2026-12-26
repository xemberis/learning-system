"""Learning paths & milestone progression endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from api.deps import get_dao
from core.config import ai_disabled, is_public_deploy
from core.diagnostic import get_diagnostic_result
from core.loader import find_problem, load_language
from core.paths import (
    get_milestone_topics_flat,
    load_all_paths,
    load_path,
    milestone_topic_keys,
    resolve_milestone_exercises,
)
from core.progress import ProgressDAO
from core.self_check import transfer_readiness
from ui.components import LANG_META

router = APIRouter(prefix="/api/paths", tags=["paths"])


def _resolve_milestone(milestone, lang_cache: dict):
    inv = {}
    for lang, slug in milestone_topic_keys(milestone):
        if lang not in lang_cache:
            lang_cache[lang] = {t.slug: t for t in load_language(lang)}
        topic = lang_cache[lang].get(slug)
        if topic:
            inv[(lang, slug)] = [(lang, p.id) for p in topic.problems]
    chosen, missing = resolve_milestone_exercises(milestone, inv)
    return [{"lang": lang, "problem_id": pid} for lang, pid in chosen], missing


@router.get("")
def list_paths(dao: ProgressDAO = Depends(get_dao)):
    paths = load_all_paths()
    status_snapshot = dao.all_problems_status()
    lang_cache: dict = {}
    tr_by_pid = {t["problem_id"]: t for t in transfer_readiness(dao)}

    items = []
    for path in paths:
        unique = {}
        has_missing = False
        ready_transfers = 0
        for m in path.milestones:
            probs, missing = _resolve_milestone(m, lang_cache)
            if missing:
                has_missing = True
            for p in probs:
                unique[(p["lang"], p["problem_id"])] = p
                tr = tr_by_pid.get(p["problem_id"])
                if tr and tr["status"] == "ready":
                    ready_transfers += 1
        prog = dao.milestone_progress(list(unique.values()), status=status_snapshot)
        items.append({
            "id": path.id,
            "title": path.title,
            "subtitle": path.subtitle,
            "icon": path.icon,
            "estimated_hours": path.estimated_hours,
            "milestone_count": len(path.milestones),
            "solved": prog["solved"],
            "total": prog["total"],
            "pct": round(prog["pct"] * 100, 1),
            "has_missing": has_missing,
            "ready_transfers": ready_transfers,
        })
    diag = None if is_public_deploy() else get_diagnostic_result(dao)
    return {"paths": items, "diagnostic": diag}


@router.get("/{path_id}")
def get_path_detail(path_id: str, pause_ai: bool = False, dao: ProgressDAO = Depends(get_dao)):
    path = load_path(path_id)
    if not path:
        raise HTTPException(status_code=404, detail=f"路径不存在：{path_id}")

    status_snapshot = dao.all_problems_status()
    lang_cache: dict = {}
    tr_by_pid = {t["problem_id"]: t for t in transfer_readiness(dao)}
    local_only = pause_ai or ai_disabled()

    # Emit path_started once
    if not is_public_deploy() and not dao.get_meta(f"path_started:{path.id}"):
        try:
            dao.emit_event("path_started", path_id=path.id)
            dao.set_meta(f"path_started:{path.id}", "1")
        except Exception:
            pass

    resolved = {}
    for m in path.milestones:
        probs, missing = _resolve_milestone(m, lang_cache)
        prog = dao.milestone_progress(probs, status=status_snapshot)
        resolved[m.id] = (probs, missing, prog, prog["pct"] >= 1.0 and not missing)

    milestones_out = []
    for idx, m in enumerate(path.milestones):
        probs, missing, prog, is_complete = resolved[m.id]
        if is_complete and not is_public_deploy() and not dao.get_meta(f"milestone_done:{path.id}:{m.id}"):
            try:
                dao.emit_event("path_milestone_completed", path_id=path.id, milestone_id=m.id)
                dao.set_meta(f"milestone_done:{path.id}:{m.id}", "1")
            except Exception:
                pass
        prereqs_met = all(resolved[pid][3] for pid in m.prereqs if pid in resolved)
        prereq_names = [x.title for x in path.milestones if x.id in m.prereqs]

        next_problem = None
        remaining_open = 0
        for row in probs:
            lang, pid = row["lang"], row["problem_id"]
            st = status_snapshot.get((lang, pid))
            if st == "solved":
                continue
            topic, prob = find_problem(lang, pid)
            if not topic or not prob:
                continue
            if local_only and prob.judge_mode == "ai_open":
                remaining_open += 1
                continue
            if next_problem is None:
                next_problem = {
                    "lang": lang,
                    "topic_slug": topic.slug,
                    "problem_id": pid,
                    "title": prob.title,
                    "status": st or "unseen",
                }

        topics_out = []
        for lang, slug in get_milestone_topics_flat(m):
            if lang not in lang_cache:
                lang_cache[lang] = {t.slug: t for t in load_language(lang)}
            t = lang_cache[lang].get(slug)
            topics_out.append({
                "lang": lang,
                "lang_name": LANG_META.get(lang, {}).get("name", lang),
                "slug": slug,
                "title": t.title if t else slug,
                "first_problem_id": t.problems[0].id if (t and t.problems) else None,
            })

        selected_out = []
        transfers = []
        for pid in m.problem_ids:
            if pid in missing:
                continue
            lang = pid.split("/", 2)[0]
            topic, prob = find_problem(lang, pid)
            if not topic or not prob:
                continue
            tr = tr_by_pid.get(pid)
            if tr:
                transfers.append(tr)
            selected_out.append({
                "lang": lang,
                "lang_name": LANG_META.get(lang, {}).get("name", lang),
                "topic_slug": topic.slug,
                "problem_id": pid,
                "title": prob.title,
                "judge_mode": prob.judge_mode,
                "status": status_snapshot.get((lang, pid), "unseen"),
                "transfer": tr,
            })

        milestones_out.append({
            "index": idx,
            "id": m.id,
            "title": m.title,
            "description": m.description,
            "estimated_hours": m.estimated_hours,
            "graduation_project": m.graduation_project,
            "solved": prog["solved"],
            "total": prog["total"],
            "pct": round(prog["pct"] * 100, 1),
            "is_complete": is_complete,
            "prereqs_met": prereqs_met,
            "prereq_names": prereq_names,
            "missing": missing,
            "next_problem": next_problem,
            "remaining_open": remaining_open,
            "topics": topics_out,
            "selected_problems": selected_out,
            "transfers": transfers,
        })

    optional_out = []
    for pid in path.optional_problem_ids:
        lang = pid.split("/", 2)[0]
        topic, prob = find_problem(lang, pid)
        if topic and prob:
            optional_out.append({
                "lang": lang,
                "lang_name": LANG_META.get(lang, {}).get("name", lang),
                "topic_slug": topic.slug,
                "problem_id": pid,
                "title": prob.title,
                "status": status_snapshot.get((lang, pid), "unseen"),
            })

    return {
        "id": path.id,
        "title": path.title,
        "subtitle": path.subtitle,
        "icon": path.icon,
        "estimated_hours": path.estimated_hours,
        "milestones": milestones_out,
        "optional_problems": optional_out,
    }
