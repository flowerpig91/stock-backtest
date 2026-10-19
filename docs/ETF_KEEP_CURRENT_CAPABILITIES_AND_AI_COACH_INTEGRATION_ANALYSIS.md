# ETF Keep 当前项目能力与 AI Coach 接入分析

> 分析范围：`stock-backtest` 后端项目与同仓库的 `etfKeepIos` iOS 项目。其他目录不属于本分析范围。
>
> 当前阶段仅做项目分析，不涉及 AI 接口实现、数据库变更、迁移文件、自动交易或复杂 Agent 架构。

## 结论摘要

ETF Keep 已经具备 AI 投资教练 MVP 所需的大部分确定性事实和规则计算能力，包括用户资金、投资计划、目标配置、持仓、市场位置、ETF 溢价、计划执行、真实交易和月度复盘。

当前最主要的缺口不是投资数据表或新的投资算法，而是：

1. 一个面向 AI 的只读投资上下文聚合层；
2. 一个受约束的对话接口和 LLM 调用封装；
3. 数据时间、质量、币种和计算口径说明；
4. 明确的“不预测、不荐股、不代替决策”产品边界；
5. 敏感信息过滤、超时、错误处理和模型调用观测。

AI Coach 应解释后端已经计算好的结果，不应自行计算金额、仓位、市场位置或溢价，也不应在 MVP 阶段拥有任何交易能力。

---

## 1. 当前项目架构

### 1.1 项目范围

当前有效项目只有：

- `stock-backtest`：ETF Keep 后端、Vue Web、投资业务、行情、数据库和后台任务。
- `etfKeepIos`：ETF Keep iOS App，通过统一 API 使用后端能力。

后端应用入口是 `stock-backtest/web/main.py`，API 统一使用 `/api/v1` 前缀。

### 1.2 后端技术栈

后端主要采用：

- Python 3.10+
- FastAPI
- SQLAlchemy 2
- MySQL 8 / PyMySQL
- Pydantic
- APScheduler
- Redis（可选缓存与基础设施能力）
- AkShare、BaoStock、yfinance 等行情来源
- Uvicorn

数据库当前只支持 MySQL。应用启动时通过 SQLAlchemy 创建缺失表，并写入策略参数、溢价阈值和通知模板等种子数据。

### 1.3 Web、iOS 与 API 的关系

```text
Vue Web ───────┐
               ├── Bearer JWT ──> FastAPI /api/v1 ──> Service / Rules ──> Repository ──> MySQL
iOS App ───────┘                                      │
                                                      ├── 市场数据同步
                                                      ├── APScheduler 扫描
                                                      └── Redis / 通知
```

Web 使用 Vue 3、TypeScript、Vite、Element Plus、ECharts 和 Axios。生产构建结果由 FastAPI 同进程托管。

iOS 使用 SwiftUI、Alamofire 和 KeychainAccess。iOS 与 Web 复用同一组 API，Access Token 和 Refresh Token 保存于 Keychain。

### 1.4 后端模块划分

后端目前是 SQLAlchemy ORM 和历史兼容查询并存的渐进式架构：

| 目录/文件 | 职责 |
|---|---|
| `web/routers/` | API 路由、请求校验、认证依赖、HTTP 错误映射 |
| `monitor/services/` | 面向 API 和页面的应用服务、数据聚合 |
| `monitor/strategy/` | 投资规则、金额和状态的纯计算 |
| `monitor/portfolio/` | 交易、持仓重放、资产计算 |
| `monitor/market_data/` | 行情领域、同步、查询、派生指标和质量控制 |
| `monitor/database/` | SQLAlchemy Model、Repository 和兼容 SQL 查询 |
| `monitor/snapshot_service.py` | 市场机会、用户决策与首页快照 |
| `monitor/scan.py` | 市场扫描与报告落库 |
| `monitor/scheduler.py` | 后台定时任务 |
| `monitor/monthly_review.py` | 月度复盘实时聚合 |

核心财务事实逐步迁移到 SQLAlchemy ORM；计划、策略配置、区间指标等仍有部分通过 `mysql_queries.py` 的兼容查询访问。AI Coach MVP 不需要先统一数据库访问方式，应优先复用现有 service 输出。

### 1.5 用户体系与数据隔离

用户认证采用邮箱验证码、JWT Access Token、Refresh Token 和服务端 session：

1. 请求解析 Bearer Token；
2. 从 JWT 读取用户 ID 和 session ID；
3. 检查用户与 session 是否有效；
4. 将 `user.id` 绑定到请求级 `ContextVar`；
5. 请求完成后清理用户上下文。

用户私有查询普遍显式使用 `WHERE user_id=?`。当调用方未显式传入用户 ID 时，Repository 会从请求作用域读取；如果两者都不存在则直接报错。这形成了路由认证和 Repository 用户作用域两层保护。

按用户隔离的主要数据包括：

- 资金与现金规划；
- 投资计划与执行实例；
- 交易、持仓和资产快照；
- 目标组合配置；
- 用户关注列表；
- 用户决策和 Dashboard 快照；
- 通知、设备和 session。

ETF 目录、行情、净值、区间指标、公共机会快照和全局策略参数属于公共数据，不按用户隔离。

---

## 2. 当前投资业务流程

### 2.1 完整链路

```text
设置资金能力
→ 搜索并关注 ETF
→ 创建目标组合
→ 创建定投计划
→ 按计划日历生成执行实例
→ 结合市场、仓位、现金和溢价生成建议
→ 用户手工记录真实交易
→ 自动更新现金与持仓
→ 更新计划完成状态
→ 生成资产快照与月度复盘
```

### 2.2 设置资金能力

用户可以配置：

- 最低保留现金 `min_cash`；
- 应急覆盖月份 `emergency_months`；
- 用户确认的月度持续投资能力 `monthly_invest_capacity`；
- 投资能力来源 `investment_capacity_source`。

对应接口：

- `GET /api/v1/cash-plan`
- `PUT /api/v1/cash-plan`

用户还可以按月份设置向投资账户补充的外部资金：

- `GET /api/v1/investment-budget`
- `PUT /api/v1/investment-budget`
- `GET /api/v1/investment-budgets`

需要区分三个概念：

1. `monthly_invest_capacity`：用户自报的长期持续投资能力；
2. `investment_budget.planned_amount`：当月计划向投资账户注入的外部资金；
3. active `investment_plan` 按真实日历计算出的 ETF 投入需求。

当前建议和现金覆盖计算主要以第 3 项为权威需求。月度入金计划不是 ETF 买入上限，也不会直接缩放定投建议。

### 2.3 ETF 关注

用户可以搜索公共 ETF 目录并建立关注关系：

- `GET /api/v1/etfs/search`
- `GET /api/v1/etfs/{code}`
- `POST /api/v1/user-watchlist/{instrument_id}`
- `DELETE /api/v1/user-watchlist/{instrument_id}`

关注、计划和持仓是相互独立的概念。移除关注不会删除计划、交易和持仓；创建计划会自动确保该 ETF 已关注。

### 2.4 创建目标组合

每个用户可拥有一个默认长期组合，由以下表保存：

- `user_portfolios`
- `portfolio_allocations`

配置支持：

- ETF 目标权重；
- 现金目标权重；
- 最低权重；
- 最高权重。

对应接口：

- `GET /api/v1/portfolio`
- `PUT /api/v1/portfolio/allocations`
- `GET /api/v1/portfolio/analysis`

持久化目标权重表示该资产占总资产的比例。为兼容旧投资规则，服务层还会将 ETF 权重换算成权益内部权重。

### 2.5 创建投资计划

用户为具体 ETF 创建：

- weekly 或 monthly 计划；
- 单次基础金额；
- 执行星期或月度执行日；
- 开始日期；
- 增强倍率；
- active、paused、ended 状态。

对应接口：

- `POST /api/v1/plans`
- `PUT /api/v1/plans/id/{plan_id}`
- `PATCH /api/v1/plans/id/{plan_id}/status`
- `DELETE /api/v1/plans/id/{plan_id}`

结束计划只改变计划生命周期，不删除历史执行、交易或持仓。

### 2.6 生成执行实例

`plan_execution_service` 根据 active 计划的真实日历生成 `plan_execution`：

- weekly：执行窗口为计划日及之后 6 个自然日；
- monthly：执行窗口截止到计划日所在月的最后一天；
- `(plan_id, scheduled_date)` 唯一，支持幂等生成；
- 金额大于 0 的 active 计划才会生成实例；
- 用户第一次有效计划买入前，实例为 `not_started`；
- 首次有效计划买入后进入 active 生命周期。

因此 `plan_execution` 表示一个计划周期，不表示一笔交易。

### 2.7 生成每周/每月投资建议

当前建议主要由 Dashboard 服务聚合：

1. 读取计划、目标配置、当前持仓和现金；
2. 获取 52 周回撤和市场位置；
3. 对 QDII 获取最新溢价和历史分位；
4. 计算当前配置结构和最终目标金额完成度；
5. 判断今天是否为计划执行日；
6. 调用纯规则引擎计算规则建议；
7. 对同一批计划按账户可投资现金统一分配；
8. 首次生成时把建议快照固化到 `plan_execution`。

建议结果包含基础金额、规则金额、现金分配金额、最终建议金额、action、reason codes、解释和资金快照。

### 2.8 实际执行

当前不连接券商，不自动交易。用户手工记录交易后，系统在同一业务流程中：

1. 写入 `trade_logs`；
2. 写入对应的 `account_funds`；
3. 重算持仓；
4. 如果交易关联计划实例，则刷新 `actual_amount` 和执行状态。

执行类型包括：

- `scheduled_dca`
- `enhanced_dca`
- `manual_buy`
- `rebalance`
- `sell`
- `unclassified`

一个计划执行实例可以关联多笔交易。实际计划买入金额达到目标金额的 90% 即视为 `completed`；执行窗口结束仍不足则为 `missed`。

### 2.9 持仓变化

持仓采用事实和投影分离：

```text
trade_logs ───────────┐
                      ├── recalculate_position() ──> position
position_adjustment ──┘
```

- `trade_logs`：真实交易事实；
- `position_adjustment`：快速同步形成的持仓校准事实；
- `position`：可由上述事实重建的当前持仓投影；
- 成本算法为加权平均；
- 买入会检查现金是否充足；
- 卖出会检查份额是否超过当前持仓。

### 2.10 月度复盘

`GET /api/v1/monthly-review` 实时聚合：

- 本月 ETF 投入；
- 月初和月末资产；
- 资产变化；
- 按 ETF 汇总的买卖；
- 收益贡献归因；
- 最佳和最差贡献；
- 定投纪律；
- 现金流；
- 资金能力；
- 月度入金计划完成情况；
- 建议金额与实际执行偏差。

项目中不存在 `monthly_review` 表。月度复盘由现有事实表按请求实时计算，无需为了 AI Coach MVP 新建月度复盘表。

### 2.11 当前尚未完整闭环的部分

- `waited`、`skipped` 已建模，但当前市场规则不会自动把实例结算为这两个状态。
- `monthly_invest_capacity` 目前不是建议金额的直接硬上限。
- 计划级 `boost_ratio` 会存入 `boost_rule`，但 Dashboard 主建议链路主要使用全局 `investment_rule` 倍率；计划级倍率尚未完整贯穿最终建议。
- 月度复盘是动态重算结果，不是不可变的历史报告版本。
- 市场数据缺失时可能回退到成本价或返回数据不足，未来 AI 回复必须明确说明。
- 当前没有自动交易、个股推荐或涨跌预测。

---

## 3. 当前核心数据表

### 3.1 用户、资金、计划、执行与持仓

| 表 | 作用与关键字段 | 主要关系 | 用户隔离 |
|---|---|---|---|
| `users` | 用户主体：`email`、`display_name`、`role`、`status`、隐私同意 | 被私有事实引用 | 主表 |
| `account_funds` | 现金流水：`date`、`change_type`、`amount`、`balance`、`source_type`、`note` | 交易和出入金产生流水 | 是，`user_id` |
| `cash_plan` | 现金规划：`min_cash`、`emergency_months`、`monthly_invest_capacity`、能力来源 | 每用户一行 | 是，`user_id` 唯一 |
| `investment_budget` | 月度账户入金计划：`period`、计划额、实际额、状态 | 实际额从现金流水重算 | 是，`user_id + period` |
| `investment_plan` | 长期定投计划：标的、金额、频率、执行规则、增强规则、状态 | 一对多 `plan_execution` | 是，`user_id + instrument_id` |
| `plan_execution` | 计划周期和建议快照：计划/规则/最终/实际金额、状态、资金快照、原因 | 关联计划及多笔交易 | 是，`user_id` |
| `trade_logs` | 真实交易：份额、价格、成交额、手续费、净额、分类和来源 | 可关联计划执行；参与持仓重放 | 是，`user_id` |
| `position_adjustment` | 不可变持仓校准事实：日期、份额、均价、来源 | 作为持仓重放基线 | 是，`user_id` |
| `position` | 当前持仓投影：份额、均价、来源、截至时间 | 由交易和校准事实重建 | 是，`user_id + instrument_id` |
| `portfolio_snapshots` | 每日资产快照：总资产、权益、成本、现金、仓位、盈亏、回撤 | 资产趋势和月度复盘 | 是，`user_id + date` |

#### `account_funds` 语义

- `amount` 为带符号现金变动；
- `balance` 是按录入顺序形成的余额缓存；
- 历史复盘考虑补录问题，会按 `amount` 重新累计；
- 买入为负现金流，卖出为正现金流；
- 月度实际入金只统计外部入金，不统计卖出回款。

#### `investment_plan` 语义

- `amount` 是单次基础定投金额，不是月度总额；
- `execute_rule` 是 JSON，含 frequency、weekday、start_date；
- `boost_rule` 是 JSON，含是否启用和最大倍率；
- `code` 是兼容展示字段，正式关系逐步使用 `instrument_id`。

#### `plan_execution` 语义

- `planned_amount`：基础计划金额；
- `rule_suggested_amount`：市场、仓位和溢价规则计算后的需求；
- `funding_budget_amount`：账户现金池分配给该实例的资金；
- `suggested_amount`：最终展示给用户的建议金额；
- `actual_amount`：关联计划类买入交易的实际金额；
- `available_cash_snapshot`、`min_cash_snapshot`、`coverage_month_snapshot`：建议生成时的资金快照；
- `advice_reason`、`advice_generated_at`：解释和首次固化时间。

### 3.2 ETF、行情、市场位置与溢价

| 表 | 作用与关键字段 | 用户隔离 |
|---|---|---|
| `instrument` | 跨市场不可变标的主数据 | 否，公共 |
| `instrument_provider_symbol` | 内部标的与外部供应商代码映射 | 否 |
| `etf_catalog` | ETF 目录：代码、名称、指数、市场、区域、币种、QDII 标志 | 否 |
| `benchmark_catalog` | ETF 跟踪指数/基准目录 | 否 |
| `market_daily_bar` | 标准化 OHLCV、复权口径、来源、质量状态和批次 | 否 |
| `fund_nav_fact` | 基金单位净值事实 | 否 |
| `market_valuation_fact` | 公共标的估值事实 | 否 |
| `range_metrics` | 多周期高低点、当前价、距高点跌幅和区间位置 | 否 |
| `premium_history` | 场内价、IOPV、单位净值、溢价及历史统计 | 否 |
| `qdii_premium_thresholds` | 每只 QDII 的溢价风险阈值 | 否 |
| `overnight_reference` | 隔夜外盘参考 | 否 |
| `daily_position_report` | 每日 ETF 位置、估值、信号和规则结果 | 否 |
| `market_state_daily` | 每日整体市场状态 | 否 |
| `signal_history` | 资产级市场信号历史 | 否 |
| `etf_opportunity_snapshot` | ETF 公共市场机会判断快照 | 否 |
| `user_decision_snapshot` | 公共机会结合用户情况后的动作判断 | 是，`user_id` |
| `dashboard_snapshot` | 用户首页聚合快照，内容为 JSON | 是，`user_id` |

### 3.3 用户配置与目标仓位

| 表 | 作用与关键字段 | 用户隔离 |
|---|---|---|
| `user_watchlist` | 用户关注 ETF 的关系，不承担计划和持仓语义 | 是 |
| `user_portfolios` | 用户长期目标组合 | 是 |
| `portfolio_allocations` | ETF/现金目标权重和上下限 | 通过 `portfolio_id` |
| `strategy_config` | 平台级回撤、溢价、配置、纪律和财富参数 | 否，平台级 |
| `system_config` | 非敏感系统配置 | 否，管理员级 |

### 3.4 `monthly_review`

当前不存在 `monthly_review` 表或对应 ORM Model。

月度复盘由以下事实实时组合：

- `trade_logs`
- `account_funds`
- `portfolio_snapshots`
- `plan_execution`
- `investment_budget`
- `cash_plan`
- 市场价格历史

因此 AI Coach 可以直接读取 `build_monthly_review()` 的结构化结果。需要注意：补录交易、回补行情或修复计算规则后，历史月份的复盘结果可能随之变化。

---

## 4. 当前投资建议如何计算

### 4.1 基础定投金额

基础金额来自 `investment_plan.amount`：

- weekly：每周单次金额；
- monthly：每月单次金额。

计划概览中的月度估算为：

```text
weekly 总金额 × 52 / 12 + monthly 总金额
```

### 4.2 每月计划投入资金

本月 ETF 基础投入需求由 active `investment_plan` 按真实执行日历累计。它不是简单读取一个月度总额字段。

`investment_budget.planned_amount` 表示账户外部入金计划，不是 ETF 建议上限。`cash_plan.monthly_invest_capacity` 表示用户确认的持续投资能力，目前也不是最终建议金额的硬约束。

### 4.3 可投资现金

核心计算：

```text
current_cash = 截至指定日期的 account_funds.amount 累计
available_cash = max(0, current_cash - min_cash)
static_coverage_months = available_cash / active_plan_monthly_demand
```

系统还会模拟计入计划入金后的现金覆盖，但明确声明不预测工资、不连接银行、不包含市场收益。

### 4.4 ETF 目标比例与当前持仓比例

当前比例：

```text
current_total_ratio = ETF 市值 / 总资产
current_equity_ratio = ETF 市值 / 全部 ETF 市值
```

最终目标金额：

```text
目标权益总金额 = 总资产 × (1 - 现金目标权重)
单 ETF 目标金额 = 目标权益总金额 × ETF 权益内部目标权重
完成率 = 当前 ETF 市值 / 单 ETF 目标金额
```

系统同时判断：

- 当前权益内部结构是否低配、均衡或高配；
- 最终目标金额是否明显不足、接近、达到或超过；
- 在整体权益仍处于建仓阶段时，避免把结构偏高简单等同于必须卖出。

### 4.5 市场位置和历史高低点

`range_metrics` 保存 60d、120d、250d 和 52w 等周期：

- high / high_date
- low / low_date
- current
- pct_from_high
- pct_above_low
- position_pct

回撤口径：

```text
pct_from_high = (当前价 - 52周最高价) / 52周最高价
```

默认市场分区：

- 0 至 -10%：normal；
- -10% 至 -15%：watch；
- -15% 至 -25%：opportunity；
- 小于 -25%：extreme。

### 4.6 ETF 溢价

基础公式：

```text
premium_pct = (场内价格 - IOPV) / IOPV × 100%
```

综合判断还会考虑：

- 当前绝对溢价；
- 单 ETF 自定义阈值；
- 最近 180 日历史分位；
- 历史样本量；
- 数据是否合法；
- 历史高位时是否允许保留基础定投。

可能结果包括：

- `discount`
- `normal`
- `elevated`
- `historical_high`
- `extreme`
- `premium_data_invalid`

### 4.7 加仓、暂停和降低优先级规则

核心规则 `generate_advice()` 是纯计算函数，不访问数据库，也不预测行情。

主要输入：

- 基础定投金额；
- 52 周回撤区域；
- ETF 当前市值；
- 总权益市值和总资产；
- 目标配置上下限；
- 最终目标金额和完成率；
- 可投资现金；
- QDII 溢价；
- 是否为执行日；
- 平台策略参数。

默认市场倍率：

| 市场区域 | 倍率 |
|---|---:|
| high / normal | 1.0 |
| watch | 1.3 |
| opportunity | 1.7 |
| extreme | 2.0 |

仓位或目标进度会进一步调整倍率。最终倍率大致为：

```text
min(全局最大倍率, 市场倍率 × 仓位倍率)
```

规则优先级为：

```text
数据完整性
→ QDII 溢价
→ 仓位/最终目标上限
→ 现金
→ 是否执行日
→ 市场倍率
```

可能 action 包括：

- `increase_dca`
- `keep_base_dca`
- `reduce_dca`
- `pause_purchase`
- `wait_for_premium`
- `pause_extra_purchase`
- `reduce_priority`
- `rebalance_needed`
- `target_reached`
- `no_action`

### 4.8 账户级现金分配

多只 ETF 同日有计划时，系统使用同一个账户现金池：

1. 先按基础需求比例保障基础计划；
2. 剩余现金再按增强需求比例分配；
3. 建议总额不会超过可投资现金；
4. 已固化的同日建议会占用保留预算；
5. 建议首次固化后不会因刷新覆盖；
6. 已关联交易的执行实例不会重写建议。

### 4.9 `plan_execution` 生成与结算

初始生成：

- `planned_amount = investment_plan.amount`
- `suggested_amount = planned_amount`
- `action = base`
- `status = pending` 或 `not_started`
- 设置 `window_end`

Dashboard 首次计算当天建议后固化：

- `rule_suggested_amount`
- `funding_budget_amount`
- `suggested_amount`
- `action`
- `advice_reason`
- 现金能力快照
- `advice_generated_at`

交易关联后：

- 汇总计划类买入净额为 `actual_amount`；
- 达到完成目标 90% 为 `completed`；
- 窗口结束仍不足为 `missed`。

---

## 5. 当前可直接提供给 AI 的数据

未来可以通过现有 service 组合出一个只读结构，不需要新增投资表：

```text
UserInvestmentContext
├── user
├── funds
├── portfolio
├── investment_plan
├── market_state
├── current_advice
├── weekly_plan
├── execution_history
├── trade_history
└── monthly_review
```

### 5.1 `user`

现有数据：

- user ID；
- display name；
- role；
- account status；
- created time。

不应发送给 LLM：

- Access Token / Refresh Token；
- session 数据；
- 验证码；
- device token；
- 非必要的完整邮箱地址。

### 5.2 `funds`

现有数据：

- 当前现金；
- 最低安全现金；
- 可投资现金；
- 静态覆盖月份；
- 计入计划入金后的覆盖月份；
- 计划月度需求；
- 月度计划入金和实际入金；
- 历史实际投资趋势；
- 现金压力状态。

主要复用：

- `funding_capacity.build_funding_status()`
- `GET /cash-plan`
- `GET /investment-budget`
- `GET /cash`
- `GET /cash-flows`

### 5.3 `portfolio`

现有数据：

- 持仓份额、均价、价格和市值；
- 浮动盈亏；
- 总资产和现金/权益比例；
- 目标组合；
- ETF 目标比例和上下限；
- 当前偏差；
- 最终目标金额和完成率；
- 配置优先级。

主要复用：

- `asset_service.list_positions()`
- `allocation_service.get_allocation()`
- `architecture_service.portfolio_detail()`

### 5.4 `investment_plan`

现有数据：

- 计划 ID 和 ETF；
- frequency；
- 单次基础金额；
- weekday / start_date；
- boost ratio；
- status；
- 下次执行日；
- 首次实际执行日；
- 周/月基础投入汇总。

主要复用：

- `plan_service.list_plans()`
- `plan_service.get_plan_overview()`

### 5.5 `market_state`

现有数据：

- 整体市场状态；
- ETF 当前价；
- 52 周高低点；
- 距高点回撤；
- 区间位置；
- QDII 溢价；
- 溢价绝对状态和历史分位；
- 数据日期和数据状态；
- 公共机会快照。

需要组合：

- `range_metrics`
- `daily_position_report`
- `market_state_daily`
- `premium_history`
- `etf_opportunity_snapshot`

### 5.6 `current_advice`

Dashboard 已提供最接近 AI Coach 所需的结构：

- action；
- final multiplier；
- base amount；
- rule suggested amount；
- final suggested amount；
- position status；
- cash status；
- premium status；
- reason codes；
- reasons；
- explanation；
- next trigger；
- 是否执行日；
- 是否使用前一日报告。

主要复用：

- `dashboard_service.get_dashboard()`
- `portfolio_advice.generate_advice()`
- `snapshot_service.latest_dashboard()`

### 5.7 `weekly_plan`

现有数据：

- 未来 7 天执行实例；
- 计划日期；
- 基础金额；
- 建议金额；
- 实际金额；
- 执行状态。

主要复用 Dashboard 的 weekly plan 聚合和 `plan_service.list_plan_executions()`。

### 5.8 `execution_history`

现有数据：

- planned / rule suggested / suggested / actual；
- action；
- advice reason；
- 建议生成时间；
- 资金快照；
- completed / missed 等状态；
- 关联交易；
- 基础和建议执行率；
- 超额投入。

主要复用：

- `GET /plan-executions`
- `plan_service.list_plan_executions()`

### 5.9 `monthly_review`

现有数据：

- 本月投入；
- 资产变化；
- 收益归因；
- 现金流；
- 投资纪律；
- 资金能力；
- 建议与实际执行反馈；
- 月度入金计划。

主要复用：

- `monthly_review.build_monthly_review()`
- `GET /monthly-review`

### 5.10 需要组合查询的部分

当前没有一个接口一次返回全部 Coach 上下文。未来 context service 至少需要聚合：

- 当前认证用户；
- funding status；
- positions；
- portfolio allocation analysis；
- plans 和 plan overview；
- dashboard/current advice；
- plan executions；
- monthly review；
- 必要的市场位置和溢价数据。

数据本身已经存在，缺少的是统一的只读 context assembler，而不是新的投资数据模型。

---

## 6. AI Coach 接入缺口

### 6.1 `GET /ai/coach/context`

最小实现需要一个聚合 service：

- 使用当前认证用户；
- 调用现有资金、持仓、计划、建议和复盘 service；
- 限制历史查询范围；
- 统一字段、比例、币种和金额语义；
- 标记数据日期、质量和回退方式；
- 删除 token、设备、邮箱等不必要信息；
- 返回带版本号的稳定结构。

它不应：

- 重新计算投资金额；
- 在 AI 层复制仓位、现金和溢价规则；
- 允许 LLM 自由查询数据库；
- 暴露数据库全表；
- 触发交易或修改计划；
- 为 AI 再建一套投资画像表。

推荐直接复用：

- `funding_capacity.build_funding_status`
- `asset_service.list_positions`
- `allocation_service.get_allocation`
- `plan_service.list_plans`
- `plan_service.get_plan_overview`
- `plan_service.list_plan_executions`
- `dashboard_service.get_dashboard`
- `monthly_review.build_monthly_review`

### 6.2 `POST /ai/coach/chat`

当前缺少：

- LLM provider/client 封装；
- Coach system prompt；
- 用户问题请求模型；
- 上下文选择和裁剪逻辑；
- 回复模型；
- 超时、重试和错误处理；
- token 与上下文长度控制；
- 输入敏感字段过滤；
- 输出边界和安全检查；
- 模型调用观测与成本统计。

第一阶段不需要复杂 Agent。最小链路可以是：

```text
用户问题
→ 轻量问题分类或关键词判断
→ 读取相关 UserInvestmentContext
→ 单次 LLM 调用
→ 返回解释
```

### 6.3 可复用的现有 API

- `GET /dashboard`
- `GET /positions`
- `GET /asset-analytics`
- `GET /portfolio`
- `GET /portfolio/analysis`
- `GET /plans`
- `GET /plans/overview`
- `GET /plan-executions`
- `GET /cash`
- `GET /cash-flows`
- `GET /cash-plan`
- `GET /investment-budget`
- `GET /monthly-review`
- `GET /discipline`
- `GET /opportunities`
- `GET /observations/{code}`
- `GET /premium-history`
- `GET /range-metrics`

后端 context service 应直接调用应用 service，而不是在服务端通过 HTTP 调用自己的 API。

### 6.4 可复用的现有 Service

- Dashboard：当前综合建议；
- Funding Capacity：资金能力和覆盖期；
- Allocation：目标偏差和完成率；
- Asset Calculator：持仓、资产和盈亏；
- Plan Service：计划和执行概览；
- Plan Execution：历史建议快照和实际执行；
- Monthly Review：月度复盘；
- Premium Analysis：溢价解释；
- Snapshot Service：市场机会和用户决策快照。

LLM 应负责解释这些 service 的结果，不自行重算。

### 6.5 是否需要新增表

AI Coach MVP 不需要新增投资业务表。

只有明确需要以下功能时，才考虑 AI 专用表：

- 跨会话保留对话；
- 用户查看或删除历史对话；
- 用户对回复点赞、纠错；
- 审计模型调用；
- 统计调用成本；
- 合规要求保留特定回复版本。

这些是对话产品需求，不是投资计算需求。

### 6.6 是否需要保存 AI 对话

MVP 可以不保存。

最小方案是客户端提交当前问题和少量对话历史，服务端即时构建投资上下文并返回回答。这样不会引入新的数据库表。

如果未来需要跨会话连续对话、反馈分析、审计或历史删除功能，再根据隐私和合规要求单独设计对话存储。

### 6.7 是否需要新增用户投资画像

当前不需要。

现有数据已经可以动态形成事实型画像：

- 当前资金能力；
- 现金安全垫；
- 计划投入节奏；
- 目标资产配置；
- 当前持仓；
- 实际执行纪律；
- 手动追加频率；
- 月度资金流；
- 市场和溢价暴露。

MVP 不应由 LLM 自行推断并持久化风险偏好、投资人格、情绪类型或收益目标。如果未来需要风险问卷，应由用户显式填写。

### 6.8 最小需要统一的数据语义

1. 明确区分 `monthly_invest_capacity`、月度入金计划和计划月度需求；
2. 明确 `target_weight` 是总资产比例还是权益内部比例；
3. 每项市场数据带 `as_of` 和 `data_status`；
4. 缺价回退到成本价时显式标记；
5. 回答历史建议时优先读取已固化 `plan_execution`，不使用今天规则重算；
6. 说明月度复盘是动态计算结果；
7. 统一金额币种和跨币种口径；
8. 明确计划级 `boost_ratio` 与全局建议倍率的关系。

### 6.9 MVP 没必要做的功能

- 多 Agent 系统；
- 自主任务规划；
- 向量数据库；
- 文档型 RAG 平台；
- 新的投资规则引擎；
- LLM 自由执行 SQL；
- 自动交易或调仓；
- 个股推荐；
- 涨跌预测；
- 新闻情绪系统；
- 长期 AI 投资人格；
- 为 AI 复制一套持仓和金额计算；
- 为月度复盘新增物化表；
- 为每次对话保存完整投资上下文快照。

---

## 7. 相关代码路径

以下路径均相对于 `stock-backtest`，iOS 路径另行标注。

### 7.1 Model 与数据库

- `monitor/database/orm_models.py`：全部 SQLAlchemy 表结构；
- `monitor/database/models.py`：交易、持仓、现金和资产快照 dataclass；
- `monitor/database/orm_base.py`：MySQL engine、session 和事务；
- `sql/init.sql`：全新数据库初始化结构。

### 7.2 Repository

- `monitor/database/orm_repository.py`：核心财务事实 ORM Repository；
- `monitor/database/mysql_queries.py`：计划、配置、指标等兼容查询；
- `monitor/watchlist_repository.py`：用户关注关系；
- `monitor/market_data/repository.py`：市场数据 Repository。

### 7.3 资金

- `monitor/funding_capacity.py`：资金能力、现金安全垫和覆盖期；
- `monitor/investment_budget.py`：月度账户入金计划；
- `monitor/budget_allocator.py`：计划月需求和资金分配辅助；
- `monitor/strategy/cash_defense.py`：现金防守规则；
- `web/routers/budgets.py`：月度入金接口；
- `web/routers/strategy.py`：现金计划和策略配置接口。

### 7.4 投资计划与执行

- `monitor/services/plan_service.py`：计划 CRUD、概览和执行历史；
- `monitor/plan_execution_service.py`：执行实例、建议固化和状态结算；
- `monitor/strategy/dca_plan.py`：定投计划规则；
- `web/routers/plans.py`：计划和执行 API。

### 7.5 持仓、交易与资产

- `monitor/portfolio/position_service.py`：交易、现金联动和持仓重放；
- `monitor/portfolio/asset_calculator.py`：资产、市值、仓位和盈亏；
- `monitor/services/asset_service.py`：持仓、交易和现金应用服务；
- `web/routers/positions.py`：持仓、交易和现金 API。

### 7.6 目标配置

- `monitor/architecture_service.py`：ETF、默认组合、配置和 onboarding；
- `monitor/services/allocation_service.py`：配置分析；
- `monitor/strategy/allocation.py`：目标金额、完成率和结构偏差规则；
- `web/routers/architecture.py`：组合配置和 ETF API；
- `web/routers/allocation.py`：配置分析 API。

### 7.7 投资建议与首页

- `monitor/services/dashboard_service.py`：首页聚合、今日建议和未来计划；
- `monitor/strategy/portfolio_advice.py`：核心确定性建议规则；
- `monitor/snapshot_service.py`：机会、用户决策和 Dashboard 快照；
- `web/routers/dashboard.py`：Dashboard 和手动扫描 API。

### 7.8 市场位置、价格与溢价

- `monitor/market_data/domain.py`：市场数据领域对象；
- `monitor/market_data/query_service.py`：市场数据查询；
- `monitor/market_data/sync_service.py`：行情同步；
- `monitor/market_data/derived_metrics.py`：多周期高低点和位置指标；
- `monitor/daily_report.py`：每日 ETF 市场位置报告；
- `monitor/strategy/drawdown.py`：回撤分区；
- `monitor/strategy/premium.py`：基础溢价计算；
- `monitor/strategy/premium_analysis.py`：历史分位和综合溢价风险；
- `web/routers/market_data.py`：市场数据任务 API；
- `web/routers/premium.py`：溢价历史 API；
- `web/routers/signals.py`：日报、区间指标和市场状态 API。

### 7.9 复盘与纪律

- `monitor/monthly_review.py`：月度复盘实时聚合；
- `monitor/discipline.py`：计划执行纪律；
- `web/routers/review.py`：月度复盘 API；
- `web/routers/discipline.py`：纪律 API。

### 7.10 用户与认证

- `monitor/auth.py`：用户、JWT 和 session；
- `monitor/user_scope.py`：请求用户作用域；
- `web/deps.py`：认证依赖；
- `web/routers/auth.py`：注册、登录、刷新和注销。

### 7.11 Web 与 iOS 客户端

- `frontend/src/api/index.ts`：Web API Client；
- `frontend/src/views/`：Web 业务页面；
- `../etfKeepIos/EtfKeep/EtfKeep/Core/APIClient.swift`：iOS API Client；
- `../etfKeepIos/EtfKeep/EtfKeep/Core/Models.swift`：iOS API Models；
- `../etfKeepIos/EtfKeep/EtfKeep/Features/Main/MainTabView.swift`：iOS 主要投资功能；
- `../etfKeepIos/EtfKeep/EtfKeep/Features/Observation/ObservationView.swift`：iOS 市场观察；
- `../etfKeepIos/EtfKeep/EtfKeep/Features/Onboarding/OnboardingView.swift`：iOS 资金、关注和计划初始化。

---

## 最终总结

### AI 投资教练 MVP 当前已经具备

- 完整的用户认证和 `user_id` 数据隔离；
- 用户现金、最低安全垫和可投资现金；
- 用户月度投资能力和账户入金计划；
- 周投/月投计划和真实执行日历；
- ETF 目标配置与当前配置偏差；
- 当前持仓、市值、成本和盈亏；
- 52 周高低点、回撤和市场位置；
- QDII 当前溢价、历史分位和风险阈值；
- 基于市场、仓位、现金和溢价的确定性建议；
- 已固化的建议金额和原因快照；
- 真实交易与计划执行的关联；
- 执行完成、遗漏和额外投入等纪律数据；
- 现金流、资产变化和月度复盘；
- Web 和 iOS 共用的统一认证 API；
- 足以构建 `UserInvestmentContext` 的现有 service。

### AI 投资教练 MVP 还缺

- 一个只读 `UserInvestmentContext` 聚合 service；
- `GET /ai/coach/context`；
- `POST /ai/coach/chat`；
- 简单的 LLM client/provider 封装；
- 明确的 Coach prompt 与边界；
- 按问题裁剪上下文的轻量逻辑；
- 数据日期、缺失、回退和币种说明；
- 敏感信息过滤；
- 输出安全检查、超时、错误处理和调用观测；
- Web/iOS 的基础聊天入口。

### MVP 当前不需要

- 新增投资业务表；
- 新建月度复盘表；
- 新建用户投资画像表；
- 默认保存 AI 对话；
- 向量数据库；
- 复杂 Agent；
- 自动交易；
- 让 LLM 重新计算金额、仓位、市场位置或 ETF 溢价。
