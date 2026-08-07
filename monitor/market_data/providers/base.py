from __future__ import annotations

from typing import Protocol

from monitor.market_data.domain import DailyBarRequest, ProviderResult


class ProviderError(RuntimeError):
    pass


class UnsupportedCapabilityError(ProviderError):
    pass


class DailyBarProvider(Protocol):
    name: str

    def supports(self, request: DailyBarRequest) -> bool: ...
    def fetch_daily_bars(self, request: DailyBarRequest) -> ProviderResult: ...
