"""学习报告生成——周报/月报导出，本机可用，不依赖用户系统。"""
from datetime import date, timedelta
from typing import Dict, List, Optional

from core.progress import ProgressDAO
from core.recommend import all_problems, _current_status, _topic_weakness
from ui.components import ALL_LANGS, LANG_META

# l922-106：口径注记的单一事实源。
# 这句原本只写在面板页面（ui/pages/dashboard.py 报告区的 st.caption，l923-11 实测现值 :232；
# 原注写的 :189 是 l922-106 时点数，此后该文件长了 40+ 行早已失真），下载的 .md/.html
# 与「预览报告」都不含它——注记随文件流失，跨期纵向对比失真的风险被带走。
# 现在 report_to_markdown / report_to_html 两条渲染出口与面板 caption **直接引用本常量**
# （l923-11 后面板同步是构造性事实，不再是人工义务；l1002-83 订正——原注「面板 caption
# 保留不删」「文案改动须与 a-47/c-04 的面板同步」两句已过期）。
# tests/test_report_markdown_contract.py 有同句用例兜底。
CALIBER_NOTE = "口径提示：任务条数口径随阅读合并规则变更，不同期的周报/月报条数不可直接纵向比较。"
ACTIVITY_NOTE = "同一道题重复提交按多次计；题数按课程和题目去重，首次通过指本机记录中的第一次通过。"


def generate_report(dao: Optional[ProgressDAO] = None, days: int = 7) -> Dict:
    """生成最近 N 天的学习报告。"""
    if not isinstance(days, int) or isinstance(days, bool) or days < 1:
        raise ValueError("报告天数必须是正整数")
    end_day = date.today()
    start_day = end_day - timedelta(days=days - 1)
    own = dao is None
    d = dao or ProgressDAO()
    try:
        summary = d.summary_by_lang()
        streak = d.daily_streak()
        total_attempts = d.total_attempts()
        activity = d.report_activity(start_day.isoformat(), end_day.isoformat())
        items = all_problems()
        status = _current_status(d, items)
        weakness = _topic_weakness(items, status)
        due_reviews = d.get_due_reviews_total(exclude_wrong=True)
        available = {(p["lang"], p["problem_id"]) for p in items}
        redo = {key for key, state in status.items() if state == "wrong"}
        course_due = d.current_due_dates(available - redo)
        from core.research_export import build_validity_summary
        validity = build_validity_summary(d, days=days)
        validity_summary = validity if validity.get("has_observations") else None
        ready_transfers = validity["transfers"]["ready_count"]
    finally:
        if own:
            d.close()

    grand_solved = sum(s.get("solved", 0) for s in summary.values())
    grand_wrong = sum(s.get("wrong", 0) for s in summary.values())

    # 未尝试的专题也有探索分值，只有存在待改错题才把它列为报告里的薄弱项。
    evidence = {f"{p['lang']}/{p['topic_slug']}" for p in items if (p["lang"], p["problem_id"]) in redo}
    weak_topics = sorted(((key, score) for key, score in weakness.items() if key in evidence),
                         key=lambda x: -x[1])[:5]

    # 各语言进度
    lang_progress = {}
    for lang in ALL_LANGS:
        keys = [key for key in available if key[0] == lang]
        total = len(keys)
        solved = sum(status.get(key) == "solved" for key in keys)
        lang_progress[lang] = {
            "name": LANG_META[lang]["name"],
            "icon": LANG_META[lang]["icon"],
            "total": total,
            "solved": solved,
            "pct": round(solved / total * 100, 1) if total else 0.0,
        }

    return {
        "period_days": days,
        "generated_date": end_day.isoformat(),
        "period_start": start_day.isoformat(),
        "period_end": end_day.isoformat(),
        "streak": streak,
        "total_attempts": total_attempts,
        "period_attempts": activity["submissions"],
        "period_passed": activity["pass_events"],
        "period_exercises": activity["exercises"],
        "period_first_passes": activity["first_passes"],
        "grand_solved": grand_solved,
        "grand_wrong": grand_wrong,
        "weak_topics": weak_topics,
        "lang_progress": lang_progress,
        "mistakes_count": grand_wrong,
        "due_reviews": due_reviews,
        "course_solved": sum(row["solved"] for row in lang_progress.values()),
        "course_wrong": len(redo),
        "course_due_reviews": len(course_due),
        "ready_transfers": ready_transfers,
        "validity_summary": validity_summary,
    }


def _period_range(report: Dict) -> str:
    if "period_start" in report and "period_end" in report:
        return f"{report['period_start']} 至 {report['period_end']}（本地日期，含首尾）"
    return f"最近 {report['period_days']} 天"


def _period_evidence(report: Dict) -> List:
    return [(label, report[key]) for label, key in (
        ("本期练过的题目", "period_exercises"),
        ("本期首次通过的题目", "period_first_passes"),
    ) if key in report]


def _course_note(report: Dict) -> str:
    if not {"course_solved", "course_wrong", "course_due_reviews"}.issubset(report):
        return ""
    return (
        "累计数据包含旧题。各语言进度、薄弱项和建议按当前题库计算。"
        f"当前已通过 {report['course_solved']} 题，待改 {report['course_wrong']} 题，"
        f"另有 {report['course_due_reviews']} 道到期复习题。"
    )


def _build_goals(report: Dict) -> List[str]:
    """下一步建议（3 个可执行目标）——markdown 与 HTML 共用同一份逻辑。"""
    goals = []
    ready_transfers = report.get("ready_transfers", 0)
    if ready_transfers > 0:
        goals.append(f"完成 {ready_transfers} 道已开放的 48 小时异日复测（检验独立迁移）")
    wrong = report.get("course_wrong", report["grand_wrong"])
    due = report.get("course_due_reviews", report.get("due_reviews", 0))
    if wrong > 0:
        goals.append(f"清理 {wrong} 道错题——错题是最高效的学习材料")
    if report["weak_topics"]:
        top_weak = report["weak_topics"][0][0]
        goals.append(f"重点攻克 **{top_weak}** 知识点（做 3-5 道相关题）")
    if report["streak"] == 0:
        goals.append("恢复每日打卡——哪怕只做 1 道题也比断连好")
    elif report["streak"] < 7:
        goals.append(f"保持打卡到 7 天连续（当前 {report['streak']} 天）")
    else:
        goals.append(f"保持优秀节奏，当前连续 {report['streak']} 天")
    if due > 0:
        goals.append(f"完成 {due} 道到期复习题")
    return goals[:3]


_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>编程学习报告</title>
<style>
  :root { --primary: #216651; --accent: #168B70; --warning: #B76E00; --muted: #526664; }
  * { box-sizing: border-box; }
  body {
    font-family: -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    color: #192C2A; margin: 0; padding: 24px; background: #F2F5F2;
  }
  .page { max-width: 800px; margin: 0 auto; background: #fff;
           border-radius: 12px; padding: 36px 40px;
           box-shadow: 0 4px 16px rgba(23,32,51,.06); }
  h1 { font-size: 24px; margin: 0 0 4px; }
  .meta { color: var(--muted); font-size: 13px; margin-bottom: 24px; }
  h2 { font-size: 16px; margin: 28px 0 10px; padding-bottom: 6px;
       border-bottom: 2px solid #E7F2EC; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
          gap: 10px; }
  .card { background: #F7F9F7; border: 1px solid #D8E2DC; border-radius: 10px;
          padding: 12px 14px; }
  .card .num { font-size: 22px; font-weight: 700; color: var(--primary); }
  .card .lbl { font-size: 12px; color: var(--muted); margin-top: 2px; }
  table { width: 100%; border-collapse: collapse; font-size: 14px; }
  th, td { text-align: left; padding: 7px 10px; border-bottom: 1px solid #E7F2EC; }
  th { color: var(--muted); font-weight: 700; font-size: 11px;
      text-transform: uppercase; letter-spacing: .05em; }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  /* d913c-11：首列（语言名）超长折叠＋悬浮全名 */
  td:first-child { max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .bar { height: 8px; border-radius: 4px; background: #E2E8F0; min-width: 120px; }
  .bar > div { height: 8px; border-radius: 4px; background: var(--primary); }
  ol li { margin: 6px 0; line-height: 1.6; }
  .hint { color: var(--muted); font-size: 12px; margin-top: 24px;
          border-top: 1px dashed #E2E8F0; padding-top: 10px; }
  /* l922-106：口径注记随导出件走（原先只在面板 caption 里，下载即丢） */
  .caliber { color: var(--muted); font-size: 12px; background: #FFFBEB;
             border-left: 3px solid var(--warning); border-radius: 4px;
             padding: 8px 10px; margin: 0 0 20px; }
  @media print {
    body { background: #fff; padding: 0; }
    .page { box-shadow: none; border-radius: 0; padding: 0; }
    h2 { page-break-after: avoid; }
    .card, tr { page-break-inside: avoid; }
  }
</style>
</head>
<body>
<div class="page">
{content}
</div>
</body>
</html>"""


def report_to_html(report: Dict) -> str:
    """将报告转为自包含 HTML（浏览器打开后 Ctrl+P 打印或另存为 PDF）。

    零依赖替代 PDF 导出：无第三方库也能获得打印级报告。
    """
    import html as _html

    e = _html.escape
    period = report["period_days"]
    cards = "".join(f'''
        <div class="card"><div class="num">{e(str(v))}</div><div class="lbl">{e(k)}</div></div>'''
        for k, v in (
            ("连续打卡（天）", report["streak"]),
            (f"本周期提交（{period} 天）", report["period_attempts"]),
            (f"本周期通过（{period} 天）", report["period_passed"]),
            *_period_evidence(report),
            ("累计通过题数", report["grand_solved"]),
            ("待改错题", report["grand_wrong"]),
            ("到期复习（不含待改错题）", report.get("due_reviews", 0)),
        ))

    lang_rows = []
    for lang, info in report["lang_progress"].items():
        pct = info["pct"]
        lang_rows.append(f'''
        <tr><td title="{e(info['name'])}">{e(info["icon"])} {e(info["name"])}</td>
            <td class="num">{e(str(info["solved"]))} / {e(str(info["total"]))}</td>
            <td class="num">{e(f"{pct}%")}</td>
            <td><div class="bar"><div style="width:{min(pct, 100):.1f}%"></div></div></td></tr>''')

    if report["weak_topics"]:
        weak_html = "<ol>" + "".join(
            f"<li>{e(tk)}（弱项分 {score:.2f}）</li>"
            for tk, score in report["weak_topics"]) + "</ol>"
    else:
        weak_html = "<p>暂无明显薄弱项，继续保持！</p>"

    goals = _build_goals(report)
    goals_html = "<ol>" + "".join(f"<li>{e(g)}</li>" for g in goals) + "</ol>"
    if not goals:
        goals_html = "<p>全部完成，保持节奏！</p>"

    activity_note = f'<p class="meta">{e(ACTIVITY_NOTE)}</p>' if _period_evidence(report) else ""
    course_note = f'<p class="meta">{e(_course_note(report))}</p>' if _course_note(report) else ""
    validity_html = _validity_html(report.get("validity_summary"), e)
    content = f"""
<h1>📚 编程学习报告</h1>
<div class="meta">生成日期：{e(report["generated_date"])} ｜ 统计周期：{e(_period_range(report))}</div>
<div class="caliber">⚠️ {e(CALIBER_NOTE)}</div>

<h2>总览</h2>
<div class="grid">{cards}</div>
{activity_note}
{course_note}
{validity_html}

<h2>各语言进度</h2>
<table><thead><tr><th>语言</th><th class="num">已通过</th><th class="num">完成率</th><th style="width:30%">进度</th></tr></thead>
<tbody>{"".join(lang_rows)}</tbody></table>

<h2>薄弱知识点（需重点练习）</h2>
{weak_html}

<h2>下一步建议（3 个可执行目标）</h2>
{goals_html}

<div class="hint">📄 由编程学习平台自动生成。浏览器打开后按 Ctrl+P 可打印或另存为 PDF。</div>
"""
    return _HTML_TEMPLATE.replace("{content}", content)


def _validity_bullets(validity: Optional[Dict]) -> List[str]:
    if not isinstance(validity, dict) or not validity.get("has_observations"):
        return []
    bullets = []
    cal = validity.get("calibration") or {}
    if cal.get("rated_count"):
        brier = f" · Brier {cal['brier_score']:.3f}" if cal.get("brier_score") is not None else ""
        note = "" if cal.get("sufficient") else "（样本尚少，暂不下趋势结论）"
        bullets.append(
            f"把握度校准：已记录 {cal['rated_count']} 次 · 过度自信 {cal['overconfident_count']} 次"
            f" · 低估 {cal['underconfident_count']} 次{brier}{note}"
        )
    tr = validity.get("transfers") or {}
    if tr.get("unlocked_total") or tr.get("waiting_count"):
        ret = f"{tr['return_rate']*100:.0f}%" if tr.get("return_rate") is not None else "—"
        bullets.append(
            f"48 小时异日复测：已开放/完成 {tr.get('unlocked_total', 0)} 题 · 返场 {tr.get('returned_count', 0)} 题（返场率 {ret}）"
            f" · 等待中 {tr.get('waiting_count', 0)} 题"
        )
    unc = validity.get("uncertainty") or {}
    if unc.get("self_check_uncertain") or unc.get("open_needs_review"):
        bullets.append(
            f"不确定与边界留存：自评不确定项 {unc.get('self_check_uncertain', 0)} 处"
            f" · 开放题待复核 {unc.get('open_needs_review', 0)} 次"
        )
    return bullets


def _validity_html(validity: Optional[Dict], escape_fn) -> str:
    bullets = _validity_bullets(validity)
    if not bullets:
        return ""
    items_html = "".join(f"<li>{escape_fn(b)}</li>" for b in bullets)
    return f"<h3>学习效度与校准摘要</h3><ul>{items_html}</ul>"


def report_to_markdown(report: Dict) -> str:
    """将报告转为 Markdown 文本（可复制/导出）。"""
    validity_bullets = _validity_bullets(report.get("validity_summary"))
    lines = [
        f"# 📚 编程学习报告",
        f"",
        f"> 生成日期：{report['generated_date']} | 统计周期：{_period_range(report)}",
        f"",
        f"> {CALIBER_NOTE}",
        f"",
        f"## 总览",
        f"",
        f"| 指标 | 数值 |",
        f"|------|------|",
        f"| 🔥 连续打卡 | {report['streak']} 天 |",
        f"| 📝 本周期提交 | {report['period_attempts']} 次 |",
        f"| ✅ 本周期通过 | {report['period_passed']} 次 |",
        *(f"| {label} | {value} 道 |" for label, value in _period_evidence(report)),
        f"| 📊 累计通过题数 | {report['grand_solved']} |",
        f"| ❌ 待改错题 | {report['grand_wrong']} |",
        f"| 到期复习（不含待改错题） | {report.get('due_reviews', 0)} |",
        *(["", ACTIVITY_NOTE] if _period_evidence(report) else []),
        *(["", _course_note(report)] if _course_note(report) else []),
        *(["", "### 学习效度与校准摘要", ""] + [f"- {b}" for b in validity_bullets] if validity_bullets else []),
        f"",
        f"## 各语言进度",
        f"",
        f"| 语言 | 已通过 | 总题数 | 完成率 |",
        f"|------|--------|--------|--------|",
    ]
    for lang, info in report["lang_progress"].items():
        lines.append(f"| {info['icon']} {info['name']} | {info['solved']} | {info['total']} | {info['pct']}% |")

    lines.extend([
        f"",
        f"## 薄弱知识点（需重点练习）",
        f"",
    ])
    if report["weak_topics"]:
        for topic_key, score in report["weak_topics"]:
            lines.append(f"- **{topic_key}**（弱项分 {score:.2f}）")
    else:
        lines.append("- 暂无明显薄弱项，继续保持！")

    lines.extend([
        f"",
        f"## 下一步建议（3 个可执行目标）",
        f"",
    ])
    # k921-01（l920-07 收尾）：目标拼装改调 _build_goals——原先这里是一份逐字复制的第二实现，
    # 两条出口的建议会各自漂移；对拍用例 tests/test_report_goals.py 即本改动的回归网。
    goals = _build_goals(report)
    for i, g in enumerate(goals[:3], 1):
        lines.append(f"{i}. {g}")

    lines.extend([
        f"",
        f"---",
        f"*由编程学习平台自动生成*",
    ])
    return "\n".join(lines)
