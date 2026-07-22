"""
52 周位置 & 回撤决策系统

复用 src.range52w 计算 52 周高低点，但把“看数据”升级为“给动作”：
根据当前价距 52 周高点的回撤幅度，直接输出定投倍数与操作建议。

计算：
    drawdown = (当前价 - 52周最高) / 52周最高   （负数）

区间（见 config.DRAWDOWN_ZONES）：
     0 ~ -10%   🟢 正常区域   → 正常定投            (×1.0)
   -10 ~ -15%   🟡 关注区域   → 定投金额 ×1.2
   -15 ~ -25%   🟠 机会区域   → 定投金额 ×1.5
      < -25%    🔴 极端区域   → 重点关注

说明：当前价优先用**实时价**（更贴近“现在能不能买”），52 周高点用历史日线。
"""
from __future__ import annotations

from monitor.config import DRAWDOWN_ZONES, DEFAULT_START


def classify_drawdown(pct_from_high: float) -> dict:
    """把“距 52 周高点百分比”归入区间，返回决策字典。"""
    for low, high, key, emoji, label, mult, action in DRAWDOWN_ZONES:
        if low < pct_from_high <= high:
            return {"zone": key, "emoji": emoji, "label": label,
                    "multiplier": mult, "action": action,
                    "pct_from_high": round(pct_from_high, 2)}
    # 兜底（正收益/数据异常）→ 视为正常区域
    _, _, key, emoji, label, mult, action = DRAWDOWN_ZONES[0]
    return {"zone": key, "emoji": emoji, "label": label,
            "multiplier": mult, "action": action,
            "pct_from_high": round(pct_from_high, 2)}


def evaluate_drawdown(code: str, current_price: float | None = None,
                      start: str = DEFAULT_START, end: str | None = None,
                      df=None) -> dict:
    """
    算 52 周高低点，用实时价（若给）计算回撤并给出决策。

    df 可选：调用方已加载历史日线时传入，避免重复下载（scan 里回撤/RSI 共用同一份）。

    Returns（失败时含 "error"）：
        {code, current, high_52w, low_52w, position_pct, pct_from_high,
         zone, emoji, label, multiplier, action}
    """
    from datetime import date
    from src.range52w import get_52w_range, compute_52w_range

    end = end or date.today().strftime("%Y-%m-%d")
    try:
        if df is not None:
            r = compute_52w_range(df, ticker=code)
        else:
            r = get_52w_range(code, start=start, end=end)
    except SystemExit as e:  # data_loader 里失败会 sys.exit
        return {"code": code, "error": f"历史数据获取失败（exit {e.code}）"}
    except Exception as e:  # noqa: BLE001
        return {"code": code, "error": f"{type(e).__name__}: {e}"}

    high = r["high"]
    low = r["low"]
    # 优先用实时价，取不到则退回历史最后收盘
    current = current_price if current_price is not None else r["current"]
    pct_from_high = (current / high - 1) * 100 if high else 0.0
    span = high - low
    position = (current - low) / span * 100 if span > 0 else 100.0

    decision = classify_drawdown(pct_from_high)
    return {
        "code": code,
        "current": round(current, 3),
        "high_52w": high,
        "low_52w": low,
        "high_date": str(r["high_date"])[:10],
        "position_pct": round(position, 1),
        **decision,
    }


def format_drawdown_block(name: str, ev: dict) -> str:
    """把回撤决策格式化成醒目的文本块。"""
    if ev.get("error"):
        return f"⚠️ {name}  回撤分析不可用：{ev['error']}"
    lines = [
        f"{ev['emoji']} {name}",
        f"当前距 52 周高点：{ev['pct_from_high']:+.1f}%（进入{ev['label']}）",
        f"当前价 {ev['current']} / 52周高 {ev['high_52w']} / 52周低 {ev['low_52w']}",
        f"建议：{ev['action']}"
        + (f"（定投 ×{ev['multiplier']:.1f}）" if ev["multiplier"] != 1.0 else ""),
    ]
    return "\n".join(lines)
