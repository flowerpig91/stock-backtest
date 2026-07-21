# AI ETF 风险分析助手

面向长期投资者的 ETF 风险分析工具。帮助回答：当前风险大不大？适合什么仓位？长期逻辑是否仍成立？

> 不预测明天涨跌，不生成短线信号。聚焦风险控制、市场状态和长期配置纪律。

---

## 安装

**前提：** Python 3.10+

```bash
# 进入项目目录
cd stock-backtest

# 创建虚拟环境（推荐）
python -m venv .venv
source .venv/bin/activate     # macOS / Linux
# .venv\Scripts\activate      # Windows

# 安装依赖
pip install -r requirements.txt
```

---

## 快速运行

```bash
# 最简用法：风险分析 + 回测
python main.py --ticker QQQ

# 纯风险分析模式（跳过回测，速度更快）
python main.py --ticker QQQ --no-backtest

# 指定历史数据区间
python main.py --ticker SPY --start 2018-01-01 --end 2025-01-01

# 跳过 HTML 图表
python main.py --ticker NVDA --no-plot
```

### 所有参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `--ticker` | 股票/ETF 代码（必填） | — |
| `--start` | 数据开始日期 | `2015-01-01` |
| `--end` | 数据结束日期 | `2025-01-01` |
| `--cash` | 回测初始资金 | `100000` |
| `--commission` | 回测手续费率 | `0.001` |
| `--no-backtest` | 跳过均线策略回测 | 否 |
| `--no-plot` | 跳过生成 HTML 图表 | 否 |

---

## 输出说明

运行结束后会输出：

1. **终端报告** — 市场状态、风险评分、仓位建议、长期逻辑、回测参考
2. **`reports/{TICKER}_risk_report.md`** — 完整 Markdown 风险分析报告
3. **`reports/{TICKER}_backtest.html`** — 交互式 K 线图表（需回测时生成）

### 核心指标解读

| 指标 | 含义 |
|------|------|
| 长期趋势 | 价格与MA120/MA250的关系，判断牛市/熊市/震荡 |
| 短期情绪 | RSI + 近期涨幅 + 波动率，判断市场情绪温度 |
| 风险评分 | 0~100分，越高越需谨慎；35以下低风险，60以上高风险 |
| 建议仓位 | 根据风险评分给出持仓比例区间，而非精确点位 |
| 长期结论 | 该ETF的长期投资逻辑是否在量化层面仍然成立 |

---

## 项目结构

```
stock-backtest/
├── main.py                  # 命令行入口，串联所有步骤
├── config.py                # 全局配置（路径、默认参数）
├── requirements.txt
├── data/                    # 行情数据缓存（自动创建）
├── reports/                 # 报告输出（Markdown + HTML）
└── src/
    ├── data_loader.py           # yfinance 数据下载与缓存
    ├── market_analysis.py       # ★ 市场状态分析（趋势/情绪/风险评分）
    ├── position_advisor.py      # ★ 仓位建议与操作建议
    ├── long_term_logic.py       # ★ 长期逻辑分析（ETF知识库）
    ├── indicators.py            # 技术指标函数（SMA/EMA/RSI）
    ├── backtest_runner.py       # 均线策略回测（辅助参考）
    ├── report.py                # 报告生成（终端 + Markdown）
    └── strategies/
        └── sma_cross.py         # SMA20/60 均线交叉策略
```

---

## 已收录 ETF 知识库

`src/long_term_logic.py` 内置以下 ETF 的主题、驱动力、风险分析：

| 代码 | 名称 | 主题 |
|------|------|------|
| QQQ | 纳斯达克100 ETF | 科技成长 |
| SPY | 标普500 ETF | 美股大盘宽基 |
| IWM | 罗素2000 ETF | 美股小盘成长 |
| SOXX | 费城半导体 ETF | 半导体行业 |
| GLD | 黄金 ETF | 避险/通胀对冲 |
| TLT | 20年期美国国债 ETF | 长期国债 |

其他代码会走"通用分析"路径，输出量化健康指标。

---

## 扩展方向

### 1. 扩充 ETF 知识库

在 `src/long_term_logic.py` 的 `ETF_PROFILES` 字典中添加新条目即可：

```python
"VNQ": {
    "name": "Vanguard 房地产 ETF",
    "theme": "REITs / 房地产",
    "drivers": ["租金收入增长", "美联储降息周期利好", ...],
    ...
}
```

### 2. 自定义风险评分权重

在 `src/market_analysis.py` 中调整各 `_score_*` 函数的分值区间，
或修改风险等级的阈值（当前 35/60 分界）。

### 3. 多 ETF 横向对比

写一个 `compare.py`，循环运行多个 ticker，
汇总风险评分和建议仓位到同一张表格做对比。

### 4. 定投回测

在 `src/strategies/` 下新建 `dca_strategy.py`，
在 `next()` 中每月固定日期买入固定金额，对比一次性买入。

### 5. Claude AI 生成自然语言报告

将 `market`、`advice`、`logic` 字典序列化，
通过 Anthropic API 发给 Claude，让模型生成面向投资者的自然语言解读：

```python
import anthropic

client = anthropic.Anthropic()
prompt = f"以下是 {ticker} 的风险分析数据：{data}\n请用通俗语言解读..."
message = client.messages.create(
    model="claude-opus-4-7",
    max_tokens=1024,
    messages=[{"role": "user", "content": prompt}]
)
```

### 6. 加入估值指标（P/E、P/B）

通过 `yfinance.Ticker(ticker).info` 获取市盈率等基本面数据，
纳入风险评分的估值维度。

---

## 常见问题

**Q: 下载数据报错？**
A: 检查网络连接；确认股票代码正确（美股直接写代码，如 `QQQ`）；确认该股票在指定日期已上市。

**Q: 打开 HTML 图表空白？**
A: 用 Chrome 或 Firefox 打开，Safari 偶有兼容问题。

**Q: `data/` 里有缓存怎么刷新？**
A: 删除对应的 `.csv` 文件，再次运行会重新下载。
