"""供应商无关的市场数据领域模型。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum


class Adjustment(str, Enum):
    NONE = "none"
    FORWARD = "forward"
    BACKWARD = "backward"


class QualityStatus(str, Enum):
    VALID = "valid"
    STALE = "stale"
    PARTIAL = "partial"
    SUSPECT = "suspect"
    REJECTED = "rejected"


@dataclass(frozen=True)
class InstrumentRef:
    instrument_id: int
    market: str
    exchange: str
    symbol: str
    name: str = ""


@dataclass(frozen=True)
class DailyBarRequest:
    instrument: InstrumentRef
    provider_symbol: str
    start_date: date
    end_date: date
    adjustment: Adjustment

    def __post_init__(self):
        if self.start_date > self.end_date:
            raise ValueError("start_date 不能晚于 end_date")
        if not isinstance(self.adjustment, Adjustment):
            raise TypeError("adjustment 必须显式使用 Adjustment 枚举")


@dataclass(frozen=True)
class DailyBar:
    instrument_id: int
    trade_date: date
    adjustment: Adjustment
    open: float
    high: float
    low: float
    close: float
    volume: float
    provider: str
    provider_symbol: str
    provider_time: str | None = None
    quality_status: QualityStatus = QualityStatus.VALID
    quality_message: str | None = None
    data_version: str = "v1"


@dataclass
class ProviderResult:
    provider: str
    bars: list[DailyBar] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def validate_daily_bar(bar: DailyBar) -> list[str]:
    errors: list[str] = []
    values = (bar.open, bar.high, bar.low, bar.close)
    if any(value <= 0 for value in values):
        errors.append("OHLC必须大于0")
    if bar.volume < 0:
        errors.append("成交量不能小于0")
    if bar.high < max(bar.open, bar.low, bar.close):
        errors.append("最高价小于OHLC中的其他价格")
    if bar.low > min(bar.open, bar.high, bar.close):
        errors.append("最低价大于OHLC中的其他价格")
    return errors
