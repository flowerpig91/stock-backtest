"""体验数据 Provider；静态快照可无缝替换为市场快照生成器。"""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Protocol


class DemoProvider(Protocol):
    """体验模式稳定数据契约，不包含任何用户身份。"""

    def home(self) -> dict: ...
    def observations(self) -> dict: ...
    def observation_detail(self, code: str) -> dict | None: ...
    def notifications(self) -> dict: ...
    def notification_detail(self, message_id: int) -> dict | None: ...
    def growth(self) -> dict: ...


class StaticSnapshotProvider:
    """从版本化 JSON 读取快照；每次返回副本，防止请求间状态污染。"""

    def __init__(self, fixture_dir: Path | None = None) -> None:
        self.fixture_dir = fixture_dir or Path(__file__).with_name("fixtures")
        self._cache: dict[str, dict] = {}

    def _read(self, name: str) -> dict:
        if name not in self._cache:
            path = self.fixture_dir / f"{name}.json"
            self._cache[name] = json.loads(path.read_text(encoding="utf-8"))
        return deepcopy(self._cache[name])

    def home(self) -> dict:
        return self._read("home")

    def observations(self) -> dict:
        return self._read("observations")

    def observation_detail(self, code: str) -> dict | None:
        return self._read("observation_details").get(code)

    def notifications(self) -> dict:
        return self._read("notifications")

    def notification_detail(self, message_id: int) -> dict | None:
        for item in self.notifications().get("items", []):
            if item.get("id") == message_id:
                return item
        return None

    def growth(self) -> dict:
        return self._read("growth")
