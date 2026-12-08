from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class OnboardingAction(str, Enum):
    started = "started"
    completed = "completed"
    skipped = "skipped"
    abandoned = "abandoned"


class OnboardingEventCreate(BaseModel):
    step: int = Field(..., ge=1, le=6)
    action: OnboardingAction


class OnboardingStepStats(BaseModel):
    step: int
    started: int
    completed: int
    skipped: int
    abandoned: int


class OnboardingFunnelResponse(BaseModel):
    role: str
    steps: list[OnboardingStepStats]
