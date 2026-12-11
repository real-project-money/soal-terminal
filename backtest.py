"""SMA crossover backtest with the tweet's rules.

- Signal: long when fast SMA > slow SMA (measured at the close), flat otherwise.
- Fills on the next bar: a signal at today's close is traded at tomorrow's open.
- Costs: 0.1% per trade for fees and slippage together, charged on each entry and each exit.
- Last 30% of the data is held out and reported separately as out-of-sample.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

COST = 0.001  # 0.1% per trade, fees and slippage together
OOS_FRAC = 0.30


@dataclass
class Stats:
    cagr: float
    max_dd: float
    sharpe: float
    trades: int
    total: float


def _stats(ret: pd.Series, trades: int) -> Stats:
    ret = ret.dropna()
    if ret.empty:
        return Stats(np.nan, np.nan, np.nan, trades, np.nan)
    eq = (1 + ret).cumprod()
    years = len(ret) / 252
    total = eq.iloc[-1] - 1
    cagr = eq.iloc[-1] ** (1 / years) - 1 if years > 0 and eq.iloc[-1] > 0 else np.nan
    dd = (eq / eq.cummax() - 1).min()
    sd = ret.std()
    sharpe = ret.mean() / sd * np.sqrt(252) if sd > 0 else np.nan
    return Stats(cagr, dd, sharpe, trades, total)


def sma_cross(df: pd.DataFrame, fast: int, slow: int) -> dict:
    if fast >= slow:
        raise ValueError("Fast SMA must be shorter than slow SMA, e.g. BT NVDA SMA 50 200.")
    if len(df) < slow + 30:
        raise ValueError(f"Not enough history: {len(df)} bars for a {slow}-day average.")
    o, c = df["Open"].astype(float), df["Close"].astype(float)
    sig = (c.rolling(fast).mean() > c.rolling(slow).mean()).astype(float)
    sig[c.rolling(slow).mean().isna()] = 0.0
    # Position held from open[t] to open[t+1] is the signal from close[t-1].
    pos = sig.shift(1).fillna(0.0)
    oo = o.shift(-1) / o - 1  # open-to-open return earned while holding from open[t]
    turn = pos.diff().abs().fillna(pos.abs())
    strat = pos * oo - turn * COST
    bh = oo.copy()
    strat, bh = strat.iloc[:-1], bh.iloc[:-1]
    pos_c, turn_c = pos.iloc[:-1], turn.iloc[:-1]
    cut = int(len(strat) * (1 - OOS_FRAC))
    split_date = strat.index[cut]
    res = {
        "fast": fast, "slow": slow, "split": split_date,
        "eq_strat": (1 + strat.fillna(0)).cumprod(),
        "eq_bh": (1 + bh.fillna(0)).cumprod(),
        "in": {"strat": _stats(strat.iloc[:cut], int(turn_c.iloc[:cut].sum())),
               "bh": _stats(bh.iloc[:cut], 1)},
        "oos": {"strat": _stats(strat.iloc[cut:], int(turn_c.iloc[cut:].sum())),
                "bh": _stats(bh.iloc[cut:], 1)},
        "exposure": float(pos_c.mean()),
        "oos_ret": strat.iloc[cut:],
    }
    return res


# ------------------------------------------------------------------ luck check
# Probabilistic and Deflated Sharpe Ratio (Bailey & Lopez de Prado, 2012 / 2014).
# PSR: chance the true Sharpe is above a benchmark, given sample length, skew and fat tails.
# DSR: same test, but the benchmark is the best Sharpe you'd expect from pure luck
#      after trying N rules. The more rules you try, the higher the bar.
from statistics import NormalDist

_N = NormalDist()
EULER = 0.5772156649


def _psr(sr: float, sr_star: float, n: int, skew: float, kurt: float) -> float:
    den = 1 - skew * sr + (kurt - 1) / 4 * sr ** 2
    if n < 3 or den <= 0:
        return float("nan")
    return _N.cdf((sr - sr_star) * np.sqrt(n - 1) / np.sqrt(den))


def luck_check(ret: pd.Series, trial_srs: list[float]) -> dict:
    """ret = per-bar strategy returns (out-of-sample). trial_srs = per-bar Sharpes of every
    rule tried so far on this ticker, this one included."""
    r = ret.dropna()
    n = len(r)
    sd = r.std()
    if n < 30 or sd == 0:
        return {"ok": False, "why": "not enough trades or bars to judge"}
    sr = r.mean() / sd
    skew = float(r.skew())
    kurt = float(r.kurt()) + 3  # pandas gives excess kurtosis
    trials = max(1, len(trial_srs))
    var_sr = float(np.var(trial_srs, ddof=1)) if trials >= 3 else 1.0 / n  # fallback: noise of one Sharpe estimate
    if trials > 1:
        sr_star = np.sqrt(var_sr) * ((1 - EULER) * _N.inv_cdf(1 - 1 / trials)
                                     + EULER * _N.inv_cdf(1 - 1 / (trials * np.e)))
    else:
        sr_star = 0.0
    psr = _psr(sr, 0.0, n, skew, kurt)
    dsr = _psr(sr, sr_star, n, skew, kurt)
    verdict = "likely REAL" if dsr >= 0.95 else "UNCLEAR" if dsr >= 0.80 else "likely LUCK"
    return {"ok": True, "psr": psr, "dsr": dsr, "trials": trials, "verdict": verdict,
            "sr_ann": sr * np.sqrt(252), "n": n}
