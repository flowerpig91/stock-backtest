"""Small deterministic classifier used only to reduce context size."""
from __future__ import annotations

from monitor.ai.schemas import CoachQuestionType


_KEYWORDS = (
    (CoachQuestionType.MONTHLY_REVIEW,
     ("复盘", "这个月", "本月", "上个月", "上月", "月度", "哪里做得不好")),
    (CoachQuestionType.EXECUTION,
     ("执行", "没按计划", "没有按计划", "完成率", "漏投", "打卡", "纪律", "最近投得")),
    (CoachQuestionType.FUNDS,
     ("现金", "资金", "够不够", "还能投多久", "覆盖", "每个月投入", "投入太高", "安全垫")),
    (CoachQuestionType.PORTFOLIO,
     ("持仓", "仓位", "配置", "比例", "太多", "太少", "低配", "高配", "偏离")),
    (CoachQuestionType.CURRENT_ADVICE,
     ("为什么", "怎么投", "应该买", "建议", "投得更多", "投入更多", "减少", "本周", "这周", "今天")),
)


def classify_question(message: str) -> CoachQuestionType:
    normalized = message.strip().lower()
    for question_type, keywords in _KEYWORDS:
        if any(keyword in normalized for keyword in keywords):
            return question_type
    return CoachQuestionType.GENERAL
