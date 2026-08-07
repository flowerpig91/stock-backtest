"""
统一数据加载模块

对外只暴露一个接口：get_data(symbol, start, end)
内部根据资产画像自动选择数据源：
  - yfinance : 美股、港股（.HK 后缀）
  - akshare  : A股 ETF（6位数字代码，失败时自动降级到 BaoStock）

两种数据源都会：
  1. 检查本地缓存（data/{symbol}_{start}_{end}.csv）
  2. 数据不存在则下载并写入缓存
  3. 统一返回 [Open, High, Low, Close, Volume] 格式

新增数据源的方式：
  1. 在 asset_profiles.ASSET_TYPE_CONFIGS 中设置 "data_source": "新来源"
  2. 在本文件末尾添加对应的 _load_xxx() 私有函数
  3. 在 get_data() 的 _LOADERS 字典中注册
"""

import sys
import pandas as pd

from config import DATA_DIR


# ─────────────────────────── 对外接口 ──────────────────────────────

def get_data(symbol: str, start: str, end: str) -> pd.DataFrame:
    """
    统一数据获取入口。根据 asset_profiles 自动选择数据源。

    Args:
        symbol: 股票/ETF 代码，例如 "QQQ"、"510300"、"2800.HK"
        start:  开始日期，"YYYY-MM-DD"
        end:    结束日期，"YYYY-MM-DD"

    Returns:
        标准化的 OHLCV DataFrame（index 为日期，列名为英文）
    """
    # 延迟导入，避免循环依赖
    from src.asset_profiles import get_asset_profile
    profile  = get_asset_profile(symbol)
    source   = profile.get("data_source", "yfinance")

    # 新事实层只读：仅当成功同步任务明确覆盖整个请求区间时使用 MySQL。
    # 未初始化或覆盖不足继续走旧 Loader，保证迁移期间回测和扫描不中断。
    try:
        from monitor.market_data import market_data_query
        persisted = market_data_query.get_daily_bars_frame(
            symbol, profile.get("market", "us"), start, end)
        if persisted is not None:
            print(f"[数据] 从 MySQL 市场事实层加载：{symbol}（{start} ~ {end}）")
            return _validate(persisted, symbol)
    except Exception as exc:  # noqa: BLE001
        print(f"[数据] 市场事实层暂不可用，使用兼容数据源：{exc}", file=sys.stderr)

    loader = _LOADERS.get(source)
    if loader is None:
        print(f"[警告] 未知数据源 '{source}'，降级使用 yfinance", file=sys.stderr)
        loader = _load_yfinance

    return loader(symbol, start, end)


# ─────────────────────────── yfinance（美股/港股）──────────────────

def _load_yfinance(ticker: str, start: str, end: str) -> pd.DataFrame:
    """
    通过 yfinance 下载美股/港股数据。
    auto_adjust=True 自动处理分红和拆股，让历史价格可直接比较。
    遇到限速（429）时自动重试，最多 3 次，间隔指数增长。
    """
    import time
    import yfinance as yf

    cache_file = DATA_DIR / f"{ticker}_{start}_{end}.csv"

    if cache_file.exists():
        print(f"[数据] 从本地缓存加载：{cache_file.name}")
        return _read_cache(cache_file, ticker)

    print(f"[数据] 正在从 yfinance 下载 {ticker}（{start} ~ {end}）...")

    raw = None
    for attempt in range(1, 4):
        try:
            raw = yf.download(ticker, start=start, end=end,
                              auto_adjust=True, progress=False)
        except Exception as e:
            print(f"[错误] yfinance 下载失败：{e}", file=sys.stderr)
            print("[提示] 请检查网络连接，或稍后重试。", file=sys.stderr)
            sys.exit(1)

        if raw is not None and not raw.empty:
            break

        if attempt < 3:
            wait = 10 * (2 ** (attempt - 1))   # 10s, 20s
            print(f"[警告] 未获取到数据（可能触发限速），{wait} 秒后重试（{attempt}/3）...")
            time.sleep(wait)

    if raw is None or raw.empty:
        print(f"[错误] yfinance 未返回 {ticker} 的数据（已重试 3 次）。", file=sys.stderr)
        print("[提示] 可能原因：1) 触发 yfinance 限速（稍后再试）  "
              "2) 代码有误  3) 日期范围内该资产未上市", file=sys.stderr)
        sys.exit(1)

    # 新版 yfinance 多 ticker 时返回 MultiIndex 列，单 ticker 通常不会
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)

    df = raw[["Open", "High", "Low", "Close", "Volume"]].copy()
    df.dropna(inplace=True)

    print(f"[数据] 下载成功，共 {len(df)} 个交易日。")
    df.to_csv(cache_file)
    print(f"[数据] 已缓存至：{cache_file.name}")

    return _validate(df, ticker)


# ─────────────────────────── akshare（A股ETF）──────────────────────

def _load_akshare(symbol: str, start: str, end: str) -> pd.DataFrame:
    """
    通过 akshare 下载 A股 ETF 日线数据（前复权）。

    akshare 函数：fund_etf_hist_em
    日期格式：YYYYMMDD
    返回列：日期, 开盘, 收盘, 最高, 最低, 成交量 → 统一映射到英文列名

    AkShare 是主数据源；接口限流、网络失败、空数据或字段异常时，
    自动降级到 BaoStock。两个数据源共用同一份标准 OHLCV 缓存。
    """
    try:
        import akshare as ak
    except ImportError:
        print("[警告] akshare 未安装，尝试使用 BaoStock 获取A股ETF行情。", file=sys.stderr)
        return _load_baostock(symbol, start, end)

    cache_file = DATA_DIR / f"{symbol}_{start}_{end}.csv"

    if cache_file.exists():
        print(f"[数据] 从本地缓存加载：{cache_file.name}")
        return _read_cache(cache_file, symbol)

    # akshare 日期格式为 YYYYMMDD，去掉连字符
    start_ak = start.replace("-", "")
    end_ak   = end.replace("-", "")

    print(f"[数据] 正在从 AkShare 下载 {symbol}（{start} ~ {end}）...")

    from src.net import call_with_retry
    try:
        raw = call_with_retry(
            lambda: ak.fund_etf_hist_em(
                symbol=symbol,
                period="daily",
                start_date=start_ak,
                end_date=end_ak,
                adjust="qfq",   # 前复权（Forward Adjusted）：使历史价格与当前可比
            ),
            what=f"下载 {symbol} 行情",
        )
    except Exception as e:
        print(f"[警告] AkShare 下载失败：{e}", file=sys.stderr)
        print(f"[数据] 正在切换 BaoStock 备用源：{symbol}", file=sys.stderr)
        return _load_baostock(symbol, start, end)

    if raw is None or raw.empty:
        print(f"[警告] AkShare 未返回 {symbol} 的数据，切换 BaoStock 备用源。", file=sys.stderr)
        return _load_baostock(symbol, start, end)

    # akshare 返回中文列名，映射到标准列名
    col_map = {"日期": "Date", "开盘": "Open", "收盘": "Close",
               "最高": "High",  "最低": "Low",  "成交量": "Volume"}
    raw = raw.rename(columns=col_map)

    # 将日期列设为索引
    if "Date" in raw.columns:
        raw["Date"] = pd.to_datetime(raw["Date"])
        raw = raw.set_index("Date")

    # 提取标准列，丢弃其余列（涨跌幅、换手率等）
    available = [c for c in ["Open", "High", "Low", "Close", "Volume"] if c in raw.columns]
    if len(available) < 5:
        print(f"[警告] AkShare 返回列不完整，切换 BaoStock：{list(raw.columns)}", file=sys.stderr)
        return _load_baostock(symbol, start, end)

    df = raw[["Open", "High", "Low", "Close", "Volume"]].copy()
    df = df.apply(pd.to_numeric, errors="coerce")
    df.dropna(inplace=True)

    print(f"[数据] 下载成功，共 {len(df)} 个交易日。")
    df.to_csv(cache_file)
    print(f"[数据] 已缓存至：{cache_file.name}")

    return _validate(df, symbol)


def _baostock_code(symbol: str) -> str:
    """把六位证券代码转换成 BaoStock 使用的交易所代码。"""
    if not (symbol.isdigit() and len(symbol) == 6):
        raise ValueError(f"BaoStock 仅支持六位A股证券代码：{symbol}")
    # 上交所基金/指数主要以 5、6 开头；其余按深交所处理。
    exchange = "sh" if symbol.startswith(("5", "6")) else "sz"
    return f"{exchange}.{symbol}"


def _load_baostock(symbol: str, start: str, end: str) -> pd.DataFrame:
    """通过 BaoStock 获取A股 ETF 前复权日线，作为 AkShare 的备用源。"""
    try:
        import baostock as bs
    except ImportError as exc:
        raise RuntimeError(
            "AkShare 行情不可用，且未安装 BaoStock；请执行 pip install baostock"
        ) from exc

    cache_file = DATA_DIR / f"{symbol}_{start}_{end}.csv"
    if cache_file.exists():
        print(f"[数据] 从本地缓存加载：{cache_file.name}")
        return _read_cache(cache_file, symbol)

    code = _baostock_code(symbol)
    print(f"[数据] 正在从 BaoStock 下载 {symbol}（{start} ~ {end}）...")
    login_result = bs.login()
    if login_result.error_code != "0":
        raise RuntimeError(f"BaoStock 登录失败：{login_result.error_msg}")

    try:
        result = bs.query_history_k_data_plus(
            code,
            "date,open,high,low,close,volume",
            start_date=start,
            end_date=end,
            frequency="d",
            adjustflag="2",  # 前复权，与 AkShare adjust='qfq' 保持一致
        )
        if result.error_code != "0":
            raise RuntimeError(f"BaoStock 查询失败：{result.error_msg}")

        rows = []
        while result.next():
            rows.append(result.get_row_data())
    finally:
        bs.logout()

    if not rows:
        raise RuntimeError(f"BaoStock 未返回 {symbol} 在指定区间内的行情")

    raw = pd.DataFrame(rows, columns=result.fields)
    raw = raw.rename(columns={
        "date": "Date", "open": "Open", "high": "High",
        "low": "Low", "close": "Close", "volume": "Volume",
    })
    raw["Date"] = pd.to_datetime(raw["Date"], errors="coerce")
    raw = raw.set_index("Date")
    df = raw[["Open", "High", "Low", "Close", "Volume"]].apply(
        pd.to_numeric, errors="coerce"
    )
    df.dropna(inplace=True)
    if df.empty:
        raise RuntimeError(f"BaoStock 返回的 {symbol} 行情无法解析")

    print(f"[数据] BaoStock 下载成功，共 {len(df)} 个交易日。")
    df.to_csv(cache_file)
    print(f"[数据] 已缓存至：{cache_file.name}")
    return _validate(df, symbol)


# ─────────────────────── 数据源注册表 ──────────────────────────────
# 新增数据源时，在这里添加映射，不需要修改 get_data()

_LOADERS: dict[str, callable] = {
    "yfinance": _load_yfinance,
    "akshare":  _load_akshare,
}


# ─────────────────────── 内部工具函数 ──────────────────────────────

def _read_cache(cache_file, symbol: str) -> pd.DataFrame:
    df = pd.read_csv(cache_file, index_col=0, parse_dates=True)
    return _validate(df, symbol)


def _validate(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """基础校验：确保格式符合 backtesting.py 和分析模块的要求。"""
    required = {"Open", "High", "Low", "Close", "Volume"}
    missing  = required - set(df.columns)
    if missing:
        print(f"[错误] 数据列缺失 {missing}，请检查数据源配置。", file=sys.stderr)
        sys.exit(1)

    if len(df) < 100:
        print(f"[警告] {symbol} 数据量较少（{len(df)} 条），均线和风险指标可能不准确。")

    return df
