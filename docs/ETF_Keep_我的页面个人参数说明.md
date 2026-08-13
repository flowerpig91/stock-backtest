# ETF Keep「我的」MVP 个人参数说明

## 1. 当前目标

当前阶段只做两件事：

1. 把 PC 已有的用户投资规划能力迁移到 iOS App。
2. 修正明显的数据归属和多用户隔离问题。

暂不提前建设复杂资产管理平台。MVP 要验证的是用户是否愿意设置投资规划、长期记录投资行为，并持续查看市场观察。

## 2. App 页面结构

```text
我的
├── 投资规划
│   ├── 资金规划
│   ├── 长期组合
│   └── 定投计划
├── 通知设置
└── 账号设置
```

不增加投资风格、风险画像、多组合、组合复制或高级配置入口。

## 3. 资金规划

“每月可投入”和“现金安全”在用户界面统一放入“资金规划”，后台继续使用两个已有对象。

iOS MVP 的“资金规划”只编辑每月可投入和现金安全垫。`investment_budget`
及 `emergency_months` 继续作为后台/PC 已有能力保留，但不要求 App 用户在此页面配置。

### 3.1 长期资金能力：cash_plan

```text
cash_plan

id
user_id
monthly_invest_capacity
min_cash
emergency_months
capacity_updated_at
```

页面字段：

| 页面名称 | 字段 | 含义 |
| --- | --- | --- |
| 每月可投入 | `monthly_invest_capacity` | 长期稳定的每月新增投入能力 |
| 现金安全垫 | `min_cash` | 原则上不用于投资的最低现金金额 |
| 应急周期 | `emergency_months` | 现金规划的前瞻月数 |

约束：

- `UNIQUE(user_id)`。
- 所有读写必须按当前登录用户过滤。
- 禁止使用 `id=1` 或读取其他用户记录。
- 不保存现金目标比例；现金目标比例属于长期组合。

### 3.2 当月投资预算：investment_budget

```text
investment_budget

id
user_id
period
planned_amount
status
note
created_at
updated_at
```

`investment_budget` 必须保留，因为它与长期投入能力不是同一个概念。

例如：

- 长期每月可投入：10,000 元。
- 2026 年 8 月因装修，当月计划投入：3,000 元。

当月预算不能覆盖 `cash_plan.monthly_invest_capacity`。

建议约束：`UNIQUE(user_id, period)`。

### 3.3 只读计算结果

以下项目由服务端计算，不允许用户直接设置：

- 启用中计划的月均基础投入
- 每月剩余投入能力
- 当前现金可覆盖月数
- 未来 30 天计划投入
- 资金压力状态

## 4. 长期组合

继续使用当前模型，不增加多组合、上下限或高级配置。

```text
user_portfolios
├── id
├── user_id
├── name
├── status
├── created_at
└── updated_at

portfolio_allocations
├── id
├── portfolio_id
├── asset_type
├── asset_key
├── target_weight
├── created_at
└── updated_at
```

MVP 只开放 `target_weight`。现有 `min_weight/max_weight` 物理字段可以保留为空，但 PC 和 iOS 均不展示、不要求填写，也不新增 `display_order`。

ETF 与现金继续统一参与 100% 校验：

```text
ETF：  asset_type=etf,  asset_key=510300
现金： asset_type=cash, asset_key=cash
```

暂不再次调整已经收敛完成的 `asset_type/asset_key` 字段。ETF 的有效性通过公共 `instrument/etf_catalog` 校验，后续若彻底去除 code 展示键，再单独规划 `instrument_id` contract migration。

### 用户隔离

`portfolio_allocations` 不重复增加 `user_id`。它的所有权来自：

```text
portfolio_allocations.portfolio_id
    → user_portfolios.id
    → user_portfolios.user_id
```

所有查询和修改必须联查或先校验 `user_portfolios.user_id = 当前用户`。重复保存 `user_id` 会产生 portfolio 所属用户与 allocation 用户不一致的风险。

保存规则：

1. 一次原子提交完整组合。
2. ETF 与现金的目标权重合计必须为 100%。
3. 同一组合内 `asset_type + asset_key` 唯一。
4. 用户只能读写自己的 portfolio。
5. MVP 每个用户只使用默认长期组合，不开放多组合管理。

## 5. 定投计划

保持现有 `investment_plan`，不增加 `plan_type`、投资画像或多计划模型。

```text
investment_plan

id
user_id
instrument_id
amount
frequency
execute_rule
boost_rule
status
created_at
updated_at

UNIQUE(user_id, instrument_id)
```

产品规则保持“一个用户对一个 ETF 只有一个计划”。

用户可设置：

- ETF 标的
- 基础投入金额
- 投入频率和执行日期
- 增强规则开启或关闭
- 暂停、恢复或结束计划

增强规则继续保存在 `boost_rule`，不拆表，不增加稳健、均衡、积极等暂时没有完整业务作用的标签。

## 6. 通知设置

保持现有 `notification_preferences`，MVP 不增加 `notification_schedule`。

用户可设置：

- `apns_enabled`
- `telegram_enabled`
- `market_alert_enabled`
- `plan_reminder_enabled`
- `system_enabled`

现有 `morning_enabled/afternoon_enabled/timezone` 可继续兼容，但 App MVP 不必作为主要设置项展示。未来确实需要按类别配置多个发送时间时，再单独升级模型。

设备 ID、APNS Token 和运行环境由 App 自动管理，不作为用户参数展示。

## 7. 账号设置

```text
users

id
email
display_name
avatar_url
status
deleted_at
created_at
updated_at
```

MVP 账号功能：

- 邮箱验证码注册和登录
- 修改显示名称
- 上传或更换头像
- 查看隐私协议
- 退出登录
- 邮箱验证码确认后删除账号

不增加 Apple ID、登录类型、多账号绑定或密码体系。

当前 `display_name` 已存在，只需补 `avatar_url`。图片文件存放在对象存储，数据库只保存 URL 或资源标识。

## 8. 平台规则边界

`strategy_config` 只保存平台公共规则，不包含 `user_id`，普通用户不能修改。

包括：

- 回撤机会阈值
- QDII 溢价限制
- 增强倍率的平台上限
- 默认资产配置容忍度
- 行情和数据质量规则

这些内容不能进入「我的」。PC 现有策略编辑能力应限制为管理员功能。

## 9. MVP 核心用户配置对象

```text
users
├── cash_plan
├── investment_budget
├── user_portfolios
│   └── portfolio_allocations
├── investment_plan
└── notification_preferences
```

共 7 个核心用户配置对象：

| App 页面 | 事实来源 |
| --- | --- |
| 资金规划 | `cash_plan`、`investment_budget` |
| 长期组合 | `user_portfolios`、`portfolio_allocations` |
| 定投计划 | `investment_plan` |
| 通知设置 | `notification_preferences` |
| 账号设置 | `users` |

## 10. 明确延期

- `investment_profile`
- `notification_schedule`
- 多组合
- `min_weight/max_weight` UI
- 高级资产配置
- 风险画像
- 组合复制
- 投资风格和个性化解释
- 分享身份体系

上述内容只有在 MVP 验证成立并出现明确业务需求后再规划。

## 11. 当前实施清单

### 后端与数据库

1. 为 `users` 增加 `avatar_url`；`display_name` 已存在，无需重复迁移。
2. 确认 `cash_plan.user_id` 非空且唯一；当前模型已具备该约束，重点复核全部查询。
3. 确认 `investment_budget` 使用用户与月份唯一约束。
4. 审计所有 portfolio allocation 查询，必须通过 portfolio 校验用户所有权。
5. `strategy_config` 已无 `user_id`，继续禁止普通用户修改。
6. 删除残留的 `/me/password` 旧接口。
7. 统一 `/cash-plan` 与 `/investment-capacity` 的每月投入能力写入契约。

### PC

1. 保留现有资金规划、组合和定投编辑能力。
2. 长期组合 MVP 编辑器只展示目标比例。
3. 将平台策略参数编辑限制为管理员。
4. 停止把昵称、时区等用户配置写入全局 `system_config`。

### iOS

1. 在「我的」增加投资规划、通知设置和账号设置三个分组。
2. 对接每月可投入和现金安全垫；不在 App 暴露当月预算与应急周期编辑。
3. 对接默认长期组合，仅编辑目标比例。
4. 提供“我的计划”入口并复用现有计划 API。
5. 对接通知开关。
6. 对接显示名称、头像、退出、隐私和删除账号。

## 12. 2026-08-11 实施记录

- `users.avatar_url` 已加入 ORM、账号响应、资料修改接口和 MySQL 主库。
- 已删除 `/api/v1/me/password`，账号继续只支持邮箱验证码登录。
- 每月投入能力写入口已统一到 `PUT /api/v1/cash-plan`；删除 `/api/v1/investment-capacity` 及其重复 Service。
- `cash-plan` 可同时保存 `monthly_invest_capacity`、`min_cash`、`emergency_months` 和可选资金来源。
- 月度预算接口已显式传递当前 `user_id`；数据库确认存在 `UNIQUE(user_id,period)`。
- 数据库确认 `cash_plan` 存在 `UNIQUE(user_id)`。
- `GET /system-config` 与写接口均限制为管理员；PC 已移除全局昵称、时区等个人化配置面板。
- PC 资金规划已开放长期每月投入能力；长期组合编辑器只展示目标比例，保存时清空未开放的上下限。
- iOS「我的」已按投资规划、通知设置、账号设置重新分组。
- iOS 已接入每月可投入、现金安全垫、长期组合目标比例、定投计划入口、通知开关、显示名称和头像 URL。
- 未配置长期组合时，iOS 使用当前关注 ETF 加现金生成可编辑初始行，不再显示空白编辑页。
- 后端 204 项测试通过（2 项跳过）；PC 生产构建通过；iOS 修改文件通过 Swift 语法解析。
