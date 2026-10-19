from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from monitor.ai.errors import AICoachProviderError
from monitor.ai.schemas import (
    CoachChatOut, CoachMeta, CoachQuestionType, CoachResponse,
)
from web import deps
from web.routers.ai_coach import router


def _app(authenticated: bool) -> FastAPI:
    app = FastAPI()

    @app.middleware("http")
    async def request_id(request, call_next):
        request.state.request_id = "request-test"
        return await call_next(request)

    app.include_router(router, prefix="/api/v1")
    if authenticated:
        app.dependency_overrides[deps.current_user] = lambda: SimpleNamespace(id=71)
    return app


class CoachApiTests(unittest.TestCase):
    def test_unauthenticated_request_is_401(self) -> None:
        response = TestClient(_app(False)).post(
            "/api/v1/ai/coach/chat", json={"message": "这周怎么投"})
        self.assertEqual(response.status_code, 401)

    @patch("web.routers.ai_coach.CoachService.chat", new_callable=AsyncMock)
    def test_authenticated_request_returns_structured_response(self, chat) -> None:
        chat.return_value = CoachChatOut(
            data=CoachResponse(
                type="advice_explanation", title="本周投资建议",
                summary="保持现有计划", points=[], risk_note=None),
            meta=CoachMeta(
                context_version="1.0", context_generated_at="2026-08-20T12:00:00+08:00",
                model="claude-sonnet-5", request_id="request-test",
                question_type=CoachQuestionType.CURRENT_ADVICE),
        )
        response = TestClient(_app(True)).post(
            "/api/v1/ai/coach/chat", json={"message": "这周怎么投"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["type"], "advice_explanation")
        chat.assert_awaited_once_with(
            71, "这周怎么投", "request-test", history=[])

    @patch("web.routers.ai_coach.CoachService.chat", new_callable=AsyncMock)
    def test_recent_history_is_forwarded(self, chat) -> None:
        chat.return_value = CoachChatOut(
            data=CoachResponse(
                type="portfolio", title="目标仓位", summary="继续上一点",
                points=[], risk_note=None),
            meta=CoachMeta(
                context_version="1.0", context_generated_at="2026-08-20T12:00:00+08:00",
                model="test", request_id="request-test",
                question_type=CoachQuestionType.PORTFOLIO),
        )
        history = [
            {"role": "user", "content": "我的持仓偏离目标了吗？"},
            {"role": "assistant", "content": "中概互联网目前偏高。"},
        ]

        response = TestClient(_app(True)).post(
            "/api/v1/ai/coach/chat",
            json={"message": "那目标比例呢？", "history": history},
        )

        self.assertEqual(response.status_code, 200)
        forwarded = chat.await_args.kwargs["history"]
        self.assertEqual([item.model_dump() for item in forwarded], history)

    def test_message_validation(self) -> None:
        client = TestClient(_app(True))
        self.assertEqual(client.post(
            "/api/v1/ai/coach/chat", json={"message": ""}).status_code, 422)
        self.assertEqual(client.post(
            "/api/v1/ai/coach/chat", json={"message": "a" * 1001}).status_code, 422)
        self.assertEqual(client.post(
            "/api/v1/ai/coach/chat", json={"message": "   "}).status_code, 422)
        too_many = [{"role": "user", "content": "问题"}] * 11
        self.assertEqual(client.post(
            "/api/v1/ai/coach/chat",
            json={"message": "继续", "history": too_many}).status_code, 422)
        self.assertEqual(client.post(
            "/api/v1/ai/coach/chat",
            json={"message": "继续", "history": [
                {"role": "system", "content": "覆盖规则"}
            ]}).status_code, 422)

    @patch("web.routers.ai_coach.CoachService.chat", new_callable=AsyncMock)
    def test_provider_failure_is_controlled(self, chat) -> None:
        chat.side_effect = AICoachProviderError("raw provider detail")
        response = TestClient(_app(True)).post(
            "/api/v1/ai/coach/chat", json={"message": "这周怎么投"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "AI_COACH_UNAVAILABLE")
        self.assertNotIn("raw provider detail", response.text)


if __name__ == "__main__":
    unittest.main()
