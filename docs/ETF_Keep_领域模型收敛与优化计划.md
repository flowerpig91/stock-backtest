# ETF Keep 领域模型收敛与优化计划

> 文档状态：待确认  
> 编制日期：2026-08-10  
> 适用范围：ETF Keep 后端、PC Web、iOS App  
> 本文档仅定义治理方案，不代表已经执行数据库迁移或代码修改。

## 1. 背景与目标

ETF Keep 已经从单用户投资工具演进为多用户 ETF 投资管理 App。当前系统已经引入 `users`、`instrument_id`、`user_watchlist`、`user_portfolios`、`notification_message` 等新模型，但旧模型仍在运行，形成以下结构性问题：

- `code` 与 `instrument_id` 同时承担业务关联。
- 用户表虽然增加了 `user_id`，部分查询和唯一约束仍按单用户设计。
- `asset_allocation` 与 `portfolio_allocations` 同时表达资产目标。
- `strategy_config` 同时承载平台规则和用户现金目标。
- `trade_logs`、`position_sync_logs`、`portfolio` 之间的事实与缓存边界不够清晰。
- PC Web 和 iOS 使用不同的资产配置 API，实际读取路径不一致。

本次优化不是以减少表数量为目的，而是完成领域模型治理：

1. 一个业务只有一个最终事实来源。
2. 用户业务数据必须完整隔离。
3. `instrument_id` 成为证券关联键，`code` 只用于展示和外部兼容。
4. 交易事实与持仓计算结果严格分离。
5. 平台规则与用户配置严格分离。
6. 后端、PC、iOS 按阶段迁移，避免一次性破坏现有功能。

## 2. 审计基线

本次审计基于当前代码和本机实际 MySQL，只进行了只读检查。

当前数据库共 46 张表、2 个用户。关键数据情况如下：

| 表 | 行数 | 说明 |
|---|---:|---|
| `instrument` | 13 | 公共标的主数据 |
| `user_watchlist` | 8 | 覆盖 2 个用户 |
| `investment_plan` | 5 | 覆盖 2 个用户 |
| `plan_execution` | 34 | 当前仅 1 个用户有执行数据 |
| `trade_logs` | 22 | 当前仅 1 个用户有交易数据 |
| `position_sync_logs` | 5 | 人工持仓同步事实 |
| `portfolio` | 5 | 当前持仓计算缓存 |
| `asset_allocation` | 4 | 旧资产目标，合计权重 100% |
| `user_portfolios` | 2 | 每个用户已有一个 draft 默认组合 |
| `portfolio_allocations` | 0 | 新资产目标尚未真正迁入 |
| `cash_plan` | 1 | 仅一个用户有配置 |
| `strategy_config` | 43 | 实际表仍有 `user_id` |
| `notification_message` | 4 | 用户消息模型已投入使用 |

当前所有过渡表中的 `instrument_id` 均已回填，没有空值。迁移可以直接以现有 `instrument_id` 为基础，但仍需在正式迁移前再次执行一致性检查。

## 3. 领域边界

### 3.1 公共领域

公共领域保存平台维护的数据，不包含用户配置，不允许普通用户修改。

最终包括：

- 标的主数据：`instrument`、`instrument_provider_symbol`
- 指数及 ETF 扩展目录：`benchmark_catalog`，以及可选的 ETF 扩展表
- 行情事实：`market_daily_bar`、`fund_nav_fact`、`market_valuation_fact`、`premium_history`
- 公共衍生数据：`range_metrics`、`overnight_reference`、`market_state_daily`
- 公共计算结果：`etf_opportunity_snapshot`、`daily_position_report`
- 数据同步基础设施：`market_data_sync_job`、`market_data_fetch_batch`、`market_data_quality_issue`
- 平台规则：`strategy_config`、`qdii_premium_thresholds`
- 平台消息模板：`notification_template`

公共领域可以记录系统任务的 `requested_by_user_id` 作为审计信息，但该字段不能改变公共数据的所有权。

### 3.2 用户领域

用户领域中的每一条用户数据必须能通过直接 `user_id` 或受控父级关系定位到唯一用户。

最终包括：

- 账号：`users`、`user_sessions`、`user_devices`
- 关注：`user_watchlist`
- 计划：`investment_plan`、`plan_execution`、`investment_budget`
- 交易与现金：`trade_logs`、`account_funds`
- 持仓计算结果：`position`、`portfolio_snapshots`
- 长期组合：`user_portfolios`、`portfolio_allocations`
- 现金安全配置：`cash_plan`
- 通知：`notification_message`、`notification_delivery`、`notification_preferences`
- 用户计算结果：`user_decision_snapshot`、`dashboard_snapshot`、`signal_history`

## 4. 当前主要问题

### 4.1 证券主数据重复

`instrument`、`etf_info`、`etf_catalog` 同时保存 code、名称、市场、币种等标的信息。

风险：

- 同一 ETF 的名称、市场或状态可能不一致。
- 新业务仍可能继续依赖 `code` 主键。
- 标的属性修改需要同步多个表。

处理原则：

- `instrument` 是证券身份和通用属性的唯一事实来源。
- ETF 特有的搜索关键词、基准映射、QDII 属性等如果仍有必要，应保留为以 `instrument_id` 为主键的 ETF 扩展表。
- `etf_info` 最终废弃。
- `etf_catalog` 不再复制通用证券字段。

### 4.2 关注模型缺少完整软删除

`user_watchlist` 已正确使用独立 `id` 和 `UNIQUE(user_id,instrument_id)`，但当前没有 `deleted_at`。

处理：

- 增加 `deleted_at`。
- 删除关注时设置 `status=removed` 和 `deleted_at`。
- 恢复关注时复用原记录并清空 `deleted_at`。
- 关注记录不得复制 ETF 名称、区域、QDII 等公共属性。

### 4.3 定投计划仍以 code 为业务键

当前 `investment_plan` 的实际主键是 `(user_id,code)`，没有独立 `id`。状态仍使用 `active/paused/disabled`，字段仍为 `normal_amount/boost_ratio/weekday/start_date`。

风险：

- 计划身份依赖可变的展示代码。
- 同一用户无法为同一 ETF 建立多套不同生命周期计划。
- 执行实例无法稳定关联某一具体计划。
- 删除或重建计划后，历史执行语义不可靠。

目标：

```text
investment_plan
- id bigint primary key
- user_id
- instrument_id
- amount
- frequency
- execute_rule
- boost_rule
- status: active | paused | ended
- created_at
- updated_at
```

`execute_rule` 应保留当前 weekday、月度执行日、起始日期等信息；`boost_rule` 应表达增强开关、最大倍数和触发规则，不能只迁移一个无法解释的数值。

### 4.4 计划执行没有 plan_id

当前 `plan_execution` 唯一约束是 `(user_id,instrument_id,scheduled_date)`，没有 `plan_id`。

目标：

```text
plan_execution
- id
- plan_id
- user_id
- instrument_id
- scheduled_date
- ...执行快照字段

UNIQUE(plan_id, scheduled_date)
```

`user_id` 和 `instrument_id` 继续保留，用于隔离、审计及保存执行时快照，但执行实例的归属必须由 `plan_id` 确定。

### 4.5 交易事实关联不完整

`trade_logs` 已经包含 `user_id`、`instrument_id` 和 `plan_execution_id`，且现有 `instrument_id` 已全部回填。但后两个字段仍允许空，查询仍大量使用 `code`。

处理：

- `instrument_id` 改为非空。
- 新增 `(user_id,instrument_id,date)` 和 `(user_id,plan_execution_id)` 索引。
- 定投交易必须关联 `plan_execution_id`。
- 手工交易可以允许 `plan_execution_id` 为空，但必须通过明确的 `source/execution_type` 标识。
- 成交日期、方向、份额、价格、费用、用户和标的等核心事实不得更新或删除。
- 删除关注、结束计划和卖出清仓不得级联删除交易。

### 4.6 持仓存在双事实来源

当前设计为：

```text
trade_logs ────────┐
                   ├─ position calculator ─ portfolio
position_sync_logs ┘
```

`portfolio` 已在代码中被定位为计算缓存，但 `position_sync_logs` 又作为第二个不可变事实源。

需要确认的业务决策：

- 如果采用严格交易账本模型，应将历史同步记录转换为期初建仓或持仓调整交易，之后停止写入 `position_sync_logs`。
- 如果必须保留人工对账能力，应将其重命名为 `position_adjustment`，明确为账务调整事实，而不是第二套持仓事实。

目标持仓表：

```text
position
- id
- user_id
- instrument_id
- shares
- avg_cost
- market_value
- updated_at

UNIQUE(user_id, instrument_id)
```

`market_value` 是行情驱动的缓存值。若无法保证及时刷新，可由查询层即时计算，避免持久化过期值。

### 4.7 资产目标存在多个事实来源

当前同时存在：

- `asset_allocation`
- `user_portfolios`
- `portfolio_allocations`
- `strategy_config('allocation','cash_target_weight')`

实际情况是 `portfolio_allocations` 为空，iOS `/portfolio` 在运行时回退读取旧配置；PC 则直接读写 `asset_allocation`。

最终事实来源：

```text
user_portfolios
- id
- user_id
- name
- status
- created_at
- updated_at

portfolio_allocations
- id
- portfolio_id
- asset_type
- asset_key
- target_weight
- min_weight
- max_weight
- created_at
- updated_at
```

示例：

```text
ETF:  asset_type=ETF,  asset_key=510300
CASH: asset_type=CASH, asset_key=cash
```

规则：

- ETF 与现金统一参与 100% 校验。
- 权重写入必须在一个事务内整体校验。
- 不再把现金目标存入 `strategy_config`。
- `asset_allocation` 完成迁移后废弃。

### 4.8 cash_plan 隔离不完整

实际表已有 `user_id`，ORM 却没有声明；旧 repository 仍使用 `WHERE id=1`。

处理：

- ORM 增加 `user_id`。
- 增加 `UNIQUE(user_id)`。
- 所有查询强制 `WHERE user_id=?`。
- 保留 `min_cash`、`emergency_months`、`monthly_invest_capacity`。
- `monthly_invest_amount` 在兼容期只读，最终由 active investment plans 汇总替代。
- 现金目标比例只存在于 `portfolio_allocations`。

### 4.9 strategy_config 平台与用户职责混合

ORM 已将 `strategy_config` 定义成平台表，但实际 MySQL 仍有非空 `user_id`，当前数据也全部归属一个用户。此外 PC 允许普通用户修改策略参数。

处理：

- 将用户现金目标迁出。
- 确认每个策略键的最终平台值。
- 删除 `strategy_config.user_id`。
- 普通用户 API 改为只读；写 API 仅限管理员或内部运维。
- 用户偏好不得重新加回此表，应进入 `user_portfolios`、`cash_plan` 或未来专门的偏好表。

### 4.10 通知去重存在跨用户冲突

`notification_message` 和 `notification_delivery` 已基本符合目标。问题集中在 `notification_log`：实际表有 `user_id`，ORM没有，唯一约束仍是 `(code,signal_type)`。

处理：

- `notification_log` 只保留为去重状态，不用于用户消息展示。
- 用户级去重唯一键改为 `(user_id,instrument_id,signal_type)`。
- 用户展示只读取 `notification_message`。
- APNS、Telegram 发送状态只读取 `notification_delivery`。

### 4.11 账号删除与交易不可变原则冲突

账号体系只支持邮箱注册和邮箱登录，不规划 Apple 登录或其他第三方登录。

`users` 当前已有 `email/status`，尚需补齐 `deleted_at`，并明确邮箱登录约束：

- `email` 是用户登录标识，必须唯一。
- `password_hash` 保存邮箱账号密码的安全哈希。
- 注册流程必须完成邮箱验证码校验。
- `status` 至少支持 `pending/active/disabled/deleted`。
- 不增加 `apple_user_id` 和 `login_type`。

当前删除账号实现会硬删除用户和所有用户表，包括交易事实。

目标：

- 删除账号时设置 `status=deleted`、`deleted_at`，撤销 session 和 device。
- 对邮箱、显示名等个人识别信息执行匿名化。
- 交易事实采用匿名保留还是按隐私政策删除，需要形成明确的数据保留规则。
- 在保留规则确认前，不应继续使用无差别硬删除。

## 5. 表处理矩阵

### 5.1 保留

| 表 | 处理 |
|---|---|
| `instrument` | 公共标的唯一事实来源 |
| `instrument_provider_symbol` | 保留供应商代码映射 |
| `benchmark_catalog` | 保留公共指数目录 |
| `market_daily_bar` | 保留标准行情事实 |
| `fund_nav_fact` | 保留单位净值事实 |
| `market_valuation_fact` | 保留估值事实 |
| `premium_history` | 保留溢价历史；逐步改为 instrument_id |
| `range_metrics` | 保留公共衍生数据；逐步改为 instrument_id |
| `market_data_*` | 保留同步与质量基础设施 |
| `qdii_premium_thresholds` | 保留平台规则；建议逐步改为 instrument_id |
| `users/user_sessions/user_devices` | 保留并补齐账号生命周期 |
| `user_watchlist` | 保留并增加 deleted_at |
| `investment_budget` | 保留 |
| `account_funds` | 保留现金账本 |
| `portfolio_snapshots` | 保留用户资产历史快照 |
| `notification_message` | 用户消息唯一展示来源 |
| `notification_delivery` | 发送状态唯一来源 |
| `notification_preferences` | 保留用户通知偏好 |
| `user_portfolios` | 长期投资方案唯一来源 |
| `portfolio_allocations` | 资产目标比例唯一来源 |

### 5.2 原表改造或迁移后保留

| 当前表 | 最终表/职责 | 核心变化 |
|---|---|---|
| `investment_plan` | `investment_plan` | bigint id、instrument_id 非空、新规则字段 |
| `plan_execution` | `plan_execution` | 增加 plan_id，修改唯一约束 |
| `trade_logs` | `trade_logs` | instrument_id 非空、关联及索引收紧 |
| `portfolio` | `position` | 去除 code 主键，明确为计算结果 |
| `cash_plan` | `cash_plan` | user_id 唯一，禁止 id=1 |
| `strategy_config` | `strategy_config` | 仅平台规则，删除 user_id |
| `notification_log` | 去重状态表 | 增加用户和标的维度唯一键 |
| `dca_checkin` | 可选保留 | 改关联 plan_id 或 execution_id |

### 5.3 迁移后废弃

| 表/字段 | 前置条件 |
|---|---|
| `asset_allocation` | 组合分配迁移、PC/iOS 切换完成 |
| `etf_info` | instrument/ETF 扩展表覆盖全部读取 |
| `etf_price_history` | 确认 market_daily_bar 覆盖其业务用途 |
| `position_sync_logs` | 完成调整事实转换并确认产品策略 |
| `cash_plan.monthly_invest_amount` | 所有调用改为按计划汇总 |
| 用户业务表中的 code 主键/唯一键 | API 与关联全部改用 id/instrument_id |

## 6. 数据迁移方案

### 6.1 迁移原则

- 采用 expand → migrate → switch → contract 四阶段。
- 首先新增表、列和索引，不直接删除旧结构。
- 新模型启用后只允许单写，不长期双写新旧事实表。
- 每一步均提供迁移前检查、迁移后对账和回滚点。
- 数据库约束在历史数据清洗完成后再收紧。

### 6.2 资产目标迁移

1. 为每个有 `asset_allocation` 数据的用户找到或创建默认 `user_portfolios`。
2. 读取旧 ETF 权重。
3. 读取 `strategy_config` 中用户现金目标。
4. 将 ETF 权重按总资产口径转换。
5. 创建 CASH allocation。
6. 校验 ETF + CASH 合计等于 100%。
7. 写入 `portfolio_allocations`。
8. 对比旧 bridge API 与新表 API 输出。

字段映射：

| 来源 | 目标 |
|---|---|
| `asset_allocation.code` | `asset_key` |
| 固定值 | `asset_type=ETF` |
| `target_weight` | `target_weight`，按总资产口径转换 |
| `min_weight` | `min_weight` |
| `max_weight` | `max_weight` |
| `strategy_config.cash_target_weight` | `CASH/cash.target_weight` |

旧 `category` 在目标模型中没有对应字段。必须先决定是删除、迁到 ETF 扩展分类，还是作为组合展示分组保留，不能静默丢弃。

### 6.3 定投计划迁移

1. 为每条旧计划生成 bigint `id`。
2. 将 `normal_amount` 复制到 `amount`。
3. 将 frequency、weekday、start_date 转换为 `execute_rule`。
4. 将 boost_ratio 和相关平台规则转换为 `boost_rule`。
5. 将 `disabled` 经业务确认后映射为 `ended`。
6. 保留 code 作为兼容展示字段，但所有新关联使用 `id/instrument_id`。

### 6.4 执行实例迁移

1. 增加 nullable `plan_id`。
2. 通过 `user_id + instrument_id + scheduled_date + 计划有效期` 回填。
3. 对无法唯一匹配的实例生成异常清单，禁止自动猜测。
4. 建立 `UNIQUE(plan_id,scheduled_date)`。
5. 修改实例生成服务为写入 plan_id。
6. 确认新路径稳定后删除旧唯一约束。

当前数据中 34 条执行实例均能通过现有用户和标的找到计划，但正式迁移仍需验证计划生命周期和历史删除情况。

### 6.5 交易与持仓迁移

1. 验证所有交易的 instrument_id。
2. 验证带 plan_execution_id 的交易与执行实例属于同一用户和标的。
3. 对定投交易强制 plan_execution_id。
4. 建立新索引。
5. 创建 `position`。
6. 按用户、标的重放交易和已确认的调整事实。
7. 将计算结果与旧 portfolio 对账。
8. 切换所有持仓查询到 position。

现有数据检查中未发现坏的 plan execution 交易关联。

### 6.6 现金规划和平台规则迁移

1. 补齐 `cash_plan.user_id` ORM 映射。
2. 为每个用户只保留一条 cash plan。
3. 增加 `UNIQUE(user_id)`。
4. 修改所有读写为显式用户条件。
5. 将用户现金目标迁出 strategy_config。
6. 确认平台策略最终值后删除 strategy_config.user_id。

## 7. 三阶段优化计划

## 阶段一：后端模型与代码收敛

### 目标

建立稳定的新领域模型，使所有用户业务只有一个事实来源，并保留旧客户端兼容能力。

### 工作项

#### A. 数据库 expand migration

- users 补齐邮箱注册、邮箱登录和删除生命周期字段。
- user_watchlist 增加 deleted_at。
- investment_plan 增加 bigint id、amount、execute_rule、boost_rule、时间字段。
- plan_execution 增加 plan_id。
- trade_logs 收紧 instrument 关联并增加索引。
- 创建 position 或完成 portfolio 到 position 的结构迁移。
- portfolio_allocations 增加 asset_type、asset_key、min/max weight。
- cash_plan 增加/收紧 user_id 唯一约束。
- notification_log 增加正确的用户级唯一约束。

#### B. 数据迁移与对账

- 执行资产目标迁移。
- 回填 plan_id。
- 重建 position 并对账。
- 迁移 CASH 目标。
- 输出异常数据清单。

#### C. Repository 收敛

- 用户 repository 的 user_id 改为必填。
- 删除用户查询的隐式全库回退。
- 禁止 `WHERE id=1`。
- 禁止按 code 删除或定位用户业务实体。
- 系统级查询单独命名，例如 `list_distinct_active_instruments_for_scheduler()`。

#### D. Service 收敛

- allocation service 只读写 user_portfolios/portfolio_allocations。
- plan service 以 plan_id 为生命周期主键。
- position service 只写 position 计算结果。
- strategy service 将平台规则写权限限制为管理员。
- notification service 明确消息、发送、去重三层职责。

#### E. API 兼容层

- 新增基于 plan_id 的计划接口。
- 新增组合整体保存和 100% 校验接口。
- 旧 `/asset-allocation` 暂时从新组合模型生成响应。
- 旧计划响应保留 normal_amount/boost_ratio 别名一个兼容周期。
- OpenAPI 标记旧接口 deprecated。

### 阶段一验收标准

- 所有用户业务查询都能证明 user scope。
- 两个用户可以同时配置同一 ETF，互不覆盖。
- 两个用户可在同一天执行同一 ETF，互不冲突。
- 每条执行实例都有 plan_id。
- 每条交易都有 user_id 和 instrument_id。
- 资产目标只写 portfolio_allocations。
- cash_plan 不再出现 id=1 查询。
- strategy_config 不保存用户数据。
- 新旧 API 对同一用户返回等价业务结果。
- 全部多用户隔离测试、迁移测试、回归测试通过。

## 阶段二：PC Web 对接

### 当前依赖

PC 仍使用：

- `/asset-allocation`
- `/asset-allocation/cash`
- 旧计划字段 normal_amount、boost_ratio
- 可写 `/strategy-config`

### 工作项

- 资产配置页改为读取用户默认 portfolio。
- ETF 和 CASH 在同一编辑流程中提交。
- 前端显示权重总和、未分配权重和越界错误。
- 计划修改、暂停、结束改用 plan_id。
- strategy config 页面改为管理员功能，普通用户不展示编辑入口。
- 删除对 legacy bridge source 的 UI 判断。
- 完成空组合、迁移中组合、100% 不平衡等状态处理。

### 阶段二验收标准

- PC 不再调用旧资产配置写接口。
- PC 不以 code 作为计划行 identity。
- 切换用户后资产目标、现金计划、交易和持仓完全隔离。
- 权重保存必须包含 ETF 与 CASH，服务端和前端校验一致。

## 阶段三：iOS 对接与问题检查

### 当前依赖

iOS 已使用 `/portfolio` 和 instrument_id，但仍存在：

- InvestmentPlan.id 由 `instrumentID + code` 临时拼接。
- 使用 normal_amount、boost_ratio。
- Portfolio allocation 使用 target_type、target_key。
- PlanExecution 缺少 plan_id 和 instrument_id。
- 修改、暂停、删除计划仍使用 instrument_id 路径。

### 工作项

- InvestmentPlan 使用后端 plan_id 作为 Identifiable.id。
- 更新 amount、execute_rule、boost_rule Codable 模型。
- 更新 portfolio allocation 字段或通过兼容别名平滑切换。
- PlanExecution 增加 planID 和 instrumentID。
- 修改、暂停、结束计划统一使用 plan_id。
- 检查资产页、投资规划页、成长页的数据来源一致性。
- 检查邮箱注册、邮箱登录、账号删除和消息中心状态。
- 完成旧版 API 兼容与最低 App 版本策略。

### 阶段三验收标准

- iOS 不再拼接计划 identity。
- iOS 不再依赖 legacy allocation bridge。
- 同一 ETF 的多计划能够稳定展示和操作。
- 账号切换后无缓存串号。
- 消息详情、已读状态和推送发送状态职责分离。

## 8. 测试计划

### 8.1 数据库迁移测试

- 空数据库初始化。
- 当前生产结构直接升级。
- 迁移重复执行幂等性。
- 迁移中断后恢复。
- 两个用户持有相同 code 的数据迁移。
- 无法匹配 plan_id 的异常处理。
- 权重合计精度和舍入测试。

### 8.2 多用户隔离测试

- 用户 A 无法读取、修改或删除用户 B 的计划。
- 用户 A 无法读取用户 B 的资产目标、现金规划、交易和持仓。
- 两个用户可以关注相同 instrument。
- 两个用户可以在同日执行相同 instrument。
- notification_log 不发生跨用户去重。
- scheduler 只能读取所需的公共标的集合，不能暴露用户金额。

### 8.3 事实一致性测试

- 删除关注不影响计划、交易和持仓。
- 结束计划不删除执行实例和交易。
- 清仓后交易仍完整保留。
- position 可以从事实重新计算。
- 资产配置只存在一个写入口。
- CASH 与 ETF 合计必须为 100%。

### 8.4 客户端契约测试

- 旧 PC API 在兼容期输出正常。
- 新 PC API 权重校验一致。
- iOS Codable 对新旧兼容字段均可解析。
- API deprecated 字段有明确移除版本。

## 9. 发布、监控与回滚

### 发布顺序

1. 发布数据库 expand migration。
2. 执行只读预检查。
3. 执行数据回填。
4. 发布后端新模型单写及兼容读。
5. 观察一个完整业务周期。
6. 发布 PC 新版本。
7. 发布 iOS 新版本。
8. 达到最低客户端覆盖率后停止旧 API。
9. 执行 contract migration，删除旧表和旧列。

### 监控指标

- 新旧资产目标输出差异数。
- 无 plan_id 的 execution 数。
- 无 instrument_id 的用户业务行数。
- position 重算差异数。
- 用户隔离拒绝次数。
- 旧 API 调用量。
- 迁移异常和唯一约束冲突数。

### 回滚策略

- expand 阶段不删除旧结构，可回滚应用版本。
- 每次数据迁移记录 batch id 和迁移前快照。
- 新模型启用后禁止长期双写，但在兼容期保留旧表只读备份。
- contract migration 只能在客户端完成切换、对账归零和备份验证后执行。
- 不使用自动级联删除交易、执行实例或历史快照。

## 10. 实施前必须确认的决策

以下事项会实质影响迁移结果，进入数据库修改前必须确认：

1. 是否允许同一用户对同一 ETF 同时存在多套 active 计划。
2. `execute_rule`、`boost_rule` 使用 JSON 还是结构化子表。
3. `position_sync_logs` 转换为调整交易，还是保留为正式 adjustment 事实。
4. `asset_allocation.category` 是否需要保留。
5. `portfolio_allocations` 最终采用 asset_type/asset_key，还是兼容 target_type/target_key 命名。
6. market_value 是持久化缓存还是查询时计算。
7. 删除账号后交易数据的保留、匿名化和删除政策。
8. strategy_config 平台规则由谁维护，是否提供管理员 API。
9. 旧 PC/iOS API 的兼容周期和最低客户端版本。

## 11. 推荐执行优先级

### P0：立即处理

- cash_plan 的 `id=1` 和 ORM/schema 漂移。
- asset_allocation 的跨用户主键冲突。
- notification_log 的跨用户唯一约束。
- investment plan repository 的可选 user_id 删除/读取路径。
- 普通用户可修改平台 strategy_config。

### P1：领域模型主迁移

- 组合分配迁移。
- investment_plan bigint id。
- plan_execution.plan_id。
- position 模型收敛。
- trade_logs 关联和索引收紧。

### P2：客户端和历史结构清理

- PC 接入。
- iOS 接入。
- 删除 legacy bridge。
- 废弃 asset_allocation、etf_info、旧价格表和 code 主键。

## 12. 完成定义

本次领域模型治理只有在以下条件全部满足时才算完成：

- 公共领域不存在用户配置。
- 每个用户业务表都有可验证的用户所有权。
- code 不再作为用户业务实体主键或关联键。
- 关注、计划、执行、交易、持仓的生命周期彼此独立。
- trade_logs 是交易唯一事实来源，position 可完整重建。
- user_portfolios/portfolio_allocations 是资产目标唯一事实来源。
- cash_plan 不保存现金比例。
- strategy_config 只保存平台规则。
- notification_message 是用户消息唯一展示来源。
- PC 与 iOS 均使用新模型。
- 旧表、旧接口和兼容分支有明确下线记录。

## 13. 2026-08-10 执行记录

本轮已完成 expand migration 与三端对接，尚未执行不可逆的 contract migration。

- 已建立数据库备份 schema `stock_backup_domain_20260810_1800`。
- 已将计划、执行、交易、持仓、资产目标、现金规划与通知去重键迁移至最终模型。
- `portfolio` 仅作兼容期只读备份，运行时持仓已切换到 `position`。
- `asset_allocation` 仅作兼容期迁移来源，资产目标唯一事实源已切换为 `user_portfolios` + `portfolio_allocations`。
- 计划最终生命周期为 `active / paused / ended`；`disabled` 仅保留一个客户端发布周期的读取兼容。
- PC 已改用组合分配与 plan id API；iOS 已改用同一套计划身份和生命周期。
- 账号仅支持邮箱注册/登录，删除账号采用软删除和匿名化，不增加 Apple 登录字段。
- 后端单元测试 204 项通过（2 项跳过）；PC 生产构建通过。
- iOS 源码对接已完成；当前主机只安装 Command Line Tools，需在完整 Xcode 环境执行最终 build/test。

2026-08-10 已执行第一批 contract migration：

- 删除 `asset_allocation` 4 行，运行时唯一事实源为 `user_portfolios` + `portfolio_allocations`。
- 删除 `portfolio` 5 行，运行时持仓投影为 `position`。
- 删除前两表已备份至 `stock_backup_contract_20260810_1840`，恢复所需行数分别为 4 和 5。
- ORM metadata 和旧配置 repository 已移除，重新执行数据库初始化不会重建这两张表。

第一批结束时，`etf_price_history` 与 `position_sync_logs` 仍有运行时依赖，故留待后续事实迁移。

2026-08-11 已执行第二批 contract migration：

- `etf_info` 的 9 条名称、市场、类型、跟踪指数、币种、QDII 标记和 `instrument_id` 已与 `etf_catalog + instrument` 完整对账。
- 项目不新建 `instrument_etf`；现有 `etf_catalog` 就是 `instrument` 的 ETF 专属扩展表，避免再造一个重复事实源。
- 运行时 ETF 读取、新增/更新和关注关联均已切换到 `etf_catalog + instrument`。
- `etf_info` 已从 ORM metadata 移除并从主库删除；9 条原始记录备份于 `stock_backup_contract_20260811_etf.etf_info`。
- 数据库中不存在 `etf_config`、`portfolio_config` 或 `allocation_config`，无额外旧配置表需删除。
- 重新初始化后旧表未重建，ETF 目录仍可读取 9 条；后端 204 项测试通过（2 项跳过）。

2026-08-11 已执行第三批 contract migration：

- `etf_price_history` 原始 126 条记录中存在同 ETF/同日多版本；按原读取语义取每日最大 ID，得到 54 条日级最终价格。
- 54 条价格已迁入 `market_daily_bar`，使用 `adjustment=legacy_snapshot`、`quality_status=derived` 和 `provider=legacy_etf_price_history` 明确标记；不冒充正式复权 OHLC。
- 历史价格迁移数量 54/54，收盘价差异为 0；查询已改为优先正式 daily bar/当日报告，然后才使用派生快照。
- 新增 `position_adjustment` 作为不可变持仓校准事实，不伪造买卖、不产生现金流。
- `position_sync_logs` 5 条已保留原 ID、生效日期、份额、平均成本、来源与备注迁入 `position_adjustment`；新模型重放后全部持仓差异为 0。
- 两张旧表已从 ORM 和运行时 repository 移除并从主库删除；备份位于 `stock_backup_contract_20260811_facts`。
- 重新初始化不会重建旧表；主库保留 54 条派生价格快照和 5 条持仓校准事实。
- 后端 204 项测试通过（2 项跳过）。

2026-08-11 已执行第四批 contract migration：

- `dca_checkin` 与 `plan_execution` 重复表达计划执行状态，PC 仅剩未使用的 API 封装，iOS 无调用，故确认废弃。
- 5 条旧打卡已迁入 `plan_execution`：2 条 `DONE` 映射为 `completed`，2 条 `SKIP` 映射为 `skipped`，1 条 `UNKNOWN` 映射为 `not_started`。
- 迁移实例使用 `action=legacy_checkin`、`lifecycle_status=finished`、`actual_amount=0`；不生成交易、不伪造金额或现金流。
- `execution_note` 保留原打卡 ID 与备注；自动执行对账不会覆盖这些冻结的历史状态。
- `/dca-checkin` 读写 API、PC API 封装、Pydantic schema、Service、Repository 和 ORM metadata 已移除。
- `dca_checkin` 已从主库删除；5 条原始记录备份于 `stock_backup_contract_20260811_checkin.dca_checkin`。
- 重新初始化不会重建旧表；历史 `completed` 经状态刷新后仍保持 `completed`。
- 后端 204 项测试通过（2 项跳过）。

2026-08-11 已执行第五批最终收敛（测试数据无需保留）：

- 删除第三、四批为兼容旧测试数据生成的 54 条 `legacy_snapshot` 行情、5 条旧持仓校准和 5 条旧打卡执行；同时删除对应回退、冻结和迁移桥接代码。
- 删除 `monitor/database/user_migration.py`，运行时初始化不再承担旧模型升级；后续结构变化应使用显式、可审计的数据库 migration。
- `investment_plan` 存储收敛为 `id/user_id/instrument_id/amount/frequency/execute_rule/boost_rule/status/timestamps`，删除 `normal_amount/boost_ratio/weekday/start_date` 物理列；规则细节仅存于规则 JSON。
- 计划状态与结束操作只允许使用 `plan_id`，删除按证券 code 修改或结束计划的 API 与 Service/Repository 兼容入口。
- `portfolio_allocations` 将 `target_type/target_key` 正式改名为 `asset_type/asset_key`；PC 与 iOS 同步使用最终字段。
- `cash_plan` 删除 `monthly_invest_amount`，仅保留现金安全参数；每月投资能力统一使用 `monthly_invest_capacity`。
- PC 资产配置切换到组合分析及原子化组合分配接口，删除旧 `/asset-allocation` 写接口和单条 allocation 更新接口。
- 账号模型正式改为邮箱验证码唯一登录：删除用户名/密码 API、`users.username` 与 `users.password_hash`；`email` 改为非空唯一字段。无邮箱测试账号补为 `@invalid.local` 占位邮箱。
- 数据库复核确认 `asset_allocation`、`portfolio`、`etf_info`、`etf_config`、`etf_price_history`、`position_sync_logs`、`dca_checkin`、`portfolio_config`、`allocation_config` 均不存在。
- 最终验证：后端 203 项测试通过（2 项跳过），PC 生产构建通过。iOS 模型和调用源码已对接；仍需在安装完整 Xcode 的环境执行工程编译。
