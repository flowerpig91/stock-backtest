"""Application service coordinating classification, context and Claude."""
from __future__ import annotations

import json
import logging
import time
from typing import Any

from pydantic import ValidationError

from monitor import config
from monitor.ai.classifier import classify_question
from monitor.ai.claude_client import ClaudeClient
from monitor.ai.coach_context import CONTEXT_VERSION, CoachContextService
from monitor.ai.errors import (
    AICoachContextError, AICoachDisabledError, AICoachError,
    AICoachInvalidResponseError,
)
from monitor.ai.prompts import SYSTEM_PROMPT, build_repair_prompt, build_user_prompt
from monitor.ai.schemas import (
    ClaudeResult, CoachChatOut, CoachHistoryMessage, CoachMeta,
    CoachQuestionType, CoachResponse,
)

logger = logging.getLogger(__name__)


class CoachService:
    def __init__(
        self,
        *,
        context_service: CoachContextService | None = None,
        claude_client: ClaudeClient | None = None,
    ) -> None:
        self.context_service = context_service or CoachContextService()
        self._claude_client = claude_client

    def _client(self) -> ClaudeClient:
        return self._claude_client or ClaudeClient(
            api_key=config.ANTHROPIC_API_KEY,
            base_url=config.ANTHROPIC_BASE_URL,
            model=config.ANTHROPIC_MODEL,
            timeout=config.AI_COACH_TIMEOUT,
            max_tokens=config.AI_COACH_MAX_TOKENS,
        )

    async def chat(
        self,
        user_id: int,
        message: str,
        request_id: str,
        history: list[CoachHistoryMessage] | None = None,
    ) -> CoachChatOut:
        if not config.AI_COACH_ENABLED and self._claude_client is None:
            raise AICoachDisabledError("AI 投资教练当前未启用")
        history = history or []
        question_type = self._question_type(message, history)
        started = time.perf_counter()
        try:
            context = self.context_service.build(user_id, question_type, message)
        except AICoachError:
            raise
        except Exception as exc:
            logger.exception(
                "AI Coach context failed request_id=%s user_id=%s question_type=%s",
                request_id, user_id, question_type.value,
            )
            raise AICoachContextError("暂时无法读取投资上下文") from exc

        sections = [key for key in context if key != "meta"]
        try:
            client = self._client()
            result = await client.generate(
                SYSTEM_PROMPT,
                build_user_prompt(
                    message, context,
                    [item.model_dump() for item in history],
                ),
            )
            response = self._parse_response_or_none(result.text)
            repaired = False
            if response is None:
                repair_result = await client.generate(
                    SYSTEM_PROMPT, build_repair_prompt(result.text))
                response = self._parse_response_or_none(repair_result.text)
                result = repair_result
                repaired = True
            if response is None:
                response = self._fallback_response()
            provider_status = "ok"
        except AICoachInvalidResponseError:
            # A few compatible gateways occasionally return HTTP 200 with no
            # usable text. Keep the mobile contract stable and return the same
            # safe structured fallback used for malformed model output.
            response = self._fallback_response()
            result = ClaudeResult(text="", model=config.ANTHROPIC_MODEL)
            repaired = False
            provider_status = "invalid_response_fallback"
            logger.warning(
                "AI Coach empty response fallback request_id=%s user_id=%s "
                "question_type=%s model=%s latency_ms=%d sections=%s",
                request_id, user_id, question_type.value, config.ANTHROPIC_MODEL,
                round((time.perf_counter() - started) * 1000), sections,
            )
        except AICoachError as exc:
            logger.warning(
                "AI Coach call failed request_id=%s user_id=%s question_type=%s "
                "model=%s latency_ms=%d sections=%s error_type=%s",
                request_id, user_id, question_type.value, config.ANTHROPIC_MODEL,
                round((time.perf_counter() - started) * 1000), sections,
                type(exc).__name__,
            )
            raise

        logger.info(
            "AI Coach call request_id=%s user_id=%s question_type=%s model=%s "
            "latency_ms=%d input_tokens=%s output_tokens=%s provider_status=%s "
            "response_repaired=%s sections=%s",
            request_id, user_id, question_type.value, result.model,
            round((time.perf_counter() - started) * 1000),
            result.input_tokens, result.output_tokens, provider_status,
            repaired, sections,
        )
        meta = context["meta"]
        return CoachChatOut(
            data=response,
            meta=CoachMeta(
                context_version=CONTEXT_VERSION,
                context_generated_at=meta["generated_at"],
                model=result.model,
                request_id=request_id,
                question_type=question_type,
            ),
        )

    @staticmethod
    def _question_type(
        message: str,
        history: list[CoachHistoryMessage],
    ) -> CoachQuestionType:
        """Let short follow-ups inherit the latest concrete user topic."""
        question_type = classify_question(message)
        if question_type != CoachQuestionType.GENERAL:
            return question_type
        for item in reversed(history):
            if item.role != "user":
                continue
            inherited = classify_question(item.content)
            if inherited != CoachQuestionType.GENERAL:
                return inherited
        return question_type

    @staticmethod
    def _parse_response(text: str) -> CoachResponse:
        return CoachService._parse_response_or_none(
            text) or CoachService._fallback_response()

    @staticmethod
    def _parse_response_or_none(text: str) -> CoachResponse | None:
        value = text.strip()
        if value.startswith("```"):
            lines = value.splitlines()
            value = "\n".join(lines[1:-1]) if len(lines) >= 3 else value
            if value.lstrip().startswith("json"):
                value = value.lstrip()[4:].lstrip()
        candidates: list[Any] = []
        try:
            candidates.append(json.loads(value))
        except json.JSONDecodeError:
            # Some compatible gateways wrap otherwise valid JSON in prose even
            # when output_config was supplied. Scan for the first decodable object.
            decoder = json.JSONDecoder()
            for index, character in enumerate(value):
                if character != "{":
                    continue
                try:
                    payload, _end = decoder.raw_decode(value[index:])
                    candidates.append(payload)
                    break
                except json.JSONDecodeError:
                    continue
        for payload in candidates:
            if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
                payload = payload["data"]
            if not isinstance(payload, dict):
                continue
            # Be tolerant of gateways omitting nullable/default-like fields;
            # Pydantic still enforces types, lengths, point count and extra keys.
            payload = {
                "type": payload.get("type") or "general",
                "title": payload.get("title") or "投资教练",
                "summary": payload.get("summary") or "",
                "points": payload.get("points") or [],
                "risk_note": payload.get("risk_note"),
                **{key: value for key, value in payload.items()
                   if key not in {"type", "title", "summary", "points", "risk_note"}},
            }
            try:
                return CoachResponse.model_validate(payload)
            except (ValidationError, TypeError, ValueError):
                continue
        return None

    @staticmethod
    def _fallback_response() -> CoachResponse:
        return CoachResponse(
            type="general",
            title="投资教练",
            summary="模型暂时无法生成结构化分析，请稍后重试。",
            points=[],
            risk_note=None,
        )
