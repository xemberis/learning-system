"""按点击时的快照导出，避免学习面板每次刷新都读全部提交。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3

import pytest

import core.data_portability as transfer
from core.progress import ProgressDAO
from tests.test_dashboard_page_render import DashboardFakeStreamlit
from ui.pages import dashboard


def test_download_uses_current_committed_database_without_render_cache(tmp_path, monkeypatch):
    path = tmp_path / "中文 #100% 的空格.db"
    fake = DashboardFakeStreamlit()
    monkeypatch.setattr(dashboard, "st", fake)
    monkeypatch.setattr(dashboard, "_DEFER_DOWNLOAD", True)
    fake.session_state["_export_cache_json"] = "old-cache"
    seen = []
    original = transfer.export_file_bytes

    def export(filename):
        seen.append(filename)
        return original(filename)

    monkeypatch.setattr(transfer, "export_file_bytes", export)
    with closing(ProgressDAO(str(path))) as dao:
        dao.record_attempt_and_status("python", "q", "old", False, "")
        dao.save_editor_draft("python", "q", "keep-private")
        dao.emit_event("attempt_submitted", payload={"text": "换行\n\"引号\"📝"})
        dashboard._render_learning_transfer(dao)
        data = next(c[2]["data"] for c in fake.calls if c[0] == "download_button")
        assert callable(data) and seen == []
        assert "_export_cache_json" not in fake.session_state
    # 同一题数、同一时间戳，旧缓存无法捕获这次跨窗口修正。
    with closing(ProgressDAO(str(path))) as other:
        with other.conn:
            other.conn.execute("UPDATE attempts SET code=?", ("更新后\n  print('测试')",))
        expected = transfer.export_all(other)["data"]
    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "different.db"))
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(data).result(timeout=10)
    assert seen == [path.resolve()]
    assert not (tmp_path / "different.db").exists()
    assert isinstance(result, bytes)
    assert b"keep-private" not in result
    assert transfer.read_archive(result.decode("utf-8")) == expected
    with closing(ProgressDAO(str(tmp_path / "new.db"))) as dest:
        transfer.import_json(dest, result.decode("utf-8"))
        assert transfer.export_all(dest)["data"] == expected


def test_deferred_file_export_does_not_create_missing_database(tmp_path):
    missing = tmp_path / "removed.db"
    with pytest.raises(sqlite3.OperationalError):
        transfer.export_file_bytes(missing)
    assert not missing.exists()


def test_download_snapshot_is_consistent_while_another_session_commits(tmp_path, monkeypatch):
    path = tmp_path / "active.db"
    with closing(ProgressDAO(str(path))) as dao:
        old = transfer.export_all(dao)["data"]
        real = transfer._export_rows
        writes = []

        def between_tables(reader, sql):
            if "FROM problems_status" in sql and not writes:
                writes.append(dao.record_attempt_and_status("sql", "q", "SELECT 1", True, ""))
            yield from real(reader, sql)

        monkeypatch.setattr(transfer, "_export_rows", between_tables)
        assert json.loads(transfer.export_file_bytes(path))["data"] == old
        assert len(writes) == 1
        current = json.loads(transfer.export_file_bytes(path))["data"]
        assert len(current["attempts"]) == len(current["problems_status"]) == 1


def test_old_streamlit_cache_cannot_cross_files_with_identical_statistics(tmp_path, monkeypatch):
    fake = DashboardFakeStreamlit()
    monkeypatch.setattr(dashboard, "st", fake)
    monkeypatch.setattr(dashboard, "_DEFER_DOWNLOAD", False)
    for name in ("first", "second"):
        with closing(ProgressDAO(str(tmp_path / (name + ".db")))) as dao:
            with dao.conn:
                dao.conn.execute("INSERT INTO meta(key,value,updated_ts) VALUES ('item', ?, '2026-01-01')",
                                 (name,))
            result = dashboard._download_data(dao)
            assert json.loads(result)["data"]["meta"][0]["value"] == name
