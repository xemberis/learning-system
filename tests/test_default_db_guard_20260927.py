import os
import subprocess
import sys

import pytest

from core import progress
from core.progress import ProgressDAO


@pytest.mark.parametrize("source", ["missing", "explicit", "environment"])
def test_personal_db_is_blocked_before_connect(monkeypatch, source, isolated_default_progress_db):
    monkeypatch.delenv("LS_PROGRESS_DB", raising=False)
    monkeypatch.setenv("LS_ALLOW_DEFAULT_DB_IN_TESTS", "1")
    personal = isolated_default_progress_db
    alias = str(personal.parent / ".." / personal.parent.name / personal.name)
    explicit = alias if source == "explicit" else None
    if source == "environment":
        monkeypatch.setenv("LS_PROGRESS_DB", alias)
        explicit = ""  # Falsy explicit arguments fall back to the environment.
    monkeypatch.setattr(progress.sqlite3, "connect", lambda *a, **k: pytest.fail("opened personal DB"))
    with pytest.raises(RuntimeError, match="A5"):
        ProgressDAO(explicit)


def test_guard_blocks_another_hard_link_to_personal_db(monkeypatch, tmp_path, isolated_default_progress_db):
    alias = tmp_path / "same-file.db"
    os.link(isolated_default_progress_db, alias)
    monkeypatch.setattr(progress.sqlite3, "connect", lambda *a, **k: pytest.fail("opened personal DB"))
    with pytest.raises(RuntimeError, match="A5"):
        ProgressDAO(str(alias))


def test_isolated_databases_remain_available(monkeypatch, tmp_path, unchanged_default_progress_db):
    assert os.environ["LS_TEST_MODE"] == "1"
    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "env.db"))
    for path in (None, str(tmp_path / "explicit.db"), ":memory:"):
        dao = ProgressDAO(path)
        assert dao.db_path == (path or os.environ["LS_PROGRESS_DB"])
        dao.close()


def test_explicit_test_db_overrides_default_alias_in_environment(monkeypatch, tmp_path, unchanged_default_progress_db):
    monkeypatch.setenv("LS_PROGRESS_DB", str(unchanged_default_progress_db))
    explicit = tmp_path / "safe" / "override.db"
    dao = ProgressDAO(str(explicit))
    try:
        assert dao.db_path == str(explicit) and explicit.is_file()
    finally:
        dao.close()


def test_pytest_marker_blocks_default_when_flag_is_disabled(monkeypatch, unchanged_default_progress_db):
    monkeypatch.setenv("LS_TEST_MODE", "0")
    monkeypatch.delenv("LS_PROGRESS_DB", raising=False)
    assert os.environ["PYTEST_CURRENT_TEST"]
    with pytest.raises(RuntimeError, match="A5"):
        ProgressDAO()


def test_manual_test_process_inherits_guard_without_pytest_marker(monkeypatch, isolated_default_progress_db,
                                                           default_progress_snapshot):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("LS_PROGRESS_DB", raising=False)
    before = default_progress_snapshot()
    source = """\
import sys
from core import progress

def unexpected_connect(*args, **kwargs):
    raise AssertionError('unexpected sqlite connection')

progress._DEFAULT_DB = sys.argv[1]
progress.sqlite3.connect = unexpected_connect
progress.ProgressDAO()
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", source, str(isolated_default_progress_db)],
        capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"}, check=False,
    )
    assert result.returncode != 0
    assert "测试态禁开个人进度库" in result.stderr
    assert "unexpected sqlite connection" not in result.stderr
    assert default_progress_snapshot() == before


def test_normal_application_may_use_default_location(monkeypatch, isolated_default_progress_db):
    monkeypatch.delenv("LS_TEST_MODE", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("LS_PROGRESS_DB", raising=False)
    dao = ProgressDAO()
    try:
        assert dao.db_path == str(isolated_default_progress_db)
        assert dao.conn.execute("SELECT value FROM sentinel").fetchone() == ("synthetic default database",)
    finally:
        dao.close()


@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal"])
def test_default_snapshot_detects_main_and_sidecar_changes(isolated_default_progress_db, default_progress_snapshot, suffix):
    target = isolated_default_progress_db.with_name(isolated_default_progress_db.name + suffix)
    before = default_progress_snapshot()
    target.write_bytes(b"synthetic change")
    assert default_progress_snapshot() != before
