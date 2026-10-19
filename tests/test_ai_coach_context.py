from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from monitor.ai.coach_context import CoachContextService
from monitor.ai.schemas import CoachQuestionType


class CoachContextTests(unittest.TestCase):
    @patch.object(CoachContextService, "_current_advice")
    @patch.object(CoachContextService, "_plans")
    @patch.object(CoachContextService, "_portfolio")
    @patch.object(CoachContextService, "_funds")
    @patch.object(CoachContextService, "_meta")
    def test_advice_context_uses_only_authenticated_user(
        self, meta, funds, portfolio, plans, advice,
    ) -> None:
        meta.return_value = {"context_version": "1.0", "generated_at": "now"}
        funds.return_value = {"available_cash": 100}
        portfolio.return_value = {"positions": []}
        plans.return_value = []
        advice.return_value = {"items": []}

        context = CoachContextService().build(
            71, CoachQuestionType.CURRENT_ADVICE, "这周怎么投")

        funds.assert_called_once_with(71)
        portfolio.assert_called_once_with(71)
        plans.assert_called_once_with(71)
        advice.assert_called_once_with(71)
        serialized = str(context).lower()
        for forbidden in ("email", "token", "session", "api_key", "验证码"):
            self.assertNotIn(forbidden, serialized)

    @patch("monitor.funding_capacity.build_funding_status")
    @patch("monitor.database.get_cash_plan")
    def test_funds_keep_three_monthly_concepts_separate(
        self, cash_plan, funding_status,
    ) -> None:
        cash_plan.return_value = {
            "monthly_invest_capacity": 20000,
            "investment_capacity_source": "salary",
        }
        funding_status.return_value = {
            "as_of": "2026-08-20",
            "cash_reserve": {
                "current_cash": 100000, "min_cash": 50000,
                "available_cash": 50000, "monthly_investment_demand": 34000,
                "static_coverage_months": 1.5,
                "coverage_with_inflow_months": 2.0,
                "cash_reserve_status": "attention", "label": "需关注",
                "description": "现金覆盖期需要关注", "future_income_included": False,
            },
            "monthly_budget": {
                "configured": True, "planned_amount": 15000, "actual_amount": 10000,
            },
        }

        result = CoachContextService._funds(71)

        self.assertEqual(result["monthly_invest_capacity"], 20000)
        self.assertEqual(result["monthly_account_funding_plan"], 15000)
        self.assertEqual(result["active_plan_monthly_demand"], 34000)
        cash_plan.assert_called_once_with(71)

    @patch("monitor.database.get_range_metrics")
    @patch("monitor.database.all_etf_info")
    @patch("monitor.services.dashboard_service.get_dashboard")
    def test_current_advice_reuses_dashboard_and_preserves_data_status(
        self, dashboard, catalog, metrics,
    ) -> None:
        catalog.return_value = [SimpleNamespace(code="513050", instrument_id=9)]
        metrics.return_value = [{
            "current": 1.1, "position_pct": 23.0, "date": "2026-08-19",
        }]
        dashboard.return_value = {
            "as_of": "2026-08-20",
            "market_overview": {"data_status": "fresh"},
            "investment_guide": {"items": [{
                "code": "513050", "name": "中概互联网ETF",
                "is_execution_day": True, "base_dca_amount": 2000,
                "rule_suggested_amount": 3400, "funding_budget_amount": 3000,
                "suggested_amount": 3000, "action": "increase_dca",
                "final_multiplier": 1.5, "zone": "opportunity",
                "pct_from_high": -22.0, "report_date": "2026-08-19",
                "using_previous_report": True, "premium_rate": 0.8,
                "premium_status": "normal",
                "premium_analysis": {"percentile": 31.0, "data_status": "ok"},
                "structure_status": "structure_underweight",
                "target_completion_ratio": 0.72,
                "reason_codes": ["MARKET_OPPORTUNITY"],
                "reasons": ["市场进入机会区域"], "explanation": "按系统建议执行",
            }]},
        }

        result = CoachContextService._current_advice(71)

        dashboard.assert_called_once_with(71)
        item = result["items"][0]
        self.assertEqual(item["suggested_amount"], 3000)
        self.assertEqual(item["market"]["data_status"], "previous_report")
        self.assertEqual(item["premium"]["data_status"], "ok")

    @patch("monitor.plan_execution_service.list_execution_instances")
    def test_execution_history_reads_frozen_snapshots(self, executions) -> None:
        executions.return_value = [{
            "id": 3, "scheduled_date": "2026-08-14", "code": "513050",
            "planned_amount": 2000, "rule_suggested_amount": 3400,
            "funding_budget_amount": 3000, "suggested_amount": 3000,
            "actual_amount": 3000, "action": "increase_dca",
            "status": "completed", "lifecycle_status": "active",
            "advice_reason": "历史固化原因", "advice_generated_at": "2026-08-14 09:00:00",
        }]

        result = CoachContextService._executions(71)

        self.assertEqual(result[0]["advice_reason"], "历史固化原因")
        self.assertEqual(result[0]["data_source"], "frozen_plan_execution")
        args, kwargs = executions.call_args
        self.assertEqual(args[0], 71)
        self.assertIn("start", kwargs)
        self.assertIn("end", kwargs)


if __name__ == "__main__":
    unittest.main()
