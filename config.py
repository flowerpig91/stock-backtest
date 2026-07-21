"""
全局配置：路径、默认参数、策略参数。
修改这里的值会影响整个项目的默认行为。
"""
from pathlib import Path
from datetime import date

# 项目根目录（此文件所在位置）
ROOT_DIR = Path(__file__).parent

# 行情数据缓存目录（避免重复下载）
DATA_DIR = ROOT_DIR / "data"

# 报告输出目录
REPORTS_DIR = ROOT_DIR / "reports"

# 确保目录存在（首次运行时自动创建）
DATA_DIR.mkdir(exist_ok=True)
REPORTS_DIR.mkdir(exist_ok=True)

# ---------- 回测默认参数 ----------
DEFAULT_CASH = 100_000        # 初始资金（美元）
DEFAULT_COMMISSION = 0.001    # 单边手续费率（0.1%，券商一般在 0.05%~0.1%）
DEFAULT_START = "2015-01-01"                          # 默认数据开始日期
DEFAULT_END = date.today().strftime("%Y-%m-%d")       # 默认数据结束日期：今天（每次运行自动更新）

# ---------- 均线交叉策略参数 ----------
SMA_FAST = 20   # 快线周期（天）：反应灵敏，容易产生噪音信号
SMA_SLOW = 60   # 慢线周期（天）：反应迟钝，代表中期趋势
