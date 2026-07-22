"""
历史回撤与压力测试模块（Drawdown & Stress Test）

目的：让长期投资者在投入前**先理解要承受的痛苦**，而不是只盯着收益。

产出：
  1. 历史最大回撤：跌幅、发生时间、见底时间、恢复时间、恢复所需月数
  2. 历史上几次典型深度回撤（Top-N）
  3. 压力测试：以一笔本金为例，展示不同熊市情景下的账户浮亏
     - 情景一部分用"通用参考档"（-20% / -35% / -45%）
     - 情景另一部分用"该资产自身历史"（历史中位深跌 / 历史最坏）
"""

from __future__ import annotations

import numpy as np
import pandas as pd


# 通用参考情景（面向宽基/长期投资者的常识锚点）
_REFERENCE_SCENARIOS = [
    ("普通熊市", -0.20),
    ("严重熊市", -0.35),
    ("极端回撤", -0.45),
]


def analyze_drawdown(df: pd.DataFrame, initial_capital: float = 1_000_000) -> dict:
    """
    计算历史回撤画像 + 压力测试。

    Args:
        df:               OHLCV DataFrame
        initial_capital:  压力测试用的示例本金（默认 100 万）

    Returns:
        {
          "max_drawdown":   {pct, peak_date, trough_date, recovery_date,
                             recovered, drop_days, recover_days},
          "top_drawdowns":  [ {pct, peak_date, trough_date, recovery_date, recover_months}, ... ],
          "current_dd_pct": float,          # 当前距历史高点
          "stress_test":    [ {name, drop_pct, remaining, kind}, ... ],
          "initial_capital": float,
        }
    """
    close = df["Close"].astype(float)

    max_dd = _max_drawdown(close)
    episodes = _drawdown_episodes(close, top_n=3, min_depth=0.10)

    rolling_max = close.cummax()
    current_dd = float((close.iloc[-1] / rolling_max.iloc[-1] - 1) * 100)

    stress = _stress_test(close, episodes, max_dd, initial_capital)

    return {
        "max_drawdown":    max_dd,
        "top_drawdowns":   episodes,
        "current_dd_pct":  round(current_dd, 1),
        "stress_test":     stress,
        "initial_capital": initial_capital,
    }


# ─────────────────────────── 最大回撤 ──────────────────────────────

def _max_drawdown(close: pd.Series) -> dict:
    rolling_max = close.cummax()
    dd = close / rolling_max - 1
    trough_idx = dd.idxmin()
    trough_val = float(dd.min()) * 100

    # 回撤起点（此前的最高点）
    peak_idx = close.loc[:trough_idx].idxmax()
    peak_price = float(close.loc[peak_idx])

    # 恢复点：见底后首次重新站上前高
    after = close.loc[trough_idx:]
    recovered_mask = after >= peak_price
    if recovered_mask.any():
        recovery_idx = after[recovered_mask].index[0]
        recovered = True
        recover_days = (recovery_idx - trough_idx).days
        recovery_date = str(recovery_idx.date())
    else:
        recovered = False
        recover_days = (close.index[-1] - trough_idx).days   # 仍在恢复中
        recovery_date = None

    return {
        "pct":           round(trough_val, 1),
        "peak_date":     str(peak_idx.date()),
        "trough_date":   str(trough_idx.date()),
        "recovery_date": recovery_date,
        "recovered":     recovered,
        "drop_days":     (trough_idx - peak_idx).days,
        "recover_days":  recover_days,
        "recover_months": round(recover_days / 30.4, 1),
    }


# ─────────────────── 历史多次深度回撤（Top-N）───────────────────────

def _drawdown_episodes(close: pd.Series, top_n: int = 3,
                       min_depth: float = 0.10) -> list[dict]:
    """
    识别历史上独立的回撤区间（从创新高到再次创新高为一个完整回撤周期），
    按深度排序取前 top_n 个（深度 ≥ min_depth）。
    """
    rolling_max = close.cummax()
    episodes: list[dict] = []

    in_dd = False
    peak_price = None
    peak_date = None
    trough_price = None
    trough_date = None

    for date_i, price in close.items():
        rmax = rolling_max.loc[date_i]
        if not in_dd:
            if price < rmax:                     # 开始一段回撤
                in_dd = True
                peak_price = float(rmax)
                peak_date = date_i
                trough_price = float(price)
                trough_date = date_i
        else:
            if price < trough_price:             # 更新谷底
                trough_price = float(price)
                trough_date = date_i
            if price >= peak_price:               # 回撤结束（重新创新高）
                depth = trough_price / peak_price - 1
                if depth <= -min_depth:
                    episodes.append(_episode(peak_price, peak_date,
                                             trough_price, trough_date, date_i))
                in_dd = False

    # 收尾：末尾仍处于未恢复的回撤中
    if in_dd:
        depth = trough_price / peak_price - 1
        if depth <= -min_depth:
            episodes.append(_episode(peak_price, peak_date,
                                     trough_price, trough_date, None))

    episodes.sort(key=lambda e: e["pct"])         # 最深的排前面
    return episodes[:top_n]


def _episode(peak_price, peak_date, trough_price, trough_date, recovery_date) -> dict:
    recover_months = None
    if recovery_date is not None:
        recover_months = round((recovery_date - trough_date).days / 30.4, 1)
    return {
        "pct":            round((trough_price / peak_price - 1) * 100, 1),
        "peak_date":      str(peak_date.date()),
        "trough_date":    str(trough_date.date()),
        "recovery_date":  str(recovery_date.date()) if recovery_date is not None else None,
        "recover_months": recover_months,
    }


# ─────────────────────────── 压力测试 ──────────────────────────────

def _stress_test(close: pd.Series, episodes: list[dict], max_dd: dict,
                 capital: float) -> list[dict]:
    """
    构造压力测试情景表：通用参考档 + 该资产自身历史档。
    """
    rows: list[dict] = []

    for name, drop in _REFERENCE_SCENARIOS:
        rows.append({
            "name":      name,
            "drop_pct":  round(drop * 100, 1),
            "remaining": round(capital * (1 + drop)),
            "kind":      "参考",
        })

    # 该资产自身历史最坏回撤
    hist_worst = max_dd["pct"] / 100
    rows.append({
        "name":      "该资产历史最坏",
        "drop_pct":  round(hist_worst * 100, 1),
        "remaining": round(capital * (1 + hist_worst)),
        "kind":      "历史",
    })

    # 历史典型深跌（取历史回撤的中位数，若有多次）
    if len(episodes) >= 2:
        median_depth = float(np.median([e["pct"] for e in episodes])) / 100
        rows.append({
            "name":      "该资产历史中位深跌",
            "drop_pct":  round(median_depth * 100, 1),
            "remaining": round(capital * (1 + median_depth)),
            "kind":      "历史",
        })

    return rows
