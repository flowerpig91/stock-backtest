"""
Telegram 推送

用 Bot API 的 sendMessage 发文本。可在 monitor/config.py 配置，环境变量优先。

注意：Telegram 在国内需代理才能连通，这里**沿用系统/环境代理**（不禁用代理），
与访问东方财富时的直连需求相反，所以不复用 net.proxies_disabled。
"""
from __future__ import annotations

import logging

from monitor import config

logger = logging.getLogger(__name__)


def send(text: str, parse_mode: str | None = None) -> bool:
    """发送一条消息，成功返回 True。未配置或失败返回 False（不抛出）。"""
    if not config.telegram_configured():
        return False

    try:
        import requests
    except ImportError:
        logger.error("需要 requests 才能推送 Telegram：pip install requests")
        return False

    url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {"chat_id": config.telegram_chat_id(), "text": text,
               "disable_web_page_preview": True}
    if parse_mode:
        payload["parse_mode"] = parse_mode

    try:
        resp = requests.post(url, json=payload, timeout=15)
        if resp.status_code == 200 and resp.json().get("ok"):
            return True
        logger.error("Telegram 返回异常：%s %s", resp.status_code, resp.text[:200])
        return False
    except Exception as exc:  # noqa: BLE001
        # 网络不可达通常是代理未启动或规则不通，无需为每个标的打印整段堆栈。
        logger.error(
            "Telegram 发送失败（%s）：%s；国内网络请确认代理可访问 api.telegram.org",
            type(exc).__name__, exc,
        )
        return False
