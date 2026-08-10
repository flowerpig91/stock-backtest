"""Build watch/dashboard range metrics from canonical daily-bar facts."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from monitor.market_data import repository
from monitor.market_data.domain import Adjustment, InstrumentRef


def calculate_range_metrics(
    instrument: InstrumentRef,
    *,
    as_of: str | None = None,
    adjustment: Adjustment = Adjustment.FORWARD,
) -> list[dict]:
    """Calculate the four existing range views without calling a Provider."""
    end = date.fromisoformat(as_of) if as_of else date.today()
    # 52 weeks plus a small calendar buffer is enough for 250 trading days.
    start = end - timedelta(days=400)
    bars = repository.get_daily_bars(
        instrument.instrument_id, start.isoformat(), end.isoformat(), adjustment)
    if not bars:
        return []
    frame = pd.DataFrame([{
        "Date": bar.trade_date, "Open": bar.open, "High": bar.high,
        "Low": bar.low, "Close": bar.close, "Volume": bar.volume,
    } for bar in bars]).set_index("Date")
    frame.index = pd.to_datetime(frame.index)
    from monitor.daily_report import build_range_metric_rows
    return build_range_metric_rows(
        bars[-1].trade_date.isoformat(), instrument.symbol, frame,
        current_price=float(bars[-1].close))


def persist_range_metrics(instrument: InstrumentRef, *, as_of: str | None = None) -> int:
    """Persist derived rows; the caller may include this in its current transaction."""
    from monitor import database as db
    rows = calculate_range_metrics(instrument, as_of=as_of)
    for row in rows:
        db.upsert_range_metric(**row)
    return len(rows)
