"""
每日结论组装（daily_position_report + range_metrics + 今日状态卡 + 市场整体状态）

被 monitor/scan.py 的完整扫描流程调用，复用 scan 里已经加载好的历史 df 和实时快照，
不重复发请求。落库口径：
  - price_status='missing' 时所有百分比字段写 NULL，不当 0 参与计算（历史 bug 的教训）。
  - attention_level 只表达"值不值得关注"，方向性判断放在 signal_reason 文字里。
  - 估值复用 src/valuation.py（已内置 QDII 降级逻辑），估值来源/原因一并落库。
  - 今日状态卡是纯展示层组装，不落库；confidence 是简单启发式，不是模型。
"""
from __future__ import annotations

from datetime import date as _date

from monitor.config import STRATEGY_VERSION
from monitor.strategy.action import classify_position_zone, decide_attention_level

_RANGE_TYPES = {"60d": 60, "120d": 120, "250d": 250}  # 52w 单独用 compute_52w_range

_ZONE_LABEL = {"high": "高位区域", "normal": "正常区域", "low": "低位区域",
              "extreme": "极端区域", "unknown": "数据不足"}


# ─────────────────────────── 估值 ──────────────────────────────────

def valuation_fields(code: str) -> dict:
    """只读Worker已持久化的估值事实，不访问外部Provider。"""
    from monitor.market_data import market_data_query

    v = market_data_query.get_latest_valuation(code)
    if v is None:
        return {"valuation_status": "unavailable", "valuation_source": "UNAVAILABLE",
                "valuation_note": "尚无已持久化估值事实"}
    if not v.get("available"):
        return {"valuation_status": "unavailable", "valuation_source": "UNAVAILABLE",
                "valuation_note": v.get("note", "")}

    rating = v.get("rating", "")
    status = {"低估": "cheap", "合理偏低": "cheap", "合理": "normal",
              "合理偏高": "expensive", "高估": "expensive"}.get(rating, "unavailable")
    source = "PE_HISTORY" if v.get("pe") else ("PB_HISTORY" if v.get("pb") else "UNAVAILABLE")
    return {"valuation_status": status, "valuation_source": source,
            "valuation_note": v.get("note", "")}


# ─────────────────────────── 主结论行 ──────────────────────────────

def build_row(date: str, code: str, name: str, rt_price: float | None,
             drawdown: dict, premium: dict | None) -> dict:
    """
    组装一行 daily_position_report。

    Args:
        drawdown: monitor.strategy.drawdown.evaluate_drawdown() 的输出
                  （含 position_pct / pct_from_high / zone 等）
        premium:  monitor.strategy.premium.evaluate_premium() 的输出或 None（非QDII）
    """
    price_status = "ok" if rt_price is not None else "missing"

    if price_status == "missing" or drawdown.get("error"):
        row = {
            "date": date, "code": code, "name": name,
            "current_price": None, "price_status": "missing",
            "range_position_pct": None, "position_zone": "unknown",
            "attention_level": "normal",
            "rule_name": "price_missing",
            "signal_reason": drawdown.get("error") or "当日价格获取失败，跳过位置判断",
            "strategy_version": STRATEGY_VERSION,
        }
        row.update(valuation_fields(code))
        return row

    position_pct = drawdown.get("position_pct")
    zone = classify_position_zone(position_pct)
    premium_level = premium.get("level") if premium else None
    attention = decide_attention_level(zone, premium_level)

    reasons = [f"距52周高点 {drawdown.get('pct_from_high', 0):+.1f}%（{_ZONE_LABEL.get(zone, zone)}）"]
    if premium and premium.get("premium_pct") is not None:
        reasons.append(f"溢价 {premium['premium_pct']:+.2f}%（{premium.get('label', '')}）")

    row = {
        "date": date, "code": code, "name": name,
        "current_price": rt_price, "price_status": "ok",
        "range_position_pct": position_pct, "position_zone": zone,
        "attention_level": attention,
        "rule_name": "drawdown_52w" if attention != "normal" else "normal",
        "signal_reason": "；".join(reasons),
        "strategy_version": STRATEGY_VERSION,
    }
    row.update(valuation_fields(code))
    return row


def build_range_metric_rows(date: str, code: str, df,
                            current_price: float | None = None) -> list[dict]:
    """60d/120d/250d/52w 四个窗口的画像，统一进 range_metrics。df 为空时返回空列表。"""
    if df is None or df.empty:
        return []

    from src.range52w import compute_trading_day_range, compute_52w_range

    out = []
    for range_type, days in _RANGE_TYPES.items():
        try:
            r = compute_trading_day_range(df, trading_days=days, ticker=code)
        except Exception:  # noqa: BLE001
            continue
        out.append(_range_row(date, code, range_type, r, current_price))

    try:
        r52 = compute_52w_range(df, ticker=code)
        out.append(_range_row(date, code, "52w", r52, current_price))
    except Exception:  # noqa: BLE001
        pass
    return out


def _range_row(date: str, code: str, range_type: str, r: dict,
               current_price: float | None = None) -> dict:
    current = float(current_price) if current_price is not None else float(r["current"])
    high = max(float(r["high"]), current)
    low = min(float(r["low"]), current)
    span = high - low
    return {
        "date": date, "code": code, "range_type": range_type,
        "high": high, "high_date": date if current > float(r["high"]) else str(r["high_date"])[:10],
        "low": low, "low_date": date if current < float(r["low"]) else str(r["low_date"])[:10],
        "current": current,
        "pct_from_high": round((current / high - 1) * 100, 2) if high else None,
        "pct_above_low": round((current / low - 1) * 100, 2) if low else None,
        "position_pct": round((current - low) / span * 100, 2) if span else 100.0,
    }


def persist(row: dict, range_rows: list[dict]) -> None:
    from monitor import database as db
    db.upsert_daily_report(row)
    for rr in range_rows:
        db.upsert_range_metric(**rr)


# ─────────────────────────── 今日状态卡 ─────────────────────────────

def build_status_card(row: dict, premium: dict | None = None,
                      rsi: float | None = None) -> dict:
    """
    输出"当前环境是什么"，不是"系统建议你做什么"——不返回 suggestion/建议动作，
    只返回客观状态描述 + 原因 + 中性参考语。

    confidence 启发式：
      可用维度数 = 有效参与判断的维度个数（valuation/premium/trend 里 unavailable 的不计入）
      方向一致数 = 各维度指向同一状态方向（偏低/中性/偏高）的个数
      confidence = high   可用维度>=3 且方向一致数==可用维度
                 = low    可用维度<=1，或方向明显冲突（如价格低位但估值偏贵）
                 = medium 其余情况
    """
    zone = row.get("position_zone", "unknown")
    valuation = row.get("valuation_status", "unavailable")

    reasons = [f"价格位置 {row.get('range_position_pct')}%" if row.get("range_position_pct") is not None
              else "价格数据不足"]

    dims = []  # 每个维度归一化成 -1(偏低/便宜) / 0(中性) / 1(偏高/贵)
    zone_dir = {"extreme": -1, "low": -1, "normal": 0, "high": 1}.get(zone)
    if zone_dir is not None:
        dims.append(zone_dir)

    if valuation != "unavailable":
        val_dir = {"cheap": -1, "normal": 0, "expensive": 1}.get(valuation)
        dims.append(val_dir)
        reasons.append(f"估值{ {'cheap': '偏低', 'normal': '正常', 'expensive': '偏高'}[valuation] }")
    else:
        reasons.append("估值数据不可用")

    if premium and premium.get("premium_pct") is not None:
        p = premium["premium_pct"]
        prem_dir = 1 if p >= 3.0 else (0 if p >= 0 else -1)
        dims.append(prem_dir)
        reasons.append(f"溢价{premium.get('label', '')}")
    elif premium is not None:
        reasons.append("溢价数据不可用")

    if rsi is not None:
        trend_dir = 1 if rsi > 70 else (-1 if rsi < 35 else 0)
        dims.append(trend_dir)
        reasons.append(f"RSI {rsi}")

    available = len(dims)
    agree = dims.count(dims[0]) if dims else 0
    if available >= 3 and agree == available:
        confidence = "high"
    elif available <= 1 or (dims and len(set(dims)) == len(dims) and available >= 2):
        confidence = "low"
    else:
        confidence = "medium"

    reference = {
        "extreme": "维持定投节奏，可参考财富规划页的熊市模拟做心理准备",
        "low": "保持原计划",
        "normal": "保持原计划",
        "high": "可适当提高关注" if valuation != "expensive" else "关注估值偏高，不建议加大投入",
        "unknown": "数据不足，暂不给参考",
    }.get(zone, "保持原计划")

    return {"state": _ZONE_LABEL.get(zone, zone), "reason": reasons,
            "reference": reference, "confidence": confidence}


# ─────────────────────────── 市场整体状态 ────────────────────────────

def compute_market_state(rows: list[dict], date: str | None = None) -> dict:
    """
    统计当天所有 daily_position_report 行的 position_zone / valuation_status 分布，
    多数（>=60%）落在 extreme → cheap（若同时多数估值也 cheap → 升级为 panic）；
    多数落在 high 且多数估值 expensive → expensive；其余 → normal。
    纯展示用的粗粒度标签，不参与任何自动决策。
    """
    date = date or _date.today().strftime("%Y-%m-%d")
    valid = [r for r in rows if r.get("price_status") == "ok"]
    if not valid:
        return {"date": date, "market_state": "normal", "note": "数据不足，默认正常"}

    n = len(valid)
    extreme_ratio = sum(1 for r in valid if r["position_zone"] == "extreme") / n
    high_ratio = sum(1 for r in valid if r["position_zone"] == "high") / n
    cheap_ratio = sum(1 for r in valid if r.get("valuation_status") == "cheap") / n
    expensive_ratio = sum(1 for r in valid if r.get("valuation_status") == "expensive") / n

    if extreme_ratio >= 0.6:
        if cheap_ratio >= 0.6:
            return {"date": date, "market_state": "panic",
                    "note": f"{n}只关注标的中 {extreme_ratio*100:.0f}% 处于极端低位且估值偏低"}
        return {"date": date, "market_state": "cheap",
                "note": f"{n}只关注标的中 {extreme_ratio*100:.0f}% 处于极端低位"}
    if high_ratio >= 0.6 and expensive_ratio >= 0.6:
        return {"date": date, "market_state": "expensive",
                "note": f"{n}只关注标的中 {high_ratio*100:.0f}% 处于高位且估值偏高"}
    return {"date": date, "market_state": "normal", "note": ""}
