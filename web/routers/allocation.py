from fastapi import APIRouter, Depends

from monitor.database.orm_models import UserOrm
from monitor.services import allocation_service as service
from web import deps

router = APIRouter(tags=["allocation"])

# Compatibility aliases for callers that imported the former private helpers.
_by_category = lambda asset, targets, deviations, cash_target=0.0: service.by_category(
    asset, targets, cash_target)
_cash_deviation = service.cash_deviation


@router.get("/portfolio/analysis")
def get_allocation(user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.get_allocation(user.id)
