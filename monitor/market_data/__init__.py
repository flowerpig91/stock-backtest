"""市场数据读取边界。外部 Provider 采集能力后续放在 fetch gateway。"""

from monitor.market_data.query_service import MarketDataQueryService, market_data_query
from monitor.market_data.domain import Adjustment

__all__ = ["Adjustment", "MarketDataQueryService", "market_data_query"]
