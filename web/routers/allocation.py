"""
资产配置：目标权重 / 上下限配置 + 实际偏离 + 按大类聚合的饼图数据。
"""
from __future__ import annotations

from datetime import date as _date

from fastapi import APIRouter, Depends, HTTPException

from monitor import database as db, snapshot_service
from monitor.database.orm_models import UserOrm
from web import deps
from web.schemas import AllocationIn, CashAllocationIn

router = APIRouter(tags=["allocation"])


@router.get("/asset-allocation")
def get_allocation() -> dict:
    from monitor.portfolio import asset_calculator as ac
    from monitor.strategy import allocation as alloc_mod

    today = _date.today().strftime("%Y-%m-%d")
    positions = db.get_positions(nonzero=True)
    prices = {p.code: db.get_price_on_or_before(p.code, today) or p.avg_cost
              for p in positions}
    asset = ac.calculate(prices)

    name_by_code = {e.code: e.name for e in db.all_etf_info()}
    reports = [r for r in db.get_daily_reports(days=7) if r["date"] == today]
    opportunity = {r["code"] for r in reports if r["position_zone"] in ("low", "extreme")}

    targets = db.all_asset_allocation()
    deviations = alloc_mod.evaluate_allocation(asset, targets, name_by_code, opportunity)
    allocation_config = db.get_strategy_params("allocation")
    cash_target = (allocation_config.get("cash_target_weight") or 0.0) / 100.0
    target_total = sum(t.get("target_weight") or 0.0 for t in targets)
    cash_actual = asset["cash"] / asset["total_asset"] if asset["total_asset"] else 0.0
    equity_actual = 1.0 - cash_actual if asset["total_asset"] else 0.0
    target_equity_ratio = 1.0 - cash_target
    target_equity_amount = asset["total_asset"] * target_equity_ratio
    equity_completion = (
        asset["stock_value"] / target_equity_amount if target_equity_amount > 0 else None
    )

    cash_deviation = _cash_deviation(cash_target, cash_actual)
    allocation_summary = {
        "cash_target_weight": round(cash_target, 6),
        "cash_actual_weight": round(cash_actual, 6),
        "equity_target_weight": round(1.0 - cash_target, 6),
        "asset_target_total": round(target_total, 6),
        "unallocated_weight": round(1.0 - target_total, 6),
        "is_balanced": abs(1.0 - target_total) < 0.000001,
    }
    portfolio_summary = {
        "total_assets": asset["total_asset"],
        "cash_amount": asset["cash"],
        "cash_ratio": round(cash_actual, 6),
        "target_cash_ratio": round(cash_target, 6),
        "current_equity_amount": asset["stock_value"],
        "current_equity_ratio": round(equity_actual, 6),
        "target_equity_ratio": round(target_equity_ratio, 6),
        "target_equity_amount": round(target_equity_amount, 2),
        "equity_completion_ratio": (
            round(equity_completion, 6) if equity_completion is not None else None
        ),
        # 简短别名，兼容上一版接口。
        "equity_ratio": round(equity_actual, 6),
        "cash_target": round(cash_target, 6),
        "equity_target": round(target_equity_ratio, 6),
    }

    return {
        "targets": targets,
        "deviations": deviations,
        "by_category": _by_category(asset, targets, deviations, cash_target),
        "total_asset": asset["total_asset"],
        "cash": asset["cash"],
        "cash_deviation": cash_deviation,
        "allocation_summary": allocation_summary,
        "portfolio_summary": portfolio_summary,
    }


@router.put("/asset-allocation")
def set_allocation(body: AllocationIn, user: UserOrm = Depends(deps.current_user)) -> dict:
    if body.max_weight is not None and body.max_weight < body.target_weight:
        raise HTTPException(400, "max_weight 不能小于 target_weight")
    if body.min_weight is not None and body.min_weight > body.target_weight:
        raise HTTPException(400, "min_weight 不能大于 target_weight")

    existing = db.get_asset_allocation(body.code)
    current_weight = (existing or {}).get("target_weight") or 0.0
    other_total = sum(
        t.get("target_weight") or 0.0 for t in db.all_asset_allocation()
        if t["code"] != body.code
    )
    if (other_total + body.target_weight > 1.0 + 0.000001
            and body.target_weight > current_weight):
        raise HTTPException(
            400,
            "ETF 权益内部目标比例合计不能超过 100%",
        )

    db.set_asset_allocation(body.code, body.target_weight, body.category,
                            body.max_weight, body.min_weight)
    snapshot_service.invalidate_dashboard(user.id)
    return db.get_asset_allocation(body.code)


@router.put("/asset-allocation/cash")
def set_cash_allocation(body: CashAllocationIn,
                        user: UserOrm = Depends(deps.current_user)) -> dict:
    db.set_strategy_param("allocation", "cash_target_weight", body.target_weight * 100.0)
    snapshot_service.invalidate_dashboard(user.id)
    target_total = sum(t.get("target_weight") or 0.0 for t in db.all_asset_allocation())
    return {
        "cash_target_weight": body.target_weight,
        "equity_target_weight": round(1.0 - body.target_weight, 6),
        "asset_target_total": round(target_total, 6),
        "unallocated_weight": round(1.0 - target_total, 6),
    }


def _by_category(asset: dict, targets: list[dict], deviations: list[dict],
                 cash_target: float = 0.0) -> list[dict]:
    """按大类聚合，现金单列一类——它不属于任何 ETF 分类，但必须出现在饼图里，
    否则各类占比之和不等于 100%，看起来像算错了。"""
    cat_by_code = {t["code"]: (t.get("category") or "未分类") for t in targets}
    target_by_cat: dict[str, float] = {}
    for t in targets:
        cat = t.get("category") or "未分类"
        target_by_cat[cat] = target_by_cat.get(cat, 0.0) + (t["target_weight"] or 0.0)

    total = asset.get("total_asset") or 0.0
    actual_by_cat: dict[str, float] = {}
    for p in asset.get("positions", []):
        cat = cat_by_code.get(p["code"], "未分类")
        actual_by_cat[cat] = actual_by_cat.get(cat, 0.0) + p["market_value"]

    out = []
    for cat in sorted(set(target_by_cat) | set(actual_by_cat)):
        mv = actual_by_cat.get(cat, 0.0)
        out.append({
            "category": cat,
            "market_value": round(mv, 2),
            "actual": round(mv / total * 100, 1) if total > 0 else 0.0,
            "target": round(target_by_cat.get(cat, 0.0) * 100, 1),
        })
    cash = asset.get("cash") or 0.0
    out.append({"category": "现金", "market_value": round(cash, 2),
                "actual": round(cash / total * 100, 1) if total > 0 else 0.0,
                "target": round(cash_target * 100, 1)})
    return out


def _cash_deviation(target: float, actual: float) -> dict:
    diff = actual - target
    if abs(diff) <= 0.01:
        state, label, action = "balanced", "达标", "现金接近目标，维持当前配置"
    elif diff > 0:
        state, label, action = "over", "现金偏高", "可按计划逐步配置到目标资产"
    else:
        state, label, action = "under", "现金偏低", "减少新增投入，优先恢复现金仓位"
    return {
        "code": "CASH", "name": "现金", "category": "现金",
        "target": round(target * 100, 1), "actual": round(actual * 100, 1),
        "diff": round(diff * 100, 1), "state": state,
        "emoji": "🟢" if state == "balanced" else "🟡",
        "label": label, "action": action,
    }
