"""
资产画像模块（Asset Profiles）

系统的"大脑"配置层，回答三个问题：
  1. 这个资产是什么类型？
  2. 它的数据从哪里来？
  3. 它的风险特征是什么？

所有下游模块（数据加载、风险分析、仓位建议、报告生成）都从这里读取配置，
不在逻辑代码中写 if symbol == "513050" 这类硬编码。

扩展方式：
  添加新资产类型 → 在 ASSET_TYPE_CONFIGS 新增一个 key
  添加新 ticker  → 在 ASSET_PROFILES 新增一行 {"type": "...", ...}
  个股微调      → 在 ASSET_PROFILES 里覆盖某个字段值

字段说明（ASSET_TYPE_CONFIGS）：
  display_name       : 显示名称（中文）
  market             : 市场，"us" / "cn" / "hk"
  data_source        : 数据来源，"yfinance" / "akshare"
  rsi_cool           : RSI 低于此值 → 市场冷静/超卖
  rsi_normal_max     : RSI 低于此值 → 正常范围
  rsi_hot            : RSI 超过此值 → 偏热
  rsi_extreme        : RSI 超过此值 → 极度过热
  return_20d_hot     : 20日涨幅超过此值(%) → 动量过热
  vol_normal_max     : 年化波动率低于此值(%) → 正常
  vol_high           : 年化波动率超过此值(%) → 偏高
  ma120_dev_high     : 价格偏离MA120超过此值(%) → 中期偏离过大
  min_healthy_annual : 历史年化低于此值(%) → 长期表现偏弱
  long_term_risk_note: 长期风险特殊说明（可选），当标准指标不足以解释该资产特性时使用
  value_framing      : True = 深度折价时显示风险/赔率分析（适合周期性重创的资产）
"""

# ─────────────────────── 资产类型配置表 ────────────────────────────

ASSET_TYPE_CONFIGS: dict[str, dict] = {

    # ── 美国 ──────────────────────────────────────────────────────

    "us_growth_etf": {
        "display_name": "美股科技成长ETF",
        "market": "us",
        "data_source": "yfinance",
        # 成长ETF在牛市中可长期维持高RSI，阈值要高于宽基
        "rsi_cool": 35,
        "rsi_normal_max": 68,
        "rsi_hot": 78,
        "rsi_extreme": 85,
        "return_20d_hot": 15,
        # 成长ETF年化波动25%以内正常
        "vol_normal_max": 25,
        "vol_high": 42,
        "ma120_dev_high": 28,
        "min_healthy_annual": 10,
    },

    "us_broad_etf": {
        "display_name": "美股宽基ETF",
        "market": "us",
        "data_source": "yfinance",
        "rsi_cool": 38,
        "rsi_normal_max": 65,
        "rsi_hot": 73,
        "rsi_extreme": 80,
        "return_20d_hot": 9,
        # 宽基口径（面向长期投资者）：<20% 低波动，20~30% 正常，>30% 高波动
        "vol_low": 20,
        "vol_normal_max": 30,
        "vol_high": 45,
        "ma120_dev_high": 16,
        "min_healthy_annual": 7,
    },

    "us_dividend_etf": {
        "display_name": "美股股息/价值ETF",
        "market": "us",
        "data_source": "yfinance",
        # 高股息偏防御，RSI高了就算过热
        "rsi_cool": 40,
        "rsi_normal_max": 60,
        "rsi_hot": 68,
        "rsi_extreme": 74,
        "return_20d_hot": 7,
        "vol_normal_max": 13,
        "vol_high": 22,
        "ma120_dev_high": 10,
        "min_healthy_annual": 5,
    },

    "us_bond_etf": {
        "display_name": "美国债券ETF",
        "market": "us",
        "data_source": "yfinance",
        # 债券ETF的价格逻辑与股票相反（利率↑→价格↓），RSI阈值收紧
        "rsi_cool": 40,
        "rsi_normal_max": 58,
        "rsi_hot": 65,
        "rsi_extreme": 72,
        "return_20d_hot": 5,
        "vol_normal_max": 10,
        "vol_high": 18,
        "ma120_dev_high": 8,
        "min_healthy_annual": 3,
    },

    "us_sector_etf": {
        "display_name": "美股行业主题ETF",
        "market": "us",
        "data_source": "yfinance",
        # 行业ETF集中在单一板块，波动率比宽基高很多
        "rsi_cool": 35,
        "rsi_normal_max": 70,
        "rsi_hot": 80,
        "rsi_extreme": 87,
        "return_20d_hot": 18,
        "vol_normal_max": 28,
        "vol_high": 48,
        "ma120_dev_high": 32,
        "min_healthy_annual": 8,
    },

    "us_commodity_etf": {
        "display_name": "大宗商品ETF",
        "market": "us",
        "data_source": "yfinance",
        "rsi_cool": 38,
        "rsi_normal_max": 62,
        "rsi_hot": 70,
        "rsi_extreme": 78,
        "return_20d_hot": 12,
        "vol_normal_max": 20,
        "vol_high": 36,
        "ma120_dev_high": 18,
        "min_healthy_annual": 4,
    },

    # ── A股 / 港股 ────────────────────────────────────────────────

    "cn_broad_etf": {
        "display_name": "A股宽基ETF",
        "market": "cn",
        "data_source": "akshare",
        # A股情绪驱动更强，RSI区间比美股更宽
        "rsi_cool": 42,
        "rsi_normal_max": 62,
        "rsi_hot": 73,
        "rsi_extreme": 82,
        "return_20d_hot": 14,
        # 宽基口径：<20% 低波动，20~30% 正常，>30% 高波动
        "vol_low": 20,
        "vol_normal_max": 30,
        "vol_high": 48,
        "ma120_dev_high": 22,
        "min_healthy_annual": 5,
    },

    "cn_growth_etf": {
        "display_name": "A股成长ETF（创业板/科创）",
        "market": "cn",
        "data_source": "akshare",
        # 创业板/科创板波动率更高，风格切换剧烈
        "rsi_cool": 38,
        "rsi_normal_max": 62,
        "rsi_hot": 76,
        "rsi_extreme": 84,
        "return_20d_hot": 20,
        "vol_normal_max": 30,
        "vol_high": 52,
        "ma120_dev_high": 30,
        "min_healthy_annual": 5,
    },

    "cn_dividend_etf": {
        "display_name": "A股红利/价值ETF",
        "market": "cn",
        "data_source": "akshare",
        "rsi_cool": 42,
        "rsi_normal_max": 60,
        "rsi_hot": 70,
        "rsi_extreme": 78,
        "return_20d_hot": 10,
        "vol_normal_max": 16,
        "vol_high": 30,
        "ma120_dev_high": 14,
        "min_healthy_annual": 5,
    },

    "cn_internet_etf": {
        "display_name": "中概互联网ETF",
        "market": "cn",        # 在A股市场交易，但底层资产为港股/美股中概
        "data_source": "akshare",
        # 受政策周期+港股流动性双重影响，RSI波动范围极宽
        "rsi_cool": 38,
        "rsi_normal_max": 60,
        "rsi_hot": 76,
        "rsi_extreme": 84,
        "return_20d_hot": 22,
        "vol_normal_max": 35,
        "vol_high": 60,
        "ma120_dev_high": 38,
        # 受2021-2022监管冲击，历史年化已失真，降低健康线
        "min_healthy_annual": 3,
        # 特殊说明：标准指标不足以描述该资产的风险特征
        "long_term_risk_note": (
            "中概互联网ETF受政策周期影响显著，2021-2022年监管冲击导致历史收益数据失真。"
            "跌破年线或历史年化为负，不一定意味着长期逻辑失效。"
            "建议重点关注：① 中国互联网监管政策走向  ② 平台公司盈利恢复进度  ③ 港股市场流动性环境。"
        ),
        # 允许在深度折价时显示'风险/赔率'补充分析
        "value_framing": True,
    },

    "cn_sector_etf": {
        "display_name": "A股行业ETF",
        "market": "cn",
        "data_source": "akshare",
        "rsi_cool": 38,
        "rsi_normal_max": 63,
        "rsi_hot": 76,
        "rsi_extreme": 84,
        "return_20d_hot": 20,
        "vol_normal_max": 30,
        "vol_high": 55,
        "ma120_dev_high": 30,
        "min_healthy_annual": 4,
    },

    "hk_broad_etf": {
        "display_name": "港股宽基ETF",
        "market": "hk",
        "data_source": "yfinance",  # 港股ETF通常可用yfinance以.HK后缀获取
        "rsi_cool": 40,
        "rsi_normal_max": 62,
        "rsi_hot": 72,
        "rsi_extreme": 80,
        "return_20d_hot": 15,
        "vol_normal_max": 25,
        "vol_high": 42,
        "ma120_dev_high": 25,
        "min_healthy_annual": 4,
        "value_framing": True,   # 港股长期折价，深度回调时需看赔率
    },
}

# 未收录的 ticker 使用此类型作为 fallback
DEFAULT_TYPE = "us_broad_etf"


# ─────────────────────── Ticker 配置表 ─────────────────────────────
# 格式：{"type": "类型key", ...可选字段覆盖}
# 覆盖字段：只写与类型默认值不同的字段，例如 {"type": "...", "rsi_hot": 76}

ASSET_PROFILES: dict[str, dict] = {

    # ── 美股科技成长 ──────────────────────────────────────────────
    "QQQ":   {"type": "us_growth_etf"},
    "QQQM":  {"type": "us_growth_etf"},
    "VGT":   {"type": "us_growth_etf"},
    "XLK":   {"type": "us_growth_etf"},
    "ONEQ":  {"type": "us_growth_etf"},

    # ── 美股宽基 ──────────────────────────────────────────────────
    "SPY":   {"type": "us_broad_etf"},
    "VOO":   {"type": "us_broad_etf"},
    "VTI":   {"type": "us_broad_etf"},
    "IVV":   {"type": "us_broad_etf"},
    "DIA":   {"type": "us_broad_etf"},
    "IWM":   {"type": "us_broad_etf", "rsi_hot": 76},  # 小盘弹性稍大
    "MDY":   {"type": "us_broad_etf"},

    # ── 美股股息/价值 ─────────────────────────────────────────────
    "SCHD":  {"type": "us_dividend_etf"},
    "VYM":   {"type": "us_dividend_etf"},
    "DVY":   {"type": "us_dividend_etf"},
    "HDV":   {"type": "us_dividend_etf"},
    "DGRO":  {"type": "us_dividend_etf"},

    # ── 美国债券 ──────────────────────────────────────────────────
    "TLT":   {"type": "us_bond_etf"},
    "BND":   {"type": "us_bond_etf"},
    "AGG":   {"type": "us_bond_etf"},
    "IEF":   {"type": "us_bond_etf"},
    "SHY":   {"type": "us_bond_etf"},
    "GOVT":  {"type": "us_bond_etf"},

    # ── 美股行业主题 ──────────────────────────────────────────────
    "SOXX":  {"type": "us_sector_etf"},
    "ARKK":  {"type": "us_sector_etf", "vol_high": 65},
    "XLE":   {"type": "us_sector_etf"},
    "XLV":   {"type": "us_sector_etf", "vol_normal_max": 18},  # 医疗偏防御
    "XLF":   {"type": "us_sector_etf"},
    "IBB":   {"type": "us_sector_etf"},

    # ── 美股中概（在美上市）────────────────────────────────────────
    "KWEB":  {"type": "us_sector_etf",
              "long_term_risk_note": "KWEB跟踪中国互联网，受监管周期影响，历史年化数据失真。",
              "value_framing": True},
    "MCHI":  {"type": "us_sector_etf", "value_framing": True},
    "FXI":   {"type": "us_sector_etf", "value_framing": True},
    "EEM":   {"type": "us_broad_etf",  "value_framing": True},
    "VWO":   {"type": "us_broad_etf",  "value_framing": True},

    # ── 大宗商品 ──────────────────────────────────────────────────
    "GLD":   {"type": "us_commodity_etf"},
    "SLV":   {"type": "us_commodity_etf"},
    "GDX":   {"type": "us_commodity_etf"},
    "USO":   {"type": "us_commodity_etf"},

    # ── 美股大型个股（参考相近ETF类型，个股风险更高）─────────────────
    "AAPL":  {"type": "us_growth_etf",  "rsi_hot": 75},
    "MSFT":  {"type": "us_growth_etf",  "rsi_hot": 75},
    "GOOGL": {"type": "us_growth_etf",  "rsi_hot": 75},
    "AMZN":  {"type": "us_growth_etf",  "rsi_hot": 75},
    "META":  {"type": "us_growth_etf",  "rsi_hot": 76},
    "NVDA":  {"type": "us_sector_etf",  "rsi_extreme": 88, "vol_high": 70},
    "TSLA":  {"type": "us_sector_etf",  "rsi_extreme": 88, "vol_high": 75},

    # ── A股宽基 ───────────────────────────────────────────────────
    "510300": {"type": "cn_broad_etf"},   # 华泰柏瑞沪深300ETF
    "510500": {"type": "cn_broad_etf"},   # 南方中证500ETF
    "000300": {"type": "cn_broad_etf"},   # 沪深300指数（非ETF，回测用）
    "510050": {"type": "cn_broad_etf"},   # 华夏上证50ETF

    # ── A股成长 ───────────────────────────────────────────────────
    "159915": {"type": "cn_growth_etf"},  # 易方达创业板ETF
    "588000": {"type": "cn_growth_etf"},  # 华夏科创50ETF
    "588080": {"type": "cn_growth_etf"},  # 易方达科创板50ETF

    # ── A股红利 ───────────────────────────────────────────────────
    "510880": {"type": "cn_dividend_etf"},  # 华泰柏瑞红利ETF
    "012643": {"type": "cn_dividend_etf"},  # 富国中证红利ETF（示例）

    # ── 中概互联网 ────────────────────────────────────────────────
    "513050": {"type": "cn_internet_etf"},  # 易方达中概互联ETF（QDII）
    "513180": {"type": "cn_internet_etf"},  # 沪港深互联网ETF
    "159605": {"type": "cn_internet_etf"},  # 华夏恒生互联网ETF

    # ── A股上市的海外指数 QDII-ETF（数据走 akshare，风险画像沿用美股宽基/成长）──
    "513650": {"type": "us_broad_etf",  "data_source": "akshare", "market": "cn"},  # 标普500 QDII（南方）
    "513500": {"type": "us_broad_etf",  "data_source": "akshare", "market": "cn"},  # 标普500 QDII（博时）
    "513100": {"type": "us_growth_etf", "data_source": "akshare", "market": "cn"},  # 纳指100 QDII

    # ── A股行业 ───────────────────────────────────────────────────
    "512880": {"type": "cn_sector_etf"},  # 国泰中证全指证券ETF
    "159869": {"type": "cn_sector_etf"},  # 银华中证新能源ETF
    "515790": {"type": "cn_sector_etf"},  # 华夏中证新能源ETF

    # ── 港股 ──────────────────────────────────────────────────────
    "2800.HK": {"type": "hk_broad_etf"},   # 盈富基金（恒生指数ETF）
    "3033.HK": {"type": "hk_broad_etf"},   # 南方恒生科技ETF
}


# ─────────────────────── 对外接口 ───────────────────────────────────

def get_asset_profile(ticker: str) -> dict:
    """
    获取指定 ticker 的完整资产画像（类型默认值 + 个股覆盖值合并）。

    未收录的 ticker 自动使用 DEFAULT_TYPE（us_broad_etf）兜底，
    不会抛出异常，保证系统始终有合理的配置可用。

    Returns:
        包含该资产完整配置的字典，含风险参数、市场信息、数据源等。
    """
    per_ticker = ASSET_PROFILES.get(ticker.upper(), {})
    asset_type = per_ticker.get("type", DEFAULT_TYPE)

    # 从类型默认值开始复制，再用个股级配置覆盖
    profile = dict(ASSET_TYPE_CONFIGS[asset_type])
    profile["asset_type"]  = asset_type
    profile["ticker"]      = ticker.upper()

    for key, val in per_ticker.items():
        if key != "type":
            profile[key] = val

    return profile
