"""
统一通知接口

    send_notification(message, level="INFO")
    filter_notifiable(signals) / mark_sent(signals)   # 自然日降噪

level ∈ {INFO, WARNING, CRITICAL}。低于 config.NOTIFY_MIN_LEVEL 的不推送（默认只推
WARNING 及以上），日常不打扰。当前渠道只有 Telegram；未来加渠道只需在这里扩展，
调用方不变。

降噪规则：同一 (code, signal_type) 组合每天上午、下午各允许推送一次。同一时段
重复扫描不打扰，但10:00的上午播报不会阻止14:30的下午播报。
被降噪掉的信号仍然正常落 signal_history（网页看得到），只是不重复打扰手机。
调用方（scan.py）负责先用 filter_notifiable() 过滤，发送成功后调 mark_sent()。

通知规则（只在异常时发）：QDII 溢价异常 / 回撤触发 / 仓位异常 / 现金不足 / 定投策略变化。
这些由 scan 汇总成 message 后调用本函数。
"""
from __future__ import annotations

import logging
from datetime import datetime

from monitor import config
from monitor.notification import telegram

logger = logging.getLogger(__name__)

_LEVELS = {"INFO": 0, "WARNING": 1, "CRITICAL": 2}
def filter_notifiable(signals: list[dict]) -> list[dict]:
    """过滤当前上午/下午时段已经推送过的标的。"""
    from monitor import database as db

    today = datetime.now().strftime("%Y-%m-%d")
    slot = current_delivery_slot()
    out = []
    for s in signals:
        code = str(s.get("code"))
        stype = f"{s.get('type')}@{slot}"
        last = db.get_last_send_time(code, stype)
        if last:
            try:
                if datetime.strptime(last, "%Y-%m-%d %H:%M:%S").strftime(
                    "%Y-%m-%d"
                ) == today:
                    continue
            except ValueError:
                pass  # 时间格式异常时不降噪，宁可多推一次也不漏推
        out.append(s)
    return out


def mark_sent(signals: list[dict]) -> None:
    """推送成功后调用，刷新这批信号的降噪时间戳。"""
    from monitor import database as db

    slot = current_delivery_slot()
    for s in signals:
        db.touch_notification_log(
            str(s.get("code")), f"{s.get('type')}@{slot}")


def current_delivery_slot() -> str:
    """定时扫描10:30归上午、15:10归下午；其他时间按12点划分。"""
    return "am" if datetime.now().hour < 12 else "pm"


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

    if not config.telegram_configured():
        logger.warning("未配置 Telegram（TELEGRAM_BOT_TOKEN/CHAT_ID），通知未发送：\n%s",
                       message)
        return False

    # level 仅用于内部过滤与日志，不再暴露 WARNING/CRITICAL 技术等级。
    # 对长期投资陪伴产品而言，报警式前缀容易制造不必要的紧张感。
    ok = telegram.send(message)
    log = logger.info if ok else logger.error
    log("Telegram 推送%s（%s）", "成功" if ok else "失败", level)
    return ok
