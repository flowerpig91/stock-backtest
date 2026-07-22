"""
现金防线系统

现金是长期投资者的“大跌加仓能力”。仓位过高（现金过低）时，遇到机会也无弹药。
按现金占总资产的比例分四档（阈值来自 strategy_config('cash')，单位 %）：

  > green(50)     🟢 现金充足，具备大跌加仓能力
  30 ~ 50         🟢 正常
  10 ~ 30         🟡 黄色提醒，注意备用资金
  < red(10)       🔴 仓位过高，暂停新增投入
"""
from __future__ import annotations

_DEFAULTS = {"red": 10.0, "yellow": 30.0, "green": 50.0}


def _params() -> dict[str, float]:
    try:
        from monitor import database as db
        p = db.get_strategy_params("cash")
        return {**_DEFAULTS, **p} if p else dict(_DEFAULTS)
    except Exception:  # noqa: BLE001
        return dict(_DEFAULTS)


def evaluate_cash(cash: float, total_asset: float) -> dict:
    """
    返回：{level, emoji, label, action, cash_ratio}
    level ∈ {red, yellow, normal, green, unknown}
    """
    if total_asset <= 0:
        return {"level": "unknown", "emoji": "⚪", "label": "无资产数据",
                "action": "未录入资金/持仓", "cash_ratio": None}

    ratio = cash / total_asset * 100
    p = _params()

    if ratio < p["red"]:
        r = ("red", "🔴", "仓位过高", "现金不足，暂停新增投入")
    elif ratio < p["yellow"]:
        r = ("yellow", "🟡", "现金偏低", "备用资金偏少，注意控制买入节奏")
    elif ratio < p["green"]:
        r = ("normal", "🟢", "正常", "现金比例正常，按计划执行")
    else:
        r = ("green", "🟢", "现金充足", "具备大跌加仓能力")

    level, emoji, label, action = r
    return {"level": level, "emoji": emoji, "label": label,
            "action": action, "cash_ratio": round(ratio, 1)}
