"""FastAPI application entry point for Track B workbench."""
from __future__ import annotations

import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from api.routes import dashboard, diagnostic, mistakes, paths, practice, self_check, system
from core.version import VERSION

ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = ROOT / "frontend" / "dist"


def _warmup_content() -> None:
    """Background content warmup so the first browser request hits warm caches."""
    try:
        from core.loader import load_language
        from core.paths import load_all_paths
        for lang in ("python", "sql", "r", "agent_dev"):
            load_language(lang)
        load_all_paths()
    except Exception:
        pass


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    if os.environ.get("LS_TEST_MODE") != "1" and not os.environ.get("PYTEST_CURRENT_TEST"):
        threading.Thread(target=_warmup_content, name="content-warmup", daemon=True).start()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="编程 + Agent 开发学习平台 API", version=VERSION, lifespan=_lifespan)

    # Compress JSON & static assets (>= 500 bytes)
    app.add_middleware(GZipMiddleware, minimum_size=500)

    # Local dev Vite server only (production serves same-origin from DIST_DIR)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def cache_headers_middleware(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path.startswith("/assets/"):
            response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
        elif not path.startswith("/api/") and not path.startswith("/_stcore/"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.get("/api/health")
    @app.get("/_stcore/health")
    def health():
        return JSONResponse({"status": "ok", "version": VERSION, "mode": "api"})

    for mod in (system, practice, self_check, paths, mistakes, diagnostic, dashboard):
        app.include_router(mod.router)

    if (DIST_DIR / "index.html").is_file():
        assets_dir = DIST_DIR / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def spa_fallback(full_path: str):
            candidate = (DIST_DIR / full_path).resolve()
            if full_path and candidate.is_file() and DIST_DIR.resolve() in candidate.parents:
                return FileResponse(str(candidate))
            return FileResponse(str(DIST_DIR / "index.html"))

    return app


app = create_app()
