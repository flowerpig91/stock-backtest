"""
监控系统配置：阈值规则、定时时间、数据库和通知参数。

关注列表、ETF 信息和投资计划完全由数据库维护。本文件只保留进程启动参数、
规则默认值，以及和数据库存在循环依赖所以必须留在代码里的少量常量。
"""
from __future__ import annotations

import os

# 复用项目根配置（数据区间、目录）
from config import ROOT_DIR, DEFAULT_START  # noqa: F401
from dotenv import load_dotenv

# 本地开发直接运行 uvicorn 时也读取项目根目录 .env。系统/容器已经注入的变量
# 优先级更高，override=False 不会被文件中的值覆盖。
load_dotenv(ROOT_DIR / ".env", override=False)

# ─────────────────────── 策略版本 ────────────────────────────────────
# 规则阈值发生实质性调整时手动递增。写入 daily_position_report/signal_history，
# 保证历史结论能追溯"当时用的是哪套标准"，不被之后的规则变更倒灌污染。
STRATEGY_VERSION = "v1.0"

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

# ETF Keep 运行时只支持 MySQL。默认值仅用于本机开发；生产环境必须通过
# DATABASE_URL 注入独立账号与强密码，不要把凭据写进代码或提交到 Git。
DATABASE_URL_CONFIG = (
    "mysql+pymysql://etf_keep:etf_keep@127.0.0.1:3306/stock?charset=utf8mb4"
)
DATABASE_URL = os.getenv("DATABASE_URL", DATABASE_URL_CONFIG).strip()
if not DATABASE_URL.startswith("mysql"):
    raise RuntimeError("ETF Keep 运行时仅支持 MySQL，请配置 mysql+pymysql:// DATABASE_URL")

# ─────────────────────── AI 投资教练 ───────────────────────────────
# 默认关闭，避免未配置外部服务时改变现有应用行为。API Key 只从环境读取，
# 不进入数据库、日志或 API 响应。
AI_COACH_ENABLED = os.getenv("AI_COACH_ENABLED", "false").strip().lower() in {
    "1", "true", "yes", "on",
}
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
ANTHROPIC_BASE_URL = os.getenv("ANTHROPIC_BASE_URL", "").strip() or None
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5").strip() or "claude-sonnet-5"
AI_COACH_TIMEOUT = float(os.getenv("AI_COACH_TIMEOUT", "30"))
AI_COACH_MAX_TOKENS = int(os.getenv("AI_COACH_MAX_TOKENS", "1200"))
if AI_COACH_TIMEOUT <= 0:
    raise RuntimeError("AI_COACH_TIMEOUT 必须大于 0")
if AI_COACH_MAX_TOKENS <= 0:
    raise RuntimeError("AI_COACH_MAX_TOKENS 必须大于 0")

# ─────────────────────── Redis（可选加速层）────────────────────────
# 不配置时系统保持原有 MySQL-only 行为。Redis故障时缓存变成 miss，锁和队列
# 降级为进程内实现，不影响 MySQL 事实读写。
REDIS_URL = os.getenv("REDIS_URL", "redis://127.0.0.1:6379").strip()
REDIS_DB = int(os.getenv("REDIS_DB", "0"))
if REDIS_DB < 0:
    raise RuntimeError("REDIS_DB 必须是大于等于 0 的整数")
REDIS_KEY_PREFIX = os.getenv("REDIS_KEY_PREFIX", "etf-keep").strip() or "etf-keep"
REDIS_QUOTE_TTL_SECONDS = int(os.getenv("REDIS_QUOTE_TTL_SECONDS", "900"))
REDIS_CONNECT_TIMEOUT_SECONDS = float(os.getenv("REDIS_CONNECT_TIMEOUT_SECONDS", "1"))
REDIS_SOCKET_TIMEOUT_SECONDS = float(os.getenv("REDIS_SOCKET_TIMEOUT_SECONDS", "1"))

# 市场日线 Provider 主备顺序。业务代码不包含供应商选择逻辑。
MARKET_DATA_ROUTES = {
    "daily_bar.cn_etf.forward": ["baostock", "akshare"],
    "daily_bar.cn_etf.none": ["akshare", "baostock"],
    "daily_bar.cn_etf.backward": ["baostock", "akshare"],
    "daily_bar.us_etf.forward": ["yfinance"],
    "daily_bar.us_etf.none": ["yfinance"],
    "daily_bar.hk_etf.forward": ["yfinance"],
    "daily_bar.hk_etf.none": ["yfinance"],
}
MARKET_DATA_WORKER_INTERVAL_SECONDS = int(os.getenv(
    "MARKET_DATA_WORKER_INTERVAL_SECONDS", "30"))
MARKET_DATA_WORKER_BATCH_SIZE = int(os.getenv("MARKET_DATA_WORKER_BATCH_SIZE", "5"))
MARKET_DATA_INITIAL_LOOKBACK_DAYS = int(os.getenv(
    "MARKET_DATA_INITIAL_LOOKBACK_DAYS", "550"))
MARKET_DATA_MAX_ATTEMPTS = int(os.getenv("MARKET_DATA_MAX_ATTEMPTS", "4"))
MARKET_DATA_RETRY_BASE_SECONDS = int(os.getenv(
    "MARKET_DATA_RETRY_BASE_SECONDS", "30"))
MARKET_DATA_RUNNING_TIMEOUT_SECONDS = int(os.getenv(
    "MARKET_DATA_RUNNING_TIMEOUT_SECONDS", "1800"))

# ─────────────────────── 程序日志 ────────────────────────────────────
LOG_DIR = ROOT_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOG_FILE = LOG_DIR / "etf-keep.log"
LOG_LEVEL = "INFO"
LOG_BACKUP_COUNT = 30             # 每天零点归档，保留最近 30 天
LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"

# ─────────────────────── 登录与通知配置 ─────────────────────────────
# 所有密钥只允许通过环境变量注入。WEB_ACCESS_TOKEN 仅作为旧版 JWT secret
# 兼容兜底；公开部署应显式设置随机的 ETF_JWT_SECRET。
WEB_ACCESS_TOKEN = ""
TELEGRAM_BOT_TOKEN_CONFIG = ""
TELEGRAM_CHAT_ID_CONFIG = ""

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


APNS_TEAM_ID = os.getenv("APNS_TEAM_ID", "").strip()
APNS_KEY_ID = os.getenv("APNS_KEY_ID", "").strip()
APNS_BUNDLE_ID = os.getenv("APNS_BUNDLE_ID", "").strip()
APNS_PRIVATE_KEY_PATH = os.getenv("APNS_PRIVATE_KEY_PATH", "").strip()


def apns_configured() -> bool:
    return bool(APNS_TEAM_ID and APNS_KEY_ID and APNS_BUNDLE_ID
                and APNS_PRIVATE_KEY_PATH)


# 只推送达到该级别及以上的通知（INFO < WARNING < CRITICAL）。日常不打扰。
NOTIFY_MIN_LEVEL = "WARNING"
