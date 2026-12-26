"""Shared FastAPI dependencies and serialization helpers."""
from __future__ import annotations

from typing import Generator

from core.config import ai_disabled, is_public_deploy
from core.progress import ProgressDAO
from core.version import VERSION


def get_dao() -> Generator[ProgressDAO, None, None]:
    dao = ProgressDAO()
    try:
        yield dao
    finally:
        dao.close()


def runtime_flags() -> dict:
    return {
        "version": VERSION,
        "public_deploy": is_public_deploy(),
        "ai_disabled": ai_disabled(),
    }
