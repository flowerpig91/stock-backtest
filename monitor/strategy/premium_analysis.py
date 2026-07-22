"""QDII 溢价历史分位分析：相对自身历史为主，绝对阈值兜底。"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass


@dataclass(frozen=True)
class PremiumAnalysisConfig:
    lookback_days: int = 180
    min_sample_count: int = 60
    low_percentile: float = 25.0
    elevated_percentile: float = 75.0
    high_percentile: float = 90.0
    extreme_percentile: float = 95.0
    absolute_warning: float = 3.0
    absolute_high: float = 5.0
    absolute_extreme: float = 10.0
    invalid_abs_rate: float = 30.0
    allow_base_at_historical_high: bool = True


def load_config(code: str | None = None) -> PremiumAnalysisConfig:
    from monitor import database as db
    p = db.get_strategy_params("premium")
    per_etf = db.get_premium_thresholds(code) if code else None
    return PremiumAnalysisConfig(
        lookback_days=int(p.get("lookback_days", 180)),
        min_sample_count=int(p.get("min_sample_count", 60)),
        low_percentile=p.get("relative_low_percentile", 25.0),
        elevated_percentile=p.get("relative_elevated_percentile", 75.0),
        high_percentile=p.get("relative_high_percentile", 90.0),
        extreme_percentile=p.get("relative_extreme_percentile", 95.0),
        absolute_warning=(per_etf or {}).get("warning", p.get("absolute_warning", 3.0)),
        absolute_high=(per_etf or {}).get("high", p.get("absolute_high", 5.0)),
        absolute_extreme=(per_etf or {}).get("extreme", p.get("absolute_extreme", 10.0)),
        invalid_abs_rate=p.get("invalid_abs_rate", 30.0),
        allow_base_at_historical_high=bool(p.get("allow_base_at_historical_high", 1.0)),
    )


def analyze_premium(current_rate: float | None, history: list[float],
                    config: PremiumAnalysisConfig) -> dict:
    values = sorted(float(v) for v in history if v is not None and math.isfinite(float(v)))
    if current_rate is None or not math.isfinite(float(current_rate)) \
            or abs(float(current_rate)) > config.invalid_abs_rate:
        return _result(current_rate, values, config, "data_invalid", "data_invalid",
                       "premium_data_invalid", "absolute_threshold", "invalid")

    current = float(current_rate)
    stats = _stats(values, current)
    absolute = _absolute_status(current, config)
    if current < 0:
        return _result(current, values, config, "discount", absolute, "discount",
                       "combined", "ok", stats)
    if len(values) < config.min_sample_count:
        final = {"normal": "normal", "warning": "elevated",
                 "high": "historical_high", "extreme": "extreme"}[absolute]
        return _result(current, values, config, "insufficient_data", absolute, final,
                       "fallback_absolute", "insufficient_history", stats)

    percentile = stats["percentile"]
    if percentile <= config.low_percentile:
        relative = "historical_low"
    elif percentile <= config.elevated_percentile:
        relative = "normal"
    elif percentile <= config.high_percentile:
        relative = "elevated"
    elif percentile <= config.extreme_percentile:
        relative = "historical_high"
    else:
        relative = "extreme"

    if relative == "extreme" or absolute == "extreme":
        final = "extreme"
    elif absolute == "high":
        final = "historical_high"
    elif relative in ("historical_high", "elevated") or absolute == "warning":
        final = "elevated"
    elif relative == "historical_low" and absolute == "normal":
        final = "historical_low"
    else:
        final = "normal"
    source = "combined" if relative != "normal" or absolute != "normal" else "historical_percentile"
    return _result(current, values, config, relative, absolute, final, source, "ok", stats)


def analyze_code(code: str, current_rate: float | None = None,
                 lookback_days: int | None = None) -> dict:
    from monitor import database as db
    config = load_config(code)
    days = lookback_days or config.lookback_days
    rows = db.get_premium_history(code, days=days)
    valid = [r["premium_pct"] for r in rows
             if r.get("premium_pct") is not None and r.get("data_status", "ok") == "ok"]
    if current_rate is None and rows and rows[-1].get("data_status", "ok") == "ok":
        current_rate = rows[-1].get("premium_pct")
    result = analyze_premium(current_rate, valid, config)
    result.update({"code": code, "lookback_days": days})
    return result


def _stats(values: list[float], current: float) -> dict:
    n = len(values)
    mean = statistics.fmean(values) if values else None
    std = statistics.pstdev(values) if len(values) > 1 else 0.0 if values else None
    return {"sample_count": n, "min": min(values) if values else None,
            "max": max(values) if values else None, "mean": mean,
            "median": _quantile(values, .5), "p25": _quantile(values, .25),
            "p50": _quantile(values, .5), "p75": _quantile(values, .75),
            "p90": _quantile(values, .9), "p95": _quantile(values, .95),
            "stddev": std,
            "percentile": round(sum(v <= current for v in values) / n * 100, 2) if n else None,
            "z_score": round((current - mean) / std, 3) if mean is not None and std else None}


def _quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    pos = (len(values) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return values[lo] if lo == hi else values[lo] + (values[hi] - values[lo]) * (pos - lo)


def _absolute_status(rate: float, c: PremiumAnalysisConfig) -> str:
    if rate < 0: return "discount"
    if rate >= c.absolute_extreme: return "extreme"
    if rate >= c.absolute_high: return "high"
    if rate >= c.absolute_warning: return "warning"
    return "normal"


def _result(current, values, config, relative, absolute, final, source, data_status,
            stats=None) -> dict:
    s = stats or _stats(values, float(current or 0))
    return {"current_rate": round(float(current), 2) if current is not None else None,
            **{k: round(v, 3) if isinstance(v, float) else v for k, v in s.items()},
            "relative_status": relative, "absolute_status": absolute,
            "final_status": final, "threshold_source": source, "data_status": data_status,
            "allow_base_at_historical_high": config.allow_base_at_historical_high,
            "thresholds": {"warning": config.absolute_warning, "high": config.absolute_high,
                           "extreme": config.absolute_extreme}}
