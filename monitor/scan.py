"""
每日扫描编排（Daily Scan）

一次扫描做的事：
  1. 拉实时快照（场内价 + IOPV），关注列表 ∪ 已持仓
  2. 每只 ETF 只加载一次历史日线，算 52 周回撤 + RSI；QDII 再算溢价
  3. 纪律检查（追高 / 恐慌机会）
  4. 资产计算（市值/盈亏/仓位）→ 现金防线 + 仓位控制
  5. 定投计划（正常 / 加码）
  6. 落库（价格 + 信号），汇总异常经 Telegram 推送
  7. 返回结构化结果给 summary 渲染

被 monitor.py（手动/cron 单次）与 scheduler.py（每日定时）复用。
"""
from __future__ import annotations

from datetime import date

from monitor import config, database as db
from monitor.fetch import get_realtime_snapshot
from monitor.strategy.premium import evaluate_premium
from monitor.strategy.drawdown import evaluate_drawdown
from monitor.strategy import discipline as disc
from monitor.strategy import cash_defense, allocation, dca_plan
from monitor.portfolio import asset_calculator as ac

# 各类信号的通知级别（只有 WARNING/CRITICAL 会实际推送）
_NOTIFY_LEVEL = {
    ("premium", "strong"): "CRITICAL",
    ("premium", "red"): "WARNING",
    ("drawdown", "opportunity"): "WARNING",
    ("drawdown", "extreme"): "WARNING",
    ("discipline", "chase_high"): "WARNING",
    ("discipline", "panic_opportunity"): "WARNING",
    ("cash", "red"): "CRITICAL",
    ("allocation", "over"): "WARNING",
}


def run_scan(codes: list[str] | None = None, record: bool = True,
             notify: bool = True) -> dict:
    """执行一次完整扫描，返回结构化结果（见模块文档）。"""
    watch_codes = codes or config.watchlist_codes()
    today = date.today().strftime("%Y-%m-%d")

    if record:
        db.init_db()

    # 已持仓但不在关注列表里的代码也要取价，才能算对总资产
    held = [p.code for p in db.get_positions(nonzero=True)]
    all_codes = list(dict.fromkeys(watch_codes + held))

    print(f"[扫描] {today} 开始扫描 {len(watch_codes)} 只关注 + {len(held)} 只持仓 ...")
    snapshots = get_realtime_snapshot(all_codes)
    prices = {c: v["price"] for c, v in snapshots.items() if v.get("price") is not None}

    name_by_code = {e.code: e.name for e in db.all_etf_info()}
    for c in watch_codes:
        name_by_code.setdefault(c, config.get_watch_item(c)["name"])

    items: list[dict] = []
    signals: list[dict] = []
    zone_by_code: dict[str, str] = {}
    opportunity_codes: set[str] = set()

    # ── 逐只：回撤 / RSI / 纪律 / 溢价 ──
    for code in watch_codes:
        watch = config.get_watch_item(code)
        name = name_by_code.get(code, code)
        snap = snapshots.get(code, {})
        rt_price = snap.get("price")

        df = _load_history(code)
        drawdown = evaluate_drawdown(code, current_price=rt_price, df=df)
        rsi = disc.compute_rsi(df) if df is not None else None
        discipline = disc.check_discipline(drawdown.get("pct_from_high"), rsi)

        premium = None
        if watch["qdii"]:
            premium = evaluate_premium(snap) if snap else \
                {"level": "unknown", "emoji": "⚪", "label": "无数据",
                 "action": "未取到实时快照", "premium_pct": None,
                 "price": None, "iopv": None}

        if not drawdown.get("error"):
            zone_by_code[code] = drawdown["zone"]
            if drawdown["zone"] in ("opportunity", "extreme"):
                opportunity_codes.add(code)

        item = {"code": code, "name": name, "region": watch["region"],
                "qdii": watch["qdii"], "snapshot": snap, "rsi": rsi,
                "premium": premium, "drawdown": drawdown, "discipline": discipline}
        items.append(item)

        if record:
            prem_pct = premium["premium_pct"] if premium else None
            db.record_price(today, code, snap.get("price"), snap.get("iopv"),
                            prem_pct, drawdown.get("pct_from_high"))

        signals.extend(_item_signals(item, record))

    # ── 组合层：资产 / 现金防线 / 仓位控制 ──
    asset = ac.calculate(prices)
    if record and asset["total_asset"] > 0:
        ac.snapshot(prices, date=today)

    cash = cash_defense.evaluate_cash(asset["cash"], asset["total_asset"])
    if cash.get("level") == "red":
        signals.append(_mk_signal("cash", "red", "现金", cash["cash_ratio"],
                                  f"现金比例 {cash['cash_ratio']}% — {cash['action']}", record))

    targets = [p for p in db.get_positions(nonzero=False) if (p.target_weight or 0) > 0]
    alloc = allocation.evaluate_allocation(asset, targets, name_by_code, opportunity_codes)
    for a in alloc:
        if a["state"] == "over":
            signals.append(_mk_signal("allocation", "over", a["name"], a["code"],
                                      f"{a['name']} 实际 {a['actual']}% > 目标 {a['target']}% — {a['action']}",
                                      record))

    # ── 定投计划 ──
    plan = dca_plan.build_plan(zone_by_code, name_by_code)

    result = {"as_of": today, "items": items, "asset": asset, "cash": cash,
              "allocation": alloc, "dca_plan": plan, "signals": signals}

    print(f"[扫描] 完成。触发 {len(signals)} 条信号。")
    if notify:
        _push(result)
    return result


# ─────────────────────────── 信号 ──────────────────────────────────

def _item_signals(item: dict, record: bool) -> list[dict]:
    """逐只标的的溢价 / 回撤 / 纪律信号。"""
    out = []
    code, name = item["code"], item["name"]

    prem = item["premium"]
    if prem and prem["level"] in ("red", "strong"):
        out.append(_mk_signal("premium", prem["level"], name, code,
                              f"{name} 溢价 {prem['premium_pct']:+.2f}%（{prem['label']}）— {prem['action']}",
                              record))

    dd = item["drawdown"]
    if not dd.get("error") and dd.get("zone") in config.DRAWDOWN_ALERT_KEYS:
        out.append(_mk_signal("drawdown", dd["zone"], name, code,
                              f"{name} 距 52 周高点 {dd['pct_from_high']:+.1f}%（{dd['label']}）— {dd['action']}",
                              record))

    d = item["discipline"]
    if d["state"] in ("chase_high", "panic_opportunity"):
        out.append(_mk_signal("discipline", d["state"], name, code,
                              f"{name} {d['label']}（RSI {d['rsi']}）— {d['action']}",
                              record))
    return out


def _mk_signal(stype: str, level: str, name: str, code, reason: str,
               record: bool) -> dict:
    notify_level = _NOTIFY_LEVEL.get((stype, level), "INFO")
    if record:
        db.record_signal(str(code), stype, level, reason)
    return {"type": stype, "level": level, "name": name, "code": code,
            "reason": reason, "notify_level": notify_level}


def _push(result: dict) -> None:
    """把需要推送的信号汇总成一条消息，经统一通知接口发出（只发 WARNING+）。"""
    from monitor.notification import send_notification

    order = {"CRITICAL": 2, "WARNING": 1, "INFO": 0}
    pushable = [s for s in result["signals"] if order.get(s["notify_level"], 0) >= 1]
    if not pushable:
        return

    top = "CRITICAL" if any(s["notify_level"] == "CRITICAL" for s in pushable) else "WARNING"
    lines = [f"🛡️ ETF 监控提醒  {result['as_of']}", ""]
    lines += [f"• {s['reason']}" for s in pushable]
    send_notification("\n".join(lines), level=top)


def _load_history(code: str):
    """加载历史日线（带缓存/重试）；失败返回 None，让回撤/RSI 优雅降级。"""
    from datetime import date as _date
    from src.data_loader import get_data
    try:
        return get_data(code, config.DEFAULT_START, _date.today().strftime("%Y-%m-%d"))
    except SystemExit:
        return None
    except Exception:  # noqa: BLE001
        return None
