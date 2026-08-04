"""
网络工具：代理容错

常见痛点：用户开着 Clash/V2Ray 等本地代理（如 127.0.0.1:7897），
requests 会从环境变量或 macOS 系统代理设置里读到该代理。一旦代理进程没开、
端口没监听或规则不对，去东方财富等**国内**数据源的请求就会直接死在代理上：

    ProxyError('Unable to connect to proxy', RemoteDisconnected(...))

而这些国内数据源本就应该直连、不需要走代理。于是这里提供一个容错封装：
  正常先按用户环境请求；**只有在遇到"代理错误"时**，才临时禁用代理重试一次。

这样：
  - 代理正常可用          → 首次即成功，行为不变
  - 代理挂了/配置错误      → 自动直连重试（国内源直连即可）
  - 身处海外、确实需要代理 → 首次就能走通，也不受影响
"""

from __future__ import annotations

import os
import sys
import threading
import time
from contextlib import contextmanager

_REQUEST_LOCK = threading.Lock()
_LAST_REQUEST_AT = 0.0
_PROXY_BYPASS_UNTIL = 0.0


def _request_interval() -> float:
    """连续国内数据请求的最小间隔，默认3秒，可由环境变量调整。"""
    try:
        return max(0.0, float(os.getenv("AKSHARE_REQUEST_INTERVAL_SECONDS", "3")))
    except ValueError:
        return 3.0


def wait_for_request_slot(min_interval: float | None = None) -> None:
    """串行化外部数据请求，避免多标的连续访问触发上游断连/限流。"""
    global _LAST_REQUEST_AT

    interval = _request_interval() if min_interval is None else max(0.0, min_interval)
    with _REQUEST_LOCK:
        elapsed = time.monotonic() - _LAST_REQUEST_AT
        wait = interval - elapsed
        if wait > 0:
            print(f"[网络] 数据源访问间隔，等待 {wait:.1f} 秒...")
            time.sleep(wait)
        _LAST_REQUEST_AT = time.monotonic()


@contextmanager
def proxies_disabled():
    """临时禁用代理（清空 *_proxy 并设 no_proxy=*），退出后恢复原值。"""
    keys = ["http_proxy", "https_proxy", "all_proxy",
            "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "no_proxy", "NO_PROXY"]
    saved = {k: os.environ.get(k) for k in keys}
    try:
        for k in ["http_proxy", "https_proxy", "all_proxy",
                  "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"]:
            os.environ.pop(k, None)
        os.environ["no_proxy"] = "*"
        os.environ["NO_PROXY"] = "*"
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _is_proxy_error(exc: Exception) -> bool:
    """判断异常是否为"代理连不上"类错误（不依赖 requests 具体版本）。"""
    if exc.__class__.__name__ == "ProxyError":
        return True
    msg = str(exc).lower()
    return "proxy" in msg or "unable to connect to proxy" in msg


def call_with_proxy_fallback(fn, what: str = "网络请求"):
    """
    执行 fn()。若遇到代理错误，打印提示并临时禁用代理重试一次。

    Args:
        fn:   无参回调（内部发起网络请求）
        what: 用于日志的操作描述

    Returns:
        fn() 的返回值。非代理类错误原样抛出。
    """
    global _PROXY_BYPASS_UNTIL

    # 同一轮扫描已经确认本地代理不可用后，国内数据请求在10分钟内直接走直连，
    # 避免每只ETF都先撞一次失效代理。这里只影响使用本工具的数据源请求；
    # Telegram 不经过这里，仍可使用其所需代理。
    if time.monotonic() < _PROXY_BYPASS_UNTIL:
        with proxies_disabled():
            return fn()

    try:
        return fn()
    except Exception as e:
        if not _is_proxy_error(e):
            raise
        print(f"[网络] 检测到本地代理无法连接（{what}），正在尝试**直连**重试...",
              file=sys.stderr)
        print("[提示] 若你在国内访问国内数据源，通常无需代理；"
              "可关闭 Clash/系统代理，或在其规则中让数据源域名走直连。",
              file=sys.stderr)
        _PROXY_BYPASS_UNTIL = time.monotonic() + 600
        with proxies_disabled():
            return fn()


def _is_transient_error(exc: Exception) -> bool:
    """判断是否为"可重试的瞬时网络错误"（连接被对端断开/重置、超时等）。

    东方财富等国内源常在连续请求时切断 keep-alive 连接，抛出
    RemoteDisconnected / ConnectionResetError，重试通常即可恢复。
    """
    names = {
        "RemoteDisconnected", "ProtocolError", "IncompleteRead",
        "ConnectionError", "ConnectionResetError", "ChunkedEncodingError",
        "ReadTimeout", "ConnectTimeout", "Timeout",
    }
    if exc.__class__.__name__ in names:
        return True
    msg = str(exc).lower()
    keys = ["remote end closed", "connection aborted", "connection reset",
            "connection refused", "connection broken", "timed out"]
    return any(k in msg for k in keys)


def call_with_retry(fn, what: str = "网络请求",
                    retries: int = 4, base_delay: float = 3.0,
                    min_interval: float | None = None):
    """执行 fn()，遇到瞬时网络错误按指数退避重试；同时保留代理容错。

    Args:
        fn:         无参回调（内部发起网络请求）
        what:       用于日志的操作描述
        retries:    最多尝试次数（含首次）
        base_delay: 首次重试等待秒数，之后指数增长（3s, 6s, 12s...）
        min_interval: 每次请求开始前的最小间隔；默认读取
                      AKSHARE_REQUEST_INTERVAL_SECONDS（默认3秒）

    Returns:
        fn() 的返回值。非瞬时错误、或重试用尽后原样抛出。
    """
    for attempt in range(1, retries + 1):
        try:
            wait_for_request_slot(min_interval)
            return call_with_proxy_fallback(fn, what)
        except Exception as e:
            if not _is_transient_error(e) or attempt == retries:
                raise
            wait = base_delay * (2 ** (attempt - 1))
            print(f"[网络] {what} 连接被对端断开（{e.__class__.__name__}），"
                  f"{wait:.0f} 秒后重试（{attempt}/{retries}）...", file=sys.stderr)
            time.sleep(wait)
