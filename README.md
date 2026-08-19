# ETF Keep

ETF Keep 是一个面向长期 ETF 投资者的开源记录与纪律管理工具。它将关注标的、定投计划、计划执行、交易、持仓、现金和市场观察放在同一套数据模型中，并提供 Web、iOS 所需的统一 API。

> 本项目仅用于投资记录、数据分析与软件学习，不构成投资建议，也不会连接券商自动交易。

## 主要能力

- 邮箱验证码注册与登录，用户数据按 `user_id` 隔离
- ETF 关注、定投计划与执行记录
- 买卖交易、现金流水、持仓投影与累计盈亏
- 长期组合目标与资金规划
- ETF 行情、净值、溢价和市场位置观察
- 通知消息、Telegram/APNS 可选投递
- FastAPI + Vue 3 Web 管理端，iOS 复用同一组 API
- APScheduler 定时扫描，Redis 可选加速

## 技术栈

- Python 3.10+
- FastAPI、SQLAlchemy 2、PyMySQL、APScheduler
- MySQL 8.0+
- Redis 5+（可选）
- Vue 3、TypeScript、Vite、Element Plus、ECharts

## 项目结构

```text
monitor/                 领域服务、调度、市场数据与数据库访问
monitor/database/        SQLAlchemy 模型及 Repository
web/                     FastAPI 应用、认证和 API 路由
frontend/                Vue Web 客户端
src/                     回测与市场分析模块
tests/                   后端自动化测试
scripts/                 运维与结构生成脚本
sql/init.sql             全新安装的 MySQL 初始化结构
```

运行时生成的 `data/`、`logs/`、`reports/` 和 `frontend/dist/` 已被 Git 忽略，不属于源码发布内容。

## 本地启动

### 1. 准备 MySQL

先用具有建库和创建用户权限的账号导入结构：

```bash
mysql -u root -p < sql/init.sql
```

初始化文件会创建本地开发应用账号：

```text
用户名：etf_keep
密码：etf_keep
```

该账号允许从任意主机连接，便于本机或 Docker 开发，不能直接用于生产环境。
生产部署请生成自定义 SQL，使用强密码并配合防火墙限制数据库访问：

```bash
python scripts/generate_init_sql.py \
  --app-user etf_keep \
  --app-password '请替换为强密码'
mysql -u root -p < sql/init.sql
```

`sql/init.sql` 面向全新数据库，来源是当前 SQLAlchemy ORM。它不会导入用户、交易或行情数据，也不能替代已有生产库的增量 migration。

模型变化后重新生成：

```bash
python scripts/generate_init_sql.py
```

### 2. 配置后端

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

编辑 `.env`，至少设置：

```dotenv
DATABASE_URL=mysql+pymysql://etf_keep:etf_keep@127.0.0.1:3306/stock?charset=utf8mb4
ETF_JWT_SECRET=请替换为随机长字符串
ETF_EMAIL_VERIFICATION_CODE=1234
```

生成 JWT 密钥可使用：

```bash
openssl rand -hex 32
```

加载环境变量并启动：

```bash
set -a
source .env
set +a
uvicorn web.main:app --host 127.0.0.1 --port 8000
```

打开：

- Web：<http://127.0.0.1:8000>
- OpenAPI：<http://127.0.0.1:8000/docs>
- 健康检查：<http://127.0.0.1:8000/api/v1/health>

当前邮箱验证模块是 MVP 固定验证码实现，不会真正发送邮件。公开互联网部署前必须接入邮件服务，并移除固定验证码流程。

### 3. 构建 Web

```bash
cd frontend
npm ci
npm run build
cd ..
```

后端启动时会自动托管 `frontend/dist`。前端开发模式和代理配置见 [frontend/README.md](frontend/README.md)。

## 测试

```bash
python -m unittest discover -s tests -p 'test_*.py'
cd frontend && npm ci && npm run build
```

测试默认不应连接或修改生产数据库。涉及数据库的集成检查必须显式提供测试库 URL。

## 部署与更新

建议使用 Nginx/Caddy 终止 HTTPS，并由 systemd、Docker Compose 或其他进程管理器启动 Uvicorn。生产环境必须：

- 使用独立、最小权限的 MySQL 用户和强密码
- 设置随机的 `ETF_JWT_SECRET`
- 不把 `.env`、APNS 私钥、Telegram Token 提交到 Git
- 只在一个实例运行调度器；其他实例设置 `ETF_DISABLE_SCHEDULER=1`
- 接入真实邮箱验证码服务
- 定期备份 MySQL

常规代码更新流程：

```bash
git pull --ff-only
source .venv/bin/activate
pip install -r requirements.txt
cd frontend && npm ci && npm run build && cd ..
sudo systemctl restart etf-keep
```

更新已有数据库前请先备份，并执行对应版本的增量 migration；不要用 `sql/init.sql` 覆盖生产库。

## 安全说明

- 所有用户业务查询必须使用当前登录用户的 `user_id`
- `trade_logs`、`account_funds` 是业务事实；持仓与统计是投影/计算结果
- API 令牌保存在客户端本地存储，生产环境必须启用 HTTPS
- 发现安全问题时请不要公开提交包含真实账号、Token 或数据库内容的 Issue

## License

[MIT](LICENSE)
