# ETF 定投投资操作系统 — 程序架构设计文档

配套文档：[etf_functional_spec.md](etf_functional_spec.md)（功能说明）、[etf_daily_report_design.md](../../etf_daily_report_design.md)（数据模型的原始推导过程）、[database_schema.md](database_schema.md)（完整建表 SQL）。本文档是面向实现的架构总纲。

> **本轮变更摘要**：新增 `monitor/wealth_projection.py` 计算服务（复利预测/财富里程碑/本金vs复利/熊市模拟）+ `web/routers/wealth.py` + 前端页面8，服务功能文档新增的模块6"长期财富规划"。**不新增数据表**——收益率假设复用 `strategy_config`（新增 `wealth` 策略键），当前资产/月度投入复用已有的 `portfolio_snapshots`/`investment_plan`，预测结果不落库，纯函数实时计算。

---

## 一、系统分层（概念模型）

```
ETF Investment Cockpit

数据层    行情 / 估值 / 溢价 / 持仓 / 现金
   ↓
分析层    市场位置 / 风险 / 配置偏离 / 纪律
   ↓
决策层    今日状态 / 投资建议 / 通知 / 长期财富推演
   ↓
展示层    Web / Telegram / 月报
```

这个分层决定了代码怎么组织：数据层只管"取数、存数"，不含判断；分析层把数据转成客观指标（位置/偏离/执行率）；决策层把指标转成状态结论与关注度（带置信度，只描述现状，不下指令）；展示层只做渲染，不做二次判断。**没有一层会调用交易接口**——这是产品定位的硬边界，也是架构边界。

---

## 二、物理部署视图

**在 [stock-backtest](..) 仓库内新增 `web/` + `frontend/`，不单独建项目**（本文档即存放于该仓库的 `docs/` 目录下）。

```
┌───────────────────────────────────────────┐
│  浏览器（桌面 Web 优先）                     │
│  Vue3 + Vite 单页应用                        │
└───────────────────┬─────────────────────────┘
                     │ HTTP + X-Access-Token
┌───────────────────▼─────────────────────────┐
│  服务器：单一 Python 进程（systemd 常驻 7×24） │
│  ┌─────────────┐  ┌──────────────────────┐   │
│  │ web/routers │  │ APScheduler（后台线程） │   │
│  └──────┬──────┘  └──────────┬───────────┘   │
│         │   直接 import 调用   │               │
│  ┌──────▼──────────────────────▼──────────┐  │
│  │ monitor/ 服务层                          │  │
│  └──────────────────┬───────────────────────┘  │
│              ┌───────▼────────┐                 │
│              │ Telegram Bot API│                │
│              └────────────────┘                 │
└──────────────────────┼───────────────────────────┘
                        ▼
              monitor_data/monitor.db（SQLite，WAL）
```

---

## 三、目录结构

```
stock-backtest/
├── monitor/
│   ├── database/sqlite.py
│   ├── strategy/
│   │   ├── action.py            # position_zone / attention_level 分级（不含交易动词）
│   │   ├── allocation.py        # 改：读 asset_allocation 表（不再读 portfolio.target_weight）
│   │   └── cash_defense.py      # 改：新增 evaluate_cash_plan()，与现有比例预警互补
│   ├── portfolio/
│   │   └── position_service.py  # 改：sync_position() + recalculate_position()
│   ├── premium_monitor.py       # 新增：QDII 溢价独立模块（历史均值/异常程度）
│   ├── daily_report.py          # 组装每日结论 + 估值 + 状态卡（含置信度）
│   ├── discipline.py            # 投资纪律统计
│   ├── monthly_review.py        # 月度总结
│   ├── wealth_projection.py     # 新增：复利预测/财富里程碑/本金vs复利/熊市模拟，纯计算，不落库
│   └── scheduler.py             # SCAN_TIMES 三个时间点
├── src/
│   ├── range52w.py              # + compute_recent_range()
│   └── valuation.py             # 现有，直接复用
├── web/
│   └── routers/
│       ├── dashboard.py         # 首页 + 今日计划 + 状态卡 + 投资状态四维星级
│       ├── positions.py         # 持仓/交易(模式A)/同步(模式B)/资金
│       ├── allocation.py        # 目标资产配置（新增）
│       ├── watchlist.py
│       ├── plans.py             # 定投计划 + 打卡
│       ├── strategy.py
│       ├── signals.py           # 信号历史(含确认状态) + 每日报表 + range_metrics
│       ├── premium.py           # QDII 溢价历史（新增）
│       ├── discipline.py
│       ├── review.py
│       ├── wealth.py            # 新增：财富规划页接口
│       └── analysis.py          # P2
└── frontend/src/views/           # Dashboard / Positions / Allocation / Watchlist / Plan / Strategy / Signals / Wealth（新增）
```

---

## 四、技术栈选型（不变）

FastAPI + SQLite（WAL，原生 `sqlite3`）+ APScheduler + akshare/yfinance + Telegram Bot API + Vue3/Vite/TS/Element Plus/ECharts，单进程 + systemd，不用 Docker/MySQL/Redis，不采用 [FastAPI-Template](../../FastAPI-Template) 的 RBAC 骨架。

---

## 五、数据库完整设计

> 本节只保留关键设计决策的说明和代表性 SQL 片段；**完整建表语句、每张表的字段注释以 [database_schema.md](database_schema.md) 为准**，两份文档如有出入以后者为准，避免同一张表的定义在两处漂移不一致。

### 5.1 现有表（不改）

`etf_info`、`strategy_config`、`etf_price_history`（**改**：不再写 `iopv`/`premium` 列，这两列的写入迁移到新的 `premium_history`，`etf_price_history` 只保留 `price`/`pct_from_high`）。

### 5.2 `trade_logs` / `account_funds` / `portfolio` —— 持仓与记账一致性设计（本轮最大调整）

**问题①**：上一版模式B（`sync_position`）直接覆盖 `portfolio`，会导致 `trade_logs`（模式A的历史）和 `portfolio` 的当前值互相矛盾，未来收益归因、纪律统计两个数据源打架。

**问题②（本轮新增）**：`trade_logs`（交易事实）和 `account_funds`（现金流水）职责不同但都要记一笔现金变动，如果两边都能被独立写入，容易出现"买入一次、现金减少两次"的重复记账。**修正**：`account_funds` 只有一个合法写入路径——`record_trade()` 写完 `trade_logs` 后自动生成对应的 `account_funds` 记录（`source_type='trade'`），`deposit()`/`withdraw()` 各自只写 `account_funds`；Web 层不提供任何直接写 `account_funds` 的接口，从入口上杜绝手工绕过。`trade_logs` 本身也把原来含糊的 `amount`（"含手续费"）拆成 `gross_amount`/`fee`/`net_amount`，成交金额与实际现金变动分开存，完整字段见 database_schema.md。

**问题①的修正**：`portfolio` 不再被任何一种模式直接写入，改成"计算出来的缓存"，唯二的输入源各自只增不改，并加上 `cost_method='weighted'`（加权平均成本，ETF 长期定投的标准口径，字段预留未来支持 FIFO）：

```sql
-- 新增：同步记录（模式B 的写入落这里，不再直接改 portfolio）
CREATE TABLE IF NOT EXISTS position_sync_logs (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    date      TEXT NOT NULL,
    code      TEXT NOT NULL,
    shares    REAL NOT NULL,
    avg_cost  REAL NOT NULL,
    source    TEXT DEFAULT 'manual_sync',
    note      TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sync_code_date ON position_sync_logs(code, date);

-- portfolio 表结构不变（shares/avg_cost/updated_at），
-- 但语义变成"最近一次 recalculate_position() 的计算结果"，不再被外部直接 upsert
```

```python
# monitor/portfolio/position_service.py

def sync_position(code, shares, avg_cost, date=None, note="") -> dict:
    """模式B：只插入 position_sync_logs（同步记录），不碰 portfolio。"""
    db.insert_position_sync(code, shares, avg_cost, date or _today(), note)
    return recalculate_position(code)


def recalculate_position(code: str) -> dict:
    """
    portfolio 的唯一写入口，取以下两者中较新的作为基准，再重放基准之后的交易：
      latest_sync = position_sync_logs 里该 code 最新一条（若有）
      base = latest_sync 存在 → (shares, avg_cost) 以它为起点；否则 (0, 0)
      trades_after = trade_logs 里日期 > latest_sync.date 的记录（若无 sync 则取全部）
    在 base 基础上按买/卖公式重放 trades_after，得到最终 shares/avg_cost，upsert 进 portfolio。
    """
```

关系图（对应功能文档模块1的描述）：

```
trade_logs ────────┐
                    ▼
              recalculate_position() ──→ portfolio（计算缓存）
                    ▲
position_sync_logs ─┘（人工同步 = 重放的新起点，不覆盖、不删除 trade_logs）
```

`record_trade()`（模式A）写完 `trade_logs` 后调用 `recalculate_position(code)`；`sync_position()`（模式B）写完 `position_sync_logs` 后同样调用 `recalculate_position(code)`。两个入口收敛到同一个计算函数，`portfolio` 永远是可以被重新推导出来的缓存，不是原始数据——这一点和 `trade_logs` 本身作为"唯一真相源"的设计哲学是一致的，只是现在真相源有两个（各自只增不改），计算过程需要合并。

### 5.3 `asset_allocation` —— 目标资产配置（新增，⭐本轮最重要的补充）

```sql
CREATE TABLE IF NOT EXISTS asset_allocation (
    code          TEXT PRIMARY KEY,
    category      TEXT,           -- 分类层级（新增），如"中国宽基"/"美股科技"，饼图按大类聚合用
    target_weight REAL NOT NULL,   -- 目标权重 0~1
    max_weight    REAL,            -- 上限，NULL 则用 strategy_config 的全局 over_band 兜底
    min_weight    REAL             -- 下限
);
```

`portfolio.target_weight` 列废弃，`monitor/strategy/allocation.py` 改成读这张表，不再读 `portfolio`。每日扫描时计算实际权重（`市值/总资产`）与 `target_weight` 的偏离，超出 `max_weight`/`min_weight` 触发信号；未设置上下限的标的退回用 `strategy_config` 里现有的 `allocation.over_band`（目标±N个百分点）兜底。`category` 用于页面3资产配置饼图按大类（中国资产/海外资产/现金）聚合展示，不需要单开分类映射表。

### 5.4 `premium_history` —— QDII 溢价独立模块（新增）

```sql
CREATE TABLE IF NOT EXISTS premium_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    date          TEXT NOT NULL,
    code          TEXT NOT NULL,
    market_price  REAL,
    iopv          REAL,
    premium_pct   REAL,
    level         TEXT,  -- green/yellow/red/strong
    source        TEXT   -- 数据来源，如 'akshare'/'天天基金'/'东方财富'，新增，用于追溯异常是否来自数据源口径差异
);
CREATE INDEX IF NOT EXISTS idx_premium_code_date ON premium_history(code, date);
```

"过去一年平均溢价 vs 当前，异常程度"不额外存字段，查询时用 `AVG(premium_pct) WHERE date >= 一年前` 现算——和纪律统计/月度总结一样的原则：单人数据量小，即时聚合比预存滚动值更不容易出错。`source` 字段是本轮新增：QDII 数据可能来自 akshare/天天基金/东方财富/基金公司多个渠道，口径可能有差异，遇到"为什么今天溢价异常"时先看是不是数据源本身的问题，不是必然的市场异常。

### 5.5 `daily_position_report` —— 补估值来源 + 策略版本 + `action` 改名 `attention_level`

**改动**：`action`（hold/watch/increase/pause）改名 `attention_level`（low/normal/high），并去掉 `action_multiplier` 列。原因：
- `increase`/`pause` 这类交易动词命名的字段，未来很容易被顺手接成"自动加仓/自动暂停"，从命名上先掐掉这条路——`attention_level` 只表达"这只标的现在值不值得多看两眼"，方向性判断（该多看是因为便宜还是因为贵）全部放在 `signal_reason` 文字里，不隐含在枚举值里。
- `action_multiplier` 本来就是重复字段：定投计划的加码倍数一直是 [dca_plan.py](../monitor/strategy/dca_plan.py) 直接从 `zone`（`position_zone`）和策略参数里的 multiplier 独立算出来的，从没真正依赖过这一列，删掉即可，不影响 `dca_plan.build_plan()` 的现有逻辑。

```sql
CREATE TABLE IF NOT EXISTS daily_position_report (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    date               TEXT NOT NULL,
    code               TEXT NOT NULL,
    name               TEXT,
    current_price      REAL,
    price_status       TEXT NOT NULL,
    range_position_pct REAL,
    position_zone      TEXT,
    attention_level    TEXT,        -- low/normal/high（原 action，改名去交易化）
    valuation_status    TEXT,       -- cheap/normal/expensive/unavailable
    valuation_source    TEXT,       -- PE_HISTORY/PB_HISTORY/UNAVAILABLE
    valuation_note       TEXT,       -- 不可用时的原因说明，复用 valuation.py 的 note
    rule_name          TEXT,
    signal_reason      TEXT,
    strategy_version   TEXT         -- 如 'v1.0'
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_daily_report_date_code
    ON daily_position_report(date, code);
```

**没有加 `market_state` 列**：本轮评审提出想要一个"市场整体氛围"标记（如系统性下跌时全局 `panic`），这和 `attention_level`（针对单个标的）是不同维度，塞进这张按 `(date, code)` 为主键的表会导致同一天所有行要写重复值、还容易更新不一致。改成独立的 `market_state_daily(date, market_state, note)` 表，一天一行，见 5.7。

### 5.6 `signal_history` —— 补确认状态 + 策略版本 + 触发数值

```sql
ALTER TABLE signal_history ADD COLUMN viewed_at  TEXT;   -- 网页标记"已查看"的时间，NULL=未查看
ALTER TABLE signal_history ADD COLUMN handled_at TEXT;   -- 标记"已处理"的时间
ALTER TABLE signal_history ADD COLUMN strategy_version TEXT;
ALTER TABLE signal_history ADD COLUMN signal_value REAL; -- 触发时的具体数值（新增），如溢价率4.8、回撤-25.6
```

不新开 `signal_events` 表——`signal_history` 本身已经是"信号产生记录"，确认状态是它的新属性，不是一份新数据。策略版本号来自 `monitor/config.py` 里的常量 `STRATEGY_VERSION`，规则阈值发生实质变化时手动递增。`signal_value` 让复盘能统计"过去一年溢价信号触发了几次、幅度分布如何"，不用从 `reason` 文本里正则解析数字。

### 5.7 其余新增/改造表

`range_metrics`（60d/120d/250d/52w 统一存储）、`notification_log`（24小时降噪）、`overnight_reference`（隔夜外盘参考）、`watchlist`（关注列表迁移出代码）、`portfolio_snapshots.max_drawdown`（+ **本轮新增** `stock_cost`，保存快照当天的持仓总成本，历史收益率不再依赖会被重算覆盖的 `portfolio` 当前值）、`investment_plan.weekday`（+ **本轮新增** `status`，`active/paused/disabled`，用户手动控制的计划开关，与"今日建议暂停"这类每日临时文案是两回事）。

**本轮新增两张表**：
- `market_state_daily(date, market_state, note)`：市场整体氛围（normal/cheap/expensive/panic），一天一行，V1 用简单规则（多数标的同时处于极端区+低估→panic）计算，仅用于展示，不参与任何自动决策。
- `system_config(key, value)`：非敏感系统设置（`telegram_chat_id`/`timezone`/`currency`/昵称）。真正的密钥（`TELEGRAM_BOT_TOKEN`、Web 的 `X-Access-Token`）继续走环境变量，不进这张表。

**`dca_checkin` 补 `status` 字段（本轮修正）**：

```sql
CREATE TABLE IF NOT EXISTS dca_checkin (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    date    TEXT NOT NULL,
    code    TEXT NOT NULL,
    status  TEXT NOT NULL DEFAULT 'UNKNOWN',  -- DONE / SKIP / UNKNOWN（新增）
    note    TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_checkin_code_date ON dca_checkin(code, date);
```

原设计里"没有打卡记录"这一件事，无法区分"忘了打卡""确实没投""不需要投"三种情况。补上 `status`：`DONE`=已完成，`SKIP`=主动跳过（如溢价过高按建议暂停），`UNKNOWN`=默认值/用户没有明确标记。`discipline.py` 统计执行率时，只有 `SKIP` 才不计入"未完成"（因为是按系统建议主动跳过，不是纪律问题），`UNKNOWN` 计入"待确认"单独展示，不直接判定为纪律失败。

### 5.8 `cash_plan` —— 现金流计划（新增）

单例配置（个人自用不需要多套计划），把"留多少现金安全垫 / 每月计划投入多少 / 看未来几个月"这几条一直强调的投资习惯变成可配置项：

```sql
CREATE TABLE IF NOT EXISTS cash_plan (
    id                    INTEGER PRIMARY KEY CHECK (id = 1),  -- 单例
    min_cash              REAL,   -- 现金安全垫下限（绝对金额）
    monthly_invest_amount REAL,   -- 每月计划投入金额（可从 investment_plan 汇总建议值，允许手动覆盖）
    emergency_months      REAL    -- 前瞻窗口：往未来看几个月
);
```

`monthly_invest_amount` 不自动覆盖用户设置——`investment_plan` 里的正常金额×加码倍数会因为溢价/回撤信号浮动，系统只在 UI 里给一个"建议值"供参考，实际以用户填的数为准，避免安全垫判断被系统自己的加码逻辑悄悄带偏。

### 5.9 长期财富规划 —— 不新增表，只加 `strategy_config` 键值

**原则再次确认**：事实数据才入库（交易/持仓/现金/计划/快照），预测结果一律不入库（财富预测、收益预测、未来金额）——这些全部是查询时现算的衍生值，落库反而制造"过时预测还摆在那里"的新一致性问题。

收益率情景假设复用现有的 `strategy_config` 表（`strategy_name/param_name/param_value`），不新开表：

```sql
INSERT OR IGNORE INTO strategy_config(strategy_name, param_name, param_value) VALUES
    ('wealth', 'return_conservative', 0.05),  -- 保守情景年化
    ('wealth', 'return_normal',       0.07),  -- 中性情景年化
    ('wealth', 'return_optimistic',   0.10);  -- 乐观情景年化
```

财富里程碑目标金额（50万/100万/300万/500万）不需要用户逐个配置，也不必入库，用一个代码常量做默认值，API 允许 query 参数覆盖：

```python
# monitor/config.py
WEALTH_MILESTONES = [500_000, 1_000_000, 3_000_000, 5_000_000]
```

`wealth_projection.py` 的输入全部来自已有事实表：`current_asset` 取 `portfolio_snapshots` 最新一条的 `total_asset`，`monthly_invest` 取 `investment_plan`（排除 `status='disabled'`）按频率折算的月度合计，`annual_return` 三档取上面的 `strategy_config`。详细计算函数见 8.7。

---

## 六、后端分层设计

```
web/routers（薄 HTTP 层）
        ↓
monitor/ 服务层（scan / daily_report / discipline / monthly_review /
                 premium_monitor / portfolio / strategy / notification）
        ↓
monitor/database/sqlite.py（唯一数据访问层）
        ↓
monitor_data/monitor.db
```

---

## 七、API 路由清单

| 页面 | 方法 | 路径 | 说明 |
|---|---|---|---|
| 仪表盘 | GET | `/api/dashboard` | 资产总览 + 今日计划 + 今日状态卡(含confidence) + 投资状态四维星级 + 市场整体状态(market_state_daily) |
| 仪表盘 | GET | `/api/snapshots?limit=90` | 资产曲线（含max_drawdown） |
| 仪表盘 | POST | `/api/scan` | 手动触发一次扫描 |
| 持仓管理 | GET | `/api/positions` | 持仓列表（`recalculate_position` 结果） |
| 持仓管理 | POST | `/api/trades` | 记一笔买/卖（模式A，自动写 trade_logs + account_funds 两张表，非两次独立请求） |
| 持仓管理 | POST | `/api/positions/{code}/sync` | 快速同步（模式B，写 `position_sync_logs`） |
| 持仓管理 | POST | `/api/cash` | 入金/出金 |
| **资产配置** | GET/PUT | `/api/asset-allocation` | 目标/上限/下限配置 + 每日偏离 |
| **现金流计划** | GET/PUT | `/api/cash-plan` | 安全垫/月度投入/前瞻窗口配置 + 充足性判断 |
| 定投计划 | GET/PUT | `/api/plans` | 频率/星期/金额/加码倍数/状态(active-paused-disabled) |
| 定投计划 | POST | `/api/dca-checkin` | "本周已定投"打卡 |
| 关注列表 | GET/POST/DELETE | `/api/watchlist` | — |
| 策略参数 | GET/PUT | `/api/strategy-config` | — |
| 信号历史 | GET | `/api/signals?limit=50` | 含 rule_name/signal_reason/strategy_version/viewed_at/handled_at |
| 信号历史 | PATCH | `/api/signals/{id}/ack` | 标记已查看/已处理 |
| 每日报表 | GET | `/api/daily-report?days=30` | 含 valuation_source/note |
| 每日报表 | GET | `/api/range-metrics?code=&range_type=` | — |
| **溢价监控** | GET | `/api/premium-history?code=&days=365` | 历史溢价 + 均值 + 异常程度 |
| 投资纪律 | GET | `/api/discipline?period=ytd\|3m` | — |
| 复盘 | GET | `/api/monthly-review?year=&month=` | — |
| **财富规划** | GET | `/api/wealth-planning?years=10` | 三档情景复利曲线 + 财富里程碑预计年份 + 本金vs复利拆解 + 熊市模拟，全部现算不落库 |
| 深度分析（P2） | POST | `/api/analysis/{code}` | — |

---

## 八、决策层设计细节

### 8.1 价格位置分级 + 关注度（原 position_zone / action 解耦，本轮改名去交易化）

```python
# monitor/strategy/action.py

def classify_position_zone(range_position_pct: float) -> str:
    """纯价格位置分类，不含任何操作倾向。"""
    if range_position_pct >= 70: return "high"
    if range_position_pct >= 40: return "normal"
    if range_position_pct >= 15: return "low"
    return "extreme"


def decide_attention_level(position_zone: str, premium_level: str | None = None) -> str:
    """（原 decide_action，本轮改名+简化）
    只回答"值不值得多关注"，不回答"该买还是该卖"：
      extreme / low → high（位置极端，无论是风险还是机会都值得关注）
      normal        → normal
      high          → normal，若同时 premium_level 为 red/strong → high（溢价过高也是需要关注的信号）
    不返回倍数——加码倍数完全由 dca_plan.py 独立算，这里不掺和。
    Returns: "low" / "normal" / "high"
    """
```

`attention_level` 只有强弱三档，没有方向；具体"为什么值得关注、是机会还是风险"全部写在 `signal_reason` 的文字里，不编码进枚举值——这是本轮最大的一处措辞/数据模型调整，目的是从命名上就掐掉"以后顺手接成自动加仓"的可能性。

### 8.2 目标配置偏离评估

```python
# monitor/strategy/allocation.py（改）
def evaluate_allocation(asset: dict, targets: list[dict]) -> list[dict]:
    """targets 来自 db.get_asset_allocation()（表 5.3），不再来自 portfolio.target_weight。
    输出每个 code 的 actual/target/deviation/state(under/ok/over)/建议文案。"""
```

### 8.3 QDII 溢价独立模块

```python
# monitor/premium_monitor.py（新增，从 scan.py 内联逻辑中拆出来）
def evaluate_premium(snapshot: dict) -> dict: ...          # 原有单次判定，逻辑不变，补充记录 source

def premium_anomaly(code: str, current_pct: float) -> dict:
    """新增：查 premium_history 近一年 AVG(premium_pct) 作为基准，
    比较 current_pct 与基准的偏离幅度，输出 '低/中/高' 异常程度。"""
```

### 8.4 今日状态卡（本轮重新设计：只描述状态，不给建议动作）

```python
# monitor/daily_report.py
def build_status_card(report_row: dict) -> dict:
    """
    输出"当前环境是什么"，不是"系统建议你做什么"——不返回 suggestion/建议动作，
    只返回客观状态描述 + 原因 + 中性参考语（"保持原计划"/"可适当提高关注"这类，
    不用"建议加仓/建议买入"）。

    confidence 启发式规则（不做机器学习）：
      可用维度数 = 有效参与判断的维度个数（valuation/premium/trend 里 unavailable 的不计入）
      方向一致数 = 各维度指向同一状态方向的个数
      confidence = high   如果 可用维度 >= 3 且方向一致数 == 可用维度
                 = low    如果 可用维度 <= 1，或方向明显冲突（如价格低位但估值偏贵）
                 = medium 其余情况
    Returns: {"state": str, "reason": [str, ...], "reference": str, "confidence": "low"/"medium"/"high"}
    """
```

### 8.5 现金流计划评估

```python
# monitor/strategy/cash_defense.py（新增函数，与现有的比例预警互补）
def evaluate_cash_plan(current_cash: float) -> dict:
    """
    plan = db.get_cash_plan()
    projected_invest = plan.monthly_invest_amount * plan.emergency_months   # 未来N个月计划投入
    remaining_after  = current_cash - projected_invest
    status = "充足" if remaining_after >= plan.min_cash else "不足"
    Returns: {current_cash, horizon_months, projected_invest, remaining_after, min_cash, status}
    """
```

`evaluate_cash()`（现有，看当下现金比例）回答"现在现金占比健不健康"；`evaluate_cash_plan()`（新增，看未来现金流）回答"按现在的定投节奏投下去，安全垫还能撑几个月"——两个函数共用同一个 `cash_defense.py` 模块，但关注点不同，互不替代。

### 8.6 投资状态四维星级（不汇总）

```python
# web/routers/dashboard.py
def investment_status(...) -> dict:
    return {
        "cash_safety": stars_from_cash_ratio_and_plan(...),# 资金安全（比例预警 + 现金流计划综合）
        "discipline":  stars_from_discipline_rate(...),   # 执行纪律
        "risk_exposure": 5 - min(4, active_warning_count),# 风险暴露
        "allocation_fit": stars_from_deviation(...),      # 配置合理（依赖 5.3）
    }
    # 刻意不返回加权总分——四个维度各自展示，避免"游戏化"掩盖具体问题
```

### 8.7 长期财富规划（`wealth_projection.py`，纯函数，不落库）

复利计算用标准的"月度定投未来值"公式：月利率 `i = annual_return / 12`，月数 `n = years * 12`：

```
FV = current_asset × (1+i)^n + monthly_invest × [((1+i)^n − 1) / i]
```

```python
# monitor/wealth_projection.py

def project(current_asset: float, monthly_invest: float,
           annual_return: float, years: int) -> list[dict]:
    """逐年计算 FV，返回 [{"year": 2027, "amount": ...}, ...]，不落库。"""

def project_scenarios(current_asset: float, monthly_invest: float, years: int) -> dict:
    """保守/中性/乐观三档，年化收益率读 strategy_config('wealth', 'return_*')。
    Returns: {"conservative": [...], "normal": [...], "optimistic": [...]}"""

def find_milestone_years(current_asset: float, monthly_invest: float,
                         annual_return: float,
                         milestones: list[float] = WEALTH_MILESTONES) -> dict:
    """按年逐步累加 FV，找到首次超过每个里程碑金额的年份。
    单调递增（定投+正收益率），逐年循环足够，不需要解方程。
    Returns: {500000: 2028, 1000000: 2031, 3000000: 2038, 5000000: None(超出计算年限)}"""

def principal_vs_growth(current_asset: float, monthly_invest: float,
                        annual_return: float, years: int) -> dict:
    """
    principal = current_asset + monthly_invest × 12 × years   # 本金：现有资产+后续累计投入
    final     = project(...) 在 years 那一年的 amount
    growth    = final − principal                             # 复利贡献
    Returns: {"total": final, "principal": principal, "growth": growth}
    """

# 历史回撤-恢复周期参考：静态常量，不是实时数据，不是预测
BEAR_MARKET_REFERENCE = [
    {"event": "2008全球金融危机", "drawdown_pct": -45, "recovery_note": "主要市场大致1~2年恢复至前高"},
    {"event": "2015 A股股灾",     "drawdown_pct": -40, "recovery_note": "沪深300约2年左右恢复"},
    {"event": "2020疫情冲击",     "drawdown_pct": -35, "recovery_note": "全球主要市场数月内恢复，反弹速度历史罕见"},
]

def bear_market_simulation(current_asset: float,
                           drawdown_pcts: list[float] = (-20, -35, -45)) -> list[dict]:
    """current_asset × (1+pct/100) 的简单乘法 + 从 BEAR_MARKET_REFERENCE 里找最接近幅度的历史参考。
    明确目的：心理准备，不是市场预测——文案里强制带这句说明，前端不能省略。"""
```

`web/routers/wealth.py` 的 `/api/wealth-planning` 把这四个函数的结果拼成一个响应，`current_asset`/`monthly_invest` 从 `portfolio_snapshots`/`investment_plan` 现查，每次请求都是最新数据，没有缓存过期的问题。

---

## 九、调度设计（不变）

```python
SCAN_TIMES = [(10, 0), (14, 30), (23, 30)]
```

10:00/14:30 完整扫描（含估值/溢价/配置偏离，落 `daily_position_report`/`range_metrics`/`premium_history`）；23:30 只抓隔夜外盘参考。

---

## 十、通知设计

- **降噪**：同一 `(code, signal_type)` 24 小时内只推一次（`notification_log`）。
- **确认状态**：TG 推送内容里带信号 ID 或标的代码，用户在网页上点"已查看/已处理"回写 `signal_history.viewed_at`/`handled_at`，月度复盘时能统计"有多少提醒被真正处理了"。

---

## 十一、部署架构（不变）

systemd 常驻 7×24，`X-Access-Token` Header 校验，SQLite + WAL，部署前确认服务器出网到 `api.telegram.org`。

---

## 十二、开发路线图（本轮重新排序）

> 上一版按"数据层→策略层→Web层→前端"排列，容易变成"先把所有页面做完才能用"。这次调整为**先跑通核心闭环，再扩展资产管理，最后才是 Web**——系统真正的价值是"每天自动告诉你有没有事情值得关注"，不是网页本身，Web 只是一个更好的查看方式。

**Phase 1：核心闭环（跑通 = 每天早上收到"今天该关注什么"）**
1. `range52w.py` 加 `compute_recent_range()`
2. `strategy/action.py`：`classify_position_zone()` + `decide_attention_level()`
3. `premium_monitor.py`：独立溢价模块 + `premium_history` 表（含 `source`）
4. `daily_report.py`：落库每日结论（含估值调用、状态卡+置信度、`market_state_daily`）
5. `SCAN_TIMES` 加 23:30，`scheduler.py` 常驻
6. `notification/service.py` 接入降噪，验证 Telegram 端到端可用；`system_config` 表落地，`telegram_chat_id`/`timezone` 迁出硬编码
7. **验收标准**：不依赖任何网页，命令行/cron 就能每天收到一条准确、不重复骚扰的 TG 消息

**Phase 2：资产管理（持仓 / 现金 / 配置）—— 对应功能文档 V1**
8. `position_service.py`：`sync_position()` + `recalculate_position()`（含 `position_sync_logs`）；`record_trade()` 改造为 `trade_logs`(gross/fee/net) + `account_funds`(source_type) 单一写入口
9. `asset_allocation`（含 `category`）表 + `strategy/allocation.py` 改造
10. `cash_plan` 表 + `cash_defense.py` 新增 `evaluate_cash_plan()`
11. `discipline.py`（区分 `investment_plan.status`/`dca_checkin.status`）/ `monthly_review.py`（用 `portfolio_snapshots.stock_cost` 精确还原历史收益率）

**Phase 2.5：长期财富规划 —— 对应功能文档 V1.5，不依赖 Web 也能独立开发验证**
12. `wealth_projection.py`：`project_scenarios()` / `find_milestone_years()` / `principal_vs_growth()` / `bear_market_simulation()`
13. `strategy_config` 补 `wealth.return_*` 三档种子数据；`config.py` 加 `WEALTH_MILESTONES`

**Phase 3：Web**
14. `web/` 骨架 + Token 校验 + 全部接口（含 ack/allocation/cash-plan/premium-history/market-state/wealth-planning）
15. 前端 8 个页面（含资产配置页、状态卡置信度展示、四维投资状态、现金流计划提示、市场整体状态标签、财富规划页）
16. 服务器部署：systemd、WAL、出网验证、访问控制上线
