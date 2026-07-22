"""
Telegram 推送

用 Bot API 的 sendMessage 发文本。配置走环境变量（见 config）：
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

注意：Telegram 在国内需代理才能连通，这里**沿用系统/环境代理**（不禁用代理），
与访问东方财富时的直连需求相反，所以不复用 net.proxies_disabled。
"""
from __future__ import annotations

import sys

from monitor import config


def send(text: str, parse_mode: str | None = None) -> bool:
    """发送一条消息，成功返回 True。未配置或失败返回 False（不抛出）。"""
    if not config.telegram_configured():
        return False

    try:
        import requests
    except ImportError:
        print("[通知] 需要 requests 才能推送 Telegram：pip install requests", file=sys.stderr)
        return False

    url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {"chat_id": config.TELEGRAM_CHAT_ID, "text": text,
               "disable_web_page_preview": True}
    if parse_mode:
        payload["parse_mode"] = parse_mode

    try:
        resp = requests.post(url, json=payload, timeout=15)
        if resp.status_code == 200 and resp.json().get("ok"):
            return True
        print(f"[通知] Telegram 返回异常：{resp.status_code} {resp.text[:200]}",
              file=sys.stderr)
        return False
    except Exception as e:  # noqa: BLE001
        print(f"[通知] Telegram 发送失败：{type(e).__name__} {e}", file=sys.stderr)
        print("[提示] Telegram 国内需代理，请确认已设置 http(s)_proxy 且可访问 api.telegram.org",
              file=sys.stderr)
        return False
