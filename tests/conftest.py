"""在收集测试前启用进度库隔离，子进程继承这项检查。"""

import os
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import pytest


@pytest.fixture
def isolated_default_progress_db(monkeypatch, tmp_path):
    """Use a real but synthetic default DB, distinct from any override or explicit DB."""
    from core import progress

    path = tmp_path / "protected-default" / "progress.db"
    path.parent.mkdir()
    with closing(progress.sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE sentinel(value TEXT NOT NULL)")
        conn.execute("INSERT INTO sentinel VALUES ('synthetic default database')")
    monkeypatch.setattr(progress, "_DEFAULT_DB", str(path))
    return path


def _progress_fingerprint(path):
    def file_stamp(file):
        try:
            data = file.read_bytes()
        except FileNotFoundError:
            return None
        return len(data), sha256(data).digest()

    return tuple(file_stamp(path.with_name(path.name + suffix)) for suffix in ("", "-wal", "-shm", "-journal"))


@pytest.fixture
def default_progress_snapshot(isolated_default_progress_db):
    return lambda: _progress_fingerprint(isolated_default_progress_db)


@pytest.fixture
def unchanged_default_progress_db(isolated_default_progress_db, default_progress_snapshot, monkeypatch):
    from core import progress

    before = default_progress_snapshot()
    connect = progress.sqlite3.connect
    checkout_default = Path(__file__).absolute().parents[1] / "data" / "progress.db"
    protected = {os.path.normcase(os.path.abspath(p)) for p in (isolated_default_progress_db, checkout_default)}
    attempts = []

    def checked_connect(database, *args, **kwargs):
        if isinstance(database, (str, bytes, os.PathLike)):
            name = os.path.normcase(os.path.abspath(os.fsdecode(database)))
            if name in protected:
                attempts.append(name)
                pytest.fail("业务测试试图打开默认进度库")
        return connect(database, *args, **kwargs)

    monkeypatch.setattr(progress.sqlite3, "connect", checked_connect)
    yield isolated_default_progress_db
    assert not attempts, "业务测试尝试连接默认库"
    assert default_progress_snapshot() == before, "临时默认库或 SQLite 侧车发生变化"


@pytest.fixture
def mock_ai_transport(monkeypatch, tmp_path):
    """仅供已替换评分或子进程的测试走模拟请求分支，禁止回落到真实脚本。"""
    monkeypatch.setenv("LLM_SCRIPT", str(tmp_path / "mock-only-no-provider.py"))
    monkeypatch.setenv("LS_AI_OFFLINE", "0")


def pytest_configure(config):
    previous = os.environ.get("LS_TEST_MODE")
    os.environ["LS_TEST_MODE"] = "1"

    def restore_environment():
        if previous is None:
            os.environ.pop("LS_TEST_MODE", None)
        else:
            os.environ["LS_TEST_MODE"] = previous

    config.add_cleanup(restore_environment)
