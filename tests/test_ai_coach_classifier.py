from __future__ import annotations

import unittest

from monitor.ai.classifier import classify_question
from monitor.ai.coach_service import CoachService
from monitor.ai.schemas import CoachHistoryMessage, CoachQuestionType


class CoachQuestionClassifierTests(unittest.TestCase):
    def test_classifies_supported_question_types(self) -> None:
        cases = {
            "我的现金够不够，还能投多久？": CoachQuestionType.FUNDS,
            "我的持仓比例合理吗？": CoachQuestionType.PORTFOLIO,
            "为什么这周中概建议投入更多？": CoachQuestionType.CURRENT_ADVICE,
            "最近有没有经常没按计划执行？": CoachQuestionType.EXECUTION,
            "这个月投资复盘怎么样？": CoachQuestionType.MONTHLY_REVIEW,
            "帮我理解长期计划": CoachQuestionType.GENERAL,
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(classify_question(question), expected)

    def test_short_follow_up_inherits_latest_user_topic(self) -> None:
        history = [
            CoachHistoryMessage(role="user", content="我的持仓偏离目标了吗？"),
            CoachHistoryMessage(role="assistant", content="有一项配置偏高。"),
        ]

        result = CoachService._question_type("那第二点呢？", history)

        self.assertEqual(result, CoachQuestionType.PORTFOLIO)


if __name__ == "__main__":
    unittest.main()
