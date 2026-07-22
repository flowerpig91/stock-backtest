"""
实时快照获取（场内价 + IOPV）

QDII 溢价监控需要两个实时数据：
  1. ETF 场内实时价格（最新成交价）
  2. IOPV 实时参考净值（基金真实价值的估算）

数据源：akshare 的 ak.fund_etf_spot_em()，一次返回全市场 ETF 的实时行情，
        含「最新价 / IOPV实时估值 / 昨收 / 涨跌幅」等字段。我们拉一次、按代码过滤，
        避免逐只请求。沿用 src.net.call_with_retry 做代理容错与断线重试。

注意：这是**低频**监控（每天两次），不做实时轮询。
"""
from __future__ import annotations

import io
import sys
from contextlib import redirect_stderr
from datetime import datetime

# akshare 的列名 → 我们的标准字段
_COL_MAP = {
    "代码":       "code",
    "名称":       "name",
    "最新价":     "price",
    "IOPV实时估值": "iopv",
    "昨收":       "prev_close",
    "涨跌幅":     "change_pct",
    "更新时间":   "update_time",
}


def get_realtime_snapshot(codes: list[str]) -> dict[str, dict]:
    """
    获取一组 ETF 的实时快照。

    Returns:
        { code: {code, name, price, iopv, prev_close, change_pct, update_time, as_of} }
        取不到的代码不会出现在结果里（调用方需容忍缺失）。
    """
    try:
        import akshare as ak
    except ImportError:
        print("[错误] akshare 未安装，实时监控需要它：pip install akshare", file=sys.stderr)
        return {}

    from src.net import call_with_retry

    # akshare 内部用 tqdm 打印进度条到 stderr，这里吞掉，保持监控日志干净
    def _fetch():
        with redirect_stderr(io.StringIO()):
            return ak.fund_etf_spot_em()

    try:
        raw = call_with_retry(_fetch, what="获取 ETF 实时快照")
    except Exception as e:  # noqa: BLE001
        print(f"[错误] 实时快照获取失败：{type(e).__name__} {e}", file=sys.stderr)
        print("[提示] 多为东方财富限流或本地代理问题，稍后重试即可。", file=sys.stderr)
        return {}

    if raw is None or raw.empty:
        print("[错误] 实时快照返回为空。", file=sys.stderr)
        return {}

    want = set(codes)
    sub = raw[raw["代码"].isin(want)]

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    out: dict[str, dict] = {}
    for _, row in sub.iterrows():
        rec = {"as_of": now}
        for cn, key in _COL_MAP.items():
            rec[key] = row.get(cn)
        # 数值字段转 float，缺失/非数保持 None
        for key in ("price", "iopv", "prev_close", "change_pct"):
            rec[key] = _to_float(rec.get(key))
        rec["code"] = str(rec["code"])
        out[rec["code"]] = rec

    missing = want - set(out)
    if missing:
        print(f"[警告] 未取到实时数据的代码：{', '.join(sorted(missing))}", file=sys.stderr)

    return out


def _to_float(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    # akshare 停牌/无估值时可能给 0 或 NaN
    if f != f:  # NaN
        return None
    return f
