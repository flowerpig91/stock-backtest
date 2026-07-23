# ETF 定投投资操作系统 — 数据表结构

配套文档：[etf_functional_spec.md](etf_functional_spec.md)（功能说明）、[etf_architecture_design.md](etf_architecture_design.md)（架构设计）。本文档是数据库的最终建表参考（SQLite，WAL 模式），字段用 `--` 行内注释说明含义，按模块分组，是**唯一权威的建表 SQL 来源**——架构设计文档里出现的表结构片段以本文档为准，如有出入以本文档为准。

> **Phase 2 变更摘要**：新增 `investment_budget`，并为 `plan_execution` 增加
> `budget_id`。预算表达用户确认的月度投入边界；建议与实际交易仍由
> `plan_execution` / `trade_logs` 承载，不新增建议历史表。
>
> **实现阶段的增补**：`investment_plan` 补了 `start_date` 列（原因见该表说明）。已存在的库由 `database.migrate()` 自动 `ALTER TABLE ADD COLUMN` 补齐，幂等且不改动任何已有数据；以后再加列，往 `sqlite.py` 的 `_ADDED_COLUMNS` 追加一行即可。

```sql
PRAGMA journal_mode = WAL;
```

---

## 一、资产管理

### `etf_info` —— ETF 基础信息

```sql
CREATE TABLE IF NOT EXISTS etf_info (
    code       TEXT PRIMARY KEY,     -- ETF代码，如 510300
    name       TEXT,                 -- 名称，如 沪深300ETF
    market     TEXT,                 -- 所属市场：A股 / QDII / 美股 / 港股
    type       TEXT,                 -- 类型：宽基 / 成长 / 红利 / 互联网 ...
    index_name TEXT,                 -- 跟踪指数名称
    currency   TEXT,                 -- 计价货币：CNY / USD
    is_qdii    INTEGER DEFAULT 0     -- 1=跨境QDII需监控场内溢价，0=不需要
);
```

### `trade_logs` —— 交易流水（模式A 的真相源，只增不改）

```sql
CREATE TABLE IF NOT EXISTS trade_logs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,  -- 流水ID
    date         TEXT NOT NULL,      -- 交易日期
    code         TEXT NOT NULL,      -- ETF代码
    action       TEXT NOT NULL,      -- 方向：buy / sell
    shares       REAL NOT NULL,      -- 成交份额
    price        REAL NOT NULL,      -- 成交价
    gross_amount REAL NOT NULL,      -- 成交金额 = shares × price，不含手续费
    fee          REAL DEFAULT 0,     -- 手续费
    net_amount   REAL NOT NULL,      -- 实际现金变动的绝对值：买=gross_amount+fee（实际扣款），卖=gross_amount−fee（实际到账）
    note         TEXT DEFAULT ''     -- 备注
);
CREATE INDEX IF NOT EXISTS idx_trade_code_date ON trade_logs(code, date);
```

> **本轮改动**：原来的单一 `amount` 字段（说明里写"含手续费"）拆成 `gross_amount`/`fee`/`net_amount` 三个字段，成交金额、费用、实际现金变动各自独立，收益计算不用再从一个含糊的字段里反推。`net_amount` 就是写入 `account_funds` 那笔现金变动的绝对值。

### `position_sync_logs` —— 持仓同步记录（模式B 的真相源，只增不改）

```sql
CREATE TABLE IF NOT EXISTS position_sync_logs (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,  -- 同步记录ID
    date      TEXT NOT NULL,     -- 同步日期
    code      TEXT NOT NULL,     -- ETF代码
    shares    REAL NOT NULL,     -- 同步时对照券商App得到的实际份额
    avg_cost  REAL NOT NULL,     -- 同步时的实际持仓成本
    source    TEXT DEFAULT 'manual_sync',  -- 同步来源，预留区分人工录入/未来导入
    note      TEXT DEFAULT ''    -- 备注
);
CREATE INDEX IF NOT EXISTS idx_sync_code_date ON position_sync_logs(code, date);
```

### `portfolio` —— 当前持仓（计算缓存，不被直接写入）

```sql
CREATE TABLE IF NOT EXISTS portfolio (
    code        TEXT PRIMARY KEY,  -- ETF代码
    shares      REAL DEFAULT 0,    -- 当前份额，由 recalculate_position() 计算写入
    avg_cost    REAL DEFAULT 0,    -- 当前平均成本，同上
    cost_method TEXT DEFAULT 'weighted',  -- 成本计算方法，当前固定为'weighted'（加权平均），预留 'fifo' 等未来扩展
    updated_at  TEXT               -- 最近一次重算时间
);
```

> **成本算法**：ETF 长期定投场景下，卖出部分仓位时用**加权平均成本法**——卖出不改变剩余份额的平均成本，只结转已实现盈亏（`position_service.py` 现有逻辑已经是这个口径）。`cost_method` 字段现在只有一个取值，写死也能用，但显式记录下来，以后如果要支持 FIFO（先进先出）不用改表结构，只改计算逻辑。
> **已废弃** `target_weight` 列，目标权重迁移到 `asset_allocation` 表。

### `account_funds` —— 现金台账

```sql
CREATE TABLE IF NOT EXISTS account_funds (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,  -- 台账ID
    date        TEXT NOT NULL,      -- 日期
    change_type TEXT NOT NULL,      -- 变动类型：deposit(入金) / withdraw(出金) / buy / sell / dividend
    amount      REAL NOT NULL,      -- 带符号金额：流入为正，流出为负
    balance     REAL NOT NULL,      -- 记账后的现金余额
    source_type TEXT NOT NULL,      -- 来源：trade（由 record_trade() 自动生成）/ deposit / withdraw / manual_adjust
    note        TEXT DEFAULT ''     -- 备注
);
```

> **重复记账风险与规则（本轮修正）**：`trade_logs` 记的是"交易事实"，`account_funds` 记的是"现金流水"，两张表职责不同、都要保留，但**只有一个合法写入路径**——`account_funds` 不允许被绕过 `record_trade()`/`deposit()`/`withdraw()` 手工直接插入。具体规则：
> - `record_trade()`（模式A）：写 `trade_logs` 后，**必须**在同一个事务里自动写一条 `account_funds`（`source_type='trade'`，金额取 `trade_logs.net_amount` 并按买/卖定符号），调用方不能自己再插一条。
> - `deposit()`/`withdraw()`：只写 `account_funds`（`source_type='deposit'/'withdraw'`），不碰 `trade_logs`。
> - `manual_adjust`：预留给未来"手工修正现金余额"的场景（如发现历史记账错误），必须走专门的校准函数，不能是常规路径。
> - Web 层不提供任何直接写 `account_funds` 的接口，只暴露 `/api/trades`、`/api/cash`（走 deposit/withdraw），从入口上杜绝"两个地方都记一次买入"。

### `portfolio_snapshots` —— 每日资产快照

```sql
CREATE TABLE IF NOT EXISTS portfolio_snapshots (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,  -- 快照ID
    date           TEXT NOT NULL,     -- 快照日期
    total_asset    REAL,              -- 总资产 = 股票市值 + 现金
    stock_value    REAL,              -- 股票市值
    stock_cost     REAL,              -- 股票总成本（新增：Σ shares×avg_cost，快照当天的持仓成本）
    cash           REAL,              -- 现金
    position_ratio REAL,              -- 仓位占比 0~1
    profit_loss    REAL,              -- 浮动盈亏（相对成本）
    profit_rate    REAL,              -- 浮动收益率
    max_drawdown   REAL               -- 相对历史资产峰值的回撤 = (今日total_asset − 峰值)/峰值，<=0
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_snapshot_date ON portfolio_snapshots(date);
```

> **新增 `stock_cost`**：没有这个字段时，历史某一天的"股票收益率"只能靠当时的 `portfolio.avg_cost` 反推，但 `portfolio` 是会被不断重算覆盖的当前值，历史快照拿不到"当天"的成本，收益率就没法在多年后精确还原。落快照时把 `Σ shares×avg_cost` 一并存下来，`股票收益率 = (stock_value−stock_cost)/stock_cost` 任何时候都能对着历史快照独立算，不依赖 `portfolio` 的当前状态。

### `cash_plan` —— 现金流计划（单例配置）

```sql
CREATE TABLE IF NOT EXISTS cash_plan (
    id                    INTEGER PRIMARY KEY CHECK (id = 1),  -- 单例，固定为1
    min_cash              REAL,   -- 现金安全垫下限（绝对金额）
    monthly_invest_amount REAL,   -- 每月计划投入金额（参考值，人工维护，不被系统自动覆盖）
    emergency_months      REAL    -- 前瞻窗口：预测未来几个月的现金流是否够用
);
```

---

## 二、目标资产配置

### `asset_allocation` —— 目标配置策略

```sql
CREATE TABLE IF NOT EXISTS asset_allocation (
    code          TEXT PRIMARY KEY,  -- ETF代码
    category      TEXT,              -- 分类层级（新增），如"中国宽基"/"美股科技"，用于饼图按大类聚合
    target_weight REAL NOT NULL,     -- 目标权重 0~1
    max_weight    REAL,              -- 权重上限，NULL 则用 strategy_config 的 allocation.over_band 兜底
    min_weight    REAL               -- 权重下限
);
```

> **新增 `category`**：`target_weight` 是按单个标的配的（如"510300: 30%"），但资产配置页真正想看的往往是大类视角（"中国资产40% / 海外资产50% / 现金10%"）。`category` 给每个标的挂一个大类标签，饼图按 `category` 分组求和 `target_weight`/实际市值即可，不需要另建一张分类映射表——个人自用的标的数量不会超过一二十只，直接在这张表上加一列足够，不用做成规范化的多级分类树。

---

## 三、定投计划

### `investment_plan` —— 定投计划配置

```sql
CREATE TABLE IF NOT EXISTS investment_plan (
    code          TEXT PRIMARY KEY,       -- ETF代码
    frequency     TEXT DEFAULT 'weekly',  -- 定投频率：weekly / monthly
    normal_amount REAL DEFAULT 0,         -- 常规定投金额
    boost_ratio   REAL DEFAULT 1.5,       -- 加码倍数（进入机会/极端回撤区间时使用）
    weekday       TEXT,                   -- 执行星期，如 'mon'，仅 frequency=weekly 时使用
    status        TEXT DEFAULT 'active',  -- 计划状态：active / paused / disabled
    start_date    TEXT                    -- 计划生效起始日，纪律统计的分母从这天起算
);
```

> **`start_date` 是实现阶段发现并补上的**：没有这一列时，"年初至今执行率"会把计划创建之前的周次也算进分母——6月才建的计划，1~5月每周都被记成"漏投"，执行率显示成 10% 这种毫无意义的数字。有了它，分母取 `max(统计区间起点, start_date)`，只统计计划真正生效之后的周次。`set_investment_plan()` 在 `start_date` 传 `None` 时保留原值（首次创建记为当天），避免每次改金额都把起算点悄悄推后。

### `investment_budget` —— 月度投资预算

```sql
CREATE TABLE IF NOT EXISTS investment_budget (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    period         TEXT NOT NULL UNIQUE,       -- YYYY-MM
    planned_amount REAL NOT NULL DEFAULT 0,    -- 用户确认的本月投入预算
    actual_amount  REAL NOT NULL DEFAULT 0,    -- 计划类交易实际投入缓存
    status         TEXT NOT NULL DEFAULT 'active', -- active / closed
    note           TEXT DEFAULT '',
    created_at     TEXT NOT NULL,
    updated_at     TEXT
);
```

`actual_amount` 可由 `trade_logs` 中该月份的 `scheduled_dca` 与
`enhanced_dca` 重算；`manual_buy`、`rebalance` 不进入预算执行。

### `plan_execution` —— 计划执行与建议快照

`budget_id` 指向生成本次建议时使用的月度预算。预算修改只影响尚未生成的建议，
已经存在 `advice_generated_at` 的实例不会被覆盖。预算按月统计实际投入时允许兼容
Phase 2 上线前、尚无 `budget_id` 的历史计划交易。

> **`status` 是用户手动控制的计划开关，不是系统自动写入的交易状态**——例如用户自己决定"这只标的先停一停，不删除配置，以后想恢复还能直接改回 active"（`paused`），或者"彻底不再定投这只了"（`disabled`）。这和"今日计划"里"因溢价过高建议本次暂停"是两回事：后者是**每日临时的建议文案**，由 `daily_report.py` 当天计算，不落这个字段，也不影响 `status`；`status` 只反映用户自己长期的计划安排。`disabled` 的标的不进入"今日计划"展示，也不计入投资纪律统计的分母。

### `dca_checkin` —— 定投打卡（模式B 用户弥补纪律统计精度）

```sql
CREATE TABLE IF NOT EXISTS dca_checkin (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,  -- 打卡ID
    date    TEXT NOT NULL,    -- 打卡日期
    code    TEXT NOT NULL,    -- ETF代码
    status  TEXT NOT NULL DEFAULT 'UNKNOWN',  -- DONE=已完成 / SKIP=按建议主动跳过 / UNKNOWN=未标记
    note    TEXT DEFAULT ''   -- 备注
);
CREATE INDEX IF NOT EXISTS idx_checkin_code_date ON dca_checkin(code, date);
```

---

## 四、市场监控

### `etf_price_history` —— 历史价格 / 回撤记录

```sql
CREATE TABLE IF NOT EXISTS etf_price_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,  -- 记录ID
    ts            TEXT NOT NULL,   -- 写入时间戳
    date          TEXT NOT NULL,   -- 交易日期
    code          TEXT NOT NULL,   -- ETF代码
    price         REAL,            -- 场内价格
    pct_from_high REAL              -- 距52周高点百分比
    -- 注：iopv/premium 已迁移到 premium_history，本表不再写入这两列
);
CREATE INDEX IF NOT EXISTS idx_price_code_date ON etf_price_history(code, date);
```

### `range_metrics` —— 多周期窗口指标（60d/120d/250d/52w 统一存储，本轮确认不改）

```sql
CREATE TABLE IF NOT EXISTS range_metrics (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,  -- 记录ID
    date           TEXT NOT NULL,   -- 日期
    code           TEXT NOT NULL,   -- ETF代码
    range_type     TEXT NOT NULL,   -- 窗口类型：60d / 120d / 250d / 52w
    high           REAL,            -- 窗口内最高价
    high_date      TEXT,            -- 最高价出现日期
    low            REAL,            -- 窗口内最低价
    low_date       TEXT,            -- 最低价出现日期
    current        REAL,            -- 当前价
    pct_from_high  REAL,            -- 距高点百分比
    pct_above_low  REAL,            -- 距低点百分比
    position_pct   REAL             -- 区间位置 0~100（当前价在[低,高]中的位置）
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_range_metrics_date_code_type
    ON range_metrics(date, code, range_type);
```

> 用 `range_type` 区分周期而不是每个周期开一批列（`60d_high`/`120d_high`...），以后加 `3y`/`5y` 直接插新行，不用改表结构——这个设计本轮评审确认保留，不做改动。

### `premium_history` —— QDII 场内溢价历史

```sql
CREATE TABLE IF NOT EXISTS premium_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,  -- 记录ID
    date          TEXT NOT NULL,    -- 日期
    code          TEXT NOT NULL,    -- ETF代码（仅QDII标的）
    market_price  REAL,             -- 场内交易价格
    iopv          REAL,             -- 基金份额参考净值
    premium_pct   REAL,             -- 溢价率% = (场内价−IOPV)/IOPV
    level         TEXT,             -- 溢价等级：green / yellow / red / strong
    source        TEXT              -- 数据来源：akshare / 天天基金 / 东方财富 等，用于追溯异常是否为数据源口径差异
);
CREATE INDEX IF NOT EXISTS idx_premium_code_date ON premium_history(code, date);
```

> "近一年平均溢价"不额外存字段，查询时用 `AVG(premium_pct) WHERE date >= 一年前` 现算。

### `overnight_reference` —— 隔夜外盘参考（23:30 那一轮专用）

```sql
CREATE TABLE IF NOT EXISTS overnight_reference (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,  -- 记录ID
    date       TEXT NOT NULL,    -- 日期（对应次日早盘参考的那一天）
    benchmark  TEXT NOT NULL,    -- 基准代码：QQQ / SPY 等美股指数ETF
    change_pct REAL              -- 隔夜涨跌幅%
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_overnight_date_benchmark
    ON overnight_reference(date, benchmark);
```

### `watchlist` —— 关注列表（从代码常量迁移到DB）

```sql
CREATE TABLE IF NOT EXISTS watchlist (
    code   TEXT PRIMARY KEY,  -- ETF代码
    name   TEXT,              -- 名称
    region TEXT,              -- 区域：cn / us
    qdii   INTEGER DEFAULT 0  -- 1=QDII跨境标的
);
```

### `daily_position_report` —— 每日结论（一天一行，Web首屏/日报直接读这张表）

```sql
CREATE TABLE IF NOT EXISTS daily_position_report (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,  -- 记录ID
    date                TEXT NOT NULL,     -- 日期
    code                TEXT NOT NULL,     -- ETF代码
    name                TEXT,              -- ETF名称（冗余存储，便于查询展示）
    current_price       REAL,              -- 当日价格，取价失败则为NULL
    price_status        TEXT NOT NULL,     -- 价格状态：ok=正常 / missing=当日取价失败
    range_position_pct  REAL,              -- 52周区间位置0~100，首屏速览用
    position_zone       TEXT,              -- 价格位置分类：high / normal / low / extreme
    attention_level     TEXT,              -- 关注度：low / normal / high（针对**标的**，纯描述，不含操作方向）
    valuation_status     TEXT,             -- 估值状态：cheap / normal / expensive / unavailable
    valuation_source     TEXT,             -- 估值来源：PE_HISTORY / PB_HISTORY / UNAVAILABLE
    valuation_note        TEXT,            -- 估值不可用时的原因说明
    rule_name           TEXT,              -- 触发本结论的规则名
    signal_reason       TEXT,              -- 人类可读的原因说明
    strategy_version    TEXT               -- 生成本条记录时生效的策略版本号
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_daily_report_date_code
    ON daily_position_report(date, code);
```

> **没有加 `market_state` 列**：本轮评审提出想要一个"市场整体环境"标记（如 2028 年系统性下跌时全局 `panic`），和 `attention_level`（针对单个标的）是不同维度——`attention_level` 是"这只标的现在值不值得多看"，`market_state` 是"今天整个市场是什么氛围"。如果把它塞进这张按 `(date, code)` 为主键的表里，同一天所有标的都要写一份相同的值，一旦某次扫描漏更新某个 code，就会出现同一天不同标的 `market_state` 不一致的脏数据。所以拆成独立的 `market_state_daily` 表（见下），按天一行，不按标的重复，语义更干净。

### `market_state_daily` —— 市场整体状态（新增，一天一行，不按标的）

```sql
CREATE TABLE IF NOT EXISTS market_state_daily (
    date         TEXT PRIMARY KEY,  -- 日期
    market_state TEXT NOT NULL,     -- 市场整体状态：normal / cheap / expensive / panic
    note         TEXT DEFAULT ''    -- 判定依据说明
);
```

> **V1 计算方式（简单规则，不做机器学习）**：统计当天 `daily_position_report` 里所有关注标的的 `position_zone`/`valuation_status` 分布——多数标的（如 ≥60%）落在 `extreme` 且估值 `cheap` → `panic`（系统性下跌，往往也是长期定投最该坚持的时候）；多数落在 `high` 且估值 `expensive` → `expensive`；其余 → `normal`。这是一个粗粒度的环境标签，用于仪表盘展示"今天大盘氛围"，不用于任何自动决策。

---

## 五、风险与策略配置

### `strategy_config` —— 策略参数（键值对，改参数不改代码）

```sql
CREATE TABLE IF NOT EXISTS strategy_config (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,  -- 记录ID
    strategy_name TEXT NOT NULL,   -- 策略名：premium / drawdown / cash / discipline / allocation / wealth
    param_name    TEXT NOT NULL,   -- 参数名
    param_value   REAL NOT NULL,   -- 参数值
    UNIQUE(strategy_name, param_name)
);
```

**本轮新增种子数据**（`strategy_name='wealth'`，长期财富规划的三档收益率假设，不新建表）：

```sql
INSERT OR IGNORE INTO strategy_config(strategy_name, param_name, param_value) VALUES
    ('wealth', 'return_conservative', 0.05),
    ('wealth', 'return_normal',       0.07),
    ('wealth', 'return_optimistic',   0.10);
```

### `signal_history` —— 信号历史（含确认状态、策略版本、触发数值）

```sql
CREATE TABLE IF NOT EXISTS signal_history (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,  -- 记录ID
    ts               TEXT NOT NULL,     -- 触发时间戳
    code             TEXT NOT NULL,     -- ETF代码
    signal_type      TEXT NOT NULL,     -- 信号类型：premium / drawdown / discipline / cash / allocation
    level            TEXT,              -- 信号等级
    signal_value     REAL,              -- 触发时的具体数值（新增），如溢价率4.8、回撤幅度-25.6，供复盘统计触发次数与分布
    reason           TEXT,              -- 人类可读的原因说明
    viewed_at        TEXT,              -- 网页标记"已查看"的时间，NULL=未查看
    handled_at       TEXT,              -- 标记"已处理"的时间，NULL=未处理
    strategy_version TEXT               -- 触发时生效的策略版本号
);
CREATE INDEX IF NOT EXISTS idx_signal_code_ts ON signal_history(code, ts);
```

### `notification_log` —— 通知降噪

```sql
CREATE TABLE IF NOT EXISTS notification_log (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,  -- 记录ID
    code           TEXT NOT NULL,    -- ETF代码
    signal_type    TEXT NOT NULL,    -- 信号类型，与 signal_history 对齐
    last_send_time TEXT NOT NULL     -- 最近一次实际推送的时间，用于24小时降噪判断
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_notif_log_code_type
    ON notification_log(code, signal_type);
```

---

## 六、系统配置

### `system_config` —— 非敏感系统设置（新增）

```sql
CREATE TABLE IF NOT EXISTS system_config (
    key   TEXT PRIMARY KEY,  -- 配置键，如 telegram_chat_id / timezone / currency / nickname
    value TEXT               -- 配置值
);
```

> **和环境变量的边界**：`TELEGRAM_BOT_TOKEN`、Web 访问用的 `X-Access-Token` 这类**真正的密钥**继续走服务器环境变量，不进数据库、不进代码仓库（[部署架构](etf_architecture_design.md)里已有这条规则）。`system_config` 存的是**非敏感的应用设置**——`telegram_chat_id`（知道了也不能拿去做坏事，本质是个收件地址而不是密钥）、`timezone`、默认 `currency`、用户昵称——这些之前散落在 `monitor/config.py` 的常量或环境变量里，迁移进这张表之后可以通过设置页直接改，不用碰代码重启进程。

---

## 七、不建表的模块（即时计算，不落额外的持久化状态）

| 模块 | 数据来源 | 原因 |
|---|---|---|
| 投资纪律统计（`discipline.py`） | `investment_plan`（排除 `status='disabled'`） + `trade_logs` + `dca_checkin` | 单人数据量小，全表扫描是毫秒级，预聚合表反而有"和明细对不上账"的风险 |
| 月度投资总结（`monthly_review.py`） | `account_funds` + `portfolio_snapshots`（含 `stock_cost`） + `trade_logs` | 同上 |
| QDII 溢价异常程度（`premium_anomaly()`） | `premium_history` | `AVG(premium_pct)` 现算，不预存滚动均值 |
| 投资状态四维星级 | `signal_history` + `discipline` + `asset_allocation` + `cash_plan` | 纯展示层聚合，不落库 |
| **长期财富规划**（`wealth_projection.py`，本轮新增） | `portfolio_snapshots`（当前资产） + `investment_plan`（月度投入） + `strategy_config`（`wealth.return_*` 收益率假设） | 预测结果（未来资产/里程碑年份/本金vs复利）不是"发生过的事实"，不能入库；里程碑目标金额是代码常量 `WEALTH_MILESTONES`，不需要建表配置 |

---

## 八、表关系速览

```
trade_logs（gross/fee/net） ──┐
                              ▼
        record_trade() ──→ account_funds(source_type='trade')  ← 唯一自动写入路径，禁止手工绕过
                              │
                              ▼
                      recalculate_position() ──→ portfolio（计算缓存，cost_method=weighted）
                              ▲
        position_sync_logs ───┘

investment_plan(status过滤) + dca_checkin ──→ discipline.py（即时计算）──→ 投资状态"执行纪律"星级

asset_allocation(含category) + portfolio(市值) ──→ allocation.py ──→ signal_history（signal_value=偏离幅度）

etf_price_history + range_metrics + premium_history + valuation(PE/PB)
        └──→ daily_report.py ──→ daily_position_report（每日结论，含attention_level）──→ 今日状态卡
        └──→ market_state_daily（独立的市场整体环境标签，一天一行）

signal_history(含signal_value) ──→ notification_log（降噪判断）──→ Telegram

portfolio_snapshots(含stock_cost) ──→ monthly_review.py（月度总结，可精确还原历史收益率）

portfolio_snapshots(当前资产) + investment_plan(月度投入) + strategy_config(wealth.return_*)
        └──→ wealth_projection.py（复利预测/里程碑/本金vs复利/熊市模拟，纯计算不落库）──→ 财富规划页

system_config（非敏感设置）+ 环境变量（真正密钥）──→ 应用启动配置
```
