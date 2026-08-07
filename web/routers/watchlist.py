from fastapi import APIRouter, Depends, HTTPException, Query

from monitor.database.orm_models import UserOrm
from monitor.database.orm_base import transactional
from monitor.services import watchlist_service as service
from monitor.services.errors import NotFoundError
from web import deps
from web.schemas import WatchlistIn

router = APIRouter(tags=["watchlist"])


@router.get("/watchlist")
def list_watchlist() -> list[dict]:
    return service.list_watchlist()


@router.post("/watchlist")
@transactional
def add_watchlist(body: WatchlistIn, user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.add_watchlist(user.id, body.model_dump())


@router.post("/watchlist/{code}/initialize")
@transactional
def initialize_watchlist_data(
    code: str, days: int = Query(default=365, ge=30, le=365)
) -> dict:
    try:
        return service.initialize_watchlist_data(code, days)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.delete("/watchlist/{code}")
@transactional
def remove_watchlist(code: str, user: UserOrm = Depends(deps.current_user)) -> dict:
    try:
        return service.remove_watchlist(user.id, code)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/etf-info")
def list_etf_info() -> list[dict]:
    return service.list_etf_info()
