# ETF Keep Docker 部署说明

本目录提供后端 API + Web 页面的 Docker Compose 配置，并附带模拟数据，用于演示。后端会托管前端构建产物，所以只有一个 `app` 容器。**数据库使用服务器上已有的 MySQL**，本配置不包含 MySQL 容器。

```text
docker/
├── Dockerfile              前端构建 + 后端运行的多阶段镜像
├── docker-compose.yml      服务编排（只有 app）
├── .env.example            可调参数模板，复制为 .env 使用
├── mysql/02-demo-data.sql  模拟数据（由 scripts/generate_demo_sql.py 生成）
└── DEPLOY.md               本文
```

> 这是**演示环境**：数据是虚构的，默认密码和密钥是公开的。对外提供服务前，请完成下文「安全清单」。

## 1. 前提条件

- Linux 服务器（x86_64 或 arm64），2 核 2GB 内存以上；首次构建需要联网，约 1–2GB 磁盘
- Docker 24+ 与 Docker Compose v2（`docker compose version` 能输出版本）
- 服务器上已有 **MySQL 8.0+**，并且你有建库、建用户的权限（如 root）
- 开放端口：访问 Web 的端口（默认 8000，配了反向代理则是 80/443）

## 2. 准备数据库

在服务器已有的 MySQL 里导入两个 SQL（在仓库根目录执行）：

```bash
mysql -uroot -p < sql/init.sql                   # 建库 stock、应用账号 etf_keep、全部表结构
mysql -uroot -p < docker/mysql/02-demo-data.sql  # 导入模拟数据和演示账号 demo
```

注意事项：

- **用一个全新的库。** `init.sql` 默认建名为 `stock` 的库，演示数据会直接写入其中。如果服务器上已经有同名库且有数据，会冲突或混入数据，请换库名：
  ```bash
  python3 scripts/generate_init_sql.py --database etf_demo --app-user etf_keep --app-password '强密码' --output sql/init.demo.sql
  python3 scripts/generate_demo_sql.py --database etf_demo
  mysql -uroot -p < sql/init.demo.sql
  mysql -uroot -p < docker/mysql/02-demo-data.sql
  ```
  （`generate_init_sql.py` 的参数以 `--help` 为准；注意它默认会覆盖 `sql/init.sql`，上面用 `--output` 另存。）
- **应用账号密码。** 默认的 `etf_keep` / `etf_keep` 写在 `init.sql` 里，且允许任意来源连接（`'etf_keep'@'%'`）。MySQL 对外网开放时一定要换强密码，或者在 MySQL 层限制来源。
- **字符集。** 库、表是 `utf8mb4`，请确认服务器 MySQL 没有强制其他字符集。
- **容器能连上 MySQL。** 容器经 Docker 网桥访问宿主机的 MySQL，要求：
  - MySQL 的 `bind-address` 不能只是 `127.0.0.1`，需要监听 Docker 网桥地址（如 `172.17.0.1`）或 `0.0.0.0`。如果设成 `0.0.0.0`，请用防火墙屏蔽公网对 3306 的访问。
  - 应用账号允许从容器网段连接（默认 `@'%'` 已满足）。
  - 防火墙放行 Docker 网段到 3306（例如 ufw：`ufw allow from 172.16.0.0/12 to any port 3306`）。

验证连接（不装客户端也可以用一次性容器）：

```bash
docker run --rm --add-host=host.docker.internal:host-gateway mysql:8.0 \
  mysql -hhost.docker.internal -uetf_keep -p stock -e 'select count(*) from trade_logs'
```

## 3. 部署应用

```bash
# 1) 取得代码（需包含 sql/ 与 docker/ 目录）
git clone <仓库地址> stock-backtest && cd stock-backtest/docker

# 2) 准备配置
cp .env.example .env
#   生成随机值填入 .env：
#     openssl rand -hex 32     → DEMO_JWT_SECRET
#     openssl rand -hex 8      → DEMO_EMAIL_VERIFICATION_CODE（或其他难猜的值）
#   并确认 DEMO_DATABASE_URL 指向你的 MySQL
vi .env

# 3) 构建并启动（首次需要几分钟）
docker compose up -d --build

# 4) 查看状态，应为 healthy
docker compose ps
docker compose logs -f app
```

访问 `http://<服务器IP>:8000`，演示账号 `demo` / `demo1234`。

> 一定要在 `docker/` 目录下执行 `docker compose`，Compose 会在这里读取 `.env`。也可以在仓库根目录执行 `docker compose --env-file docker/.env -f docker/docker-compose.yml ...`。

### 数据库连接串（`DEMO_DATABASE_URL`）

格式：`mysql+pymysql://用户:密码@主机:端口/库名?charset=utf8mb4`

| MySQL 位置 | 主机写法 |
| --- | --- |
| 与 Docker 同一台服务器 | `host.docker.internal`（compose 已通过 `extra_hosts` 映射到宿主机） |
| 另一台机器或云数据库 | 它的内网 IP 或域名 |

密码里有 `@ : / #` 等特殊字符时需要 URL 编码（`@` → `%40`）。

国内服务器构建慢时，在 `.env` 里取消注释 `DEMO_PIP_INDEX_URL` 和 `DEMO_NPM_REGISTRY` 两行。

### 架构不一致（本机 Mac 构建、服务器是 x86）

最省事的做法是直接在服务器上构建，如上。如果一定要在本机构建后传过去：

```bash
docker buildx build --platform linux/amd64 -f docker/Dockerfile -t etf-keep:demo --load .
docker save etf-keep:demo | gzip > etf-keep.tar.gz
# 传到服务器后：docker load < etf-keep.tar.gz，再 docker compose up -d（不加 --build）
```

## 4. 安全清单（对外提供服务前）

| 项 | 默认值的风险 | 处理 |
| --- | --- | --- |
| `DEMO_JWT_SECRET` | 默认值写在仓库里，任何人可伪造登录令牌 | 必改，随机 32 字节以上 |
| `DEMO_EMAIL_VERIFICATION_CODE` | 邮箱注册/登录用固定验证码（默认 1234），任何人可自助注册账号 | 必改；或用防火墙/反向代理限制访问来源 |
| MySQL `etf_keep` 账号 | 密码 `etf_keep`，且 `@'%'` 可从任意来源连接 | 换强密码；限制来源；3306 不要对公网开放 |
| `demo` 账号密码 | `demo1234`，且是 admin 角色 | 公开演示前登录后改密码，或改 `DEMO_PASSWORD` 后重新生成 SQL（见第 7 节） |
| HTTP 明文 | 登录令牌明文传输 | 前面加 HTTPS 反向代理（第 5 节） |
| 定时任务 | 开启后会联网抓取真实行情，与模拟数据混合 | 保持 `DEMO_DISABLE_SCHEDULER=1`；页面「立即扫描」演示时不要点 |

## 5. 用域名和 HTTPS 访问（Caddy 示例）

在服务器上直接装 Caddy（或 Nginx）做反向代理，证书自动签发：

```caddyfile
demo.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

用防火墙只放行 80/443、屏蔽 8000。如果想让 8000 只监听本机，把 `docker-compose.yml` 里 `ports` 改成 `"127.0.0.1:${DEMO_APP_PORT:-8000}:8000"`。

## 6. 日常运维

```bash
cd stock-backtest/docker

docker compose ps                    # 状态
docker compose logs -f app           # 应用日志
docker compose restart app           # 重启应用
docker compose down                  # 停止并删除容器（数据在 MySQL 里，不受影响）

# 更新代码后重新部署（数据保留）
git pull && docker compose up -d --build
```

数据都在你的 MySQL 里，备份用你现有的 MySQL 备份方式，例如：

```bash
mysqldump -uroot -p --single-transaction stock > backup.sql
```

重置为初始演示数据（**会清空该库所有数据，不可恢复**）：

```bash
mysql -uroot -p -e 'DROP DATABASE stock'
mysql -uroot -p < sql/init.sql
mysql -uroot -p < docker/mysql/02-demo-data.sql
docker compose restart app
```

## 7. 刷新模拟数据

模拟数据以**生成当天**为终点。部署很久之后日期会落后，页面上看到的「今天」就没有行情。重新生成（只需要 Python 3，无第三方依赖），再按上面的方式重置数据库：

```bash
python3 scripts/generate_demo_sql.py                        # 以今天为终点
python3 scripts/generate_demo_sql.py --end-date 2026-12-25  # 指定终点
python3 scripts/generate_demo_sql.py --help                 # 其他参数：回溯天数、随机种子、库名、输出路径
```

需要修改演示账号名或密码时，编辑脚本顶部的 `DEMO_USERNAME` / `DEMO_PASSWORD` 后重新生成。

## 8. 常见问题

- **`app` 反复重启，日志里有 `Can't connect to MySQL server`**：检查 `DEMO_DATABASE_URL` 的主机和端口；MySQL 是否监听了 Docker 网桥地址；防火墙是否放行。用第 2 节的一次性容器命令排查。
- **`Access denied for user`**：账号密码与库里不一致，或账号不允许从容器网段连接（`SHOW GRANTS FOR 'etf_keep'@'%'`）。
- **登录提示账号或密码错误**：确认两个 SQL 都已导入同一个库；演示账号由第二个 SQL 导入。
- **页面没有今天的行情**：参考第 7 节刷新模拟数据。
- **端口被占用**：`.env` 里改 `DEMO_APP_PORT`。
- **想接入 Redis**：Redis 是可选的，未配置时自动降级为仅 MySQL，日志里会有一条警告，不影响使用。需要时给 app 设置 `REDIS_URL`。
