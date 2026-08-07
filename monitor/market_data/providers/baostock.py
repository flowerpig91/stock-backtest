from __future__ import annotations

from monitor.market_data.domain import Adjustment, DailyBar, DailyBarRequest, ProviderResult
from monitor.market_data.providers.base import ProviderError


class BaoStockDailyBarProvider:
    name = "baostock"

    def supports(self, request: DailyBarRequest) -> bool:
        return request.instrument.market.upper() == "CN"

    def fetch_daily_bars(self, request: DailyBarRequest) -> ProviderResult:
        import baostock as bs

        adjust = {
            Adjustment.NONE: "3",
            Adjustment.FORWARD: "2",
            Adjustment.BACKWARD: "1",
        }[request.adjustment]
        login = bs.login()
        if login.error_code != "0":
            raise ProviderError(f"BaoStock登录失败：{login.error_msg}")
        try:
            result = bs.query_history_k_data_plus(
                request.provider_symbol,
                "date,open,high,low,close,volume",
                start_date=request.start_date.isoformat(),
                end_date=request.end_date.isoformat(),
                frequency="d", adjustflag=adjust,
            )
            if result.error_code != "0":
                raise ProviderError(f"BaoStock查询失败：{result.error_msg}")
            bars = []
            while result.next():
                values = dict(zip(result.fields, result.get_row_data()))
                try:
                    from datetime import date
                    bars.append(DailyBar(
                        instrument_id=request.instrument.instrument_id,
                        trade_date=date.fromisoformat(values["date"]),
                        adjustment=request.adjustment,
                        open=float(values["open"]), high=float(values["high"]),
                        low=float(values["low"]), close=float(values["close"]),
                        volume=float(values["volume"]), provider=self.name,
                        provider_symbol=request.provider_symbol,
                    ))
                except (KeyError, TypeError, ValueError):
                    continue
        finally:
            bs.logout()
        if not bars:
            raise ProviderError("BaoStock日线返回为空或无法解析")
        return ProviderResult(provider=self.name, bars=bars)
