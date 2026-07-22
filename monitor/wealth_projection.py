"""
长期财富规划（模块6，V1.5）—— 复利预测 / 财富里程碑 / 本金vs复利 / 熊市心理模拟

目的是**强化长期投资纪律和信心，不是预测市场**。这个模块做的是诚实的复利数学，
不是"暴富预测大屏"：三档收益率只是历史长期平均区间的参考值，页面和文本输出都
强制带上"不构成收益承诺"的说明。真正的用途是在市场大跌、心里发慌的时候，给一个
"这在数学上是正常波动"的参照，帮人熬过去。

**不建表，预测结果不落库**：输入全部来自已有事实表——
  current_asset  ← 按数据库中最新价格计算的持仓市值 + 当前现金
  monthly_invest ← investment_plan（排除 disabled）按频率折算的月度合计
  annual_return  ← strategy_config('wealth', 'return_*') 三档
预测本身会过时，把"昨天算出的预测"存进数据库反而是更大的数据陈旧风险，
不如每次都用最新数据现算。
"""
from __future__ import annotations

from datetime import date as _date

from monitor.config import WEALTH_MILESTONES

# 计算年限上限：找不到里程碑时不无限循环下去
_MAX_YEARS = 50

DISCLAIMER = "基于历史平均收益率假设的数学推演，不构成投资建议或收益承诺。"

# 历史回撤-恢复周期参考：静态常量，不是实时数据、更不是预测。
# 只用于让人对"这种程度的下跌历史上大概多久回来"有个量级概念。
# 覆盖 -20% ~ -50% 各个档位，避免不同模拟幅度都匹配到同一条参考。
BEAR_MARKET_REFERENCE = [
    {"event": "2018 中美贸易摩擦", "drawdown_pct": -20,
     "recovery_note": "美股当年四季度快速回撤，次年上半年即收复"},
    {"event": "2022 加息熊市", "drawdown_pct": -25,
     "recovery_note": "纳指全年大幅回撤，约 1.5~2 年回到前高"},
    {"event": "2020 疫情冲击", "drawdown_pct": -35,
     "recovery_note": "全球主要市场数月内恢复，反弹速度历史罕见"},
    {"event": "2015 A股股灾", "drawdown_pct": -40,
     "recovery_note": "沪深300 约 2 年左右恢复"},
    {"event": "2008 全球金融危机", "drawdown_pct": -50,
     "recovery_note": "主要市场大致 1~2 年触底，完整回到前高更久"},
]


# ─────────────────────────── 输入（读已有事实表）─────────────────────

def current_asset() -> float:
    """当前总资产：与首页共用已落库最新价格的计算口径，不发实时行情请求。"""
    from monitor.portfolio.asset_calculator import calculate_from_stored_prices

    return float(calculate_from_stored_prices()["total_asset"])


def monthly_invest() -> float:
    """月度计划投入：investment_plan 按频率折算求和，排除 disabled 的计划。
    weekly 按 52/12 折算成月，不用 4 周——一年 52 周不是 48 周，用 4 会低估约 8%。"""
    from monitor import database as db

    total = 0.0
    for p in db.get_investment_plans():
        if p.get("status") == "disabled":
            continue
        amount = p.get("normal_amount") or 0.0
        total += amount * (52 / 12) if p.get("frequency") == "weekly" else amount
    return round(total, 2)


def return_scenarios() -> dict[str, float]:
    """三档年化收益率假设，来自 strategy_config('wealth')，读不到时用默认值。"""
    defaults = {"conservative": 0.05, "normal": 0.07, "optimistic": 0.10}
    try:
        from monitor import database as db
        p = db.get_strategy_params("wealth")
        if p:
            return {
                "conservative": p.get("return_conservative", defaults["conservative"]),
                "normal":       p.get("return_normal",       defaults["normal"]),
                "optimistic":   p.get("return_optimistic",   defaults["optimistic"]),
            }
    except Exception:  # noqa: BLE001
        pass
    return defaults


# ─────────────────────────── 复利计算 ──────────────────────────────

def future_value(current: float, monthly: float, annual_return: float,
                 years: float) -> float:
    """
    月度定投的未来值。月利率 i = annual_return/12，月数 n = years*12：

        FV = current × (1+i)^n + monthly × [((1+i)^n − 1) / i]

    i=0（收益率设为0）时退化为 current + monthly×n，不做除零。
    """
    n = int(round(years * 12))
    i = annual_return / 12
    if i == 0:
        return round(current + monthly * n, 2)
    growth = (1 + i) ** n
    return round(current * growth + monthly * (growth - 1) / i, 2)


def project(current: float, monthly: float, annual_return: float,
            years: int) -> list[dict]:
    """逐年计算未来资产，返回 [{"year": 2027, "years_from_now": 1, "amount": ...}, ...]。"""
    this_year = _date.today().year
    return [
        {"year": this_year + y, "years_from_now": y,
         "amount": future_value(current, monthly, annual_return, y)}
        for y in range(1, years + 1)
    ]


def project_scenarios(current: float | None = None, monthly: float | None = None,
                      years: int = 10) -> dict:
    """
    保守/中性/乐观三档复利曲线。current/monthly 传 None 时自动从数据库取当前值。

    Returns:
        {"current_asset", "monthly_invest", "years", "returns": {...},
         "scenarios": {"conservative": [...], "normal": [...], "optimistic": [...]},
         "disclaimer"}
    """
    current = current_asset() if current is None else current
    monthly = monthly_invest() if monthly is None else monthly
    rates = return_scenarios()

    return {
        "current_asset": current, "monthly_invest": monthly, "years": years,
        "returns": rates,
        "scenarios": {k: project(current, monthly, r, years) for k, r in rates.items()},
        "disclaimer": DISCLAIMER,
    }


def find_milestone_years(current: float | None = None, monthly: float | None = None,
                         annual_return: float | None = None,
                         milestones: list[float] | None = None) -> list[dict]:
    """
    每个里程碑金额预计达成的年份。资产在"持续定投 + 正收益率"下单调递增，
    逐年推进找首次超过即可，不需要解方程。

    超出 _MAX_YEARS 仍未达到的返回 year=None（前端显示"—"，不硬凑一个数字）。
    """
    current = current_asset() if current is None else current
    monthly = monthly_invest() if monthly is None else monthly
    annual_return = return_scenarios()["normal"] if annual_return is None else annual_return
    milestones = milestones or WEALTH_MILESTONES

    this_year = _date.today().year
    out = []
    for target in sorted(milestones):
        if current >= target:
            out.append({"target": target, "year": this_year, "years_from_now": 0,
                        "reached": True})
            continue
        hit = None
        for y in range(1, _MAX_YEARS + 1):
            if future_value(current, monthly, annual_return, y) >= target:
                hit = y
                break
        out.append({
            "target": target,
            "year": this_year + hit if hit else None,
            "years_from_now": hit,
            "reached": False,
        })
    return out


def principal_vs_growth(current: float | None = None, monthly: float | None = None,
                        annual_return: float | None = None, years: int = 10) -> dict:
    """
    拆解未来资产里"自己投入的钱"和"钱生的钱"各占多少，强化
    "越往后复利占比越高，越不该半途而废"这个认知。

        principal = 当前资产 + 后续累计投入（current + monthly×12×years）
        growth    = 未来资产 − principal
    """
    current = current_asset() if current is None else current
    monthly = monthly_invest() if monthly is None else monthly
    annual_return = return_scenarios()["normal"] if annual_return is None else annual_return

    total = future_value(current, monthly, annual_return, years)
    principal = round(current + monthly * 12 * years, 2)
    growth = round(total - principal, 2)
    return {
        "years": years, "annual_return": annual_return,
        "total": total, "principal": principal, "growth": growth,
        "growth_ratio": round(growth / total, 4) if total > 0 else 0.0,
        "disclaimer": DISCLAIMER,
    }


# ─────────────────────────── 熊市心理模拟 ───────────────────────────

def bear_market_simulation(current: float | None = None,
                           drawdown_pcts: tuple[float, ...] = (-20, -35, -45)) -> dict:
    """
    模拟几档极端回撤下资产会变成多少，附最接近幅度的历史恢复周期参考。

    目的明确写在返回值里：让人在真正遇到大跌**之前**先在数字上适应一次，
    减少真跌下来时慌乱操作的概率。这不是预测市场，只是乘法 + 历史常识。
    """
    current = current_asset() if current is None else current

    scenarios = []
    for pct in drawdown_pcts:
        ref = min(BEAR_MARKET_REFERENCE,
                  key=lambda r: abs(r["drawdown_pct"] - pct))
        scenarios.append({
            "drawdown_pct": pct,
            "asset_after": round(current * (1 + pct / 100), 2),
            "loss": round(current * pct / 100, 2),
            "reference_event": ref["event"],
            "reference_note": ref["recovery_note"],
        })

    return {
        "current_asset": current, "scenarios": scenarios,
        "purpose": "提前在数字上适应波动，避免真正下跌时慌乱操作。不是市场预测。",
    }


# ─────────────────────────── 汇总 ──────────────────────────────────

def build_wealth_plan(years: int = 10, milestones: list[float] | None = None) -> dict:
    """财富规划页/CLI 用的一次性汇总，全部现算不落库。"""
    current = current_asset()
    monthly = monthly_invest()
    normal_rate = return_scenarios()["normal"]

    return {
        "as_of": _date.today().strftime("%Y-%m-%d"),
        "projection": project_scenarios(current, monthly, years),
        "milestones": find_milestone_years(current, monthly, normal_rate, milestones),
        "principal_vs_growth": principal_vs_growth(current, monthly, normal_rate, years),
        "bear_market": bear_market_simulation(current),
        "disclaimer": DISCLAIMER,
    }


# ─────────────────────────── 文本输出 ──────────────────────────────

def format_wealth_plan(w: dict) -> str:
    p = w["projection"]
    L = ["=" * 48, f"📈 长期财富规划   {w['as_of']}", "=" * 48, ""]

    L.append(f"当前资产：{p['current_asset']:,.0f}    每月计划投入：{p['monthly_invest']:,.0f}")
    L.append("")

    years = p["years"]
    L.append(f"--- {years} 年后（三档情景）---")
    for key, label in (("conservative", "保守"), ("normal", "中性"), ("optimistic", "乐观")):
        rate = p["returns"][key] * 100
        final = p["scenarios"][key][-1]["amount"]
        L.append(f"  {label}（年化 {rate:.0f}%）：{final:,.0f}")
    L.append("")

    L.append("--- 财富里程碑（按中性情景）---")
    for m in w["milestones"]:
        target_txt = f"{m['target']/10000:.0f}万"
        if m["reached"]:
            L.append(f"  {target_txt}：✅ 已达成")
        elif m["year"]:
            L.append(f"  {target_txt}：预计 {m['year']} 年（{m['years_from_now']} 年后）")
        else:
            L.append(f"  {target_txt}：{_MAX_YEARS} 年内按当前节奏无法达成")
    L.append("")

    g = w["principal_vs_growth"]
    L.append(f"--- {g['years']} 年后构成（按中性情景）---")
    L.append(f"  总资产：{g['total']:,.0f}")
    L.append(f"  其中本金：{g['principal']:,.0f}    投资收益：{g['growth']:,.0f}"
             f"（占 {g['growth_ratio']*100:.0f}%）")
    L.append("")

    b = w["bear_market"]
    L.append("--- 熊市心理模拟（提前适应波动）---")
    for s in b["scenarios"]:
        L.append(f"  若下跌 {s['drawdown_pct']}%：资产变为 {s['asset_after']:,.0f}"
                 f"（{s['loss']:+,.0f}）")
        L.append(f"    历史参考 · {s['reference_event']}：{s['reference_note']}")
    L.append("")

    L.append(f"⚠️ {w['disclaimer']}")
    L.append("=" * 48)
    return "\n".join(L)
