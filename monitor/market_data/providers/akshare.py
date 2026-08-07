from __future__ import annotations

from monitor.market_data.domain import (
    Adjustment, DailyBar, DailyBarRequest, ProviderResult,
)
from monitor.market_data.providers.base import ProviderError


class AkShareDailyBarProvider:
    name = "akshare"

    def supports(self, request: DailyBarRequest) -> bool:
        return request.instrument.market.upper() == "CN"

    def fetch_daily_bars(self, request: DailyBarRequest) -> ProviderResult:
        import akshare as ak
        import pandas as pd
        from src.net import call_with_retry

        adjust = {
            Adjustment.NONE: "",
            Adjustment.FORWARD: "qfq",
            Adjustment.BACKWARD: "hfq",
        }[request.adjustment]
        try:
            raw = call_with_retry(lambda: ak.fund_etf_hist_em(
                symbol=request.provider_symbol,
                period="daily",
                start_date=request.start_date.strftime("%Y%m%d"),
                end_date=request.end_date.strftime("%Y%m%d"),
                adjust=adjust,
            ), what=f"AkShare同步 {request.provider_symbol} 日线")
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"AkShare日线获取失败：{exc}") from exc
        if raw is None or raw.empty:
            raise ProviderError("AkShare日线返回为空")
        required = {"日期", "开盘", "最高", "最低", "收盘", "成交量"}
        if not required.issubset(raw.columns):
            raise ProviderError(f"AkShare日线字段不完整：{list(raw.columns)}")
        bars = []
        for _, values in raw.iterrows():
            trade_date = pd.to_datetime(values["日期"], errors="coerce")
            if pd.isna(trade_date):
                continue
            try:
                bars.append(DailyBar(
                    instrument_id=request.instrument.instrument_id,
                    trade_date=trade_date.date(), adjustment=request.adjustment,
                    open=float(values["开盘"]), high=float(values["最高"]),
                    low=float(values["最低"]), close=float(values["收盘"]),
                    volume=float(values["成交量"]), provider=self.name,
                    provider_symbol=request.provider_symbol,
                ))
            except (TypeError, ValueError):
                continue
        if not bars:
            raise ProviderError("AkShare日线没有可解析记录")
        return ProviderResult(provider=self.name, bars=bars)
