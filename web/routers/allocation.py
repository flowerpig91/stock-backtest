from fastapi import APIRouter, Depends, HTTPException

from monitor.database.orm_models import UserOrm
from monitor.database.orm_base import transactional
from monitor.services import allocation_service as service
from monitor.services.errors import ValidationError
from web import deps
from web.schemas import AllocationIn, CashAllocationIn

router = APIRouter(tags=["allocation"])

# Compatibility aliases for callers that imported the former private helpers.
_by_category = lambda asset, targets, deviations, cash_target=0.0: service.by_category(
    asset, targets, cash_target)
_cash_deviation = service.cash_deviation


@router.get("/asset-allocation")
def get_allocation() -> dict:
    return service.get_allocation()


@router.put("/asset-allocation")
@transactional
def set_allocation(body: AllocationIn, user: UserOrm = Depends(deps.current_user)) -> dict:
    try:
        return service.set_allocation(user.id, body.model_dump())
    except ValidationError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.put("/asset-allocation/cash")
@transactional
def set_cash_allocation(
    body: CashAllocationIn, user: UserOrm = Depends(deps.current_user)
) -> dict:
    return service.set_cash_allocation(user.id, body.target_weight)
