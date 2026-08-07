from fastapi import APIRouter, Depends, HTTPException, Query

from monitor.database.orm_models import UserOrm
from monitor.database.orm_base import transactional
from monitor.services import plan_service as service
from monitor.services.errors import NotFoundError, ValidationError
from web import deps
from web.schemas import CheckinIn, PlanIn, PlanStatusIn

router = APIRouter(tags=["plans"])


@router.get("/plans/overview")
def get_plan_overview(months: int = Query(default=6, ge=1, le=24)) -> dict:
    return service.get_plan_overview(months)


@router.get("/plans")
def list_plans() -> dict:
    return service.list_plans()


@router.put("/plans")
@transactional
def set_plan(body: PlanIn, user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.set_plan(body, user.id)


@router.patch("/plans/{code}/status")
@transactional
def set_plan_status(
    code: str, body: PlanStatusIn, user: UserOrm = Depends(deps.current_user)
) -> dict:
    try:
        return service.set_plan_status(code, body, user.id)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.delete("/plans/{code}")
@transactional
def delete_plan(code: str, user: UserOrm = Depends(deps.current_user)) -> dict:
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
) -> list[dict]:
    return service.list_plan_executions(start, end, code, status)


@router.get("/dca-checkin")
def list_checkins(code: str | None = None, since: str | None = None) -> list[dict]:
    return service.list_checkins(code, since)


@router.post("/dca-checkin")
@transactional
def create_checkin(body: CheckinIn) -> dict:
    try:
        return service.create_checkin(body)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(400, str(exc)) from exc
