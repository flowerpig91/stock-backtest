-- ETF Keep fresh-install schema.

-- Generated from monitor/database/orm_models.py; contains no business data.

-- Regenerate with: python scripts/generate_init_sql.py

SET NAMES utf8mb4;

CREATE DATABASE IF NOT EXISTS `stock` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE USER IF NOT EXISTS 'etf_keep'@'%' IDENTIFIED BY 'etf_keep';

GRANT ALL PRIVILEGES ON `stock`.* TO 'etf_keep'@'%';

USE `stock`;

SET FOREIGN_KEY_CHECKS = 0;

CREATE TABLE IF NOT EXISTS account_funds (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	date VARCHAR(10) NOT NULL COMMENT '业务日期，格式YYYY-MM-DD', 
	change_type VARCHAR(32) NOT NULL COMMENT '现金变动类型', 
	amount DOUBLE NOT NULL COMMENT '单次基础定投金额', 
	balance DOUBLE NOT NULL COMMENT '变动后的现金余额', 
	source_type VARCHAR(32) NOT NULL COMMENT '来源事件类型', 
	note TEXT NOT NULL COMMENT '备注', 
	PRIMARY KEY (id)
)COMMENT='投资账户现金流水';

CREATE TABLE IF NOT EXISTS benchmark_catalog (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	benchmark_code VARCHAR(64) NOT NULL COMMENT '标准指数基准代码', 
	name VARCHAR(128) NOT NULL COMMENT 'ETF名称', 
	name_en VARCHAR(128) COMMENT '英文名称', 
	market VARCHAR(32) COMMENT '所属市场', 
	region VARCHAR(32) COMMENT '标的所属区域', 
	asset_class VARCHAR(32) COMMENT '资产类别', 
	provider VARCHAR(128) COMMENT '指数提供方', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	UNIQUE (benchmark_code)
)COMMENT='公共指数基准目录';

CREATE TABLE IF NOT EXISTS cash_plan (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	min_cash DOUBLE COMMENT '最低现金安全垫', 
	emergency_months DOUBLE COMMENT '现金安全评估周期月数', 
	monthly_invest_capacity DOUBLE COMMENT '用户确认的月度持续投资能力', 
	investment_capacity_source VARCHAR(32) COMMENT '每月持续投资资金来源', 
	capacity_created_at VARCHAR(32) COMMENT '投资能力首次设置时间', 
	capacity_updated_at VARCHAR(32) COMMENT '投资能力最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_cash_plan_user UNIQUE (user_id)
)COMMENT='现金安全规划';

CREATE TABLE IF NOT EXISTS daily_position_report (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	date VARCHAR(10) NOT NULL COMMENT '业务日期，格式YYYY-MM-DD', 
	code VARCHAR(32) NOT NULL COMMENT 'ETF代码', 
	name VARCHAR(128) COMMENT 'ETF名称', 
	current_price DOUBLE COMMENT '报告生成时的当前价格', 
	price_status VARCHAR(32) NOT NULL COMMENT '价格数据状态', 
	range_position_pct DOUBLE COMMENT '价格在观察区间内的位置比例', 
	position_zone VARCHAR(32) COMMENT '价格位置区域', 
	attention_level VARCHAR(32) COMMENT '市场关注等级', 
	valuation_status VARCHAR(32) COMMENT '估值或配置状态', 
	valuation_source VARCHAR(64) COMMENT '估值判断数据来源', 
	valuation_note TEXT COMMENT '估值判断说明', 
	rule_name VARCHAR(128) COMMENT '匹配的策略规则名称', 
	signal_reason TEXT COMMENT '信号生成原因', 
	strategy_version VARCHAR(32) COMMENT '生成记录时使用的策略版本', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_daily_report UNIQUE (date, code)
)COMMENT='ETF每日市场位置报告';

CREATE TABLE IF NOT EXISTS dashboard_snapshot (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	snapshot_date VARCHAR(10) NOT NULL COMMENT '快照代表的业务日期', 
	rule_version VARCHAR(64) NOT NULL COMMENT '生成判断使用的规则版本', 
	data_status VARCHAR(16) NOT NULL COMMENT '数据完整性状态' DEFAULT 'fresh', 
	generated_at VARCHAR(32) NOT NULL COMMENT '记录实际生成时间', 
	payload TEXT NOT NULL COMMENT '聚合响应JSON快照', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_dashboard_snapshot_version UNIQUE (user_id, snapshot_date, rule_version)
)COMMENT='用户首页聚合快照';

CREATE TABLE IF NOT EXISTS etf_catalog (
	code VARCHAR(32) NOT NULL COMMENT 'ETF代码', 
	instrument_id INTEGER COMMENT '内部不可变标的ID', 
	name VARCHAR(128) NOT NULL COMMENT 'ETF名称', 
	benchmark_id INTEGER COMMENT '关联的指数基准ID', 
	index_name VARCHAR(128) COMMENT '跟踪指数名称', 
	market VARCHAR(32) COMMENT '所属市场', 
	region VARCHAR(32) COMMENT '标的所属区域', 
	type VARCHAR(64) COMMENT 'ETF类型', 
	currency VARCHAR(16) COMMENT '计价币种', 
	is_qdii INTEGER NOT NULL COMMENT '是否QDII ETF：1是，0否' DEFAULT 0, 
	enabled INTEGER NOT NULL COMMENT '是否启用：1是，0否' DEFAULT 1, 
	search_keywords TEXT COMMENT '搜索关键词', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (code), 
	CONSTRAINT uq_etf_catalog_instrument UNIQUE (instrument_id)
)COMMENT='公共ETF产品目录';

CREATE TABLE IF NOT EXISTS etf_opportunity_snapshot (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	code VARCHAR(32) NOT NULL COMMENT 'ETF代码', 
	date VARCHAR(10) NOT NULL COMMENT '业务日期，格式YYYY-MM-DD', 
	pct_from_high DOUBLE COMMENT '当前价距离周期高点的百分比', 
	position_52w_pct DOUBLE COMMENT '当前价在52周高低区间的位置百分数', 
	premium_pct DOUBLE COMMENT '场内价格相对净值的溢价率', 
	opportunity_level INTEGER NOT NULL COMMENT '公共市场机会观察强度：0到3' DEFAULT 0, 
	opportunity_label VARCHAR(64) COMMENT '公共机会状态展示名称', 
	market_action VARCHAR(64) NOT NULL COMMENT '不含用户私有约束的公共市场动作' DEFAULT 'observe', 
	reason TEXT COMMENT '信号原因', 
	reason_codes TEXT COMMENT '结构化原因代码JSON', 
	rule_version VARCHAR(64) NOT NULL COMMENT '生成判断使用的规则版本', 
	data_status VARCHAR(16) NOT NULL COMMENT '数据完整性状态' DEFAULT 'fresh', 
	generated_at VARCHAR(32) NOT NULL COMMENT '记录实际生成时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_etf_opportunity_snapshot_version UNIQUE (code, date, rule_version)
)COMMENT='ETF公共市场机会判断快照';

CREATE TABLE IF NOT EXISTS fund_nav_fact (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	instrument_id INTEGER NOT NULL COMMENT '内部不可变标的ID', 
	nav_date VARCHAR(10) NOT NULL COMMENT '基金净值日期', 
	unit_nav DOUBLE NOT NULL COMMENT '基金单位净值', 
	provider VARCHAR(32) NOT NULL COMMENT '指数提供方', 
	fetched_at VARCHAR(32) NOT NULL COMMENT '系统采集时间', 
	batch_id VARCHAR(64) NOT NULL COMMENT '采集批次ID', 
	quality_status VARCHAR(16) NOT NULL COMMENT '质量状态' DEFAULT 'valid', 
	quality_message TEXT COMMENT '质量校验说明', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_fund_nav_fact UNIQUE (instrument_id, nav_date)
)COMMENT='标准化基金单位净值事实';

CREATE TABLE IF NOT EXISTS instrument (
	instrument_id INTEGER NOT NULL COMMENT '内部不可变标的ID' AUTO_INCREMENT, 
	market VARCHAR(8) NOT NULL COMMENT '所属市场', 
	exchange VARCHAR(16) NOT NULL COMMENT '交易所代码', 
	symbol VARCHAR(32) NOT NULL COMMENT '市场内证券代码', 
	name VARCHAR(128) COMMENT 'ETF名称', 
	instrument_type VARCHAR(32) NOT NULL COMMENT '标的类型' DEFAULT 'etf', 
	currency VARCHAR(16) COMMENT '计价币种', 
	timezone VARCHAR(64) NOT NULL COMMENT '用户时区', 
	status VARCHAR(16) NOT NULL COMMENT '当前状态' DEFAULT 'active', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (instrument_id), 
	CONSTRAINT uq_instrument_identity UNIQUE (market, exchange, symbol)
)COMMENT='跨市场公共标的主数据';

CREATE TABLE IF NOT EXISTS instrument_provider_symbol (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	instrument_id INTEGER NOT NULL COMMENT '内部不可变标的ID', 
	provider VARCHAR(32) NOT NULL COMMENT '指数提供方', 
	provider_symbol VARCHAR(64) NOT NULL COMMENT '供应商使用的标的代码', 
	metadata_json TEXT COMMENT '供应商代码映射附加信息JSON', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_provider_symbol UNIQUE (provider, provider_symbol)
)COMMENT='标的供应商代码映射';

CREATE TABLE IF NOT EXISTS investment_budget (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	period VARCHAR(7) NOT NULL COMMENT '预算月份，格式YYYY-MM', 
	planned_amount DOUBLE NOT NULL COMMENT '本月计划向投资账户新增的资金' DEFAULT 0, 
	actual_amount DOUBLE NOT NULL COMMENT '本月实际新增至投资账户的资金' DEFAULT 0, 
	status VARCHAR(16) NOT NULL COMMENT '入金计划状态：active或closed' DEFAULT 'active', 
	note TEXT NOT NULL COMMENT '备注', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_budget_user_period UNIQUE (user_id, period)
)COMMENT='投资账户月度入金计划';

CREATE TABLE IF NOT EXISTS investment_plan (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	instrument_id INTEGER NOT NULL COMMENT '内部不可变标的ID', 
	code VARCHAR(32) NOT NULL COMMENT 'ETF代码', 
	amount DOUBLE NOT NULL COMMENT '单次基础定投金额' DEFAULT 0, 
	frequency VARCHAR(16) NOT NULL COMMENT '计划频率：weekly或monthly' DEFAULT 'weekly', 
	execute_rule TEXT COMMENT '计划执行规则JSON', 
	boost_rule TEXT COMMENT '增强投入规则JSON', 
	status VARCHAR(16) NOT NULL COMMENT '当前状态' DEFAULT 'active', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_plan_user_instrument UNIQUE (user_id, instrument_id)
)COMMENT='长期定投计划';

CREATE TABLE IF NOT EXISTS market_daily_bar (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	instrument_id INTEGER NOT NULL COMMENT '内部不可变标的ID', 
	trade_date VARCHAR(10) NOT NULL COMMENT '交易日期，格式YYYY-MM-DD', 
	adjustment VARCHAR(16) NOT NULL COMMENT '复权口径：none、forward或backward', 
	open DOUBLE NOT NULL COMMENT '开盘价', 
	high DOUBLE NOT NULL COMMENT '周期最高价格', 
	low DOUBLE NOT NULL COMMENT '周期最低价格', 
	close DOUBLE NOT NULL COMMENT '收盘价', 
	volume DOUBLE NOT NULL COMMENT '成交量', 
	provider VARCHAR(32) NOT NULL COMMENT '指数提供方', 
	provider_symbol VARCHAR(64) NOT NULL COMMENT '供应商使用的标的代码', 
	provider_time VARCHAR(32) COMMENT '供应商返回的数据时间', 
	fetched_at VARCHAR(32) NOT NULL COMMENT '系统采集时间', 
	batch_id VARCHAR(64) NOT NULL COMMENT '采集批次ID', 
	quality_status VARCHAR(16) NOT NULL COMMENT '质量状态' DEFAULT 'valid', 
	quality_message TEXT COMMENT '质量校验说明', 
	data_version VARCHAR(32) NOT NULL COMMENT '标准化数据版本' DEFAULT 'v1', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_market_daily_bar UNIQUE (instrument_id, trade_date, adjustment)
)COMMENT='标准化市场日线事实';

CREATE TABLE IF NOT EXISTS market_data_fetch_batch (
	batch_id VARCHAR(64) NOT NULL COMMENT '采集批次ID', 
	job_id INTEGER COMMENT '关联同步任务ID', 
	instrument_id INTEGER NOT NULL COMMENT '内部不可变标的ID', 
	data_type VARCHAR(32) NOT NULL COMMENT '市场数据类型', 
	provider VARCHAR(32) NOT NULL COMMENT '指数提供方', 
	provider_symbol VARCHAR(64) NOT NULL COMMENT '供应商使用的标的代码', 
	requested_start VARCHAR(10) COMMENT '请求区间开始日期', 
	requested_end VARCHAR(10) COMMENT '请求区间结束日期', 
	status VARCHAR(16) NOT NULL COMMENT '当前状态', 
	received_count INTEGER NOT NULL COMMENT '供应商返回记录数' DEFAULT 0, 
	accepted_count INTEGER NOT NULL COMMENT '质量校验通过记录数' DEFAULT 0, 
	rejected_count INTEGER NOT NULL COMMENT '质量校验拒绝记录数' DEFAULT 0, 
	error_message TEXT COMMENT '失败原因', 
	started_at VARCHAR(32) NOT NULL COMMENT '开始执行时间', 
	finished_at VARCHAR(32) COMMENT '完成时间', 
	PRIMARY KEY (batch_id)
)COMMENT='外部行情采集批次审计';

CREATE TABLE IF NOT EXISTS market_data_quality_issue (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	instrument_id INTEGER NOT NULL COMMENT '内部不可变标的ID', 
	data_type VARCHAR(32) NOT NULL COMMENT '市场数据类型', 
	event_date VARCHAR(10) COMMENT '质量问题对应业务日期', 
	provider VARCHAR(32) COMMENT '指数提供方', 
	batch_id VARCHAR(64) COMMENT '采集批次ID', 
	issue_code VARCHAR(64) NOT NULL COMMENT '质量问题代码', 
	severity VARCHAR(16) NOT NULL COMMENT '消息级别：info、warning或critical', 
	detail TEXT NOT NULL COMMENT '问题详情', 
	status VARCHAR(16) NOT NULL COMMENT '当前状态' DEFAULT 'open', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	resolved_at VARCHAR(32) COMMENT '问题解决时间', 
	PRIMARY KEY (id)
)COMMENT='市场数据质量问题';

CREATE TABLE IF NOT EXISTS market_data_sync_job (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	instrument_id INTEGER NOT NULL COMMENT '内部不可变标的ID', 
	data_type VARCHAR(32) NOT NULL COMMENT '市场数据类型', 
	adjustment VARCHAR(16) COMMENT '复权口径：none、forward或backward', 
	start_date VARCHAR(10) COMMENT '计划创建或生效日期', 
	end_date VARCHAR(10) COMMENT '业务区间结束日期', 
	trigger_type VARCHAR(32) NOT NULL COMMENT '任务触发来源', 
	priority INTEGER NOT NULL COMMENT '任务优先级' DEFAULT 50, 
	status VARCHAR(16) NOT NULL COMMENT '当前状态' DEFAULT 'pending', 
	idempotency_key VARCHAR(255) NOT NULL COMMENT '消息生成幂等键', 
	requested_by_user_id INTEGER COMMENT '发起任务的用户ID，仅审计使用', 
	attempt_count INTEGER NOT NULL COMMENT '投递尝试次数' DEFAULT 0, 
	next_retry_at VARCHAR(32) COMMENT '下次允许重试时间', 
	error_code VARCHAR(64) COMMENT '失败错误码', 
	error_message TEXT COMMENT '失败原因', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	started_at VARCHAR(32) COMMENT '开始执行时间', 
	finished_at VARCHAR(32) COMMENT '完成时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_market_data_sync_job_key UNIQUE (idempotency_key)
)COMMENT='市场数据同步任务';

CREATE TABLE IF NOT EXISTS market_state_daily (
	date VARCHAR(10) NOT NULL COMMENT '业务日期，格式YYYY-MM-DD', 
	market_state VARCHAR(32) NOT NULL COMMENT '整体市场状态', 
	note TEXT NOT NULL COMMENT '备注', 
	PRIMARY KEY (date)
)COMMENT='每日整体市场状态';

CREATE TABLE IF NOT EXISTS market_valuation_fact (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	instrument_id INTEGER NOT NULL COMMENT '内部不可变标的ID', 
	valuation_date VARCHAR(10) NOT NULL COMMENT '估值业务日期', 
	provider VARCHAR(32) NOT NULL COMMENT '指数提供方', 
	payload_json TEXT NOT NULL COMMENT '消息结构化详情JSON', 
	fetched_at VARCHAR(32) NOT NULL COMMENT '系统采集时间', 
	batch_id VARCHAR(64) NOT NULL COMMENT '采集批次ID', 
	quality_status VARCHAR(16) NOT NULL COMMENT '质量状态' DEFAULT 'valid', 
	quality_message TEXT COMMENT '质量校验说明', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_market_valuation_fact UNIQUE (instrument_id, valuation_date, provider)
)COMMENT='公共标的估值事实';

CREATE TABLE IF NOT EXISTS notification_delivery (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	notification_id INTEGER NOT NULL COMMENT '所属消息ID', 
	channel VARCHAR(16) NOT NULL COMMENT '投递渠道：telegram或apns', 
	target_key VARCHAR(255) NOT NULL COMMENT '投递目标唯一标识', 
	user_device_id INTEGER COMMENT '用户设备ID', 
	status VARCHAR(16) NOT NULL COMMENT '当前状态' DEFAULT 'pending', 
	attempt_count INTEGER NOT NULL COMMENT '投递尝试次数' DEFAULT 0, 
	next_retry_at VARCHAR(32) COMMENT '下次允许重试时间', 
	provider_message_id VARCHAR(255) COMMENT '外部投递平台消息ID', 
	error_code VARCHAR(64) COMMENT '失败错误码', 
	error_message TEXT COMMENT '失败原因', 
	queued_at VARCHAR(32) NOT NULL COMMENT '进入投递队列时间', 
	sent_at VARCHAR(32) COMMENT '发送成功时间', 
	delivered_at VARCHAR(32) COMMENT '渠道确认送达时间', 
	opened_at VARCHAR(32) COMMENT '用户从通知打开时间', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_notification_delivery_target UNIQUE (notification_id, channel, target_key)
)COMMENT='消息多渠道投递状态';

CREATE TABLE IF NOT EXISTS notification_log (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	instrument_id INTEGER COMMENT '内部不可变标的ID', 
	code VARCHAR(32) NOT NULL COMMENT 'ETF代码', 
	signal_type VARCHAR(32) NOT NULL COMMENT '信号类型', 
	last_send_time VARCHAR(32) NOT NULL COMMENT '最近一次通知发送时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_notification_user_code_signal UNIQUE (user_id, code, signal_type)
)COMMENT='通知发送降噪记录';

CREATE TABLE IF NOT EXISTS notification_message (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	category VARCHAR(32) NOT NULL COMMENT '消息分类：market_alert、plan_reminder或system', 
	scene VARCHAR(64) NOT NULL COMMENT '消息业务场景', 
	message_type VARCHAR(64) NOT NULL COMMENT '具体消息类型', 
	severity VARCHAR(16) NOT NULL COMMENT '消息级别：info、warning或critical' DEFAULT 'info', 
	template_code VARCHAR(64) COMMENT '消息模板编码', 
	template_version INTEGER COMMENT '生成消息时使用的模板版本', 
	title VARCHAR(255) NOT NULL COMMENT '消息标题', 
	summary VARCHAR(500) COMMENT '消息列表摘要', 
	content TEXT NOT NULL COMMENT '生成时固化的完整消息内容', 
	payload_json TEXT COMMENT '消息结构化详情JSON', 
	instrument_id INTEGER COMMENT '内部不可变标的ID', 
	source_type VARCHAR(64) COMMENT '来源事件类型', 
	source_id VARCHAR(128) COMMENT '来源业务记录ID', 
	source_event_id VARCHAR(128) COMMENT '来源事件ID', 
	idempotency_key VARCHAR(255) NOT NULL COMMENT '消息生成幂等键', 
	group_key VARCHAR(255) COMMENT '同批次或同日期消息分组键', 
	occurred_at VARCHAR(32) NOT NULL COMMENT '业务事件发生时间', 
	read_at VARCHAR(32) COMMENT '用户阅读时间', 
	archived_at VARCHAR(32) COMMENT '用户归档时间', 
	expires_at VARCHAR(32) COMMENT '会话过期时间', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_notification_message_key UNIQUE (idempotency_key)
)COMMENT='用户消息中心事实';

CREATE TABLE IF NOT EXISTS notification_preferences (
	user_id INTEGER NOT NULL COMMENT '所属用户ID' AUTO_INCREMENT, 
	telegram_enabled INTEGER NOT NULL COMMENT '是否启用Telegram通知' DEFAULT 1, 
	apns_enabled INTEGER NOT NULL COMMENT '是否启用APNs通知' DEFAULT 1, 
	morning_enabled INTEGER NOT NULL COMMENT '是否接收上午广播' DEFAULT 1, 
	afternoon_enabled INTEGER NOT NULL COMMENT '是否接收下午广播' DEFAULT 1, 
	market_alert_enabled INTEGER NOT NULL COMMENT '是否接收市场提醒' DEFAULT 1, 
	plan_reminder_enabled INTEGER NOT NULL COMMENT '是否接收定投提醒' DEFAULT 1, 
	system_enabled INTEGER NOT NULL COMMENT '是否接收系统通知' DEFAULT 1, 
	timezone VARCHAR(64) NOT NULL COMMENT '用户时区' DEFAULT 'Asia/Shanghai', 
	updated_at VARCHAR(32) NOT NULL COMMENT '最后更新时间', 
	PRIMARY KEY (user_id)
)COMMENT='用户通知偏好';

CREATE TABLE IF NOT EXISTS notification_template (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	template_code VARCHAR(64) NOT NULL COMMENT '消息模板编码', 
	version INTEGER NOT NULL COMMENT '模板版本', 
	scene VARCHAR(64) NOT NULL COMMENT '消息业务场景', 
	message_type VARCHAR(64) NOT NULL COMMENT '具体消息类型', 
	title_template VARCHAR(500) NOT NULL COMMENT '标题模板', 
	summary_template VARCHAR(1000) COMMENT '摘要模板', 
	content_template TEXT NOT NULL COMMENT '正文模板', 
	status VARCHAR(16) NOT NULL COMMENT '当前状态' DEFAULT 'active', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_notification_template_version UNIQUE (template_code, version)
)COMMENT='版本化消息文案模板';

CREATE TABLE IF NOT EXISTS overnight_reference (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	date VARCHAR(10) NOT NULL COMMENT '业务日期，格式YYYY-MM-DD', 
	benchmark VARCHAR(32) NOT NULL COMMENT '隔夜参考指数代码', 
	change_pct DOUBLE COMMENT '涨跌幅百分比', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_overnight UNIQUE (date, benchmark)
)COMMENT='隔夜外盘基准参考';

CREATE TABLE IF NOT EXISTS plan_execution (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	plan_id INTEGER NOT NULL COMMENT '所属定投计划ID', 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	instrument_id INTEGER COMMENT '内部不可变标的ID', 
	code VARCHAR(32) NOT NULL COMMENT 'ETF代码', 
	scheduled_date VARCHAR(10) NOT NULL COMMENT '计划执行日期', 
	window_end VARCHAR(10) NOT NULL COMMENT '允许关联交易的执行窗口结束日期', 
	planned_amount DOUBLE NOT NULL COMMENT '基础计划金额' DEFAULT 0, 
	suggested_amount DOUBLE NOT NULL COMMENT '资金限制后的最终建议金额' DEFAULT 0, 
	action VARCHAR(32) NOT NULL COMMENT '建议动作：base、enhance或wait' DEFAULT 'base', 
	status VARCHAR(16) NOT NULL COMMENT '执行状态：pending、completed、waited、missed或skipped' DEFAULT 'pending', 
	lifecycle_status VARCHAR(16) NOT NULL COMMENT '执行实例生命周期状态' DEFAULT 'active', 
	actual_amount DOUBLE NOT NULL COMMENT '关联计划交易的实际执行金额' DEFAULT 0, 
	available_cash_snapshot DOUBLE COMMENT '生成建议时的可投资现金快照', 
	min_cash_snapshot DOUBLE COMMENT '生成建议时的现金安全垫快照', 
	coverage_month_snapshot DOUBLE COMMENT '生成建议时的静态现金覆盖月数', 
	capacity_status VARCHAR(32) COMMENT '生成建议时的资金能力状态', 
	funding_budget_amount DOUBLE COMMENT '统一分配给本实例的资金预算', 
	rule_suggested_amount DOUBLE COMMENT '市场与仓位规则计算的建议金额', 
	advice_reason TEXT COMMENT '建议金额及动作的文字原因', 
	advice_generated_at VARCHAR(32) COMMENT '建议生成时间', 
	budget_id INTEGER COMMENT '关联的月度入金计划ID', 
	execution_note TEXT NOT NULL COMMENT '计划执行备注', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_execution_plan_date UNIQUE (plan_id, scheduled_date)
)COMMENT='定投计划执行实例与建议快照';

CREATE TABLE IF NOT EXISTS portfolio_allocations (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	portfolio_id INTEGER NOT NULL COMMENT '所属用户组合ID', 
	asset_type VARCHAR(16) NOT NULL COMMENT '组合资产类型：etf或cash', 
	asset_key VARCHAR(64) NOT NULL COMMENT '组合资产标识', 
	target_weight DOUBLE NOT NULL COMMENT '权益内部目标配置比例', 
	min_weight DOUBLE COMMENT '允许的最小配置比例', 
	max_weight DOUBLE COMMENT '允许的最大配置比例', 
	status VARCHAR(16) NOT NULL COMMENT '当前状态' DEFAULT 'active', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_portfolio_allocation_target UNIQUE (portfolio_id, asset_type, asset_key)
)COMMENT='用户组合目标配置';

CREATE TABLE IF NOT EXISTS portfolio_snapshots (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	date VARCHAR(10) NOT NULL COMMENT '业务日期，格式YYYY-MM-DD', 
	total_asset DOUBLE COMMENT '总资产金额', 
	stock_value DOUBLE COMMENT 'ETF持仓市值', 
	stock_cost DOUBLE COMMENT 'ETF持仓成本', 
	cash DOUBLE COMMENT '投资账户现金', 
	position_ratio DOUBLE COMMENT '权益资产占总资产比例', 
	profit_loss DOUBLE COMMENT '持仓浮动盈亏', 
	profit_rate DOUBLE COMMENT '持仓浮动收益率', 
	max_drawdown DOUBLE COMMENT '相对历史资产峰值的最大回撤', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_snapshot_user_date UNIQUE (user_id, date)
)COMMENT='投资组合资产快照';

CREATE TABLE IF NOT EXISTS position (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	instrument_id INTEGER NOT NULL COMMENT '内部不可变标的ID', 
	code VARCHAR(32) NOT NULL COMMENT 'ETF代码', 
	shares DOUBLE NOT NULL COMMENT '成交或持仓份额' DEFAULT 0, 
	avg_cost DOUBLE NOT NULL COMMENT '持仓平均成本' DEFAULT 0, 
	market_value DOUBLE COMMENT '当前行情对应的持仓市值缓存', 
	cost_method VARCHAR(32) NOT NULL COMMENT '持仓成本计算方法' DEFAULT 'weighted', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	position_source VARCHAR(32) NOT NULL COMMENT '持仓计算来源' DEFAULT 'trade_replay', 
	source_as_of VARCHAR(32) COMMENT '持仓来源基准时间', 
	source_reference VARCHAR(128) COMMENT '外部记录或导入批次引用', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_position_user_instrument UNIQUE (user_id, instrument_id)
)COMMENT='用户当前持仓计算结果，可由交易与调整事实重建';

CREATE TABLE IF NOT EXISTS position_adjustment (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	instrument_id INTEGER NOT NULL COMMENT '内部不可变标的ID', 
	effective_date VARCHAR(10) NOT NULL COMMENT '持仓校准生效日期，格式YYYY-MM-DD', 
	code VARCHAR(32) NOT NULL COMMENT 'ETF代码', 
	shares DOUBLE NOT NULL COMMENT '成交或持仓份额', 
	avg_cost DOUBLE NOT NULL COMMENT '持仓平均成本', 
	source VARCHAR(32) NOT NULL COMMENT '数据来源' DEFAULT 'manual_sync', 
	source_reference VARCHAR(128) COMMENT '外部记录或导入批次引用', 
	note TEXT NOT NULL COMMENT '备注', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	PRIMARY KEY (id), 
	UNIQUE (source_reference)
)COMMENT='不可变持仓校准事实，不产生交易和现金流';

CREATE TABLE IF NOT EXISTS premium_history (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	date VARCHAR(10) NOT NULL COMMENT '业务日期，格式YYYY-MM-DD', 
	code VARCHAR(32) NOT NULL COMMENT 'ETF代码', 
	market_price DOUBLE COMMENT 'ETF场内交易价格', 
	iopv DOUBLE COMMENT '盘中参考基金净值IOPV', 
	unit_nav DOUBLE COMMENT '基金单位净值', 
	premium_pct DOUBLE COMMENT '场内价格相对净值的溢价率', 
	level VARCHAR(32) COMMENT '风险或机会等级', 
	source VARCHAR(64) COMMENT '溢价或净值数据来源', 
	data_status VARCHAR(32) NOT NULL COMMENT '数据完整性状态' DEFAULT 'ok', 
	avg_180 DOUBLE COMMENT '近180日溢价平均值', 
	median_180 DOUBLE COMMENT '近180日溢价中位数', 
	p75_180 DOUBLE COMMENT '近180日溢价P75', 
	p90_180 DOUBLE COMMENT '近180日溢价P90', 
	percentile_180 DOUBLE COMMENT '当前溢价在近180日的历史分位', 
	created_at VARCHAR(32) COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_premium_code_date UNIQUE (code, date)
)COMMENT='QDII场内溢价与单位净值历史';

CREATE TABLE IF NOT EXISTS qdii_premium_thresholds (
	code VARCHAR(32) NOT NULL COMMENT 'ETF代码', 
	warning DOUBLE NOT NULL COMMENT '关注状态绝对溢价上限', 
	high DOUBLE NOT NULL COMMENT '周期最高价格', 
	extreme DOUBLE NOT NULL COMMENT '极端风险绝对溢价阈值', 
	PRIMARY KEY (code)
)COMMENT='QDII ETF个性化溢价阈值';

CREATE TABLE IF NOT EXISTS range_metrics (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	date VARCHAR(10) NOT NULL COMMENT '业务日期，格式YYYY-MM-DD', 
	code VARCHAR(32) NOT NULL COMMENT 'ETF代码', 
	range_type VARCHAR(16) NOT NULL COMMENT '周期类型，如60d、120d、250d、52w', 
	high DOUBLE COMMENT '周期最高价格', 
	high_date VARCHAR(10) COMMENT '周期最高价日期', 
	low DOUBLE COMMENT '周期最低价格', 
	low_date VARCHAR(10) COMMENT '周期最低价日期', 
	current DOUBLE COMMENT '计算指标时的当前价格', 
	pct_from_high DOUBLE COMMENT '当前价距离周期高点的百分比', 
	pct_above_low DOUBLE COMMENT '当前价距离周期低点的涨幅', 
	position_pct DOUBLE COMMENT '当前价在周期高低区间的位置比例', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_range_metric UNIQUE (date, code, range_type)
)COMMENT='ETF多周期价格区间指标';

CREATE TABLE IF NOT EXISTS signal_history (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	ts VARCHAR(32) NOT NULL COMMENT '记录时间', 
	code VARCHAR(32) NOT NULL COMMENT 'ETF代码', 
	signal_type VARCHAR(32) NOT NULL COMMENT '信号类型', 
	level VARCHAR(32) COMMENT '信号关注等级', 
	signal_value DOUBLE COMMENT '信号触发数值', 
	reason TEXT COMMENT '信号原因', 
	viewed_at VARCHAR(32) COMMENT '用户查看时间，仅表示已读', 
	handled_at VARCHAR(32) COMMENT '旧版处理时间，仅兼容保留', 
	strategy_version VARCHAR(32) COMMENT '生成记录时使用的策略版本', 
	PRIMARY KEY (id)
)COMMENT='资产级市场信号历史';

CREATE TABLE IF NOT EXISTS strategy_config (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	strategy_name VARCHAR(64) NOT NULL COMMENT '策略名称', 
	param_name VARCHAR(64) NOT NULL COMMENT '策略参数名称', 
	param_value DOUBLE NOT NULL COMMENT '策略参数值', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_strategy_param UNIQUE (strategy_name, param_name)
)COMMENT='策略参数配置';

CREATE TABLE IF NOT EXISTS system_config (
	`key` VARCHAR(128) NOT NULL COMMENT '配置键', 
	value TEXT COMMENT '配置值', 
	PRIMARY KEY (`key`)
)COMMENT='非敏感系统键值配置';

CREATE TABLE IF NOT EXISTS trade_logs (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	instrument_id INTEGER NOT NULL COMMENT '内部不可变标的ID', 
	date VARCHAR(10) NOT NULL COMMENT '业务日期，格式YYYY-MM-DD', 
	code VARCHAR(32) NOT NULL COMMENT 'ETF代码', 
	action VARCHAR(16) NOT NULL COMMENT '业务动作或建议动作', 
	shares DOUBLE NOT NULL COMMENT '成交或持仓份额', 
	price DOUBLE NOT NULL COMMENT '成交或市场价格', 
	gross_amount DOUBLE NOT NULL COMMENT '成交金额，不含手续费', 
	fee DOUBLE NOT NULL COMMENT '交易手续费' DEFAULT 0, 
	net_amount DOUBLE NOT NULL COMMENT '交易产生的实际现金变动绝对额', 
	note TEXT NOT NULL COMMENT '备注', 
	plan_execution_id INTEGER COMMENT '关联的计划执行实例ID', 
	execution_type VARCHAR(32) NOT NULL COMMENT '交易来源分类' DEFAULT 'unclassified', 
	source VARCHAR(32) NOT NULL COMMENT '数据来源' DEFAULT 'manual', 
	source_reference VARCHAR(128) COMMENT '外部记录或导入批次引用', 
	PRIMARY KEY (id)
)COMMENT='真实交易流水';

CREATE TABLE IF NOT EXISTS user_decision_snapshot (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	opportunity_snapshot_id INTEGER NOT NULL COMMENT '引用的公共ETF机会快照ID', 
	code VARCHAR(32) NOT NULL COMMENT 'ETF代码', 
	date VARCHAR(10) NOT NULL COMMENT '业务日期，格式YYYY-MM-DD', 
	final_action VARCHAR(64) NOT NULL COMMENT '结合用户事实后的最终动作', 
	action_label VARCHAR(128) COMMENT '最终动作展示名称', 
	reason TEXT COMMENT '信号原因', 
	next_trigger TEXT COMMENT '下一观察或执行条件', 
	rule_version VARCHAR(64) NOT NULL COMMENT '生成判断使用的规则版本', 
	data_status VARCHAR(16) NOT NULL COMMENT '数据完整性状态' DEFAULT 'fresh', 
	generated_at VARCHAR(32) NOT NULL COMMENT '记录实际生成时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_user_decision_snapshot_version UNIQUE (user_id, opportunity_snapshot_id, rule_version)
)COMMENT='用户级投资动作判断快照';

CREATE TABLE IF NOT EXISTS user_devices (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	device_id VARCHAR(128) NOT NULL COMMENT '客户端安装实例标识', 
	platform VARCHAR(20) NOT NULL COMMENT '客户端平台' DEFAULT 'ios', 
	device_token VARCHAR(255) NOT NULL COMMENT 'APNs设备令牌', 
	environment VARCHAR(20) NOT NULL COMMENT '推送环境：sandbox或production' DEFAULT 'sandbox', 
	enabled INTEGER NOT NULL COMMENT '是否启用：1是，0否' DEFAULT 1, 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) NOT NULL COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_user_device UNIQUE (user_id, device_id)
)COMMENT='用户移动端推送设备';

CREATE TABLE IF NOT EXISTS user_portfolios (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	name VARCHAR(128) NOT NULL COMMENT 'ETF名称' DEFAULT '我的长期组合', 
	status VARCHAR(16) NOT NULL COMMENT '当前状态' DEFAULT 'draft', 
	is_default INTEGER NOT NULL COMMENT '是否默认组合：1是，0否' DEFAULT 1, 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_user_portfolio_name UNIQUE (user_id, name)
)COMMENT='用户目标投资组合';

CREATE TABLE IF NOT EXISTS user_sessions (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	refresh_token_hash VARCHAR(64) NOT NULL COMMENT '刷新令牌SHA-256摘要', 
	device_id VARCHAR(128) COMMENT '客户端安装实例标识', 
	expires_at VARCHAR(32) NOT NULL COMMENT '会话过期时间', 
	revoked_at VARCHAR(32) COMMENT '会话撤销时间', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	PRIMARY KEY (id), 
	UNIQUE (refresh_token_hash)
)COMMENT='用户刷新会话';

CREATE TABLE IF NOT EXISTS user_watchlist (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	user_id INTEGER NOT NULL COMMENT '所属用户ID', 
	instrument_id INTEGER NOT NULL COMMENT '内部不可变标的ID', 
	status VARCHAR(16) NOT NULL COMMENT '当前状态' DEFAULT 'active', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) NOT NULL COMMENT '最后更新时间', 
	deleted_at VARCHAR(32) COMMENT '软删除时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_user_watchlist_user_instrument UNIQUE (user_id, instrument_id)
)COMMENT='用户与ETF标的关注关系';

CREATE TABLE IF NOT EXISTS users (
	id INTEGER NOT NULL COMMENT '自增主键' AUTO_INCREMENT, 
	username VARCHAR(64) NOT NULL COMMENT '登录账号，系统内唯一', 
	email VARCHAR(254) COMMENT '登录邮箱，标准化后系统内唯一', 
	password_hash VARCHAR(255) NOT NULL COMMENT 'PBKDF2-SHA256 密码摘要', 
	privacy_policy_version VARCHAR(32) COMMENT '用户同意的隐私政策版本', 
	privacy_accepted_at VARCHAR(32) COMMENT '用户同意隐私政策时间', 
	display_name VARCHAR(128) NOT NULL COMMENT '用户显示名称' DEFAULT '', 
	avatar_url VARCHAR(1024) COMMENT '用户头像资源地址', 
	`role` VARCHAR(32) NOT NULL COMMENT '用户角色：admin或user' DEFAULT 'user', 
	status VARCHAR(16) NOT NULL COMMENT '当前状态' DEFAULT 'active', 
	deleted_at VARCHAR(32) COMMENT '软删除时间', 
	created_at VARCHAR(32) NOT NULL COMMENT '创建时间', 
	updated_at VARCHAR(32) COMMENT '最后更新时间', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_users_username UNIQUE (username), 
	CONSTRAINT uq_users_email UNIQUE (email)
)COMMENT='ETF Keep登录用户';

CREATE INDEX idx_dashboard_snapshot_user_date ON dashboard_snapshot (user_id, snapshot_date);

CREATE INDEX idx_etf_opportunity_snapshot_date ON etf_opportunity_snapshot (date, code);

CREATE INDEX idx_instrument_symbol ON instrument (symbol, market);

CREATE INDEX idx_market_daily_bar_date ON market_daily_bar (trade_date, instrument_id);

CREATE INDEX idx_market_quality_open ON market_data_quality_issue (status, created_at);

CREATE INDEX idx_market_data_sync_job_status ON market_data_sync_job (status, priority, created_at);

CREATE INDEX idx_market_valuation_latest ON market_valuation_fact (instrument_id, valuation_date);

CREATE INDEX idx_notification_delivery_pending ON notification_delivery (channel, status, next_retry_at);

CREATE INDEX idx_notification_group ON notification_message (user_id, group_key);

CREATE INDEX idx_notification_user_category ON notification_message (user_id, category);

CREATE INDEX idx_notification_user_created ON notification_message (user_id, created_at);

CREATE INDEX idx_notification_user_read ON notification_message (user_id, read_at);

CREATE INDEX idx_adjustment_user_instrument_date ON position_adjustment (user_id, instrument_id, effective_date);

CREATE INDEX idx_premium_code_date ON premium_history (code, date);

CREATE INDEX idx_signal_code_ts ON signal_history (code, ts);

CREATE INDEX idx_trade_code_date ON trade_logs (code, date);

CREATE INDEX idx_trade_user_execution ON trade_logs (user_id, plan_execution_id);

CREATE INDEX idx_trade_user_instrument_date ON trade_logs (user_id, instrument_id, date);

CREATE INDEX idx_user_decision_snapshot_user_date ON user_decision_snapshot (user_id, date);

CREATE INDEX idx_user_devices_user ON user_devices (user_id);

CREATE INDEX idx_user_sessions_user ON user_sessions (user_id);

CREATE INDEX idx_user_watchlist_user_status ON user_watchlist (user_id, status);

SET FOREIGN_KEY_CHECKS = 1;
