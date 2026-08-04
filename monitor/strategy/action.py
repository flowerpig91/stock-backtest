"""
价格位置分级 + 关注度（position_zone / attention_level）

刻意不用 "increase"/"pause" 这类交易动词命名字段：`attention_level` 只回答
"这只标的现在值不值得多看两眼"，不回答"该买还是该卖"——具体是机会还是风险，
写在调用方组装的 signal_reason 文字里，不编码进枚举值本身。这样数据模型
不带交易倾向，以后也不会被顺手接成"自动加仓/自动暂停"。

不返回加码倍数：定投计划的加码倍数一直由 monitor/strategy/dca_plan.py 直接从
回撤 zone 和策略参数独立算出来，这里不重复、不掺和。
"""
from __future__ import annotations

from monitor.config import POSITION_ZONE_BANDS


_DRAWDOWN_STATUS_BANDS = (
    (10.0, "normal_volatility", "正常波动", ""),
    (20.0, "medium_adjustment", "中期调整", "⭐"),
    (30.0, "low_opportunity", "低位机会", "⭐⭐"),
    (float("inf"), "deep_drawdown", "深度回撤", "⭐⭐⭐"),
)


def classify_position_zone(range_position_pct: float | None) -> str:
    """
    纯价格位置分类，不含任何操作倾向。

    Args:
        range_position_pct: 52周区间位置 0~100（compute_52w_range 的 position_pct）

    Returns: "high" / "normal" / "low" / "extreme"
    """
    if range_position_pct is None:
        return "unknown"
    if range_position_pct >= POSITION_ZONE_BANDS["high"]:
        return "high"
    if range_position_pct >= POSITION_ZONE_BANDS["normal"]:
        return "normal"
    if range_position_pct >= POSITION_ZONE_BANDS["low"]:
        return "low"
    return "extreme"


def classify_drawdown_status(pct_from_high: float | None) -> dict:
    """按距52周高点的回撤幅度生成展示状态，不参与原有投资策略计算。"""
    if pct_from_high is None:
        return {"key": "unknown", "label": "数据不足", "stars": ""}
    drawdown = abs(min(float(pct_from_high), 0.0))
    for upper, key, label, stars in _DRAWDOWN_STATUS_BANDS:
        if drawdown < upper:
            return {"key": key, "label": label, "stars": stars}
    return {"key": "unknown", "label": "数据不足", "stars": ""}


def decide_attention_level(position_zone: str, premium_level: str | None = None) -> str:
    """
    只回答"值不值得多关注"，不回答"该买还是该卖"：
      extreme / low → high（位置极端，无论是风险还是机会都值得关注）
      normal        → normal
      high          → normal，若同时溢价 red/strong → high（溢价过高也是需要关注的信号）
      unknown       → normal（数据不足时不夸大关注度）

    Returns: "low" / "normal" / "high"
    """
    if position_zone in ("extreme", "low"):
        return "high"
    if position_zone == "high":
        return "high" if premium_level in ("red", "strong") else "normal"
    return "normal"
