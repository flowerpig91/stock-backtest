"""Thin asynchronous Anthropic SDK adapter with bounded retries and timeout."""
from __future__ import annotations

from typing import Any

from monitor.ai.errors import (
    AICoachConfigurationError, AICoachInvalidResponseError,
    AICoachProviderError, AICoachTimeoutError,
)
from monitor.ai.schemas import ClaudeResult, CoachResponse


class ClaudeClient:
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str | None = None,
        model: str,
        timeout: float,
        max_tokens: int,
        sdk_client: Any | None = None,
    ) -> None:
        if not api_key and sdk_client is None:
            raise AICoachConfigurationError("Anthropic API Key 未配置")
        self.model = model
        self.max_tokens = max_tokens
        if sdk_client is not None:
            self._client = sdk_client
            self._timeout_error = TimeoutError
            self._api_error = Exception
            return
        try:
            from anthropic import APIError, APITimeoutError, AsyncAnthropic
        except ImportError as exc:
            raise AICoachConfigurationError("Anthropic SDK 未安装") from exc
        self._timeout_error = APITimeoutError
        self._api_error = APIError
        # The SDK retries twice by default; Phase 1 permits at most one retry.
        client_options = {
            "api_key": api_key,
            "timeout": timeout,
            "max_retries": 1,
        }
        if base_url:
            client_options["base_url"] = base_url
        self._client = AsyncAnthropic(**client_options)

    async def generate(self, system_prompt: str, user_prompt: str) -> ClaudeResult:
        schema = CoachResponse.model_json_schema()
        try:
            response = await self._client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
                output_config={
                    "format": {"type": "json_schema", "schema": schema},
                },
            )
        except self._timeout_error as exc:
            raise AICoachTimeoutError("AI 投资教练响应超时") from exc
        except self._api_error as exc:
            raise AICoachProviderError("AI 投资教练暂时不可用") from exc
        except Exception as exc:
            # Injected test clients and unexpected transport failures also stay
            # behind the provider boundary; raw details are logged by caller only.
            raise AICoachProviderError("AI 投资教练暂时不可用") from exc

        text = "".join(
            str(getattr(block, "text", ""))
            for block in (getattr(response, "content", None) or [])
            # Anthropic-compatible gateways sometimes label textual blocks as
            # `output_text` (or omit `type`) while still exposing `.text`.
            if getattr(block, "text", None)
        ).strip()
        if not text:
            raise AICoachInvalidResponseError("AI 投资教练没有返回有效内容")
        usage = getattr(response, "usage", None)
        return ClaudeResult(
            text=text,
            model=str(getattr(response, "model", None) or self.model),
            input_tokens=getattr(usage, "input_tokens", None),
            output_tokens=getattr(usage, "output_tokens", None),
        )
