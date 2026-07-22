"""
监控系统配置：关注列表、阈值规则、定时时间、存储路径。

只改这里就能调整“监控哪些 ETF / 什么条件报警 / 什么时间跑”，
不需要动策略代码。未来接入 portfolio.json、通知渠道也从这里读。
"""
from __future__ import annotations

import os
from pathlib import Path

# 复用项目根配置（数据区间、目录）
from config import ROOT_DIR, DEFAULT_START  # noqa: F401

# ─────────────────────── 关注列表（Watchlist）───────────────────────
# region : "cn"=中国资产, "us"=美国资产（用于 Phase 2 资产结构分析）
# qdii   : True 表示跨境 QDII-ETF，会有场内溢价问题，需监控溢价率
WATCHLIST: list[dict] = [
    {"code": "510300", "name": "沪深300ETF", "region": "cn", "qdii": False},
    {"code": "513100", "name": "纳指100ETF", "region": "us", "qdii": True},
    {"code": "513650", "name": "标普500ETF", "region": "us", "qdii": True},
    {"code": "513050", "name": "中概互联网ETF", "region": "cn", "qdii": True},
]


def watchlist_codes() -> list[str]:
    return [item["code"] for item in WATCHLIST]


def get_watch_item(code: str) -> dict:
    """按代码取关注项；未收录的代码返回一个兜底项（视为非 QDII）。"""
    for item in WATCHLIST:
        if item["code"] == code:
            return item
    return {"code": code, "name": code, "region": "cn", "qdii": False}


# ─────────────────────── QDII 溢价率规则 ────────────────────────────
# premium = (场内价 - IOPV) / IOPV
# 阈值为百分比（%）。等级越高越危险，禁止/暂停场内追买。
PREMIUM_RULES = {
    "green": {"max": 1.5, "emoji": "🟢", "label": "正常", "action": "溢价正常，可按计划场内定投"},
    "yellow": {"max": 3.0, "emoji": "🟡", "label": "注意", "action": "溢价偏高，减小场内买入或改场外申购"},
    "red": {"max": 5.0, "emoji": "🔴", "label": "高风险", "action": "禁止场内追买，等待溢价回落"},
    "strong": {"max": None, "emoji": "🚨", "label": "强提醒", "action": "严重溢价，暂停场内买入，改场外或等待"},
}

# 触发通知/信号记录的最低等级（green 不打扰，yellow 起提示，red/strong 报警）
PREMIUM_ALERT_LEVEL = "red"

# ─────────────────────── 52 周回撤决策规则 ──────────────────────────
# drawdown = (当前价 - 52周最高) / 52周最高  （<=0 的负数）
# 区间以“距高点百分比”为界，multiplier 为定投金额的建议倍数。
DRAWDOWN_ZONES = [
    # (下界 exclusive, 上界 inclusive, key, emoji, label, multiplier, action)
    (-10.0, 0.01, "normal", "🟢", "正常区域", 1.0, "按计划正常定投"),
    (-15.0, -10.0, "watch", "🟡", "关注区域", 1.2, "本周定投金额增加 20%"),
    (-25.0, -15.0, "opportunity", "🟠", "机会区域", 1.5, "本周定投金额增加 50%"),
    (-999.0, -25.0, "extreme", "🔴", "极端区域", 1.5, "深度回撤，重点关注，可分批加大投入"),
]

# 触发信号记录的回撤等级（watch 起提示）
DRAWDOWN_ALERT_KEYS = {"opportunity", "extreme"}

# ─────────────────────── 定时任务 ───────────────────────────────────
# 每天运行的时间点（24 小时制）。低频，每天两次即可，不做实时高频监控。
SCAN_TIMES = [(10, 0), (14, 30)]
# 只在 A 股交易日（周一到周五）触发；节假日休市当天数据不更新，容忍即可。
SCAN_DAYS_OF_WEEK = "mon-fri"
TIMEZONE = "Asia/Shanghai"

# ─────────────────────── 存储 ───────────────────────────────────────
MONITOR_DIR = ROOT_DIR / "monitor_data"
MONITOR_DIR.mkdir(exist_ok=True)
DB_PATH = MONITOR_DIR / "monitor.db"

# ─────────────────────── 通知（仅 Telegram）─────────────────────────
# 通过环境变量配置，避免把 token 写进代码/仓库：
#   export TELEGRAM_BOT_TOKEN="123456:ABC..."
#   export TELEGRAM_CHAT_ID="123456789"
# 未配置时通知自动降级为“打印到终端”，不影响扫描。
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")


def telegram_configured() -> bool:
    return bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)


# 只推送达到该级别及以上的通知（INFO < WARNING < CRITICAL）。日常不打扰。
NOTIFY_MIN_LEVEL = "WARNING"
