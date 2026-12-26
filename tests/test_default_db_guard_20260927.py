import os
import subprocess
import sys
from pathlib import Path

import pytest

from core import progress
from core.progress import ProgressDAO


@pytest.mark.parametrize("source", ["missing", "explicit", "environment"])
def test_personal_db_is_blocked_before_connect(monkeypatch, source):
    monkeypatch.delenv("LS_PROGRESS_DB", raising=False)
    monkeypatch.setenv("LS_ALLOW_DEFAULT_DB_IN_TESTS", "1")
    personal = Path(progress._DEFAULT_DB)
    alias = str(personal.parent / ".." / "data" / personal.name)
    explicit = alias if source == "explicit" else None
    if source == "environment":
        monkeypatch.setenv("LS_PROGRESS_DB", alias)
        explicit = ""  # Falsy explicit arguments fall back to the environment.
    monkeypatch.setattr(progress.sqlite3, "connect", lambda *a, **k: pytest.fail("opened personal DB"))
    with pytest.raises(RuntimeError, match="A5"):
        ProgressDAO(explicit)


def test_guard_blocks_another_hard_link_to_personal_db(monkeypatch, tmp_path):
    personal = tmp_path / "personal.db"
    personal.touch()
    alias = tmp_path / "same-file.db"
    os.link(personal, alias)
    monkeypatch.setattr(progress, "_DEFAULT_DB", str(personal))
    monkeypatch.setattr(progress.sqlite3, "connect", lambda *a, **k: pytest.fail("opened personal DB"))
    with pytest.raises(RuntimeError, match="A5"):
        ProgressDAO(str(alias))


def test_isolated_databases_remain_available(monkeypatch, tmp_path):
    assert os.environ["LS_TEST_MODE"] == "1"
    monkeypatch.setenv("LS_PROGRESS_DB", str(tmp_path / "env.db"))
    for path in (None, str(tmp_path / "explicit.db"), ":memory:"):
        dao = ProgressDAO(path)
        assert dao.db_path == (path or os.environ["LS_PROGRESS_DB"])
        dao.close()


def test_manual_test_process_inherits_guard_without_pytest_marker(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("LS_PROGRESS_DB", raising=False)
    result = subprocess.run(
        [sys.executable, "-c", "from core.progress import ProgressDAO; ProgressDAO()"],
        capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"}, check=False,
    )
    assert result.returncode != 0
    assert "测试态禁开个人进度库" in result.stderr


def test_normal_application_may_use_default_location(monkeypatch, tmp_path):
    monkeypatch.delenv("LS_TEST_MODE", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("LS_PROGRESS_DB", raising=False)
    simulated_personal_db = str(tmp_path / "application.db")
    monkeypatch.setattr(progress, "_DEFAULT_DB", simulated_personal_db)
    dao = ProgressDAO()
    assert dao.db_path == simulated_personal_db
    dao.close()
