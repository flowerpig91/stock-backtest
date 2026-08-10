# ETF Keep / stock-backtest

ETF Keep 是面向长期 ETF 投资的后端、Web 管理端与分析回测工具。系统围绕关注标的、投资计划、计划执行、交易、持仓、现金、市场观察和复盘形成闭环。

本文档是开发与维护入口。接口的精确字段以运行时 OpenAPI `/docs` 为准，部署参数见 [docs/deployment.md](docs/deployment.md)，iOS 对接说明见 [docs/ios_backend_api.md](docs/ios_backend_api.md)。

## 1. 技术栈

| 层次 | 技术 |
|---|---|
| HTTP API | FastAPI、Pydantic |
| 数据库 | MySQL、SQLAlchemy 2、PyMySQL |
| 可选加速层 | Redis（最新行情缓存、分布式锁、任务队列能力） |
| 定时任务 | APScheduler |
| 行情数据 | AkShare、BaoStock、yfinance |
| Web 前端 | Vue 3、TypeScript、Vite、Element Plus、ECharts |
| 通知 | Telegram Bot API |
| 测试 | Python `unittest` |

数据库只支持 MySQL。项目不包含 SQLite、本地 `.db` 文件或数据库自动降级逻辑。

## 2. 快速启动

### 2.1 后端

要求 Python 3.10+ 和 MySQL 8.x。

```bash
cd stock-backtest
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

export DATABASE_URL='mysql+pymysql://user:password@127.0.0.1:3306/stock?charset=utf8mb4'
export ETF_INITIAL_USERNAME='admin'
export ETF_INITIAL_PASSWORD='change_me'
export ETF_JWT_SECRET='change_me_to_a_long_random_value'
export ETF_EMAIL_VERIFICATION_CODE='1234'  # 开发阶段固定验证码，接入邮件后替换

# 可选；不配置时保持 MySQL-only 运行，Redis故障不会阻断主流程
export REDIS_URL='redis://127.0.0.1:6379'
export REDIS_DB='0'
export REDIS_KEY_PREFIX='etf-keep'
export REDIS_QUOTE_TTL_SECONDS='900'

uvicorn web.main:app --reload --host 127.0.0.1 --port 8000
```

启动后：

- API 文档：`http://127.0.0.1:8000/docs`
- 健康检查：`GET /api/health`
- Web 页面：构建前端后访问后端根地址

应用 lifespan 会调用 `db.init_db()`，通过 SQLAlchemy 幂等创建表、写入系统级策略默认值并初始化首个用户。启动过程不会写入默认 ETF、用户关注或投资计划，这些数据以 MySQL 中的用户数据为唯一来源。

Redis 是可选加速层，不是行情事实来源。`REDIS_DB` 用于选择 Redis logical database，默认 `0`，并覆盖 `REDIS_URL` 中可能携带的 `/db`。扫描会把最新 ETF quote/IOPV 写入短 TTL 缓存；业务读取缓存未命中时只回源 MySQL，不直接访问外部行情 Provider。`CacheService`、`DistributedLock`、`JobQueue` 是独立接口，当前可由 Redis 实现，未配置或连接失败时分别降级为无缓存、进程内锁和进程内队列。

当前阶段3A只支持一个 Scheduler / Market Data Worker 实例：事实写入、批次完成和任务完成使用同一 MySQL 事务。Web 多进程部署时，除一个指定进程外均必须设置 `ETF_DISABLE_SCHEDULER=1`。`MARKET_DATA_RUNNING_TIMEOUT_SECONDS` 控制单 Worker 崩溃后的任务恢复超时，默认 1800 秒。多实例的原子领取、租约/心跳、全局限流、死信和 Outbox 作为阶段3B/3C TODO，完成前不得同时运行多个 Worker。

### 2.2 Web 前端

```bash
cd frontend
npm install
npm run dev
```

开发服务器默认把 `/api` 代理到 `127.0.0.1:8000`。生产构建：

```bash
npm run build
```

`web/main.py` 会挂载 `frontend/dist`，不需要单独运行前端服务。

### 2.3 命令行任务

```bash
python monitor.py                         # 扫描关注标的并输出摘要
python monitor.py --no-record             # 扫描但不写 MySQL
python monitor.py --codes 510300 513050   # 只扫描指定标的
python monitor.py --overnight             # 更新隔夜外盘参考
python monitor.py --review 2026-07        # 指定月份复盘
python monitor.py --wealth --years 20     # 长期财富测算
python monitor.py --schedule              # 常驻定时任务
python monitor.py --sync-daily 513100 --market CN --adjustment forward
```

`--sync-daily` 使用新的 Market Data Worker。首次按 `--sync-start` 回补，后续根据
MySQL `market_daily_bar` 的最后有效交易日只抓增量；A股前复权默认优先 BaoStock、
失败后切换 AkShare。`none`、`forward`、`backward` 必须显式选择且分别持久化。

HTTP服务和 `--schedule` 模式每隔 `MARKET_DATA_WORKER_INTERVAL_SECONDS`（默认30秒）
轮询 MySQL pending 任务。新增关注、启用计划、首次买入或同步非零持仓会自动创建
高优先级初始化任务；收盘扫描后按关注、计划、持仓的标的并集提交日线增量任务。
管理员可通过 `/api/v1/market-data/backfill` 创建回补，通过
`/api/v1/market-data/jobs` 查询状态并重试失败任务。

完整市场扫描采用“Observation Worker先采集、业务扫描后计算”：实时quote/IOPV
只写短TTL缓存并直接传递给本轮扫描；NAV写入`fund_nav_fact`；估值写入
`market_valuation_fact`。`monitor/scan.py`、Dashboard和资产计算不再调用外部行情API。
Quote、NAV、估值与日线共用`market_data_sync_job`状态机。Quote按标的创建任务、
按5分钟时间桶幂等，在Worker执行时合并成一次批量Provider请求；失败任务按
`MARKET_DATA_RETRY_BASE_SECONDS`指数退避，达到`MARKET_DATA_MAX_ATTEMPTS`后
转为最终失败。任务列表可按`data_type`筛选。

独立回测入口：

```bash
python main.py --ticker 510300
python main.py --compare 510300 513050 513100
python main.py --ticker 510300 --dca-weekly 1500
```

## 3. 项目结构

```text
stock-backtest/
├── web/
│   ├── main.py                  FastAPI 创建、生命周期、中间件、路由注册、SPA 挂载
│   ├── deps.py                  Token 和当前用户依赖
│   ├── schemas.py               HTTP 请求/响应模型
│   └── routers/
│       ├── auth.py              登录、刷新、退出和修改密码
│       ├── dashboard.py         首页聚合、市场温度、今日行动
│       ├── plans.py             计划总览、计划管理和执行实例
│       ├── positions.py         持仓、交易、资金流水、资产分析
│       ├── allocation.py        目标资产配置
│       ├── architecture.py      ETF Catalog、Portfolio、观察快照、用户状态
│       ├── watchlist.py         关注标的
│       ├── strategy.py          策略参数和现金计划
│       ├── premium.py           QDII 溢价历史
│       ├── signals.py           信号、日报和多周期位置
│       ├── budgets.py           月度投资预算
│       ├── review.py            月度复盘
│       ├── discipline.py        投资纪律
│       ├── wealth.py            财富规划
│       ├── wealth_archive.py    资产归档
│       └── ios.py               iOS 用户、设备和通知偏好
├── monitor/
│   ├── config.py                监控规则、任务时间、MySQL 与通知配置
│   ├── database/
│   │   ├── __init__.py          业务层唯一仓储入口
│   │   ├── models.py            Trade、Position、Snapshot 等领域数据对象
│   │   ├── orm_base.py          MySQL Engine、Session 和建表生命周期
│   │   ├── orm_models.py        SQLAlchemy 表模型
│   │   ├── orm_repository.py    仓储实现和事务边界
│   │   ├── mysql_queries.py     MySQL 参数化查询与系统级默认配置
│   │   ├── sqlalchemy_compat.py 现有查询的 SQLAlchemy 连接适配
│   │   └── user_migration.py    用户归属字段的幂等升级
│   ├── portfolio/
│   │   ├── position_service.py  交易记录重放、持仓和成本更新
│   │   └── asset_calculator.py  总资产、市值、盈亏和快照计算
│   ├── strategy/
│   │   ├── drawdown.py          回撤区间
│   │   ├── premium.py           QDII 溢价规则
│   │   ├── allocation.py        目标配置偏离
│   │   ├── cash_defense.py      现金安全状态
│   │   ├── discipline.py        执行纪律
│   │   ├── dca_plan.py          定投金额规则
│   │   └── opportunity_score.py 观察等级
│   ├── notification/            通知服务和 Telegram 适配
│   ├── services/
│   │   ├── dashboard_service.py 首页聚合与扫描入口
│   │   ├── plan_service.py      计划列表、总览、状态和执行记录
│   │   ├── asset_service.py     持仓、交易、现金与资产分析
│   │   ├── allocation_service.py 配置计算与写入编排
│   │   ├── watchlist_service.py 关注标的与初始化编排
│   │   └── errors.py            与 HTTP 无关的业务异常
│   ├── plan_execution_service.py 计划实例生成、完成和状态同步
│   ├── snapshot_service.py      机会、用户决策和 Dashboard 快照
│   ├── architecture_service.py  Portfolio、Catalog、Onboarding 等应用服务
│   ├── funding_capacity.py      月投入能力和现金覆盖周期
│   ├── monthly_review.py        月度复盘
│   ├── scan.py                  一次完整市场扫描的编排
│   ├── scheduler.py             定时任务定义
│   └── summary.py               扫描摘要
├── src/
│   ├── pipeline.py              单标的分析主流程
│   ├── data_loader.py           历史行情加载和缓存
│   ├── valuation.py             估值分析
│   ├── drawdown.py              历史回撤
│   ├── dca_backtest.py          定投回测
│   ├── scoring.py               综合评分
│   ├── report.py                报告输出
│   └── strategies/              独立回测策略
├── frontend/                    Vue 3 Web 管理端
├── tests/                       单元测试和架构契约测试
├── docs/                        API 与部署文档
├── data/                        行情和估值缓存，不是业务数据库
├── reports/                     分析报告输出
├── web/main.py                  HTTP 服务入口
├── monitor.py                   扫描、复盘、调度命令行入口
├── main.py                      分析与回测命令行入口
└── requirements.txt
```

## 4. 分层职责与调用关系

### 4.1 HTTP 请求

```text
iOS / Web
  -> web.main 中间件
       生成 X-Request-ID
       统一 HTTP / 参数校验错误
  -> web.deps
       校验 Bearer Token
       注入当前用户
  -> web.routers
       校验输入
       调用 Service / Repository
       组装响应
  -> monitor.services / monitor.*_service / monitor.portfolio / monitor.strategy
       业务编排和规则计算
  -> monitor.database
       统一数据访问
  -> MySQL
```

路由层不得创建数据库连接，也不得复制机会、现金或计划计算规则。

### 4.2 数据访问

```text
业务服务
  -> monitor.database.__init__       稳定公开 API
  -> orm_repository                  ORM 查询、事务
  -> mysql_queries                   参数化查询
  -> sqlalchemy_compat               绑定参数和 MySQL 方言转换
  -> orm_base                        Engine / Session
  -> orm_models                      表结构
  -> MySQL
```

新增数据库能力时：

1. 先在 `orm_models.py` 定义或调整表模型。
2. 优先在 `orm_repository.py` 使用 SQLAlchemy ORM 实现。
3. 只有需要复用现有参数化查询时才修改 `mysql_queries.py`。
4. 在 `database/__init__.py` 显式导出稳定仓储方法。
5. Service 和 Router 只依赖 `monitor.database`，不依赖具体实现文件。

### 4.3 写事务

所有 `POST`、`PUT`、`PATCH`、`DELETE` 写接口使用
`monitor.database.orm_base.transactional` 建立事务边界。Service 内部调用的 ORM
Session 和 `mysql_queries` 参数化查询会复用同一 Session/Connection；嵌套调用不会
提前提交。

以记录交易为例，以下操作必须原子完成：

```text
trade_logs
  + account_funds
  + portfolio
  + plan_execution / investment_budget（有关联计划时）
  + dashboard snapshot invalidation
```

任意一步抛出异常，外层事务统一 rollback。不要在 Repository 方法中捕获并吞掉
数据库异常，也不要在一个写 Service 中手工创建多个独立 Engine/Session。

### 4.3 Model 分类

| 类型 | 文件 | 用途 |
|---|---|---|
| API Schema | `web/schemas.py` | 请求校验、响应契约 |
| 登录用户模型 | `monitor/database/orm_models.py` | 数据库持久化 |
| 领域数据对象 | `monitor/database/models.py` | TradeLog、Position、PortfolioSnapshot 等服务参数 |
| ORM 表模型 | `monitor/database/orm_models.py` | MySQL 表、索引、唯一约束 |
| 策略结果 | `monitor/strategy/*.py` | 内存计算结果，通常使用 dict 返回给编排层 |

ORM 对象不应直接暴露给客户端，必须由 Schema 或 Router 转换。

## 5. 主要路由

除健康检查和登录相关接口外，业务接口需要：

```http
Authorization: Bearer <access_token>
X-Request-ID: <optional-client-request-id>
```

系统兼容 `/api` 与 `/api/v1`，客户端新开发统一使用 `/api/v1`。

| 模块 | Method / Path | 说明 |
|---|---|---|
| Health | `GET /api/health` | 无鉴权健康检查 |
| Auth | `POST /api/v1/auth/login` | 登录 |
| Auth | `POST /api/v1/auth/refresh` | 刷新令牌 |
| Auth | `POST /api/v1/auth/logout` | 撤销会话 |
| Dashboard | `GET /api/v1/dashboard` | 首页聚合 |
| Dashboard | `POST /api/v1/scan` | 手动触发扫描 |
| Plan | `GET /api/v1/plans/overview` | 计划总览 |
| Plan | `GET/PUT /api/v1/plans` | 查询或保存计划 |
| Plan | `PATCH /api/v1/plans/{code}/status` | 暂停或恢复 |
| Plan | `DELETE /api/v1/plans/{code}` | 删除计划 |
| Plan | `GET /api/v1/plan-executions` | 计划执行记录 |
| Asset | `GET /api/v1/positions` | 当前持仓 |
| Asset | `GET /api/v1/asset-analytics` | 资产表现与分布 |
| Asset | `POST/GET /api/v1/trades` | 记录或查询交易 |
| Asset | `GET /api/v1/trades/paged` | 分页交易记录 |
| Asset | `POST/GET /api/v1/cash` | 资金变动和余额 |
| Asset | `GET /api/v1/cash-flows` | 分页资金流水 |
| Watchlist | `GET/POST /api/v1/watchlist` | 查询或新增关注 |
| Watchlist | `DELETE /api/v1/watchlist/{code}` | 删除关注 |
| Portfolio | `GET /api/v1/portfolio` | 长期组合 |
| Portfolio | `PUT /api/v1/portfolio/allocation` | 调整目标配置 |
| Observation | `GET /api/v1/opportunities` | 市场观察列表 |
| Observation | `GET /api/v1/observations/{code}` | 观察详情 |
| Observation | `GET /api/v1/opportunities/history` | 历史机会快照 |
| Allocation | `GET/PUT /api/v1/asset-allocation` | 资产目标配置 |
| Capacity | `PUT /api/v1/investment-capacity` | 每月持续投入能力 |
| Onboarding | `GET /api/v1/onboarding/steps` | 首次使用步骤状态 |
| User | `GET /api/v1/user/status` | 投资阶段、现金和执行状态 |
| Premium | `GET /api/v1/premium-history` | QDII 溢价历史 |
| Signal | `GET /api/v1/range-metrics` | 多周期价格位置 |
| Review | `GET /api/v1/monthly-review` | 月度复盘 |

完整路由由 `web/main.py` 注册，新增路由文件后必须在那里显式 include。

## 6. 核心业务逻辑

### 6.1 关注、计划、交易与持仓

```text
ETF 基础信息
  -> Watchlist（用户想观察）
  -> Investment Plan（用户如何投入）
  -> Plan Execution（某次应执行的计划）
  -> Trade Log（真实交易事实）
  -> Position（根据交易事实计算的当前持仓）
```

约束：

- 关注不等于计划，也不等于持仓。
- 持仓可以没有计划。
- 删除关注不能删除计划、交易或持仓。
- `trade_logs` 是交易事实来源。
- `portfolio` 是派生持仓状态，不是交易事实。
- 关联了 `plan_execution_id` 的交易才会完成对应计划实例。

### 6.2 记录投资行为

```text
POST /trades
  -> position_service.record_trade
  -> 写入 trade_logs
  -> 根据全部交易重算持仓和平均成本
  -> 写入买入/卖出现金流水
  -> 如有关联计划，更新 plan_execution.actual_amount/status
  -> 后续 Dashboard 与资产接口读取最新事实
```

交易、持仓和现金必须在同一业务流程中更新，不能由客户端分别调用三个接口拼接。

### 6.3 首页今日行动

```text
investment_plan
  -> plan_execution_service 生成当期实例
  -> 交易记录更新实例完成状态
  -> dashboard 路由聚合今日待执行/已完成计划
  -> snapshot_service 提供机会和用户决策快照
  -> 返回今日行动、市场状态、观察摘要和未来计划
```

当天有计划时展示具体任务；无计划时展示无需操作。客户端不自行推导计划日期和行动结论。

### 6.4 市场扫描与观察

```text
APScheduler / POST /scan
  -> scan.run_scan
  -> fetch 获取价格、IOPV 和历史区间
  -> strategy.drawdown / premium / allocation / cash_defense
  -> 保存价格、溢价、区间指标和信号
  -> snapshot_service 生成机会与 Dashboard 快照
  -> notification 按等级和时段降噪推送
```

价格位置与回撤是两个概念：

- `position_pct`：当前价格在周期高低点区间的位置。
- `pct_from_high`：当前价格距离周期最高点的跌幅。

不要在前端或新 Service 中把两个字段合并成一个“区域”值。

### 6.5 资产与现金

```text
trade_logs + account_funds + 最新价格
  -> asset_calculator
  -> 持仓市值、成本、浮动盈亏
  -> 现金余额、现金比例
  -> 资产总额和资产快照
```

月投入能力由 `funding_capacity.py` 计算，综合启用计划的月度折算金额、用户配置的持续投入能力和可用现金，返回投资压力与现金覆盖周期。计算逻辑必须留在服务层。

## 7. 数据库维护

- 数据库地址只从 `DATABASE_URL` 或 `monitor/config.py` 的 MySQL 默认配置读取。
- `orm_base.get_engine()` 会拒绝非 MySQL URL。
- 表结构以 `monitor/database/orm_models.py` 为准。
- ETF、关注列表和投资计划均由数据库及对应 API 管理；不得在 `monitor/config.py` 中恢复静态关注列表，也不得在应用启动时补写用户业务数据。
- 应用不备份 MySQL；生产使用 `mysqldump`、云快照或运维备份。
- 不要把密码、Token 或生产连接串提交到仓库。
- 修改表结构后需要验证旧数据兼容和应用启动的幂等性。

## 8. 开发约定

### 新增接口

1. 在对应 `web/routers/*.py` 增加路由。
2. 在 `web/schemas.py` 增加请求/响应 Schema。
3. 业务计算放 Service 或 Strategy，不放 Router。
4. 数据访问通过 `monitor.database`。
5. 新路由模块在 `web/main.py` 注册。
6. 更新测试，并确认 `/docs` 契约正确。

### 新增投资规则

1. 规则实现放 `monitor/strategy/`。
2. 输入应是事实数据，输出应可解释。
3. 阈值优先放 `strategy_config`，不要散落硬编码。
4. 历史结论保存 `strategy_version`，避免规则升级污染复盘。
5. 禁止预测未来收益或把观察等级表达为买卖承诺。

### 错误和日志

- API 错误由 `web/main.py` 统一转换，响应包含 `code`、`detail` 和 `request_id`。
- 客户端可传 `X-Request-ID`；未传时服务端生成。
- 使用标准 `logging`，不要用 `print` 输出服务端业务日志。
- 日志默认写入 `logs/etf-keep.log` 并按天轮转。

## 9. 测试与检查

```bash
# 编译检查
python3 -m compileall -q monitor web src tests

# 全部单元测试
.venv/bin/python -m unittest discover -s tests -p 'test_*.py'

# 启动导入检查
.venv/bin/python -c 'from web.main import app; print(app.title, app.version)'

# 查看当前全部 API
.venv/bin/python -c 'from web.main import app; print("\n".join(sorted(app.openapi()["paths"])))'
```

单元测试不得依赖本地数据库文件。数据库集成测试应使用隔离的 MySQL schema，并通过显式环境变量开启。

## 10. 部署

常规服务入口：

```bash
uvicorn web.main:app --host 0.0.0.0 --port 8000
```

生产环境至少配置：

- `DATABASE_URL`
- `ETF_INITIAL_USERNAME`
- `ETF_INITIAL_PASSWORD`
- `ETF_JWT_SECRET`
- `TELEGRAM_BOT_TOKEN`（启用通知时）
- `TELEGRAM_CHAT_ID`（启用通知时）

如需关闭 Web 进程中的定时任务，设置：

```bash
export ETF_DISABLE_SCHEDULER=1
```

详细 systemd、前端构建、日志和备份说明见 [docs/deployment.md](docs/deployment.md)。

---

本项目用于长期投资计划、执行和复盘管理，不提供交易执行，也不构成投资建议。
