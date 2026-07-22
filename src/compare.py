"""
资产横向比较（Compare）— "ETF 资产配置助手"的雏形

对多个标的运行同一套 5 维分析（pipeline.analyze_asset），统一口径横向对比：
  资产名称 · 当前估值 · 历史风险 · 长期逻辑 · 适合策略 · 综合评分

目标形态是把工具从"单标的分析"升级为"配置助手"：
  同屏比较 沪深300 / 标普500 / 纳指100 / 中概互联，回答"该配哪个、各配多少"。

当前为脚手架实现：结构与接口已就位，后续可加入相关性矩阵、
建议配置比例、再平衡提示等。
"""

from __future__ import annotations

from config import DEFAULT_START, DEFAULT_END
from src.pipeline import analyze_asset


def compare_assets(
    tickers: list[str],
    start: str = DEFAULT_START,
    end: str = DEFAULT_END,
    dca_monthly: float | None = None,
) -> list[dict]:
    """对多个标的运行分析并返回统一口径的对比行列表。"""
    rows = []
    for t in tickers:
        try:
            a = analyze_asset(t, start=start, end=end,
                              dca_monthly=dca_monthly, run_dca=False)
            rows.append(_row(a))
        except Exception as e:
            rows.append({"ticker": t.upper(), "error": str(e)})
    rows.sort(key=lambda r: r.get("composite", -1), reverse=True)
    return rows


def _row(a: dict) -> dict:
    sc = a["scoring"]
    dims = sc["dimensions"]
    return {
        "ticker":      a["ticker"],
        "name":        a["logic"]["name"],
        "valuation":   dims["valuation"],
        "risk":        dims["risk"],
        "long_term":   dims["long_term"],
        "strategy":    a["advice"]["dca"]["stance"],
        "composite":   sc["composite"],
        "state":       sc["state"],
    }


def print_comparison(rows: list[dict]) -> None:
    """终端打印横向对比表。"""
    W = 76
    print("\n" + "═" * W)
    print("  ETF 资产配置助手 · 横向对比（按综合评分排序）")
    print("═" * W)
    print(f"  {'代码':<9}{'评分':<6}{'状态':<14}{'估值':<10}{'风险':<8}{'长期':<10}")
    print("  " + "─" * (W - 2))
    for r in rows:
        if r.get("error"):
            print(f"  {r['ticker']:<9}分析失败：{r['error']}")
            continue
        print(f"  {r['ticker']:<9}{r['composite']:<6}{r['state']:<14}"
              f"{r['valuation']:<10}{r['risk']:<8}{r['long_term']:<10}")
    print("═" * W)
    print("  提示：估值缺失的标的（美股/港股）综合评分已按其余维度归一，"
          "跨市场比较时估值口径不完全可比。\n")
