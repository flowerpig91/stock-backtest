"""组合约束下的定投建议规则引擎。

市场决定有没有机会，仓位决定是否适合购买，现金决定购买能力，
QDII 溢价决定购买渠道。本模块是纯规则计算，不访问数据库、不预测行情。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AdviceConfig:
    market_multipliers: dict[str, float]
    far_below_ratio: float = 0.7
    near_upper_ratio: float = 0.9
    far_below_multiplier: float = 1.1
    below_multiplier: float = 1.0
    within_multiplier: float = 0.7
    max_multiplier: float = 3.0
    premium_threshold: float = 5.0


DEFAULT_CONFIG = AdviceConfig(market_multipliers={
    "high": 1.0, "normal": 1.0, "watch": 1.3,
    "opportunity": 1.7, "extreme": 2.0,
})

POSITION_LABELS = {
    "far_below_target_amount": "最终目标明显不足",
    "below_target_amount": "尚未达到最终目标",
    "near_target_amount": "接近最终目标",
    "target_reached": "最终目标已达到",
    "above_target_amount": "已超过最终目标上限",
    "target_unavailable": "目标金额不可用",
    "far_below_target": "明显低于目标",
    "below_target": "低于目标",
    "within_target": "位于目标区间",
    "near_upper_limit": "接近目标上限",
    "above_target": "已超过目标上限",
    "not_configured": "未配置目标仓位",
    "unknown": "仓位数据不足",
}


def config_from_params(investment_rule: dict[str, float] | None,
                       premium_params: dict[str, float] | None) -> AdviceConfig:
    """把 strategy_config 两个参数组转换成不可变规则配置。"""
    p = investment_rule or {}
    market = {
        zone: float(p.get(f"{zone}_multiplier", default))
        for zone, default in DEFAULT_CONFIG.market_multipliers.items()
    }
    return AdviceConfig(
        market_multipliers=market,
        far_below_ratio=float(p.get("far_below_ratio", 0.7)),
        near_upper_ratio=float(p.get("near_upper_ratio", 0.9)),
        far_below_multiplier=float(p.get("far_below_position_multiplier", 1.1)),
        below_multiplier=float(p.get("below_position_multiplier", 1.0)),
        within_multiplier=float(p.get("within_position_multiplier", 0.7)),
        max_multiplier=float(p.get("max_final_multiplier", 3.0)),
        # 现有 premium 规则在 yellow_max 以上进入 red，red/strong 都暂停场内增强。
        premium_threshold=float((premium_params or {}).get("yellow_max", 3.0)),
    )


def classify_position(current: float | None, target_min: float | None,
                      target_max: float | None, config: AdviceConfig) -> str:
    if target_min is None or target_max is None:
        return "not_configured"
    if current is None:
        return "unknown"
    if current < target_min * config.far_below_ratio:
        return "far_below_target"
    if current < target_min:
        return "below_target"
    if current < target_max * config.near_upper_ratio:
        return "within_target"
    if current <= target_max:
        return "near_upper_limit"
    return "above_target"


def generate_advice(data: dict[str, Any], config: AdviceConfig = DEFAULT_CONFIG) -> dict:
    """根据一份完整事实输入，返回稳定、结构化、可解释的最终建议。"""
    code = str(data.get("code") or "")
    name = str(data.get("name") or code)
    zone = str(data.get("market_zone") or "unknown")
    base = max(0.0, float(data.get("base_dca_amount") or 0.0))
    total = max(0.0, float(data.get("total_asset") or 0.0))
    equity_total = max(0.0, float(data.get("equity_market_value") or 0.0))
    market_value = max(0.0, float(data.get("current_market_value") or 0.0))
    cash = max(0.0, float(data.get("available_cash") or 0.0))
    current_total_ratio = market_value / total if total > 0 else None
    current_equity_ratio = (
        _optional_float(data.get("current_equity_ratio"))
        if data.get("current_equity_ratio") is not None
        else (market_value / equity_total if equity_total > 0 else 0.0)
    )
    target_min = _optional_float(data.get("target_position_min"))
    target_max = _optional_float(data.get("target_position_max"))
    cash_status = str(data.get("cash_status") or "unknown")
    premium_rate = _optional_float(data.get("premium_rate"))
    premium_analysis = data.get("premium_analysis") or None
    is_qdii = bool(data.get("is_qdii"))
    is_execution_day = bool(data.get("is_execution_day"))
    defer_cash_allocation = bool(data.get("defer_cash_allocation"))
    market_data_available = bool(data.get("market_data_available", zone != "unknown"))

    market_multiplier = max(0.0, config.market_multipliers.get(zone, 1.0))
    progress_status = data.get("target_progress_status")
    position_status = str(progress_status) if progress_status else classify_position(
        current_equity_ratio, target_min, target_max, config)
    structure_status = str(data.get("structure_status") or "structure_unknown")
    target_total_amount = _optional_float(data.get("target_total_amount"))
    target_amount_gap = _optional_float(data.get("target_amount_gap"))
    target_completion_ratio = _optional_float(data.get("target_completion_ratio"))
    position_multiplier = {
        "far_below_target": config.far_below_multiplier,
        "below_target": config.below_multiplier,
        "within_target": config.within_multiplier,
        "near_upper_limit": 1.0,
        "above_target": 0.0,
        "not_configured": 1.0,
        "unknown": 0.0,
        "far_below_target_amount": config.far_below_multiplier,
        "below_target_amount": config.below_multiplier,
        "near_target_amount": config.within_multiplier,
        "target_reached": 0.0,
        "above_target_amount": 0.0,
        "target_unavailable": 0.0,
    }[position_status]

    reasons = [_market_reason(zone)]
    reason_codes = [_market_reason_code(zone)]
    reasons.append(_position_reason(position_status, current_equity_ratio, target_min, target_max))
    if target_total_amount is not None:
        reasons.append(
            f"最终目标金额 {target_total_amount:,.0f} 元，当前 {market_value:,.0f} 元，"
            + (f"完成率 {target_completion_ratio * 100:.1f}%"
               if target_completion_ratio is not None else "完成率不可用")
        )
        if structure_status == "structure_overweight" and position_status not in (
                "target_reached", "above_target_amount"):
            reasons.append("当前已建仓结构占比偏高，但最终目标金额尚未完成，仅降低补仓优先级")
    reason_codes.append(_position_reason_code(position_status))
    reason_codes.extend(data.get("allocation_reason_codes") or [])
    reason_codes.append({
        "insufficient": "CASH_INSUFFICIENT", "tight": "CASH_TIGHT",
        "sufficient": "CASH_SUFFICIENT", "abundant": "CASH_ABUNDANT",
    }.get(cash_status, "CASH_UNKNOWN"))
    reasons.append(f"现金状态：{_cash_label(cash_status)}，可用现金 {cash:,.0f} 元")

    premium_final = premium_analysis.get("final_status") if premium_analysis else None
    premium_high = is_qdii and premium_rate is not None and premium_rate > config.premium_threshold
    if is_qdii:
        if premium_rate is None:
            reasons.append("QDII 场内溢价数据缺失")
            reason_codes.append("QDII_PREMIUM_MISSING")
        elif premium_analysis:
            pct = premium_analysis.get("percentile")
            reasons.append(f"场内溢价 {premium_rate:.2f}%，"
                           + (f"{premium_analysis.get('lookback_days', 180)}日分位 {pct:.0f}%"
                              if pct is not None else "历史样本不足")
                           + f"，综合状态 {premium_final}")
            reason_codes.append({
                "historical_low": "QDII_PREMIUM_HISTORICAL_LOW",
                "normal": "QDII_PREMIUM_NORMAL", "elevated": "QDII_PREMIUM_ELEVATED",
                "historical_high": "QDII_PREMIUM_HISTORICAL_HIGH",
                "extreme": "QDII_PREMIUM_EXTREME", "discount": "QDII_PREMIUM_DISCOUNT",
                "premium_data_invalid": "QDII_PREMIUM_DATA_INVALID",
            }.get(premium_final, "QDII_PREMIUM_INSUFFICIENT_HISTORY"))
            if premium_analysis.get("relative_status") == "insufficient_data":
                reason_codes.append("QDII_PREMIUM_INSUFFICIENT_HISTORY")
            if premium_analysis.get("absolute_status") in ("high", "extreme"):
                reason_codes.append("QDII_PREMIUM_ABSOLUTE_HIGH")
        elif premium_high:
            reasons.append(f"场内溢价 {premium_rate:.2f}% 超过阈值 {config.premium_threshold:.2f}%")
            reason_codes.append("QDII_PREMIUM_HIGH")
        else:
            reasons.append(f"场内溢价 {premium_rate:.2f}%，未超过阈值 {config.premium_threshold:.2f}%")
            reason_codes.append("QDII_PREMIUM_ACCEPTABLE")

    raw_multiplier = market_multiplier * position_multiplier
    final_multiplier = min(config.max_multiplier, raw_multiplier)
    action = "keep_base_dca"

    # 业务优先级：数据 → 溢价 → 仓位上限 → 现金 → 执行日 → 市场倍率。
    if (not market_data_available or total <= 0
            or position_status in ("unknown", "target_unavailable")):
        final_multiplier, action = 0.0, "no_action"
        reason_codes.append("DATA_INSUFFICIENT")
    elif is_qdii and (premium_rate is None or premium_final == "premium_data_invalid"):
        final_multiplier, action = 0.0, "no_action"
    elif premium_final == "extreme":
        final_multiplier, action = 0.0, "wait_for_premium"
    elif premium_final == "historical_high":
        if premium_analysis.get("allow_base_at_historical_high", True):
            final_multiplier, action = min(final_multiplier, 1.0), "pause_extra_purchase"
        else:
            final_multiplier, action = 0.0, "wait_for_premium"
    elif premium_final == "elevated":
        final_multiplier, action = min(final_multiplier, 1.0), "pause_extra_purchase"
    elif premium_analysis is None and premium_high:
        final_multiplier, action = 0.0, "wait_for_premium"
    elif position_status in ("above_target", "above_target_amount"):
        final_multiplier, action = 0.0, "rebalance_needed"
    elif cash_status == "insufficient":
        final_multiplier, action = 0.0, "pause_purchase"
    elif cash_status == "tight":
        final_multiplier = min(final_multiplier, 1.0)
        action = "keep_base_dca" if final_multiplier >= 1.0 else "reduce_dca"
    elif position_status == "target_reached":
        final_multiplier, action = 0.0, "target_reached"
    elif position_status == "near_upper_limit":
        final_multiplier = min(final_multiplier, 1.0)
        action = "keep_base_dca"
    else:
        # 目标区间内允许继续基础定投，但削弱市场增强，不降到 1 倍以下。
        if position_status == "within_target" and final_multiplier > 0:
            final_multiplier = max(1.0, final_multiplier)
        action = "increase_dca" if final_multiplier > 1.0 else "keep_base_dca"
        if structure_status == "structure_overweight" and final_multiplier > 0:
            final_multiplier = min(final_multiplier, 1.0)
            action = "reduce_priority"

    calculated_before_schedule = round(final_multiplier, 2)
    if not is_execution_day and final_multiplier > 0:
        final_multiplier, action = 0.0, "no_action"
        reason_codes.append("NOT_EXECUTION_DAY")
        reasons.append("今天不是该计划的执行日，仅展示本期规则结果")

    suggested = round(base * final_multiplier, 2)
    rule_suggested_amount = suggested
    if not defer_cash_allocation and suggested > cash:
        suggested = round(cash, 2)
        final_multiplier = round(suggested / base, 2) if base > 0 else 0.0
        action = "reduce_dca" if suggested > 0 else "pause_purchase"
        reason_codes.append("AMOUNT_CAPPED_BY_CASH")
        reasons.append("建议金额已按可用现金上限压缩")

    final_multiplier = round(final_multiplier, 2)
    if not is_qdii:
        premium_status = "not_applicable"
    elif premium_final:
        premium_status = premium_final
    elif premium_rate is None:
        premium_status = "missing"
    else:
        premium_status = "high" if premium_high else "acceptable"
    explanation = _explanation(name, zone, position_status, action, suggested,
                               base, premium_rate, config.premium_threshold,
                               is_execution_day)

    return {
        "code": code, "name": name,
        "market_zone": zone, "market_multiplier": round(market_multiplier, 2),
        "position_status": position_status,
        "position_status_label": POSITION_LABELS[position_status],
        "current_total_ratio": _rounded_ratio(current_total_ratio),
        "current_equity_ratio": _rounded_ratio(current_equity_ratio),
        # 兼容旧前端；含义已统一为权益内部占比。
        "current_position_ratio": _rounded_ratio(current_equity_ratio),
        "target_position_min": target_min, "target_position_max": target_max,
        "current_market_value": round(market_value, 2),
        "target_total_amount": target_total_amount,
        "target_amount_gap": target_amount_gap,
        "target_completion_ratio": target_completion_ratio,
        "target_progress_status": str(progress_status) if progress_status else None,
        "structure_status": structure_status,
        "allocation_priority": data.get("allocation_priority"),
        "allocation_priority_rank": data.get("allocation_priority_rank"),
        "available_cash": round(cash, 2),
        "cash_ratio": _rounded_ratio(cash / total if total > 0 else None),
        "cash_status": cash_status,
        "premium_rate": premium_rate, "premium_threshold": config.premium_threshold,
        "premium_status": premium_status, "premium_analysis": premium_analysis,
        "position_multiplier": round(position_multiplier, 2),
        "calculated_multiplier_before_schedule": calculated_before_schedule,
        "final_multiplier": final_multiplier,
        "base_dca_amount": round(base, 2),
        "rule_suggested_amount": rule_suggested_amount,
        "suggested_amount": suggested,
        "is_execution_day": is_execution_day,
        "action": action, "reason_codes": list(dict.fromkeys(reason_codes)),
        "explanation": explanation, "reasons": reasons,
    }


def _optional_float(value) -> float | None:
    return None if value is None else float(value)


def _rounded_ratio(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _market_reason(zone: str) -> str:
    return {"high": "市场处于偏高区域", "normal": "市场处于正常区域",
            "watch": "市场进入关注区域", "opportunity": "市场进入机会区域",
            "extreme": "市场处于极端回撤区域"}.get(zone, "市场位置数据不足")


def _market_reason_code(zone: str) -> str:
    return {"high": "MARKET_HIGH", "normal": "MARKET_NORMAL",
            "watch": "MARKET_WATCH", "opportunity": "MARKET_OPPORTUNITY",
            "extreme": "MARKET_DEEP_DRAWDOWN"}.get(zone, "MARKET_DATA_MISSING")


def _position_reason_code(status: str) -> str:
    return {"far_below_target_amount": "FINAL_TARGET_FAR_BELOW",
            "below_target_amount": "FINAL_TARGET_BELOW",
            "near_target_amount": "FINAL_TARGET_NEAR",
            "target_reached": "FINAL_TARGET_REACHED",
            "above_target_amount": "FINAL_TARGET_EXCEEDED",
            "target_unavailable": "FINAL_TARGET_UNAVAILABLE",
            "far_below_target": "POSITION_FAR_BELOW_TARGET",
            "below_target": "POSITION_BELOW_TARGET",
            "within_target": "POSITION_WITHIN_TARGET",
            "near_upper_limit": "POSITION_NEAR_UPPER_LIMIT",
            "above_target": "POSITION_ABOVE_TARGET",
            "not_configured": "POSITION_NOT_CONFIGURED",
            "unknown": "POSITION_DATA_MISSING"}[status]


def _position_reason(status: str, current: float | None,
                     target_min: float | None, target_max: float | None) -> str:
    if status in ("far_below_target_amount", "below_target_amount", "near_target_amount",
                  "target_reached", "above_target_amount", "target_unavailable"):
        return f"最终目标进度：{POSITION_LABELS[status]}"
    if status == "not_configured":
        return "尚未配置目标仓位，保持原有市场规则"
    if current is None:
        return "总资产为零，无法计算当前仓位"
    return (f"当前仓位 {current * 100:.1f}%，目标区间 "
            f"{target_min * 100:.1f}%～{target_max * 100:.1f}%：{POSITION_LABELS[status]}")


def _cash_label(status: str) -> str:
    return {"insufficient": "不足", "tight": "紧张", "sufficient": "充足",
            "abundant": "充裕"}.get(status, "未知")


def _explanation(name: str, zone: str, position_status: str, action: str,
                 amount: float, base: float, premium: float | None,
                 threshold: float, is_execution_day: bool) -> str:
    market = _market_reason(zone).replace("市场", name, 1)
    if not is_execution_day and action == "no_action":
        return f"{market}，但今天不是定投执行日，本期规则结果仅供观察。"
    if action == "wait_for_premium":
        return (f"{market}，但当前场内溢价 {premium:.2f}% 高于 {threshold:.2f}% 阈值，"
                "暂停场内增强，可等待溢价回落或考虑对应场外基金。")
    if action == "pause_extra_purchase":
        return f"{market}，但当前溢价相对自身历史偏高，本期仅保留基础定投，不执行额外增强。"
    if action == "rebalance_needed":
        return f"{market}，但当前市值已超过最终目标金额上限，暂停主动新增，可优先补充其它资产。"
    if action == "reduce_priority":
        return (f"{market}；当前已建仓结构占比较高，但最终目标金额尚未完成，"
                f"保留基础定投 {base:,.0f} 元并降低补仓优先级。")
    if action == "target_reached":
        return f"{market}，当前市值已达到最终目标金额，本期不执行额外增强。"
    if action == "pause_purchase":
        return f"{market}，但当前现金不足，建议优先保留现金。"
    if action == "increase_dca":
        return f"{market}，且仓位{POSITION_LABELS[position_status]}，本期可执行增强定投 {amount:,.0f} 元。"
    if action == "keep_base_dca":
        return f"{market}，结合当前仓位和现金约束，本期仅执行基础定投 {base:,.0f} 元。"
    if action == "reduce_dca":
        return f"{market}，但受现金约束，本期建议金额压缩为 {amount:,.0f} 元。"
    return f"{market}，当前数据或执行条件不完整，暂不执行。"
