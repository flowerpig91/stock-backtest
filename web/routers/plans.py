from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Literal

from monitor.database.orm_models import UserOrm
from monitor.database.orm_base import transactional
from monitor.services import plan_service as service
from monitor.services.errors import NotFoundError, ValidationError
from web import deps
from web.schemas import CheckinIn, PlanIn, PlanStatusIn

router = APIRouter(tags=["plans"])


class PlanCreateIn(BaseModel):
    instrument_id: int = Field(gt=0, description="公共ETF标的内部ID")
    frequency: Literal["weekly", "monthly"] = "weekly"
    normal_amount: float = Field(default=0, ge=0)
    boost_ratio: float = Field(default=1.5, ge=1)
    weekday: str | None = None
    status: Literal["active", "paused", "disabled"] = "active"
    start_date: str | None = None

    def to_legacy(self, code: str) -> PlanIn:
        return PlanIn(code=code, **self.model_dump(exclude={"instrument_id"}))


@router.get("/plans/overview")
def get_plan_overview(
    months: int = Query(default=6, ge=1, le=24),
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    return service.get_plan_overview(months, user.id)


@router.get("/plans")
def list_plans(user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.list_plans(user.id)


@router.post("/plans")
def set_plan(body: PlanCreateIn,
             user: UserOrm = Depends(deps.current_user)) -> dict:
    from monitor.instrument_service import code_for_instrument_id
    code = code_for_instrument_id(body.instrument_id)
    if code is None:
        raise HTTPException(404, "ETF 不存在")
    return service.set_plan(body.to_legacy(code), user.id)


@router.patch("/plans/{instrument_id}/status")
@transactional
def set_plan_status(
    instrument_id: int, body: PlanStatusIn,
    user: UserOrm = Depends(deps.current_user)
) -> dict:
    from monitor.instrument_service import code_for_instrument_id
    code = code_for_instrument_id(instrument_id)
    if code is None:
        raise HTTPException(404, "ETF 不存在")
    try:
        return service.set_plan_status(code, body, user.id)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.delete("/plans/{instrument_id}")
@transactional
def delete_plan(instrument_id: int,
                user: UserOrm = Depends(deps.current_user)) -> dict:
    from monitor.instrument_service import code_for_instrument_id
    code = code_for_instrument_id(instrument_id)
    if code is None:
        raise HTTPException(404, "ETF 不存在")
    try:
        return service.delete_plan(code, user.id)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/plan-executions")
def list_plan_executions(
    start: str | None = None,
    end: str | None = None,
    code: str | None = None,
    status: str | None = Query(default=None),
    user: UserOrm = Depends(deps.current_user),
) -> list[dict]:
    return service.list_plan_executions(user.id, start, end, code, status)


@router.get("/dca-checkin")
def list_checkins(code: str | None = None, since: str | None = None,
                  user: UserOrm = Depends(deps.current_user)) -> list[dict]:
    return service.list_checkins(user.id, code, since)


@router.post("/dca-checkin")
@transactional
def create_checkin(body: CheckinIn,
                   user: UserOrm = Depends(deps.current_user)) -> dict:
    try:
        return service.create_checkin(user.id, body)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(400, str(exc)) from exc
