"""
报告生成模块（5 维 · 长期配置助手版）

报告结构（面向长期 ETF 投资者）：
  ① 报告头 + 综合结论    ：综合评分、投资状态、5 维定性一览
  ② 估值状态（最重要）    ：PE / PB / 股债收益差 分位
  ③ 市场情绪              ：RSI / 短期动量 / 波动率
  ④ 趋势状态              ：价格结构强弱（明确声明"趋势 ≠ 估值"）
  ⑤ 长期基本面逻辑        ：主题 · 驱动力 · 结论 · 风险
  ⑥ 历史风险 + 压力测试   ：最大回撤、恢复时间、不同熊市情景下的账户浮亏
  ⑦ 定投回测              ：长期投资者的核心回测（优先级高于择时）
  ⑧ 投资建议              ：按投资者类型（定投 / 已有仓位 / 空仓）分层
  ⑨ 择时策略回测（可选）  ：均线策略，仅作辅助参考

设计原则：
  - 估值 > 趋势：不再把"站上年线"当作"长期低风险"
  - 语言非绝对化：给状态与倾向，不给"积极建仓"式命令
  - 让投资者理解风险（回撤/浮亏），而不是只看收益
"""

from datetime import datetime
from pathlib import Path

from config import REPORTS_DIR


# ─────────────────────────── 终端输出 ──────────────────────────────

def print_report(analysis: dict, sma_backtest: dict | None = None) -> None:
    m   = analysis["market"]
    sc  = analysis["scoring"]
    W, sep, line = 62, "═" * 62, "─" * 62

    print(f"\n{sep}")
    print(f"  {analysis['ticker']} — ETF 长期配置分析   [{m['asset_type_display']}]")
    print(f"  报告生成：{m['report_date']}   数据区间：{m['data_start_date']} ~ {m['data_end_date']}")
    print(f"  当前价格：{m['current_price']}")
    print(sep)

    # ① 综合结论
    _section("综合结论", line)
    dims = sc["dimensions"]
    print(f"  综合评分：{sc['composite']} / 100     投资状态：{sc['state']}")
    print(f"  长期配置价值：{dims['allocation_value']}")
    print()
    print(f"  {'维度':<14}{'评价':<12}得分")
    print(f"  {'─'*12}  {'─'*10}  {'─'*4}")
    _dim_row("估值状态",       dims["valuation"], sc["sub_scores"]["valuation"], sc["valuation_available"])
    _dim_row("趋势状态",       dims["trend"],     sc["sub_scores"]["trend"])
    _dim_row("市场情绪",       dims["sentiment"], sc["sub_scores"]["sentiment"])
    _dim_row("长期基本面",     dims["long_term"], sc["sub_scores"]["long_term"])
    _dim_row("历史风险",       dims["risk"],      sc["sub_scores"]["risk"])

    # ② 估值
    _section("① 估值状态（最重要）", line)
    _print_valuation(analysis["valuation"])

    # ③ 情绪
    _section("② 市场情绪", line)
    st = m["short_term"]
    print(f"  情绪评价：{st['emotion']}")
    print(f"  {st['detail']}")

    # ④ 趋势
    _section("③ 趋势状态", line)
    tr = m["trend"]
    print(f"  趋势评价：{tr['label']}")
    print(f"  {m['long_term']['detail']}")
    print(f"  注：{tr['note']}")

    # ⑤ 长期逻辑
    _section("④ 长期基本面逻辑", line)
    _print_logic(analysis["logic"])

    # ⑥ 历史风险 + 压力测试
    _section("⑤ 历史风险与压力测试", line)
    _print_drawdown(analysis["drawdown"])

    # ⑦ 定投回测
    if analysis.get("dca"):
        _section("⑥ 定投回测（长期投资者核心）", line)
        _print_dca(analysis["dca"])

    # ⑧ 投资建议
    _section("⑦ 投资建议（按投资者类型）", line)
    _print_advice(analysis["advice"])

    # ⑨ 择时策略回测（辅助）
    if sma_backtest:
        _section("⑧ 择时策略回测（均线 · 辅助参考）", line)
        _print_sma(sma_backtest)

    print(f"\n{sep}\n")


def _dim_row(name: str, label: str, score: int, available: bool = True) -> None:
    suffix = "" if available else "  (数据缺失·权重已分摊)"
    print(f"  {name:<12}  {label:<10}  {score:>3}{suffix}")


def _print_valuation(v: dict) -> None:
    if not v.get("available"):
        print("  估值数据：暂不可用")
        print(f"  说明：{v['note']}")
        return
    print(f"  估值评价：{v['rating']}    （数据源：{v['source']}，指数：{v['index_name']}）")
    if v.get("pe"):
        pe = v["pe"]
        print(f"  PE  ：当前 {pe['current']}   10年区间 {pe['min']}~{pe['max']}   历史百分位 {pe['percentile']}%")
    if v.get("pb"):
        pb = v["pb"]
        print(f"  PB  ：当前 {pb['current']}   10年区间 {pb['min']}~{pb['max']}   历史百分位 {pb['percentile']}%")
    if v.get("yield_gap"):
        yg = v["yield_gap"]
        print(f"  股债收益差：当前 {yg['current']}   便宜度百分位 {yg['percentile']}%（越高越便宜）")


def _print_logic(logic: dict) -> None:
    print(f"  名称：{logic['name']}    主题：{logic['theme']}")
    print(f"  长期结论：{logic['conclusion']}")
    if logic.get("risk_note"):
        print(f"  [特别提示] {logic['risk_note']}")
    print("  核心驱动：")
    for d in logic["drivers"][:3]:
        print(f"    · {d}")
    print("  主要风险：")
    for r in logic["key_risks"][:3]:
        print(f"    ! {r}")


def _print_drawdown(dd: dict) -> None:
    mdd = dd["max_drawdown"]
    rec = (f"{mdd['recover_months']} 个月" if mdd["recovered"]
           else f"尚未恢复（已 {mdd['recover_months']} 个月）")
    print(f"  历史最大回撤：{mdd['pct']}%")
    print(f"    发生：{mdd['peak_date']} → 见底 {mdd['trough_date']}   恢复用时：{rec}")
    print(f"  当前距历史高点：{dd['current_dd_pct']}%")
    if dd["top_drawdowns"]:
        print("  历史典型深跌：")
        for e in dd["top_drawdowns"]:
            rm = f"{e['recover_months']}个月恢复" if e["recover_months"] is not None else "尚未恢复"
            print(f"    · {e['pct']}%  （{e['peak_date']} → {e['trough_date']}，{rm}）")
    print(f"\n  压力测试（示例本金 {dd['initial_capital']:,.0f}）：")
    for s in dd["stress_test"]:
        print(f"    {s['name']:<12} {s['drop_pct']:>6}%   剩余 {s['remaining']:,.0f}   [{s['kind']}]")


def _print_dca(dca: dict) -> None:
    if dca.get("error"):
        print(f"  定投回测不可用：{dca['error']}")
        return
    print(f"  {dca['start']} ~ {dca['end']}   {dca['frequency']}投入 {dca['amount']:,.0f}")
    print(f"    累计投入：{dca['total_invested']:,.0f}   （共 {dca['num_contributions']} 期）")
    print(f"    当前资产：{dca['final_value']:,.0f}")
    print(f"    收益率  ：{dca['return_pct']:+.1f}%   年化(近似)：{dca['annual_return_pct']:+.1f}%")
    print(f"    最大浮亏：{dca['max_paper_loss_pct']:+.1f}%"
          + (f"（{dca['max_paper_loss_date']}）" if dca['max_paper_loss_date'] else ""))
    print(f"    最长亏损周期：{dca['longest_underwater_months']} 个月")


def _print_advice(a: dict) -> None:
    print(f"  当前状态：{a['state']}（综合 {a['composite']} 分）")
    print()
    for key, who in (("dca", "长期定投者"), ("holder", "已有仓位者"), ("empty", "空仓者")):
        b = a[key]
        print(f"  【{who}】{b['stance']}")
        print(f"     {b['detail']}")
    if a.get("valuation_note"):
        print(f"\n  [估值提示] {a['valuation_note']}")
    print(f"\n  [纪律] {a['discipline_note']}")


def _print_sma(bt: dict) -> None:
    diff = bt["return_pct"] - bt["buy_hold_return_pct"]
    vs   = f"超额 {diff:+.1f}%" if diff >= 0 else f"落后 {diff:.1f}%"
    print(f"  区间：{bt['start']} ~ {bt['end']}")
    print(f"  均线策略：{bt['return_pct']:+.1f}%（年化 {bt['annual_return_pct']:+.1f}%）"
          f"  买入持有：{bt['buy_hold_return_pct']:+.1f}% → {vs}")
    print(f"  最大回撤：{bt['max_drawdown_pct']:.1f}%   交易次数：{bt['num_trades']}")
    if diff < -30:
        print("  [解读] 择时策略跑输买入持有，长期投资者更宜坚持定投/持有，而非频繁进出。")


def _section(title: str, line: str) -> None:
    print(f"\n{line}")
    print(f"  {title}")
    print(line)


# ─────────────────────────── Markdown 报告 ─────────────────────────

def save_report_markdown(analysis: dict, sma_backtest: dict | None = None) -> Path:
    """生成 Markdown 报告：reports/{ticker}_report.md"""
    m   = analysis["market"]
    sc  = analysis["scoring"]
    v   = analysis["valuation"]
    dd  = analysis["drawdown"]
    lg  = analysis["logic"]
    ad  = analysis["advice"]
    dca = analysis.get("dca")
    now = f"{m['report_date']} {datetime.now().strftime('%H:%M')}"
    dims = sc["dimensions"]

    dim_rows = "\n".join([
        _md_dim("估值状态",   dims["valuation"], sc["sub_scores"]["valuation"], sc["valuation_available"]),
        _md_dim("趋势状态",   dims["trend"],     sc["sub_scores"]["trend"]),
        _md_dim("市场情绪",   dims["sentiment"], sc["sub_scores"]["sentiment"]),
        _md_dim("长期基本面", dims["long_term"], sc["sub_scores"]["long_term"]),
        _md_dim("历史风险",   dims["risk"],      sc["sub_scores"]["risk"]),
    ])

    drivers_md = "\n".join(f"- {d}" for d in lg["drivers"])
    risks_md   = "\n".join(f"- {r}" for r in lg["key_risks"])

    content = f"""\
# {analysis['ticker']} — ETF 长期配置分析报告

> **报告生成**：{now}
> **数据区间**：{m['data_start_date']} ~ {m['data_end_date']}
> **资产类型**：{m['asset_type_display']}
> **当前价格**：{m['current_price']}

---

## 综合结论

| 项目 | 结果 |
|------|------|
| **综合评分** | **{sc['composite']} / 100** |
| **投资状态** | {sc['state']} |
| **长期配置价值** | {dims['allocation_value']} |

| 维度 | 评价 | 得分 |
|------|------|------|
{dim_rows}

> 评分口径：分越高 = 当前越适合长期投入。估值权重最高（0.30）；
> 若估值数据缺失，其权重会自动分摊到其余维度。

---

## ① 估值状态（最重要）

{_md_valuation(v)}

---

## ② 市场情绪

- **情绪评价**：{m['short_term']['emotion']}
- {m['short_term']['detail']}

| 指标 | 数值 | 状态 |
|------|------|------|
| RSI(14) | {m['short_term']['rsi']} | {m['short_term']['rsi_label']} |
| 20日涨跌幅 | {m['short_term']['return_20d_pct']:+.1f}% | {m['short_term']['mom_label']} |
| 20日年化波动率 | {m['short_term']['vol_pct']:.1f}% | {m['short_term']['vol_label']} |

---

## ③ 趋势状态

- **趋势评价**：{m['trend']['label']}
- {m['long_term']['detail']}

> {m['trend']['note']}

---

## ④ 长期基本面逻辑

**{lg['name']}** ｜ 主题：{lg['theme']}

{lg.get('description', '')}

**核心驱动力**
{drivers_md}

**长期逻辑**

{lg['long_term_thesis']}

> **长期结论**：{lg['conclusion']}
{_md_risk_note(lg)}
**主要风险**
{risks_md}

**适合人群**：{lg.get('suitable_for', '请根据个人风险偏好判断')}

---

## ⑤ 历史风险与压力测试

{_md_drawdown(dd)}

---

{_md_dca(dca)}

## ⑦ 投资建议（按投资者类型）

**当前状态：{ad['state']}（综合 {ad['composite']} 分）**

| 投资者类型 | 建议 | 说明 |
|-----------|------|------|
| 长期定投者 | {ad['dca']['stance']} | {ad['dca']['detail']} |
| 已有仓位者 | {ad['holder']['stance']} | {ad['holder']['detail']} |
| 空仓者 | {ad['empty']['stance']} | {ad['empty']['detail']} |
{_md_valuation_note(ad)}
> **纪律提醒**：{ad['discipline_note']}

{_md_sma(sma_backtest)}
---

*本报告基于历史数据统计分析，不构成投资建议。长期投资有风险，请结合个人情况理性决策。*
"""

    md_path = REPORTS_DIR / f"{analysis['ticker']}_report.md"
    md_path.write_text(content, encoding="utf-8")
    print(f"[报告] Markdown 报告已保存：{md_path}")
    return md_path


# ─────────────────────── Markdown 局部渲染 ─────────────────────────

def _md_dim(name: str, label: str, score: int, available: bool = True) -> str:
    note = "" if available else " （数据缺失·权重已分摊）"
    return f"| {name} | {label}{note} | {score} |"


def _md_valuation(v: dict) -> str:
    if not v.get("available"):
        return f"> 估值数据暂不可用。\n>\n> {v['note']}"
    lines = [f"**估值评价：{v['rating']}**　（数据源：{v['source']}，指数：{v['index_name']}）", "",
             "| 指标 | 当前 | 10年区间 | 历史百分位 |", "|------|------|---------|-----------|"]
    if v.get("pe"):
        pe = v["pe"]
        lines.append(f"| PE | {pe['current']} | {pe['min']} ~ {pe['max']} | {pe['percentile']}% |")
    if v.get("pb"):
        pb = v["pb"]
        lines.append(f"| PB | {pb['current']} | {pb['min']} ~ {pb['max']} | {pb['percentile']}% |")
    if v.get("yield_gap"):
        yg = v["yield_gap"]
        lines.append(f"| 股债收益差 | {yg['current']} | — | 便宜度 {yg['percentile']}% |")
    return "\n".join(lines)


def _md_drawdown(dd: dict) -> str:
    mdd = dd["max_drawdown"]
    rec = f"{mdd['recover_months']} 个月" if mdd["recovered"] else f"尚未恢复（已 {mdd['recover_months']} 个月）"
    lines = [
        "**历史最大回撤**", "",
        f"- 最大跌幅：**{mdd['pct']}%**",
        f"- 发生时间：{mdd['peak_date']} → 见底 {mdd['trough_date']}",
        f"- 恢复用时：{rec}",
        f"- 当前距历史高点：{dd['current_dd_pct']}%",
    ]
    if dd["top_drawdowns"]:
        lines += ["", "**历史典型深跌**", ""]
        for e in dd["top_drawdowns"]:
            rm = f"{e['recover_months']} 个月恢复" if e["recover_months"] is not None else "尚未恢复"
            lines.append(f"- {e['pct']}%（{e['peak_date']} → {e['trough_date']}，{rm}）")
    lines += ["", f"**压力测试**（示例本金 {dd['initial_capital']:,.0f}）", "",
              "| 情景 | 跌幅 | 剩余资产 | 类型 |", "|------|------|---------|------|"]
    for s in dd["stress_test"]:
        lines.append(f"| {s['name']} | {s['drop_pct']}% | {s['remaining']:,.0f} | {s['kind']} |")
    return "\n".join(lines)


def _md_dca(dca: dict | None) -> str:
    if not dca:
        return ""
    if dca.get("error"):
        return f"## ⑥ 定投回测\n\n> 定投回测不可用：{dca['error']}\n\n---\n"
    return f"""## ⑥ 定投回测（长期投资者核心）

> {dca['start']} ~ {dca['end']}，{dca['frequency']}投入 {dca['amount']:,.0f}

| 指标 | 数值 |
|------|------|
| 累计投入 | {dca['total_invested']:,.0f}（共 {dca['num_contributions']} 期） |
| 当前资产 | {dca['final_value']:,.0f} |
| 收益率 | {dca['return_pct']:+.1f}% |
| 年化收益率（近似） | {dca['annual_return_pct']:+.1f}% |
| 最大浮亏 | {dca['max_paper_loss_pct']:+.1f}% |
| 最长亏损周期 | {dca['longest_underwater_months']} 个月 |

---
"""


def _md_risk_note(lg: dict) -> str:
    return f"\n> **特别提示**：{lg['risk_note']}\n" if lg.get("risk_note") else ""


def _md_valuation_note(ad: dict) -> str:
    return f"\n> **估值提示**：{ad['valuation_note']}\n" if ad.get("valuation_note") else ""


def _md_sma(bt: dict | None) -> str:
    if not bt:
        return ""
    diff = bt["return_pct"] - bt["buy_hold_return_pct"]
    vs = f"超额 {diff:+.1f}%" if diff >= 0 else f"落后 {diff:.1f}%"
    extra = ("\n> 择时策略跑输买入持有，长期投资者更宜坚持定投/持有。" if diff < -30 else "")
    return f"""## ⑧ 择时策略回测（均线 · 辅助参考）

> 仅作参考，非核心分析内容。

| 指标 | 数值 |
|------|------|
| 回测区间 | {bt['start']} ~ {bt['end']} |
| 均线策略收益 | {bt['return_pct']:+.1f}%（年化 {bt['annual_return_pct']:+.1f}%） |
| 买入持有收益 | {bt['buy_hold_return_pct']:+.1f}% |
| 策略 vs 持有 | **{vs}** |
| 最大回撤 | {bt['max_drawdown_pct']:.1f}% |
| 交易次数 | {bt['num_trades']} |
{extra}
"""
