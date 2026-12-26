"""热力图 13 周×7=91 个本地日格。直接验证面板使用的 SQL 和首尾边界。"""
import re
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import pytest

from core.progress import ProgressDAO
from ui.pages.dashboard import HEATMAP_SQL

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD = ROOT / "ui" / "pages" / "dashboard.py"
README = ROOT / "README.md"


def _heatmap_src() -> str:
    text = DASHBOARD.read_text(encoding="utf-8")
    m = re.search(r"def _render_heatmap.*?(?=\ndef )", text, re.S)
    assert m, "_render_heatmap 函数不存在"
    return m.group(0)


@pytest.fixture
def dao(tmp_path):
    d = ProgressDAO(str(tmp_path / "t.db"))
    yield d
    d.close()


class TestGridWindowAlignment:
    def test_grid_renders_13_weeks_91_cells(self):
        assert 13 * 7 == 91
        src = _heatmap_src()
        assert "range(12, -1, -1)" in src, "网格不再是 13 周，窗口常量若同步变化请一并复核本测试"
        assert "for dow in range(7)" in src

    def test_sql_window_covers_full_oldest_cell(self, dao):
        oldest = date.today() - timedelta(days=90)
        before = datetime.combine(oldest, time.min)
        for offset in (-1, 0, 86399):
            ts = (before + timedelta(seconds=offset)).astimezone(timezone.utc).isoformat()
            dao.conn.execute("INSERT INTO attempts(lang,problem_id,code,passed,ts) "
                             "VALUES('sql','q','',1,?)", (ts,))
        assert dao.conn.execute(HEATMAP_SQL).fetchall() == [(oldest.isoformat(), 2, 2)]

    def test_boundary_math_is_deterministic(self, dao):
        """明天的提交与不可解析记录不能让一个空的 91 格日历显示为有数据。"""
        tomorrow = datetime.combine(date.today() + timedelta(days=1), time.min)
        for ts in ("bad-ts", tomorrow.astimezone(timezone.utc).isoformat()):
            dao.conn.execute("INSERT INTO attempts(lang,problem_id,code,passed,ts) "
                             "VALUES('sql','q','',1,?)", (ts,))
        assert dao.conn.execute(HEATMAP_SQL).fetchall() == []

    def test_oldest_cell_row_is_counted(self, dao):
        """功能面：最老一格凌晨 00:00:05 的作答必须出现在按日聚合里。"""
        oldest = (date.today() - timedelta(days=90)).isoformat()
        dao.conn.execute(
            "INSERT INTO attempts (lang, problem_id, code, passed, ai_feedback, ts)"
            " VALUES ('python','p_bound','x',1,'',?)",
            (datetime.fromisoformat(f"{oldest} 00:00:05").astimezone(timezone.utc).isoformat(),),
        )
        dao.conn.commit()
        rows = {r[0]: r[1] for r in dao.conn.execute(HEATMAP_SQL).fetchall()}
        assert rows.get(oldest) == 1, f"最老日格未被计入: {rows}"


class TestCaliberSameSentence:
    def test_title_says_13_weeks(self):
        assert "学习热力图（最近 13 周）" in _heatmap_src()
        assert "最近 90 天" not in _heatmap_src()

    def test_readme_same_caliber_as_title(self):
        """README:62 与面板标题同口径，防两处各漂一头（同「caption 同句」钉桩思路）。"""
        readme = README.read_text(encoding="utf-8")
        assert "13 周（91 日格）活动日历" in readme
        assert "90 天活动日历" not in readme
