"""Launch local browser server (Track B FastAPI + React/Monaco, or Streamlit fallback)."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _open_when_ready(url: str) -> None:
    health = f"{url}/_stcore/health"
    for _ in range(100):
        try:
            with urllib.request.urlopen(health, timeout=1) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            pass
        time.sleep(0.2)


def main() -> int:
    port = sys.argv[1] if len(sys.argv) > 1 else "8511"
    use_api = (
        os.environ.get("LS_UI_MODE") != "streamlit"
        and (ROOT / "frontend" / "dist" / "index.html").is_file()
    )
    if use_api:
        url = f"http://127.0.0.1:{port}"
        threading.Thread(target=_open_when_ready, args=(url,), daemon=True).start()
        cmd = [
            sys.executable, "-m", "uvicorn", "api.app:app",
            "--host", "127.0.0.1", "--port", str(port),
        ]
    else:
        cmd = [
            sys.executable, "-m", "streamlit", "run", str(ROOT / "app.py"),
            "--server.port", str(port),
            "--server.headless", "false",
            "--server.showEmailPrompt", "false",
            "--server.fileWatcherType", "none",
            "--browser.gatherUsageStats", "false",
            "--server.address", "127.0.0.1",
        ]
    return subprocess.call(cmd, cwd=str(ROOT))


if __name__ == "__main__":
    sys.exit(main())
