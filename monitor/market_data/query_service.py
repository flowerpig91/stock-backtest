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

    def get_price_on_or_before(self, code: str, as_of: str) -> float | None:
        """Use today's fresh cache when possible, otherwise read MySQL only."""
        if as_of >= date.today().isoformat():
            quote = self.get_latest_quote(code)
            if quote and quote.get("price") is not None:
                return float(quote["price"])
        return db.get_price_on_or_before(code, as_of)


market_data_query = MarketDataQueryService()
