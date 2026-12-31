"""Pydantic v2 request schemas for learning-system FastAPI routes."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, StrictInt


class RunRequest(BaseModel):
    lang: str
    problem_id: str
    code: str = ""
    stdin: Optional[str] = None
    is_variant: bool = False
    variant_problem: Optional[Dict[str, Any]] = None


class JudgeRequest(BaseModel):
    lang: str
    problem_id: str
    code: str = ""
    pause_ai: bool = False
    is_variant: bool = False
    variant_problem: Optional[Dict[str, Any]] = None
    # Optional behavioral telemetry (03 Behavior2Value + 06 Meta-R1)
    confidence: str = "unknown"
    duration_sec: Optional[int] = None
    hints_viewed: int = 0
    lesson_opened: bool = False
    is_review_queue: bool = False


class PendingSaveRequest(BaseModel):
    lang: str
    pid: str
    code: str
    difficulty: int = 3
    passed: bool
    ai_feedback: str = ""
    grade: Optional[Dict[str, Any]] = None
    submitted_at: Optional[str] = None
    recovery_id: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{32}$")


class DraftSaveRequest(BaseModel):
    lang: str
    problem_id: str
    code: str
    expected_code: Optional[str] = None


class DraftDeleteRequest(BaseModel):
    lang: str
    problem_id: str
    expected_code: str


class VariantRequest(BaseModel):
    lang: str
    problem_id: str


class ChatMessage(BaseModel):
    role: Literal["user", "ai"]
    text: str


class ChatRequest(BaseModel):
    mode: Literal["pre_submit", "post_submit", "lesson"]
    lang: str
    topic_slug: str
    problem_id: Optional[str] = None
    code: str = ""
    passed: bool = False
    initial_review: str = ""
    stdout: str = ""
    stderr: str = ""
    history: List[ChatMessage] = Field(default_factory=list)
    question: str


class FeedbackVerifyRequest(BaseModel):
    lang: str
    problem_id: str
    attempt_id: Optional[int] = None
    source: str = "unknown"
    verified: bool


class SkipRequest(BaseModel):
    lang: str
    problem_id: str
    queue: Literal["due", "wrong", "mixed"] = "wrong"
    reason: str = "unknown"
    scope: Optional[str] = None
    lane: Optional[str] = None
    topic_slug: Optional[str] = None
    query: str = ""
    pause_ai: bool = False


class SelfCheckLockRequest(BaseModel):
    problem_id: str
    phase: Literal["practice", "preview", "transfer"]
    choice: int
    reason: str
    confidence: str = "unknown"
    evidence_quote: str = ""
    duration_sec: Optional[int] = None
    rubric_version: Optional[str] = None


class SelfCheckSubmitRequest(BaseModel):
    problem_id: str
    phase: Literal["practice", "preview", "transfer"]
    answer: Dict[str, Any]
    marks: List[Any]


class DiagnosticSubmitRequest(BaseModel):
    answers: Dict[str, StrictInt]


class RecommendationEventRequest(BaseModel):
    event_type: Literal["recommendation_shown", "recommendation_clicked"]
    lang: str
    problem_id: str
    recommendation_id: str = ""
    reason_code: str = ""
    surface: str = "dashboard"
    rank: int = 1


class ImportPayloadRequest(BaseModel):
    content: str
