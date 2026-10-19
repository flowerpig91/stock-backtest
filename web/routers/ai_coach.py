"""Authenticated AI Coach Phase 1 API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from monitor.ai.coach_service import CoachService
from monitor.ai.errors import AICoachError
from monitor.ai.schemas import CoachChatIn, CoachChatOut
from monitor.database.orm_models import UserOrm
from web import deps

router = APIRouter(prefix="/ai/coach", tags=["ai-coach"])


@router.post("/chat", response_model=CoachChatOut)
async def chat(
    body: CoachChatIn,
    request: Request,
    user: UserOrm = Depends(deps.current_user),
) -> CoachChatOut:
    try:
        return await CoachService().chat(
            user.id, body.message.strip(), request.state.request_id,
            history=body.history,
        )
    except AICoachError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.code,
        ) from exc
