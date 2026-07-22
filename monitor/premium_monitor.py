"""
QDII 溢价独立模块

单次判定（涨跌区间归类）复用 monitor.strategy.premium.evaluate_premium，不重复实现；
本模块新增两件事：
  1. 落库到独立的 premium_history 表（含数据来源 source，不再复用 etf_price_history
     的 iopv/premium 列——那张表现在只管场内价，溢价是完全独立的关注点）。
  2. premium_anomaly()：把"当前溢价"放进"过去一年平均溢价"的语境里看，
     纳指/标普这类长期存在场内溢价的标的，5% 溢价可能是常态也可能是异常，
     只看单次快照判断不出来。
"""
from __future__ import annotations

from datetime import date as _date

from monitor.strategy.premium import evaluate_premium  # noqa: F401  单次判定，原样复用

# 目前唯一的实时行情来源（monitor/fetch.py 用的就是 akshare 的 fund_etf_spot_em）
DATA_SOURCE = "akshare"

# 距均值偏离多少个百分点算"异常程度"档位
_ANOMALY_BANDS = [(1.0, "低"), (2.5, "中")]  # 超过最后一档上界 → "高"


def record(date: str, code: str, ev: dict, source: str = DATA_SOURCE) -> None:
    """把一次 evaluate_premium() 的结果落库到 premium_history。"""
    from monitor import database as db
    price, iopv, pct = ev.get("price"), ev.get("iopv"), ev.get("premium_pct")
    if price is None:
        status = "missing_market_price"
    elif iopv is None or iopv <= 0:
        status = "missing_nav"
    elif pct is None:
        status = "calculation_failed"
    elif abs(pct) > 30:
        status = "invalid_outlier"
    else:
        status = "ok"
    db.record_premium(date, code, ev.get("price"), ev.get("iopv"),
                      ev.get("premium_pct"), ev.get("level"), source, status)


def premium_anomaly(code: str, current_pct: float | None, days: int = 365) -> dict:
    """
    比较当前溢价与过去 `days` 天平均溢价的偏离幅度。

    Returns:
        {"avg_pct": float | None, "current_pct": float | None,
         "gap": float | None, "anomaly": "低"/"中"/"高"/"数据不足"}
    """
    if current_pct is None:
        return {"avg_pct": None, "current_pct": None, "gap": None, "anomaly": "数据不足"}

    from monitor import database as db
    avg_pct = db.avg_premium(code, days=days)
    if avg_pct is None:
        return {"avg_pct": None, "current_pct": current_pct, "gap": None, "anomaly": "数据不足"}

    gap = round(current_pct - avg_pct, 2)
    anomaly = "高"
    for upper, label in _ANOMALY_BANDS:
        if abs(gap) <= upper:
            anomaly = label
            break

    return {"avg_pct": round(avg_pct, 2), "current_pct": round(current_pct, 2),
            "gap": gap, "anomaly": anomaly}


def _today() -> str:
    return _date.today().strftime("%Y-%m-%d")
