"""ETF Keep Swagger/OpenAPI 中文文档增强。"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi


TAG_NAMES = {
    "auth": "认证与账户", "ios-v1": "iOS 客户端",
    "architecture-v1.2": "ETF 目录与组合", "dashboard": "驾驶舱",
    "positions": "持仓与资金", "allocation": "资产配置",
    "watchlist": "关注列表", "plans": "定投计划",
    "investment-budget": "投资预算", "strategy": "策略与设置",
    "signals": "信号与报表", "premium": "ETF 溢价",
    "discipline": "投资纪律", "review": "投资复盘",
    "wealth": "财富规划", "wealth-archive": "财富档案",
    "market-data": "市场数据",
}

OPERATION_SUMMARIES = {
    "login": "登录并签发会话令牌", "refresh": "刷新会话令牌",
    "logout": "退出当前会话", "me": "查询当前用户",
    "change_password": "修改当前用户密码", "current_profile": "查询个人资料",
    "update_profile": "更新个人资料", "update_password": "更新账户密码",
    "register_device": "注册 iOS 推送设备", "remove_device": "删除推送设备",
    "get_notification_preferences": "查询通知偏好", "set_notification_preferences": "更新通知偏好",
    "ai_coach_placeholder": "AI 投资教练（预留）", "ai_conversations_placeholder": "AI 会话列表（预留）",
    "ai_conversation_placeholder": "AI 会话详情（预留）", "search_etfs": "搜索境内上市 ETF",
    "popular_etfs": "查询热门 ETF", "etf_detail": "查询 ETF 详情",
    "add_user_watchlist": "关注 ETF", "remove_user_watchlist": "取消关注 ETF",
    "get_portfolio": "查询投资组合", "set_portfolio_allocation": "设置组合目标权重",
    "onboarding_steps": "查询引导步骤", "onboarding_status": "查询引导状态",
    "cash_allocation": "查询现金配置", "set_investment_capacity": "设置每月投资能力",
    "user_status": "查询用户投资状态", "opportunities": "查询 ETF 机会列表",
    "opportunity_history": "查询 ETF 机会历史", "observation_detail": "查询 ETF 观察详情",
    "opportunity_history_detail": "查询指定日期机会快照", "get_dashboard": "查询投资驾驶舱",
    "trigger_scan": "手动触发 ETF 扫描", "list_positions": "查询当前持仓",
    "get_asset_analytics": "查询资产分析", "list_cash_flows": "查询资金流水",
    "create_trade": "记录买卖交易", "list_trades": "查询交易记录",
    "list_trades_paged": "分页查询交易记录", "link_trade_to_plan": "关联交易与定投计划",
    "sync_position": "同步 ETF 持仓", "list_sync_logs": "查询持仓同步记录",
    "change_cash": "记录资金变动", "get_cash": "查询现金账户",
    "list_snapshots": "查询资产快照", "get_allocation": "查询资产配置",
    "set_allocation": "设置 ETF 目标权重", "set_cash_allocation": "设置现金目标权重",
    "list_watchlist": "查询关注列表", "add_watchlist": "新增关注 ETF",
    "initialize_watchlist_data": "初始化关注 ETF 数据", "remove_watchlist": "删除关注 ETF",
    "list_etf_info": "查询 ETF 目录", "get_plan_overview": "查询定投计划概览",
    "list_plans": "查询定投计划", "set_plan": "新增或更新定投计划",
    "set_plan_status": "更新定投计划状态", "delete_plan": "删除定投计划",
    "list_plan_executions": "查询定投执行记录", "list_checkins": "查询定投打卡",
    "create_checkin": "记录定投打卡", "list_investment_budgets": "查询月度投资预算",
    "get_investment_budget": "查询指定月份预算", "set_investment_budget": "设置月度投资预算",
    "get_strategy_config": "查询策略参数", "set_strategy_config": "更新策略参数",
    "get_cash_plan": "查询现金计划", "set_cash_plan": "更新现金计划",
    "get_system_config": "查询非敏感系统设置", "set_system_config": "更新非敏感系统设置",
    "list_signals": "查询投资信号", "ack_signal": "确认或处理信号",
    "daily_report": "查询每日 ETF 报表", "range_metrics": "查询多周期指标",
    "market_state": "查询市场状态", "premium_history": "查询 ETF 溢价历史",
    "backfill_premium": "回补 ETF 净值与溢价", "overnight_reference": "查询隔夜市场参考",
    "get_discipline": "查询投资纪律统计", "monthly_review": "查询月度投资复盘",
    "wealth_planning": "查询长期财富规划", "wealth_archive": "查询长期投资档案",
    "list_jobs": "查询市场数据同步任务", "get_job": "查询同步任务详情",
    "create_backfill": "创建 ETF 日线回补任务", "retry_failed_job": "重试失败的同步任务",
    "health": "查询服务健康状态",
}

FIELD_DESCRIPTIONS = {
    "authorization": "Bearer 访问令牌，格式为 Bearer <token>",
    "detail": "面向调用方的错误摘要", "errors": "请求字段校验错误列表",
    "loc": "错误字段在请求中的位置路径", "msg": "字段校验失败原因",
    "type": "校验错误类型代码", "input": "导致校验失败的原始输入值",
    "ctx": "校验器提供的补充上下文", "request_id": "用于日志追踪的请求 ID",
    "code": "境内上市 ETF 六位证券代码", "symbol": "境内上市 ETF 代码",
    "market": "交易市场，当前业务仅使用 CN", "username": "登录账号",
    "password": "登录密码", "current_password": "当前密码", "new_password": "新密码",
    "refresh_token": "用于刷新会话的令牌", "device_id": "客户端设备唯一标识",
    "device_token": "APNs 设备推送令牌", "display_name": "用户显示名称",
    "platform": "客户端平台", "environment": "推送环境", "enabled": "是否启用",
    "timezone": "IANA 时区名称", "action": "业务操作类型", "shares": "ETF 份额",
    "price": "每份成交价格", "fee": "交易费用", "date": "业务日期，格式 YYYY-MM-DD",
    "note": "用户备注", "plan_execution_id": "关联的定投执行记录 ID",
    "execution_type": "交易行为分类", "source": "数据来源", "source_reference": "外部来源引用",
    "avg_cost": "平均持仓成本", "amount": "金额，单位为人民币元",
    "target_weight": "目标权重，取值 0 至 1", "max_weight": "权重上限",
    "min_weight": "权重下限", "category": "ETF 分类", "min_cash": "最低现金保留额",
    "monthly_invest_amount": "每月计划投资金额", "emergency_months": "应急资金覆盖月数",
    "monthly_invest_capacity": "每月可投资能力", "monthly_amount": "每月可新增投资金额",
    "period": "统计期间", "planned_amount": "计划投入金额", "status": "当前状态",
    "frequency": "定投频率", "normal_amount": "常规定投金额", "boost_ratio": "加码倍数",
    "weekday": "每周执行日", "start_date": "开始日期，格式 YYYY-MM-DD",
    "end_date": "结束日期，格式 YYYY-MM-DD", "qdii": "是否为 QDII/跨境 ETF",
    "region": "ETF 跟踪资产区域：cn 中国资产，overseas 海外资产",
    "index_name": "ETF 跟踪指数名称",
    "currency": "交易币种，境内 ETF 为 CNY", "adjustment": "价格复权方式",
    "strategy_name": "策略组名称", "param_name": "策略参数名称", "param_value": "策略参数值",
    "handled": "是否已处理", "key": "设置键", "value": "设置值",
    "limit": "本次最多返回的记录数", "offset": "分页起始偏移量",
    "job_id": "市场数据同步任务 ID", "instrument_id": "ETF 内部唯一标识",
    "data_type": "市场数据类型", "priority": "任务优先级", "attempt_count": "已尝试次数",
    "error_code": "最近一次失败代码", "error_message": "最近一次失败详情",
    "created_at": "创建时间", "started_at": "开始执行时间", "finished_at": "完成时间",
}


def _operation_name(operation: dict) -> str:
    operation_id = operation.get("operationId", "")
    return operation_id.split("_api_", 1)[0]


def install_chinese_openapi(app: FastAPI) -> None:
    """Install one deterministic OpenAPI overlay for all current and future routes."""
    def custom_openapi() -> dict:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title, version=app.version,
            description=app.description, routes=app.routes,
        )
        used_tags: set[str] = set()
        for path, path_item in schema.get("paths", {}).items():
            for method, operation in path_item.items():
                if method not in {"get", "post", "put", "patch", "delete"}:
                    continue
                name = _operation_name(operation)
                summary = OPERATION_SUMMARIES.get(name, f"调用接口：{path}")
                operation["summary"] = summary
                operation["description"] = summary + "。"
                operation["tags"] = [TAG_NAMES.get(tag, tag) for tag in operation.get("tags", [])]
                used_tags.update(operation["tags"])
                for parameter in operation.get("parameters", []):
                    field = parameter.get("name", "")
                    parameter["description"] = FIELD_DESCRIPTIONS.get(
                        field, f"请求参数：{field}")
                for status_code, response in operation.get("responses", {}).items():
                    response["description"] = (
                        "请求成功" if str(status_code).startswith("2")
                        else "请求失败"
                    )
        for component in schema.get("components", {}).get("schemas", {}).values():
            for field, prop in component.get("properties", {}).items():
                prop.setdefault("description", FIELD_DESCRIPTIONS.get(
                    field, f"字段：{field}"))
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        components["ApiValidationIssue"] = {
            "type": "object", "title": "字段校验错误",
            "description": "单个请求字段的校验失败详情。",
            "required": ["loc", "msg", "type"],
            "properties": {
                "loc": {"type": "array", "items": {"anyOf": [
                    {"type": "string"}, {"type": "integer"}]},
                    "description": FIELD_DESCRIPTIONS["loc"]},
                "msg": {"type": "string", "description": FIELD_DESCRIPTIONS["msg"]},
                "type": {"type": "string", "description": FIELD_DESCRIPTIONS["type"]},
                "input": {"description": FIELD_DESCRIPTIONS["input"]},
                "ctx": {"type": "object", "additionalProperties": True,
                        "description": FIELD_DESCRIPTIONS["ctx"]},
            },
        }
        components["ApiValidationError"] = {
            "type": "object", "title": "请求参数校验失败",
            "description": "请求体、路径或查询参数不符合接口约束时返回。",
            "required": ["code", "detail", "errors", "request_id"],
            "properties": {
                "code": {"type": "string", "example": "VALIDATION_ERROR",
                         "description": "稳定的业务错误代码"},
                "detail": {"type": "string", "example": "请求参数格式不正确",
                           "description": FIELD_DESCRIPTIONS["detail"]},
                "errors": {"type": "array", "items": {
                    "$ref": "#/components/schemas/ApiValidationIssue"},
                    "description": FIELD_DESCRIPTIONS["errors"]},
                "request_id": {"type": "string",
                               "description": FIELD_DESCRIPTIONS["request_id"]},
            },
        }
        # FastAPI 的默认 HTTPValidationError 与本项目异常处理器不一致，
        # 所有 422 文档统一指向真实响应 Schema。
        for path_item in schema.get("paths", {}).values():
            for method, operation in path_item.items():
                if method not in {"get", "post", "put", "patch", "delete"}:
                    continue
                validation_response = operation.get("responses", {}).get("422")
                if validation_response is not None:
                    validation_response["description"] = "请求参数校验失败"
                    validation_response["content"] = {"application/json": {
                        "schema": {"$ref": "#/components/schemas/ApiValidationError"}
                    }}
        schema["tags"] = [{"name": tag, "description": f"{tag}相关接口。"}
                          for tag in sorted(used_tags)]
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi
