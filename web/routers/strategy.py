"""
策略参数 + 现金流计划 + 非敏感系统设置。

真正的密钥（TELEGRAM_BOT_TOKEN、ETF_ACCESS_TOKEN）**不经过这个接口**，
只走服务器环境变量——这里能改的都是知道了也不会造成损失的应用设置。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from monitor.database.orm_base import transactional

from monitor import database as db, snapshot_service
from monitor.database.orm_models import UserOrm
from web import deps
from web.schemas import CashPlanIn, StrategyParamIn, SystemConfigIn

router = APIRouter(tags=["strategy"])

# 允许在线修改的策略组。不在名单里的组一律拒绝，避免拼错组名写进一堆
# 谁也不读的垃圾参数。
_KNOWN_STRATEGIES = {"premium", "drawdown", "cash", "discipline", "allocation",
                     "investment_rule", "wealth"}

# 不允许经 API 写入的设置键：这些是密钥，只能走环境变量
_FORBIDDEN_CONFIG_KEYS = {"telegram_bot_token", "etf_access_token", "access_token"}


@router.get("/strategy-config")
def get_strategy_config() -> dict:
    return {name: db.get_strategy_params(name) for name in sorted(_KNOWN_STRATEGIES)}


@router.put("/strategy-config")
@transactional
def set_strategy_config(
    body: StrategyParamIn,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    if user.role != "admin":
        raise HTTPException(403, "只有管理员可以修改平台策略规则")
    if body.strategy_name not in _KNOWN_STRATEGIES:
        raise HTTPException(400, f"未知策略组：{body.strategy_name}")
    db.set_strategy_param(body.strategy_name, body.param_name, body.param_value)
    return db.get_strategy_params(body.strategy_name)


@router.get("/cash-plan")
def get_cash_plan(user: UserOrm = Depends(deps.current_user)) -> dict:
    from monitor.strategy import cash_defense
    return {
        "plan": db.get_cash_plan(user.id),
        "evaluation": cash_defense.evaluate_cash_plan(),
        "suggested_monthly": cash_defense.suggested_monthly_invest(),
    }


@router.put("/cash-plan")
@transactional
def set_cash_plan(body: CashPlanIn, user: UserOrm = Depends(deps.current_user)) -> dict:
    from monitor.strategy import cash_defense
    current = db.get_cash_plan(user.id) or {}
    emergency_months = (
        body.emergency_months if body.emergency_months is not None
        else float(current.get("emergency_months") or 6)
    )
    db.set_cash_plan(user.id, body.min_cash, emergency_months,
                     body.monthly_invest_capacity,
                     body.investment_capacity_source
                     if "investment_capacity_source" in body.model_fields_set
                     else current.get("investment_capacity_source"))
    snapshot_service.invalidate_dashboard(user.id)
    return {"plan": db.get_cash_plan(user.id),
            "evaluation": cash_defense.evaluate_cash_plan()}


@router.get("/system-config")
def get_system_config(user: UserOrm = Depends(deps.current_user)) -> dict:
    if user.role != "admin":
        raise HTTPException(403, "只有管理员可以查看平台配置")
    return db.all_system_config()


@router.put("/system-config")
@transactional
def set_system_config(
    body: SystemConfigIn,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    if user.role != "admin":
        raise HTTPException(403, "只有管理员可以修改平台配置")
    if body.key.lower() in _FORBIDDEN_CONFIG_KEYS:
        raise HTTPException(
            400, f"{body.key} 属于密钥，只能通过服务器环境变量设置，不接受 API 写入")
    db.set_system_config(body.key, body.value)
    return db.all_system_config()
