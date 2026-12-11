"""How much MES normally swings per 2-minute candle, versus your stop.

- ATR (average true range): the average candle size including gaps between candles.
- Parkinson volatility (Parkinson, 1980): uses each candle's high/low range; about
  5x more efficient than close-to-close. Converted here to points per 2-minute candle.

Rule of thumb used in the readout: a stop smaller than ~2 ATRs sits inside normal noise.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


def atr(df: pd.DataFrame, n: int = 30) -> pd.Series:
    """Rolling average true range in points. df needs High, Low, Close columns."""
    h, l, c = df["High"].astype(float), df["Low"].astype(float), df["Close"].astype(float)
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n, min_periods=max(5, n // 3)).mean()


def parkinson_points(df: pd.DataFrame, n: int = 30) -> float:
    """Parkinson sigma per candle, in points, over the last n candles."""
    d = df.tail(n)
    hl = np.log(d["High"].astype(float) / d["Low"].astype(float))
    sig = math.sqrt(float((hl ** 2).mean()) / (4 * math.log(2)))
    return sig * float(d["Close"].iloc[-1])


def stop_check(stop_pts: float, atr_pts: float) -> tuple[str, str]:
    """(verdict, explanation) for a stop size versus the current ATR."""
    if not atr_pts or atr_pts != atr_pts:
        return "UNKNOWN", "not enough candles yet"
    ratio = stop_pts / atr_pts
    if ratio < 2:
        return "TOO TIGHT", f"stop is {ratio:.1f} ATRs: normal 2-min noise can hit it. Wait for calmer candles or skip."
    if ratio < 3:
        return "TIGHT", f"stop is {ratio:.1f} ATRs: workable, but enter right at the level, not late."
    return "OK", f"stop is {ratio:.1f} ATRs: room to breathe."
