"""
长期逻辑分析模块

回答一个核心问题：
  "这个 ETF / 股票的长期投资逻辑是否仍然成立？"

方法：
  1. 静态知识库（ETF_PROFILES）：存储主流 ETF 的主题、驱动力、风险
  2. 量化健康检查：用历史数据验证"长期增长"是否仍在轨道上

注意：
  - 本模块不预测未来涨跌
  - 长期逻辑基于行业趋势和历史数据，需配合宏观判断使用
  - 未收录的股票代码走"通用分析"路径
  - 用户可自行扩展 ETF_PROFILES

扩展方式：
  在 ETF_PROFILES 中添加新条目即可，格式参考现有内容。
"""

import numpy as np
import pandas as pd


# ─────────────────────────── ETF 知识库 ────────────────────────────

ETF_PROFILES: dict[str, dict] = {
    "QQQ": {
        "name": "纳斯达克100 ETF（Invesco QQQ）",
        "theme": "科技成长",
        "description": "跟踪纳斯达克100指数，覆盖美国最大的100家非金融上市公司，重仓科技股。",
        "drivers": [
            "AI与算力基础设施（NVIDIA、Meta、微软等主导）",
            "云计算持续渗透（AWS、Azure、Google Cloud）",
            "半导体需求长期增长",
            "软件即服务（SaaS）商业模式的高利润率",
        ],
        "long_term_thesis": (
            "数字化转型是不可逆的长期趋势，科技公司的盈利能力和现金流远强于传统行业。"
            "AI浪潮进一步加速了科技公司的竞争优势集中化，长期复利逻辑仍然成立。"
        ),
        "key_risks": [
            "利率上升会压制高估值成长股（科技股对利率高度敏感）",
            "反垄断和科技监管政策风险（美国、欧盟均有加强趋势）",
            "持仓集中度高：前10只股票占比超55%，分散化不足",
            "科技板块轮动：极度过热后历史上曾出现50%+的深度回调",
        ],
        "suitable_for": "适合长期（5年以上）持有，可承受30%+短期回撤的投资者",
    },
    "SPY": {
        "name": "标普500 ETF（SPDR S&P 500）",
        "theme": "美股大盘宽基",
        "description": "跟踪标普500指数，覆盖美国市值最大的500家上市公司，是全球最广泛的基准指数。",
        "drivers": [
            "美国经济长期增长（历史上平均每年GDP增长约2%~3%）",
            "企业盈利持续增长（标普500成分股平均EPS长期上升）",
            "全球资本持续流入美元资产",
            "科技股权重上升（科技板块占标普500约30%）",
        ],
        "long_term_thesis": (
            "标普500过去100年+的历史证明，长期持有是最稳健的财富积累方式之一。"
            "美国企业的创新能力和全球竞争力是指数长期增长的核心驱动力。"
        ),
        "key_risks": [
            "经济衰退期间企业盈利下滑，指数可能回调30%~50%",
            "通货膨胀侵蚀实际购买力",
            "地缘政治风险（对全球供应链影响）",
            "美元走弱影响以美元计价的海外投资者收益",
        ],
        "suitable_for": "适合所有长期投资者，是资产配置的核心底仓选择",
    },
    "IWM": {
        "name": "罗素2000 ETF（iShares Russell 2000）",
        "theme": "美股小盘成长",
        "description": "跟踪罗素2000指数，覆盖美国约2000家小市值上市公司，代表美国本土经济活力。",
        "drivers": [
            "美国本土消费和服务业增长",
            "小公司在经济扩张期的高弹性增长",
            "并购重组（小公司更容易成为收购目标）",
        ],
        "long_term_thesis": (
            "小盘股在经济扩张周期表现优于大盘，适合风险偏好较高、追求超额收益的投资者。"
            "但波动性显著高于大盘，需要更长的持有周期来平滑风险。"
        ),
        "key_risks": [
            "对经济衰退和利率上升更敏感，回调幅度通常大于大盘",
            "流动性相对较差（相对大盘ETF）",
            "单个公司基本面波动大，指数跟踪的分散化效果有限",
        ],
        "suitable_for": "适合作为核心底仓（SPY/QQQ）的卫星仓位，占比不超过20%",
    },
    "SOXX": {
        "name": "费城半导体ETF（iShares PHLX Semiconductor）",
        "theme": "半导体行业",
        "description": "跟踪费城半导体指数，重仓英伟达、AMD、博通、台积电等全球芯片巨头。",
        "drivers": [
            "AI训练与推理对GPU算力的指数级需求增长",
            "数据中心建设加速（超大规模云厂商持续资本投入）",
            "汽车电动化和智能化拉动芯片需求",
            "消费电子复苏周期",
        ],
        "long_term_thesis": (
            "芯片是AI时代的'石油'，半导体是整个科技生态系统的基础设施。"
            "虽然行业有明显周期性，但AI驱动的长期需求增长使其上限大幅提升。"
        ),
        "key_risks": [
            "行业周期性极强，库存调整期可能导致股价腰斩",
            "中美贸易摩擦和芯片出口管制风险",
            "台积电地缘政治风险（台海局势）",
            "单一行业集中风险：科技周期下行时回撤可达50%+",
        ],
        "suitable_for": "适合对半导体行业有深度理解的投资者，建议仓位不超过总资产20%",
    },
    "GLD": {
        "name": "黄金ETF（SPDR Gold Shares）",
        "theme": "避险资产 / 通胀对冲",
        "description": "直接持有实物黄金，每份代表约1/10盎司黄金，是最主流的黄金投资工具。",
        "drivers": [
            "全球地缘政治不确定性上升时的避险需求",
            "通货膨胀预期（黄金是传统的通胀对冲工具）",
            "美元走弱（金价与美元通常负相关）",
            "央行购金需求（新兴市场央行持续增加黄金储备）",
        ],
        "long_term_thesis": (
            "黄金本身不产生现金流，但作为价值储存工具已有数千年历史。"
            "在投资组合中配置10%~15%的黄金，有助于降低整体波动率（与股市低相关性）。"
        ),
        "key_risks": [
            "不产生利息或分红，持有有机会成本",
            "美联储加息周期通常对金价构成压力",
            "不适合作为增长性核心资产",
        ],
        "suitable_for": "适合作为资产配置中的防御性对冲仓位，而非增长型核心资产",
    },
    "TLT": {
        "name": "20年期美国国债ETF（iShares 20+ Year Treasury Bond）",
        "theme": "长期国债 / 避险资产",
        "description": "跟踪20年以上期限美国国债，是市场最常用的利率敏感型债券工具。",
        "drivers": [
            "美联储降息周期（债券价格与利率反向运动）",
            "经济衰退避险需求",
            "全球'美元荒'时期资金涌入美债",
        ],
        "long_term_thesis": (
            "长期美债是资产配置中最经典的'股债对冲'工具，与股市负相关性在低利率时代表现显著。"
            "但高利率时代TLT本身也会亏损，需要根据利率周期动态配置。"
        ),
        "key_risks": [
            "利率上升周期中价格大幅下跌（对利率极度敏感）",
            "通胀侵蚀固定收益的实际购买力",
            "美国财政赤字扩大可能导致长端利率上升",
        ],
        "suitable_for": "适合在美联储降息预期明确时增配，而非作为长期持有的底仓",
    },

    # ─── A股宽基 ──────────────────────────────────────────────────

    "510300": {
        "name": "华泰柏瑞沪深300ETF（510300）",
        "theme": "中国核心资产",
        "description": "跟踪沪深300指数，覆盖A股市值最大的300家上市公司，代表中国经济核心资产。",
        "drivers": [
            "中国GDP增长带动企业盈利改善",
            "政策支持：国内机构资金（险资、社保）长期配置需求",
            "经济结构转型：高端制造、消费升级、新能源",
            "居民储蓄向权益资产转移的长期趋势",
        ],
        "long_term_thesis": (
            "沪深300代表中国头部上市公司，长期跟随中国经济增长。"
            "A股历史上经历多次估值周期，从极度低估到高估再回归，"
            "长期持有并在低估值区间加仓的投资者通常获得较好回报。"
        ),
        "key_risks": [
            "宏观经济增速放缓，企业盈利增长受压",
            "房地产风险溢出对金融和消费的冲击",
            "地缘政治风险（中美关系、台海局势）",
            "A股市场情绪波动大，短期可能出现与基本面脱节的大幅回调",
        ],
        "suitable_for": "适合长期投资者作为中国资产的核心底仓，可结合估值周期动态定投",
    },

    "510500": {
        "name": "南方中证500ETF（510500）",
        "theme": "中国中小市值成长",
        "description": "跟踪中证500指数，覆盖沪深市场中等市值的500家上市公司，成长性强于大盘。",
        "drivers": [
            "中小企业在经济扩张期的高弹性增长",
            "专精特新政策支持中小科技企业",
            "新兴行业渗透率提升（新能源、数字经济）",
        ],
        "long_term_thesis": (
            "中证500包含更多细分行业龙头和成长型公司，在经济扩张周期通常跑赢沪深300。"
            "适合风险承受能力较强、追求超额收益的投资者。"
        ),
        "key_risks": [
            "相对大盘波动更大，熊市跌幅通常超过沪深300",
            "个别成份股退市或业绩爆雷影响指数",
            "流动性相对较差（尤其是成份股中的小市值标的）",
        ],
        "suitable_for": "适合作为沪深300的补充配置，占A股仓位的20%~40%，需承受更高波动",
    },

    # ─── 中概互联网 ───────────────────────────────────────────────

    "513050": {
        "name": "易方达中概互联ETF（513050）",
        "theme": "中国互联网平台",
        "description": (
            "QDII-ETF，跟踪恒生中国企业互联网指数，重仓腾讯、阿里、美团、京东等中国互联网巨头。"
            "底层资产在港股/美股交易，在A股市场以ETF形式购买。"
        ),
        "drivers": [
            "中国互联网平台商业化能力提升（广告、电商、云计算）",
            "AI与大模型在中国互联网生态的深度整合",
            "中国消费复苏带动平台交易量回升",
            "监管政策趋于稳定后估值修复空间",
            "港股市场流动性改善与南向资金流入",
        ],
        "long_term_thesis": (
            "中国互联网平台是中国14亿人口消费市场的数字化基础设施，护城河深厚。"
            "经历2021-2022年监管冲击后，行业格局更加稳固，头部平台盈利能力实际上在改善。"
            "长期来看，消费复苏 + AI应用落地 + 政策趋稳，是该资产重估的核心驱动力。"
            "注意：这是长期逻辑分析，不代表短期价格走势判断。"
        ),
        "key_risks": [
            "中国互联网监管政策仍存不确定性，可能出现新一轮合规整改",
            "中美关系紧张影响中概股估值（VIE结构法律风险）",
            "港股流动性受南向资金和外资情绪双重影响，波动极大",
            "部分平台增长天花板隐现，商业模式创新压力加大",
            "QDII额度限制可能导致ETF溢价交易",
        ],
        "suitable_for": "适合对中国互联网行业有深度理解、能承受50%以上回撤的投资者，建议仓位不超过20%",
    },

    "513180": {
        "name": "沪港深互联网ETF（513180）",
        "theme": "中国互联网平台",
        "description": "覆盖沪深港三市互联网企业，相比513050分散性更高，包含部分A股互联网标的。",
        "drivers": [
            "与513050类似，核心驱动为中国互联网平台复苏",
            "A股互联网标的提供额外分散化效果",
        ],
        "long_term_thesis": (
            "与513050逻辑相近，因覆盖范围更广，波动率略低于513050。"
            "同样需要关注监管政策和港股市场环境。"
        ),
        "key_risks": [
            "与513050相同的核心风险：政策、中美关系、港股流动性",
            "A股互联网成份相对较少，分散化效果有限",
        ],
        "suitable_for": "与513050类似，适合能接受高波动的长期配置者",
    },

    # ─── A股成长（创业板/科创）────────────────────────────────────

    "159915": {
        "name": "易方达创业板ETF（159915）",
        "theme": "中国创业板成长",
        "description": "跟踪创业板指数，覆盖深圳创业板100只代表性成长型上市公司，新能源、医药、科技权重高。",
        "drivers": [
            "新能源（光伏、储能、新能源车）政策支持与技术降本",
            "创新医药和医疗器械进口替代加速",
            "科技创新国产替代（半导体、工业软件）",
            "中国制造业高端化转型",
        ],
        "long_term_thesis": (
            "创业板代表中国最具活力的成长型企业，受益于国家创新驱动战略。"
            "经历2021-2022年大幅回调后，核心成份估值已大幅压缩，长期性价比提升。"
            "但波动率显著高于主板，需要较强的持有纪律。"
        ),
        "key_risks": [
            "业绩高增长难以持续，高PE估值脆弱",
            "行业政策变化风险（如新能源补贴退坡）",
            "市场风格切换（成长vs价值轮动）导致大幅跑输",
            "个别权重股业绩爆雷冲击指数",
        ],
        "suitable_for": "适合对中国成长行业有信心、可承受高波动的投资者，建议配合沪深300作为卫星仓位",
    },

    # ─── A股红利 ──────────────────────────────────────────────────

    "510880": {
        "name": "华泰柏瑞红利ETF（510880）",
        "theme": "A股高股息/价值",
        "description": "跟踪上证红利指数，选取A股股息率最高的50只股票，银行、能源、公用事业权重高。",
        "drivers": [
            "中国低利率环境下高股息资产的配置价值提升",
            "国企改革推动分红比例提升",
            "险资和养老金等机构对稳定分红资产的长期需求",
        ],
        "long_term_thesis": (
            "在利率下行周期中，高股息ETF因提供稳定现金流而具有较强的配置价值。"
            "适合以'股息再投资'方式实现长期复利增长，而非追求价格涨幅。"
        ),
        "key_risks": [
            "银行和能源权重高，行业集中风险",
            "利率上升时，高股息资产吸引力下降",
            "成份股业绩下滑可能导致分红削减",
        ],
        "suitable_for": "适合追求稳定现金流、风险偏好偏低的长期投资者，是A股防御性配置的好选择",
    },
}


# ─────────────────────────── 对外接口 ──────────────────────────────

def analyze_long_term_logic(ticker: str, df: pd.DataFrame,
                            profile: dict | None = None) -> dict:
    """
    分析该 ETF / 股票的长期投资逻辑是否仍成立。

    Args:
        ticker:  股票/ETF代码
        df:      历史OHLCV DataFrame
        profile: get_asset_profile(ticker) 的返回值（可选）；
                 用于获取 long_term_risk_note 等资产画像补充信息

    Returns:
        {
          "is_known": bool,
          "name": str,
          "theme": str,
          "drivers": list[str],
          "long_term_thesis": str,
          "key_risks": list[str],
          "suitable_for": str,
          "quant_check": dict,
          "conclusion": str,
          "risk_note": str | None,   # 特殊资产的风险提示（如政策周期影响）
        }
    """
    etf_profile = ETF_PROFILES.get(ticker.upper())
    quant = _quantitative_check(df)
    risk_note = profile.get("long_term_risk_note") if profile else None

    if etf_profile:
        conclusion = _build_conclusion(etf_profile, quant, risk_note)
        return {
            "is_known": True,
            "name": etf_profile["name"],
            "theme": etf_profile["theme"],
            "description": etf_profile["description"],
            "drivers": etf_profile["drivers"],
            "long_term_thesis": etf_profile["long_term_thesis"],
            "key_risks": etf_profile["key_risks"],
            "suitable_for": etf_profile["suitable_for"],
            "quant_check": quant,
            "conclusion": conclusion,
            "risk_note": risk_note,
        }
    else:
        return {
            "is_known": False,
            "name": ticker,
            "theme": "未知（未收录在知识库中）",
            "description": f"{ticker} 暂未收录在知识库中，以下为量化指标参考。",
            "drivers": ["请自行研究基本面和行业逻辑"],
            "long_term_thesis": "请参考量化健康检查，并结合基本面自行判断。",
            "key_risks": ["个股风险高于ETF，需深度研究公司基本面"],
            "suitable_for": "请根据个人风险偏好决定",
            "quant_check": quant,
            "conclusion": _generic_conclusion(quant),
            "risk_note": risk_note,
        }


# ─────────────────────────── 量化健康检查 ──────────────────────────

def _quantitative_check(df: pd.DataFrame) -> dict:
    """
    用历史价格数据验证"长期增长"是否仍在轨道上。

    这里的"量化检查"只是辅助参考，不能替代基本面分析。
    但价格本身包含了市场对未来的预期，是重要的参考信号。
    """
    close = df["Close"]
    current = float(close.iloc[-1])

    # 长期年化收益率（使用完整数据周期）
    years = len(close) / 252
    if years >= 1:
        total_return = (current / float(close.iloc[0]) - 1) * 100
        annual_return = ((1 + total_return / 100) ** (1 / years) - 1) * 100
    else:
        total_return = (current / float(close.iloc[0]) - 1) * 100
        annual_return = total_return

    # 历史最大回撤
    rolling_max = close.expanding().max()
    drawdown_series = (close - rolling_max) / rolling_max * 100
    max_drawdown = float(drawdown_series.min())

    # 当前距历史高点的回撤
    all_time_high = float(close.max())
    current_drawdown_from_ath = (current / all_time_high - 1) * 100

    # 是否仍在长期上升通道（价格在MA250之上）
    ma250 = close.rolling(250).mean().iloc[-1]
    above_ma250 = (not pd.isna(ma250)) and (current > float(ma250))

    # 过去1年（约252交易日）的表现
    if len(close) >= 252:
        return_1y = (current / float(close.iloc[-252]) - 1) * 100
    else:
        return_1y = total_return

    return {
        "data_years": round(years, 1),
        "total_return_pct": round(total_return, 1),
        "annual_return_pct": round(annual_return, 1),
        "max_drawdown_pct": round(max_drawdown, 1),
        "current_drawdown_from_ath_pct": round(current_drawdown_from_ath, 1),
        "return_1y_pct": round(return_1y, 1),
        "above_ma250": above_ma250,
        "trend_health": "健康" if above_ma250 and annual_return > 5 else
                        "注意" if above_ma250 else "偏弱",
    }


# ─────────────────────────── 结论生成 ──────────────────────────────

def _build_conclusion(profile: dict, quant: dict, risk_note: str | None = None) -> str:
    """为已知ETF生成长期逻辑结论（一句话总结）"""
    annual = quant["annual_return_pct"]
    above_ma250 = quant["above_ma250"]

    # 若资产存在政策/结构性因素导致历史指标失真，结论需加注说明
    if risk_note and annual < 5:
        return (
            f"历史年化收益{annual:.1f}%（受特殊因素影响，指标可能失真，"
            "请结合下方长期逻辑及风险提示综合判断）"
        )

    if annual >= 10 and above_ma250:
        return f"长期逻辑成立，量化指标健康（年化{annual:.1f}%，价格站上年线）"
    elif annual >= 5 and above_ma250:
        return f"长期逻辑基本成立，年化收益{annual:.1f}%，建议继续持有"
    elif annual >= 0:
        return f"长期逻辑尚存，但增速放缓（年化{annual:.1f}%），需关注基本面变化"
    else:
        return f"年化收益为负（{annual:.1f}%），长期逻辑需重新评估"


def _generic_conclusion(quant: dict) -> str:
    """为未知股票/ETF生成通用结论"""
    annual = quant["annual_return_pct"]
    above_ma250 = quant["above_ma250"]
    if annual >= 10 and above_ma250:
        return f"量化指标良好（年化{annual:.1f}%），但需自行验证基本面逻辑"
    elif annual >= 0:
        return f"历史年化收益{annual:.1f}%，建议深入研究基本面后再做决策"
    else:
        return f"历史年化收益为负，需谨慎评估是否符合长期投资逻辑"
