"""
投资建议模块（按投资者类型分层）

设计原则（面向长期 ETF 投资者，非短线交易者）：
  - 不输出"建议积极建仓"这类绝对化、择时化语言
  - 按投资者当前状态给出差异化建议：长期定投者 / 已有仓位者 / 空仓者
  - 建议以【综合评分 + 估值】为主轴，而非单一技术指标
  - 始终强调纪律：不因短期指标改变长期计划

输入来自 scoring.compute_score() 的综合状态，而不是原来的
(长期风险, 短期风险) 矩阵——那套框架偏交易，已废弃。
"""

from __future__ import annotations


# 综合状态 → 三类投资者的姿态（stance）与说明（detail）
# 措辞刻意保持"非绝对化"：用"适合/可考虑/倾向"，不用"必须/立即/积极"。
_ADVICE_BY_STATE: dict[str, dict] = {
    "极佳配置区域": {
        "dca":    ("适合继续投入，可考虑适度加码",
                   "综合处于历史较有利区域，定投可按计划执行，并在能力范围内适度提高每期金额。"),
        "holder": ("保持仓位，可逢低增配至目标配置",
                   "长期逻辑与当前性价比均占优，持有的同时可在回调时补至目标配置上限。"),
        "empty":  ("适合分批建立仓位",
                   "可分 4~6 批在数月内建立目标仓位，避免一次性择时；不必等待所谓的完美点位。"),
    },
    "适合长期投入": {
        "dca":    ("适合继续投入",
                   "定投按原计划执行即可，逢明显回调可小幅加码，无需因短期波动停投。"),
        "holder": ("保持或逢低增加",
                   "持有为主，价格回调时可分批小幅增配，不建议在此位置减仓。"),
        "empty":  ("分批建立仓位",
                   "建议以定投或分 3~4 批的方式建仓，用时间摊平成本，而非一次重仓。"),
    },
    "正常持有": {
        "dca":    ("维持定投计划",
                   "按原节奏继续定投，既不加速也不必暂停；纪律比择时更重要。"),
        "holder": ("保持仓位",
                   "维持现有配置，逢较深回调可小幅补仓，无需主动调整。"),
        "empty":  ("以定投方式缓慢建仓",
                   "当前性价比中性，建议用较小额定投分散入场，等更明确的估值/趋势信号再决定是否加速。"),
    },
    "谨慎增加仓位": {
        "dca":    ("维持基础定投，暂不加码",
                   "可维持最低额定投以保持纪律，但不建议在此阶段提高投入金额。"),
        "holder": ("保持核心仓位，谨慎追加",
                   "持有核心配置即可，暂缓大额追加；若已明显超配，可考虑回归标准配置。"),
        "empty":  ("小仓位试探为主",
                   "如需配置，先建立较小的观察仓（如目标仓位的 10%~20%），等条件改善再逐步加仓。"),
    },
    "高风险区域": {
        "dca":    ("维持最小额定投或暂停增额",
                   "长期定投者可保留最小额以维持纪律，但不建议在此阶段增加投入。"),
        "holder": ("控制仓位，注意风险敞口",
                   "重点关注长期逻辑是否仍成立；若已超配，可分批回归至配置下限以控制回撤。"),
        "empty":  ("暂缓建仓，等待更好位置",
                   "当前综合性价比偏低，倾向于等待估值/趋势改善后再考虑分批入场。"),
    },
}

_DISCIPLINE_NOTE = (
    "不建议因为短期指标（RSI、20 日涨幅、单周波动等）改变已经制定好的长期投资计划。"
    "长期定投最大的敌人，往往是看到短期波动就中断纪律。"
)


def get_investor_advice(scoring: dict, valuation: dict, market: dict) -> dict:
    """
    根据综合评分状态，生成按投资者类型分层的建议。

    Returns:
        {
          "state":       str,
          "composite":   int,
          "dca":    {"stance": str, "detail": str},   # 长期定投者
          "holder": {"stance": str, "detail": str},   # 已有仓位者
          "empty":  {"stance": str, "detail": str},   # 空仓者
          "valuation_note":  str | None,
          "discipline_note": str,
        }
    """
    state = scoring["state"]
    block = _ADVICE_BY_STATE.get(state, _ADVICE_BY_STATE["正常持有"])

    return {
        "state":           state,
        "composite":       scoring["composite"],
        "dca":             {"stance": block["dca"][0],    "detail": block["dca"][1]},
        "holder":          {"stance": block["holder"][0], "detail": block["holder"][1]},
        "empty":           {"stance": block["empty"][0],  "detail": block["empty"][1]},
        "valuation_note":  _valuation_note(valuation),
        "discipline_note": _DISCIPLINE_NOTE,
    }


def _valuation_note(valuation: dict) -> str | None:
    """当有真实估值数据时，补充一句面向长期投资者的估值提示。"""
    if not valuation.get("available"):
        return None
    rating = valuation.get("rating", "")
    idx = valuation.get("index_name", "该指数")
    if rating in ("低估", "合理偏低"):
        return (f"{idx}当前估值处于历史较低区间（{rating}），对长期投资者而言，"
                "在低估值区间坚持投入，历史上往往对应更好的长期回报——但估值低不代表短期不会更低。")
    if rating in ("合理偏高", "高估"):
        return (f"{idx}当前估值处于历史较高区间（{rating}）。长期投资者不必因此清仓，"
                "但在高估值区间宜放慢加仓节奏、降低对短期回报的预期。")
    return f"{idx}当前估值处于历史中性区间（{rating}），适合按纪律常态化投入。"
