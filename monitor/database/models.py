"""
数据模型（dataclasses）

只是把 SQLite 行映射成带类型的对象，方便读写与 IDE 补全，不引入 ORM。
每个 dataclass 对应一张表的一行；from_row() 从 sqlite3.Row / tuple 构造。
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
    is_qdii: int         # 1 需要溢价监控，0 不需要


@dataclass
class TradeLog:
    date: str
    code: str
    action: str          # buy / sell
    shares: float
    price: float
    fee: float
    amount: float        # 现金流出(买)/流入(卖)的绝对金额（含费用）
    note: str = ""
    id: int | None = None


@dataclass
class Position:
    code: str
    shares: float
    avg_cost: float
    target_weight: float = 0.0   # 目标权重（0~1），供 Phase 2 仓位控制使用
    updated_at: str = ""

    def market_value(self, price: float) -> float:
        return self.shares * price

    def profit_loss(self, price: float) -> float:
        return (price - self.avg_cost) * self.shares

    def profit_rate(self, price: float) -> float:
        return (price / self.avg_cost - 1) if self.avg_cost > 0 else 0.0


@dataclass
class AccountFund:
    date: str
    change_type: str     # deposit / withdraw / buy / sell / dividend
    amount: float        # 带符号：现金流入为正，流出为负
    balance: float       # 记账后的现金余额
    note: str = ""
    id: int | None = None


@dataclass
class PortfolioSnapshot:
    date: str
    total_asset: float
    stock_value: float
    cash: float
    position_ratio: float   # 股票仓位占比 0~1
    profit_loss: float      # 持仓浮动盈亏
    profit_rate: float      # 浮动收益率
    id: int | None = None


def to_dict(obj) -> dict:
    return asdict(obj)
