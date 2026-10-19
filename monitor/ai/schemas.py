"""Stable request, response and provider result schemas for AI Coach Phase 1."""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CoachQuestionType(str, Enum):
    CURRENT_ADVICE = "current_advice"
    PORTFOLIO = "portfolio"
    FUNDS = "funds"
    EXECUTION = "execution"
    MONTHLY_REVIEW = "monthly_review"
    GENERAL = "general"


class CoachHistoryMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)

    @field_validator("content")
    @classmethod
    def content_must_contain_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("history content 不能为空")
        return value


class CoachChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    history: list[CoachHistoryMessage] = Field(default_factory=list, max_length=10)

    @field_validator("message")
    @classmethod
    def message_must_contain_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("message 不能为空")
        return value


class CoachPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=1000)


class CoachResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=100)
    summary: str = Field(min_length=1, max_length=2000)
    points: list[CoachPoint] = Field(max_length=5)
    risk_note: str | None = Field(max_length=1000)


class CoachMeta(BaseModel):
    context_version: str
    context_generated_at: str
    model: str
    request_id: str
    question_type: CoachQuestionType


class CoachChatOut(BaseModel):
    data: CoachResponse
    meta: CoachMeta


class ClaudeResult(BaseModel):
    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
