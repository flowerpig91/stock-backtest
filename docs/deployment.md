# 部署说明

配套文档：[功能说明](etf_functional_spec.md)、[架构设计](etf_architecture_design.md)、[数据表结构](database_schema.md)。

系统是**单进程**：一个 uvicorn 同时提供 Web 页面、API，以及进程内的 APScheduler
定时扫描（交易日 10:00 / 14:30 完整扫描，23:30 隔夜外盘参考）。一个 systemd unit 管全部，
不需要 Nginx、不需要 Docker、不需要单独跑前端服务。

---

## 一、准备

```bash
cd stock-backtest
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cd frontend && npm install && npm run build && cd ..
```

`web/main.py` 会自动挂载 `frontend/dist`，构建完访问后端端口即可。

## 二、登录账号与通知配置

首次启动会创建 `admin` 账号，并把全部旧业务数据归属到该账号。未设置环境变量时，
初始账号和密码均为 `admin`。推荐部署时显式设置更安全的密码：

```bash
export ETF_INITIAL_USERNAME="admin"
export ETF_INITIAL_PASSWORD="请替换为强密码"
export ETF_JWT_SECRET="$(openssl rand -hex 32)"
```

初始用户创建后，密码保存在数据库的不可逆摘要中；后续可在网页左下角修改密码。
`ETF_INITIAL_PASSWORD` 只负责首次创建用户，不会覆盖用户已修改的密码。

通知仍可直接修改 `monitor/config.py`：

```python
WEB_ACCESS_TOKEN = "你的登录密码"
TELEGRAM_BOT_TOKEN_CONFIG = "123456:ABC..."
TELEGRAM_CHAT_ID_CONFIG = "123456789"
```

环境变量仍可使用且优先级更高。若项目会提交到公开仓库，请保持配置文件中的密钥
为空并使用环境变量，避免泄露。

系统运行时只支持 MySQL，并使用 SQLAlchemy ORM 管理表结构。首次从旧版本升级时，
SQLite 到 MySQL 的完整迁移步骤和校验方式见
[MySQL 迁移说明](mysql_migration.md)。

| 变量 | 必需性 | 说明 |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | 要用 TG 通知则必需 | Bot Token |
| `TELEGRAM_CHAT_ID` | 可选 | 也可在「策略参数 → 系统设置」页改，它不是密钥，只是收件地址 |
| `ETF_INITIAL_USERNAME` | 首次部署可选 | 初始管理员账号，默认 `admin` |
| `ETF_INITIAL_PASSWORD` | 首次部署建议设置 | 初始管理员密码，默认 `admin` |
| `ETF_JWT_SECRET` | 生产环境建议设置 | Access Token 签名密钥；不设则兼容使用 `WEB_ACCESS_TOKEN` |
| `ETF_HOST` | 可选 | 显式告诉程序监听地址（不设则从命令行参数推断） |
| `ETF_DISABLE_SCHEDULER` | 可选 | 设为 `1` 时不启动定时任务（调试用） |
| `DATABASE_URL` | 建议设置 | MySQL SQLAlchemy URL；不设时使用 `monitor/config.py` 的 MySQL 地址 |

程序日志同时输出到控制台和 `logs/etf-keep.log`。每天零点自动归档为带日期的文件，
例如 `etf-keep.log.2026-07-22`，默认保留最近 30 天；可在 `monitor/config.py`
中调整 `LOG_LEVEL` 和 `LOG_BACKUP_COUNT`。

## 三、启动

```bash
# 本机与服务器均通过登录页访问
uvicorn web.main:app --host 127.0.0.1 --port 8000

# 服务器部署
export ETF_INITIAL_USERNAME="admin"
export ETF_INITIAL_PASSWORD="请替换为强密码"
export ETF_JWT_SECRET="$(openssl rand -hex 32)"
export TELEGRAM_BOT_TOKEN="123456:ABC..."
export TELEGRAM_CHAT_ID="123456789"
uvicorn web.main:app --host 0.0.0.0 --port 8000
```

除 `/api/health` 和 `/api/auth/login|refresh` 外，业务 API 都要求
`Authorization: Bearer <access_token>`。网页会自动刷新短期 Access Token；退出或修改密码会撤销刷新会话。
所以默认值必须是"拒绝"而不是"放行"。

## 四、systemd 常驻

TG 通知要求进程 7×24 在线（不是"打开电脑才跑"），所以用 systemd 托管：

```ini
# /etc/systemd/system/etf-keep.service
[Unit]
Description=ETF Keep
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=YOUR_USER
WorkingDirectory=/opt/stock-backtest
Environment="ETF_ACCESS_TOKEN=..."
Environment="TELEGRAM_BOT_TOKEN=..."
Environment="TELEGRAM_CHAT_ID=..."
# 国内服务器访问 Telegram 通常需要出站代理，按实际情况填
# Environment="https_proxy=http://127.0.0.1:7890"
ExecStart=/opt/stock-backtest/.venv/bin/uvicorn web.main:app --host 0.0.0.0 --port 8000
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now etf-keep
sudo journalctl -u etf-keep -f
```

## 五、部署前检查清单

1. **确认能访问 Telegram**（国内服务器往往需要代理）：
   ```bash
   curl -s "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/getMe"
   ```
   返回 `"ok":true` 才算通。不通的话通知会静默降级成打印到日志，扫描本身不受影响。

2. **确认访问令牌已设**（绑 0.0.0.0 时）：启动日志里不应出现 `[安全] ⚠️` 警告。

3. **确认数据库可写**：检查 `DATABASE_URL` 可连接且迁移报告为 `ok: true`。
   程序启动时会幂等创建 ORM 表。

4. **收敛访问面**：即使有令牌，也建议用防火墙只放行自己的 IP，或走
   Cloudflare Tunnel / Tailscale 之类，把令牌当兜底而不是唯一防线。

## 六、不用 Web 也能跑

Web 只是更好的查看方式，核心价值（每天告诉你有没有值得关注的事）不依赖它：

```bash
python monitor.py                 # 完整扫描 + 打印哨兵报告
python monitor.py --overnight     # 隔夜外盘参考
python monitor.py --review        # 上月投资总结
python monitor.py --wealth        # 长期财富规划
python monitor.py --schedule      # 纯命令行的常驻定时器（不启 Web）
```

配 cron 也可以：

```cron
0  10 * * 1-5 cd /opt/stock-backtest && .venv/bin/python monitor.py
30 14 * * 1-5 cd /opt/stock-backtest && .venv/bin/python monitor.py
30 23 * * 1-5 cd /opt/stock-backtest && .venv/bin/python monitor.py --overnight
```

## 七、备份

请使用 `mysqldump` 或云数据库快照。应用内 `backup_db()` 不会代替数据库
服务器的备份能力。
