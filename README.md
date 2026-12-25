# ETF Keep

ETF Keep 是一个面向长期 ETF 投资者的开源记录与纪律管理工具。它将关注标的、定投计划、计划执行、交易、持仓、现金和市场观察放在同一套数据模型中，并提供 Web、App 所需的统一 API。

> 本项目仅用于投资记录、数据分析与软件学习，不构成投资建议，也不会连接券商自动交易。

## 主要能力

- Web 账号密码登录，并保留邮箱验证码接口供已有客户端兼容；用户数据按 `user_id` 隔离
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

## Docker 演示部署

Docker 配置都在 [docker/](docker/) 目录，详细步骤见 [docker/DEPLOY.md](docker/DEPLOY.md)。只部署后端 API + Web 页面（后端直接托管前端构建产物），**数据库使用已有的 MySQL**，并附带模拟数据用于演示。

```bash
# 1) 在已有 MySQL 中导入表结构和模拟数据
mysql -uroot -p < sql/init.sql
mysql -uroot -p < docker/mysql/02-demo-data.sql

# 2) 配置并启动
cd docker
cp .env.example .env      # 填写 DEMO_DATABASE_URL、DEMO_JWT_SECRET 等
docker compose up -d --build
```

打开 <http://localhost:8000>，使用演示账号 `demo` / `demo1234` 登录。

- 模拟数据：8 只 ETF 约 300 个交易日的行情、5 个周定投计划、近 300 笔交易与现金流水、持仓与资产快照、QDII 溢价、消息等。所有行情均为随机游走生成，不对应真实价格。
- 默认关闭后台定时任务，避免联网抓取的真实行情和模拟数据混在一起；页面上的「立即扫描」同理，演示时不必点。需要真实同步时设 `DEMO_DISABLE_SCHEDULER=0`。
- 模拟数据日期以生成当天为终点，放久了用 `python scripts/generate_demo_sql.py` 重新生成并重新导入。
- 对外提供服务前请按 DEPLOY.md 的「安全清单」更换密钥、验证码和数据库密码。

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
ETF_INITIAL_USERNAME=admin
ETF_INITIAL_PASSWORD=请替换为强密码
ETF_EMAIL_VERIFICATION_CODE=1234
```

生成 JWT 密钥可使用：

```bash
openssl rand -hex 32
```

后端会自动读取项目根目录的 `.env`，可以直接启动：

```bash
uvicorn web.main:app --host 127.0.0.1 --port 8000
```

系统或容器已经注入的环境变量优先于 `.env`，不会被文件配置覆盖。

打开：

- Web：<http://127.0.0.1:8000>
- OpenAPI：<http://127.0.0.1:8000/docs>
- 健康检查：<http://127.0.0.1:8000/api/v1/health>

当前邮箱验证模块是 MVP 固定验证码实现，不会真正发送邮件。公开互联网部署前必须接入邮件服务，并移除固定验证码流程。

Web 管理端使用 `ETF_INITIAL_USERNAME` / `ETF_INITIAL_PASSWORD` 登录。这两个参数只在首次创建账号，或从旧的纯邮箱认证数据库补齐首个账号时生效；重启服务不会覆盖数据库内已有密码。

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

## License

[MIT](LICENSE)


source venv/bin/activate
