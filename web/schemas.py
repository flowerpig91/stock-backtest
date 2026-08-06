"""
Pydantic 模型

只给**写入类**接口定义严格的请求体（需要校验用户输入）；读取类接口直接返回
monitor/ 服务层已经组装好的 dict——那些结构本来就是为展示设计的，再套一层
响应模型只是把同一份字段抄第二遍，改字段时要改两处，得不偿失。
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class TradeIn(BaseModel):
    """记一笔买/卖（模式A）。会同时写 trade_logs + account_funds，不是两次独立请求。"""
    code: str
    action: Literal["buy", "sell"]
    shares: float = Field(gt=0)
    price: float = Field(gt=0)
    fee: float = Field(default=0.0, ge=0)
    date: str | None = None
    note: str = ""
    plan_execution_id: int | None = Field(default=None, gt=0)
    execution_type: Literal[
        "scheduled_dca", "enhanced_dca", "manual_buy",
        "rebalance", "sell", "unclassified",
    ] = "unclassified"
    source: Literal["manual", "broker_sync", "import", "system"] = "manual"
    source_reference: str | None = Field(default=None, max_length=128)


class TradePlanLinkIn(BaseModel):
    """只修改交易的计划归属和行为分类，不修改交易事实。"""
    plan_execution_id: int | None = Field(default=None, gt=0)
    execution_type: Literal[
        "scheduled_dca", "enhanced_dca", "manual_buy",
        "rebalance", "sell", "unclassified",
    ] = "unclassified"


class PositionSyncIn(BaseModel):
    """快速同步持仓（模式B）。写 position_sync_logs，作为持仓重算的新起点。"""
    shares: float = Field(ge=0)
    avg_cost: float = Field(ge=0)
    date: str | None = None
    note: str = ""


class CashIn(BaseModel):
    """入金/出金。amount 一律传正数，方向由 action 决定。"""
    action: Literal["deposit", "income", "transfer_in", "withdraw", "dividend"]
    amount: float = Field(gt=0)
    date: str | None = None
    note: str = ""


class AllocationIn(BaseModel):
    """权益内部目标配置。权重用 0~1 小数，所有 ETF 合计应为 1。"""
    code: str
    target_weight: float = Field(ge=0, le=1)
    category: str = ""
    max_weight: float | None = Field(default=None, ge=0, le=1)
    min_weight: float | None = Field(default=None, ge=0, le=1)


class CashAllocationIn(BaseModel):
    """现金目标仓位，使用 0~1 小数。"""
    target_weight: float = Field(ge=0, le=1)


class CashPlanIn(BaseModel):
    min_cash: float = Field(ge=0)
    monthly_invest_amount: float = Field(ge=0)
    emergency_months: float = Field(ge=0)
    monthly_invest_capacity: float | None = Field(default=None, ge=0)


class InvestmentCapacityIn(BaseModel):
    """用户确认的每月新增投资能力；计划压力由服务端统一计算。"""
    monthly_amount: float = Field(gt=0)
    source: Literal["salary", "side_income", "other"] | None = None


class InvestmentBudgetIn(BaseModel):
    """用户确认的投资账户月度入金计划（数据库表名保留兼容）。"""
    period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    planned_amount: float = Field(ge=0)
    status: Literal["active", "closed"] = "active"
    note: str = ""


class PlanIn(BaseModel):
    """定投计划。status 是用户手动的长期开关，与"今日建议暂停"这类临时文案无关。"""
    code: str
    frequency: Literal["weekly", "monthly"] = "weekly"
    normal_amount: float = Field(default=0.0, ge=0)
    boost_ratio: float = Field(default=1.5, ge=1)
    weekday: str | None = None
    status: Literal["active", "paused", "disabled"] = "active"
    start_date: str | None = None


class PlanStatusIn(BaseModel):
    status: Literal["active", "paused"]


class CheckinIn(BaseModel):
    """定投打卡（模式B 用户弥补纪律统计精度）。"""
    code: str
    date: str | None = None
    status: Literal["DONE", "SKIP", "UNKNOWN"] = "DONE"
    note: str = ""


class WatchlistIn(BaseModel):
    code: str
    name: str
    region: Literal["cn", "us"] = "cn"
    qdii: bool = False
    market: str = "A股"
    type: str = ""
    index_name: str = ""
    currency: str = "CNY"


class StrategyParamIn(BaseModel):
    strategy_name: str
    param_name: str
    param_value: float


class SignalAckIn(BaseModel):
    """标记信号已查看/已处理。handled=True 时同时置 viewed_at。"""
    handled: bool = False


class SystemConfigIn(BaseModel):
    """非敏感设置（telegram_chat_id / timezone / currency / 昵称）。
    真正的密钥（BOT_TOKEN、ACCESS_TOKEN）只走环境变量，不经过这个接口。"""
    key: str
    value: str
