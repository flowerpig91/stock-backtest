"""Build a bounded, semantic AI context from existing ETF Keep services.

This module does not implement investment formulas. It only selects, renames and
limits results already produced by the current application/domain services.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from monitor.ai.schemas import CoachQuestionType


CONTEXT_VERSION = "1.0"


class CoachContextService:
    def build(
        self,
        user_id: int,
        question_type: CoachQuestionType,
        message: str = "",
    ) -> dict[str, Any]:
        generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
        context: dict[str, Any] = {
            "meta": self._meta(user_id, generated_at),
        }

        if question_type == CoachQuestionType.CURRENT_ADVICE:
            context.update({
                "funds": self._funds(user_id),
                "portfolio": self._portfolio(user_id),
                "investment_plans": self._plans(user_id),
                "current_advice": self._current_advice(user_id),
            })
        elif question_type == CoachQuestionType.PORTFOLIO:
            context.update({
                "funds": self._funds(user_id),
                "portfolio": self._portfolio(user_id),
            })
        elif question_type == CoachQuestionType.FUNDS:
            context.update({
                "funds": self._funds(user_id),
                "plan_overview": self._plan_overview(user_id),
            })
        elif question_type == CoachQuestionType.EXECUTION:
            context.update({
                "execution_history": self._executions(user_id),
                "discipline": self._discipline(),
            })
        elif question_type == CoachQuestionType.MONTHLY_REVIEW:
            context.update({
                "monthly_reviews": self._monthly_reviews(message),
                "execution_history": self._executions(user_id),
            })
        else:
            portfolio = self._portfolio(user_id)
            context.update({
                "funds": self._funds(user_id),
                "portfolio_summary": {
                    key: portfolio.get(key) for key in (
                        "as_of", "total_assets", "equity_value", "cash",
                        "equity_ratio", "cash_ratio", "target_cash_ratio",
                        "data_status",
                    )
                },
                "current_advice": self._current_advice(user_id),
                "execution_history": self._executions(user_id, weeks=8),
            })
        return context

    @staticmethod
    def _meta(user_id: int, generated_at: str) -> dict:
        from monitor import database as db

        held_codes = {
            position.code for position in db.get_positions(user_id, nonzero=True)
        }
        currencies = sorted({
            str(item.currency) for item in db.all_etf_info()
            if item.currency and item.code in held_codes
        })
        if not currencies:
            currencies = ["CNY"]
        # Asset calculator currently sums stored quote values without an FX layer.
        # Do not claim a common valuation currency when the catalog is mixed.
        valuation_currency = "CNY" if set(currencies) <= {"CNY"} else None
        return {
            "context_version": CONTEXT_VERSION,
            "generated_at": generated_at,
            "currency_scope": currencies,
            "valuation_currency": valuation_currency,
            "valuation_note": (
                "当前持仓仅含人民币计价标的，组合金额按 CNY 展示。"
                if valuation_currency == "CNY" else
                "系统尚未提供统一外汇折算层；不同币种金额不可视为已天然等值。"
            ),
            # Only a non-identifying scope marker is included; no user profile is sent.
        }

    @staticmethod
    def _funds(user_id: int) -> dict:
        from monitor import database as db
        from monitor import funding_capacity

        status = funding_capacity.build_funding_status()
        reserve = status.get("cash_reserve") or {}
        monthly_budget = status.get("monthly_budget") or {}
        cash_plan = db.get_cash_plan(user_id) or {}
        return {
            "as_of": status.get("as_of"),
            "current_cash": reserve.get("current_cash"),
            "min_cash": reserve.get("min_cash"),
            "available_cash": reserve.get("available_cash"),
            "monthly_invest_capacity": cash_plan.get("monthly_invest_capacity"),
            "monthly_invest_capacity_source": cash_plan.get("investment_capacity_source"),
            "monthly_account_funding_plan": (
                monthly_budget.get("planned_amount")
                if monthly_budget.get("configured") else None
            ),
            "monthly_account_funding_actual": monthly_budget.get("actual_amount"),
            "active_plan_monthly_demand": reserve.get("monthly_investment_demand"),
            "static_coverage_months": reserve.get("static_coverage_months"),
            "coverage_with_planned_inflow_months": reserve.get("coverage_with_inflow_months"),
            "cash_status": reserve.get("cash_reserve_status"),
            "cash_status_label": reserve.get("label"),
            "description": reserve.get("description"),
            "future_income_included": reserve.get("future_income_included", False),
            "data_status": (
                "valid" if reserve.get("cash_reserve_status") != "unconfigured"
                else "unconfigured"
            ),
        }

    @staticmethod
    def _portfolio(user_id: int) -> dict:
        from monitor import database as db
        from monitor.services import allocation_service, asset_service

        assets = asset_service.list_positions(user_id)
        allocation = allocation_service.get_allocation(user_id)
        catalog = {item.code: item for item in db.all_etf_info()}
        deviations = {
            row["code"]: row for row in allocation.get("deviations") or []
        }
        target_by_code = {
            row["code"]: row for row in allocation.get("targets") or []
        }
        missing_prices = set(assets.get("missing_prices") or [])
        positions = []
        for row in assets.get("positions") or []:
            code = row.get("code")
            item = catalog.get(code)
            deviation = deviations.get(code, {})
            target = target_by_code.get(code, {})
            positions.append({
                "instrument_id": item.instrument_id if item else None,
                "code": code,
                "name": row.get("name"),
                "currency": item.currency if item else None,
                "shares": row.get("shares"),
                "avg_cost": row.get("avg_cost"),
                "current_price": row.get("price"),
                "market_value": row.get("market_value"),
                "unrealized_pnl": row.get("profit_loss"),
                "unrealized_pnl_pct": row.get("profit_rate"),
                "current_total_weight": row.get("current_total_ratio"),
                "current_equity_weight": row.get("current_equity_ratio"),
                "target_total_weight": deviation.get("target_total_asset_ratio"),
                "target_equity_weight": target.get("target_weight"),
                "allocation_status": deviation.get("structure_status"),
                "target_progress_status": deviation.get("target_progress_status"),
                "target_completion_ratio": deviation.get("target_completion_ratio"),
                "price_data_status": (
                    "cost_basis_fallback" if code in missing_prices else "valid"
                ),
            })
        summary = allocation.get("portfolio_summary") or {}
        allocation_summary = allocation.get("allocation_summary") or {}
        return {
            "as_of": date.today().isoformat(),
            "total_assets": assets.get("total_asset"),
            "equity_value": assets.get("stock_value"),
            "cash": assets.get("cash"),
            "equity_ratio": assets.get("equity_ratio"),
            "cash_ratio": assets.get("cash_ratio"),
            "target_cash_ratio": (
                summary.get("target_cash_ratio")
                if summary.get("target_cash_ratio") is not None
                else allocation_summary.get("cash_target_weight")
            ),
            "positions": positions,
            "data_status": "partial" if missing_prices else "valid",
            "missing_price_codes": sorted(missing_prices),
        }

    @staticmethod
    def _plans(user_id: int) -> list[dict]:
        from monitor.services import plan_service

        rows = plan_service.list_plans(user_id).get("plans") or []
        return [{
            "plan_id": row.get("id"),
            "instrument_id": row.get("instrument_id"),
            "code": row.get("code"),
            "name": row.get("name"),
            "frequency": row.get("frequency"),
            "base_amount": row.get("amount"),
            "weekday": row.get("weekday"),
            "start_date": row.get("start_date"),
            "status": row.get("status"),
            "next_execution_date": row.get("next_investment_date"),
            "configured_boost_ratio": row.get("boost_ratio"),
            "boost_ratio_note": "计划配置值；当前建议倍率以 current_advice.final_multiplier 为准。",
        } for row in rows if row.get("status") == "active"]

    @staticmethod
    def _plan_overview(user_id: int) -> dict:
        from monitor.services import plan_service

        overview = plan_service.get_plan_overview(6, user_id)
        return {
            "as_of": overview.get("as_of"),
            "plan_counts": overview.get("plan_counts"),
            "contribution": overview.get("contribution"),
            "current_month": overview.get("current_month"),
            "execution": overview.get("execution"),
            "health_status": overview.get("health_status"),
            "data_status": overview.get("data_status"),
        }

    @staticmethod
    def _current_advice(user_id: int) -> dict:
        from monitor import database as db
        from monitor.services import dashboard_service

        dashboard = dashboard_service.get_dashboard(user_id)
        guide = dashboard.get("investment_guide") or {}
        dashboard_status = (dashboard.get("market_overview") or {}).get("data_status")
        catalog = {item.code: item for item in db.all_etf_info()}
        items = []
        for row in guide.get("items") or []:
            code = row.get("code")
            item = catalog.get(code)
            metrics = db.get_range_metrics(code, range_type="52w", limit=1)
            metric = metrics[0] if metrics else {}
            premium_analysis = row.get("premium_analysis") or {}
            report_date = row.get("report_date")
            items.append({
                "instrument_id": item.instrument_id if item else None,
                "code": code,
                "name": row.get("name"),
                "is_execution_day": row.get("is_execution_day"),
                "base_amount": row.get("base_dca_amount"),
                "rule_suggested_amount": row.get("rule_suggested_amount"),
                "funding_budget_amount": row.get("funding_budget_amount"),
                "suggested_amount": row.get("suggested_amount"),
                "action": row.get("action"),
                "final_multiplier": row.get("final_multiplier"),
                "market": {
                    "current_price": metric.get("current"),
                    "range": row.get("zone") or row.get("market_zone"),
                    "drawdown_from_52w_high_pct": row.get("pct_from_high"),
                    "range_position_pct": metric.get("position_pct"),
                    "as_of": report_date or metric.get("date"),
                    "data_status": (
                        "missing" if row.get("pct_from_high") is None else
                        "previous_report" if row.get("using_previous_report") else "valid"
                    ),
                },
                "premium": {
                    "premium_pct": row.get("premium_rate"),
                    "status": row.get("premium_status"),
                    "historical_percentile": premium_analysis.get("percentile"),
                    "as_of": report_date,
                    "data_status": premium_analysis.get("data_status") or (
                        "not_applicable" if row.get("premium_status") == "not_applicable"
                        else "missing"
                    ),
                },
                "allocation": {
                    "status": row.get("structure_status") or row.get("position_status"),
                    "target_progress_status": row.get("target_progress_status"),
                    "target_completion_ratio": row.get("target_completion_ratio"),
                },
                "reason_codes": row.get("reason_codes") or [],
                "reasons": row.get("reasons") or [],
                "explanation": row.get("explanation") or "",
            })
        return {
            "as_of": dashboard.get("as_of") or guide.get("date"),
            "data_status": dashboard_status or "unknown",
            "market_label": guide.get("market_label"),
            "regular_action": guide.get("regular_action"),
            "extra_action": guide.get("extra_action"),
            "premium_action": guide.get("premium_action"),
            "items": items,
        }

    @staticmethod
    def _executions(user_id: int, weeks: int = 12) -> list[dict]:
        from monitor import plan_execution_service

        end = date.today()
        start = end - timedelta(weeks=weeks)
        rows = plan_execution_service.list_execution_instances(
            user_id, start=start.isoformat(), end=end.isoformat())
        return [{
            "plan_execution_id": row.get("id"),
            "scheduled_date": row.get("scheduled_date"),
            "code": row.get("code"),
            "planned_amount": row.get("planned_amount"),
            "rule_suggested_amount": row.get("rule_suggested_amount"),
            "funding_budget_amount": row.get("funding_budget_amount"),
            "suggested_amount": row.get("suggested_amount"),
            "actual_amount": row.get("actual_amount"),
            "action": row.get("action"),
            "status": row.get("status"),
            "lifecycle_status": row.get("lifecycle_status"),
            "advice_reason": row.get("advice_reason"),
            "advice_generated_at": row.get("advice_generated_at"),
            "data_source": "frozen_plan_execution",
        } for row in rows]

    @staticmethod
    def _discipline() -> dict:
        from monitor import discipline

        result = discipline.compute_discipline(period="ytd")
        return {
            "period": result.get("period"),
            "total": result.get("total"),
            "by_code": result.get("by_code"),
            "source": result.get("source"),
        }

    @staticmethod
    def _monthly_reviews(message: str) -> list[dict]:
        from monitor.monthly_review import build_monthly_review

        today = date.today()
        months = 2 if any(word in message for word in ("上月", "上个月", "最近两个月")) else 1
        periods = []
        for offset in range(months):
            index = today.year * 12 + today.month - 1 - offset
            year, month0 = divmod(index, 12)
            periods.append((year, month0 + 1))
        return [CoachContextService._compact_review(
            build_monthly_review(year, month)) for year, month in periods]

    @staticmethod
    def _compact_review(review: dict) -> dict:
        feedback = review.get("recommendation_feedback") or {}
        discipline = review.get("discipline") or {}
        return {
            "period": f"{review.get('year'):04d}-{review.get('month'):02d}",
            "start": review.get("start"),
            "end": review.get("end"),
            "invested_amount": review.get("invested"),
            "planned_amount": feedback.get("planned_amount"),
            "rule_suggested_amount": feedback.get("rule_suggested_amount"),
            "suggested_amount": feedback.get("suggested_amount"),
            "actual_amount": feedback.get("actual_amount"),
            "base_execution_rate": feedback.get("base_execution_rate"),
            "suggested_execution_rate": feedback.get("suggested_execution_rate"),
            "manual_buy_amount": feedback.get("extra_manual_amount"),
            "extra_investment_amount": feedback.get("extra_amount"),
            "asset_change": review.get("asset_change"),
            "profit": review.get("profit"),
            "profit_note": review.get("profit_note"),
            "cash_flow": review.get("cash_flow"),
            "discipline": {
                "total": discipline.get("total"),
                "source": discipline.get("source"),
            },
            "advice_snapshot_available": feedback.get("snapshot_available"),
        }
