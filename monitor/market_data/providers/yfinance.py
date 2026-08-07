from __future__ import annotations

from datetime import timedelta

from monitor.market_data.domain import Adjustment, DailyBar, DailyBarRequest, ProviderResult
from monitor.market_data.providers.base import ProviderError


class YFinanceDailyBarProvider:
    name = "yfinance"

    def supports(self, request: DailyBarRequest) -> bool:
        return request.instrument.market.upper() in {"US", "HK"}

    def fetch_daily_bars(self, request: DailyBarRequest) -> ProviderResult:
        import pandas as pd
        import yfinance as yf

        # yfinance end 为 exclusive，领域请求的 end_date 为 inclusive。
        try:
            raw = yf.download(
                request.provider_symbol,
                start=request.start_date.isoformat(),
                end=(request.end_date + timedelta(days=1)).isoformat(),
                auto_adjust=request.adjustment == Adjustment.FORWARD,
                back_adjust=request.adjustment == Adjustment.BACKWARD,
                progress=False,
            )
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"yfinance日线获取失败：{exc}") from exc
        if raw is None or raw.empty:
            raise ProviderError("yfinance日线返回为空")
        if isinstance(raw.columns, pd.MultiIndex):
            raw.columns = raw.columns.get_level_values(0)
        required = {"Open", "High", "Low", "Close", "Volume"}
        if not required.issubset(raw.columns):
            raise ProviderError(f"yfinance日线字段不完整：{list(raw.columns)}")
        bars = []
        for index, row in raw.iterrows():
            try:
                bars.append(DailyBar(
                    instrument_id=request.instrument.instrument_id,
                    trade_date=pd.Timestamp(index).date(), adjustment=request.adjustment,
                    open=float(row["Open"]), high=float(row["High"]),
                    low=float(row["Low"]), close=float(row["Close"]),
                    volume=float(row["Volume"]), provider=self.name,
                    provider_symbol=request.provider_symbol,
                ))
            except (TypeError, ValueError):
                continue
        if not bars:
            raise ProviderError("yfinance日线没有可解析记录")
        return ProviderResult(provider=self.name, bars=bars)
