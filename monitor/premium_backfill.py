"""历史溢价回补：未复权场内收盘价对同日单位净值。"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from monitor import database as db
from monitor.strategy.premium import classify_premium, compute_premium

logger = logging.getLogger(__name__)
SOURCE = "akshare_close_unit_nav"
NAV_SOURCE = "akshare_unit_nav"


def _fetch_unit_nav_history(code: str, start_arg: str, end_arg: str):
    """Fetch ETF unit NAV with a schema-tolerant Eastmoney fallback.

    AkShare currently assigns a fixed 13-column schema, while Eastmoney added
    the FHSP field and now returns 14 columns for some ETFs (for example
    588000).  Keep AkShare as the primary provider but parse named JSON fields
    when that upstream schema mismatch occurs.
    """
    import akshare as ak

    try:
        return ak.fund_etf_fund_info_em(
            fund=code, start_date=start_arg, end_date=end_arg
        )
    except ValueError as exc:
        message = str(exc)
        if "Length mismatch" not in message and "axis has" not in message:
            raise
        logger.warning("AkShare净值字段变化，改用原始字段解析：%s %s", code, message)
        return _fetch_unit_nav_history_fallback(code, start_arg, end_arg)


def _fetch_unit_nav_history_fallback(code: str, start_arg: str, end_arg: str):
    import math
    import time

    import pandas as pd
    import requests

    url = "https://api.fund.eastmoney.com/f10/lsjz"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                      "AppleWebKit/537.36 Chrome/120 Safari/537.36",
        "Referer": f"https://fundf10.eastmoney.com/jjjz_{code}.html",
    }
    page_size = 100
    params = {
        "fundCode": code,
        "pageIndex": 1,
        "pageSize": page_size,
        "startDate": f"{start_arg[:4]}-{start_arg[4:6]}-{start_arg[6:]}",
        "endDate": f"{end_arg[:4]}-{end_arg[4:6]}-{end_arg[6:]}",
        "_": round(time.time() * 1000),
    }
    response = requests.get(url, params=params, headers=headers, timeout=20)
    response.raise_for_status()
    payload = response.json()
    total_pages = max(1, math.ceil(int(payload.get("TotalCount") or 0) / page_size))
    records = list((payload.get("Data") or {}).get("LSJZList") or [])
    for page in range(2, total_pages + 1):
        params["pageIndex"] = page
        response = requests.get(url, params=params, headers=headers, timeout=20)
        response.raise_for_status()
        page_payload = response.json()
        records.extend((page_payload.get("Data") or {}).get("LSJZList") or [])
    if not records:
        return pd.DataFrame(columns=["净值日期", "单位净值"])
    # Parse by stable API keys instead of assigning names by column count.
    rows = pd.DataFrame({
        "净值日期": [record.get("FSRQ") for record in records],
        "单位净值": [record.get("DWJZ") for record in records],
    })
    rows["净值日期"] = pd.to_datetime(rows["净值日期"], errors="coerce").dt.date
    rows["单位净值"] = pd.to_numeric(rows["单位净值"], errors="coerce")
    return rows.dropna().sort_values("净值日期", ignore_index=True)


def sync_recent_unit_navs(codes: list[str], days: int = 14) -> dict:
    """增量同步最近已公布的单位净值；单只失败不会中断完整定时扫描。"""
    import pandas as pd

    from src.net import call_with_retry

    end = date.today()
    start = end - timedelta(days=max(days, 1) - 1)
    start_arg, end_arg = start.strftime("%Y%m%d"), end.strftime("%Y%m%d")
    results: dict[str, dict] = {}

    for code in codes:
        try:
            navs = call_with_retry(
                lambda code=code: _fetch_unit_nav_history(code, start_arg, end_arg),
                what=f"同步 {code} 最近单位净值",
            )
            if navs is None or navs.empty:
                raise ValueError("最近单位净值为空")

            rows = navs[["净值日期", "单位净值"]].copy()
            rows.columns = ["date", "unit_nav"]
            rows["date"] = pd.to_datetime(rows["date"], errors="coerce").dt.date
            rows["unit_nav"] = pd.to_numeric(rows["unit_nav"], errors="coerce")
            rows = rows.dropna()
            rows = rows[rows["unit_nav"] > 0]
            for row in rows.itertuples(index=False):
                db.upsert_unit_nav(str(row.date), code, float(row.unit_nav), NAV_SOURCE)

            latest = max((str(value) for value in rows["date"]), default=None)
            results[code] = {"written": len(rows), "latest_date": latest}
        except Exception as exc:  # noqa: BLE001
            logger.warning("同步 %s 最近单位净值失败：%s", code, exc)
            results[code] = {"written": 0, "error": str(exc)}

    written = sum(item["written"] for item in results.values())
    logger.info("最近单位净值同步完成：%d 只ETF，共写入 %d 条", len(codes), written)
    return {"start": str(start), "end": str(end), "written": written,
            "codes": results}


def backfill_nav_history(code: str, days: int = 183) -> dict:
    """非 QDII ETF 只回补单位净值，不计算没有业务意义的场内溢价。"""
    import pandas as pd

    from src.net import call_with_retry

    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=days - 1)
    start_arg, end_arg = start.strftime("%Y%m%d"), end.strftime("%Y%m%d")
    navs = call_with_retry(
        lambda: _fetch_unit_nav_history(code, start_arg, end_arg),
        what=f"获取 {code} 历史单位净值")
    if navs is None or navs.empty:
        raise ValueError("历史单位净值为空")

    rows = navs[["净值日期", "单位净值"]].copy()
    rows.columns = ["date", "unit_nav"]
    rows["date"] = pd.to_datetime(rows["date"]).dt.date
    rows["unit_nav"] = pd.to_numeric(rows["unit_nav"], errors="coerce")
    rows = rows.dropna()
    rows = rows[rows["unit_nav"] > 0]
    for row in rows.itertuples(index=False):
        db.record_premium(
            str(row.date), code, None, None, None, "nav_only", NAV_SOURCE, "ok",
            unit_nav=float(row.unit_nav))

    written = len(rows)
    logger.info("历史净值回补完成：%s %s 至 %s，共 %d 个样本", code, start, end, written)
    return {"code": code, "start": str(start), "end": str(end), "days": days,
            "written": written, "source": NAV_SOURCE, "data_type": "unit_nav"}


def backfill_premium_history(code: str, days: int = 183) -> dict:
    """获取截至昨天的历史收盘价/单位净值交集并幂等写入 premium_history。"""
    import akshare as ak
    import pandas as pd

    from src.net import call_with_retry

    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=days - 1)
    start_arg, end_arg = start.strftime("%Y%m%d"), end.strftime("%Y%m%d")

    prices = call_with_retry(
        lambda: ak.fund_etf_hist_em(symbol=code, period="daily",
                                    start_date=start_arg, end_date=end_arg, adjust=""),
        what=f"获取 {code} 历史场内收盘价")
    navs = call_with_retry(
        lambda: _fetch_unit_nav_history(code, start_arg, end_arg),
        what=f"获取 {code} 历史单位净值")

    if prices is None or prices.empty:
        raise ValueError("历史场内价格为空")
    if navs is None or navs.empty:
        raise ValueError("历史单位净值为空")

    p = prices[["日期", "收盘"]].copy()
    p.columns = ["date", "market_price"]
    n = navs[["净值日期", "单位净值"]].copy()
    n.columns = ["date", "unit_nav"]
    p["date"] = pd.to_datetime(p["date"]).dt.date
    n["date"] = pd.to_datetime(n["date"]).dt.date
    p["market_price"] = pd.to_numeric(p["market_price"], errors="coerce")
    n["unit_nav"] = pd.to_numeric(n["unit_nav"], errors="coerce")

    merged = p.merge(n, on="date", how="inner").dropna()
    merged = merged[(merged["market_price"] > 0) & (merged["unit_nav"] > 0)]
    written = 0
    for row in merged.itertuples(index=False):
        premium_pct = compute_premium(float(row.market_price), float(row.unit_nav))
        if premium_pct is None:
            continue
        level = classify_premium(premium_pct)["level"]
        status = "invalid_outlier" if abs(premium_pct) > 30 else "ok"
        db.record_premium(str(row.date), code, float(row.market_price),
                          None, round(premium_pct, 2), level, SOURCE, status,
                          unit_nav=float(row.unit_nav))
        written += 1

    logger.info("历史溢价回补完成：%s %s 至 %s，共 %d 个同日样本",
                code, start, end, written)
    return {"code": code, "start": str(start), "end": str(end),
            "days": days, "written": written, "source": SOURCE,
            "source_note": "历史值按未复权场内收盘价与同日单位净值计算；盘中值使用实时IOPV。"}
