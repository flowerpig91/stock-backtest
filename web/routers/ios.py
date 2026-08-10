"""iOS-specific account, device and future capability endpoints."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from monitor.database.orm_base import transactional
from pydantic import BaseModel, Field
from sqlalchemy import select

from monitor import auth
from monitor.database.orm_base import session_scope
from monitor.database.orm_models import (
    NotificationPreferenceOrm, UserDeviceOrm, UserOrm,
)
from web import deps

router = APIRouter(tags=["ios-v1"])


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class ProfileUpdate(BaseModel):
    display_name: str = Field(min_length=1, max_length=128)


class PasswordUpdate(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class DeviceIn(BaseModel):
    device_id: str = Field(min_length=1, max_length=128)
    device_token: str = Field(min_length=1, max_length=255)
    platform: str = Field(default="ios", pattern="^(ios)$")
    environment: str = Field(default="sandbox", pattern="^(sandbox|production)$")
    enabled: bool = True


class NotificationPreferencesIn(BaseModel):
    telegram_enabled: bool = True
    apns_enabled: bool = True
    morning_enabled: bool = True
    afternoon_enabled: bool = True
    market_alert_enabled: bool = True
    plan_reminder_enabled: bool = True
    system_enabled: bool = True
    timezone: str = Field(default="Asia/Shanghai", min_length=1, max_length=64)


def _preferences(row: NotificationPreferenceOrm | None, user_id: int) -> dict:
    if row is None:
        return {
            "user_id": user_id, "telegram_enabled": True,
            "apns_enabled": True, "morning_enabled": True,
            "afternoon_enabled": True, "market_alert_enabled": True,
            "plan_reminder_enabled": True, "system_enabled": True,
            "timezone": "Asia/Shanghai",
        }
    return {
        "user_id": row.user_id,
        "telegram_enabled": bool(row.telegram_enabled),
        "apns_enabled": bool(row.apns_enabled),
        "morning_enabled": bool(row.morning_enabled),
        "afternoon_enabled": bool(row.afternoon_enabled),
        "market_alert_enabled": bool(row.market_alert_enabled),
        "plan_reminder_enabled": bool(row.plan_reminder_enabled),
        "system_enabled": bool(row.system_enabled),
        "timezone": row.timezone,
    }


@router.get("/me")
def current_profile(user: UserOrm = Depends(deps.current_user)) -> dict:
    return auth.public_user(user)


@router.patch("/me")
@transactional
def update_profile(
    body: ProfileUpdate,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    with session_scope() as session:
        current = session.get(UserOrm, user.id)
        current.display_name = body.display_name.strip()
        current.updated_at = _now()
        session.flush()
        result = auth.public_user(current)
    return result


@router.put("/me/password")
@transactional
def update_password(
    body: PasswordUpdate,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    if not auth.change_password(user.id, body.current_password, body.new_password):
        raise HTTPException(status_code=400, detail="当前密码不正确")
    return {"ok": True, "message": "密码已修改，所有设备需要重新登录"}


@router.post("/devices")
@transactional
def register_device(
    body: DeviceIn,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    now = _now()
    with session_scope() as session:
        row = session.scalar(select(UserDeviceOrm).where(
            UserDeviceOrm.user_id == user.id,
            UserDeviceOrm.device_id == body.device_id,
        ))
        if row is None:
            row = UserDeviceOrm(
                user_id=user.id, device_id=body.device_id,
                created_at=now, updated_at=now,
            )
            session.add(row)
        row.device_token = body.device_token
        row.platform = body.platform
        row.environment = body.environment
        row.enabled = int(body.enabled)
        row.updated_at = now
        session.flush()
        return {
            "id": row.id, "device_id": row.device_id,
            "platform": row.platform, "environment": row.environment,
            "enabled": bool(row.enabled), "updated_at": row.updated_at,
        }


@router.delete("/devices/{device_id}")
@transactional
def remove_device(
    device_id: str,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    with session_scope() as session:
        row = session.scalar(select(UserDeviceOrm).where(
            UserDeviceOrm.user_id == user.id,
            UserDeviceOrm.device_id == device_id,
        ))
        if row is None:
            raise HTTPException(status_code=404, detail="设备不存在")
        session.delete(row)
    return {"removed": device_id}


@router.get("/notification-preferences")
def get_notification_preferences(
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    with session_scope() as session:
        row = session.get(NotificationPreferenceOrm, user.id)
        return _preferences(row, user.id)


@router.put("/notification-preferences")
@transactional
def set_notification_preferences(
    body: NotificationPreferencesIn,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    with session_scope() as session:
        row = session.get(NotificationPreferenceOrm, user.id)
        if row is None:
            row = NotificationPreferenceOrm(user_id=user.id, updated_at=_now())
            session.add(row)
        row.telegram_enabled = int(body.telegram_enabled)
        row.apns_enabled = int(body.apns_enabled)
        row.morning_enabled = int(body.morning_enabled)
        row.afternoon_enabled = int(body.afternoon_enabled)
        row.market_alert_enabled = int(body.market_alert_enabled)
        row.plan_reminder_enabled = int(body.plan_reminder_enabled)
        row.system_enabled = int(body.system_enabled)
        row.timezone = body.timezone
        row.updated_at = _now()
        session.flush()
        return _preferences(row, user.id)


@router.post("/ai/coach")
def ai_coach_placeholder(_user: UserOrm = Depends(deps.current_user)) -> None:
    raise HTTPException(status_code=501, detail="AI投资教练尚未开放")


@router.get("/ai/conversations")
def ai_conversations_placeholder(_user: UserOrm = Depends(deps.current_user)) -> list:
    return []


@router.get("/ai/conversations/{conversation_id}")
def ai_conversation_placeholder(
    conversation_id: str,
    _user: UserOrm = Depends(deps.current_user),
) -> None:
    raise HTTPException(status_code=404, detail=f"会话 {conversation_id} 不存在")
