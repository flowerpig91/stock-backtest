"""Legacy AkShare/Legulegu valuation behind a worker-only adapter."""
from __future__ import annotations


class AkShareValuationProvider:
    name = "akshare_legulegu"

    def fetch_valuation(self, code: str) -> dict:
        from src.valuation import get_valuation
        return get_valuation(code)
