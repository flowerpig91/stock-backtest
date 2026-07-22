"""
投资纪律检查

长期投资者最常犯的两类错误，程序每天替你把关：

  追高：距 52 周高点很近（> -chase_gap%）且 RSI 过热（> chase_rsi）
        → ⚠️ 短期过热，不建议一次性大额买入。

  恐慌错杀出机会：距高点深跌（< panic_drop%）且 RSI 超卖（< panic_rsi）
        → 🟢 历史低位区域，允许提高定投金额。

阈值来自 strategy_config('discipline')，改参数不改代码。
RSI 复用 src.indicators.RSI（14 日），距高点用回撤模块的 pct_from_high。
"""
from __future__ import annotations

_DEFAULTS = {"chase_gap": 5.0, "chase_rsi": 70.0, "panic_drop": -20.0, "panic_rsi": 35.0}


def _params() -> dict[str, float]:
    try:
        from monitor import database as db
        p = db.get_strategy_params("discipline")
        return {**_DEFAULTS, **p} if p else dict(_DEFAULTS)
    except Exception:  # noqa: BLE001
        return dict(_DEFAULTS)


def compute_rsi(df, period: int = 14) -> float | None:
    """取最新一日 RSI（14）。数据不足返回 None。"""
    if df is None or len(df) < period + 1:
        return None
    from src.indicators import RSI
    vals = RSI(df["Close"].to_numpy(), period)
    last = vals[-1]
    return None if last != last else round(float(last), 1)  # NaN 保护


def check_discipline(pct_from_high: float | None, rsi: float | None) -> dict:
    """
    返回：{state, emoji, label, action, rsi, pct_from_high}
    state ∈ {chase_high(追高), panic_opportunity(恐慌机会), normal(正常), unknown}
    """
    if pct_from_high is None or rsi is None:
        return {"state": "unknown", "emoji": "⚪", "label": "数据不足",
                "action": "", "rsi": rsi, "pct_from_high": pct_from_high}

    p = _params()

    # 追高：接近高点 + RSI 过热
    if pct_from_high > -p["chase_gap"] and rsi > p["chase_rsi"]:
        return {"state": "chase_high", "emoji": "⚠️", "label": "短期过热",
                "action": "接近 52 周高点且 RSI 过热，不建议一次性大额买入",
                "rsi": rsi, "pct_from_high": pct_from_high}

    # 恐慌机会：深跌 + RSI 超卖
    if pct_from_high < p["panic_drop"] and rsi < p["panic_rsi"]:
        return {"state": "panic_opportunity", "emoji": "🟢", "label": "历史低位区域",
                "action": "深度回撤且 RSI 超卖，允许提高定投金额",
                "rsi": rsi, "pct_from_high": pct_from_high}

    return {"state": "normal", "emoji": "🟢", "label": "纪律正常",
            "action": "", "rsi": rsi, "pct_from_high": pct_from_high}
