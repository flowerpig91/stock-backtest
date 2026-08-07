"""Worker-only external market-data fetch gateway with configured failover."""
from __future__ import annotations

from dataclasses import replace

from monitor.market_data import repository
from monitor.market_data.domain import (
    DailyBarRequest, ProviderResult, QualityStatus, validate_daily_bar,
)
from monitor.market_data.providers.base import DailyBarProvider, ProviderError


class NoProviderAvailable(ProviderError):
    pass


class MarketDataFetchGateway:
    def __init__(self, providers: dict[str, DailyBarProvider],
                 routes: dict[str, list[str]]):
        self.providers = providers
        self.routes = routes

    @staticmethod
    def route_key(request: DailyBarRequest) -> str:
        market = request.instrument.market.lower()
        kind = "etf"  # 第一阶段只迁移现有 ETF；后续来自 instrument_type。
        return f"daily_bar.{market}_{kind}.{request.adjustment.value}"

    def fetch_daily_bars(self, request: DailyBarRequest) -> ProviderResult:
        route = self.routes.get(self.route_key(request), [])
        if not route:
            route = self.routes.get(f"daily_bar.{request.instrument.market.lower()}", [])
        failures: list[str] = []
        for provider_name in route:
            provider = self.providers.get(provider_name)
            if provider is None or not provider.supports(request):
                continue
            provider_symbol = (
                repository.get_provider_symbol(request.instrument.instrument_id,
                                               provider_name)
                or request.provider_symbol
            )
            provider_request = replace(request, provider_symbol=provider_symbol)
            try:
                result = provider.fetch_daily_bars(provider_request)
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{provider_name}: {exc}")
                continue
            accepted, warnings = [], list(result.warnings)
            for bar in result.bars:
                errors = validate_daily_bar(bar)
                if errors:
                    warnings.append(f"{bar.trade_date}: {'；'.join(errors)}")
                    continue
                accepted.append(replace(bar, quality_status=QualityStatus.VALID))
            if accepted:
                return ProviderResult(provider=provider_name, bars=accepted,
                                      warnings=warnings)
            failures.append(f"{provider_name}: 所有记录均未通过质量校验")
        raise NoProviderAvailable("；".join(failures) or "没有可用的日线Provider")


def create_default_fetch_gateway() -> MarketDataFetchGateway:
    from monitor import config
    from monitor.market_data.providers import (
        AkShareDailyBarProvider, BaoStockDailyBarProvider, YFinanceDailyBarProvider,
    )
    providers = [
        AkShareDailyBarProvider(), BaoStockDailyBarProvider(),
        YFinanceDailyBarProvider(),
    ]
    return MarketDataFetchGateway(
        {provider.name: provider for provider in providers},
        config.MARKET_DATA_ROUTES,
    )
