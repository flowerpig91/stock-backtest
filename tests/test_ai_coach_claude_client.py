from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from monitor.ai.claude_client import ClaudeClient
from monitor.ai.coach_service import CoachService
from monitor.ai.errors import (
    AICoachInvalidResponseError, AICoachProviderError, AICoachTimeoutError,
)
from monitor.ai.schemas import ClaudeResult


def _sdk_with_response(text: str):
    sdk = SimpleNamespace(messages=SimpleNamespace(create=AsyncMock()))
    sdk.messages.create.return_value = SimpleNamespace(
        model="claude-sonnet-5",
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=10, output_tokens=20),
    )
    return sdk


class ClaudeClientTests(unittest.IsolatedAsyncioTestCase):
    @patch("anthropic.AsyncAnthropic")
    def test_configured_base_url_is_passed_to_sdk(self, sdk_class) -> None:
        ClaudeClient(
            api_key="test-only", base_url="https://claude-proxy.example/v1",
            model="test", timeout=5, max_tokens=100)
        self.assertEqual(
            sdk_class.call_args.kwargs["base_url"],
            "https://claude-proxy.example/v1",
        )

    @patch("anthropic.AsyncAnthropic")
    def test_empty_base_url_keeps_sdk_default(self, sdk_class) -> None:
        ClaudeClient(
            api_key="test-only", base_url=None, model="test",
            timeout=5, max_tokens=100)
        self.assertNotIn("base_url", sdk_class.call_args.kwargs)

    async def test_successful_async_call(self) -> None:
        payload = {
            "type": "advice_explanation", "title": "本周投资建议",
            "summary": "保持计划", "points": [], "risk_note": None,
        }
        sdk = _sdk_with_response(json.dumps(payload, ensure_ascii=False))
        client = ClaudeClient(
            api_key="test-only", model="claude-sonnet-5", timeout=5,
            max_tokens=500, sdk_client=sdk)

        result = await client.generate("system", "user")

        self.assertEqual(result.input_tokens, 10)
        call = sdk.messages.create.call_args.kwargs
        self.assertEqual(call["model"], "claude-sonnet-5")
        self.assertEqual(call["output_config"]["format"]["type"], "json_schema")

    async def test_timeout_is_controlled(self) -> None:
        sdk = _sdk_with_response("")
        sdk.messages.create.side_effect = TimeoutError()
        client = ClaudeClient(
            api_key="test-only", model="test", timeout=1,
            max_tokens=100, sdk_client=sdk)
        with self.assertRaises(AICoachTimeoutError):
            await client.generate("system", "user")

    async def test_provider_error_is_controlled(self) -> None:
        sdk = _sdk_with_response("")
        sdk.messages.create.side_effect = RuntimeError("provider secret detail")
        client = ClaudeClient(
            api_key="test-only", model="test", timeout=1,
            max_tokens=100, sdk_client=sdk)
        with self.assertRaises(AICoachProviderError):
            await client.generate("system", "user")

    async def test_empty_result_is_invalid_response(self) -> None:
        client = ClaudeClient(
            api_key="test-only", model="test", timeout=1, max_tokens=100,
            sdk_client=_sdk_with_response(""))
        with self.assertRaises(AICoachInvalidResponseError):
            await client.generate("system", "user")

    async def test_compatible_gateway_output_text_block_is_accepted(self) -> None:
        sdk = _sdk_with_response("ignored")
        sdk.messages.create.return_value.content = [SimpleNamespace(
            type="output_text", text='{"type":"general"}')]
        client = ClaudeClient(
            api_key="test-only", model="test", timeout=1, max_tokens=100,
            sdk_client=sdk)

        result = await client.generate("system", "user")

        self.assertEqual(result.text, '{"type":"general"}')

    def test_invalid_json_returns_safe_fallback(self) -> None:
        result = CoachService._parse_response("not-json")
        self.assertEqual(result.type, "general")
        self.assertEqual(result.points, [])

    def test_extracts_json_wrapped_in_gateway_prose(self) -> None:
        result = CoachService._parse_response(
            'Here is the result:\n{"type":"advice_explanation",'
            '"title":"建议","summary":"保持计划","points":[]}\nDone')
        self.assertEqual(result.type, "advice_explanation")
        self.assertIsNone(result.risk_note)

    async def test_service_repairs_invalid_response_once(self) -> None:
        context_service = Mock()
        context_service.build.return_value = {
            "meta": {"generated_at": "2026-08-20T15:22:13+08:00"},
            "funds": {"available_cash": 1000},
        }
        client = Mock()
        client.generate = AsyncMock(side_effect=[
            ClaudeResult(text="not-json", model="test-model"),
            ClaudeResult(
                text=json.dumps({
                    "type": "advice_explanation",
                    "title": "本周投资建议",
                    "summary": "估值和配置偏差共同提高了本周投入。",
                    "points": [],
                    "risk_note": None,
                }, ensure_ascii=False),
                model="test-model",
            ),
        ])
        service = CoachService(
            context_service=context_service, claude_client=client)

        result = await service.chat(
            1, "为什么这周建议投入更多？", "request-id")

        self.assertEqual(client.generate.await_count, 2)
        self.assertEqual(result.data.type, "advice_explanation")
        self.assertIn("配置偏差", result.data.summary)

    async def test_service_returns_safe_fallback_for_empty_200_response(self) -> None:
        context_service = Mock()
        context_service.build.return_value = {
            "meta": {"generated_at": "2026-08-20T15:22:13+08:00"},
            "current_advice": {"items": []},
        }
        client = Mock()
        client.generate = AsyncMock(side_effect=AICoachInvalidResponseError(
            "provider raw empty detail"))
        service = CoachService(
            context_service=context_service, claude_client=client)

        result = await service.chat(1, "这周怎么投？", "request-id")

        self.assertEqual(result.data.type, "general")
        self.assertIn("稍后重试", result.data.summary)
        self.assertEqual(result.meta.model, "claude-sonnet-5")


if __name__ == "__main__":
    unittest.main()
