"""
仓位控制系统（重点）—— 目标资产配置偏离评估

目标权重统一表示“权益资产内部配置比例”，分母是全部 ETF 市值，不包含现金。
目标权重不再存在 portfolio.target_weight（那一列已废弃），改读独立的
asset_allocation 表（code / category / target_weight / max_weight / min_weight），
这样"配多少仓"这个策略决定和"当前有多少仓"这个持仓事实分开维护，互不干扰。

权益内部占比只描述“当前已投入部分的结构”；最终是否达到目标，使用：
总资产 × 整体权益目标 × ETF内部目标 得到目标金额，再比较当前市值与目标金额。

"机会区"复用回撤模块的分区（opportunity / extreme），把"低仓位"和"低估值"叠加，
才是真正值得优先补仓的信号。over_band 兜底值来自 strategy_config('allocation')。
"""
from __future__ import annotations

_DEFAULT_OVER_BAND = 5.0  # 未设置 max_weight 时，超出目标多少个百分点算超配


def _params() -> dict[str, float]:
    try:
        from monitor import database as db
        p = db.get_strategy_params("allocation")
        return p or {}
    except Exception:  # noqa: BLE001
        return {}


def evaluate_allocation(asset: dict, targets: list[dict], name_by_code: dict,
                        opportunity_codes: set[str],
                        config: dict[str, float] | None = None) -> list[dict]:
    """
    Args:
        asset:            asset_calculator.calculate 的输出（含 total_asset 与 positions）
        targets:          db.all_asset_allocation() 的输出
                          （[{code, category, target_weight, max_weight, min_weight}, ...]）
        name_by_code:     {code: 名称}
        opportunity_codes: 当前处于回撤机会/极端区的代码集合

    Returns: 每个有目标权重的标的一条判断
    """
    total = asset.get("total_asset", 0.0)
    equity_total = asset.get("stock_value", 0.0)
    mv_by_code = {p["code"]: p["market_value"] for p in asset.get("positions", [])}
    params = config if config is not None else _params()
    band = params.get("over_band", _DEFAULT_OVER_BAND) / 100.0
    cash_target = params.get("cash_target_weight", 0.0) / 100.0
    target_equity_total_ratio = max(0.0, min(1.0, 1.0 - cash_target))
    far_below = params.get("completion_far_below", 0.5)
    below = params.get("completion_below", 0.9)
    reached = params.get("completion_reached", 1.0)
    above = params.get("completion_above", 1.1)

    out = []
    for t in targets:
        target = t.get("target_weight") or 0.0
        if target <= 0:
            continue
        code = t["code"]
        market_value = mv_by_code.get(code, 0.0)
        total_ratio = market_value / total if total > 0 else 0.0
        equity_ratio = market_value / equity_total if equity_total > 0 else 0.0
        actual = equity_ratio
        diff = actual - target
        target_total_amount = total * target_equity_total_ratio * target
        target_total_asset_ratio = target_equity_total_ratio * target
        total_asset_deviation = total_ratio - target_total_asset_ratio
        amount_gap = target_total_amount - market_value
        completion = market_value / target_total_amount if target_total_amount > 0 else None

        max_w = t.get("max_weight")
        min_w = t.get("min_weight")
        structure_upper = max_w if max_w is not None else target + band
        structure_lower = min_w if min_w is not None else max(0.0, target - band)
        if actual > structure_upper:
            structure_status = "structure_overweight"
            structure_label = "当前已建仓结构偏高"
        elif actual < structure_lower:
            structure_status = "structure_underweight"
            structure_label = "当前已建仓结构偏低"
        else:
            structure_status = "structure_balanced"
            structure_label = "当前已建仓结构均衡"

        if completion is None:
            progress_status, progress_label = "target_unavailable", "目标金额不可用"
        elif completion < far_below:
            progress_status, progress_label = "far_below_target_amount", "最终目标明显不足"
        elif completion < below:
            progress_status, progress_label = "below_target_amount", "尚未达到最终目标"
        elif completion < reached:
            progress_status, progress_label = "near_target_amount", "接近最终目标"
        elif completion <= above:
            progress_status, progress_label = "target_reached", "最终目标已达到"
        else:
            progress_status, progress_label = "above_target_amount", "已超过最终目标上限"

        if progress_status == "above_target_amount":
            state, emoji, label = "over", "⚠️", "最终目标超额"
            action = "已超过最终目标上限，暂停主动新增，可通过补充其它资产自然稀释"
            action_code, priority = "pause_active_purchase", "none"
        elif progress_status == "target_reached":
            state, emoji, label = "balanced", "🟢", "最终目标已达到"
            action = "已达到最终目标，维持配置，不执行额外增强"
            action_code, priority = "target_reached", "low"
        elif structure_status == "structure_overweight":
            state, emoji, label = "under", "🟡", "目标金额未完成"
            action = "当前结构偏高但最终目标未完成，保留基础定投并降低补仓优先级"
            action_code, priority = "keep_base_dca_or_reduce_priority", "low"
        elif progress_status == "far_below_target_amount":
            state, emoji, label = "under_opportunity" if code in opportunity_codes else "under", "🟢", "最终目标明显不足"
            action = "目标完成率较低，可作为后续补仓重点"
            action_code, priority = "prioritize_purchase", "high"
        else:
            state, emoji, label = "under", "🟡", progress_label
            action = "尚未达到最终目标，可按计划继续建仓"
            action_code, priority = "keep_base_dca", "medium"

        reason_codes = [
            {"structure_overweight": "CURRENT_STRUCTURE_OVERWEIGHT",
             "structure_underweight": "CURRENT_STRUCTURE_UNDERWEIGHT"}.get(
                 structure_status, "CURRENT_STRUCTURE_BALANCED"),
            "FINAL_TARGET_EXCEEDED" if progress_status == "above_target_amount"
            else "FINAL_TARGET_REACHED" if progress_status == "target_reached"
            else "FINAL_TARGET_NOT_REACHED",
        ]
        if target_equity_total_ratio > (equity_total / total if total > 0 else 0.0):
            reason_codes.append("OVERALL_EQUITY_BUILDING_STAGE")

        out.append({
            "code": code, "name": name_by_code.get(code, code),
            "category": t.get("category") or "",
            "target_equity_ratio": round(target, 6),
            "total_asset_ratio": round(total_ratio, 6),
            "current_total_ratio": round(total_ratio, 6),
            "current_equity_ratio": round(equity_ratio, 6),
            "deviation": round(diff, 6),
            "structure_deviation": round(diff, 6),
            "structure_status": structure_status,
            "structure_label": structure_label,
            "target_total_amount": round(target_total_amount, 2),
            "target_total_asset_ratio": round(target_total_asset_ratio, 6),
            "target_total_asset_deviation": round(total_asset_deviation, 6),
            "current_market_value": round(market_value, 2),
            "target_amount_gap": round(amount_gap, 2),
            "target_completion_ratio": round(completion, 6) if completion is not None else None,
            "target_progress_status": progress_status,
            "target_progress_label": progress_label,
            "allocation_priority": priority,
            "allocation_priority_score": round(max(0.0, 1.0 - (completion or 0.0)), 6),
            "action_code": action_code,
            "reason_codes": reason_codes,
            # 页面旧字段保留百分数语义，值也统一为权益内部配置口径。
            "target": round(target * 100, 1), "actual": round(actual * 100, 1),
            "diff": round(diff * 100, 1),
            "state": state, "emoji": emoji, "label": label, "action": action,
        })
    ranked = sorted(
        (row for row in out if row["target_completion_ratio"] is not None),
        key=lambda row: row["target_completion_ratio"],
    )
    for rank, row in enumerate(ranked, 1):
        row["allocation_priority_rank"] = rank
    return out
