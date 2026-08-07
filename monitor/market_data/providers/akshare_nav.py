"""AkShare/EastMoney-compatible fund NAV adapter."""
from __future__ import annotations

from datetime import date


class AkShareNavProvider:
    name = "akshare_unit_nav"

    def fetch_navs(self, code: str, start_date: date, end_date: date) -> list[dict]:
        import pandas as pd
        from monitor.premium_backfill import _fetch_unit_nav_history
        from src.net import call_with_retry

        start_arg, end_arg = start_date.strftime("%Y%m%d"), end_date.strftime("%Y%m%d")
        raw = call_with_retry(
            lambda: _fetch_unit_nav_history(code, start_arg, end_arg),
            what=f"Worker同步 {code} 单位净值")
        if raw is None or raw.empty:
            return []
        rows = raw[["净值日期", "单位净值"]].copy()
        rows.columns = ["date", "unit_nav"]
        rows["date"] = pd.to_datetime(rows["date"], errors="coerce").dt.date
        rows["unit_nav"] = pd.to_numeric(rows["unit_nav"], errors="coerce")
        rows = rows.dropna()
        rows = rows[rows["unit_nav"] > 0]
        return [{"date": str(row.date), "unit_nav": float(row.unit_nav)}
                for row in rows.itertuples(index=False)]
