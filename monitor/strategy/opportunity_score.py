"""长期投资机会评分：组合价格、配置、现金与 QDII 溢价，不预测涨跌。"""
from __future__ import annotations


def evaluate_opportunity(ranges: dict[str, dict], position_status: str,
                         cash_status: str, premium: dict | None = None) -> dict:
    distances = {key: _number((ranges.get(key) or {}).get("pct_from_high"))
                 for key in ("60d", "120d", "250d", "52w")}
    state, drawdown_score = _market_state(distances)

    confirmations = sum(1 for value in distances.values()
                        if value is not None and value <= -10)
    cycle_score = min(15, confirmations * 5)
    position_score = {
        "far_below_target_amount": 25, "below_target_amount": 15,
        "near_target_amount": 5, "target_reached": 0,
        "above_target_amount": -15, "target_unavailable": 0,
        "far_below_target": 25, "below_target": 15, "within_target": 5,
        "near_upper_limit": 0, "above_target": -15,
    }.get(position_status, 0)
    cash_score = {"abundant": 15, "sufficient": 10, "tight": 0,
                  "insufficient": -25}.get(cash_status, 0)

    premium_status = (premium or {}).get("final_status")
    premium_score = {None: 0, "discount": 5, "historical_low": 5, "normal": 5,
                     "elevated": -10, "historical_high": -25, "extreme": -40,
                     "premium_data_invalid": -10}.get(premium_status, 0)
    score = max(0, min(100, drawdown_score + cycle_score + position_score
                       + cash_score + premium_score))
    level = 3 if score >= 75 else 2 if score >= 55 else 1 if score >= 35 else 0
    # 评分高不等于价格已经极端：三级机会必须由“极端机会”市场状态确认，
    # 中期调整最多二级，正常/短期波动最多一级，避免现金多+低配直接触发备用资金。
    state_cap = {"normal": 1, "short_adjustment": 1, "medium_adjustment": 2,
                 "deep_drawdown": 2, "extreme_opportunity": 3}[state]
    level = min(level, state_cap)

    if premium_status == "extreme":
        action = "溢价处于极端区域，暂停场内买入，等待溢价回归"
    elif premium_status in ("elevated", "historical_high", "premium_data_invalid"):
        action = "价格存在机会，但溢价风险较高；暂停场内增强，仅保留基础定投或等待"
    elif position_status in ("above_target", "above_target_amount"):
        action = "当前配置已经偏高，不做增强，优先补充其他低配资产"
    elif cash_status == "insufficient":
        action = "现金安全垫不足，暂停增强并优先恢复现金储备"
    elif level == 3:
        action = "三级机会：极端回撤且配置不足，可分批启用备用资金"
    elif level == 2:
        action = "二级机会：深度回撤且明显低配，可分批增加投入"
    elif level == 1:
        action = "一级机会：在基础定投上适度增强"
    else:
        action = "保持基础定投，不额外追涨或加仓"

    reasons = _range_reasons(distances)
    reasons.append(_position_reason(position_status))
    reasons.append(_cash_reason(cash_status))
    risks = []
    if premium:
        current = premium.get("current_rate")
        percentile = premium.get("percentile")
        detail = f"QDII溢价 {current:.2f}%" if current is not None else "QDII溢价数据不足"
        if percentile is not None:
            detail += f"，处于近{premium.get('lookback_days', 180)}日 {percentile:.0f}% 分位"
        if premium_status in ("elevated", "historical_high", "extreme", "premium_data_invalid"):
            risks.append(detail)
        else:
            reasons.append(detail + f"；{premium.get('explanation', '绝对水平正常')}" )

    return {"score": score, "level": level, "level_key": f"opportunity_{level}",
            "market_state": state, "market_state_label": _STATE_LABELS[state],
            "distances": distances, "position_status": position_status,
            "cash_status": cash_status, "premium_status": premium_status,
            "reasons": reasons, "risks": risks, "action": action}


_STATE_LABELS = {"normal": "正常波动", "short_adjustment": "短期调整",
                 "medium_adjustment": "中期调整", "deep_drawdown": "深度回撤",
                 "extreme_opportunity": "极端机会"}


def _market_state(d: dict[str, float | None]) -> tuple[str, int]:
    d60, d120, d250, d52 = d["60d"], d["120d"], d["250d"], d["52w"]
    if d52 is not None and d52 <= -30 and d250 is not None and d250 <= -25:
        return "extreme_opportunity", 55
    if ((d52 is not None and d52 <= -20)
            or (d250 is not None and d250 <= -18)):
        return "deep_drawdown", 40
    if ((d120 is not None and d120 <= -10)
            or (d250 is not None and d250 <= -12)):
        return "medium_adjustment", 25
    if d60 is not None and d60 <= -5:
        return "short_adjustment", 15
    return "normal", 0


def _range_reasons(d: dict[str, float | None]) -> list[str]:
    labels = {"60d": "60日", "120d": "120日", "250d": "250日", "52w": "52周"}
    return [f"距{labels[key]}高点 {value:+.1f}%" for key, value in d.items()
            if value is not None]


def _position_reason(status: str) -> str:
    return {"far_below_target_amount": "当前持仓明显低于最终目标",
            "below_target_amount": "当前持仓低于最终目标",
            "near_target_amount": "当前持仓接近最终目标",
            "target_reached": "当前持仓已达到最终目标",
            "above_target_amount": "当前持仓已超过最终目标"}.get(status, "目标仓位数据不足")


def _cash_reason(status: str) -> str:
    return {"abundant": "现金储备充裕", "sufficient": "现金储备充足",
            "tight": "现金储备偏紧", "insufficient": "现金安全垫不足"}.get(
        status, "现金状态未知")


def _number(value) -> float | None:
    return float(value) if value is not None else None
