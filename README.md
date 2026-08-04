# ETF 长期配置分析助手

面向**长期 ETF 投资者**（定投、资产配置、长期持有）的分析工具，**不面向短线交易者**。

用一套 5 维框架回答长期投资者真正关心的问题：现在**贵还是便宜**？要承受多大**回撤**？如果**定投**会怎样？现在**适合怎么投**？

> 不预测明天涨跌，不生成短线信号。核心是估值、持有体验（回撤）、定投纪律与长期配置价值。

---

## 5 维分析框架

| 维度 | 回答的问题 | 数据 |
|------|-----------|------|
| **① 估值状态**（最重要） | 现在贵还是便宜？ | PE / PB / 股债收益差 的 10 年历史百分位 |
| ② 市场情绪 | 短期是否过热？ | RSI / 20 日动量 / 波动率 |
| ③ 趋势状态 | 价格结构强弱？ | 均线结构（**趋势 ≠ 估值**） |
| ④ 长期基本面逻辑 | 长期逻辑是否成立？ | 知识库主题/驱动力 + 量化健康度 |
| ⑤ 历史风险 | 要承受多大痛苦？ | 最大回撤 / 恢复时间 / 压力测试 |

五个维度折算成 **0~100 综合评分**，映射到投资状态（极佳配置区域 / 适合长期投入 / 正常持有 / 谨慎增加仓位 / 高风险区域），再按投资者类型（**定投者 / 已有仓位者 / 空仓者**）给出**非绝对化**的建议。

---

## 安装

**前提：** Python 3.10+

```bash
cd stock-backtest
python -m venv .venv
source .venv/bin/activate     # macOS / Linux
pip install -r requirements.txt
```

---

## 快速运行

```bash
# 单标的 5 维分析（默认每月 5000 定投回测）
python main.py --ticker 510300

# 指定定投参数
python main.py --ticker 510300 --dca-monthly 5000 --dca-start 2016-01-01

# 每周定投
python main.py --ticker 510300 --dca-weekly 1000

# 跳过定投回测
python main.py --ticker QQQ --no-dca

# 额外运行择时策略（均线）回测——仅作辅助参考
python main.py --ticker QQQ --sma-backtest

# 横向对比多个标的（ETF 配置助手雏形）
python main.py --compare 510300 513650 513100 513050
```

### 主要参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `--ticker` | 标的代码（单标的分析） | — |
| `--compare` | 横向对比多个标的 | — |
| `--start` / `--end` | 数据区间 | `2015-01-01` / 今天 |
| `--dca-monthly` | 每月定投金额 | `5000` |
| `--dca-weekly` | 每周定投金额（与 monthly 二选一） | — |
| `--dca-start` | 定投起始日期 | 数据起点 |
| `--no-dca` | 跳过定投回测 | 否 |
| `--stress-capital` | 压力测试示例本金 | `1000000` |
| `--sma-backtest` | 额外运行均线择时回测 | 否 |
| `--no-plot` | 跳过 HTML 图表 | 否 |

---

## 输出

1. **终端报告** — 综合结论 + 5 维分析 + 压力测试 + 定投回测 + 分层建议
2. **`reports/{TICKER}_report.md`** — 完整 Markdown 报告
3. **`reports/{TICKER}_backtest.html`** — 择时回测 K 线图（仅 `--sma-backtest` 时生成）

---

## 估值数据说明（重要）

估值是最重要的维度，但也最依赖数据源。当前实现（akshare · 乐咕乐股 legulegu）：

| 覆盖 | 标的 | 估值内容 |
|------|------|---------|
| ✅ 完整 | 510300 / 000300（沪深300） | PE + PB + 股债收益差 |
| ✅ PE/PB | 中证500 / 上证50 / 创业板指 / 科创50 | PE + PB |
| ⛔ 降级 | 513050 中概 / 513100 纳指 / 513650 标普 等海外/QDII | 无历史 PE 分位数据源，走**预留接口**并说明 |

**降级不是报错**：当估值不可用时，报告会明确标注"数据不可用"，且综合评分会自动把估值权重（0.30）按比例分摊到其余 4 个维度，不会用占位值污染结论。

> 为什么不给海外指数硬凑估值？美股/港股/海外指数的 10 年 PE 历史百分位缺少免费稳定数据源，盲取"当前 PE"而无历史分位会给出误导性的贵/便宜结论。宁可留空并说明。

新增 A股原生指数估值：在 `src/valuation.py` 的 `LEGULEGU_INDEX` 加一行 `{ticker: "指数名"}` 即可。

---

## 项目结构

```
stock-backtest/
├── main.py                  # 命令行入口（单标的 / --compare）
├── config.py                # 全局配置
├── src/
│   ├── pipeline.py          # ★ 分析流水线：analyze_asset() 统一入口（单一事实来源）
│   ├── asset_profiles.py    # 资产画像（类型阈值 + 个股覆盖）
│   ├── data_loader.py       # 数据加载（yfinance / akshare）
│   ├── market_analysis.py   # 情绪 + 趋势（含 0~100 子分）
│   ├── valuation.py         # ★ 估值：PE/PB/股债收益差 + 优雅降级
│   ├── drawdown.py          # ★ 历史回撤 + 压力测试
│   ├── dca_backtest.py      # ★ 定投回测（长期投资者核心）
│   ├── long_term_logic.py   # 长期逻辑知识库 + 量化健康检查
│   ├── scoring.py           # ★ 5 维综合评分（0~100）
│   ├── position_advisor.py  # ★ 按投资者类型的分层建议（非绝对化）
│   ├── report.py            # 报告生成（终端 + Markdown）
│   ├── compare.py           # ★ 横向对比（配置助手雏形）
│   ├── indicators.py        # 技术指标
│   ├── backtest_runner.py   # 择时回测执行（辅助）
│   └── strategies/
│       └── sma_cross.py     # SMA20/60 均线策略（辅助）
├── data/                    # 行情 + 估值缓存
└── reports/                 # 报告输出
```

`analyze_asset()` 是全系统的**单一事实来源**：报告与横向对比都消费同一份结构化结果，为把工具演进成完整的「ETF 资产配置助手」打好底座。

---

## 相比旧版的改动

本版是一次面向长期投资者的重构，核心变化：

1. **估值成为第一维度** —— 不再把"站上年线"当作"长期低风险"（那是趋势，不是估值）。
2. **新增历史回撤与压力测试** —— 让投资者先理解要承受的痛苦，而不是只看收益。
3. **新增定投回测** —— 优先级高于择时策略；择时（均线）退居 `--sma-backtest` 辅助项。
4. **波动率评价修正** —— 宽基 ETF：<20% 低波动 / 20~30% 正常 / >30% 高波动，避免过度制造风险。
5. **100 分综合评分 + 投资状态分档**。
6. **建议按投资者类型分层、去绝对化** —— 强调"不因短期指标改变长期计划"。
7. **横向对比脚手架** —— 面向"资产配置助手"而非"短线分析工具"。

---

## 常见问题

**Q: 估值显示"数据不可用"？**
A: 该标的（美股/港股/海外 QDII）暂无免费稳定的历史 PE 分位数据源，属预期内的优雅降级，不影响其余维度与综合评分。

**Q: A股数据下载失败？**
A: akshare 走东财接口，检查网络/代理；估值走乐咕乐股接口，二者相互独立。

**Q: `data/` 缓存如何刷新？**
A: 删除对应 `.csv`（行情缓存 `{code}_{start}_{end}.csv`，估值缓存 `val_*.csv`）后重新运行。

---

*本工具基于历史数据统计分析，不构成投资建议。长期投资有风险，请理性决策。*

统计52周高低数据
- python main.py --range52w 510300 513050

---

# 个人 ETF 投资监控系统（每日哨兵）

在上面「单只深度分析」之上，新增一套 **每日自动监控**：不再需要你手动分析一堆指标，
程序按规则给结论，只在出现机会或风险时提醒你。原有 `src/` 分析逻辑完全保留、被复用。

## 快速开始

```bash
python monitor.py                      # 立即扫描一次，打印“今日哨兵报告”（cron 用这个）
python monitor.py --schedule           # 常驻定时器：交易日 10:00 / 14:30 自动扫描
python monitor.py --codes 513100 513050  # 只扫指定代码
python monitor.py --no-record          # 不写 SQLite（临时试跑）
```

输出示例（真实数据）：

```
================================================================
🛡️  你的定投自动化哨兵报告   2026-07-22
================================================================
【资金总览】总资产 116,400 | 股票 80,150（68.9%）| 现金 36,250（31.1%） 🟢正常 | 浮盈 +16,400
【今日指令】🚨 有需要立即处理的信号！ 涉及：纳指100ETF、标普500ETF、中概互联网ETF…

--- 1. 核心风控（溢价与回撤）---
• 纳指100ETF(513100)：溢价率 +8.67%（🚨强提醒） | 距 52周高点 -16.7%（🟠机会区域） RSI 48.5  → 本周定投金额增加 50%
• 中概互联网ETF(513050)：溢价率 -3.69%（🟢正常） | 距 52周高点 -38.2%（🔴极端区域） RSI 53.8  → 深度回撤，重点关注

--- 2. 仓位与纪律 ---
• ⚠️ 沪深300ETF(510300) 仓位 41.2% / 目标 30.0%（超配）— 已超目标，停止主动买入
• 🟢 纳指100ETF(513100) 仓位 27.7% / 目标 30.0%（低仓位机会区）— 低配 + 回撤机会区，优先补仓

--- 3. 本周定投计划 ---
• 中概互联网ETF(513050) weekly 🔴加码：1,500 元（常规 1,000 → 进入极端区，加码 ×1.5）
• 纳指100ETF(513100) weekly 🔴加码：1,500 元（常规 1,000 → 进入机会区，加码 ×1.5）

--- 4. 规则触发预警 ---
• 纳指100ETF(513100) 距离触发【极端区域加仓点】还差：-8.3%
• 标普500ETF(513650) 距离触发【禁止场内追买(溢价>5.0%)】还差：1.1%
```

## 监控规则

**QDII 溢价率**（`premium = (场内价 - IOPV) / IOPV`）——跨境 ETF 场内价常偏离净值，高溢价追买 = 高价接盘：

| 溢价率 | 状态 | 建议 |
|--------|------|------|
| < 1.5% | 🟢 正常 | 可正常场内定投 |
| 1.5%~3% | 🟡 注意 | 减小场内买入 |
| 3%~5% | 🔴 高风险 | 禁止场内追买 |
| > 5% | 🚨 强提醒 | 暂停场内买入，改场外或等待 |

**52 周回撤决策**（`drawdown = (当前价 - 52周高) / 52周高`）——把「看数据」升级为「给动作」：

| 距高点 | 区域 | 动作 |
|--------|------|------|
| 0 ~ -10% | 🟢 正常 | 正常定投（×1.0） |
| -10% ~ -15% | 🟡 关注 | 定投 ×1.2 |
| -15% ~ -25% | 🟠 机会 | 定投 ×1.5 |
| < -25% | 🔴 极端 | 重点关注，可分批加大 |

阈值、关注列表、扫描时间都在 `monitor/config.py`，改配置即可，无需动策略代码。

## 目录结构

```
monitor/
├── config.py              # 关注列表 / 阈值 / 定时 / 存储 / Telegram 配置
├── fetch.py               # 实时快照获取（场内价 + IOPV，akshare）
├── database/              # MySQL / SQLAlchemy 数据中心
│   ├── models.py          #   dataclass 数据模型
│   └── sqlite.py          #   旧库迁移与测试兼容（非运行时数据库）
├── portfolio/
│   ├── position_service.py  # 交易流水 → 自动算持仓/成本/现金
│   └── asset_calculator.py  # 市值 / 盈亏 / 仓位 / 每日快照
├── strategy/
│   ├── premium.py         # QDII 溢价率监控（阈值读 DB）
│   ├── drawdown.py        # 52 周回撤决策
│   ├── discipline.py      # 纪律检查（追高 / 恐慌机会）
│   ├── allocation.py      # 仓位控制（实际 vs 目标权重）
│   ├── cash_defense.py    # 现金防线
│   └── dca_plan.py        # 定投计划（正常 / 加码）
├── notification/
│   ├── telegram.py        # Telegram Bot 推送
│   └── service.py         # 统一接口 send_notification(msg, level)
├── summary.py             # 今日行动摘要（哨兵报告）
├── scan.py                # 每日扫描编排
└── scheduler.py           # APScheduler 定时任务（10:00 / 14:30）
monitor.py                 # 入口
```

## 数据库（数据中心）

MySQL 是系统唯一运行时数据中心，SQLAlchemy ORM 负责表结构和连接管理：

- `etf_info` — ETF 基础信息（名称/类型/是否 QDII，不写死在代码）
- `trade_logs` — 交易流水（**唯一真相源**）
- `portfolio` — 持仓（由流水自动算出，含目标权重）
- `account_funds` — 现金台账（买卖自动记账）
- `portfolio_snapshots` — 每日资产快照（资产曲线 / 回撤 / 月报原料）
- `strategy_config` — 策略参数入库，**改参数不改代码**
- `investment_plan` — 每只 ETF 的定投频率 / 金额 / 加码倍数
- `etf_price_history` / `signal_history` — 每日价格与触发信号

## 持仓记账与组合判断

持仓永远由交易流水推导，不手工维护 `shares`：

```python
from monitor import database as db
from monitor.portfolio import position_service as ps

db.init_db()
ps.deposit(215000)                          # 入金
ps.record_trade("513100", "buy", 15000, 1.45)   # 买入 → 自动算成本、扣现金
ps.record_trade("513100", "sell", 3000, 2.10)   # 卖出 → 返回已实现盈亏
db.set_target_weight("513100", 0.30)        # 设目标仓位 30%（供仓位控制）
db.set_investment_plan("513100", "weekly", 1000, 1.3)  # 定投计划
```

录入后，每日扫描的报告会自动带上**资金总览、现金防线、仓位控制、纪律检查、本周定投计划**。

判断规则（阈值都在 `strategy_config` 表，可在线改）：

| 系统 | 规则 |
|------|------|
| 现金防线 | 现金 >50% 🟢 充足 / 30-50% 🟢 正常 / 10-30% 🟡 偏低 / <10% 🔴 暂停买入 |
| 仓位控制 | 实际 > 目标+5pt ⚠️ 超配停买；低配 + 回撤机会区 🟢 优先补仓 |
| 纪律检查 | 距高点 >-5% 且 RSI>70 ⚠️ 追高；距高点 <-20% 且 RSI<35 🟢 恐慌机会 |
| 定投计划 | 机会区 / 极端区 → 常规金额 × 加码倍数 |

## 通知（Telegram）

只在**异常**时推送（QDII 溢价、回撤触发、仓位异常、现金不足、纪律信号），
且仅 `WARNING` 及以上级别，日常不打扰。可直接在 `monitor/config.py` 修改：

```python
TELEGRAM_BOT_TOKEN_CONFIG = "123456:ABC..."
TELEGRAM_CHAT_ID_CONFIG = "123456789"
```

网页已使用账号密码登录。首次部署建议设置 `ETF_INITIAL_USERNAME`、
`ETF_INITIAL_PASSWORD` 和 `ETF_JWT_SECRET`；详见 [部署说明](docs/deployment.md)。
`TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID` 环境变量优先级更高，配置修改后需要重启服务。

Telegram 自动化测试默认不会真的发消息：

```bash
python -m unittest tests.test_telegram_notification -v
```

需要验证真实 Bot 和 Chat ID 时，显式开启端到端测试。测试直接读取
`monitor/config.py` 中的 `TELEGRAM_BOT_TOKEN_CONFIG` 和
`TELEGRAM_CHAT_ID_CONFIG`：

```bash
RUN_TELEGRAM_INTEGRATION_TEST=1 python -m unittest \
  tests.test_telegram_notification.TelegramIntegrationTest -v
```

> Telegram 在国内需代理；程序沿用系统/环境代理访问 `api.telegram.org`。

## 部署（Docker / cron）

常驻进程：`python monitor.py --schedule`。或用系统 cron 直接调单次扫描：

```cron
0  10 * * 1-5  cd /path/to/stock-backtest && .venv/bin/python monitor.py
30 14 * * 1-5  cd /path/to/stock-backtest && .venv/bin/python monitor.py
```

## 开发进度

- **Phase 1 ✅**：SQLite 数据中心（交易流水自动算持仓 / 成本 / 现金）、资产计算、每日扫描、QDII 溢价、52 周回撤、今日摘要。
- **Phase 2 ✅**：策略参数入库、纪律检查（追高 / 恐慌机会）、仓位控制、现金防线、定投计划、Telegram 通知（仅异常）。
- **Phase 3（规划中）**：日 / 周 / 月报、每日自动运行 wiring、数据库自动备份、复利预测、累计份额统计、Web 界面。报告中「长线复利锚定」段落已预留。

*监控仅为提醒工具，基于历史与实时数据的规则判断，不构成投资建议。*
