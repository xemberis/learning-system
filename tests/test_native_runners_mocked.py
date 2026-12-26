import subprocess

import core.runners.r_runner as r_mod
from core.runners.r_runner import RRunner


class FakeProcess:
    def __init__(self, outputs=None, returncode=0):
        self.outputs = list(outputs or [(b"ok\n", b"")])
        self.returncode = returncode
        self.killed = False
        self.inputs = []

    def communicate(self, input=None, timeout=None):
        self.inputs.append((input, timeout))
        item = self.outputs.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def kill(self):
        self.killed = True


def test_rscript_resolution_uses_path(monkeypatch):
    runner = RRunner()
    monkeypatch.setattr(r_mod.shutil, "which", lambda name: r"C:\R\Rscript.exe")
    assert runner._resolve_rscript() == r"C:\R\Rscript.exe"


def test_rscript_fallback_chooses_highest_numeric_version(monkeypatch):
    runner = RRunner()
    monkeypatch.setattr(r_mod.shutil, "which", lambda name: None)
    monkeypatch.setattr("glob.glob", lambda pattern: [r"C:\R\4.9\Rscript.exe", r"C:\R\4.10\Rscript.exe"] if pattern == runner.fallback_glob[0] else [])
    assert runner._resolve_rscript() == r"C:\R\4.10\Rscript.exe"


def test_r_missing_runtime_returns_sandbox_error(monkeypatch):
    monkeypatch.setattr(RRunner, "_resolve_rscript", lambda self: None)
    result = RRunner().run("print(1)")
    assert not result.ok
    assert result.error_kind == "sandbox"
    assert "Rscript" in result.stderr


def test_r_success_selects_highest_numeric_user_library(monkeypatch, tmp_path):
    monkeypatch.setattr(RRunner, "_resolve_rscript", lambda self: r"C:\R\Rscript.exe")
    monkeypatch.delenv("R_LIBS_USER", raising=False)
    monkeypatch.setattr(r_mod.os.path, "expandvars", lambda value: str(tmp_path))
    (tmp_path / "4.9").mkdir()
    (tmp_path / "4.10").mkdir()
    proc = FakeProcess([(b"[1] 2\n", b"")], returncode=0)
    captured = {}

    def fake_popen(*args, **kwargs):
        captured.update(kwargs)
        return proc

    monkeypatch.setattr(r_mod.subprocess, "Popen", fake_popen)
    result = RRunner().run("print(1+1)", stdin="x")
    assert result.ok
    assert result.stdout == "[1] 2\n"
    assert captured["env"]["R_LIBS_USER"].endswith("4.10")
    assert proc.inputs[0][0] == b"x"


def test_r_runtime_failure_and_timeout(monkeypatch):
    monkeypatch.setattr(RRunner, "_resolve_rscript", lambda self: r"C:\R\Rscript.exe")
    failed = FakeProcess([(b"", b"boom")], returncode=2)
    monkeypatch.setattr(r_mod.subprocess, "Popen", lambda *a, **kw: failed)
    result = RRunner().run("stop('boom')")
    assert not result.ok
    assert result.error_kind == "runtime"
    assert result.exit_code == 2

    timeout = subprocess.TimeoutExpired("Rscript", 5)
    hung = FakeProcess([timeout, timeout])
    monkeypatch.setattr(r_mod.subprocess, "Popen", lambda *a, **kw: hung)
    result = RRunner().run("repeat {}")
    assert result.timed_out
    assert result.error_kind == "timeout"
    assert hung.killed
