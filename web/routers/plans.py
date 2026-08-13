from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Literal

from monitor.database.orm_models import UserOrm
from monitor.database.orm_base import transactional
from monitor.services import plan_service as service
from monitor.services.errors import NotFoundError, ValidationError
from web import deps
from web.schemas import PlanIn, PlanStatusIn

router = APIRouter(tags=["plans"])


class PlanCreateIn(BaseModel):
    instrument_id: int = Field(gt=0, description="公共ETF标的内部ID")
    frequency: Literal["weekly", "monthly"] = "weekly"
    amount: float = Field(default=0, ge=0)
    boost_ratio: float = Field(default=1.5, ge=1)
    weekday: str | None = None
    status: Literal["active", "paused", "ended"] = "active"
    start_date: str | None = None

    def to_plan(self, code: str) -> PlanIn:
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
    try:
        return service.create_plan(body.to_plan(code), user.id)
    except ValidationError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.put("/plans/id/{plan_id}")
def update_plan(
    plan_id: int, body: PlanCreateIn,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    from monitor.instrument_service import code_for_instrument_id
    code = code_for_instrument_id(body.instrument_id)
    if code is None:
        raise HTTPException(404, "ETF 不存在")
    try:
        return service.update_plan(plan_id, body.to_plan(code), user.id)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.patch("/plans/id/{plan_id}/status")
@transactional
def set_plan_status_by_id(
    plan_id: int, body: PlanStatusIn,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    try:
        return service.set_plan_status_by_id(plan_id, body, user.id)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.delete("/plans/id/{plan_id}")
@transactional
def end_plan_by_id(
    plan_id: int,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    try:
        return service.end_plan_by_id(plan_id, user.id)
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
