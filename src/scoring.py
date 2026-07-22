"""
综合评分系统（Scoring）

把 5 个维度折算成 0~100 的综合分，并映射到"投资状态"。
面向长期投资者：分越高 = 当前越适合长期投入 / 配置价值越高。

5 个维度（权重）：
  估值状态       0.30   ← 最重要
  趋势状态       0.20
  长期基本面逻辑 0.20
  市场情绪       0.15
  历史风险       0.15   （分越高 = 历史波动/回撤越可控）

估值数据缺失时（美股/港股 ETF），估值权重自动按比例分摊到其余 4 个维度，
避免用占位分污染综合结论。

投资状态分档：
  90-100  极佳配置区域
  70-90   适合长期投入
  50-70   正常持有
  30-50   谨慎增加仓位
  <30     高风险区域
"""

from __future__ import annotations

_WEIGHTS = {
    "valuation":  0.30,
    "trend":      0.20,
    "long_term":  0.20,
    "sentiment":  0.15,
    "risk":       0.15,
}

_STATE_BANDS = [
    (90, "极佳配置区域"),
    (70, "适合长期投入"),
    (50, "正常持有"),
    (30, "谨慎增加仓位"),
    (0,  "高风险区域"),
]


def compute_score(valuation: dict, market: dict, logic: dict,
                  drawdown: dict) -> dict:
    """
    计算 5 维得分与综合分。

    Returns:
        {
          "sub_scores": {valuation, sentiment, trend, long_term, risk},  # 各 0~100
          "weights":    {...},           # 实际使用的权重（估值缺失时已重新分配）
          "composite":  int,             # 综合分 0~100
          "state":      str,             # 投资状态分档
          "dimensions": {                # 5 维 + 顶层配置价值的定性标签
              "valuation", "sentiment", "trend", "long_term",
              "risk", "allocation_value"
          },
          "valuation_available": bool,
        }
    """
    val_available = valuation.get("available", False)

    sub = {
        "valuation": int(valuation.get("score", 55)),
        "sentiment": int(market["short_term"]["score_100"]),
        "trend":     int(market["trend"]["score_100"]),
        "long_term": _long_term_score(logic),
        "risk":      _risk_score(drawdown),
    }

    # 估值缺失 → 把估值权重按比例分摊给其余维度
    weights = dict(_WEIGHTS)
    if not val_available:
        w_val = weights.pop("valuation")
        rest_total = sum(weights.values())
        for k in weights:
            weights[k] += w_val * weights[k] / rest_total
        sub_for_composite = {k: sub[k] for k in weights}
    else:
        sub_for_composite = sub

    composite = round(sum(sub_for_composite[k] * weights[k] for k in weights))
    composite = max(0, min(100, composite))

    state = next(name for lo, name in _STATE_BANDS if composite >= lo)

    dims = {
        "valuation":        valuation.get("rating", "数据不可用"),
        "sentiment":        market["short_term"]["emotion"],
        "trend":            market["trend"]["label"],
        "long_term":        _long_term_label(sub["long_term"]),
        "risk":             _risk_label(sub["risk"]),
        "allocation_value": _allocation_label(composite),
    }

    return {
        "sub_scores":          sub,
        "weights":             {k: round(v, 3) for k, v in weights.items()},
        "composite":           composite,
        "state":               state,
        "dimensions":          dims,
        "valuation_available": val_available,
    }


# ─────────────────────── 各维度 0~100 打分 ──────────────────────────

def _long_term_score(logic: dict) -> int:
    """长期基本面逻辑得分：结合知识库收录情况与量化健康度。"""
    quant = logic.get("quant_check", {})
    annual = quant.get("annual_return_pct", 0.0)
    above = quant.get("above_ma250", False)
    known = logic.get("is_known", False)
    has_note = bool(logic.get("risk_note"))   # 政策/结构因素导致历史指标失真

    if known:
        if annual >= 10 and above:
            return 85
        if annual >= 6:
            return 75
        if annual >= 0:
            return 62
        # 负年化：若属指标失真型资产（如中概），不宜过度惩罚
        return 52 if has_note else 42
    else:
        if annual >= 10 and above:
            return 68
        if annual >= 0:
            return 52
        return 38


def _risk_score(drawdown: dict) -> int:
    """
    历史风险得分（分越高 = 历史回撤越可控、持有体验越平稳）。
    以历史最大回撤深度为主，当前是否深套做小幅微调。
    """
    max_dd = drawdown["max_drawdown"]["pct"]        # 负值
    current_dd = drawdown.get("current_dd_pct", 0.0)

    if max_dd >= -20:
        score = 82
    elif max_dd >= -35:
        score = 66
    elif max_dd >= -50:
        score = 52
    elif max_dd >= -65:
        score = 40
    else:
        score = 30

    if current_dd <= -30:      # 当前正深套，持有体验更煎熬
        score -= 5
    return max(20, min(90, score))


# ─────────────────────── 定性标签映射 ──────────────────────────────

def _long_term_label(score: int) -> str:
    if score >= 78:
        return "稳健"
    if score >= 60:
        return "中性偏强"
    if score >= 48:
        return "中性"
    return "偏弱"


def _risk_label(score: int) -> str:
    # 分高 = 风险低
    if score >= 70:
        return "较低"
    if score >= 55:
        return "中等"
    if score >= 42:
        return "较高"
    return "高"


def _allocation_label(composite: int) -> str:
    if composite >= 75:
        return "较高"
    if composite >= 60:
        return "中等偏高"
    if composite >= 45:
        return "中等"
    return "偏低"
