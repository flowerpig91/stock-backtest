"""消息事实、消息中心查询与多渠道投递编排。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from sqlalchemy import or_, select

from monitor import config
from monitor.database.orm_base import session_scope, transactional
from monitor.database.orm_models import (
    NotificationDeliveryOrm, NotificationMessageOrm,
    NotificationPreferenceOrm, NotificationTemplateOrm, UserDeviceOrm,
)
from monitor.user_scope import scoped_user_id

CATEGORIES = {"market_alert", "plan_reminder", "system"}
SEVERITIES = {"info", "warning", "critical"}


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@transactional
def seed_templates() -> None:
    with session_scope() as session:
        defaults = [
            ("market_watch_report", "daily_market_scan", "market_watch_report",
             "{instrument_name}：{status}", "{summary}", "{content}"),
            ("plan_checkin", "plan_execution", "plan_checkin",
             "{instrument_name}定投{status_label}", "{summary}", "{content}"),
        ]
        for code, scene, typ, title, summary, content in defaults:
            exists = session.scalar(select(NotificationTemplateOrm).where(
                NotificationTemplateOrm.template_code == code,
                NotificationTemplateOrm.version == 1))
            if exists is None:
                session.add(NotificationTemplateOrm(
                    template_code=code, version=1, scene=scene,
                    message_type=typ, title_template=title,
                    summary_template=summary, content_template=content,
                    status="active", created_at=_now(),
                ))


def render_template(template_code: str, values: dict) -> dict:
    with session_scope() as session:
        row = session.scalar(select(NotificationTemplateOrm).where(
            NotificationTemplateOrm.template_code == template_code,
            NotificationTemplateOrm.status == "active",
        ).order_by(NotificationTemplateOrm.version.desc()).limit(1))
        if row is None:
            raise RuntimeError(f"消息模板不存在：{template_code}")
        safe = {key: str(value) for key, value in values.items()}
        return {
            "template_code": row.template_code, "template_version": row.version,
            "title": row.title_template.format_map(safe),
            "summary": (row.summary_template or "").format_map(safe),
            "content": row.content_template.format_map(safe),
        }


@transactional
def create_message(*, user_id: int | None = None, category: str, scene: str,
                   message_type: str, severity: str, title: str,
                   summary: str, content: str, payload: dict | None,
                   idempotency_key: str, instrument_id: int | None = None,
                   group_key: str | None = None,
                   source_type: str | None = None,
                   source_id: str | None = None,
                   template_code: str | None = None,
                   template_version: int | None = None,
                   occurred_at: str | None = None) -> dict:
    user_id = scoped_user_id(user_id)
    if category not in CATEGORIES:
        raise ValueError(f"不支持的消息分类：{category}")
    if severity not in SEVERITIES:
        raise ValueError(f"不支持的消息级别：{severity}")
    now = _now()
    with session_scope() as session:
        existing = session.scalar(select(NotificationMessageOrm).where(
            NotificationMessageOrm.idempotency_key == idempotency_key))
        if existing is not None:
            return _message_dict(existing)
        row = NotificationMessageOrm(
            user_id=user_id, category=category, scene=scene,
            message_type=message_type, severity=severity,
            template_code=template_code, template_version=template_version,
            title=title, summary=summary, content=content,
            payload_json=json.dumps(payload or {}, ensure_ascii=False),
            instrument_id=instrument_id, source_type=source_type,
            source_id=source_id, source_event_id=idempotency_key,
            idempotency_key=idempotency_key, group_key=group_key,
            occurred_at=occurred_at or now, created_at=now,
        )
        session.add(row)
        session.flush()
        _create_deliveries(session, row, now)
        return _message_dict(row)


def _create_deliveries(session, message: NotificationMessageOrm, now: str) -> None:
    preference = session.get(NotificationPreferenceOrm, message.user_id)
    category_enabled = bool(getattr(
        preference, f"{message.category}_enabled", 1))
    if not category_enabled:
        return
    if bool(getattr(preference, "telegram_enabled", 1)):
        session.add(NotificationDeliveryOrm(
            notification_id=message.id, channel="telegram",
            target_key="default", status=(
                "pending" if config.telegram_configured() else "skipped"),
            queued_at=now, created_at=now,
            error_code=(None if config.telegram_configured() else "not_configured"),
        ))
    if bool(getattr(preference, "apns_enabled", 1)):
        devices = session.scalars(select(UserDeviceOrm).where(
            UserDeviceOrm.user_id == message.user_id,
            UserDeviceOrm.platform == "ios", UserDeviceOrm.enabled == 1,
        )).all()
        for device in devices:
            session.add(NotificationDeliveryOrm(
                notification_id=message.id, channel="apns",
                target_key=device.device_id, user_device_id=device.id,
                # APNs sender is deliberately reserved; message center works now.
                status="pending", queued_at=now, created_at=now,
            ))


def list_messages(user_id: int, *, category: str | None = None,
                  unread_only: bool = False, cursor: int | None = None,
                  limit: int = 30) -> dict:
    with session_scope() as session:
        stmt = select(NotificationMessageOrm).where(
            NotificationMessageOrm.user_id == int(user_id),
            NotificationMessageOrm.archived_at.is_(None),
        )
        if category:
            if category not in CATEGORIES:
                raise ValueError("不支持的消息分类")
            stmt = stmt.where(NotificationMessageOrm.category == category)
        if unread_only:
            stmt = stmt.where(NotificationMessageOrm.read_at.is_(None))
        if cursor:
            stmt = stmt.where(NotificationMessageOrm.id < int(cursor))
        rows = session.scalars(stmt.order_by(
            NotificationMessageOrm.id.desc()).limit(limit + 1)).all()
        has_more = len(rows) > limit
        rows = rows[:limit]
        unread_count = _unread_count(session, user_id)
        return {"items": [_message_dict(row) for row in rows],
                "unread_count": unread_count,
                "next_cursor": rows[-1].id if has_more and rows else None}


def _unread_count(session, user_id: int) -> int:
    from sqlalchemy import func
    return int(session.scalar(select(func.count()).select_from(
        NotificationMessageOrm).where(
        NotificationMessageOrm.user_id == int(user_id),
        NotificationMessageOrm.read_at.is_(None),
        NotificationMessageOrm.archived_at.is_(None))) or 0)


def get_message(user_id: int, notification_id: int) -> dict | None:
    with session_scope() as session:
        row = session.scalar(select(NotificationMessageOrm).where(
            NotificationMessageOrm.id == int(notification_id),
            NotificationMessageOrm.user_id == int(user_id)))
        if row is None:
            return None
        return _message_dict(row)


@transactional
def mark_read(user_id: int, notification_id: int) -> dict | None:
    with session_scope() as session:
        row = session.scalar(select(NotificationMessageOrm).where(
            NotificationMessageOrm.id == int(notification_id),
            NotificationMessageOrm.user_id == int(user_id)))
        if row is None:
            return None
        row.read_at = row.read_at or _now()
        session.flush()
        return _message_dict(row)


@transactional
def mark_all_read(user_id: int) -> int:
    with session_scope() as session:
        rows = session.scalars(select(NotificationMessageOrm).where(
            NotificationMessageOrm.user_id == int(user_id),
            NotificationMessageOrm.read_at.is_(None))).all()
        now = _now()
        for row in rows:
            row.read_at = now
        return len(rows)


def deliver_pending_telegram(limit: int = 20) -> int:
    """只重试投递，不重新扫描或重新生成消息。"""
    from monitor.notification import telegram
    now = _now()
    sent = 0
    with session_scope() as session:
        rows = session.scalars(select(NotificationDeliveryOrm).where(
            NotificationDeliveryOrm.channel == "telegram",
            NotificationDeliveryOrm.status.in_(("pending", "failed")),
            or_(NotificationDeliveryOrm.next_retry_at.is_(None),
                NotificationDeliveryOrm.next_retry_at <= now),
        ).order_by(NotificationDeliveryOrm.id).limit(limit)).all()
        for delivery in rows:
            message = session.get(NotificationMessageOrm, delivery.notification_id)
            delivery.attempt_count += 1
            delivery.updated_at = now
            if message is not None and telegram.send(message.content):
                delivery.status = "sent"
                delivery.sent_at = now
                sent += 1
            else:
                delivery.status = "failed"
                delivery.error_code = "telegram_failed"
                delivery.next_retry_at = (
                    datetime.now().astimezone() + timedelta(
                        seconds=min(3600, 30 * 2 ** delivery.attempt_count))
                ).isoformat(timespec="seconds")
    return sent


def deliver_pending_apns(limit: int = 50) -> int:
    from monitor.notification import apns
    now = _now()
    sent = 0
    with session_scope() as session:
        rows = session.scalars(select(NotificationDeliveryOrm).where(
            NotificationDeliveryOrm.channel == "apns",
            NotificationDeliveryOrm.status.in_(("pending", "failed")),
            or_(NotificationDeliveryOrm.next_retry_at.is_(None),
                NotificationDeliveryOrm.next_retry_at <= now),
        ).order_by(NotificationDeliveryOrm.id).limit(limit)).all()
        for delivery in rows:
            message = session.get(NotificationMessageOrm, delivery.notification_id)
            device = session.get(UserDeviceOrm, delivery.user_device_id)
            delivery.attempt_count += 1
            delivery.updated_at = now
            if message is None or device is None or not device.enabled:
                delivery.status = "skipped"
                delivery.error_code = "target_unavailable"
                continue
            ok, provider_id, error = apns.send(
                device_token=device.device_token,
                environment=device.environment,
                title=message.title, body=message.summary or message.content[:160],
                notification_id=message.id)
            delivery.provider_message_id = provider_id
            if ok:
                delivery.status = "sent"
                delivery.sent_at = now
                sent += 1
            else:
                delivery.status = "failed"
                delivery.error_code = "apns_failed"
                delivery.error_message = error
                delivery.next_retry_at = (
                    datetime.now().astimezone() + timedelta(
                        seconds=min(3600, 30 * 2 ** delivery.attempt_count))
                ).isoformat(timespec="seconds")
    return sent


def deliver_pending() -> dict:
    return {"telegram": deliver_pending_telegram(),
            "apns": deliver_pending_apns()}


def _message_dict(row: NotificationMessageOrm) -> dict:
    return {
        "id": row.id, "user_id": row.user_id, "category": row.category,
        "scene": row.scene, "message_type": row.message_type,
        "severity": row.severity, "title": row.title,
        "summary": row.summary, "content": row.content,
        "payload": json.loads(row.payload_json or "{}"),
        "instrument_id": row.instrument_id, "group_key": row.group_key,
        "occurred_at": row.occurred_at, "read_at": row.read_at,
        "created_at": row.created_at,
    }
