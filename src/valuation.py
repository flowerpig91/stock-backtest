"""
估值模块（Valuation）

回答长期投资者最关心的问题：**现在这个资产贵还是便宜？**

维度：
  - PE  估值：当前 PE、历史区间、历史百分位
  - PB  估值：当前 PB、历史区间、历史百分位
  - 股债收益差（股债利差）：当前水平、历史百分位（越高 = 股票相对债券越便宜）

数据源（akshare · 乐咕乐股 legulegu，均为约 20 年历史）：
  - PE：stock_index_pe_lg(symbol=指数名) 的"滚动市盈率"
  - PB：stock_index_pb_lg(symbol=指数名) 的"市净率"
  - 股债收益差：stock_ebs_lg() —— 仅沪深300

覆盖范围（按用户需求收敛 + 数据现实）：
  - 510300（沪深300）：PE + PB + 股债收益差，完整
  - 其余 A股宽基（中证500/上证50/创业板指/科创50）：PE + PB
  - 513050 中概互联 / 513100 纳指100 / 513650 标普500：
      这三只 QDII 跟踪的是海外指数，当前 akshare 版本没有对应的历史 PE 分位数据源，
      因此走"降级路径"：返回 available=False，并预留统一接口。
      （美股/港股/海外指数的 10 年 PE 历史百分位缺少免费稳定数据源；
        宁可留空并说明，也不给出误导性的贵/便宜结论。）

扩展方式：
  1. A股原生指数：在 LEGULEGU_INDEX 增加 {ticker: "legulegu 指数名"} 即可
  2. 接入海外指数数据源：实现新的 provider 并在 get_valuation 中分派
"""

from __future__ import annotations

import sys
from datetime import date

import numpy as np
import pandas as pd

from config import DATA_DIR


# ticker → 乐咕乐股指数名（仅 A股原生指数有历史 PE/PB 分位）
LEGULEGU_INDEX: dict[str, str] = {
    "510300": "沪深300",
    "000300": "沪深300",
    "510500": "中证500",
    "510050": "上证50",
    "159915": "创业板指",
    "588000": "科创50",
}

# 股债收益差仅沪深300 可取（stock_ebs_lg 无 symbol 参数）
EBS_TICKERS = {"510300", "000300"}

# 估值百分位 → 评级（越低越便宜）。用于 PE/PB 综合判断。
_PERCENTILE_BANDS = [
    (20,  "低估",     90),   # (百分位上限, 评级, 该档估值维度得分)
    (40,  "合理偏低", 75),
    (60,  "合理",     60),
    (80,  "合理偏高", 40),
    (101, "高估",     20),
]


# ─────────────────────────── 对外接口 ──────────────────────────────

def get_valuation(ticker: str, profile: dict | None = None,
                  df: pd.DataFrame | None = None) -> dict:
    """
    获取指定标的的估值画像。始终返回结构一致的字典，永不抛异常。

    Returns:
        {
          "available":   bool,          # 是否取到真实估值数据
          "source":      str,           # 数据来源说明
          "index_name":  str | None,    # 对应的估值指数名
          "pe":          {current,min,max,percentile} | None,
          "pb":          {current,min,max,percentile} | None,
          "yield_gap":   {current,percentile} | None,   # 股债收益差（percentile=便宜度）
          "rating":      str,           # 低估/合理偏低/合理/合理偏高/高估/数据不可用
          "score":       int,           # 估值维度得分 0~100（越高=越有配置价值）
          "note":        str,           # 说明（含降级原因）
        }
    """
    ticker = ticker.upper()
    index_name = LEGULEGU_INDEX.get(ticker)

    if index_name is None:
        return _unavailable(
            "该标的跟踪海外/非 A股原生指数，当前无可靠的历史 PE 分位数据源。"
            "已预留统一接口，综合评分会自动将估值权重分摊到其他维度。"
        )

    try:
        return _fetch_legulegu(ticker, index_name)
    except Exception as e:  # 网络/接口变动/字段缺失 → 一律降级，不影响主流程
        print(f"[估值] {ticker} 估值数据获取失败（{e}），已降级。", file=sys.stderr)
        return _unavailable(f"估值接口调用失败：{e}")


# ─────────────────────── 乐咕乐股 provider ─────────────────────────

def _fetch_legulegu(ticker: str, index_name: str) -> dict:
    """通过 legulegu 拉取 PE / PB /（沪深300）股债收益差，自行计算历史百分位。"""
    import akshare as ak

    pe_df = _load(f"pe_{index_name}",
                  lambda: ak.stock_index_pe_lg(symbol=index_name),
                  value_candidates=["滚动市盈率", "静态市盈率", "市盈率"])
    pb_df = _load(f"pb_{index_name}",
                  lambda: ak.stock_index_pb_lg(symbol=index_name),
                  value_candidates=["市净率"])

    pe = _summarize(pe_df, years=10)
    pb = _summarize(pb_df, years=10)

    yield_gap = None
    if ticker in EBS_TICKERS:
        ebs_df = _load("ebs_沪深300",
                       lambda: ak.stock_ebs_lg(),
                       value_candidates=["股债利差"])
        rp = _summarize(ebs_df, years=10)
        if rp is not None:
            # 股债利差越高 = 股票相对债券越便宜 → 当前分位即"便宜度百分位"
            yield_gap = {"current": rp["current"], "percentile": rp["percentile"]}

    rating, score = _rate(pe, pb, yield_gap)

    return {
        "available":  True,
        "source":     "akshare · 乐咕乐股(legulegu)",
        "index_name": index_name,
        "pe":         pe,
        "pb":         pb,
        "yield_gap":  yield_gap,
        "rating":     rating,
        "score":      score,
        "note":       f"基于 {index_name} 指数近 10 年 PE/PB"
                      + ("/股债收益差" if yield_gap else "") + "历史分位。",
    }


def _load(tag: str, fetch, value_candidates: list[str]) -> pd.DataFrame | None:
    """
    拉取单个估值指标序列，带当日缓存。返回 [date, value] 两列 DataFrame。

    Args:
        tag:              缓存标识
        fetch:            无参回调，返回原始 DataFrame
        value_candidates: 数值列候选名（按优先级）
    """
    cache = DATA_DIR / f"val_{tag}_{date.today().isoformat()}.csv"

    if cache.exists():
        raw = pd.read_csv(cache)
    else:
        from src.net import call_with_proxy_fallback
        raw = call_with_proxy_fallback(fetch, what=f"估值 {tag}")
        if raw is None or raw.empty:
            return None
        raw.to_csv(cache, index=False)

    date_col = _find_col(raw, ["日期", "date", "Date"])
    val_col  = None
    for cand in value_candidates:
        val_col = _find_col(raw, [cand])
        if val_col is not None:
            break
    if date_col is None or val_col is None:
        return None

    out = raw[[date_col, val_col]].copy()
    out.columns = ["date", "value"]
    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    out["value"] = pd.to_numeric(out["value"], errors="coerce")
    out = out.dropna().sort_values("date").reset_index(drop=True)
    return out if not out.empty else None


def _find_col(df: pd.DataFrame, candidates: list[str]) -> str | None:
    # 精确匹配优先，其次包含匹配
    for c in df.columns:
        if str(c) in candidates:
            return c
    for c in df.columns:
        if any(k in str(c) for k in candidates):
            return c
    return None


def _summarize(series_df: pd.DataFrame | None, years: int = 10) -> dict | None:
    """把指标序列压缩为 {current, min, max, percentile}（近 N 年区间）。"""
    if series_df is None or series_df.empty:
        return None
    cutoff = series_df["date"].max() - pd.Timedelta(days=int(365.25 * years))
    win = series_df[series_df["date"] >= cutoff]["value"]
    if len(win) < 20:
        win = series_df["value"]
    cur = float(win.iloc[-1])
    percentile = float((win <= cur).mean() * 100)
    return {
        "current":    round(cur, 2),
        "min":        round(float(win.min()), 2),
        "max":        round(float(win.max()), 2),
        "percentile": round(percentile, 1),
    }


def _rate(pe: dict | None, pb: dict | None, yield_gap: dict | None) -> tuple[str, int]:
    """
    综合 PE / PB /（可选）股债收益差 给出估值评级与维度得分。
    以 PE、PB 的"贵百分位"为主（等权），股债收益差做小幅微调。
    """
    pcts = [d["percentile"] for d in (pe, pb) if d is not None]
    if not pcts:
        return "数据不可用", 55
    avg_pct = float(np.mean(pcts))   # 越高 = 越贵

    if yield_gap is not None:
        # yield_gap.percentile 高 = 便宜 → 折算成"贵百分位"= 100 - 便宜度
        avg_pct = avg_pct * 0.8 + (100 - yield_gap["percentile"]) * 0.2

    for upper, label, score in _PERCENTILE_BANDS:
        if avg_pct < upper:
            return label, score
    return "高估", 20


def _unavailable(note: str) -> dict:
    """统一的降级返回：估值维度中性占位，评分系统会分摊其权重。"""
    return {
        "available":  False,
        "source":     "—",
        "index_name": None,
        "pe":         None,
        "pb":         None,
        "yield_gap":  None,
        "rating":     "数据不可用",
        "score":      55,
        "note":       note,
    }
