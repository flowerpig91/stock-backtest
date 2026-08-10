from fastapi import APIRouter, Depends, HTTPException, Query

from monitor.database.orm_models import UserOrm
from monitor.database.orm_base import transactional
from monitor.services import asset_service as service
from monitor.services.errors import ValidationError
from web import deps
from web.schemas import CashIn, PositionSyncIn, TradeIn, TradePlanLinkIn

router = APIRouter(tags=["positions"])


def _validation(call):
    try:
        return call()
    except ValidationError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/positions")
def list_positions(user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.list_positions(user.id)


@router.get("/asset-analytics")
def get_asset_analytics(months: int = Query(default=12, ge=1, le=60),
                        user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.get_asset_analytics(user.id, months)


@router.get("/cash-flows")
def list_cash_flows(
    start: str | None = None,
    end: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    return service.list_cash_flows(user.id, start, end, limit, offset)


@router.post("/trades")
@transactional
def create_trade(body: TradeIn, user: UserOrm = Depends(deps.current_user)) -> dict:
    return _validation(lambda: service.create_trade(body, user.id))


@router.get("/trades")
def list_trades(
    code: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    user: UserOrm = Depends(deps.current_user),
) -> list[dict]:
    return service.list_trades(user.id, code, limit)


@router.get("/trades/paged")
def list_trades_paged(
    code: str | None = None,
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    return service.list_trades_paged(user.id, code, limit, offset)


@router.patch("/trades/{trade_id}/plan-execution")
@transactional
def link_trade_to_plan(
    trade_id: int, body: TradePlanLinkIn,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    return _validation(lambda: service.link_trade_to_plan(user.id, trade_id, body))


@router.post("/positions/{code}/sync")
@transactional
def sync_position(
    code: str, body: PositionSyncIn,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    return _validation(lambda: service.sync_position(code, body, user.id))


@router.get("/positions/{code}/sync-logs")
def list_sync_logs(code: str, user: UserOrm = Depends(deps.current_user)) -> list[dict]:
    return service.list_sync_logs(user.id, code)


@router.post("/cash")
@transactional
def change_cash(body: CashIn, user: UserOrm = Depends(deps.current_user)) -> dict:
    return _validation(lambda: service.change_cash(user.id, body))


@router.get("/cash")
def get_cash(start: str | None = None, end: str | None = None,
             user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.get_cash(user.id, start, end)


@router.get("/snapshots")
def list_snapshots(limit: int = Query(default=90, ge=1, le=1000),
                   user: UserOrm = Depends(deps.current_user)) -> list[dict]:
    return service.list_snapshots(user.id, limit)
