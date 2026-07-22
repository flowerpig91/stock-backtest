"""
仓位控制系统（重点）

根据 portfolio.target_weight（目标权重）与当前实际权重对比，自动判断该加还是该停：

  实际 - 目标 > over_band      ⚠️ 超配 → 停止主动买入
  实际 < 目标 且 处于机会区     🟢 低仓位机会区 → 优先补仓
  实际 < 目标                   🟡 低配 → 可逢跌补仓
  其余                          🟢 达标

“机会区”复用回撤模块的分区（opportunity / extreme），把“低仓位”和“低估值”叠加，
才是真正值得优先补仓的信号。over_band 来自 strategy_config('allocation')。
"""
from __future__ import annotations

_DEFAULT_OVER_BAND = 5.0  # 超出目标多少个百分点算超配


def _over_band() -> float:
    try:
        from monitor import database as db
        p = db.get_strategy_params("allocation")
        return p.get("over_band", _DEFAULT_OVER_BAND) if p else _DEFAULT_OVER_BAND
    except Exception:  # noqa: BLE001
        return _DEFAULT_OVER_BAND


def evaluate_allocation(asset: dict, targets: list, name_by_code: dict,
                        opportunity_codes: set[str]) -> list[dict]:
    """
    Args:
        asset:            asset_calculator.calculate 的输出（含 total_asset 与 positions）
        targets:          Position 列表（只需 target_weight > 0 的会被评估）
        name_by_code:     {code: 名称}
        opportunity_codes: 当前处于回撤机会/极端区的代码集合

    Returns: 每个有目标权重的标的一条判断
    """
    total = asset.get("total_asset", 0.0)
    mv_by_code = {p["code"]: p["market_value"] for p in asset.get("positions", [])}
    band = _over_band() / 100.0

    out = []
    for pos in targets:
        target = getattr(pos, "target_weight", 0.0) or 0.0
        if target <= 0:
            continue
        code = pos.code
        actual = (mv_by_code.get(code, 0.0) / total) if total > 0 else 0.0
        diff = actual - target

        if diff > band:
            state, emoji, label, action = (
                "over", "⚠️", "超配", "已超目标，停止主动买入")
        elif actual < target and code in opportunity_codes:
            state, emoji, label, action = (
                "under_opportunity", "🟢", "低仓位机会区", "低配 + 回撤机会区，优先补仓")
        elif actual < target:
            state, emoji, label, action = (
                "under", "🟡", "低配", "低于目标，可逢跌补仓")
        else:
            state, emoji, label, action = (
                "balanced", "🟢", "达标", "接近目标，维持")

        out.append({
            "code": code, "name": name_by_code.get(code, code),
            "target": round(target * 100, 1), "actual": round(actual * 100, 1),
            "diff": round(diff * 100, 1),
            "state": state, "emoji": emoji, "label": label, "action": action,
        })
    return out
