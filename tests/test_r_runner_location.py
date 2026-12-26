from core.runners import r_runner


def test_r_runner_uses_configured_r_home(monkeypatch, tmp_path):
    binary = tmp_path / "bin" / "Rscript.exe"
    binary.parent.mkdir()
    binary.touch()
    monkeypatch.setenv("R_HOME", str(tmp_path))
    monkeypatch.setattr(r_runner.shutil, "which", lambda name: None)
    assert r_runner.RRunner()._resolve_rscript() == str(binary.resolve())
