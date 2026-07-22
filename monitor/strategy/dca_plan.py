"""
定投计划管理

读取 investment_plan（code / frequency / normal_amount / boost_ratio），结合当前回撤区，
每天给出“本周该投多少”：

  正常区 / 关注区   → 常规金额
  机会区 / 极端区   → 常规金额 × boost_ratio（触发加码）

只输出结论金额，不需要用户自己判断。加码依据复用回撤模块的 zone。
"""
from __future__ import annotations

# 触发加码的回撤区
_BOOST_ZONES = {"opportunity", "extreme"}


def build_plan(zone_by_code: dict[str, str], name_by_code: dict[str, str]) -> list[dict]:
    """
    Args:
        zone_by_code:  {code: 回撤 zone}（normal/watch/opportunity/extreme）
        name_by_code:  {code: 名称}

    Returns: 每个有定投计划的标的一条 {code, name, frequency, normal, amount, boosted, reason}
    """
    from monitor import database as db

    out = []
    for plan in db.get_investment_plans():
        code = plan["code"]
        normal = plan["normal_amount"] or 0.0
        if normal <= 0:
            continue
        boost = plan["boost_ratio"] or 1.0
        zone = zone_by_code.get(code, "normal")

        if zone in _BOOST_ZONES:
            amount = round(normal * boost, 0)
            boosted = True
            reason = f"进入{'机会区' if zone == 'opportunity' else '极端区'}，加码 ×{boost:g}"
        else:
            amount = round(normal, 0)
            boosted = False
            reason = "正常投入"

        out.append({
            "code": code, "name": name_by_code.get(code, code),
            "frequency": plan["frequency"], "normal": normal,
            "amount": amount, "boosted": boosted, "reason": reason,
        })
    return out
