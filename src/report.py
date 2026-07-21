"""
报告生成模块（多周期 · 资产感知版）

报告结构：
  ① 报告头         ：资产名称、类型、时间信息、当前价格
  ② 多周期视图     ：短期 / 中期 / 长期三行汇总表
  ③ 风险评估       ：短期风险 + 长期风险（两个维度，分别说明）
  ④ 持仓者建议     ：已持有该资产的人该怎么做
  ⑤ 空仓者建议     ：还没有仓位想入场的人该怎么做
  ⑥ 长期逻辑       ：ETF主题 · 驱动力 · 结论 · 风险
  ⑦ 回测参考       ：辅助数据，不再是核心

设计原则：
  - 读起来像"投资顾问分析报告"，不像"量化交易信号"
  - 持仓者和空仓者看到不同的建议（场景区分是核心）
  - 短期过热 ≠ 建议减仓（这是最重要的修正）
"""

from datetime import datetime
from pathlib import Path

from config import REPORTS_DIR


# ─────────────────────────── 终端输出 ──────────────────────────────

def print_risk_report(
    ticker:  str,
    market:  dict,
    advice:  dict,
    logic:   dict,
    backtest: dict | None = None,
) -> None:
    W    = 60
    sep  = "═" * W
    line = "─" * W

    print(f"\n{sep}")
    print(f"  {ticker} — ETF 风险分析报告   [{market['asset_type_display']}]")
    print(f"  报告生成：{market['report_date']}")
    print(f"  数据区间：{market['data_start_date']} ~ {market['data_end_date']}")
    print(f"  当前价格：${market['current_price']:.2f}")
    print(sep)

    # ── ① 多周期视图 ──
    _section("多周期市场视图", line)
    _print_timeframe_table(market["timeframe_summary"])

    # ── ② 风险评估 ──
    _section("风险评估", line)
    _print_risk(market, advice, ticker)

    # ── ③ 持仓者建议 ──
    _section("持仓者建议（已持有该资产）", line)
    _print_advice_block(advice["holder"])

    # ── ④ 空仓者建议 ──
    _section("空仓者建议（尚未持有）", line)
    _print_advice_block(advice["empty"])

    # ── ⑤ 长期逻辑 ──
    _section("长期投资逻辑", line)
    _print_logic(logic)

    # ── ⑥ 回测参考（可选） ──
    if backtest:
        _section("回测参考（均线策略 · 辅助数据）", line)
        _print_backtest(backtest)

    print(f"\n{sep}\n")


def _print_timeframe_table(summary: list[dict]) -> None:
    """打印三行多周期汇总表"""
    labels = {"低": "低", "中": "中", "高": "高", "—": "—"}
    print(f"  {'周期':<14}  {'关注点':<8}  {'状态':<10}  {'风险':<4}  说明")
    print(f"  {'─'*14}  {'─'*8}  {'─'*10}  {'─'*4}  {'─'*24}")
    for row in summary:
        print(f"  {row['period']:<14}  {row['focus']:<8}  {row['label']:<10}  "
              f"{labels.get(row['risk'], row['risk']):<4}  {row['detail']}")


def _print_risk(market: dict, advice: dict, ticker: str) -> None:
    st = market["short_term"]
    lt = market["long_term"]

    # 短期风险
    short_icon = {"低": "✓", "中": "△", "高": "✕"}.get(advice["short_risk"], "?")
    long_icon  = {"低": "✓", "中": "△", "高": "✕"}.get(advice["long_risk"],  "?")

    print(f"  短期风险（追高风险）：{short_icon} {advice['short_risk']}")
    print(f"    {st['detail']}")
    print()
    print(f"  长期风险（趋势风险）：{long_icon} {advice['long_risk']}")
    print(f"    {lt['detail']}")

    # 特殊资产风险提示（如政策周期影响导致历史指标失真）
    if lt.get("risk_note"):
        print()
        print(f"  [特别提示] {lt['risk_note']}")

    # 组合解读
    combo = (advice["long_risk"], advice["short_risk"])
    interp = _risk_combo_interpretation(combo, ticker, market["asset_type_display"])
    if interp:
        print(f"\n  [综合解读] {interp}")

    # 赔率框架（深度折价资产）
    if advice.get("value_framing_note"):
        print(f"\n  [赔率视角] {advice['value_framing_note']}")


def _risk_combo_interpretation(combo: tuple, ticker: str, type_name: str) -> str:
    """用一句话解释短期+长期风险组合的含义"""
    mapping = {
        ("低", "低"):  "长期结构健康，短期情绪平稳，是难得的理想状态。",
        ("低", "中"):  "长期逻辑完整，短期稍有热度。持仓者无需担心，空仓者分批入场。",
        ("低", "高"):  f"这是'{type_name}在热市中的典型形态'：长期好资产 + 短期追高风险。\n"
                       "  → 持仓者：继续持有，不必减仓。\n"
                       "  → 空仓者：等待回调，不追高。",
        ("中", "低"):  "长期趋势略有压力，但短期情绪冷静，可小仓位观察。",
        ("中", "中"):  "长期和短期均处于中等状态，维持现有计划，不必急于操作。",
        ("中", "高"):  "中等长期风险叠加短期过热，性价比较低，空仓者等待更好机会。",
        ("高", "低"):  "警示：长期趋势受损是核心问题，需重新评估配置比例。",
        ("高", "中"):  "双重风险信号，持仓者应考虑降低配置。",
        ("高", "高"):  "综合风险最高，建议大幅降低敞口或观望。",
    }
    return mapping.get(combo, "")


def _print_advice_block(block: dict) -> None:
    print(f"  结论：{block['conclusion']}")
    print()
    for action in block["actions"]:
        print(f"  · {action}")
    print()
    print(f"  [定投] {block['dca']}")


def _print_logic(logic: dict) -> None:
    print(f"  名称    ：{logic['name']}")
    print(f"  主题    ：{logic['theme']}")
    print()
    print(f"  核心驱动：")
    for d in logic["drivers"][:3]:
        print(f"    · {d}")
    print()
    print(f"  长期结论：{logic['conclusion']}")
    print()
    print(f"  主要风险：")
    for r in logic["key_risks"][:3]:
        print(f"    ! {r}")


def _print_backtest(bt: dict) -> None:
    diff = bt["return_pct"] - bt["buy_hold_return_pct"]
    vs   = f"超额 {diff:+.1f}%" if diff >= 0 else f"落后 {diff:.1f}%"
    print(f"  区间        ：{bt['start']} ~ {bt['end']}")
    print(f"  均线策略    ：{bt['return_pct']:+.1f}%（年化 {bt['annual_return_pct']:+.1f}%）")
    print(f"  买入持有    ：{bt['buy_hold_return_pct']:+.1f}% → 策略{vs}")
    print(f"  最大回撤    ：{bt['max_drawdown_pct']:.1f}%")
    if diff < -50:
        print()
        print("  [解读] 均线策略大幅跑输买入持有，说明此资产更适合长期持有策略。")
        print("         频繁进出不仅损耗收益，还增加操作难度。")


def _section(title: str, line: str) -> None:
    print(f"\n{line}")
    print(f"  {title}")
    print(line)


# ─────────────────────────── Markdown 报告 ─────────────────────────

def save_risk_report_markdown(
    ticker:  str,
    market:  dict,
    advice:  dict,
    logic:   dict,
    backtest: dict | None = None,
) -> Path:
    """生成 Markdown 风险分析报告。输出路径：reports/{ticker}_risk_report.md"""

    now      = f"{market['report_date']} {datetime.now().strftime('%H:%M')}"
    st       = market["short_term"]
    lt       = market["long_term"]
    mt       = market["medium_term"]
    summary  = market["timeframe_summary"]

    # 多周期表格
    tf_rows = "\n".join(
        f"| {r['period']} | {r['focus']} | {r['label']} | {r['risk']} | {r['detail']} |"
        for r in summary
    )

    # 持仓者/空仓者建议
    holder_actions = "\n".join(f"- {a}" for a in advice["holder"]["actions"])
    empty_actions  = "\n".join(f"- {a}" for a in advice["empty"]["actions"])

    # 驱动力 & 风险
    drivers_md = "\n".join(f"- {d}" for d in logic["drivers"])
    risks_md   = "\n".join(f"- {r}" for r in logic["key_risks"])

    # 回测部分（可选）
    backtest_section = ""
    if backtest:
        diff = backtest["return_pct"] - backtest["buy_hold_return_pct"]
        vs   = f"超额 {diff:+.1f}%" if diff >= 0 else f"落后 {diff:.1f}%"
        backtest_section = f"""
---

## 回测参考（辅助数据）

> 以下为 SMA20/60 均线策略回测，仅作参考，非核心分析内容。

| 指标 | 数值 |
|------|------|
| 回测区间 | {backtest['start']} ~ {backtest['end']} |
| 策略总收益 | {backtest['return_pct']:+.1f}% |
| 买入持有收益 | {backtest['buy_hold_return_pct']:+.1f}% |
| 策略 vs 持有 | **{vs}** |
| 最大回撤 | {backtest['max_drawdown_pct']:.1f}% |
| 交易次数 | {backtest['num_trades']} 次 |
"""

    # 特殊资产风险提示与赔率框架
    risk_note_section = ""
    if lt.get("risk_note"):
        risk_note_section = f"\n> **特别提示**：{lt['risk_note']}\n"
    value_framing_section = ""
    if advice.get("value_framing_note"):
        value_framing_section = f"\n> **赔率视角**：{advice['value_framing_note']}\n"

    # 长期风险细节
    lt_ma = f"${lt['ma250']}" if lt['ma250'] else "数据不足"
    lt_above = "是 ✓" if lt['above_ma250'] else ("否 ✕" if lt['above_ma250'] is False else "数据不足")

    content = f"""\
# {ticker} — ETF 风险分析报告

> **报告生成时间**：{now}
> **数据区间**：{market['data_start_date']} ~ {market['data_end_date']}
> **资产类型**：{market['asset_type_display']}
> **当前价格**（截至数据日）：${market['current_price']:.2f}

---

## 多周期市场视图

| 周期 | 关注点 | 状态 | 风险 | 说明 |
|------|--------|------|------|------|
{tf_rows}

---

## 风险评估

### 短期风险（追高风险）：**{advice['short_risk']}**

> 短期风险衡量"现在是否适合立即追入"，高风险 ≠ 要减仓。

{st['detail']}

| 指标 | 数值 | 状态 |
|------|------|------|
| RSI（14日） | {st['rsi']} | {st['rsi_label']} |
| 20日涨跌幅 | {st['return_20d_pct']:+.1f}% | {st['mom_label']} |
| 20日年化波动率 | {st['vol_pct']:.1f}% | {st['vol_label']} |

### 长期风险（趋势风险）：**{advice['long_risk']}**

> 长期风险衡量"该资产的长期结构是否完整"，高风险才需要考虑减仓。

{lt['detail']}
{risk_note_section}{value_framing_section}

| 指标 | 数值 |
|------|------|
| 价格站上MA250（年线） | {lt_above} |
| MA250年线价格 | {lt_ma} |
| 偏离MA250 | {lt['ma250_dev_pct']:+.1f}% |
| 历史年化收益 | {lt['annual_ret_pct']:+.1f}% |
| 历史最大回撤 | {lt['max_drawdown_pct']:.1f}% |
| 当前距历史高点 | {lt['current_dd_from_ath_pct']:.1f}% |

---

## 持仓者建议（已持有该资产）

### 结论：{advice['holder']['conclusion']}

{holder_actions}

**定投建议**：{advice['holder']['dca']}

---

## 空仓者建议（尚未持有该资产）

### 结论：{advice['empty']['conclusion']}

{empty_actions}

**定投建议**：{advice['empty']['dca']}

---

## 长期投资逻辑

**{logic['name']}**
主题：{logic['theme']}

{logic.get('description', '')}

### 核心驱动力

{drivers_md}

### 长期逻辑

{logic['long_term_thesis']}

### 长期结论

> **{logic['conclusion']}**

### 主要风险

{risks_md}

### 适合人群

{logic.get('suitable_for', '请根据个人风险偏好判断')}

---

## 量化健康指标

| 指标 | 数值 |
|------|------|
| 数据年限 | {logic['quant_check']['data_years']} 年 |
| 历史年化收益 | {logic['quant_check']['annual_return_pct']:+.1f}% |
| 历史最大回撤 | {logic['quant_check']['max_drawdown_pct']:.1f}% |
| 过去1年收益 | {logic['quant_check']['return_1y_pct']:+.1f}% |
| 价格站上年线(MA250) | {'是' if logic['quant_check']['above_ma250'] else '否'} |
| 趋势健康度 | {logic['quant_check']['trend_health']} |
{backtest_section}
---

*本报告基于历史数据统计分析，不构成投资建议。长期投资有风险，请结合个人情况理性决策。*
"""

    md_path = REPORTS_DIR / f"{ticker}_risk_report.md"
    md_path.write_text(content, encoding="utf-8")
    print(f"[报告] Markdown 风险报告已保存：{md_path}")
    return md_path


# ──────────────────────────── 工具 ─────────────────────────────────

def _bar(value: float, max_val: float, width: int = 20) -> str:
    filled = max(0, min(round(value / max_val * width), width))
    return "█" * filled + "░" * (width - filled)
