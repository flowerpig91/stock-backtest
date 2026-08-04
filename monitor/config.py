"""
监控系统配置：关注列表种子、阈值规则、定时时间、存储路径。

大部分"可调整项"已经迁移进数据库（关注列表→watchlist 表，策略阈值→
strategy_config 表，非敏感设置→system_config 表），改配置不用碰代码、不用重启。
本文件只保留：数据库还没建好之前的种子值、进程启动就要用到的路径/环境变量、
以及和数据库存在循环依赖所以只能留在代码里的少量常量。
"""
from __future__ import annotations

import os
from pathlib import Path

# 复用项目根配置（数据区间、目录）
from config import ROOT_DIR, DEFAULT_START  # noqa: F401

# ─────────────────────── 策略版本 ────────────────────────────────────
# 规则阈值发生实质性调整时手动递增。写入 daily_position_report/signal_history，
# 保证历史结论能追溯"当时用的是哪套标准"，不被之后的规则变更倒灌污染。
STRATEGY_VERSION = "v1.0"

# ─────────────────────── 关注列表种子（Watchlist Seed）───────────────
# 只在数据库第一次初始化时用来生成 watchlist 表的初始行（见 database.seed_watchlist）。
# 建库之后，运行时一律读 database.watchlist_codes()/get_watch_item()，不再读这里——
# 改关注列表走 Web 的关注列表页面（增删 watchlist 表），不改这个常量、不用重启进程。
# region : "cn"=中国资产, "us"=美国资产
# qdii   : True 表示跨境 QDII-ETF，会有场内溢价问题，需监控溢价率
WATCHLIST: list[dict] = [
    {"code": "510300", "name": "沪深300ETF", "region": "cn", "qdii": False},
    {"code": "513100", "name": "纳指100ETF", "region": "us", "qdii": True},
    {"code": "513650", "name": "标普500ETF", "region": "us", "qdii": True},
    {"code": "513050", "name": "中概互联网ETF", "region": "cn", "qdii": True},
]


# ─────────────────────── QDII 溢价率规则 ────────────────────────────
# premium = (场内价 - IOPV) / IOPV
# 阈值为百分比（%）。等级越高越危险，禁止/暂停场内追买。
# 建库后实际生效值来自 strategy_config('premium')，这里只是找不到库时的兜底默认值。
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
# 区间以"距高点百分比"为界，multiplier 为定投金额的建议倍数。
DRAWDOWN_ZONES = [
    # (下界 exclusive, 上界 inclusive, key, emoji, label, multiplier, action)
    (-10.0, 0.01, "normal", "🟢", "正常区域", 1.0, "按计划正常定投"),
    (-15.0, -10.0, "watch", "🟡", "关注区域", 1.2, "本周定投金额增加 20%"),
    (-25.0, -15.0, "opportunity", "🟠", "机会区域", 1.5, "本周定投金额增加 50%"),
    (-999.0, -25.0, "extreme", "🔴", "极端区域", 1.5, "深度回撤，重点关注，可分批加大投入"),
]

# 触发信号记录的回撤等级（watch 起提示）
DRAWDOWN_ALERT_KEYS = {"opportunity", "extreme"}

# 价格位置分档阈值（range_position_pct，0~100），用于 strategy/action.classify_position_zone
POSITION_ZONE_BANDS = {"high": 70.0, "normal": 40.0, "low": 15.0}

# ─────────────────────── 定时任务 ───────────────────────────────────
# 完整扫描：上午10:30、收盘后15:10抓场内价、溢价、回撤和配置偏离。
FULL_SCAN_TIMES = [(10, 30), (15, 10)]
# 每个标的一条 Telegram 广播时，消息之间留出短间隔，避免突发连续请求。
TELEGRAM_MESSAGE_INTERVAL_SECONDS = 1.0
# 隔夜外盘参考：美股收盘后，只抓 QQQ/SPY 涨跌，落 overnight_reference，
# 不重复写 daily_position_report（那张表是"一天一行"的 A 股场内价结论）。
OVERNIGHT_SCAN_TIME = (23, 30)
# 只在 A 股交易日（周一到周五）触发；节假日休市当天数据不更新，容忍即可。
SCAN_DAYS_OF_WEEK = "mon-fri"
TIMEZONE = "Asia/Shanghai"

# 财富里程碑默认目标金额（长期财富规划模块，V1.5）。不建表配置，query 参数可覆盖。
WEALTH_MILESTONES = [500_000, 1_000_000, 3_000_000, 5_000_000]

# ─────────────────────── 存储 ───────────────────────────────────────
MONITOR_DIR = ROOT_DIR / "monitor_data"
MONITOR_DIR.mkdir(exist_ok=True)
DB_PATH = MONITOR_DIR / "monitor.db"

# SQLAlchemy 数据库地址。迁移期间留空时继续使用旧 SQLite；生产切换 MySQL 时
# 建议通过 DATABASE_URL 环境变量覆盖，避免把数据库密码提交进仓库：
# mysql+pymysql://etf_keep:password@127.0.0.1:3306/etf_keep?charset=utf8mb4
DATABASE_URL_CONFIG = "mysql+pymysql://root:qwe123456@192.168.9.253:3307/stock?charset=utf8mb4"
DATABASE_URL = os.getenv("DATABASE_URL", DATABASE_URL_CONFIG).strip() or (
    f"sqlite:///{DB_PATH}"
)

# 本地开发需要用 Navicat 等外部工具临时查看数据库，因此关闭 WAL，使用兼容性
# 更好的 DELETE journal mode。部署生产环境时建议改为 True，以提升并发读写能力。
SQLITE_WAL_ENABLED = False

# ─────────────────────── 程序日志 ────────────────────────────────────
LOG_DIR = ROOT_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOG_FILE = LOG_DIR / "etf-keep.log"
LOG_LEVEL = "INFO"
LOG_BACKUP_COUNT = 30             # 每天零点归档，保留最近 30 天
LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"

# ─────────────────────── 登录与通知配置 ─────────────────────────────
# 可直接在这里配置，适合单机/Linux 简单部署。环境变量仍拥有更高优先级，方便
# systemd、Docker 等部署方式覆盖。修改后需要重启服务。
#
# 注意：此文件若会提交到公开仓库，请不要填写真实密钥，改用环境变量。
WEB_ACCESS_TOKEN = "flowerpig"             # Web 登录密码；留空时本机访问无需密码
TELEGRAM_BOT_TOKEN_CONFIG = "8837437907:AAH-YSkmppMw1mu4lxkuku2-gb5e5WZc7nA"          # 例如：123456789:AAExampleToken
TELEGRAM_CHAT_ID_CONFIG = "-1004466214362"            # 例如：123456789

TELEGRAM_BOT_TOKEN = os.getenv(
    "TELEGRAM_BOT_TOKEN", TELEGRAM_BOT_TOKEN_CONFIG).strip()
_TELEGRAM_CHAT_ID_ENV = os.getenv("TELEGRAM_CHAT_ID", "").strip()


def telegram_chat_id() -> str:
    """chat_id 不是密钥（知道了也做不了坏事，只是个收件地址），
    优先级：环境变量 > 本配置文件 > 数据库旧配置。简单部署直接修改上面的
    TELEGRAM_CHAT_ID_CONFIG 即可，避免数据库旧值意外覆盖配置文件。"""
    if _TELEGRAM_CHAT_ID_ENV:
        return _TELEGRAM_CHAT_ID_ENV
    if TELEGRAM_CHAT_ID_CONFIG.strip():
        return TELEGRAM_CHAT_ID_CONFIG.strip()
    try:
        from monitor import database as db
        v = db.get_system_config("telegram_chat_id")
        if v:
            return v
    except Exception:  # noqa: BLE001  数据库不可用（如首次建库前）时静默回落
        pass
    return ""


# 兼容旧引用：TELEGRAM_CHAT_ID 作为属性访问时其实希望是"当前生效值"，
# 但模块级常量在 import 时就固定了，不能感知后续 system_config 的修改，
# 所以通知发送路径一律调用 telegram_chat_id() 函数，不直接读这个常量。
TELEGRAM_CHAT_ID = _TELEGRAM_CHAT_ID_ENV


def telegram_configured() -> bool:
    return bool(TELEGRAM_BOT_TOKEN and telegram_chat_id())


# 只推送达到该级别及以上的通知（INFO < WARNING < CRITICAL）。日常不打扰。
NOTIFY_MIN_LEVEL = "WARNING"
