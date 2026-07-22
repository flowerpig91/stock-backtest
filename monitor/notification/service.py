"""
统一通知接口

    send_notification(message, level="INFO")

level ∈ {INFO, WARNING, CRITICAL}。低于 config.NOTIFY_MIN_LEVEL 的不推送（默认只推
WARNING 及以上），日常不打扰。当前渠道只有 Telegram；未来加渠道只需在这里扩展，
调用方不变。

通知规则（只在异常时发）：QDII 溢价异常 / 回撤触发 / 仓位异常 / 现金不足 / 定投策略变化。
这些由 scan 汇总成 message 后调用本函数。
"""
from __future__ import annotations

from monitor import config
from monitor.notification import telegram

_LEVELS = {"INFO": 0, "WARNING": 1, "CRITICAL": 2}
_ICON = {"INFO": "ℹ️", "WARNING": "⚠️", "CRITICAL": "🚨"}


def send_notification(message: str, level: str = "INFO") -> bool:
    """
    发送通知。返回是否实际推送成功。

    - 级别不足 → 跳过（返回 False）
    - 未配置 Telegram → 打印到终端（返回 False）
    - 已配置 → 经 Telegram 发送
    """
    level = level.upper()
    if _LEVELS.get(level, 0) < _LEVELS.get(config.NOTIFY_MIN_LEVEL, 1):
        return False

    text = f"{_ICON.get(level, '')} [{level}]\n{message}"

    if not config.telegram_configured():
        print("[通知] 未配置 Telegram（TELEGRAM_BOT_TOKEN/CHAT_ID），以下内容仅打印：")
        print(text)
        return False

    ok = telegram.send(text)
    print(f"[通知] Telegram 推送{'成功' if ok else '失败'}（{level}）。")
    return ok
