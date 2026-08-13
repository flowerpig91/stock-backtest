"""
数据模型（dataclasses）

把数据库行映射成带类型的对象，方便读写与 IDE 补全，不引入 ORM。
每个 dataclass 对应一张表的一行；from_row() 从映射行 / tuple 构造。

不是每张表都有 dataclass——策略参数/定投计划/关注列表这类简单键值配置直接用 dict
（部分查询函数直接返回 dict），只有资产/交易相关的核心实体才建 dataclass。
"""
from __future__ import annotations

from dataclasses import dataclass, asdict


@dataclass
class EtfInfo:
    code: str
    name: str
    market: str          # A股 / QDII / 美股 / 港股
    type: str            # 宽基 / 成长 / 红利 / 互联网 ...
    index_name: str
    currency: str        # CNY / USD ...
    is_qdii: int          # 1 需要溢价监控，0 不需要
    instrument_id: int | None = None


@dataclass
class TradeLog:
    date: str
    code: str
    action: str           # buy / sell
    shares: float
    price: float
    gross_amount: float   # 成交金额 = shares×price，不含手续费
    fee: float
    net_amount: float     # 实际现金变动绝对值：买=gross+fee，卖=gross-fee
    note: str = ""
    plan_execution_id: int | None = None
    execution_type: str = "unclassified"
    source: str = "manual"
    source_reference: str | None = None
    id: int | None = None
    # 兼容初始化用户迁移后通过 SELECT * 读取的所属用户列。
    # 默认值由数据库与服务层共同维护，避免改变现有调用方。
    user_id: int | None = None
    instrument_id: int | None = None


@dataclass
class PositionAdjustment:
    """持仓校准事实：设定指定日期的份额和平均成本基线。"""
    effective_date: str
    code: str
    shares: float
    avg_cost: float
    source: str = "manual_sync"
    source_reference: str | None = None
    note: str = ""
    created_at: str = ""
    id: int | None = None
    user_id: int | None = None
    instrument_id: int | None = None


@dataclass
class Position:
    """position 表：计算结果，只能由 recalculate_position() 写入。"""
    code: str
    shares: float
    avg_cost: float
    cost_method: str = "weighted"
    updated_at: str = ""
    position_source: str = "trade_replay"
    source_as_of: str | None = None
    source_reference: str | None = None
    user_id: int | None = None
    instrument_id: int | None = None
    market_value: float | None = None
    id: int | None = None

    def value_at(self, price: float) -> float:
        """按给定价格即时估值；与持久化的 market_value 投影字段区分。"""
        return self.shares * price

    def profit_loss(self, price: float) -> float:
        return (price - self.avg_cost) * self.shares

    def profit_rate(self, price: float) -> float:
        return (price / self.avg_cost - 1) if self.avg_cost > 0 else 0.0


@dataclass
class AccountFund:
    date: str
    change_type: str      # deposit / withdraw / buy / sell / dividend
    amount: float          # 带符号：现金流入为正，流出为负
    balance: float         # 记账后的现金余额
    source_type: str       # trade / deposit / withdraw / manual_adjust
    note: str = ""
    id: int | None = None
    user_id: int | None = None


@dataclass
class PortfolioSnapshot:
    date: str
    total_asset: float
    stock_value: float
    stock_cost: float       # 快照当天的持仓总成本，收益率历史可还原
    cash: float
    position_ratio: float    # 历史存储列：权益占总资产比例（total_ratio），0~1
    profit_loss: float       # 持仓浮动盈亏
    profit_rate: float       # 浮动收益率
    max_drawdown: float | None = None   # 相对历史峰值的回撤，<=0
    id: int | None = None
    user_id: int | None = None


def to_dict(obj) -> dict:
    return asdict(obj)
