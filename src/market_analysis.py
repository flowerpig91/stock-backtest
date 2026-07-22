"""
市场状态分析模块（资产类型感知版）

核心升级：
  - 接受 asset_profiles.get_asset_profile() 返回的 profile 参数
  - 所有阈值从 profile 中读取，不再硬编码
  - 风险拆分为两个独立维度：短期风险 + 长期风险
  - 新增多周期视图（短期/中期/长期），各有不同关注点

风险逻辑说明：
  短期风险（追高风险）：RSI 是否过热、近期是否大幅拉升、波动率是否异常
    → 用于判断"现在适不适合马上买入"
    → 高 ≠ 要减仓，只是说明"不适合此刻追高"

  长期风险（趋势风险）：价格是否跌破年线、长期年化是否仍健康、是否深度回撤
    → 用于判断"这个资产的长期逻辑有没有被破坏"
    → 高 = 需要认真重新评估这个资产的配置比例

短期高 + 长期低 = "热市中的好资产" → 持仓者持有，空仓者等待
短期低 + 长期高 = "冷市中的差趋势" → 谨慎，不能只因便宜就买
"""

from datetime import date

import numpy as np
import pandas as pd


# ─────────────────────────── 对外接口 ──────────────────────────────

def analyze_market(df: pd.DataFrame, profile: dict) -> dict:
    """
    运行完整市场状态分析。

    Args:
        df:      OHLCV DataFrame（来自 data_loader）
        profile: get_asset_profile(ticker) 的返回值

    Returns:
        {
          "report_date": str,          # 今天（报告生成日期）
          "data_start_date": str,      # 数据区间开始
          "data_end_date": str,        # 数据区间结束（最新K线日期）
          "current_price": float,
          "asset_type_display": str,   # 资产类型显示名，如"科技成长ETF"
          "short_term": {...},         # 短期情绪与风险
          "medium_term": {...},        # 中期趋势
          "long_term": {...},          # 长期趋势与风险
          "timeframe_summary": [...],  # 三行汇总表
        }
    """
    close = df["Close"]

    short_term  = _analyze_short_term(df, profile)
    medium_term = _analyze_medium_term(df)
    long_term   = _analyze_long_term(df, profile)

    trend = _build_trend(medium_term, long_term)

    return {
        "report_date":       date.today().strftime("%Y-%m-%d"),
        "data_start_date":   str(df.index[0].date()),
        "data_end_date":     str(df.index[-1].date()),
        "current_price":     round(float(close.iloc[-1]), 2),
        "asset_type_display": profile.get("display_name", "未知类型"),
        "short_term":        short_term,
        "medium_term":       medium_term,
        "long_term":         long_term,
        "trend":             trend,
        "timeframe_summary": _build_timeframe_summary(short_term, medium_term, long_term),
    }


# ─────────────────── 趋势状态综合（趋势 ≠ 估值）────────────────────
# 重要：趋势只回答"当前价格结构是强是弱"，不代表"便宜或贵"，
# 也不单独代表长期投资价值。价格站上 MA250 只说明趋势健康，
# 不等于此刻是低风险的长期买点——那是估值维度的职责。

def _build_trend(medium: dict, long_t: dict) -> dict:
    """把中期/长期均线结构综合为单一"趋势状态"标签与 0~100 分。"""
    above_ma250 = long_t.get("above_ma250")
    med_label = medium.get("label", "")

    if above_ma250 is True and med_label in ("上升趋势",):
        label, score = "偏强", 78
    elif above_ma250 is True and med_label in ("趋势偏强",):
        label, score = "中性偏强", 70
    elif above_ma250 is True:
        label, score = "中性偏强", 65
    elif above_ma250 is None:
        label, score = "数据不足", 55
    elif med_label in ("震荡偏强",):
        label, score = "中性", 52
    elif med_label in ("趋势受阻",):
        label, score = "偏弱", 40
    else:
        label, score = "偏弱", 38

    return {
        "label":     label,       # 偏强 / 中性偏强 / 中性 / 偏弱 / 数据不足
        "score_100": score,
        "above_ma250": above_ma250,
        "note": "趋势反映价格结构强弱，不代表估值高低，也不单独等于长期配置价值。",
    }


# ──────────────────── 短期分析（1~3个月视角）─────────────────────
# 关注：情绪过热程度，决定"现在是否适合追入"

def _analyze_short_term(df: pd.DataFrame, profile: dict) -> dict:
    """
    评估短期市场情绪温度，使用资产类型专属阈值。

    输出 risk_level 三档：低 / 中 / 高
      低 = 情绪冷静，适合入场
      中 = 情绪偏热，入场需分批
      高 = 情绪极度过热，不建议追入
    """
    close = df["Close"]
    rsi       = _calc_rsi(close, 14)
    vol_pct   = _calc_vol_pct(close, 20)
    ret_20d   = _calc_return_pct(close, 20)

    # ── RSI 评分（0/1/2）──
    # 超卖区（RSI很低）短期追高风险反而低
    if rsi <= profile["rsi_cool"] or rsi <= 32:
        rsi_score = 0
        rsi_label = "超卖/冷静"
    elif rsi <= profile["rsi_normal_max"]:
        rsi_score = 0
        rsi_label = "正常"
    elif rsi <= profile["rsi_hot"]:
        rsi_score = 1
        rsi_label = "偏热"
    elif rsi <= profile["rsi_extreme"]:
        rsi_score = 2
        rsi_label = "过热"
    else:
        rsi_score = 2
        rsi_label = "极度过热"

    # ── 20日涨幅评分（0/1/2）──
    hot_thr = profile["return_20d_hot"]
    if ret_20d < -hot_thr * 0.5:    # 大幅下跌，短期追高风险低
        mom_score = 0
        mom_label = "近期大跌"
    elif abs(ret_20d) <= hot_thr * 0.4:
        mom_score = 0
        mom_label = "涨幅平稳"
    elif ret_20d <= hot_thr:
        mom_score = 1
        mom_label = "涨幅偏高"
    else:
        mom_score = 2
        mom_label = "涨幅过快"

    # ── 波动率评分（0/1/2）──
    # 面向长期投资者的三档口径（避免把宽基 ETF 的正常波动误判为"偏高"）：
    #   < vol_low(默认20%)  → 低波动
    #   ≤ vol_normal_max    → 正常
    #   ≤ vol_high          → 偏高
    #   >  vol_high         → 异常高
    vol_low = profile.get("vol_low", 20)
    if vol_pct < vol_low:
        vol_score = 0
        vol_label = "低波动"
    elif vol_pct <= profile["vol_normal_max"]:
        vol_score = 0
        vol_label = "正常"
    elif vol_pct <= profile["vol_high"]:
        vol_score = 1
        vol_label = "偏高"
    else:
        vol_score = 2
        vol_label = "异常高"

    total = rsi_score + mom_score + vol_score  # 0~6

    if total <= 1:
        risk_level = "低"
        emotion    = "冷静" if rsi <= profile["rsi_cool"] else "正常"
    elif total <= 3:
        risk_level = "中"
        emotion    = "偏热"
    else:
        risk_level = "高"
        emotion    = "极度过热"

    # 生成人类可读的说明
    detail = _short_detail(rsi, rsi_label, ret_20d, mom_label, vol_pct, profile)

    # 情绪维度 0~100 分（越高 = 情绪越平稳，越适合从容布局；越低 = 越过热）
    # total 越大越过热 → 分越低；超卖（RSI 冷静）额外加分（更好的布局机会）
    score_100 = int(round(85 - total * 9))           # total 0→85, 6→31
    if rsi <= profile["rsi_cool"]:
        score_100 = min(90, score_100 + 8)           # 超卖是长期投资者的机会
    score_100 = max(20, min(90, score_100))

    return {
        "risk_level":    risk_level,   # 低 / 中 / 高
        "emotion":       emotion,      # 冷静 / 正常 / 偏热 / 极度过热
        "rsi":           round(rsi, 1),
        "rsi_label":     rsi_label,
        "return_20d_pct": round(ret_20d, 1),
        "mom_label":     mom_label,
        "vol_pct":       round(vol_pct, 1),
        "vol_label":     vol_label,
        "score":         total,
        "score_100":     score_100,
        "detail":        detail,
    }


def _short_detail(rsi, rsi_label, ret_20d, mom_label, vol, profile) -> str:
    parts = [f"RSI {rsi:.1f}（{rsi_label}，该类资产正常上限 {profile['rsi_normal_max']}）"]
    parts.append(f"20日涨幅 {ret_20d:+.1f}%（{mom_label}）")
    if vol > profile["vol_normal_max"]:
        parts.append(f"波动率 {vol:.1f}%（{profile['display_name']}正常区间 < {profile['vol_normal_max']}%）")
    return "，".join(parts)


# ────────────────── 中期分析（1~3年视角）────────────────────────
# 关注：均线趋势、中期动量，决定"大方向是否健康"

def _analyze_medium_term(df: pd.DataFrame) -> dict:
    """
    用 MA60（季线）和 MA120（半年线）判断中期趋势。
    1年收益率作为辅助参考。
    """
    close  = df["Close"]
    latest = float(close.iloc[-1])

    ma60  = close.rolling(60).mean().iloc[-1]
    ma120 = close.rolling(120).mean().iloc[-1]

    has_ma60  = not pd.isna(ma60)
    has_ma120 = not pd.isna(ma120)

    ma60_val  = float(ma60)  if has_ma60  else None
    ma120_val = float(ma120) if has_ma120 else None

    # 中期趋势判断
    if has_ma120 and has_ma60:
        dev_ma120 = (latest / ma120_val - 1) * 100
        if latest > ma60_val and latest > ma120_val and ma60_val > ma120_val:
            label  = "上升趋势"
            detail = (f"价格(${latest:.1f}) > MA60(${ma60_val:.1f}) > MA120(${ma120_val:.1f})，"
                      f"中期趋势健康")
        elif latest > ma120_val:
            label  = "趋势偏强"
            detail = (f"价格站上MA120(${ma120_val:.1f})，"
                      f"偏离 {dev_ma120:+.1f}%，中期方向向上")
        elif latest > ma60_val:
            label  = "震荡偏强"
            detail = (f"价格在MA60和MA120之间，方向尚不明朗")
        else:
            label  = "趋势受阻"
            detail = (f"价格跌破MA60(${ma60_val:.1f})，中期趋势走弱")
    elif has_ma120:
        dev_ma120 = (latest / ma120_val - 1) * 100
        label  = "上升趋势" if latest > ma120_val else "趋势受阻"
        detail = f"价格偏离MA120 {dev_ma120:+.1f}%"
    else:
        label  = "数据不足"
        detail = "历史数据少于120个交易日"
        dev_ma120 = 0.0

    # 1年收益率
    ret_1y = _calc_return_pct(close, 252)

    return {
        "label":        label,
        "detail":       detail,
        "ma60":         round(ma60_val,  2) if ma60_val  else None,
        "ma120":        round(ma120_val, 2) if ma120_val else None,
        "ma120_dev_pct": round(dev_ma120, 1) if has_ma120 else None,
        "return_1y_pct": round(ret_1y, 1),
    }


# ─────────────────── 长期分析（5~10年视角）──────────────────────
# 关注：长期趋势完整性，决定"这个资产还值不值得持有"

def _analyze_long_term(df: pd.DataFrame, profile: dict) -> dict:
    """
    用 MA250（年线）和历史年化收益率判断长期结构是否健康。

    输出 risk_level：
      低 = 价格站上年线 + 年化收益达标 → 长期逻辑完整
      中 = 年线附近或年化收益偏低    → 需要关注
      高 = 跌破年线 + 长期收益差     → 长期逻辑受损，需重新评估
    """
    close   = df["Close"]
    latest  = float(close.iloc[-1])

    # ── MA250（年线）──
    ma250_series = close.rolling(250).mean()
    ma250 = ma250_series.iloc[-1]
    has_ma250 = not pd.isna(ma250)
    ma250_val = float(ma250) if has_ma250 else None

    # 价格相对年线的位置
    if has_ma250 and ma250_val:
        ma250_dev = (latest / ma250_val - 1) * 100
        above_ma250 = latest > ma250_val
    else:
        ma250_dev = 0.0
        above_ma250 = None  # 数据不足

    # ── 历史年化收益率 ──
    years = len(close) / 252
    if years >= 0.5:
        total_ret = latest / float(close.iloc[0]) - 1
        annual_ret_pct = ((1 + total_ret) ** (1 / max(years, 1)) - 1) * 100
    else:
        annual_ret_pct = 0.0

    # ── 历史最大回撤 ──
    rolling_max = close.expanding().max()
    max_dd = float(((close - rolling_max) / rolling_max * 100).min())

    # ── 当前距历史高点的回撤 ──
    ath = float(close.max())
    current_dd_from_ath = (latest / ath - 1) * 100

    # ── 长期风险评分（0~6）──
    # MA250 位置（0/1/2）
    if above_ma250 is None:
        ma250_score = 0
    elif above_ma250:
        if ma250_dev > 30:
            ma250_score = 1   # 站上但过于偏离，有回归风险
        else:
            ma250_score = 0
    else:
        ma250_score = 2 if ma250_dev < -10 else 1

    # 年化收益健康度（0/1/2）
    min_h = profile["min_healthy_annual"]
    if annual_ret_pct >= min_h:
        ret_score = 0
    elif annual_ret_pct >= 0:
        ret_score = 1
    else:
        ret_score = 2

    # 当前距历史高点（0/1/2）
    # 仅在大幅回撤时加风险分（不是追高风险，而是趋势破坏风险）
    if current_dd_from_ath > -15:
        dd_score = 0    # 接近高点，趋势仍在
    elif current_dd_from_ath > -35:
        dd_score = 1
    else:
        dd_score = 2    # 深度回撤，趋势可能受损

    total = ma250_score + ret_score + dd_score  # 0~6

    if total <= 1:
        risk_level = "低"
        label = "强势趋势"
    elif total <= 3:
        risk_level = "中"
        label = "正常"
    else:
        risk_level = "高"
        label = "趋势受损"

    detail = _long_detail(above_ma250, ma250_dev, annual_ret_pct, profile, current_dd_from_ath)

    return {
        "risk_level":              risk_level,
        "label":                   label,
        "above_ma250":             above_ma250,
        "ma250":                   round(ma250_val, 2) if ma250_val else None,
        "ma250_dev_pct":           round(ma250_dev, 1),
        "annual_ret_pct":          round(annual_ret_pct, 1),
        "max_drawdown_pct":        round(max_dd, 1),
        "current_dd_from_ath_pct": round(current_dd_from_ath, 1),
        "data_years":              round(years, 1),
        "detail":                  detail,
        "risk_note":               profile.get("long_term_risk_note"),
    }


def _long_detail(above_ma250, ma250_dev, annual_ret, profile, current_dd) -> str:
    parts = []
    if above_ma250 is True:
        parts.append(f"价格站上年线MA250（偏离 {ma250_dev:+.1f}%），长期趋势完整")
    elif above_ma250 is False:
        parts.append(f"价格跌破年线MA250（偏离 {ma250_dev:.1f}%），长期趋势受损")
    else:
        parts.append("数据不足250天，无法计算年线")

    if annual_ret >= profile["min_healthy_annual"]:
        parts.append(f"历史年化收益 {annual_ret:.1f}%（高于该类资产健康线 {profile['min_healthy_annual']}%）")
    elif annual_ret >= 0:
        parts.append(f"历史年化收益 {annual_ret:.1f}%（偏低，健康线为 {profile['min_healthy_annual']}%）")
    else:
        parts.append(f"历史年化收益 {annual_ret:.1f}%（长期表现差）")

    if current_dd < -20:
        parts.append(f"当前距历史高点回撤 {current_dd:.1f}%")

    return "；".join(parts)


# ─────────────────── 多周期汇总表 ───────────────────────────────

def _build_timeframe_summary(short: dict, medium: dict, long_t: dict) -> list[dict]:
    """生成三行多周期汇总，用于报告表格"""
    return [
        {
            "period":  "短期（1~3月）",
            "focus":   "情绪温度",
            "label":   short["emotion"],
            "risk":    short["risk_level"],
            "detail":  f"RSI {short['rsi']}，20日涨幅 {short['return_20d_pct']:+.1f}%",
        },
        {
            "period":  "中期（1~3年）",
            "focus":   "趋势方向",
            "label":   medium["label"],
            "risk":    "—",
            "detail":  (f"偏离MA120 {medium['ma120_dev_pct']:+.1f}%，"
                        f"近1年涨幅 {medium['return_1y_pct']:+.1f}%")
                       if medium["ma120_dev_pct"] is not None
                       else medium["detail"],
        },
        {
            "period":  "长期（5年以上）",
            "focus":   "结构健康",
            "label":   long_t["label"],
            "risk":    long_t["risk_level"],
            "detail":  f"年化 {long_t['annual_ret_pct']:+.1f}%，距高点 {long_t['current_dd_from_ath_pct']:.1f}%",
        },
    ]


# ─────────────────── 指标计算工具 ───────────────────────────────

def _calc_rsi(close: pd.Series, period: int = 14) -> float:
    delta = close.diff()
    gain  = delta.clip(lower=0).ewm(com=period - 1, min_periods=period).mean()
    loss  = (-delta.clip(upper=0)).ewm(com=period - 1, min_periods=period).mean()
    rs    = gain / loss.replace(0, np.nan)
    val   = (100 - 100 / (1 + rs)).iloc[-1]
    return float(val) if not pd.isna(val) else 50.0


def _calc_vol_pct(close: pd.Series, window: int = 20) -> float:
    rets = close.pct_change().dropna()
    if len(rets) < 5:
        return 15.0
    v = float(rets.tail(window).std() * np.sqrt(252) * 100)
    return v if not np.isnan(v) else 15.0


def _calc_return_pct(close: pd.Series, window: int) -> float:
    if len(close) < window + 1:
        # 数据不足时用全部数据
        if len(close) < 2:
            return 0.0
        window = len(close) - 1
    ret = (float(close.iloc[-1]) / float(close.iloc[-window - 1]) - 1) * 100
    return ret if not np.isnan(ret) else 0.0
