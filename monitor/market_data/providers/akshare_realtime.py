"""AkShare realtime quote/IOPV adapter."""
from __future__ import annotations


class AkShareRealtimeProvider:
    name = "akshare"

    def fetch_quotes(self, codes: list[str]) -> dict[str, dict]:
        # Existing parser already normalizes the unstable Chinese column names.
        from monitor.fetch import get_realtime_snapshot
        return get_realtime_snapshot(codes)
