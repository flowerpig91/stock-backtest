# ETF Keep iOS 后端 API 与多用户改造设计

> 所属项目：`stock-backtest` 服务端  
> 当前实现：FastAPI + SQLAlchemy + MySQL，API version 1.5  
> 目标客户端：ETF Keep iOS（SwiftUI）  
> 文档状态：账号登录与旧数据归属已实现；完整业务数据隔离仍按本文后续阶段推进

客户端开发请优先阅读：[ETF Keep iOS 客户端 API 契约](ios_client_api.md)。本文保留服务端架构、迁移和多用户演进设计，不作为 Swift 字段模型的唯一来源。

## 1. 结论

当前后端的投资业务能力已经足够支撑 iOS App：Dashboard、资产、现金、交易、计划、机会、复盘和长期档案均可复用。

当前已经实现账号密码登录、Access/Refresh Token、修改密码，以及旧数据 `user_id`
回填。当前仍需继续完成 Repository 的逐用户过滤、用户维度唯一约束和用户级 Telegram 配置，
因此暂时只开放初始化管理员账号，不开放自助注册。

因此，iOS 多用户版本上线前必须先完成认证和数据隔离。不能只增加登录接口而继续共用业务数据。

## 2. 多用户设计原则

1. 每个用户只能访问自己的投资数据。
2. 客户端请求不允许携带或指定 `user_id`。
3. 服务端从 Access Token 中解析当前用户，再注入所有业务查询。
4. 行情等公共市场数据只保存一份，不按用户重复抓取。
5. 用户建议由“公共市场事实 + 用户私有计划/持仓/现金”组合生成。
6. 交易、计划与现金仍是事实源，不因多用户改造改变计算口径。
7. AI 功能只保留接口占位，不阻塞多用户 Phase 1。

## 3. 数据归属

### 3.1 公共市场数据

以下数据所有用户共享，不增加 `user_id`：

- `etf_info`
- `etf_price_history`
- `range_metrics`
- `premium_history`
- `qdii_premium_thresholds`（系统默认阈值）
- `overnight_reference`
- `market_state_daily`
- `daily_position_report`（仅保留纯市场事实时）

注意：如果 `daily_position_report` 后续包含用户仓位或现金结论，应拆分为公共市场报告和用户建议，不能继续共享。

### 3.2 用户私有数据

以下表必须增加 `user_id BIGINT NOT NULL`：

- `trade_logs`
- `position_sync_logs`
- `portfolio`
- `account_funds`
- `portfolio_snapshots`
- `asset_allocation`
- `cash_plan`
- `strategy_config`
- `investment_plan`
- `investment_budget`
- `plan_execution`
- `dca_checkin`
- `watchlist`
- `signal_history`
- `notification_log`
- 用户级 `system_config`

所有原唯一约束必须纳入用户维度，例如：

```text
portfolio              UNIQUE(user_id, code)
investment_plan        UNIQUE(user_id, code)
investment_budget      UNIQUE(user_id, period)
plan_execution         UNIQUE(user_id, code, scheduled_date)
watchlist              UNIQUE(user_id, code)
asset_allocation       UNIQUE(user_id, code)
```

外键关联需要同时校验归属，不能让用户 A 将交易关联到用户 B 的 `plan_execution`。

## 4. 新增认证数据模型

### 4.1 users

```sql
CREATE TABLE users (
    id BIGINT PRIMARY KEY AUTO_INCREMENT COMMENT '用户ID',
    username VARCHAR(64) NOT NULL UNIQUE COMMENT '登录账号',
    email VARCHAR(255) NULL UNIQUE COMMENT '邮箱',
    password_hash VARCHAR(255) NOT NULL COMMENT '密码哈希',
    display_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '显示名称',
    status VARCHAR(20) NOT NULL DEFAULT 'active' COMMENT 'active/disabled',
    timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Shanghai' COMMENT '用户时区',
    created_at DATETIME NOT NULL COMMENT '创建时间',
    updated_at DATETIME NULL COMMENT '更新时间',
    last_login_at DATETIME NULL COMMENT '最后登录时间'
) COMMENT='ETF Keep 用户';
```

当前服务使用带随机盐和高迭代次数的 PBKDF2-HMAC-SHA256，不保存明文或可逆密码。

### 4.2 user_sessions

```sql
CREATE TABLE user_sessions (
    id BIGINT PRIMARY KEY AUTO_INCREMENT COMMENT '会话ID',
    user_id BIGINT NOT NULL COMMENT '用户ID',
    refresh_token_hash VARCHAR(255) NOT NULL UNIQUE COMMENT '刷新令牌哈希',
    device_id VARCHAR(128) NULL COMMENT '客户端设备标识',
    expires_at DATETIME NOT NULL COMMENT '过期时间',
    revoked_at DATETIME NULL COMMENT '撤销时间',
    created_at DATETIME NOT NULL COMMENT '创建时间',
    last_used_at DATETIME NULL COMMENT '最后使用时间',
    FOREIGN KEY (user_id) REFERENCES users(id)
) COMMENT='用户登录会话';
```

### 4.3 user_devices

用于后续 APNs：

```sql
CREATE TABLE user_devices (
    id BIGINT PRIMARY KEY AUTO_INCREMENT COMMENT '设备ID',
    user_id BIGINT NOT NULL COMMENT '用户ID',
    platform VARCHAR(20) NOT NULL DEFAULT 'ios' COMMENT '客户端平台',
    device_token VARCHAR(255) NOT NULL COMMENT 'APNs设备令牌',
    environment VARCHAR(20) NOT NULL COMMENT 'sandbox/production',
    enabled BOOLEAN NOT NULL DEFAULT TRUE COMMENT '是否启用推送',
    updated_at DATETIME NOT NULL COMMENT '更新时间',
    UNIQUE(user_id, device_token),
    FOREIGN KEY (user_id) REFERENCES users(id)
) COMMENT='用户推送设备';
```

## 5. API 版本与认证

### 5.0 当前实现状态（2026-08-04）

已实现：

- `/api/v1/auth/login|refresh|logout`
- `/api/v1/me`、资料修改和密码修改
- JWT Access Token（15分钟）与轮换 Refresh Token（30天）
- JWT 包含 `sub`、`sid`、`iat`、`exp`
- APNs 设备登记、删除和通知偏好
- 本文第7节全部业务接口的 `/api/v1` 版本
- 统一错误字段 `code/detail/request_id` 和响应头 `X-Request-ID`
- AI教练接口占位（未实现分析能力）

当前仅开放迁移生成的 `admin` 账号。虽然旧私有数据已经填充 `user_id`，Repository
层的复合唯一约束和逐用户过滤尚未完成，因此在完成第10节改造前不得创建第二个账号。

### 5.1 Base URL

多用户版本使用：

```text
https://example.com/api/v1
```

当前 `/api/*` 暂时保留兼容，但 iOS 正式版只调用 `/api/v1/*`。

### 5.2 登录流程

#### 登录

```http
POST /api/v1/auth/login
Content-Type: application/json
```

```json
{
  "username": "demo",
  "password": "password",
  "device_id": "ios-installation-id"
}
```

返回：

```json
{
  "access_token": "...",
  "refresh_token": "...",
  "token_type": "bearer",
  "expires_in": 900,
  "user": {
    "id": 1,
    "username": "demo",
    "display_name": "Demo"
  }
}
```

#### 刷新 Access Token

```http
POST /api/v1/auth/refresh
```

```json
{"refresh_token":"..."}
```

#### 退出当前设备

```http
POST /api/v1/auth/logout
Authorization: Bearer <access_token>
```

#### 当前用户

```http
GET /api/v1/me
Authorization: Bearer <access_token>
```

### 5.3 Token 策略

- Access Token：JWT，建议15分钟有效
- Refresh Token：随机不可预测字符串，建议30天有效
- 数据库只保存 Refresh Token 哈希
- Refresh Token 每次使用后轮换
- 修改密码、禁用用户时撤销全部会话
- iOS 将 Token 存入 Keychain
- JWT 至少包含 `sub`、`session_id`、`exp`、`iat`

### 5.4 网页兼容入口

当前 `/api/*` 与 `/api/v1/*` 都使用 Bearer Token。前者保留给现有 Vue 网页，后者是
iOS 正式契约。共享 `X-Access-Token` 已退出运行时认证，不应在新客户端实现。

## 6. 通用约定

- 日期：`YYYY-MM-DD`
- 月份：`YYYY-MM`
- 金额：JSON number，人民币元
- 目标权重：`0~1`
- 已经计算的百分数：字段文档明确标注，客户端不得重复乘100
- 行情字段允许为 `null`
- 所有列表默认只返回当前用户数据

错误结构：

```json
{
  "code": "PLAN_NOT_FOUND",
  "detail": "该计划不存在",
  "request_id": "..."
}
```

状态码：

- `200/201`：成功
- `400`：业务校验失败
- `401`：未登录或令牌失效
- `403`：账号被禁用或无权限
- `404`：资源不存在（也用于隐藏其他用户资源）
- `409`：唯一约束冲突
- `422`：请求格式错误
- `429`：请求过于频繁
- `500/502/503`：服务端或数据源异常

## 7. iOS Phase 1 业务 API

以下路径均以 `/api/v1` 为前缀，并自动限定当前用户。

### 7.1 今日陪伴

```http
GET /dashboard
```

一次返回当前用户的：

- `asset`
- `cash`
- `cash_plan`
- `funding_status`
- `today_plan`
- `investment_guide`
- `investment_status`
- `signals`
- `wealth_glance`

公共市场状态可共享缓存，用户资产、计划和建议必须按当前用户生成。

手动扫描：

```http
POST /scan?notify=false
```

普通用户只能刷新自己的关注标的。服务端应合并公共行情抓取，避免多个用户同时触发重复下载。

### 7.2 资产与现金

```http
GET  /positions
GET  /cash?start=2026-08-01&end=2026-08-31
POST /cash
GET  /snapshots?limit=180
GET  /asset-allocation
PUT  /asset-allocation
PUT  /asset-allocation/cash
```

记录现金请求：

```json
{
  "action": "deposit",
  "amount": 20000,
  "date": "2026-08-04",
  "note": "本月转入"
}
```

`action`：`deposit | income | transfer_in | withdraw`。

### 7.3 交易

```http
GET   /trades?code=510300&limit=200
POST  /trades
PATCH /trades/{trade_id}/plan-execution
POST  /positions/{code}/sync
```

交易请求：

```json
{
  "code": "510300",
  "action": "buy",
  "shares": 500,
  "price": 4.65,
  "fee": 1,
  "date": "2026-08-04",
  "note": "本周定投",
  "plan_execution_id": 123,
  "execution_type": "scheduled_dca"
}
```

`execution_type`：

- `scheduled_dca`
- `enhanced_dca`
- `manual_buy`
- `rebalance`
- `sell`
- `unclassified`

服务端必须验证交易、执行实例和当前用户一致。

### 7.4 投资计划和执行实例

```http
GET /plans
PUT /plans
GET /plan-executions?start=&end=&code=&status=
```

执行实例仍是计划完成事实中心。一次计划关联多笔交易只能算一个完成周期。

### 7.5 投资账户入金计划

产品文案使用“入金计划”，数据库可暂时保留 `investment_budget` 名称。

```http
GET /investment-budget?period=2026-08
GET /investment-budgets?limit=24
PUT /investment-budget
```

入金计划不是 ETF 买入上限。

### 7.6 关注与机会

```http
GET    /watchlist
POST   /watchlist
DELETE /watchlist/{code}
POST   /watchlist/{code}/initialize?days=365
GET    /range-metrics?code=588000
GET    /premium-history?code=513100&days=365
GET    /market-state
GET    /signals?limit=100
PATCH  /signals/{signal_id}/ack
```

公共行情数据可以复用，但关注列表、信号已读和最终建议属于当前用户。

关注列表必须分别返回：

- `position_52w_pct`：52周高低区间位置
- `position_zone`：区间状态
- `pct_from_high`：距52周高点回撤
- `drawdown_52w_status`：回撤状态

### 7.7 投资成长

```http
GET /discipline?period=ytd
GET /monthly-review?year=2026&month=8
GET /wealth-archive?history_months=12
```

投资习惯禁止使用信号查看次数。长期档案只展示事实，不预测收益。

## 8. 用户与设备 API

### 8.1 用户资料

```http
GET   /me
PATCH /me
PUT   /me/password
```

### 8.2 APNs 设备

```http
POST   /devices
DELETE /devices/{device_id}
GET    /notification-preferences
PUT    /notification-preferences
```

每条通知必须带 `user_id`，并只发送到该用户启用的设备。Telegram Chat ID 同样应迁移为用户级配置。

## 9. AI 投资教练占位

未来接口：

```http
POST /ai/coach
GET  /ai/conversations
GET  /ai/conversations/{id}
```

客户端只传问题和可选会话 ID，不传可伪造的资产事实。服务端按当前用户读取计划、持仓、现金、回撤和溢价后组装上下文。

AI 不允许：

- 自动交易
- 修改计划
- 修改资产配置
- 承诺收益
- 读取其他用户数据

## 10. Repository 改造要求

当前 `db.*` 方法大量依赖隐式单用户上下文。多用户改造后：

```python
def get_positions(user_id: int, nonzero: bool = True): ...
def get_trades(user_id: int, code: str | None = None): ...
def get_investment_plans(user_id: int): ...
```

路由层通过依赖注入获得：

```python
current_user: User = Depends(get_current_user)
```

服务层必须显式传递 `user_id`。禁止使用全局“当前用户”变量，后台调度任务也必须明确遍历用户。

公共市场查询不传 `user_id`；用户建议服务同时接收 `user_id` 和公共行情事实。

## 11. 后台任务改造

定时任务拆成两段：

1. 公共行情扫描：对所有用户关注代码取并集，每个代码只抓取一次。
2. 用户建议生成：按用户读取计划、仓位、现金和规则，分别生成信号及通知。

```text
全部启用用户
  ↓ 汇总关注代码并去重
公共行情扫描
  ↓
逐用户生成建议
  ↓
写入该用户 signal_history
  ↓
Telegram/APNs 用户级发送
```

## 12. 旧数据迁移

### 12.1 必须创建首个用户

迁移旧数据时不能只增加 `user_id` 字段。迁移工具必须先创建一个首个管理员用户，并把现有单用户数据全部归属该用户。

账号信息通过迁移命令参数或环境变量传入：

```text
ETF_INITIAL_USERNAME
ETF_INITIAL_PASSWORD
ETF_INITIAL_DISPLAY_NAME
```

当前开发默认账号为 `admin/admin`，只用于首次内网启动。生产部署必须通过
`ETF_INITIAL_PASSWORD` 覆盖并在首次登录后修改。迁移工具使用带随机盐和高迭代次数的
PBKDF2-HMAC-SHA256，只保存不可逆摘要；日志和迁移报告不能输出密码或密码摘要。

### 12.2 推荐迁移命令

```bash
ETF_INITIAL_USERNAME=admin \
ETF_INITIAL_PASSWORD='从安全输入提供' \
ETF_INITIAL_DISPLAY_NAME='管理员' \
python -m monitor.migrate_single_user_to_multi_user --dry-run

ETF_INITIAL_USERNAME=admin \
ETF_INITIAL_PASSWORD='从安全输入提供' \
ETF_INITIAL_DISPLAY_NAME='管理员' \
python -m monitor.migrate_single_user_to_multi_user --apply
```

更安全的实现可以通过交互式 `getpass()` 输入密码，避免密码进入 Shell 历史。

### 12.3 迁移顺序

迁移应在维护窗口内执行，并保持一个数据库事务：

1. 备份数据库并记录迁移前各表数量、金额合计。
2. 创建 `users`、`user_sessions` 等认证表。
3. 按传入账号创建首个 `active` 管理员用户并取得 `initial_user_id`。
4. 给所有用户私有表增加可空 `user_id`。
5. 执行 `UPDATE ... SET user_id=:initial_user_id WHERE user_id IS NULL`。
6. 检查所有私有记录均已获得同一个有效用户归属。
7. 重建包含 `user_id` 的唯一约束和查询索引。
8. 增加 `users(id)` 外键。
9. 将私有表 `user_id` 改为 `NOT NULL`。
10. 校验迁移前后记录数、现金余额、持仓、交易金额和计划执行统计。
11. 提交事务并输出不含敏感信息的迁移报告。
12. 开启 `/api/v1` 多用户接口。
13. 使用初始账号登录，验证 Dashboard 与迁移前一致。
14. iOS 完成切换后关闭公网共享 Token 接口。

### 12.4 需要填充 user_id 的旧表

```text
trade_logs
position_sync_logs
portfolio
account_funds
portfolio_snapshots
asset_allocation
cash_plan
strategy_config
investment_plan
investment_budget
plan_execution
dca_checkin
watchlist
signal_history
notification_log
用户级 system_config
```

公共行情表不得填充初始用户 ID，否则以后每增加用户都会重复存储相同行情。

### 12.5 幂等和异常处理

- 用户名不存在：创建首个用户。
- 用户名已存在且这是迁移重试：复用该用户，但必须验证账号状态为 `active`。
- 用户名已存在且已有其他用户业务数据：停止迁移，要求显式指定目标用户，不能猜测归属。
- 私有表存在非空但无效的 `user_id`：停止迁移。
- 任一表回填或校验失败：回滚整个事务。
- 重复执行 `--apply`：不能重复创建用户，也不能改变已经正确归属的数据。

迁移工具可以额外支持：

```text
--existing-user-id <id>
```

用于已经提前创建账号的情况。使用该参数时不再接收初始密码，但必须确认目标用户存在且启用。

### 12.6 迁移验收报告

报告至少包含：

- 初始用户名和 `user_id`
- 每张私有表迁移前记录数
- 回填 `user_id` 的记录数
- 迁移后空 `user_id` 数量（必须为0）
- 无效外键数量（必须为0）
- 交易金额、现金余额和持仓数量迁移前后对比
- 唯一索引和外键创建结果
- `/api/v1/me` 与 `/api/v1/dashboard` 验证结果

迁移必须提供 dry-run、备份、校验报告和可回滚方案。

## 13. 开发顺序

### Phase A：身份与隔离

- users、sessions
- 密码哈希
- JWT/Refresh Token
- 当前用户依赖
- 私有表增加 user_id
- 创建首个管理员账号并将旧数据全部归属该用户
- Repository 隔离测试

### Phase B：业务接口 v1

- Dashboard
- 持仓/现金/交易
- 计划/执行实例
- 关注/信号
- 复盘/档案

### Phase C：后台任务与通知

- 公共行情去重扫描
- 用户级建议
- Telegram 用户级配置
- APNs 设备注册

### Phase D：AI 占位之后再实现

- AI 教练接口
- 会话存储
- 数据引用与安全边界

## 14. 多用户验收测试

至少覆盖：

1. 用户 A 无法读取用户 B 的交易、现金、计划和持仓。
2. 猜测其他用户资源 ID 返回404。
3. 用户 A 的交易不能关联用户 B 的执行实例。
4. 相同 ETF 的公共行情只保存一份。
5. 相同 ETF 对不同用户生成不同仓位与现金建议。
6. 用户 A 标记信号已读不影响用户 B。
7. 禁用用户立即失去访问权限。
8. Refresh Token 撤销和轮换生效。
9. 旧数据全部属于默认管理员用户且金额一致。
10. 后台通知不会发错用户。
11. 日志不包含密码、Token 和完整资产隐私。
12. 所有私有查询均包含用户范围条件。
