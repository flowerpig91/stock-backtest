"""体验模式应用服务。"""
from __future__ import annotations

import os

from .provider import DemoProvider, StaticSnapshotProvider


def _build_provider() -> DemoProvider:
    provider_name = os.getenv("DEMO_PROVIDER", "static").strip().lower()
    if provider_name != "static":
        # SnapshotGenerator 在动态 Demo 阶段实现；当前安全回退到内置快照。
        return StaticSnapshotProvider()
    return StaticSnapshotProvider()


provider: DemoProvider = _build_provider()


def home() -> dict:
    return provider.home()


def observations() -> dict:
    return provider.observations()


def observation_detail(code: str) -> dict | None:
    return provider.observation_detail(code)


def notifications() -> dict:
    return provider.notifications()


def notification_detail(message_id: int) -> dict | None:
    return provider.notification_detail(message_id)


def growth() -> dict:
    return provider.growth()
