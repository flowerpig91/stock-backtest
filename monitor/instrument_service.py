"""Transition adapter between legacy ETF code and immutable instrument_id."""
from __future__ import annotations

from monitor.market_data import repository
from monitor.market_data.sync_service import _exchange_for, ensure_legacy_instrument


def ensure_cn_etf(code: str, *, name: str = "", currency: str | None = "CNY"):
    value = str(code or "").strip().upper()
    if not value:
        raise ValueError("ETF 代码不能为空")
    return ensure_legacy_instrument(
        value, "CN", name=name, currency=currency)


def instrument_id_for_code(code: str, *, create: bool = True,
                           name: str = "") -> int | None:
    value = str(code or "").strip().upper()
    instrument = repository.find_instrument(
        "CN", _exchange_for("CN", value), value)
    if instrument is None and create:
        instrument = ensure_cn_etf(value, name=name)
    return int(instrument.instrument_id) if instrument else None


def code_for_instrument_id(instrument_id: int) -> str | None:
    instrument = repository.get_instrument(int(instrument_id))
    if instrument is None or instrument.market.upper() != "CN":
        return None
    return instrument.symbol
