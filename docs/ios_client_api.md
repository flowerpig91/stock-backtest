# ETF Keep iOS 客户端 API 契约

> 面向：SwiftUI 客户端开发  
> 服务端：FastAPI /api/v1  
> 更新时间：2026-08-04  
> 状态：Phase 1 可用；当前只开放 admin 单账号

本文只描述客户端需要调用的接口。服务端多用户架构、数据迁移和后续计划见
[iOS 后端 API 与多用户设计](ios_backend_api.md)。运行服务后也可访问 /docs 查看 OpenAPI。

## 1. 连接约定

Base URL：

    http(s)://<server-host>:8000/api/v1

除登录和刷新外，请求都携带：

    Authorization: Bearer <access_token>
    Accept: application/json
    Content-Type: application/json
    X-Request-ID: <客户端可选生成的UUID>

- Access Token：15分钟。
- Refresh Token：30天，刷新后旧 Refresh Token 立即失效。
- Token 必须存入 Keychain，不能存 UserDefaults。
- 响应头返回 X-Request-ID，客户端日志应保留它，但不能记录 Token 和密码。
- 日期为 YYYY-MM-DD，月份为 YYYY-MM，时间为 ISO 8601 字符串。
- 金额单位为人民币元，使用 JSON number。
- target_weight、cash_ratio 等 ratio 字段为 0 到 1。
- premium_pct、pct_from_high、position_pct 已经是百分数，客户端不要再乘100。
- 行情和历史数据字段可能为 null，Swift 模型必须使用 Optional。
- 聚合响应可能增加字段，客户端解码必须忽略未知字段。

## 2. 错误结构

    {
      "code": "UNAUTHORIZED",
      "detail": "登录已过期，请重新登录",
      "request_id": "7de6..."
    }

参数校验失败还会包含 errors 数组。

| HTTP | 客户端行为 |
|---|---|
| 400 | 展示 detail，保留用户表单 |
| 401 | 串行刷新一次；刷新失败则清空 Keychain 并回登录页 |
| 403 | 提示账号不可用并退出 |
| 404 | 资源不存在或不属于当前用户 |
| 409 | 提示数据冲突，重新拉取 |
| 422 | 展示输入错误 |
| 429 | 延时后重试，不循环弹窗 |
| 500/502/503 | 展示稍后重试，并记录 request_id |

## 3. 认证与账号

### 3.1 登录

    POST /auth/login

请求：

    {
      "username": "admin",
      "password": "admin",
      "device_id": "iOS安装实例UUID"
    }

device_id 可空，但 iOS 应稳定生成并保存一个安装实例 UUID。

返回：

    {
      "access_token": "...",
      "refresh_token": "...",
      "token_type": "bearer",
      "expires_in": 900,
      "user": {
        "id": 1,
        "username": "admin",
        "display_name": "管理员",
        "role": "admin"
      }
    }

### 3.2 刷新

    POST /auth/refresh

    {"refresh_token":"旧refresh token"}

成功返回与登录相同的 Token 字段。客户端必须原子替换两个 Token；并发401只允许发起一次刷新请求。

### 3.3 退出

    POST /auth/logout
    Authorization: Bearer <access_token>

    {"refresh_token":"当前refresh token"}

无论网络请求是否成功，用户确认退出后都应清除本地 Token 和私有缓存。

### 3.4 用户资料

    GET /me
    PATCH /me
    PUT /me/password

修改显示名称：

    {"display_name":"我的ETF账户"}

修改密码（最少8个字符）：

    {
      "current_password":"旧密码",
      "new_password":"新密码"
    }

修改成功后所有 Refresh Session 都会撤销，客户端应立即返回登录页。

注意：/auth/me 和 /auth/password 是网页兼容路径。iOS 统一使用 /me 和 /me/password。

## 4. 今日 Tab

### 4.1 Dashboard

    GET /dashboard

顶层结构：

    {
      "as_of": "2026-08-04",
      "asset": {},
      "cash": {},
      "cash_plan": {},
      "allocation": [],
      "market_state": {},
      "overnight": [],
      "today_plan": [],
      "weekly_plan": [],
      "investment_guide": {"items": []},
      "market_overview": {},
      "schedule": {},
      "status_cards": [],
      "signals": [],
      "investment_status": {},
      "funding_status": {},
      "investment_budget": {},
      "wealth_glance": {}
    }

首屏主要消费：

- asset.total_asset、asset.stock_value、asset.cash
- investment_status 中的阶段与当前动作
- funding_status.cash_reserve
- today_plan 数组
- weekly_plan 数组（首页“本周计划”的唯一日期来源）
- investment_guide.items 数组

`investment_status.investment_days` 表示从第一笔有效计划投资执行日起，到今天
经过的自然天数（包含首日）；尚未执行计划时为 `0`。对应起始日期为
`investment_status.investment_started_at`，没有记录时为 `null`。`GET /user/status`
也返回相同两个字段，供 Dashboard 暂不可用时降级展示。

本周计划字段：

    {
      "plan_execution_id": 123,
      "code": "510300",
      "name": "沪深300ETF",
      "scheduled_date": "2026-08-06",
      "weekday": 4,
      "weekday_label": "周四",
      "planned_amount": 1500,
      "suggested_amount": 1500,
      "actual_amount": 0,
      "status": "pending",
      "status_label": "待执行"
    }

客户端不得根据 `weekday` 自行推算日期，直接显示 `scheduled_date` 与
`weekday_label`。`scheduled_date` 是计划执行事实，不是行情更新时间。

首页调度与市场更新时间：

    {
      "schedule": {
        "timezone": "Asia/Shanghai",
        "last_scan_started_at": "2026-08-05T10:30:00+08:00",
        "last_scan_completed_at": "2026-08-05T10:30:27+08:00",
        "next_check_at": "2026-08-05T15:10:00+08:00"
      },
      "market_overview": {
        "updated_at": "2026-08-05T10:30:27+08:00",
        "next_check_at": "2026-08-05T15:10:00+08:00",
        "data_status": "fresh"
      }
    }

时间均为带时区的 ISO 8601，精确到秒。`updated_at` 是最近一次定时完整扫描成功
结束时间，不是 Dashboard 请求时间。服务首次运行且尚未完成定时扫描时该字段为
`null`，同时 `data_status=waiting_for_first_scan`。

今日建议列表中的 `action_short_label` 是短标签（如“按计划”“等待溢价”
“条件增强”），用于卡片/胶囊标签。`action_label`、`explanation`、`reason` 保留
完整说明，只用于详情页，客户端不要再将其放入单行标签。

today_plan 常用字段：

    {
      "code": "513650",
      "name": "标普500ETF",
      "normal_amount": 3500,
      "suggested_amount": 3500,
      "actual_amount": 3500,
      "status": "completed",
      "reason": "...",
      "plan_execution_id": 123
    }

### 4.2 信号与市场状态

    GET /signals?limit=100
    PATCH /signals/{signal_id}/ack
    GET /market-state?date=2026-08-04
    GET /overnight-reference?days=30

信号已读请求：

    {"handled":false}

handled=false 表示已查看；信号状态不参与投资习惯评分。

### 4.3 手动扫描

    POST /scan?notify=false

该请求可能耗时较长。iOS 不应在进入首页时自动调用，只提供用户主动刷新入口。

### 4.1 资产分析与资金流水

    GET /asset-analytics?months=12
    GET /cash-flows?start=&end=&limit=30&offset=0
    GET /trades/paged?code=&limit=30&offset=0

`asset-analytics` 返回 `region_distribution`、`performance` 和
`cash_ratio_trend`。地域按当前持仓市值和现金计算；投资表现基于交易事实与当前持仓；
现金比例趋势取每月最后一条资产快照。`cash-flows` 基于账户资金事实返回标准化的
`title`、`direction`、`amount` 和变更后 `balance`。

两个分页列表均返回 `items`、`total`、`limit`、`offset`、`next_offset` 和
`has_more`。客户端以 `next_offset` 请求下一页。旧 `/trades` 数组响应保留兼容。

`GET /positions` 同时保留 `total_profit_loss/total_profit_rate`，并增加兼容字段
`profit_loss/profit_rate`，客户端资产总览应展示真实持仓浮动盈亏。

## 5. 计划 Tab

### 5.0 长期目标组合

    GET /portfolio

计划页目标组合必须使用此接口，不得在客户端内置比例。返回的 `allocations` 包含：

- `target_type`：etf、benchmark 或 cash
- `target_key`：ETF/指数标识；现金为 cash
- `display_name`：后端解析后的展示名称
- `target_weight`：占总资产的目标比例，0～1

顶层同时返回 `equity_target_weight`、`cash_target_weight`、
`target_weight_total`、`is_balanced` 和 `data_status`。新 Portfolio 尚未配置时，
服务端会读取用户已有的真实资产目标配置并转换，`source` 为
`legacy_allocation_bridge`；两套配置都不存在时 `allocations=[]`、
`data_status=unconfigured`，客户端展示空状态而不是示例数据。

### 5.1 投资计划

    GET /plans
    PUT /plans
    GET /plans/overview?months=6
    PATCH /plans/{code}/status
    DELETE /plans/{code}

保存请求：

    {
      "code": "513650",
      "frequency": "weekly",
      "normal_amount": 3500,
      "boost_ratio": 1.5,
      "weekday": "thu",
      "status": "active",
      "start_date": "2026-07-01"
    }

- frequency：weekly 或 monthly
- status：active、paused、disabled
- GET 返回 plans 数组和 suggested_monthly。每个计划包含服务端从 ETF Catalog
  解析的 `name`；客户端不得仅显示代码，也不要维护本地代码名称映射。
- 启用计划同时返回 `next_investment_date` 和
  `next_investment_weekday_label`。客户端直接显示“下次投入”，不得自行推算日期；
  当日期等于今天时显示“今日待投入”。暂停计划的日期字段为 `null`，展示“暂停中”。

计划总览必须直接使用 `/plans/overview`，不要由客户端从执行实例重复计算。返回：

- `plan_counts`：全部、执行中、暂停、停用计划数量
- `contribution`：每周基础投入、每月基础投入、折算月投入
- `current_month`：本月计划、已结算、已完成、待执行周期数
- `execution`：整体执行率及完成/错过/跳过/规则等待数量
- `monthly_trend`：最近 1～24 个月计划金额、实际金额和执行率
- `health_status`：normal、attention、paused 或 empty
- `as_of`、`data_status`：统计日期和数据状态

执行率只以 `completed`、`missed`、`skipped` 为已结算分母；`waited` 是按规则等待，
不进入执行率。月度趋势中的未来周期不会被提前生成。

暂停与恢复请求分别发送 `{"status":"paused"}`、`{"status":"active"}`。
编辑投入设置继续使用 `PUT /plans`，并携带当前计划的完整字段。删除计划只删除计划
配置，执行实例、交易和持仓历史全部保留；删除关注关系仍需单独调用关注接口。

### 5.2 执行实例

    GET /plan-executions?start=2026-08-01&end=2026-08-31&code=513650&status=completed

常用字段：

- id、code、name、scheduled_date、window_end
- planned_amount、rule_suggested_amount、suggested_amount、actual_amount
- action、status、lifecycle_status、advice_reason
- trades
- completion_ratio、base_execution_rate、suggested_execution_rate
- extra_amount、extra_manual_amount

status：pending、completed、waited、missed、skipped、not_started。一次实例可关联多笔交易，但只算一个周期。

### 5.3 投资账户入金计划

    GET /investment-budget?period=2026-08
    GET /investment-budgets?limit=24
    PUT /investment-budget

保存请求：

    {
      "period":"2026-08",
      "planned_amount":20000,
      "status":"active",
      "note":"工资结余"
    }

这是向投资账户新增资金的计划，不是 ETF 买入上限。

### 5.4 记录交易

    GET /trades?code=513650&limit=200
    POST /trades
    PATCH /trades/{trade_id}/plan-execution

请求：

    {
      "code":"513650",
      "action":"buy",
      "shares":1800,
      "price":1.95,
      "fee":1,
      "date":"2026-08-04",
      "note":"本周定投",
      "plan_execution_id":123,
      "execution_type":"scheduled_dca"
    }

- action：buy 或 sell
- shares、price 必须大于0，fee 不小于0
- execution_type：scheduled_dca、enhanced_dca、manual_buy、rebalance、sell、unclassified
- 交易接口会同时更新交易、现金和持仓，客户端不能再额外请求现金扣减。

修改或解除计划归属：

    {
      "plan_execution_id":123,
      "execution_type":"scheduled_dca"
    }

解除时 plan_execution_id 传 null。

## 6. 资金 Tab

### 6.1 持仓与快照

    GET /positions
    POST /positions/{code}/sync
    GET /positions/{code}/sync-logs
    GET /snapshots?limit=180

同步请求：

    {
      "shares":3000,
      "avg_cost":1.70,
      "date":"2026-08-04",
      "note":"券商持仓同步"
    }

positions 返回资产汇总和 positions 数组，常用字段包括 shares、avg_cost、latest_price、market_value、profit_loss、profit_rate。

### 6.2 投资账户现金

    GET /cash?start=2026-08-01&end=2026-08-31
    POST /cash

    {
      "action":"deposit",
      "amount":20000,
      "date":"2026-08-04",
      "note":"本月入金"
    }

action：deposit、income、transfer_in、withdraw。amount 始终传正数。

### 6.3 目标资产配置

    GET /asset-allocation
    PUT /asset-allocation
    PUT /asset-allocation/cash

ETF权益内部目标：

    {
      "code":"510300",
      "target_weight":0.25,
      "category":"中国宽基",
      "min_weight":0.20,
      "max_weight":0.30
    }

现金目标：

    {"target_weight":0.20}

target_weight 为0到1。ETF目标合计表示权益内部100%，现金目标单独管理。

### 6.4 现金安全计划

    GET /cash-plan
    PUT /cash-plan

    {
      "min_cash":50000,
      "monthly_invest_amount":0,
      "emergency_months":6
    }

monthly_invest_amount 是旧字段，客户端只读兼容，不应作为新的投入计划来源。

## 7. 关注与市场详情

### 7.1 关注列表

    GET /watchlist
    POST /watchlist
    DELETE /watchlist/{code}
    POST /watchlist/{code}/initialize?days=365
    GET /etf-info

新增关注：

    {
      "code":"588000",
      "name":"科创50ETF",
      "region":"cn",
      "qdii":false,
      "market":"A股",
      "type":"宽基",
      "index_name":"科创50",
      "currency":"CNY"
    }

关注项关键字段：

- position_52w_pct：52周高低区间位置，单位百分数
- position_zone：区间状态
- pct_from_high：距52周高点回撤，单位百分数
- drawdown_52w_status：回撤状态对象
- position_60d_pct、pct_from_60d_high
- position、plan、premium、latest_signal

初始化会访问外部数据源，客户端需显示进度且防止重复点击。

### 7.2 多周期、溢价和日报

    GET /range-metrics?code=588000&range_type=52w&limit=400
    GET /premium-history?code=513100&days=365
    GET /daily-report?code=513100&days=30

Range Metric 示例：

    {
      "date":"2026-08-04",
      "code":"588000",
      "range_type":"52w",
      "high":2.39,
      "high_date":"2025-10-01",
      "low":1.095,
      "low_date":"2026-03-01",
      "current":1.706,
      "pct_from_high":-28.6,
      "pct_above_low":55.8,
      "position_pct":47.2
    }

range_type：60d、120d、250d、52w。

Premium History 可能包含 market_price、iopv、unit_nav、premium_pct、level、source、data_status、avg_180、median_180、p75_180、p90_180、percentile_180。

## 8. 成长 Tab

    GET /discipline?period=ytd
    GET /monthly-review?year=2026&month=8
    GET /wealth-archive?history_months=12&as_of=2026-08-04

- period：ytd、3m、custom；custom 同时传 start 和 end。
- Discipline 优先消费 scheduled_count、completed_count、planned_amount、actual_amount、amount_completion_rate、pending、waited、missed。
- Monthly Review 为事实复盘，不应在客户端转换成单一评分。
- Wealth Archive 顶层为 summary、asset_history、investment_accumulation、cash_management、cash_flow_history、milestones。
- wealth-planning 是旧预测接口，iOS Phase 1 禁止调用。

## 9. 设备与通知偏好

### 9.1 登记APNs设备

    POST /devices

    {
      "device_id":"安装实例UUID",
      "device_token":"APNs token",
      "platform":"ios",
      "environment":"sandbox",
      "enabled":true
    }

同一用户和 device_id 重复提交会更新 Token，不会重复创建设备。

    DELETE /devices/{device_id}

建议在 APNs Token 更新时登记，在用户关闭推送或退出账号时删除。

### 9.2 通知偏好

    GET /notification-preferences
    PUT /notification-preferences

    {
      "telegram_enabled":true,
      "apns_enabled":true,
      "morning_enabled":true,
      "afternoon_enabled":true,
      "timezone":"Asia/Shanghai"
    }

目前接口负责保存偏好；APNs实际发送链路尚未实现，客户端不能把登记成功显示成推送已送达。

## 10. AI占位

    POST /ai/coach
    GET /ai/conversations
    GET /ai/conversations/{conversation_id}

- /ai/coach 当前返回 501 NOT_IMPLEMENTED。
- 会话列表当前返回空数组。
- iOS Phase 1 只显示“即将开放”，不要展示可提交的聊天输入框。

## 11. iOS不应调用的接口

以下接口已注册用于网页管理或运维，不属于 iOS Phase 1：

- /strategy-config、/system-config
- /premium-history/backfill
- /scan 自动刷新
- /dca-checkin（旧打卡兼容）
- /wealth-planning（旧收益预测）
- /auth/me、/auth/password（使用顶层 /me）

## 12. Swift实现注意事项

1. 使用 CodingKeys 明确 snake_case 映射。
2. 客户端不重新计算持仓、现金和执行完成事实。
3. 聚合对象会新增字段，Decodable 模型不要要求无关字段必填。
4. 401刷新使用 actor 或锁串行化；刷新请求自身401时不得再次刷新。
5. 登录切换账号时清空所有业务缓存。
6. YYYY-MM-DD 是业务日期，不按UTC擅自偏移。
7. 图表遇到缺失月份直接跳过，不插值生成资产事实。

## 13. 完整性检查结论

截至2026-08-04：

- Phase 1 核心路径均已注册在 /api/v1。
- 登录、Token轮换、用户资料、设备、通知偏好均有请求契约。
- 写入接口的枚举与 Pydantic 校验一致。
- API错误结构和请求追踪字段已统一。
- APNs只完成设备与偏好存储，未实现实际推送。
- AI只完成占位。
- 读取类接口多数返回动态聚合对象，OpenAPI不能生成完整响应 Schema。本文记录稳定消费字段，后续应逐步增加只读 response_model。
- 当前仅允许一个 admin 用户。Repository 完成逐用户过滤前，不得开放第二个账号。
