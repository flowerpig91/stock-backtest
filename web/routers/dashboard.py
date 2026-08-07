from fastapi import APIRouter, Depends, Query

from monitor.database.orm_models import UserOrm
from monitor.database.orm_base import transactional
from monitor.services import dashboard_service as service
from web import deps

router = APIRouter(tags=["dashboard"])

# Compatibility exports for tests and internal callers during the service migration.
db = service.db
_latest_report_per_code = service._latest_report_per_code
_market_overview = service._market_overview
_short_action_label = service._short_action_label
_today_plan = service._today_plan


@router.get("/dashboard")
def get_dashboard(user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.get_dashboard(user.id)


@router.post("/scan")
@transactional
def trigger_scan(
    codes: list[str] | None = None,
    notify: bool = Query(default=False),
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    return service.trigger_scan(user.id, codes, notify)
