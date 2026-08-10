"""统一消息中心 API。"""
from fastapi import APIRouter, Depends, HTTPException, Query

from monitor.database.orm_models import UserOrm
from monitor.notification import message_service
from web import deps

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("")
def list_notifications(
    category: str | None = Query(default=None),
    unread_only: bool = Query(default=False),
    cursor: int | None = Query(default=None, gt=0),
    limit: int = Query(default=30, ge=1, le=100),
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    """查询消息中心；未读是筛选条件，不是消息分类。"""
    try:
        return message_service.list_messages(
            user.id, category=category, unread_only=unread_only,
            cursor=cursor, limit=limit)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/read-all")
def mark_all_notifications_read(
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    """将当前用户的全部消息标记为已读。"""
    return {"updated_count": message_service.mark_all_read(user.id)}


@router.get("/{notification_id}")
def notification_detail(
    notification_id: int,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    """查询当前用户的一条完整消息及结构化详情。"""
    result = message_service.get_message(user.id, notification_id)
    if result is None:
        raise HTTPException(404, "消息不存在")
    return result


@router.post("/{notification_id}/read")
def mark_notification_read(
    notification_id: int,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    """将一条消息标记为已读。"""
    result = message_service.mark_read(user.id, notification_id)
    if result is None:
        raise HTTPException(404, "消息不存在")
    return result
