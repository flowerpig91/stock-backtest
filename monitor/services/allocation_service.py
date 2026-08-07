from __future__ import annotations

from datetime import date

from monitor import database as db, snapshot_service
from monitor.services.errors import ValidationError
from monitor.database.orm_base import transactional


def get_allocation() -> dict:
    from monitor.portfolio import asset_calculator as ac
    from monitor.strategy import allocation as allocation_rules

    today = date.today().isoformat()
    positions = db.get_positions(nonzero=True)
    prices = {
        item.code: db.get_price_on_or_before(item.code, today) or item.avg_cost
        for item in positions
    }
    asset = ac.calculate(prices)
    names = {item.code: item.name for item in db.all_etf_info()}
    reports = [row for row in db.get_daily_reports(days=7) if row["date"] == today]
    opportunity = {
        row["code"] for row in reports
        if row["position_zone"] in ("low", "extreme")
    }
    targets = db.all_asset_allocation()
    deviations = allocation_rules.evaluate_allocation(
        asset, targets, names, opportunity)
    config = db.get_strategy_params("allocation")
    cash_target = (config.get("cash_target_weight") or 0.0) / 100.0
    target_total = sum(row.get("target_weight") or 0.0 for row in targets)
    cash_actual = asset["cash"] / asset["total_asset"] if asset["total_asset"] else 0.0
    equity_actual = 1.0 - cash_actual if asset["total_asset"] else 0.0
    target_equity_ratio = 1.0 - cash_target
    target_equity_amount = asset["total_asset"] * target_equity_ratio
    equity_completion = (
        asset["stock_value"] / target_equity_amount
        if target_equity_amount > 0 else None
    )
    return {
        "targets": targets,
        "deviations": deviations,
        "by_category": by_category(asset, targets, cash_target),
        "total_asset": asset["total_asset"],
        "cash": asset["cash"],
        "cash_deviation": cash_deviation(cash_target, cash_actual),
        "allocation_summary": {
            "cash_target_weight": round(cash_target, 6),
            "cash_actual_weight": round(cash_actual, 6),
            "equity_target_weight": round(1.0 - cash_target, 6),
            "asset_target_total": round(target_total, 6),
            "unallocated_weight": round(1.0 - target_total, 6),
            "is_balanced": abs(1.0 - target_total) < 0.000001,
        },
        "portfolio_summary": {
            "total_assets": asset["total_asset"],
            "cash_amount": asset["cash"],
            "cash_ratio": round(cash_actual, 6),
            "target_cash_ratio": round(cash_target, 6),
            "current_equity_amount": asset["stock_value"],
            "current_equity_ratio": round(equity_actual, 6),
            "target_equity_ratio": round(target_equity_ratio, 6),
            "target_equity_amount": round(target_equity_amount, 2),
            "equity_completion_ratio": (
                round(equity_completion, 6) if equity_completion is not None else None),
            "equity_ratio": round(equity_actual, 6),
            "cash_target": round(cash_target, 6),
            "equity_target": round(target_equity_ratio, 6),
        },
    }


@transactional
def set_allocation(user_id: int, data: dict) -> dict:
    target = data["target_weight"]
    if data.get("max_weight") is not None and data["max_weight"] < target:
        raise ValidationError("max_weight 不能小于 target_weight")
    if data.get("min_weight") is not None and data["min_weight"] > target:
        raise ValidationError("min_weight 不能大于 target_weight")
    existing = db.get_asset_allocation(data["code"])
    current_weight = (existing or {}).get("target_weight") or 0.0
    other_total = sum(
        row.get("target_weight") or 0.0 for row in db.all_asset_allocation()
        if row["code"] != data["code"]
    )
    if other_total + target > 1.000001 and target > current_weight:
        raise ValidationError("ETF 权益内部目标比例合计不能超过 100%")
    db.set_asset_allocation(
        data["code"], target, data.get("category", ""),
        data.get("max_weight"), data.get("min_weight"))
    snapshot_service.invalidate_dashboard(user_id)
    return db.get_asset_allocation(data["code"])


@transactional
def set_cash_allocation(user_id: int, target_weight: float) -> dict:
    db.set_strategy_param("allocation", "cash_target_weight", target_weight * 100.0)
    snapshot_service.invalidate_dashboard(user_id)
    target_total = sum(
        row.get("target_weight") or 0.0 for row in db.all_asset_allocation())
    return {
        "cash_target_weight": target_weight,
        "equity_target_weight": round(1.0 - target_weight, 6),
        "asset_target_total": round(target_total, 6),
        "unallocated_weight": round(1.0 - target_total, 6),
    }


def by_category(asset: dict, targets: list[dict], cash_target: float = 0.0) -> list[dict]:
    category_by_code = {
        row["code"]: row.get("category") or "未分类" for row in targets}
    target_by_category: dict[str, float] = {}
    for row in targets:
        category = row.get("category") or "未分类"
        target_by_category[category] = (
            target_by_category.get(category, 0.0) + (row["target_weight"] or 0.0))
    total = asset.get("total_asset") or 0.0
    actual_by_category: dict[str, float] = {}
    for position in asset.get("positions", []):
        category = category_by_code.get(position["code"], "未分类")
        actual_by_category[category] = (
            actual_by_category.get(category, 0.0) + position["market_value"])
    result = []
    for category in sorted(set(target_by_category) | set(actual_by_category)):
        market_value = actual_by_category.get(category, 0.0)
        result.append({
            "category": category,
            "market_value": round(market_value, 2),
            "actual": round(market_value / total * 100, 1) if total > 0 else 0.0,
            "target": round(target_by_category.get(category, 0.0) * 100, 1),
        })
    cash = asset.get("cash") or 0.0
    result.append({
        "category": "现金", "market_value": round(cash, 2),
        "actual": round(cash / total * 100, 1) if total > 0 else 0.0,
        "target": round(cash_target * 100, 1),
    })
    return result


def cash_deviation(target: float, actual: float) -> dict:
    difference = actual - target
    if abs(difference) <= 0.01:
        state, label, action = "balanced", "达标", "现金接近目标，维持当前配置"
    elif difference > 0:
        state, label, action = "over", "现金偏高", "可按计划逐步配置到目标资产"
    else:
        state, label, action = "under", "现金偏低", "减少新增投入，优先恢复现金仓位"
    return {
        "code": "CASH", "name": "现金", "category": "现金",
        "target": round(target * 100, 1), "actual": round(actual * 100, 1),
        "diff": round(difference * 100, 1), "state": state,
        "emoji": "🟢" if state == "balanced" else "🟡",
        "label": label, "action": action,
    }
