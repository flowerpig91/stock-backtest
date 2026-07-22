"""
QDII 溢价率监控（最高优先级）

跨境 QDII-ETF（如纳指、标普、中概）因外汇额度受限，场内价格常明显偏离真实净值。
高溢价时场内追买 = 用高于净值的价格接盘，是长期投资者最容易踩的坑。

计算：
    premium = (场内价 - IOPV) / IOPV

规则（见 config.PREMIUM_RULES）：
    < 1.5%   🟢 正常  → 可正常定投
    1.5~3%   🟡 注意  → 减小场内买入
    3~5%     🔴 高风险 → 禁止场内追买
    > 5%     🚨 强提醒 → 暂停场内买入
"""
from __future__ import annotations

from monitor.config import PREMIUM_RULES


def _thresholds() -> dict[str, float | None]:
    """
    读取各等级上界。优先用 strategy_config 表（可在线改参数），
    读不到（未建库/无值）则回落到 config.PREMIUM_RULES 默认值。
    """
    defaults = {lvl: PREMIUM_RULES[lvl]["max"] for lvl in PREMIUM_RULES}
    try:
        from monitor import database as db
        p = db.get_strategy_params("premium")  # {green_max, yellow_max, red_max}
        if p:
            return {
                "green":  p.get("green_max",  defaults["green"]),
                "yellow": p.get("yellow_max", defaults["yellow"]),
                "red":    p.get("red_max",    defaults["red"]),
                "strong": None,
            }
    except Exception:  # noqa: BLE001  数据库不可用时静默回落
        pass
    return defaults


def compute_premium(price: float | None, iopv: float | None) -> float | None:
    """溢价率（%）。数据缺失或 IOPV 非正时返回 None。"""
    if price is None or iopv is None or iopv <= 0:
        return None
    return (price - iopv) / iopv * 100.0


def classify_premium(premium_pct: float | None) -> dict:
    """
    把溢价率归入等级，返回结论字典：
        {level, emoji, label, action, premium_pct}
    premium_pct 为 None（数据缺失）时返回 unknown 等级。阈值来自 strategy_config。
    """
    if premium_pct is None:
        return {"level": "unknown", "emoji": "⚪", "label": "无数据",
                "action": "未取到 IOPV，无法判断溢价", "premium_pct": None}

    maxes = _thresholds()
    # 折价（负溢价）视为对买入有利，归入 green
    for level in ("green", "yellow", "red", "strong"):
        rule = PREMIUM_RULES[level]
        upper = maxes.get(level, rule["max"])
        if upper is None or premium_pct < upper:
            return {
                "level": level,
                "emoji": rule["emoji"],
                "label": rule["label"],
                "action": rule["action"],
                "premium_pct": round(premium_pct, 2),
            }
    # 理论上不会走到这里（strong.max 为 None 会兜底）
    rule = PREMIUM_RULES["strong"]
    return {"level": "strong", "emoji": rule["emoji"], "label": rule["label"],
            "action": rule["action"], "premium_pct": round(premium_pct, 2)}


def evaluate_premium(snapshot: dict) -> dict:
    """
    输入 fetch.get_realtime_snapshot 的单条记录，输出溢价结论。
    结果包含原始价/净值，便于报告与入库。
    """
    price = snapshot.get("price")
    iopv = snapshot.get("iopv")
    premium = compute_premium(price, iopv)
    result = classify_premium(premium)
    result.update({"price": price, "iopv": iopv})
    return result


def format_premium_block(name: str, code: str, ev: dict) -> str:
    """把溢价结论格式化成醒目的文本块（终端 / 通知复用）。"""
    price = "—" if ev["price"] is None else f"{ev['price']:.3f}"
    iopv = "—" if ev["iopv"] is None else f"{ev['iopv']:.3f}"
    prem = "—" if ev["premium_pct"] is None else f"{ev['premium_pct']:+.2f}%"
    lines = [
        "=" * 28,
        f"{code} {name}",
        f"当前价格：{price}",
        f"IOPV    ：{iopv}",
        f"溢价率  ：{prem}",
        f"状态    ：{ev['emoji']} {ev['label']}",
        f"建议    ：{ev['action']}",
        "=" * 28,
    ]
    return "\n".join(lines)
