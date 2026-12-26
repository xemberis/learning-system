"""Dashboard analytics, validity/calibration, heatmap day-review, reports, and data portability."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response

from api.deps import get_dao
from api.schemas import ImportPayloadRequest, RecommendationEventRequest
from core.achievements import check_achievements, get_all_with_state, get_progress_summary
from core.config import is_public_deploy
from core.data_portability import export_file_bytes, export_json, import_archive_once, read_archive
from core.loader import load_language
from core.progress import ProgressDAO, daily_attempts_sql, format_local_ts
from core.recommend import course_counts, cross_recommend, current_course_ids, recommend
from core.report import CALIBER_NOTE, generate_report, report_to_html, report_to_markdown
from core.research_export import build_validity_summary, export_research_csv, export_research_jsonl
from ui.components import ALL_LANGS, LANG_META, recommendation_details

router = APIRouter(prefix="/api", tags=["dashboard"])


def _activity_targets(rows):
    return {
        (lang, p.id): (topic, p)
        for lang in ({r["lang"] for r in rows} & set(LANG_META))
        for topic in load_language(lang)
        for p in topic.problems
    }


@router.get("/dashboard")
def get_dashboard(
    funnel_days: Optional[int] = Query(None),
    validity_days: Optional[int] = Query(30),
    pause_ai: bool = False,
    dao: ProgressDAO = Depends(get_dao),
):
    newly = check_achievements(dao)
    streak = dao.daily_streak()
    history = dao.summary_by_lang()
    courses = current_course_ids()
    summary = course_counts(dao, courses, history)
    total_attempts = dao.total_attempts()
    lang_counts = dao.lang_attempt_counts()

    # 14-day zero-filled trend
    daily = dao.attempts_by_day(days=14)
    today = date.today()
    daily_map = {r["date"]: r for r in daily}
    trend_14d = []
    for i in range(13, -1, -1):
        ds = (today - timedelta(days=i)).isoformat()
        row = daily_map.get(ds, {"attempts": 0, "passed": 0})
        trend_14d.append({"date": ds, "attempts": row["attempts"], "passed": row["passed"]})

    # 91-day heatmap
    heat_rows = dao.conn.execute(daily_attempts_sql(91)).fetchall()
    heatmap = [
        {"date": r[0], "attempts": r[1], "passed": r[2] or 0}
        for r in heat_rows
    ]

    # Recommendations
    plan = recommend(n=5, dao=dao, pause_ai=pause_ai)
    recs = [{**it, "reason_detail": recommendation_details(it)} for it in plan]
    cross = cross_recommend(n=3, dao=dao, pause_ai=pause_ai)

    # Review health
    review_health = dao.review_health_stats()
    avg_interval = dao.conn.execute("SELECT AVG(interval_days) FROM review_state").fetchone()[0] or 0
    review_health["avg_interval"] = round(float(avg_interval), 1)

    # Achievements
    ach_progress = get_progress_summary(dao)
    ach_items = [
        {
            "id": item["achievement"].id,
            "title": item["achievement"].title,
            "icon": item["achievement"].icon,
            "description": item["achievement"].description,
            "category": item["achievement"].category,
            "state": item["state"],
            "progress": round(item["progress"] * 100),
        }
        for item in get_all_with_state(dao)
    ]

    # Recent activity
    recent = dao.recent_attempts(limit=15)
    targets = _activity_targets(recent)
    recent_out = []
    for r in recent:
        topic, prob = targets.get((r["lang"], r["problem_id"]), (None, None))
        recent_out.append({
            "lang": r["lang"],
            "lang_name": LANG_META.get(r["lang"], {}).get("name", r["lang"]),
            "topic_slug": topic.slug if topic else None,
            "problem_id": r["problem_id"],
            "title": prob.title if prob else r["problem_id"],
            "passed": r["passed"],
            "ts": format_local_ts(r["ts"]),
        })

    # Language progress
    languages = []
    for lang in ALL_LANGS:
        s = summary.get(lang, {"solved": 0, "wrong": 0, "total": 0})
        total = len(courses[lang])
        languages.append({
            "id": lang,
            **LANG_META[lang],
            "solved": s.get("solved", 0),
            "wrong": s.get("wrong", 0),
            "total": total,
            "attempts": lang_counts.get(lang, {}).get("attempts", 0),
            "pct": round(s.get("solved", 0) / total * 100, 1) if total else 0.0,
        })

    return {
        "caliber_note": CALIBER_NOTE,
        "overview": {
            "streak": streak,
            "total_attempts": total_attempts,
            "grand_solved": sum(s.get("solved", 0) for s in summary.values()),
            "grand_wrong": sum(s.get("wrong", 0) for s in summary.values()),
            "history_total": sum(r.get("total", 0) for r in history.values()),
            "current_total": sum(s["total"] for s in summary.values()),
        },
        "trend_14d": trend_14d,
        "languages": languages,
        "recommendations": recs,
        "cross_recommendations": cross,
        "review_health": review_health,
        "rubric_trends": dao.dimension_trends(days=30),
        "funnel": dao.recommendation_funnel(days=funnel_days),
        "funnel_by_reason": dao.recommendation_funnel_by_reason(days=funnel_days),
        "validity": build_validity_summary(dao, days=validity_days),
        "achievements": {"summary": ach_progress, "newly_unlocked": newly, "items": ach_items},
        "heatmap": heatmap,
        "recent": recent_out,
    }


@router.post("/recommendations/event")
def log_recommendation_event(body: RecommendationEventRequest, dao: ProgressDAO = Depends(get_dao)):
    if is_public_deploy():
        return {"ok": True}
    dao.emit_event(
        body.event_type,
        lang=body.lang,
        problem_id=body.problem_id,
        payload={
            "recommendation_id": body.recommendation_id,
            "reason_code": body.reason_code,
            "surface": body.surface,
            "rank": body.rank,
        },
    )
    return {"ok": True}


@router.get("/dashboard/day-attempts")
def get_day_attempts(
    day: str,
    passed: Optional[bool] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
    dao: ProgressDAO = Depends(get_dao),
):
    if is_public_deploy():
        raise HTTPException(status_code=403, detail="公开部署模式不开放按日回看")
    rows = dao.attempts_on_day(day, passed=passed, limit=page_size + 1, offset=(page - 1) * page_size)
    has_more = len(rows) > page_size
    rows = rows[:page_size]
    targets = _activity_targets(rows)
    items = []
    for r in rows:
        topic, prob = targets.get((r["lang"], r["problem_id"]), (None, None))
        items.append({
            "id": r["id"],
            "lang": r["lang"],
            "lang_name": LANG_META.get(r["lang"], {}).get("name", r["lang"]),
            "topic_slug": topic.slug if topic else None,
            "problem_id": r["problem_id"],
            "title": prob.title if prob else r["problem_id"],
            "available": bool(topic and prob),
            "passed": r["passed"],
            "ts": format_local_ts(r["ts"]),
        })
    return {"day": day, "page": page, "has_more": has_more, "items": items}


@router.get("/reports")
def get_report(
    days: int = Query(7, ge=1, le=365),
    format: str = Query("json"),
    dao: ProgressDAO = Depends(get_dao),
):
    report = generate_report(dao, days=days)
    tag = {7: "week", 30: "month"}.get(days, f"d{days}")
    today_s = date.today().isoformat()
    if format == "md":
        md = report_to_markdown(report)
        return PlainTextResponse(
            content=md,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="learning_report_{tag}_{today_s}.md"'},
        )
    if format == "html":
        html_doc = report_to_html(report)
        return Response(
            content=html_doc.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="learning_report_{tag}_{today_s}.html"'},
        )
    return {
        "report": report,
        "markdown": report_to_markdown(report),
        "html": report_to_html(report),
        "period_tag": tag,
    }


@router.get("/data/export")
def export_data(dao: ProgressDAO = Depends(get_dao)):
    if is_public_deploy():
        raise HTTPException(status_code=403, detail="公开部署模式不提供进度导出")
    today_s = date.today().isoformat()
    db_path = getattr(dao, "db_path", None)
    if db_path and db_path != ":memory:":
        content = export_file_bytes(Path(db_path).resolve())
    else:
        content = export_json(dao).encode("utf-8")
    return Response(
        content=content,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="learning_data_{today_s}.json"'},
    )


@router.post("/data/import/preview")
def preview_import(body: ImportPayloadRequest):
    if is_public_deploy():
        raise HTTPException(status_code=403, detail="公开部署模式不提供进度导入")
    try:
        text = body.content.lstrip("\ufeff")
        data = read_archive(text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "counts": {
            "attempts": len(data["attempts"]),
            "review_state": len(data["review_state"]),
            "rubric_scores": len(data["rubric_scores"]),
            "learning_events": len(data["learning_events"]),
            "problems_status": len(data["problems_status"]),
            "meta": len(data["meta"]),
        }
    }


@router.post("/data/import/confirm")
def confirm_import(body: ImportPayloadRequest, dao: ProgressDAO = Depends(get_dao)):
    if is_public_deploy():
        raise HTTPException(status_code=403, detail="公开部署模式不提供进度导入")
    try:
        data = read_archive(body.content.lstrip("\ufeff"))
        stats = import_archive_once(dao, data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if stats is None:
        return {"duplicate": True, "stats": None}
    return {"duplicate": False, "stats": stats}


@router.get("/data/research-export")
def research_export(format: str = Query("csv"), dao: ProgressDAO = Depends(get_dao)):
    if is_public_deploy():
        raise HTTPException(status_code=403, detail="公开部署模式不提供研究数据导出")
    today_s = date.today().isoformat()
    if format == "jsonl":
        content = export_research_jsonl(dao)
        return PlainTextResponse(
            content=content,
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="learning_research_{today_s}.jsonl"'},
        )
    content = export_research_csv(dao)
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="learning_research_{today_s}.csv"'},
    )
