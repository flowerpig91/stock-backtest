"""
技术指标模块

提供可在 backtesting.py 策略中通过 self.I() 调用的指标函数。

backtesting.py 的 self.I(func, *args) 约定：
  - func 第一个参数接收 numpy 数组（通常是 Close 价格序列）
  - 返回值也是 numpy 数组，长度与输入相同
  - NaN 值会被 backtesting.py 自动跳过（不触发 next()）

金融术语简介：
  SMA（Simple Moving Average）：简单移动平均，过去 N 天收盘价的算术平均。
  EMA（Exponential Moving Average）：指数移动平均，近期价格权重更高，反应更灵敏。
  RSI（Relative Strength Index）：相对强弱指数，衡量超买/超卖程度，范围 0~100。
  MACD：趋势跟踪指标，由快 EMA、慢 EMA 和信号线组成。
"""
import numpy as np
import pandas as pd


def SMA(arr: np.ndarray, period: int) -> np.ndarray:
    """
    简单移动平均线（SMA）

    例：SMA(close, 20) 计算 20 日均线。
    前 period-1 个值为 NaN（数据不足，不参与回测）。
    """
    return pd.Series(arr).rolling(period).mean().to_numpy()


def EMA(arr: np.ndarray, period: int) -> np.ndarray:
    """
    指数移动平均线（EMA）

    adjust=False 表示使用递推公式（标准金融计算方式）：
      EMA_t = price_t * (2/(period+1)) + EMA_{t-1} * (1 - 2/(period+1))
    """
    return pd.Series(arr).ewm(span=period, adjust=False).mean().to_numpy()


def RSI(arr: np.ndarray, period: int = 14) -> np.ndarray:
    """
    相对强弱指数（RSI）

    RSI > 70：超买区域（可能回调）
    RSI < 30：超卖区域（可能反弹）
    默认周期 14 天，为行业标准。
    """
    series = pd.Series(arr)
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(com=period - 1, min_periods=period).mean()
    avg_loss = loss.ewm(com=period - 1, min_periods=period).mean()
    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    return rsi.to_numpy()
