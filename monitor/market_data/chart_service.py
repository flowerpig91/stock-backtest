"""市场观察趋势图：只读取 MySQL 公共行情事实，不访问外部 Provider。"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from monitor.database.orm_base import session_scope
from monitor.database.orm_models import (
    EtfCatalogOrm, FundNavFactOrm, MarketDailyBarOrm, PremiumHistoryOrm,
)


def observation_chart(instrument_id: int, *, end_date: str | None = None,
                      period_days: int = 60) -> dict:
    end = date.fromisoformat(end_date) if end_date else date.today()
    start = end - timedelta(days=period_days)
    with session_scope() as session:
        catalog = session.scalar(select(EtfCatalogOrm).where(
            EtfCatalogOrm.instrument_id == int(instrument_id)))
        is_qdii = bool(catalog and catalog.is_qdii)
        premium_rows = []
        if is_qdii and catalog:
            premium_rows = session.scalars(select(PremiumHistoryOrm).where(
                PremiumHistoryOrm.code == catalog.code,
                PremiumHistoryOrm.date >= start.isoformat(),
                PremiumHistoryOrm.date <= end.isoformat(),
                PremiumHistoryOrm.data_status == "ok",
            ).order_by(PremiumHistoryOrm.date)).all()

        if premium_rows:
            price = [{"date": row.date, "value": float(row.market_price)}
                     for row in premium_rows if row.market_price is not None]
            nav = [{"date": row.date,
                    "value": float(row.iopv if row.iopv is not None else row.unit_nav)}
                   for row in premium_rows
                   if row.iopv is not None or row.unit_nav is not None]
            premium = [{"date": row.date, "value": float(row.premium_pct)}
                       for row in premium_rows if row.premium_pct is not None]
            nav_source = (
                "iopv" if any(row.iopv is not None for row in premium_rows)
                else "unit_nav")
        else:
            price, premium = [], []
            nav_rows = session.scalars(select(FundNavFactOrm).where(
                FundNavFactOrm.instrument_id == int(instrument_id),
                FundNavFactOrm.nav_date >= start.isoformat(),
                FundNavFactOrm.nav_date <= end.isoformat(),
                FundNavFactOrm.quality_status != "rejected",
            ).order_by(FundNavFactOrm.nav_date)).all()
            nav = [{"date": row.nav_date, "value": float(row.unit_nav)}
                   for row in nav_rows]
            nav_source = "unit_nav"
            if not nav:
                bars = session.scalars(select(MarketDailyBarOrm).where(
                    MarketDailyBarOrm.instrument_id == int(instrument_id),
                    MarketDailyBarOrm.trade_date >= start.isoformat(),
                    MarketDailyBarOrm.trade_date <= end.isoformat(),
                    MarketDailyBarOrm.adjustment == "forward",
                    MarketDailyBarOrm.quality_status != "rejected",
                ).order_by(MarketDailyBarOrm.trade_date)).all()
                nav = [{"date": row.trade_date, "value": float(row.close)}
                       for row in bars]
                nav_source = "close_fallback"

    values = [point["value"] for point in premium]
    statistics = None
    if values:
        average = sum(values) / len(values)
        statistics = {
            "current": values[-1], "highest": max(values),
            "lowest": min(values), "average": average,
            "status": _premium_status(values[-1], average),
        }
    return {
        "period_days": period_days, "is_qdii": is_qdii,
        "nav_source": nav_source, "price": _sample(price),
        "nav": _sample(nav), "premium": _sample(premium),
        "premium_statistics": statistics,
    }


def _sample(points: list[dict], maximum: int = 120) -> list[dict]:
    if len(points) <= maximum:
        return points
    step = (len(points) - 1) / (maximum - 1)
    indexes = sorted({round(index * step) for index in range(maximum)})
    return [points[index] for index in indexes]


def _premium_status(current: float, average: float) -> str:
    if current >= max(3.0, average + 1.0):
        return "偏高"
    if current <= min(-1.0, average - 1.0):
        return "偏低"
    return "正常"
