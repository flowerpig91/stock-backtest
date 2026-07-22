"""
个人 ETF 投资监控系统（增量升级层）

在原有「单只 ETF 长期配置分析」（src/ 包）之上，增加一套“每日自动监控”能力：
  - 实时快照获取（场内价 + IOPV）      → monitor.fetch
  - QDII 溢价率监控                     → monitor.strategy.premium
  - 52 周回撤决策系统                   → monitor.strategy.drawdown
  - 今日行动摘要                        → monitor.summary
  - 历史记录（SQLite）                  → monitor.database
  - 每日扫描编排                        → monitor.scan
  - 定时任务（APScheduler 10:00/14:30/23:30） → monitor.scheduler

设计原则：
  1. 不改动 src/ 已有分析逻辑，只复用（data_loader / range52w / asset_profiles）。
  2. 模块化，单文件单职责，方便未来 Docker 部署与 Phase 2/3 扩展。
  3. 规则内置，直接给结论（买/停/加仓），而不是抛一堆指标让用户自己判断。
"""
