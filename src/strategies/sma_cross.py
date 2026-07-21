"""
均线交叉策略（SMA Cross Strategy）

策略逻辑：
  - 快线（MA20）上穿慢线（MA60）→ 买入信号（Golden Cross，金叉）
  - 快线（MA20）下穿慢线（MA60）→ 卖出信号（Death Cross，死叉）
  - 每次信号触发时全仓操作（不做杠杆，不做空）

策略特点：
  - 属于"趋势跟踪"类策略，适合单边上涨行情（如美股长牛）
  - 信号滞后（均线是滞后指标），会错过顶部和底部
  - 在震荡横盘市场容易频繁触发信号，产生亏损交易
  - 适合作为理解策略框架的入门示例

参数说明：
  n_fast（快线周期）：越小信号越灵敏，但噪音越多
  n_slow（慢线周期）：越大信号越稳定，但滞后越严重
  常用组合：5/20、20/60、50/200（黄金交叉）
"""
from backtesting import Strategy
from backtesting.lib import crossover

from src.indicators import SMA


class SmaCrossStrategy(Strategy):
    # 类变量可通过 bt.optimize() 进行参数优化
    n_fast: int = 20   # 快线周期（天）
    n_slow: int = 60   # 慢线周期（天）

    def init(self):
        """
        初始化指标。
        self.I() 的作用：
          1. 注册指标，回测引擎会在每根 K 线前自动计算
          2. 指标会显示在 HTML 图表的价格图上
          3. name 参数控制图例显示名称
        """
        close = self.data.Close
        self.ma_fast = self.I(SMA, close, self.n_fast, name=f"SMA{self.n_fast}")
        self.ma_slow = self.I(SMA, close, self.n_slow, name=f"SMA{self.n_slow}")

    def next(self):
        """
        每根 K 线（每个交易日）执行一次。
        此时 self.data.Close[-1] 是当日收盘价，self.data.Close[-2] 是前一日，以此类推。

        crossover(a, b) 返回 True 的条件：
          上一根 K 线 a < b，且当前 K 线 a >= b（即 a 从下方穿越 b）
        """
        # 金叉：快线上穿慢线 → 建仓（仅在空仓时买入，避免重复下单）
        if crossover(self.ma_fast, self.ma_slow):
            if not self.position:
                self.buy()  # 默认使用约 99% 可用资金全仓买入

        # 死叉：慢线上穿快线（即快线下穿慢线）→ 清仓
        elif crossover(self.ma_slow, self.ma_fast):
            if self.position:
                self.position.close()  # 全部平仓
