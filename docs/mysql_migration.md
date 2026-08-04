# ETF Keep 迁移到 MySQL

项目现在支持两种数据库入口：

- 未配置 `DATABASE_URL`：继续使用原 SQLite，便于本地开发和回滚。
- 配置 `DATABASE_URL=mysql+pymysql://...`：由 SQLAlchemy ORM 建表并通过 MySQL 运行。

迁移不会删除 SQLite 文件。完成校验并观察一段时间后再自行归档旧库。

## 1. 停止写入并备份

迁移期间不要启动 Web、定时扫描或其他写库进程。

```bash
./stop.sh
cp monitor_data/monitor.db monitor_data/monitor.before_mysql.db
```

## 2. 创建 MySQL 数据库

推荐 MySQL 8.0，并使用 `utf8mb4`：

```sql
CREATE DATABASE etf_keep
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

CREATE USER 'etf_keep'@'127.0.0.1' IDENTIFIED BY '请替换为强密码';
GRANT ALL PRIVILEGES ON etf_keep.* TO 'etf_keep'@'127.0.0.1';
FLUSH PRIVILEGES;
```

安装依赖：

```bash
pip install -r requirements.txt
```

连接地址示例：

```bash
export DATABASE_URL='mysql+pymysql://etf_keep:密码@127.0.0.1:3306/etf_keep?charset=utf8mb4'
```

密码含有 `@`、`:`、`/` 等字符时必须进行 URL 编码。不要把真实密码提交到 Git。

## 3. 迁移前检查

不带 `--apply` 只读取 SQLite，输出表、字段和行数，不写 MySQL：

```bash
python -m monitor.migrate_sqlite_to_mysql \
  --source monitor_data/monitor.db \
  --target "$DATABASE_URL" \
  --report monitor_data/mysql-preflight.json
```

## 4. 执行迁移

目标库必须为空。工具会创建 ORM 表、保留原主键，并分批复制全部 24 张表：

```bash
python -m monitor.migrate_sqlite_to_mysql \
  --source monitor_data/monitor.db \
  --target "$DATABASE_URL" \
  --apply \
  --report monitor_data/mysql-migration.json
```

安全规则：

- 目标任意业务表已有数据时默认中止，避免重复导入。
- `--replace` 会清空目标业务表，仅可用于确认可丢弃的测试库。
- 历史 SQLite 数值列中的千分位字符串会按 ORM 类型规范化，数量记录在
  `normalized_values`。
- 校验报告包含每张表的源/目标行数，以及交易、现金、资产快照关键金额汇总。
- 报告顶层 `ok` 必须为 `true` 才能切换应用。

## 5. 切换和验证

保持 `DATABASE_URL` 后启动：

```bash
uvicorn web.main:app --host 127.0.0.1 --port 8000
```

至少检查：

1. 首页总资产、现金、持仓与迁移前一致。
2. 持仓页交易流水数量和最近一笔一致。
3. 定投计划及执行状态一致。
4. 市场监控的价格、净值、溢价历史仍可查询。
5. 新录入一笔测试交易后，MySQL 的交易和现金流水同时产生记录。

ORM 模型中的所有表和字段都带有中文备注，新建库会自动生成。若数据库是在增加备注
功能前创建的，可幂等同步备注：

```bash
python -m monitor.sync_mysql_comments --apply
```

## 6. 回滚

停止程序，取消 `DATABASE_URL` 后重启，即恢复读取原 SQLite：

```bash
unset DATABASE_URL
uvicorn web.main:app --host 127.0.0.1 --port 8000
```

切换到 MySQL 后产生的新数据不会自动反向同步到 SQLite。正式切换前应安排短暂停机，
避免双库同时写入。
