"""ETF Keep MySQL ORM schema."""
from __future__ import annotations

from sqlalchemy import Double, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from monitor.database.orm_base import Base


def s(length=64, **kwargs):
    default = kwargs.get("default")
    if default is not None and "server_default" not in kwargs:
        escaped = str(default).replace("'", "''")
        kwargs["server_default"] = text(f"'{escaped}'")
    return mapped_column(String(length), **kwargs)


class EtfInfoOrm(Base):
    __tablename__ = "etf_info"
    __table_args__ = (
        UniqueConstraint("instrument_id", name="uq_etf_info_instrument"),
    )
    code: Mapped[str] = s(32, primary_key=True)
    instrument_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str | None] = s(128, nullable=True)
    market: Mapped[str | None] = s(32, nullable=True)
    type: Mapped[str | None] = s(64, nullable=True)
    index_name: Mapped[str | None] = s(128, nullable=True)
    currency: Mapped[str | None] = s(16, nullable=True)
    is_qdii: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))


class BenchmarkCatalogOrm(Base):
    __tablename__ = "benchmark_catalog"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    benchmark_code: Mapped[str] = s(64, unique=True)
    name: Mapped[str] = s(128)
    name_en: Mapped[str | None] = s(128, nullable=True)
    market: Mapped[str | None] = s(32, nullable=True)
    region: Mapped[str | None] = s(32, nullable=True)
    asset_class: Mapped[str | None] = s(32, nullable=True)
    provider: Mapped[str | None] = s(128, nullable=True)
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class EtfCatalogOrm(Base):
    __tablename__ = "etf_catalog"
    __table_args__ = (
        UniqueConstraint("instrument_id", name="uq_etf_catalog_instrument"),
    )
    code: Mapped[str] = s(32, primary_key=True)
    instrument_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = s(128)
    benchmark_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    index_name: Mapped[str | None] = s(128, nullable=True)
    market: Mapped[str | None] = s(32, nullable=True)
    region: Mapped[str | None] = s(32, nullable=True)
    type: Mapped[str | None] = s(64, nullable=True)
    currency: Mapped[str | None] = s(16, nullable=True)
    is_qdii: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    enabled: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    search_keywords: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class InstrumentOrm(Base):
    """跨市场公共标的主数据；业务事实统一引用不可变 instrument_id。"""
    __tablename__ = "instrument"
    __table_args__ = (
        UniqueConstraint("market", "exchange", "symbol", name="uq_instrument_identity"),
        Index("idx_instrument_symbol", "symbol", "market"),
    )
    instrument_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    market: Mapped[str] = s(8)
    exchange: Mapped[str] = s(16)
    symbol: Mapped[str] = s(32)
    name: Mapped[str | None] = s(128, nullable=True)
    instrument_type: Mapped[str] = s(32, default="etf")
    currency: Mapped[str | None] = s(16, nullable=True)
    timezone: Mapped[str] = s(64)
    status: Mapped[str] = s(16, default="active")
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class InstrumentProviderSymbolOrm(Base):
    __tablename__ = "instrument_provider_symbol"
    __table_args__ = (
        UniqueConstraint("provider", "provider_symbol",
                         name="uq_provider_symbol"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(Integer)
    provider: Mapped[str] = s(32)
    provider_symbol: Mapped[str] = s(64)
    metadata_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class MarketDailyBarOrm(Base):
    __tablename__ = "market_daily_bar"
    __table_args__ = (
        UniqueConstraint("instrument_id", "trade_date", "adjustment",
                         name="uq_market_daily_bar"),
        Index("idx_market_daily_bar_date", "trade_date", "instrument_id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(Integer)
    trade_date: Mapped[str] = s(10)
    adjustment: Mapped[str] = s(16)
    open: Mapped[float] = mapped_column(Double)
    high: Mapped[float] = mapped_column(Double)
    low: Mapped[float] = mapped_column(Double)
    close: Mapped[float] = mapped_column(Double)
    volume: Mapped[float] = mapped_column(Double)
    provider: Mapped[str] = s(32)
    provider_symbol: Mapped[str] = s(64)
    provider_time: Mapped[str | None] = s(32, nullable=True)
    fetched_at: Mapped[str] = s(32)
    batch_id: Mapped[str] = s(64)
    quality_status: Mapped[str] = s(16, default="valid")
    quality_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_version: Mapped[str] = s(32, default="v1")
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class FundNavFactOrm(Base):
    __tablename__ = "fund_nav_fact"
    __table_args__ = (
        UniqueConstraint("instrument_id", "nav_date", name="uq_fund_nav_fact"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(Integer)
    nav_date: Mapped[str] = s(10)
    unit_nav: Mapped[float] = mapped_column(Double)
    provider: Mapped[str] = s(32)
    fetched_at: Mapped[str] = s(32)
    batch_id: Mapped[str] = s(64)
    quality_status: Mapped[str] = s(16, default="valid")
    quality_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class MarketValuationFactOrm(Base):
    __tablename__ = "market_valuation_fact"
    __table_args__ = (
        UniqueConstraint("instrument_id", "valuation_date", "provider",
                         name="uq_market_valuation_fact"),
        Index("idx_market_valuation_latest", "instrument_id", "valuation_date"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(Integer)
    valuation_date: Mapped[str] = s(10)
    provider: Mapped[str] = s(32)
    payload_json: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[str] = s(32)
    batch_id: Mapped[str] = s(64)
    quality_status: Mapped[str] = s(16, default="valid")
    quality_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class MarketDataSyncJobOrm(Base):
    __tablename__ = "market_data_sync_job"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_market_data_sync_job_key"),
        Index("idx_market_data_sync_job_status", "status", "priority", "created_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(Integer)
    data_type: Mapped[str] = s(32)
    adjustment: Mapped[str | None] = s(16, nullable=True)
    start_date: Mapped[str | None] = s(10, nullable=True)
    end_date: Mapped[str | None] = s(10, nullable=True)
    trigger_type: Mapped[str] = s(32)
    priority: Mapped[int] = mapped_column(Integer, default=50, server_default=text("50"))
    status: Mapped[str] = s(16, default="pending")
    idempotency_key: Mapped[str] = s(255)
    requested_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    next_retry_at: Mapped[str | None] = s(32, nullable=True)
    error_code: Mapped[str | None] = s(64, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = s(32)
    started_at: Mapped[str | None] = s(32, nullable=True)
    finished_at: Mapped[str | None] = s(32, nullable=True)


class MarketDataFetchBatchOrm(Base):
    __tablename__ = "market_data_fetch_batch"
    batch_id: Mapped[str] = s(64, primary_key=True)
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    instrument_id: Mapped[int] = mapped_column(Integer)
    data_type: Mapped[str] = s(32)
    provider: Mapped[str] = s(32)
    provider_symbol: Mapped[str] = s(64)
    requested_start: Mapped[str | None] = s(10, nullable=True)
    requested_end: Mapped[str | None] = s(10, nullable=True)
    status: Mapped[str] = s(16)
    received_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    accepted_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    rejected_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[str] = s(32)
    finished_at: Mapped[str | None] = s(32, nullable=True)


class MarketDataQualityIssueOrm(Base):
    __tablename__ = "market_data_quality_issue"
    __table_args__ = (Index("idx_market_quality_open", "status", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(Integer)
    data_type: Mapped[str] = s(32)
    event_date: Mapped[str | None] = s(10, nullable=True)
    provider: Mapped[str | None] = s(32, nullable=True)
    batch_id: Mapped[str | None] = s(64, nullable=True)
    issue_code: Mapped[str] = s(64)
    severity: Mapped[str] = s(16)
    detail: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = s(16, default="open")
    created_at: Mapped[str] = s(32)
    resolved_at: Mapped[str | None] = s(32, nullable=True)


class UserPortfolioOrm(Base):
    __tablename__ = "user_portfolios"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_user_portfolio_name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = s(128, default="我的长期组合")
    status: Mapped[str] = s(16, default="draft")
    is_default: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class PortfolioAllocationV2Orm(Base):
    __tablename__ = "portfolio_allocations"
    __table_args__ = (
        UniqueConstraint("portfolio_id", "target_type", "target_key",
                         name="uq_portfolio_allocation_target"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    portfolio_id: Mapped[int] = mapped_column(Integer)
    target_type: Mapped[str] = s(16)
    target_key: Mapped[str] = s(64)
    target_weight: Mapped[float] = mapped_column(Double)
    status: Mapped[str] = s(16, default="active")
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class EtfOpportunitySnapshotOrm(Base):
    __tablename__ = "etf_opportunity_snapshot"
    __table_args__ = (
        UniqueConstraint("code", "date", "rule_version",
                         name="uq_etf_opportunity_snapshot_version"),
        Index("idx_etf_opportunity_snapshot_date", "date", "code"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = s(32)
    date: Mapped[str] = s(10)
    pct_from_high: Mapped[float | None] = mapped_column(Double, nullable=True)
    position_52w_pct: Mapped[float | None] = mapped_column(Double, nullable=True)
    premium_pct: Mapped[float | None] = mapped_column(Double, nullable=True)
    opportunity_level: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    opportunity_label: Mapped[str | None] = s(64, nullable=True)
    market_action: Mapped[str] = s(64, default="observe")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason_codes: Mapped[str | None] = mapped_column(Text, nullable=True)
    rule_version: Mapped[str] = s(64)
    data_status: Mapped[str] = s(16, default="fresh")
    generated_at: Mapped[str] = s(32)


class UserDecisionSnapshotOrm(Base):
    __tablename__ = "user_decision_snapshot"
    __table_args__ = (
        UniqueConstraint("user_id", "opportunity_snapshot_id", "rule_version",
                         name="uq_user_decision_snapshot_version"),
        Index("idx_user_decision_snapshot_user_date", "user_id", "date"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer)
    opportunity_snapshot_id: Mapped[int] = mapped_column(Integer)
    code: Mapped[str] = s(32)
    date: Mapped[str] = s(10)
    final_action: Mapped[str] = s(64)
    action_label: Mapped[str | None] = s(128, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_trigger: Mapped[str | None] = mapped_column(Text, nullable=True)
    rule_version: Mapped[str] = s(64)
    data_status: Mapped[str] = s(16, default="fresh")
    generated_at: Mapped[str] = s(32)


class DashboardSnapshotOrm(Base):
    __tablename__ = "dashboard_snapshot"
    __table_args__ = (
        UniqueConstraint("user_id", "snapshot_date", "rule_version",
                         name="uq_dashboard_snapshot_version"),
        Index("idx_dashboard_snapshot_user_date", "user_id", "snapshot_date"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer)
    snapshot_date: Mapped[str] = s(10)
    rule_version: Mapped[str] = s(64)
    data_status: Mapped[str] = s(16, default="fresh")
    generated_at: Mapped[str] = s(32)
    payload: Mapped[str] = mapped_column(Text)


class TradeLogOrm(Base):
    __tablename__ = "trade_logs"
    __table_args__ = (
        Index("idx_trade_code_date", "code", "date"),
        Index("idx_trade_user_instrument_date", "user_id", "instrument_id", "date"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer)
    instrument_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    date: Mapped[str] = s(10)
    code: Mapped[str] = s(32)
    action: Mapped[str] = s(16)
    shares: Mapped[float] = mapped_column(Double)
    price: Mapped[float] = mapped_column(Double)
    gross_amount: Mapped[float] = mapped_column(Double)
    fee: Mapped[float] = mapped_column(Double, default=0, server_default=text("0"))
    net_amount: Mapped[float] = mapped_column(Double)
    note: Mapped[str] = mapped_column(Text, default="")
    plan_execution_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    execution_type: Mapped[str] = s(32, default="unclassified")
    source: Mapped[str] = s(32, default="manual")
    source_reference: Mapped[str | None] = s(128, nullable=True)


class PositionSyncLogOrm(Base):
    __tablename__ = "position_sync_logs"
    __table_args__ = (
        Index("idx_sync_code_date", "code", "date"),
        Index("idx_sync_user_instrument_date", "user_id", "instrument_id", "date"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer)
    instrument_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    date: Mapped[str] = s(10)
    code: Mapped[str] = s(32)
    shares: Mapped[float] = mapped_column(Double)
    avg_cost: Mapped[float] = mapped_column(Double)
    source: Mapped[str] = s(32, default="manual_sync")
    note: Mapped[str] = mapped_column(Text, default="")


class PortfolioOrm(Base):
    __tablename__ = "portfolio"
    __table_args__ = (
        UniqueConstraint("user_id", "instrument_id",
                         name="uq_portfolio_user_instrument"),
    )
    code: Mapped[str] = s(32, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shares: Mapped[float] = mapped_column(Double, default=0, server_default=text("0"))
    avg_cost: Mapped[float] = mapped_column(Double, default=0, server_default=text("0"))
    cost_method: Mapped[str] = s(32, default="weighted")
    updated_at: Mapped[str | None] = s(32, nullable=True)
    position_source: Mapped[str] = s(32, default="trade_replay")
    source_as_of: Mapped[str | None] = s(32, nullable=True)
    source_reference: Mapped[str | None] = s(128, nullable=True)


class AccountFundOrm(Base):
    __tablename__ = "account_funds"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer)
    date: Mapped[str] = s(10)
    change_type: Mapped[str] = s(32)
    amount: Mapped[float] = mapped_column(Double)
    balance: Mapped[float] = mapped_column(Double)
    source_type: Mapped[str] = s(32)
    note: Mapped[str] = mapped_column(Text, default="")


class PortfolioSnapshotOrm(Base):
    __tablename__ = "portfolio_snapshots"
    __table_args__ = (
        UniqueConstraint("user_id", "date", name="uq_snapshot_user_date"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer)
    date: Mapped[str] = s(10)
    total_asset: Mapped[float | None] = mapped_column(Double, nullable=True)
    stock_value: Mapped[float | None] = mapped_column(Double, nullable=True)
    stock_cost: Mapped[float | None] = mapped_column(Double, nullable=True)
    cash: Mapped[float | None] = mapped_column(Double, nullable=True)
    position_ratio: Mapped[float | None] = mapped_column(Double, nullable=True)
    profit_loss: Mapped[float | None] = mapped_column(Double, nullable=True)
    profit_rate: Mapped[float | None] = mapped_column(Double, nullable=True)
    max_drawdown: Mapped[float | None] = mapped_column(Double, nullable=True)


class AssetAllocationOrm(Base):
    __tablename__ = "asset_allocation"
    code: Mapped[str] = s(32, primary_key=True)
    category: Mapped[str | None] = s(64, nullable=True)
    target_weight: Mapped[float] = mapped_column(Double)
    max_weight: Mapped[float | None] = mapped_column(Double, nullable=True)
    min_weight: Mapped[float | None] = mapped_column(Double, nullable=True)


class CashPlanOrm(Base):
    __tablename__ = "cash_plan"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    min_cash: Mapped[float | None] = mapped_column(Double, nullable=True)
    monthly_invest_amount: Mapped[float | None] = mapped_column(Double, nullable=True)
    emergency_months: Mapped[float | None] = mapped_column(Double, nullable=True)
    monthly_invest_capacity: Mapped[float | None] = mapped_column(Double, nullable=True)
    investment_capacity_source: Mapped[str | None] = s(32, nullable=True)
    capacity_created_at: Mapped[str | None] = s(32, nullable=True)
    capacity_updated_at: Mapped[str | None] = s(32, nullable=True)


class StrategyConfigOrm(Base):
    __tablename__ = "strategy_config"
    __table_args__ = (UniqueConstraint("strategy_name", "param_name", name="uq_strategy_param"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    strategy_name: Mapped[str] = s(64)
    param_name: Mapped[str] = s(64)
    param_value: Mapped[float] = mapped_column(Double)


class InvestmentPlanOrm(Base):
    __tablename__ = "investment_plan"
    __table_args__ = (
        UniqueConstraint("user_id", "instrument_id",
                         name="uq_plan_user_instrument"),
    )
    code: Mapped[str] = s(32, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    frequency: Mapped[str] = s(16, default="weekly")
    normal_amount: Mapped[float] = mapped_column(Double, default=0, server_default=text("0"))
    boost_ratio: Mapped[float] = mapped_column(Double, default=1.5, server_default=text("1.5"))
    weekday: Mapped[str | None] = s(16, nullable=True)
    status: Mapped[str] = s(16, default="active")
    start_date: Mapped[str | None] = s(10, nullable=True)


class InvestmentBudgetOrm(Base):
    __tablename__ = "investment_budget"
    __table_args__ = (
        UniqueConstraint("user_id", "period", name="uq_budget_user_period"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer)
    period: Mapped[str] = s(7)
    planned_amount: Mapped[float] = mapped_column(Double, default=0, server_default=text("0"))
    actual_amount: Mapped[float] = mapped_column(Double, default=0, server_default=text("0"))
    status: Mapped[str] = s(16, default="active")
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class PlanExecutionOrm(Base):
    __tablename__ = "plan_execution"
    __table_args__ = (
        UniqueConstraint("user_id", "instrument_id", "scheduled_date",
                         name="uq_execution_user_instrument_date"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer)
    instrument_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    code: Mapped[str] = s(32)
    scheduled_date: Mapped[str] = s(10)
    window_end: Mapped[str] = s(10)
    planned_amount: Mapped[float] = mapped_column(Double, default=0, server_default=text("0"))
    suggested_amount: Mapped[float] = mapped_column(Double, default=0, server_default=text("0"))
    action: Mapped[str] = s(32, default="base")
    status: Mapped[str] = s(16, default="pending")
    lifecycle_status: Mapped[str] = s(16, default="active")
    actual_amount: Mapped[float] = mapped_column(Double, default=0, server_default=text("0"))
    available_cash_snapshot: Mapped[float | None] = mapped_column(Double, nullable=True)
    min_cash_snapshot: Mapped[float | None] = mapped_column(Double, nullable=True)
    coverage_month_snapshot: Mapped[float | None] = mapped_column(Double, nullable=True)
    capacity_status: Mapped[str | None] = s(32, nullable=True)
    funding_budget_amount: Mapped[float | None] = mapped_column(Double, nullable=True)
    rule_suggested_amount: Mapped[float | None] = mapped_column(Double, nullable=True)
    advice_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    advice_generated_at: Mapped[str | None] = s(32, nullable=True)
    budget_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    execution_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class DcaCheckinOrm(Base):
    __tablename__ = "dca_checkin"
    __table_args__ = (Index("idx_checkin_code_date", "code", "date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer)
    date: Mapped[str] = s(10)
    code: Mapped[str] = s(32)
    status: Mapped[str] = s(16, default="UNKNOWN")
    note: Mapped[str] = mapped_column(Text, default="")


class EtfPriceHistoryOrm(Base):
    __tablename__ = "etf_price_history"
    __table_args__ = (Index("idx_price_code_date", "code", "date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str] = s(32)
    date: Mapped[str] = s(10)
    code: Mapped[str] = s(32)
    price: Mapped[float | None] = mapped_column(Double, nullable=True)
    pct_from_high: Mapped[float | None] = mapped_column(Double, nullable=True)


class RangeMetricOrm(Base):
    __tablename__ = "range_metrics"
    __table_args__ = (UniqueConstraint("date", "code", "range_type", name="uq_range_metric"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[str] = s(10)
    code: Mapped[str] = s(32)
    range_type: Mapped[str] = s(16)
    high: Mapped[float | None] = mapped_column(Double, nullable=True)
    high_date: Mapped[str | None] = s(10, nullable=True)
    low: Mapped[float | None] = mapped_column(Double, nullable=True)
    low_date: Mapped[str | None] = s(10, nullable=True)
    current: Mapped[float | None] = mapped_column(Double, nullable=True)
    pct_from_high: Mapped[float | None] = mapped_column(Double, nullable=True)
    pct_above_low: Mapped[float | None] = mapped_column(Double, nullable=True)
    position_pct: Mapped[float | None] = mapped_column(Double, nullable=True)


class PremiumHistoryOrm(Base):
    __tablename__ = "premium_history"
    __table_args__ = (
        UniqueConstraint("code", "date", name="uq_premium_code_date"),
        Index("idx_premium_code_date", "code", "date"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[str] = s(10)
    code: Mapped[str] = s(32)
    market_price: Mapped[float | None] = mapped_column(Double, nullable=True)
    iopv: Mapped[float | None] = mapped_column(Double, nullable=True)
    unit_nav: Mapped[float | None] = mapped_column(Double, nullable=True)
    premium_pct: Mapped[float | None] = mapped_column(Double, nullable=True)
    level: Mapped[str | None] = s(32, nullable=True)
    source: Mapped[str | None] = s(64, nullable=True)
    data_status: Mapped[str] = s(32, default="ok")
    avg_180: Mapped[float | None] = mapped_column(Double, nullable=True)
    median_180: Mapped[float | None] = mapped_column(Double, nullable=True)
    p75_180: Mapped[float | None] = mapped_column(Double, nullable=True)
    p90_180: Mapped[float | None] = mapped_column(Double, nullable=True)
    percentile_180: Mapped[float | None] = mapped_column(Double, nullable=True)
    created_at: Mapped[str | None] = s(32, nullable=True)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class QdiiPremiumThresholdOrm(Base):
    __tablename__ = "qdii_premium_thresholds"
    code: Mapped[str] = s(32, primary_key=True)
    warning: Mapped[float] = mapped_column(Double)
    high: Mapped[float] = mapped_column(Double)
    extreme: Mapped[float] = mapped_column(Double)


class OvernightReferenceOrm(Base):
    __tablename__ = "overnight_reference"
    __table_args__ = (UniqueConstraint("date", "benchmark", name="uq_overnight"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[str] = s(10)
    benchmark: Mapped[str] = s(32)
    change_pct: Mapped[float | None] = mapped_column(Double, nullable=True)


class UserWatchlistOrm(Base):
    """用户与公共 ETF 标的的关注关系；不承载计划或持仓语义。"""
    __tablename__ = "user_watchlist"
    __table_args__ = (
        UniqueConstraint("user_id", "instrument_id",
                         name="uq_user_watchlist_user_instrument"),
        Index("idx_user_watchlist_user_status", "user_id", "status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    instrument_id: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = s(16, default="active")
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str] = s(32)


class MarketStateDailyOrm(Base):
    __tablename__ = "market_state_daily"
    date: Mapped[str] = s(10, primary_key=True)
    market_state: Mapped[str] = s(32)
    note: Mapped[str] = mapped_column(Text, default="")


class DailyPositionReportOrm(Base):
    __tablename__ = "daily_position_report"
    __table_args__ = (UniqueConstraint("date", "code", name="uq_daily_report"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[str] = s(10)
    code: Mapped[str] = s(32)
    name: Mapped[str | None] = s(128, nullable=True)
    current_price: Mapped[float | None] = mapped_column(Double, nullable=True)
    price_status: Mapped[str] = s(32)
    range_position_pct: Mapped[float | None] = mapped_column(Double, nullable=True)
    position_zone: Mapped[str | None] = s(32, nullable=True)
    attention_level: Mapped[str | None] = s(32, nullable=True)
    valuation_status: Mapped[str | None] = s(32, nullable=True)
    valuation_source: Mapped[str | None] = s(64, nullable=True)
    valuation_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    rule_name: Mapped[str | None] = s(128, nullable=True)
    signal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    strategy_version: Mapped[str | None] = s(32, nullable=True)


class SignalHistoryOrm(Base):
    __tablename__ = "signal_history"
    __table_args__ = (Index("idx_signal_code_ts", "code", "ts"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str] = s(32)
    code: Mapped[str] = s(32)
    signal_type: Mapped[str] = s(32)
    level: Mapped[str | None] = s(32, nullable=True)
    signal_value: Mapped[float | None] = mapped_column(Double, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    viewed_at: Mapped[str | None] = s(32, nullable=True)
    handled_at: Mapped[str | None] = s(32, nullable=True)
    strategy_version: Mapped[str | None] = s(32, nullable=True)


class NotificationLogOrm(Base):
    __tablename__ = "notification_log"
    __table_args__ = (UniqueConstraint("code", "signal_type", name="uq_notification"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = s(32)
    signal_type: Mapped[str] = s(32)
    last_send_time: Mapped[str] = s(32)


class NotificationMessageOrm(Base):
    """用户消息事实；内容在生成时固化，模板升级不改写历史。"""
    __tablename__ = "notification_message"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_notification_message_key"),
        Index("idx_notification_user_created", "user_id", "created_at"),
        Index("idx_notification_user_read", "user_id", "read_at"),
        Index("idx_notification_user_category", "user_id", "category"),
        Index("idx_notification_group", "user_id", "group_key"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    category: Mapped[str] = s(32)
    scene: Mapped[str] = s(64)
    message_type: Mapped[str] = s(64)
    severity: Mapped[str] = s(16, default="info")
    template_code: Mapped[str | None] = s(64, nullable=True)
    template_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = s(255)
    summary: Mapped[str | None] = s(500, nullable=True)
    content: Mapped[str] = mapped_column(Text)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    instrument_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_type: Mapped[str | None] = s(64, nullable=True)
    source_id: Mapped[str | None] = s(128, nullable=True)
    source_event_id: Mapped[str | None] = s(128, nullable=True)
    idempotency_key: Mapped[str] = s(255)
    group_key: Mapped[str | None] = s(255, nullable=True)
    occurred_at: Mapped[str] = s(32)
    read_at: Mapped[str | None] = s(32, nullable=True)
    archived_at: Mapped[str | None] = s(32, nullable=True)
    expires_at: Mapped[str | None] = s(32, nullable=True)
    created_at: Mapped[str] = s(32)


class NotificationDeliveryOrm(Base):
    __tablename__ = "notification_delivery"
    __table_args__ = (
        UniqueConstraint("notification_id", "channel", "target_key",
                         name="uq_notification_delivery_target"),
        Index("idx_notification_delivery_pending", "channel", "status", "next_retry_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    notification_id: Mapped[int] = mapped_column(Integer, nullable=False)
    channel: Mapped[str] = s(16)
    target_key: Mapped[str] = s(255)
    user_device_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = s(16, default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    next_retry_at: Mapped[str | None] = s(32, nullable=True)
    provider_message_id: Mapped[str | None] = s(255, nullable=True)
    error_code: Mapped[str | None] = s(64, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    queued_at: Mapped[str] = s(32)
    sent_at: Mapped[str | None] = s(32, nullable=True)
    delivered_at: Mapped[str | None] = s(32, nullable=True)
    opened_at: Mapped[str | None] = s(32, nullable=True)
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class NotificationTemplateOrm(Base):
    __tablename__ = "notification_template"
    __table_args__ = (
        UniqueConstraint("template_code", "version",
                         name="uq_notification_template_version"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    template_code: Mapped[str] = s(64)
    version: Mapped[int] = mapped_column(Integer)
    scene: Mapped[str] = s(64)
    message_type: Mapped[str] = s(64)
    title_template: Mapped[str] = s(500)
    summary_template: Mapped[str | None] = s(1000, nullable=True)
    content_template: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = s(16, default="active")
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class SystemConfigOrm(Base):
    __tablename__ = "system_config"
    key: Mapped[str] = s(128, primary_key=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)


class UserOrm(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("username", name="uq_users_username"),
        UniqueConstraint("email", name="uq_users_email"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = s(64)
    email: Mapped[str | None] = s(254, nullable=True)
    password_hash: Mapped[str] = s(255)
    privacy_policy_version: Mapped[str | None] = s(32, nullable=True)
    privacy_accepted_at: Mapped[str | None] = s(32, nullable=True)
    display_name: Mapped[str] = s(128, default="")
    role: Mapped[str] = s(32, default="user")
    status: Mapped[str] = s(16, default="active")
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str | None] = s(32, nullable=True)


class UserSessionOrm(Base):
    __tablename__ = "user_sessions"
    __table_args__ = (Index("idx_user_sessions_user", "user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer)
    refresh_token_hash: Mapped[str] = s(64, unique=True)
    device_id: Mapped[str | None] = s(128, nullable=True)
    expires_at: Mapped[str] = s(32)
    revoked_at: Mapped[str | None] = s(32, nullable=True)
    created_at: Mapped[str] = s(32)


class UserDeviceOrm(Base):
    __tablename__ = "user_devices"
    __table_args__ = (
        UniqueConstraint("user_id", "device_id", name="uq_user_device"),
        Index("idx_user_devices_user", "user_id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer)
    device_id: Mapped[str] = s(128)
    platform: Mapped[str] = s(20, default="ios")
    device_token: Mapped[str] = s(255)
    environment: Mapped[str] = s(20, default="sandbox")
    enabled: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    created_at: Mapped[str] = s(32)
    updated_at: Mapped[str] = s(32)


class NotificationPreferenceOrm(Base):
    __tablename__ = "notification_preferences"
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    telegram_enabled: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    apns_enabled: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    morning_enabled: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    afternoon_enabled: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    market_alert_enabled: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    plan_reminder_enabled: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    system_enabled: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    timezone: Mapped[str] = s(64, default="Asia/Shanghai")
    updated_at: Mapped[str] = s(32)


ORM_MODELS = [
    EtfInfoOrm, BenchmarkCatalogOrm, EtfCatalogOrm,
    InstrumentOrm, InstrumentProviderSymbolOrm, MarketDailyBarOrm, FundNavFactOrm,
    MarketValuationFactOrm,
    MarketDataSyncJobOrm, MarketDataFetchBatchOrm, MarketDataQualityIssueOrm,
    UserPortfolioOrm,
    PortfolioAllocationV2Orm, EtfOpportunitySnapshotOrm, UserDecisionSnapshotOrm,
    DashboardSnapshotOrm, TradeLogOrm, PositionSyncLogOrm, PortfolioOrm, AccountFundOrm,
    PortfolioSnapshotOrm, AssetAllocationOrm, CashPlanOrm, StrategyConfigOrm,
    InvestmentPlanOrm, InvestmentBudgetOrm, PlanExecutionOrm, DcaCheckinOrm,
    EtfPriceHistoryOrm, RangeMetricOrm, PremiumHistoryOrm,
    QdiiPremiumThresholdOrm, OvernightReferenceOrm, UserWatchlistOrm,
    MarketStateDailyOrm, DailyPositionReportOrm, SignalHistoryOrm,
    NotificationLogOrm, NotificationMessageOrm, NotificationDeliveryOrm,
    NotificationTemplateOrm, SystemConfigOrm, UserOrm, UserSessionOrm,
    UserDeviceOrm, NotificationPreferenceOrm,
]

MODEL_BY_TABLE = {model.__tablename__: model for model in ORM_MODELS}

# MySQL schema comments.  Keeping them beside the ORM metadata ensures fresh
# databases and the comment synchronization tool share exactly one definition.
TABLE_COMMENTS = {
    "etf_info": "ETF基础信息",
    "benchmark_catalog": "公共指数基准目录",
    "etf_catalog": "公共ETF产品目录",
    "instrument": "跨市场公共标的主数据",
    "instrument_provider_symbol": "标的供应商代码映射",
    "market_daily_bar": "标准化市场日线事实",
    "fund_nav_fact": "标准化基金单位净值事实",
    "market_valuation_fact": "公共标的估值事实",
    "market_data_sync_job": "市场数据同步任务",
    "market_data_fetch_batch": "外部行情采集批次审计",
    "market_data_quality_issue": "市场数据质量问题",
    "user_portfolios": "用户目标投资组合",
    "portfolio_allocations": "用户组合目标配置",
    "etf_opportunity_snapshot": "ETF公共市场机会判断快照",
    "user_decision_snapshot": "用户级投资动作判断快照",
    "dashboard_snapshot": "用户首页聚合快照",
    "trade_logs": "真实交易流水",
    "position_sync_logs": "外部持仓同步记录",
    "portfolio": "当前持仓计算缓存",
    "account_funds": "投资账户现金流水",
    "portfolio_snapshots": "投资组合资产快照",
    "asset_allocation": "ETF目标资产配置",
    "cash_plan": "现金安全规划",
    "strategy_config": "策略参数配置",
    "investment_plan": "长期定投计划",
    "investment_budget": "投资账户月度入金计划",
    "plan_execution": "定投计划执行实例与建议快照",
    "dca_checkin": "旧版定投打卡兼容记录",
    "etf_price_history": "ETF历史价格记录",
    "range_metrics": "ETF多周期价格区间指标",
    "premium_history": "QDII场内溢价与单位净值历史",
    "qdii_premium_thresholds": "QDII ETF个性化溢价阈值",
    "overnight_reference": "隔夜外盘基准参考",
    "user_watchlist": "用户与ETF标的关注关系",
    "market_state_daily": "每日整体市场状态",
    "daily_position_report": "ETF每日市场位置报告",
    "signal_history": "资产级市场信号历史",
    "notification_log": "通知发送降噪记录",
    "notification_message": "用户消息中心事实",
    "notification_delivery": "消息多渠道投递状态",
    "notification_template": "版本化消息文案模板",
    "system_config": "非敏感系统键值配置",
    "users": "ETF Keep登录用户",
    "user_sessions": "用户刷新会话",
    "user_devices": "用户移动端推送设备",
    "notification_preferences": "用户通知偏好",
}

COMMON_COLUMN_COMMENTS = {
    "id": "自增主键",
    "instrument_id": "内部不可变标的ID",
    "exchange": "交易所代码",
    "symbol": "市场内证券代码",
    "instrument_type": "标的类型",
    "provider_symbol": "供应商使用的标的代码",
    "metadata_json": "供应商代码映射附加信息JSON",
    "trade_date": "交易日期，格式YYYY-MM-DD",
    "adjustment": "复权口径：none、forward或backward",
    "open": "开盘价",
    "close": "收盘价",
    "volume": "成交量",
    "provider_time": "供应商返回的数据时间",
    "fetched_at": "系统采集时间",
    "batch_id": "采集批次ID",
    "quality_status": "质量状态",
    "quality_message": "质量校验说明",
    "data_version": "标准化数据版本",
    "nav_date": "基金净值日期",
    "valuation_date": "估值业务日期",
    "payload_json": "标准化估值结果JSON",
    "data_type": "市场数据类型",
    "trigger_type": "任务触发来源",
    "priority": "任务优先级",
    "idempotency_key": "任务幂等键",
    "requested_by_user_id": "发起任务的用户ID，仅审计使用",
    "attempt_count": "任务执行尝试次数",
    "next_retry_at": "下次允许重试时间",
    "error_code": "错误分类代码",
    "error_message": "错误详情",
    "started_at": "开始执行时间",
    "finished_at": "完成时间",
    "job_id": "关联同步任务ID",
    "requested_start": "请求区间开始日期",
    "requested_end": "请求区间结束日期",
    "end_date": "业务区间结束日期",
    "received_count": "供应商返回记录数",
    "accepted_count": "质量校验通过记录数",
    "rejected_count": "质量校验拒绝记录数",
    "event_date": "质量问题对应业务日期",
    "issue_code": "质量问题代码",
    "severity": "问题严重程度",
    "detail": "问题详情",
    "resolved_at": "问题解决时间",
    "date": "业务日期，格式YYYY-MM-DD",
    "ts": "记录时间",
    "code": "ETF代码",
    "name": "ETF名称",
    "market": "所属市场",
    "type": "ETF类型",
    "index_name": "跟踪指数名称",
    "currency": "计价币种",
    "is_qdii": "是否QDII ETF：1是，0否",
    "benchmark_code": "标准指数基准代码",
    "name_en": "英文名称",
    "region": "所属区域",
    "asset_class": "资产类别",
    "provider": "指数提供方",
    "benchmark_id": "关联的指数基准ID",
    "search_keywords": "搜索关键词",
    "is_default": "是否默认组合：1是，0否",
    "portfolio_id": "所属用户组合ID",
    "target_type": "目标类型：etf、benchmark或cash",
    "target_key": "目标业务标识",
    "snapshot_date": "快照代表的业务日期",
    "opportunity_snapshot_id": "引用的公共ETF机会快照ID",
    "opportunity_level": "公共市场机会观察强度：0到3",
    "opportunity_label": "公共机会状态展示名称",
    "position_52w_pct": "当前价在52周高低区间的位置百分数",
    "market_action": "不含用户私有约束的公共市场动作",
    "final_action": "结合用户事实后的最终动作",
    "action_label": "最终动作展示名称",
    "next_trigger": "下一观察或执行条件",
    "reason_codes": "结构化原因代码JSON",
    "rule_version": "生成判断使用的规则版本",
    "generated_at": "记录实际生成时间",
    "payload": "聚合响应JSON快照",
    "action": "业务动作或建议动作",
    "shares": "成交或持仓份额",
    "price": "成交或市场价格",
    "gross_amount": "成交金额，不含手续费",
    "fee": "交易手续费",
    "net_amount": "交易产生的实际现金变动绝对额",
    "note": "备注",
    "plan_execution_id": "关联的计划执行实例ID",
    "execution_type": "交易来源分类",
    "avg_cost": "持仓平均成本",
    "source": "数据来源",
    "source_reference": "外部记录或导入批次引用",
    "position_source": "持仓计算来源",
    "source_as_of": "持仓来源基准时间",
    "cost_method": "持仓成本计算方法",
    "updated_at": "最后更新时间",
    "created_at": "创建时间",
    "change_type": "现金变动类型",
    "amount": "发生金额",
    "balance": "变动后的现金余额",
    "source_type": "现金流水来源类型",
    "total_asset": "总资产金额",
    "stock_value": "ETF持仓市值",
    "stock_cost": "ETF持仓成本",
    "cash": "投资账户现金",
    "position_ratio": "权益资产占总资产比例",
    "profit_loss": "持仓浮动盈亏",
    "profit_rate": "持仓浮动收益率",
    "max_drawdown": "相对历史资产峰值的最大回撤",
    "category": "资产大类",
    "target_weight": "权益内部目标配置比例",
    "max_weight": "允许的最大配置比例",
    "min_weight": "允许的最小配置比例",
    "min_cash": "最低现金安全垫",
    "monthly_invest_amount": "旧版月度投入参数，仅兼容保留",
    "emergency_months": "现金安全评估周期月数",
    "monthly_invest_capacity": "用户确认的月度持续投资能力",
    "investment_capacity_source": "每月持续投资资金来源",
    "capacity_created_at": "投资能力首次设置时间",
    "capacity_updated_at": "投资能力最后更新时间",
    "strategy_name": "策略名称",
    "param_name": "策略参数名称",
    "param_value": "策略参数值",
    "frequency": "计划频率：weekly或monthly",
    "normal_amount": "单次基础定投金额",
    "boost_ratio": "增强定投倍率",
    "weekday": "每周执行日或每月执行日配置",
    "status": "当前状态",
    "start_date": "计划创建或生效日期",
    "period": "预算月份，格式YYYY-MM",
    "planned_amount": "基础计划金额",
    "actual_amount": "关联计划交易的实际执行金额",
    "scheduled_date": "计划执行日期",
    "window_end": "允许关联交易的执行窗口结束日期",
    "suggested_amount": "资金限制后的最终建议金额",
    "lifecycle_status": "执行实例生命周期状态",
    "available_cash_snapshot": "生成建议时的可投资现金快照",
    "min_cash_snapshot": "生成建议时的现金安全垫快照",
    "coverage_month_snapshot": "生成建议时的静态现金覆盖月数",
    "capacity_status": "生成建议时的资金能力状态",
    "funding_budget_amount": "统一分配给本实例的资金预算",
    "rule_suggested_amount": "市场与仓位规则计算的建议金额",
    "advice_reason": "建议金额及动作的文字原因",
    "advice_generated_at": "建议生成时间",
    "budget_id": "关联的月度入金计划ID",
    "execution_note": "计划执行备注",
    "pct_from_high": "当前价距离周期高点的百分比",
    "range_type": "周期类型，如60d、120d、250d、52w",
    "high": "周期最高价格",
    "high_date": "周期最高价日期",
    "low": "周期最低价格",
    "low_date": "周期最低价日期",
    "current": "计算指标时的当前价格",
    "pct_above_low": "当前价距离周期低点的涨幅",
    "position_pct": "当前价在周期高低区间的位置比例",
    "market_price": "ETF场内交易价格",
    "iopv": "盘中参考基金净值IOPV",
    "unit_nav": "基金单位净值",
    "premium_pct": "场内价格相对净值的溢价率",
    "level": "风险或机会等级",
    "data_status": "数据完整性状态",
    "avg_180": "近180日溢价平均值",
    "median_180": "近180日溢价中位数",
    "p75_180": "近180日溢价P75",
    "p90_180": "近180日溢价P90",
    "percentile_180": "当前溢价在近180日的历史分位",
    "warning": "关注状态绝对溢价上限",
    "extreme": "极端风险绝对溢价阈值",
    "benchmark": "隔夜参考指数代码",
    "change_pct": "涨跌幅百分比",
    "region": "标的所属区域",
    "qdii": "是否需要QDII溢价监控：1是，0否",
    "market_state": "整体市场状态",
    "current_price": "报告生成时的当前价格",
    "price_status": "价格数据状态",
    "range_position_pct": "价格在观察区间内的位置比例",
    "position_zone": "价格位置区域",
    "attention_level": "市场关注等级",
    "valuation_status": "估值或配置状态",
    "valuation_source": "估值判断数据来源",
    "valuation_note": "估值判断说明",
    "rule_name": "匹配的策略规则名称",
    "signal_reason": "信号生成原因",
    "strategy_version": "生成记录时使用的策略版本",
    "signal_type": "信号类型",
    "signal_value": "信号触发数值",
    "reason": "信号原因",
    "viewed_at": "用户查看时间，仅表示已读",
    "handled_at": "旧版处理时间，仅兼容保留",
    "last_send_time": "最近一次通知发送时间",
    "key": "配置键",
    "value": "配置值",
    "username": "登录账号，系统内唯一",
    "email": "登录邮箱，标准化后系统内唯一",
    "password_hash": "不可逆密码摘要",
    "privacy_policy_version": "用户同意的隐私政策版本",
    "privacy_accepted_at": "用户同意隐私政策时间",
    "display_name": "用户显示名称",
    "role": "用户角色：admin或user",
    "user_id": "所属用户ID",
    "refresh_token_hash": "刷新令牌SHA-256摘要",
    "device_id": "客户端安装实例标识",
    "expires_at": "会话过期时间",
    "revoked_at": "会话撤销时间",
    "platform": "客户端平台",
    "device_token": "APNs设备令牌",
    "environment": "推送环境：sandbox或production",
    "enabled": "是否启用：1是，0否",
    "telegram_enabled": "是否启用Telegram通知",
    "apns_enabled": "是否启用APNs通知",
    "morning_enabled": "是否接收上午广播",
    "afternoon_enabled": "是否接收下午广播",
    "timezone": "用户时区",
    "category": "消息分类：market_alert、plan_reminder或system",
    "scene": "消息业务场景",
    "message_type": "具体消息类型",
    "severity": "消息级别：info、warning或critical",
    "template_code": "消息模板编码",
    "template_version": "生成消息时使用的模板版本",
    "title": "消息标题",
    "summary": "消息列表摘要",
    "content": "生成时固化的完整消息内容",
    "payload_json": "消息结构化详情JSON",
    "source_type": "来源事件类型",
    "source_id": "来源业务记录ID",
    "source_event_id": "来源事件ID",
    "idempotency_key": "消息生成幂等键",
    "group_key": "同批次或同日期消息分组键",
    "occurred_at": "业务事件发生时间",
    "read_at": "用户阅读时间",
    "archived_at": "用户归档时间",
    "provider_message_id": "外部投递平台消息ID",
    "notification_id": "所属消息ID",
    "channel": "投递渠道：telegram或apns",
    "target_key": "投递目标唯一标识",
    "user_device_id": "用户设备ID",
    "attempt_count": "投递尝试次数",
    "next_retry_at": "下次允许重试时间",
    "error_code": "失败错误码",
    "error_message": "失败原因",
    "queued_at": "进入投递队列时间",
    "sent_at": "发送成功时间",
    "delivered_at": "渠道确认送达时间",
    "opened_at": "用户从通知打开时间",
    "version": "模板版本",
    "title_template": "标题模板",
    "summary_template": "摘要模板",
    "content_template": "正文模板",
    "market_alert_enabled": "是否接收市场提醒",
    "plan_reminder_enabled": "是否接收定投提醒",
    "system_enabled": "是否接收系统通知",
}

COLUMN_COMMENT_OVERRIDES = {
    "investment_budget": {
        "planned_amount": "本月计划向投资账户新增的资金",
        "actual_amount": "本月实际新增至投资账户的资金",
        "status": "入金计划状态：active或closed",
    },
    "plan_execution": {
        "action": "建议动作：base、enhance或wait",
        "status": "执行状态：pending、completed、waited、missed或skipped",
    },
    "dca_checkin": {"status": "旧版打卡状态"},
    "premium_history": {"source": "溢价或净值数据来源"},
    "signal_history": {"level": "信号关注等级"},
}

for _model in ORM_MODELS:
    _table = _model.__table__
    _table.comment = TABLE_COMMENTS[_table.name]
    _overrides = COLUMN_COMMENT_OVERRIDES.get(_table.name, {})
    for _column in _table.columns:
        _column.comment = _overrides.get(
            _column.name, COMMON_COLUMN_COMMENTS[_column.name]
        )
