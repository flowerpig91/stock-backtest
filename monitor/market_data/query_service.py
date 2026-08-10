"""Business-facing market data reads; never calls an external provider."""
from __future__ import annotations

from datetime import date

from monitor import database as db
from monitor.infrastructure import get_cache_service


class MarketDataQueryService:
    def __init__(self, cache_factory=get_cache_service):
        self._cache_factory = cache_factory

    @staticmethod
    def _quote_key(code: str) -> str:
        # Current schema still uses code. This key can switch to instrument_id
        # when the instrument migration described in the architecture lands.
        return f"md:latest:quote:{code}"

    def cache_quotes(self, snapshots: dict[str, dict],
                     ttl_seconds: int | None = None) -> int:
        from monitor import config
        ttl = ttl_seconds or config.REDIS_QUOTE_TTL_SECONDS
        cache = self._cache_factory()
        written = 0
        for code, snapshot in snapshots.items():
            if snapshot.get("price") is None:
                continue
            if cache.set_json(self._quote_key(code), snapshot, ttl):
                written += 1
        return written

    def get_latest_quote(self, code: str) -> dict | None:
        value = self._cache_factory().get_json(self._quote_key(code))
        return value if isinstance(value, dict) else None

    def get_latest_quotes(self, codes: list[str]) -> dict[str, dict]:
        result = {}
        for code in codes:
            quote = self.get_latest_quote(code)
            if quote is not None:
                result[code] = quote
        return result

    def get_price_on_or_before(self, code: str, as_of: str) -> float | None:
        """Use today's fresh cache when possible, otherwise read MySQL only."""
        if as_of >= date.today().isoformat():
            quote = self.get_latest_quote(code)
            if quote and quote.get("price") is not None:
                return float(quote["price"])
        legacy_price = db.get_price_on_or_before(code, as_of)
        if legacy_price is not None:
            return float(legacy_price)
        fact = self.get_daily_close_on_or_before(code, as_of)
        return float(fact["close"]) if fact else None

    def get_daily_close_on_or_before(self, code: str, as_of: str) -> dict | None:
        """Read the canonical daily fact used when no fresher quote is available."""
        from monitor.market_data import repository
        from monitor.market_data.sync_service import _exchange_for, normalize_market
        info = db.get_etf_info(code)
        watch = db.get_watch_item(code)
        market = normalize_market(
            info.market if info else "CN")
        instrument = repository.find_instrument(
            market, _exchange_for(market, code), code)
        return repository.latest_daily_bar(
            instrument.instrument_id, as_of) if instrument else None

    def get_daily_bars_frame(self, symbol: str, market: str, start_date: str,
                             end_date: str, adjustment=None):
        """Read a confirmed-complete range from MySQL; never fetch externally."""
        import pandas as pd
        from monitor.market_data import repository
        from monitor.market_data.domain import Adjustment
        from monitor.market_data.sync_service import _exchange_for

        adjustment = adjustment or Adjustment.FORWARD
        instrument = repository.find_instrument(
            market.upper(), _exchange_for(market, symbol), symbol)
        if instrument is None or not repository.has_daily_bar_coverage(
                instrument.instrument_id, start_date, end_date, adjustment):
            return None
        bars = repository.get_daily_bars(
            instrument.instrument_id, start_date, end_date, adjustment)
        if not bars:
            return None
        frame = pd.DataFrame([{
            "Date": bar.trade_date, "Open": bar.open, "High": bar.high,
            "Low": bar.low, "Close": bar.close, "Volume": bar.volume,
        } for bar in bars]).set_index("Date")
        frame.index = pd.to_datetime(frame.index)
        return frame

    def get_latest_valuation(self, code: str, as_of: str | None = None) -> dict | None:
        from monitor.market_data import repository
        from monitor.market_data.sync_service import _exchange_for, normalize_market
        info = db.get_etf_info(code)
        watch = db.get_watch_item(code)
        market = normalize_market(
            info.market if info else "CN")
        instrument = repository.find_instrument(
            market, _exchange_for(market, code), code)
        return repository.latest_valuation(instrument.instrument_id, as_of) \
            if instrument else None


market_data_query = MarketDataQueryService()
