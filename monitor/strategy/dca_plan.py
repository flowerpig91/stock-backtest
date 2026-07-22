"""
定投计划管理

读取 investment_plan（code / frequency / normal_amount / boost_ratio），结合当前回撤区，
每天给出“本周该投多少”：

  正常区 / 关注区   → 常规金额
  机会区 / 极端区   → 常规金额 × boost_ratio（触发加码）

只输出结论金额，不需要用户自己判断。加码依据复用回撤模块的 zone。
"""
from __future__ import annotations

_DEFAULT_MULTIPLIERS = {
    "normal": 1.0, "watch": 1.3, "opportunity": 1.7, "extreme": 2.0,
}


def _multipliers() -> dict[str, float]:
    from monitor import database as db
    configured = db.get_strategy_params("investment_rule")
    return {
        zone: configured.get(f"{zone}_multiplier", default)
        for zone, default in _DEFAULT_MULTIPLIERS.items()
    }


def build_plan(zone_by_code: dict[str, str], name_by_code: dict[str, str]) -> list[dict]:
    """
    Args:
        zone_by_code:  {code: 回撤 zone}（normal/watch/opportunity/extreme）
        name_by_code:  {code: 名称}

    Returns: 每个有定投计划的标的一条 {code, name, frequency, normal, amount, boosted, reason}
    """
    from monitor import database as db

    out = []
    multipliers = _multipliers()
    for plan in db.get_investment_plans():
        code = plan["code"]
        normal = plan["normal_amount"] or 0.0
        if normal <= 0:
            continue
        zone = zone_by_code.get(code, "normal")
        multiplier = max(1.0, multipliers.get(zone, 1.0))
        amount = round(normal * multiplier, 0)
        boosted = multiplier > 1.0
        zone_label = {"normal": "正常区", "watch": "关注区",
                      "opportunity": "机会区", "extreme": "极端区"}.get(zone, zone)
        reason = (f"进入{zone_label}，按规则定投 ×{multiplier:g}"
                  if boosted else "正常投入")

        out.append({
            "code": code, "name": name_by_code.get(code, code),
            "frequency": plan["frequency"], "normal": normal,
            "amount": amount, "multiplier": multiplier,
            "boosted": boosted, "reason": reason,
        })
    return out
