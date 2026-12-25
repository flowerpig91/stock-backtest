#!/usr/bin/env python3
"""生成 Docker 演示用的模拟数据 SQL（仅含虚构数据，不含任何真实用户信息）。

输出默认写到 docker/mysql/02-demo-data.sql，由 docker-compose 在首次初始化 MySQL
时（紧接 sql/init.sql 之后）自动导入。

数据由固定随机种子生成，同样的 --end-date 得到完全相同的 SQL。行情为随机游走，
不对应任何真实 ETF 的历史价格；ETF 代码/名称仅用于让界面看起来真实。

用法：
    python scripts/generate_demo_sql.py                    # 以今天为终点
    python scripts/generate_demo_sql.py --end-date 2026-12-25
    python scripts/generate_demo_sql.py --days 420 --seed 7

演示账号：demo / demo1234（见 DEMO_USERNAME / DEMO_PASSWORD）。

生成逻辑只依赖标准库，因此可在没有项目依赖的机器上运行。
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import random
import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "docker" / "mysql" / "02-demo-data.sql"

DEMO_USERNAME = "demo"
DEMO_PASSWORD = "demo1234"
DEMO_DISPLAY_NAME = "演示账号"
USER_ID = 1
STRATEGY_VERSION = "v1.0"
RULE_VERSION = "demo-v1"
PBKDF2_ITERATIONS = 310_000  # 必须与 monitor/auth.py 保持一致

# 资金节奏（元）
INITIAL_DEPOSIT = 50_000.0
MONTHLY_INCOME = 13_000.0
MIN_CASH = 10_000.0


@dataclass(frozen=True)
class Etf:
    code: str
    name: str
    typ: str
    index_name: str
    qdii: bool
    start_price: float
    drift: float        # 年化漂移
    vol: float          # 年化波动
    pe: float
    pb: float


ETFS = [
    Etf("510300", "沪深300ETF", "宽基", "沪深300", False, 3.55, 0.07, 0.17, 12.4, 1.3),
    Etf("510500", "中证500ETF", "宽基", "中证500", False, 5.60, 0.05, 0.21, 24.8, 1.8),
    Etf("159915", "创业板ETF", "成长", "创业板指", False, 1.95, 0.02, 0.27, 30.5, 3.6),
    Etf("512890", "红利低波ETF", "红利", "红利低波", False, 1.05, 0.09, 0.12, 8.6, 0.9),
    Etf("513100", "纳指ETF", "海外", "纳斯达克100", True, 1.35, 0.16, 0.22, 29.5, 6.8),
    Etf("513500", "标普500ETF", "海外", "标普500", True, 1.80, 0.11, 0.16, 22.1, 4.7),
    Etf("518880", "黄金ETF", "商品", "黄金现货", False, 4.90, 0.14, 0.15, 0.0, 0.0),
    Etf("513180", "恒生科技ETF", "海外", "恒生科技", True, 0.62, 0.0, 0.30, 18.2, 2.4),
]
ETF_BY_CODE = {e.code: e for e in ETFS}

# 定投计划：金额(元/周)、周几、是否在深度回撤时加码
PLANS = [
    ("510300", 800.0, "wed", True),
    ("510500", 400.0, "wed", True),
    ("513100", 600.0, "wed", True),
    ("512890", 500.0, "wed", True),
    ("518880", 300.0, "wed", False),
]

# 一次性手动买入：(距起点天数, 代码, 金额)
MANUAL_BUYS = [
    (2, "159915", 8_000.0),
    (2, "513500", 8_000.0),
    (95, "159915", 3_000.0),
]

# 组合目标权重（占总资产，含现金）
TARGET_WEIGHTS = {
    "510300": 0.22, "510500": 0.12, "159915": 0.06, "512890": 0.12,
    "513100": 0.16, "513500": 0.04, "518880": 0.14, "cash": 0.14,
}

WEEKDAY_INDEX = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4}


# ───────────────────────── SQL 辅助 ─────────────────────────

def q(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        if isinstance(value, float):
            return repr(round(value, 6))
        return str(value)
    text = str(value).replace("\\", "\\\\").replace("'", "''")
    return f"'{text}'"


class Sql:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def comment(self, text: str) -> None:
        self.lines.append(f"\n-- {text}")

    def insert(self, table: str, columns: list[str], rows: list[list], batch: int = 200) -> None:
        if not rows:
            return
        cols = ",".join(f"`{c}`" for c in columns)
        for start in range(0, len(rows), batch):
            chunk = rows[start:start + batch]
            values = ",\n  ".join("(" + ",".join(q(v) for v in row) + ")" for row in chunk)
            self.lines.append(f"INSERT INTO `{table}` ({cols}) VALUES\n  {values};")

    def render(self) -> str:
        return "\n".join(self.lines) + "\n"


def hash_password(password: str, salt: bytes) -> str:
    b64 = lambda raw: base64.urlsafe_b64encode(raw).decode().rstrip("=")
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${b64(salt)}${b64(digest)}"


def weekdays(start: date, end: date) -> list[date]:
    days, current = [], start
    while current <= end:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


def iso(d: date) -> str:
    return d.isoformat()


def stamp(d: date, hh: int = 15, mm: int = 10, ss: int = 0) -> str:
    return f"{d.isoformat()} {hh:02d}:{mm:02d}:{ss:02d}"


# ───────────────────────── 行情 ─────────────────────────

def build_prices(rng: random.Random, days: list[date]) -> dict[str, list[dict]]:
    """每只 ETF 一条随机游走日线；最后一段刻意制造差异化的位置（有的回撤、有的新高）。"""
    # 终点偏移：让标的处在不同的 52 周位置，首页能同时看到「正常 / 机会 / 偏高」。
    tail_shift = {
        "510300": 0.00, "510500": -0.10, "159915": -0.22, "512890": 0.03,
        "513100": -0.13, "513500": 0.00, "518880": 0.04, "513180": -0.28,
    }
    series: dict[str, list[dict]] = {}
    n = len(days)
    for etf in ETFS:
        price = etf.start_price
        daily_mu = etf.drift / 252
        daily_sigma = etf.vol / math.sqrt(252)
        closes = []
        for i in range(n):
            ret = rng.gauss(daily_mu, daily_sigma)
            price = max(0.2, price * math.exp(ret))
            closes.append(price)
        # 把最后 45 个交易日线性拉向目标偏移，使终点位置可控。
        peak = max(closes)
        target = peak * (1.0 + tail_shift[etf.code]) if tail_shift[etf.code] < 0 else closes[-1]
        ramp = min(45, n // 3)
        if tail_shift[etf.code] < 0:
            gap = math.log(target / closes[-1])
        else:
            gap = math.log(1 + tail_shift[etf.code]) if tail_shift[etf.code] else 0.0
        for k in range(ramp):
            idx = n - ramp + k
            closes[idx] *= math.exp(gap * (k + 1) / ramp)
        rows = []
        prev = closes[0]
        for i, d in enumerate(days):
            close = closes[i]
            open_ = prev * (1 + rng.uniform(-0.004, 0.004))
            high = max(open_, close) * (1 + abs(rng.gauss(0, 0.004)))
            low = min(open_, close) * (1 - abs(rng.gauss(0, 0.004)))
            volume = float(int(rng.uniform(0.8, 1.6) * 1_800_000 / max(close, 0.5)))
            rows.append({"date": d, "open": round(open_, 3), "high": round(high, 3),
                         "low": round(low, 3), "close": round(close, 3), "volume": volume})
            prev = close
        series[etf.code] = rows
    return series


def range_stats(rows: list[dict], upto: int, window: int) -> dict:
    segment = rows[max(0, upto - window + 1): upto + 1]
    high_row = max(segment, key=lambda r: r["high"])
    low_row = min(segment, key=lambda r: r["low"])
    current = rows[upto]["close"]
    high, low = high_row["high"], low_row["low"]
    span = high - low
    return {
        "high": high, "high_date": iso(high_row["date"]),
        "low": low, "low_date": iso(low_row["date"]), "current": current,
        "pct_from_high": round((current - high) / high * 100, 2),
        "pct_above_low": round((current - low) / low * 100, 2),
        "position_pct": round((current - low) / span * 100, 2) if span > 0 else 50.0,
    }


def zone_of(position_pct: float) -> str:
    if position_pct >= 70:
        return "high"
    if position_pct >= 40:
        return "normal"
    if position_pct >= 15:
        return "low"
    return "extreme"


def premium_level(abs_pct: float) -> str:
    if abs_pct <= 1.5:
        return "green"
    if abs_pct <= 3.0:
        return "yellow"
    if abs_pct <= 5.0:
        return "red"
    return "strong"


def build_premium(rng: random.Random, days: list[date], series: dict[str, list[dict]]) -> dict[str, list[dict]]:
    base = {"513100": 1.1, "513500": 0.6, "513180": 0.4}
    spread = {"513100": 0.9, "513500": 0.45, "513180": 0.5}
    result: dict[str, list[dict]] = {}
    for code in base:
        rows, history = [], []
        level_mean = base[code]
        for i, d in enumerate(days):
            level_mean += (base[code] - level_mean) * 0.06 + rng.gauss(0, 0.08)
            pct = level_mean + rng.gauss(0, spread[code] * 0.35)
            # 个别日子溢价冲高（例如海外上涨而额度紧张）
            if rng.random() < 0.012:
                pct += rng.uniform(1.5, 3.4)
            if code == "513100" and i >= len(days) - 3:
                pct = max(pct, 3.2 + 0.25 * (len(days) - 1 - i))  # 末尾制造「溢价偏高」提示
            close = series[code][i]["close"]
            nav = round(close / (1 + pct / 100), 4)
            window = history[-180:]
            if window:
                srt = sorted(window)
                def pctile(p):
                    return round(srt[min(len(srt) - 1, int(p * (len(srt) - 1)))], 4)
                avg = round(statistics.fmean(window), 4)
                med = round(statistics.median(window), 4)
                p75, p90 = pctile(0.75), pctile(0.90)
                rank = round(sum(1 for v in window if v <= pct) / len(window) * 100, 2)
            else:
                avg = med = p75 = p90 = rank = None
            history.append(pct)
            rows.append({
                "date": d, "market_price": close, "iopv": nav, "unit_nav": nav,
                "premium_pct": round(pct, 4), "level": premium_level(abs(pct)),
                "avg_180": avg, "median_180": med, "p75_180": p75, "p90_180": p90,
                "percentile_180": rank,
            })
        result[code] = rows
    return result


# ───────────────────────── 账户模拟 ─────────────────────────

def simulate_account(rng: random.Random, days: list[date], series, premium):
    """按真实业务口径回放：入金 → 周定投 → 手动买入 → 一笔再平衡卖出。"""
    index_of = {d: i for i, d in enumerate(days)}
    start = days[0]
    cash = 0.0
    funds: list[dict] = []
    trades: list[dict] = []
    executions: list[dict] = []
    positions: dict[str, dict] = {}   # code -> {shares, avg_cost}
    snapshots: list[dict] = []
    peak_total = 0.0
    budget_months: dict[str, dict] = {}

    def add_fund(d, change_type, amount, source_type, note):
        nonlocal cash
        cash = round(cash + amount, 2)
        funds.append({"date": iso(d), "change_type": change_type, "amount": round(amount, 2),
                      "balance": cash, "source_type": source_type, "note": note})

    def fee_for(gross):
        return round(max(0.1, gross * 0.00012), 2)

    def trade(d, code, action, shares, price, exec_type, note, execution_ref=None):
        nonlocal cash
        gross = round(shares * price, 4)
        fee = fee_for(gross)
        net = round(gross + fee, 2) if action == "buy" else round(gross - fee, 2)
        pos = positions.setdefault(code, {"shares": 0.0, "avg_cost": 0.0})
        realized = 0.0
        if action == "buy":
            new_shares = pos["shares"] + shares
            pos["avg_cost"] = (pos["shares"] * pos["avg_cost"] + shares * price) / new_shares
            pos["shares"] = new_shares
        else:
            realized = (price - pos["avg_cost"]) * shares - fee
            pos["shares"] -= shares
            if pos["shares"] <= 1e-9:
                pos["shares"], pos["avg_cost"] = 0.0, 0.0
        add_fund(d, action, -net if action == "buy" else net, "trade", f"{action} {code} {shares:g}@{price}")
        record = {"date": iso(d), "code": code, "action": action, "shares": float(shares),
                  "price": price, "gross_amount": gross, "fee": fee, "net_amount": net,
                  "note": note, "execution_type": exec_type, "execution_ref": execution_ref,
                  "realized": realized}
        trades.append(record)
        return record

    def lots(amount, price):
        return max(100, int(round(amount / price / 100.0)) * 100)

    manual_by_day = {}
    for offset, code, amount in MANUAL_BUYS:
        manual_by_day.setdefault(days[min(offset, len(days) - 1)], []).append((code, amount))

    plan_start = days[min(8, len(days) - 1)]
    plan_rows = {}
    for code, amount, weekday, boost in PLANS:
        first = plan_start + timedelta(days=(WEEKDAY_INDEX[weekday] - plan_start.weekday()) % 7)
        plan_rows[code] = {"code": code, "amount": amount, "weekday": weekday, "boost": boost, "first": first}

    sell_day = days[int(len(days) * 0.55)]
    sold = False
    last_month = None

    for d in days:
        i = index_of[d]
        month = d.strftime("%Y-%m")
        # 入金：起点本金 + 每月第一个交易日工资/收入
        if d == start:
            add_fund(d, "deposit", INITIAL_DEPOSIT, "deposit", "初始投入本金")
        if month != last_month:
            if last_month is not None:
                add_fund(d, "income", MONTHLY_INCOME, "deposit", f"{month} 月度投资入金")
            budget_months[month] = {"period": month, "first_day": d}
            last_month = month

        for code, amount in manual_by_day.get(d, []):
            price = series[code][i]["close"]
            shares = lots(amount, price)
            if shares * price + 5 <= cash - MIN_CASH * 0.2:
                trade(d, code, "buy", shares, price, "manual_buy", "手动加仓")

        # 一笔再平衡：卖出涨幅较大的宽基，现金回流
        if not sold and d >= sell_day and positions.get("510300", {}).get("shares", 0) >= 1000:
            price = series["510300"][i]["close"]
            if price > positions["510300"]["avg_cost"]:
                trade(d, "510300", "sell", 400, price, "sell", "再平衡：宽基占比超目标，卖出部分")
                sold = True

        # 周定投
        for code, plan in plan_rows.items():
            if d.weekday() != WEEKDAY_INDEX[plan["weekday"]] or d < plan["first"]:
                continue
            etf = ETF_BY_CODE[code]
            row = series[code][i]
            price = row["close"]
            rs = range_stats(series[code], i, 252)
            drawdown = rs["pct_from_high"]
            amount = plan["amount"]
            multiplier = 1.0
            if plan["boost"]:
                if drawdown <= -25:
                    multiplier = 1.5
                elif drawdown <= -15:
                    multiplier = 1.4
                elif drawdown <= -10:
                    multiplier = 1.2
            prem = None
            if etf.qdii and code in premium:
                prem = premium[code][i]["premium_pct"]
            action = "base" if multiplier == 1.0 else "enhance"
            suggested = round(amount * multiplier, 2)
            status = "completed"
            reason = f"52周回撤 {drawdown:.1f}%，按计划金额 {amount:.0f} 元定投。"
            if multiplier > 1:
                reason = f"52周回撤 {drawdown:.1f}%，进入关注区间，本期建议加码至 {suggested:.0f} 元（×{multiplier}）。"
            if prem is not None and prem > 3.0:
                action, status, suggested = "wait", "waited", 0.0
                reason = f"场内溢价 {prem:.2f}% 偏高，本周暂停场内买入，等待溢价回落。"
            elif rng.random() < 0.04:
                status = "missed"
                reason += " （忘记执行，已错过窗口）"
            available = cash - MIN_CASH * 0.5
            execution = {
                "code": code, "scheduled_date": iso(d),
                "window_end": iso(d + timedelta(days=6)), "planned_amount": amount,
                "suggested_amount": suggested, "action": action, "status": status,
                "actual_amount": 0.0, "available_cash": round(cash, 2),
                "reason": reason, "month": month, "trade": None,
            }
            if status == "completed":
                shares = lots(suggested, price)
                cost = shares * price
                if cost + fee_for(cost) > available:
                    execution["status"] = "skipped"
                    execution["action"] = "wait"
                    execution["suggested_amount"] = 0.0
                    execution["reason"] = "可用现金接近安全垫，本期跳过。"
                else:
                    kind = "enhanced_dca" if action == "enhance" else "scheduled_dca"
                    rec = trade(d, code, "buy", shares, price, kind,
                                "定投加码" if action == "enhance" else "按计划定投",
                                execution_ref=len(executions))
                    execution["actual_amount"] = rec["net_amount"]
                    execution["trade"] = rec
            executions.append(execution)

        # 当日资产快照
        stock_value = stock_cost = 0.0
        for code, pos in positions.items():
            if pos["shares"] > 0:
                stock_value += pos["shares"] * series[code][i]["close"]
                stock_cost += pos["shares"] * pos["avg_cost"]
        total = stock_value + cash
        peak_total = max(peak_total, total)
        snapshots.append({
            "date": iso(d), "total_asset": round(total, 2), "stock_value": round(stock_value, 2),
            "stock_cost": round(stock_cost, 2), "cash": round(cash, 2),
            "position_ratio": round(stock_value / total, 4) if total else 0.0,
            "profit_loss": round(stock_value - stock_cost, 2),
            "profit_rate": round((stock_value - stock_cost) / stock_cost, 4) if stock_cost else 0.0,
            "max_drawdown": round((total - peak_total) / peak_total, 4) if peak_total else 0.0,
        })

    return {
        "funds": funds, "trades": trades, "executions": executions,
        "positions": positions, "snapshots": snapshots, "cash": cash,
        "months": budget_months, "plans": plan_rows,
    }


# ───────────────────────── 主体 ─────────────────────────

def generate(end: date, span_days: int, seed: int, database: str = "stock"):
    rng = random.Random(seed)
    # 终点落在最近一个工作日之前或当天：行情只含工作日。
    start = end - timedelta(days=span_days)
    days = weekdays(start, end)
    if not days:
        raise SystemExit("日期区间内没有交易日")
    last_day = days[-1]
    series = build_prices(rng, days)
    premium = build_premium(rng, days, series)
    account = simulate_account(rng, days, series, premium)
    sql = Sql()
    created = stamp(days[0], 9, 0)
    now_ts = stamp(last_day, 15, 30)

    sql.lines.append(
        "-- ETF Keep 演示数据（全部为虚构的模拟数据，仅用于功能演示）。\n"
        "-- 由 scripts/generate_demo_sql.py 生成，请勿手工修改；需要刷新日期时重新运行该脚本。\n"
        f"-- 数据区间：{iso(days[0])} ~ {iso(last_day)}；演示账号：{DEMO_USERNAME} / {DEMO_PASSWORD}\n"
        f"SET NAMES utf8mb4;\nUSE `{database}`;\nSET FOREIGN_KEY_CHECKS = 0;"
    )

    # ── 用户 ──
    sql.comment("演示用户")
    salt = bytes(rng.randrange(256) for _ in range(16))
    sql.insert("users", ["id", "username", "email", "password_hash", "display_name", "role",
                         "status", "created_at"],
               [[USER_ID, DEMO_USERNAME, None, hash_password(DEMO_PASSWORD, salt),
                 DEMO_DISPLAY_NAME, "admin", "active", created]])

    # ── 标的 / 目录 ──
    sql.comment("公共标的与 ETF 目录")
    instrument_rows, catalog_rows, provider_rows = [], [], []
    for idx, etf in enumerate(ETFS, start=1):
        exchange = "SH" if etf.code.startswith(("5", "6")) else "SZ"
        market_label = "QDII" if etf.qdii else "A股"
        instrument_rows.append([idx, "CN", exchange, etf.code, etf.name, "etf", "CNY",
                                "Asia/Shanghai", "active", created, created])
        catalog_rows.append([
            etf.code, idx, etf.name, None, etf.index_name, market_label,
            "overseas" if etf.qdii else "cn", etf.typ, "CNY", 1 if etf.qdii else 0, 1,
            f"{etf.code} {etf.name} {etf.index_name}", created, created])
        prefix = "sh" if exchange == "SH" else "sz"
        provider_rows.append([idx, "akshare", etf.code, None, created, created])
        provider_rows.append([idx, "baostock", f"{prefix}.{etf.code}", None, created, created])
    sql.insert("instrument", ["instrument_id", "market", "exchange", "symbol", "name",
                              "instrument_type", "currency", "timezone", "status",
                              "created_at", "updated_at"], instrument_rows)
    sql.insert("etf_catalog", ["code", "instrument_id", "name", "benchmark_id", "index_name",
                               "market", "region", "type", "currency", "is_qdii", "enabled",
                               "search_keywords", "created_at", "updated_at"], catalog_rows)
    sql.insert("instrument_provider_symbol",
               ["instrument_id", "provider", "provider_symbol", "metadata_json",
                "created_at", "updated_at"], provider_rows)
    instrument_id = {etf.code: idx for idx, etf in enumerate(ETFS, start=1)}

    # ── 行情日线 / 净值 / 溢价 ──
    sql.comment("日线行情（随机游走，非真实行情）")
    bar_rows = []
    for etf in ETFS:
        iid = instrument_id[etf.code]
        for row in series[etf.code]:
            bar_rows.append([iid, iso(row["date"]), "forward", row["open"], row["high"],
                             row["low"], row["close"], row["volume"], "demo", etf.code,
                             stamp(row["date"], 15, 0), stamp(row["date"], 15, 5), "demo-seed",
                             "valid", "v1", stamp(row["date"], 15, 5)])
    sql.insert("market_daily_bar",
               ["instrument_id", "trade_date", "adjustment", "open", "high", "low", "close",
                "volume", "provider", "provider_symbol", "provider_time", "fetched_at",
                "batch_id", "quality_status", "data_version", "created_at"],
               bar_rows, batch=500)

    sql.comment("QDII 溢价与单位净值")
    nav_rows, premium_rows = [], []
    for code, rows in premium.items():
        iid = instrument_id[code]
        for row in rows:
            nav_rows.append([iid, iso(row["date"]), row["unit_nav"], "demo",
                             stamp(row["date"], 20, 0), "demo-seed", "valid",
                             stamp(row["date"], 20, 0)])
            premium_rows.append([iso(row["date"]), code, row["market_price"], row["iopv"],
                                 row["unit_nav"], row["premium_pct"], row["level"], "demo", "ok",
                                 row["avg_180"], row["median_180"], row["p75_180"],
                                 row["p90_180"], row["percentile_180"],
                                 stamp(row["date"], 15, 10), stamp(row["date"], 15, 10)])
    sql.insert("fund_nav_fact", ["instrument_id", "nav_date", "unit_nav", "provider",
                                 "fetched_at", "batch_id", "quality_status", "created_at"],
               nav_rows, batch=500)
    sql.insert("premium_history",
               ["date", "code", "market_price", "iopv", "unit_nav", "premium_pct", "level",
                "source", "data_status", "avg_180", "median_180", "p75_180", "p90_180",
                "percentile_180", "created_at", "updated_at"], premium_rows, batch=500)

    # ── 区间指标 / 每日报告（近 30 天）/ 估值 / 机会快照 ──
    sql.comment("价格区间指标、每日位置报告、估值与公共机会快照")
    recent_idx = list(range(max(0, len(days) - 30), len(days)))
    range_rows, report_rows, opp_rows, val_rows = [], [], [], []
    for etf in ETFS:
        rows = series[etf.code]
        for i in recent_idx:
            d = days[i]
            r52 = range_stats(rows, i, 252)
            prem_row = premium.get(etf.code, [None] * len(days))[i]
            level = prem_row["level"] if prem_row else None
            zone = zone_of(r52["position_pct"])
            attention = "high" if zone in ("low", "extreme") or level in ("red", "strong") else "normal"
            note = (f"位于52周区间 {r52['position_pct']:.0f}% 分位，距高点 {r52['pct_from_high']:.1f}%")
            if prem_row:
                note += f"，场内溢价 {prem_row['premium_pct']:.2f}%"
            report_rows.append([iso(d), etf.code, etf.name, rows[i]["close"], "ok",
                                r52["position_pct"], zone, attention,
                                "unavailable" if etf.pe == 0 else ("cheap" if etf.pe < 14 else "normal"),
                                "PE_HISTORY" if etf.pe else "UNAVAILABLE", "", "52周价格位置",
                                note, STRATEGY_VERSION])
            for window_name, window in (("60d", 60), ("120d", 120), ("250d", 250), ("52w", 252)):
                m = range_stats(rows, i, window)
                range_rows.append([iso(d), etf.code, window_name, m["high"], m["high_date"],
                                   m["low"], m["low_date"], m["current"], m["pct_from_high"],
                                   m["pct_above_low"], m["position_pct"]])
        # 公共机会快照：仅保存最近一天
        i = len(days) - 1
        r52 = range_stats(rows, i, 252)
        prem_row = premium.get(etf.code, [None] * len(days))[i]
        dd = r52["pct_from_high"]
        opp_level = 3 if dd <= -25 else 2 if dd <= -15 else 1 if dd <= -10 else 0
        label = ["正常观察", "关注区域", "机会区域", "深度机会"][opp_level]
        action = "observe"
        reasons = [f"距52周高点 {dd:.1f}%"]
        if prem_row and prem_row["premium_pct"] > 3:
            action = "wait_for_premium"
            reasons.append(f"溢价 {prem_row['premium_pct']:.2f}% 偏高")
        elif opp_level >= 2:
            action = "enhance"
        opp_rows.append([etf.code, iso(days[i]), dd, r52["position_pct"],
                         prem_row["premium_pct"] if prem_row else None, opp_level, label,
                         action, "；".join(reasons), json.dumps(["drawdown"], ensure_ascii=False),
                         RULE_VERSION, "fresh", now_ts])
        if etf.pe:
            iid = instrument_id[etf.code]
            pe_pct = round(min(95, max(5, 50 + rng.gauss(0, 18))), 1)
            rating = "低估" if pe_pct < 25 else "合理偏低" if pe_pct < 45 else "合理" if pe_pct < 65 else "合理偏高" if pe_pct < 85 else "高估"
            payload = {"available": True, "rating": rating, "pe": etf.pe, "pb": etf.pb,
                       "pe_percentile": pe_pct, "note": f"PE {etf.pe}，位于近十年 {pe_pct}% 分位（演示数据）"}
            val_rows.append([iid, iso(last_day), "demo", json.dumps(payload, ensure_ascii=False),
                             now_ts, "demo-seed", "valid", now_ts])
    sql.insert("range_metrics", ["date", "code", "range_type", "high", "high_date", "low",
                                 "low_date", "current", "pct_from_high", "pct_above_low",
                                 "position_pct"], range_rows, batch=500)
    sql.insert("daily_position_report",
               ["date", "code", "name", "current_price", "price_status", "range_position_pct",
                "position_zone", "attention_level", "valuation_status", "valuation_source",
                "valuation_note", "rule_name", "signal_reason", "strategy_version"], report_rows)
    sql.insert("etf_opportunity_snapshot",
               ["code", "date", "pct_from_high", "position_52w_pct", "premium_pct",
                "opportunity_level", "opportunity_label", "market_action", "reason",
                "reason_codes", "rule_version", "data_status", "generated_at"], opp_rows)
    sql.insert("market_valuation_fact", ["instrument_id", "valuation_date", "provider",
                                         "payload_json", "fetched_at", "batch_id",
                                         "quality_status", "created_at"], val_rows)

    # ── 市场状态 / 隔夜参考 / 信号 ──
    sql.comment("市场状态、隔夜外盘、信号")
    state_rows, overnight_rows = [], []
    for i in recent_idx:
        zones = [zone_of(range_stats(series[e.code], i, 252)["position_pct"]) for e in ETFS]
        low_ratio = sum(1 for z in zones if z in ("low", "extreme")) / len(zones)
        state = "cheap" if low_ratio >= 0.5 else "normal"
        state_rows.append([iso(days[i]), state, "多数标的处于区间低位" if state == "cheap" else ""])
        for bench in ("QQQ", "SPY"):
            overnight_rows.append([iso(days[i]), bench, round(rng.gauss(0.15, 0.9), 2)])
    sql.insert("market_state_daily", ["date", "market_state", "note"], state_rows)
    sql.insert("overnight_reference", ["date", "benchmark", "change_pct"], overnight_rows)

    signal_rows = []
    for etf in ETFS:
        i = len(days) - 1
        dd = range_stats(series[etf.code], i, 252)["pct_from_high"]
        if dd <= -10:
            level = "extreme" if dd <= -25 else "opportunity" if dd <= -15 else "watch"
            signal_rows.append([stamp(last_day, 10, 31), etf.code, "drawdown", level, dd,
                                f"{etf.name} 距52周高点 {dd:.1f}%，进入{ '极端' if level == 'extreme' else '机会' if level == 'opportunity' else '关注' }区域",
                                None, None, STRATEGY_VERSION])
        prem = premium.get(etf.code)
        if prem and prem[i]["premium_pct"] > 3:
            signal_rows.append([stamp(last_day, 10, 32), etf.code, "premium",
                                prem[i]["level"], prem[i]["premium_pct"],
                                f"{etf.name} 场内溢价 {prem[i]['premium_pct']:.2f}%，建议暂停场内追买",
                                None, None, STRATEGY_VERSION])
    sql.insert("signal_history", ["ts", "code", "signal_type", "level", "signal_value",
                                  "reason", "viewed_at", "handled_at", "strategy_version"],
               signal_rows)

    # ── 关注 / 组合 ──
    sql.comment("关注列表与目标组合")
    watch_rows = [[USER_ID, instrument_id[e.code], "active", created, created, None] for e in ETFS]
    sql.insert("user_watchlist", ["user_id", "instrument_id", "status", "created_at",
                                  "updated_at", "deleted_at"], watch_rows)
    sql.insert("user_portfolios", ["id", "user_id", "name", "status", "is_default",
                                   "created_at", "updated_at"],
               [[1, USER_ID, "我的长期组合", "active", 1, created, created]])
    alloc_rows = []
    for key, weight in TARGET_WEIGHTS.items():
        asset_type = "cash" if key == "cash" else "etf"
        alloc_rows.append([1, asset_type, key, weight, round(weight * 0.6, 4),
                           round(min(1.0, weight * 1.5), 4), "active", created, created])
    sql.insert("portfolio_allocations",
               ["portfolio_id", "asset_type", "asset_key", "target_weight", "min_weight",
                "max_weight", "status", "created_at", "updated_at"], alloc_rows)

    # ── 定投计划 ──
    sql.comment("定投计划")
    plan_ids = {}
    plan_rows = []
    for n, (code, plan) in enumerate(account["plans"].items(), start=1):
        plan_ids[code] = n
        plan_rows.append([
            n, USER_ID, instrument_id[code], code, plan["amount"], "weekly",
            json.dumps({"frequency": "weekly", "weekday": plan["weekday"],
                        "start_date": iso(plan["first"])}, ensure_ascii=False),
            json.dumps({"enabled": plan["boost"], "max_multiplier": 1.5 if plan["boost"] else 1.0},
                       ensure_ascii=False),
            "active", created, created])
    sql.insert("investment_plan", ["id", "user_id", "instrument_id", "code", "amount",
                                   "frequency", "execute_rule", "boost_rule", "status",
                                   "created_at", "updated_at"], plan_rows)

    # ── 入金计划 ──
    sql.comment("月度入金计划")
    income_by_month: dict[str, float] = {}
    for fund in account["funds"]:
        if fund["change_type"] in ("deposit", "income") and fund["amount"] > 0:
            income_by_month[fund["date"][:7]] = income_by_month.get(fund["date"][:7], 0.0) + fund["amount"]
    budget_ids = {}
    budget_rows = []
    current_month = last_day.strftime("%Y-%m")
    for n, month in enumerate(sorted(account["months"]), start=1):
        budget_ids[month] = n
        planned = INITIAL_DEPOSIT if month == days[0].strftime("%Y-%m") else MONTHLY_INCOME
        actual = round(income_by_month.get(month, 0.0), 2)
        budget_rows.append([n, USER_ID, month, planned, actual,
                            "active" if month == current_month else "closed",
                            "演示数据：每月固定入金", created, created])
    sql.insert("investment_budget", ["id", "user_id", "period", "planned_amount",
                                     "actual_amount", "status", "note", "created_at",
                                     "updated_at"], budget_rows)

    sql.comment("现金安全垫")
    sql.insert("cash_plan", ["user_id", "min_cash", "emergency_months", "monthly_invest_capacity",
                             "investment_capacity_source", "capacity_created_at",
                             "capacity_updated_at"],
               [[USER_ID, MIN_CASH, 3.0, MONTHLY_INCOME, "salary", created, created]])

    # ── 计划执行 / 交易 / 现金 ──
    sql.comment("计划执行实例")
    exec_rows = []
    for n, ex in enumerate(account["executions"], start=1):
        ex["id"] = n
        sd = date.fromisoformat(ex["scheduled_date"])
        exec_rows.append([
            n, plan_ids[ex["code"]], USER_ID, instrument_id[ex["code"]], ex["code"],
            ex["scheduled_date"], ex["window_end"], ex["planned_amount"],
            ex["suggested_amount"], ex["action"], ex["status"], "active", ex["actual_amount"],
            ex["available_cash"], MIN_CASH, round(ex["available_cash"] / MONTHLY_INCOME, 2),
            "sufficient", ex["suggested_amount"], ex["suggested_amount"], ex["reason"],
            stamp(sd, 9, 30), budget_ids.get(ex["month"]), "",
            stamp(sd, 9, 30), stamp(sd, 15, 10)])
    sql.insert("plan_execution",
               ["id", "plan_id", "user_id", "instrument_id", "code", "scheduled_date",
                "window_end", "planned_amount", "suggested_amount", "action", "status",
                "lifecycle_status", "actual_amount", "available_cash_snapshot",
                "min_cash_snapshot", "coverage_month_snapshot", "capacity_status",
                "funding_budget_amount", "rule_suggested_amount", "advice_reason",
                "advice_generated_at", "budget_id", "execution_note", "created_at",
                "updated_at"], exec_rows)

    sql.comment("交易流水")
    trade_rows = []
    for rec in account["trades"]:
        exec_id = account["executions"][rec["execution_ref"]]["id"] if rec["execution_ref"] is not None else None
        trade_rows.append([USER_ID, instrument_id[rec["code"]], rec["date"], rec["code"],
                           rec["action"], rec["shares"], rec["price"], rec["gross_amount"],
                           rec["fee"], rec["net_amount"], rec["note"], exec_id,
                           rec["execution_type"], "demo", None])
    sql.insert("trade_logs", ["user_id", "instrument_id", "date", "code", "action", "shares",
                              "price", "gross_amount", "fee", "net_amount", "note",
                              "plan_execution_id", "execution_type", "source",
                              "source_reference"], trade_rows, batch=300)

    sql.comment("现金流水")
    sql.insert("account_funds", ["user_id", "date", "change_type", "amount", "balance",
                                 "source_type", "note"],
               [[USER_ID, f["date"], f["change_type"], f["amount"], f["balance"],
                 f["source_type"], f["note"]] for f in account["funds"]], batch=300)

    sql.comment("当前持仓（与交易回放结果一致）")
    pos_rows = []
    last_trade = {}
    for rec in account["trades"]:
        last_trade[rec["code"]] = rec["date"]
    for code, pos in account["positions"].items():
        if pos["shares"] <= 0:
            continue
        mv = pos["shares"] * series[code][-1]["close"]
        pos_rows.append([USER_ID, instrument_id[code], code, round(pos["shares"], 4),
                         round(pos["avg_cost"], 6), round(mv, 2), "weighted",
                         stamp(date.fromisoformat(last_trade[code]), 15, 10), "trade_replay",
                         last_trade[code], None])
    sql.insert("position", ["user_id", "instrument_id", "code", "shares", "avg_cost",
                            "market_value", "cost_method", "updated_at", "position_source",
                            "source_as_of", "source_reference"], pos_rows)

    sql.comment("每日资产快照")
    sql.insert("portfolio_snapshots", ["user_id", "date", "total_asset", "stock_value",
                                       "stock_cost", "cash", "position_ratio", "profit_loss",
                                       "profit_rate", "max_drawdown"],
               [[USER_ID, s["date"], s["total_asset"], s["stock_value"], s["stock_cost"],
                 s["cash"], s["position_ratio"], s["profit_loss"], s["profit_rate"],
                 s["max_drawdown"]] for s in account["snapshots"]], batch=300)

    # ── 消息中心 ──
    sql.comment("消息中心")
    messages = []
    latest = account["snapshots"][-1]
    for etf in ETFS:
        dd = range_stats(series[etf.code], len(days) - 1, 252)["pct_from_high"]
        if dd <= -15:
            messages.append(("market_alert", "drawdown_opportunity", "drawdown", "warning",
                             f"{etf.name} 进入机会区域",
                             f"距52周高点 {dd:.1f}%，可按计划关注加码。",
                             f"{etf.name}（{etf.code}）当前距52周高点 {dd:.1f}%，已进入机会区域。"
                             "规则建议保持定投纪律，可在现金安全垫允许时小幅加码，不建议一次性重仓。",
                             etf.code, last_day, False))
    prem_now = premium["513100"][-1]
    if prem_now["premium_pct"] > 3:
        messages.append(("market_alert", "premium_alert", "premium", "critical",
                         "纳指ETF 场内溢价偏高",
                         f"溢价 {prem_now['premium_pct']:.2f}%，建议暂停场内追买。",
                         f"纳指ETF（513100）场内溢价 {prem_now['premium_pct']:.2f}%，超过 3% 关注线。"
                         "本周定投建议等待溢价回落，或改用场外渠道。", "513100", last_day, False))
    messages.append(("plan_reminder", "plan_due", "plan", "info", "本周定投提醒",
                     "周三有 5 笔定投计划待执行。",
                     "本周三的定投计划：沪深300ETF、中证500ETF、纳指ETF、红利低波ETF、黄金ETF。"
                     "请在窗口期内完成并记录交易。", None, last_day, False))
    messages.append(("system", "welcome", "system", "info", "欢迎体验 ETF Keep 演示环境",
                     "这里的数据均为模拟数据。",
                     f"当前环境导入了 {len(days)} 个交易日的模拟行情、{len(account['trades'])} 笔交易和 "
                     f"{len(account['executions'])} 次定投执行记录，可放心操作。", None, days[0], True))
    messages.append(("plan_reminder", "monthly_review", "plan", "info", "上月投资复盘已生成",
                     f"账户总资产 {latest['total_asset']:,.0f} 元。",
                     "上月按计划执行了全部定投，现金安全垫保持在目标范围内。", None,
                     last_day - timedelta(days=12), True))
    msg_rows = []
    for n, (cat, scene, mtype, severity, title, summary, content, code, when, read) in enumerate(messages, start=1):
        occurred = stamp(when, 10, 35)
        msg_rows.append([USER_ID, cat, scene, mtype, severity, None, None, title, summary, content,
                         json.dumps({"code": code, "demo": True}, ensure_ascii=False),
                         instrument_id.get(code) if code else None, "demo", str(n), None,
                         f"demo:{USER_ID}:{scene}:{code or 'all'}:{iso(when)}", iso(when),
                         occurred, stamp(when, 11, 0) if read else None, None, None, occurred])
    sql.insert("notification_message",
               ["user_id", "category", "scene", "message_type", "severity", "template_code",
                "template_version", "title", "summary", "content", "payload_json",
                "instrument_id", "source_type", "source_id", "source_event_id",
                "idempotency_key", "group_key", "occurred_at", "read_at", "archived_at",
                "expires_at", "created_at"], msg_rows)

    sql.lines.append("\nSET FOREIGN_KEY_CHECKS = 1;")
    return sql.render(), {
        "days": len(days), "start": iso(days[0]), "end": iso(last_day),
        "trades": len(account["trades"]), "executions": len(account["executions"]),
        "total_asset": latest["total_asset"], "cash": latest["cash"],
        "positions": {c: round(p["shares"]) for c, p in account["positions"].items() if p["shares"] > 0},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--end-date", default=date.today().isoformat(), help="数据终点，默认今天")
    parser.add_argument("--days", type=int, default=420, help="向前回溯的自然日数（默认 420）")
    parser.add_argument("--seed", type=int, default=20260101, help="随机种子")
    parser.add_argument("--database", default="stock", help="目标库名（默认 stock，需与 init.sql 一致）")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    end = datetime.strptime(args.end_date, "%Y-%m-%d").date()
    text, summary = generate(end, args.days, args.seed, args.database)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text, encoding="utf-8")
    print(f"已写入 {args.output}（{len(text) // 1024} KB）")
    for key, value in summary.items():
        print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
