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


class MarketDataBackfillIn(BaseModel):
    """管理员创建 ETF 日线历史回补任务的请求。"""
    symbol: str = Field(min_length=1, max_length=32,
                        description="境内上市 ETF 六位证券代码")
    market: Literal["CN"] = Field(default="CN", description="交易市场，固定为 CN")
    start_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$",
                            description="回补开始日期，格式 YYYY-MM-DD")
    end_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$",
                          description="回补结束日期，格式 YYYY-MM-DD")
    adjustment: Literal["none", "forward", "backward"] = Field(
        default="forward", description="复权方式：不复权/前复权/后复权")


class MarketDataJobOut(BaseModel):
    """市场数据同步任务的完整状态。"""
    id: int = Field(description="同步任务 ID")
    instrument_id: int = Field(description="ETF 内部唯一标识")
    data_type: str = Field(description="数据类型，如 daily_bar、unit_nav")
    adjustment: str | None = Field(default=None, description="复权方式")
    start_date: str | None = Field(default=None, description="请求开始日期")
    end_date: str | None = Field(default=None, description="请求结束日期")
    trigger_type: str = Field(description="触发来源，如定时、用户新增或管理员回补")
    priority: int = Field(description="任务优先级，数值越大越优先")
    status: str = Field(description="任务状态")
    idempotency_key: str = Field(description="防止重复创建的幂等键")
    requested_by_user_id: int | None = Field(default=None, description="发起用户 ID")
    attempt_count: int = Field(description="已尝试次数")
    next_retry_at: str | None = Field(default=None, description="下次允许重试时间")
    error_code: str | None = Field(default=None, description="最近一次失败代码")
    error_message: str | None = Field(default=None, description="最近一次失败详情")
    created_at: str = Field(description="任务创建时间")
    started_at: str | None = Field(default=None, description="最近一次开始时间")
    finished_at: str | None = Field(default=None, description="最近一次结束时间")


class MarketDataJobActionOut(BaseModel):
    """创建或重试同步任务的简要结果。"""
    job_id: int = Field(description="市场数据同步任务 ID")
    status: str = Field(description="任务当前状态")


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
