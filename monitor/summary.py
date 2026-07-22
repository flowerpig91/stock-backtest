"""
今日行动摘要 —「定投自动化哨兵报告」

打开第一屏就知道今天该干什么。程序按规则给结论，不让用户自己分析一堆指标。

版式：
  资金总览（真实持仓 + 现金防线）
  今日指令（信号自动汇总）
  1. 核心风控（溢价与回撤）
  2. 仓位与纪律（仓位控制 + 追高/恐慌机会）
  3. 本周定投计划（正常 / 加码）
  4. 规则触发预警（距加仓/停手点还差多少）
  5. 长线复利锚定（Phase 3 待接入）
"""
from __future__ import annotations

from monitor.config import DRAWDOWN_ZONES, PREMIUM_RULES

_WIDTH = 64
_RED_PREMIUM = PREMIUM_RULES["red"]["max"]


def build_summary(scan_result: dict) -> str:
    items = scan_result["items"]
    signals = scan_result["signals"]
    asset = scan_result.get("asset") or {}
    cash = scan_result.get("cash") or {}
    cash_plan = scan_result.get("cash_plan") or {}
    alloc = scan_result.get("allocation") or []
    plan = scan_result.get("dca_plan") or []
    discipline_stats = scan_result.get("discipline") or {}

    L: list[str] = []
    L.append("=" * _WIDTH)
    L.append(f"🛡️  你的定投自动化哨兵报告   {scan_result['as_of']}")
    L.append("=" * _WIDTH)

    L.append(_overview_line(asset, cash))
    if cash_plan.get("status") and cash_plan["status"] != "unconfigured":
        L.append(f"【现金流计划】{cash_plan['emoji']}{cash_plan['label']} — {cash_plan['action']}")
    L.append(f"【今日指令】{_today_instruction(signals)}")
    L.append("")

    L.append("--- 1. 核心风控（溢价与回撤）---")
    for it in items:
        L.append(_risk_line(it))
    L.append("")

    L.append("--- 2. 仓位与纪律 ---")
    L.extend(_position_discipline(items, alloc))
    L.append("")

    L.append("--- 3. 本周定投计划 ---")
    L.extend(_plan_lines(plan))
    L.append("")

    L.append("--- 4. 投资纪律（年初至今）---")
    L.extend(_discipline_lines(discipline_stats))
    L.append("")

    L.append("--- 5. 规则触发预警 ---")
    warns = [w for it in items for w in _trigger_warnings(it)]
    L.extend(warns or ["• 暂无临近触发点，保持现有节奏。"])
    L.append("")

    L.append("--- 6. 长线复利锚定 ---")
    L.extend(_wealth_lines())

    L.append("=" * _WIDTH)
    return "\n".join(L)


# ─────────────────────── 各段渲染 ───────────────────────────────────

def _overview_line(asset: dict, cash: dict) -> str:
    total = asset.get("total_asset", 0) or 0
    if total <= 0:
        return "【资金总览】未录入持仓/资金（用 position_service 记账入金后显示）"
    ratio = asset.get("equity_ratio", 0) * 100
    cash_ratio = 100 - ratio
    cd = f" {cash.get('emoji','')}{cash.get('label','')}" if cash.get("label") else ""
    pl = asset.get("total_profit_loss", 0)
    return (f"【资金总览】总资产 {total:,.0f} | 股票 {asset.get('stock_value',0):,.0f}"
            f"（{ratio:.1f}%）| 现金 {asset.get('cash',0):,.0f}（{cash_ratio:.1f}%）"
            f"{cd} | 浮盈 {pl:+,.0f}")


def _today_instruction(signals: list[dict]) -> str:
    if not signals:
        return "🟢 全局无异常，无须手动操作，按既定计划定投即可。"
    crit = [s for s in signals if s.get("notify_level") == "CRITICAL"]
    head = "🚨 有需要立即处理的信号！" if crit else "🟡 有需要关注的信号。"
    names = list(dict.fromkeys(s["name"] for s in signals))
    return f"{head} 涉及：{'、'.join(names)}（详见下方）。"


def _risk_line(it: dict) -> str:
    name, code = it["name"], it["code"]
    dd = it["drawdown"]

    if it["qdii"] and it["premium"]:
        p = it["premium"]
        prem = "—" if p["premium_pct"] is None else f"{p['premium_pct']:+.2f}%"
        prem_seg = f"溢价率 {prem}（{p['emoji']}{p['label']}）"
    else:
        prem_seg = "溢价率 —（非跨境，无溢价）"

    if dd.get("error"):
        dd_seg = f"回撤数据不可用（{dd['error']}）"
    else:
        hint = f"  → {dd['action']}" if dd["zone"] != "normal" else ""
        rsi = it.get("rsi")
        rsi_seg = f" RSI {rsi}" if rsi is not None else ""
        dd_seg = f"距 52周高点 {dd['pct_from_high']:+.1f}%（{dd['emoji']}{dd['label']}）{rsi_seg}{hint}"

    return f"• {name}({code})：{prem_seg} | {dd_seg}"


def _position_discipline(items: list[dict], alloc: list[dict]) -> list[str]:
    out: list[str] = []
    for a in alloc:
        completion = a.get("target_completion_ratio")
        completion_text = f"{completion * 100:.1f}%" if completion is not None else "—"
        out.append(
            f"• {a['emoji']} {a['name']}({a['code']}) 当前结构 {a['actual']}% / "
            f"内部目标 {a['target']}%；最终目标完成率 {completion_text}"
            f"（{a['target_progress_label']}）— {a['action']}")
    for it in items:
        d = it["discipline"]
        if d["state"] in ("chase_high", "panic_opportunity"):
            out.append(f"• {d['emoji']} {it['name']}({it['code']}) {d['label']}"
                       f"（RSI {d['rsi']}）— {d['action']}")
    if not out:
        out.append("• 未设目标权重、且无追高/恐慌信号。（用 database.set_asset_allocation 设目标仓位）")
    return out


def _wealth_lines() -> list[str]:
    """哨兵报告里只放最能支撑"坚持下去"的两条：10年后中性预期 + 下一个里程碑。
    完整的三档曲线/熊市模拟走 `python monitor.py --wealth`，日报不铺开。"""
    from monitor import wealth_projection as wp

    current = wp.current_asset()
    monthly = wp.monthly_invest()
    if current <= 0 and monthly <= 0:
        return ["• 尚未录入资产与定投计划，复利预测不可用。"]

    rate = wp.return_scenarios()["normal"]
    ten_year = wp.future_value(current, monthly, rate, 10)
    out = [f"• 按当前节奏（月投 {monthly:,.0f}、年化 {rate*100:.0f}%），10 年后约 {ten_year:,.0f}"]

    nxt = next((m for m in wp.find_milestone_years(current, monthly, rate)
                if not m["reached"] and m["year"]), None)
    if nxt:
        out.append(f"• 下一个里程碑 {nxt['target']/10000:.0f}万：预计 {nxt['year']} 年"
                   f"（{nxt['years_from_now']} 年后）")
    out.append(f"• {wp.DISCLAIMER}")
    return out


def _discipline_lines(d: dict) -> list[str]:
    if not d or not d.get("total"):
        return ["• 纪律统计不可用。"]
    from monitor.discipline import format_discipline
    return format_discipline(d).split("\n")


def _plan_lines(plan: list[dict]) -> list[str]:
    if not plan:
        return ["• 暂无定投计划（investment_plan 表为空）。"]
    out = []
    for p in plan:
        flag = "🔴加码" if p["boosted"] else "🟢正常"
        out.append(f"• {p['name']}({p['code']}) {p['frequency']} {flag}：{p['amount']:,.0f} 元"
                   + (f"（常规 {p['normal']:,.0f} → {p['reason']}）" if p["boosted"] else ""))
    return out


def _trigger_warnings(it: dict) -> list[str]:
    out: list[str] = []
    name, code = it["name"], it["code"]

    dd = it["drawdown"]
    if not dd.get("error"):
        nxt = _next_drawdown_trigger(dd["pct_from_high"])
        if nxt:
            label, gap = nxt
            out.append(f"• {name}({code}) 距离触发【{label}】还差：{gap:+.1f}%")

    if it["qdii"] and it["premium"] and it["premium"]["premium_pct"] is not None:
        pp = it["premium"]["premium_pct"]
        if pp < _RED_PREMIUM:
            gap = _RED_PREMIUM - pp
            out.append(f"• {name}({code}) 距离触发【禁止场内追买(溢价>{_RED_PREMIUM}%)】还差：{gap:.1f}%")

    return out


def _next_drawdown_trigger(pct_from_high: float):
    for i, (low, high, key, emoji, label, mult, action) in enumerate(DRAWDOWN_ZONES):
        if low < pct_from_high <= high:
            if i + 1 >= len(DRAWDOWN_ZONES):
                return None
            next_label = DRAWDOWN_ZONES[i + 1][4]
            gap = low - pct_from_high
            return (f"{next_label}加仓点", gap)
    return None
