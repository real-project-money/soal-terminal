"""Data layer for the SOAL terminal.

Live mode uses free sources only:
  - stocks, indices, futures, FX, yields, crypto: Yahoo Finance (yfinance), delayed
  - macro calendar: FRED (free key in .env as FRED_API_KEY)
  - filings: SEC EDGAR (needs a contact email in .env as SEC_EMAIL)

Demo mode (--demo) makes up random-walk prices so the screens can be tried
with no internet. Demo numbers are NOT real market data.
"""
from __future__ import annotations

import datetime as dt
import math
import os
import random

import numpy as np
import pandas as pd

WORLD = [
    # (symbol, label, group)
    ("^GSPC", "S&P 500", "Indices"),
    ("^NDX", "Nasdaq 100", "Indices"),
    ("^DJI", "Dow 30", "Indices"),
    ("^RUT", "Russell 2000", "Indices"),
    ("^VIX", "VIX", "Indices"),
    ("^STOXX50E", "Euro Stoxx 50", "Indices"),
    ("^N225", "Nikkei 225", "Indices"),
    ("MES=F", "Micro S&P fut", "Futures"),
    ("ES=F", "E-mini S&P", "Futures"),
    ("NQ=F", "E-mini Nasdaq", "Futures"),
    ("CL=F", "Crude oil", "Futures"),
    ("GC=F", "Gold", "Futures"),
    ("EURUSD=X", "EUR/USD", "FX"),
    ("USDJPY=X", "USD/JPY", "FX"),
    ("DX-Y.NYB", "Dollar index", "FX"),
    ("^TNX", "US 10y yield", "Rates"),
    ("BTC-USD", "Bitcoin", "Crypto"),
    ("ETH-USD", "Ether", "Crypto"),
]

WEI = [
    ("^GSPC", "S&P 500", "US"), ("^NDX", "Nasdaq 100", "US"), ("^DJI", "Dow 30", "US"),
    ("^RUT", "Russell 2000", "US"), ("^GSPTSE", "TSX", "Canada"), ("^BVSP", "Bovespa", "Brazil"),
    ("^FTSE", "FTSE 100", "UK"), ("^GDAXI", "DAX", "Germany"), ("^FCHI", "CAC 40", "France"),
    ("^STOXX50E", "Euro Stoxx 50", "Europe"), ("^N225", "Nikkei 225", "Japan"),
    ("^HSI", "Hang Seng", "Hong Kong"), ("000001.SS", "Shanghai", "China"), ("^AXJO", "ASX 200", "Australia"),
]


class DataError(Exception):
    """A readable problem to show in the terminal instead of a crash."""


# ---------------------------------------------------------------- demo data
_DEMO_BASE = {"^GSPC": 7027, "MES=F": 7033, "ES=F": 7033, "^NDX": 25100, "^DJI": 47200,
              "^RUT": 2450, "^VIX": 26.3, "NQ=F": 25150, "CL=F": 61.2, "GC=F": 4210,
              "EURUSD=X": 1.168, "USDJPY=X": 151.4, "DX-Y.NYB": 98.7, "^TNX": 4.31,
              "BTC-USD": 91500, "ETH-USD": 3150, "NVDA": 182.0}


def _seed(sym: str) -> random.Random:
    return random.Random(sum(ord(c) * (i + 1) for i, c in enumerate(sym)))


def _demo_daily(sym: str, years: int = 10) -> pd.DataFrame:
    r = _seed(sym)
    n = years * 252
    end = pd.Timestamp(dt.date.today())
    idx = pd.bdate_range(end=end, periods=n)
    target = _DEMO_BASE.get(sym, 50 + r.random() * 400)
    rets = np.array([r.gauss(0.0004, 0.018) for _ in range(n)])
    close = np.exp(np.cumsum(rets))
    close = close / close[-1] * target
    opn = np.r_[close[0], close[:-1]] * np.array([1 + r.gauss(0, 0.004) for _ in range(n)])
    hi = np.maximum(opn, close) * np.array([1 + abs(r.gauss(0, 0.008)) for _ in range(n)])
    lo = np.minimum(opn, close) * np.array([1 - abs(r.gauss(0, 0.008)) for _ in range(n)])
    vol = np.array([int(1e6 * (1 + r.random())) for _ in range(n)])
    return pd.DataFrame({"Open": opn, "High": hi, "Low": lo, "Close": close, "Volume": vol}, index=idx)


# ---------------------------------------------------------------- source
class Source:
    def __init__(self, demo: bool = False):
        self.demo = demo
        self.fred_key = os.getenv("FRED_API_KEY", "").strip()
        self.sec_email = os.getenv("SEC_EMAIL", "").strip()
        self._cik: dict[str, str] | None = None

    # --- quotes -------------------------------------------------------
    def quotes(self, syms: list[str]) -> dict[str, dict]:
        """Last price and change vs previous daily close for each symbol."""
        if self.demo:
            out = {}
            for s in syms:
                d = _demo_daily(s, 1)
                last, prev = float(d.Close.iloc[-1]), float(d.Close.iloc[-2])
                out[s] = {"last": last, "chg": last - prev, "pct": (last / prev - 1) * 100,
                          "vol": float(d.Volume.iloc[-1])}
            return out
        import yfinance as yf
        try:
            df = yf.download(syms, period="7d", interval="1d", group_by="ticker",
                             progress=False, auto_adjust=False, threads=True)
        except Exception as e:  # network, rate limit
            raise DataError(f"Yahoo Finance quote request failed: {e}") from e
        out = {}
        for s in syms:
            try:
                c = (df[s] if len(syms) > 1 else df)["Close"].dropna()
                if len(c) < 2:
                    continue
                last, prev = float(c.iloc[-1]), float(c.iloc[-2])
                try:
                    vol = float((df[s] if len(syms) > 1 else df)["Volume"].dropna().iloc[-1])
                except Exception:
                    vol = float("nan")
                out[s] = {"last": last, "chg": last - prev, "pct": (last / prev - 1) * 100, "vol": vol}
            except Exception:
                continue
        if not out:
            raise DataError("No quotes came back from Yahoo Finance. Check your internet or try again in a minute.")
        return out

    def last_intraday(self, sym: str) -> tuple[float, str]:
        """Latest 1-minute price (Yahoo futures are delayed ~10 min)."""
        if self.demo:
            return float(_demo_daily(sym, 1).Close.iloc[-1]), "demo"
        import yfinance as yf
        try:
            h = yf.Ticker(sym).history(period="1d", interval="1m")
        except Exception as e:
            raise DataError(f"Intraday request failed: {e}") from e
        if h.empty:
            h = yf.Ticker(sym).history(period="5d", interval="5m")
        if h.empty:
            raise DataError(f"No intraday data for {sym}.")
        ts = h.index[-1]
        try:
            ts = ts.tz_convert("America/New_York")
        except Exception:
            pass
        return float(h.Close.iloc[-1]), ts.strftime("%H:%M ET")

    def intraday_bars(self, sym: str, interval: str = "2m", period: str = "2d") -> pd.DataFrame:
        """Recent intraday candles (Yahoo futures are delayed ~10 min). Index in ET."""
        if self.demo:
            r = _seed(sym + interval)
            n = 400
            idx = pd.date_range(end=pd.Timestamp.now(tz="America/New_York").floor("2min"), periods=n, freq="2min")
            c = _DEMO_BASE.get(sym, 100) + np.cumsum([r.gauss(0, 1.6) for _ in range(n)])
            o = np.r_[c[0], c[:-1]]
            h = np.maximum(o, c) + np.array([abs(r.gauss(0, 1.2)) for _ in range(n)])
            l = np.minimum(o, c) - np.array([abs(r.gauss(0, 1.2)) for _ in range(n)])
            v = np.array([int(500 + r.random() * 4000) for _ in range(n)])
            return pd.DataFrame({"Open": o, "High": h, "Low": l, "Close": c, "Volume": v}, index=idx)
        import yfinance as yf
        try:
            h = yf.Ticker(sym).history(period=period, interval=interval)
        except Exception as e:
            raise DataError(f"Intraday request failed: {e}") from e
        h = h[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Open", "High", "Low", "Close"])
        if h.empty:
            raise DataError(f"No intraday candles for {sym}.")
        try:
            h.index = h.index.tz_convert("America/New_York")
        except Exception:
            pass
        return h

    def spark(self, syms: list[str]) -> dict[str, list[float]]:
        """Recent 30-minute closes per symbol, for sparklines."""
        if self.demo:
            out = {}
            for sym in syms:
                r = _seed(sym + "spark")
                base = _DEMO_BASE.get(sym, 100)
                out[sym] = list(base * (1 + np.cumsum([r.gauss(0, 0.002) for _ in range(26)])))
            return out
        import yfinance as yf
        try:
            df = yf.download(syms, period="5d", interval="30m", group_by="ticker", progress=False, threads=True)
        except Exception as e:
            raise DataError(f"Sparkline request failed: {e}") from e
        out = {}
        for sym in syms:
            try:
                c = (df[sym] if len(syms) > 1 else df)["Close"].dropna()
                if len(c):
                    last_day = c.index[-1].date()
                    day = c[[i.date() == last_day for i in c.index]]
                    out[sym] = [float(x) for x in (day if len(day) >= 4 else c.tail(16))]
            except Exception:
                continue
        return out

    def curve(self) -> dict:
        """US Treasury yields (Yahoo): today and about one month ago."""
        tenors = [("^IRX", "3M"), ("^FVX", "5Y"), ("^TNX", "10Y"), ("^TYX", "30Y")]
        if self.demo:
            now = [3.62, 3.88, 4.12, 4.63]
            return {"tenors": [t for _, t in tenors], "now": now, "ago": [x + 0.08 for x in now]}
        import yfinance as yf
        try:
            df = yf.download([s for s, _ in tenors], period="3mo", interval="1d", group_by="ticker", progress=False)
        except Exception as e:
            raise DataError(f"Treasury request failed: {e}") from e
        now, ago = [], []
        for s, _ in tenors:
            c = df[s]["Close"].dropna()
            now.append(float(c.iloc[-1]) if len(c) else float("nan"))
            ago.append(float(c.iloc[-22]) if len(c) > 22 else float("nan"))
        return {"tenors": [t for _, t in tenors], "now": now, "ago": ago}

    # --- history ------------------------------------------------------
    def daily(self, sym: str, years: int = 10) -> pd.DataFrame:
        if self.demo:
            return _demo_daily(sym, years)
        import yfinance as yf
        try:
            h = yf.Ticker(sym).history(period=f"{years}y", interval="1d", auto_adjust=True)
        except Exception as e:
            raise DataError(f"History request for {sym} failed: {e}") from e
        if h.empty:
            raise DataError(f"No price history for '{sym}'. Is the ticker right?")
        h.index = h.index.tz_localize(None)
        h = h[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Open", "High", "Low", "Close"])
        if len(h) < 5:
            raise DataError(f"Too little clean price history for '{sym}'. Try again in a minute.")
        return h

    # --- company ------------------------------------------------------
    def describe(self, sym: str) -> dict:
        if self.demo:
            return {"longName": f"{sym} (demo company)", "sector": "Demo", "industry": "Demo",
                    "marketCap": 4.4e12, "trailingPE": 45.1, "forwardPE": 31.0, "dividendYield": 0.02,
                    "fiftyTwoWeekHigh": 212.2, "fiftyTwoWeekLow": 86.6, "website": "example.com",
                    "fullTimeEmployees": 36000, "city": "Demo City", "country": "United States",
                    "longBusinessSummary": "Demo mode: no real company text. Run without --demo for live data."}
        import yfinance as yf
        try:
            info = yf.Ticker(sym).info or {}
        except Exception as e:
            raise DataError(f"Company info request failed: {e}") from e
        if not info.get("longName") and not info.get("shortName"):
            raise DataError(f"No company profile for '{sym}'.")
        return info

    def financials(self, sym: str) -> pd.DataFrame:
        rows = ["Total Revenue", "Gross Profit", "Operating Income", "Net Income", "Diluted EPS", "EBITDA"]
        if self.demo:
            cols = [str(dt.date.today().year - i) for i in range(1, 5)]
            r = _seed(sym)
            data = {c: [r.uniform(1e10, 1.3e11) * (1 - 0.2 * i) for _ in rows] for i, c in enumerate(cols)}
            return pd.DataFrame(data, index=rows)
        import yfinance as yf
        try:
            f = yf.Ticker(sym).income_stmt
        except Exception as e:
            raise DataError(f"Financials request failed: {e}") from e
        if f is None or f.empty:
            raise DataError(f"No financial statements for '{sym}' (ETFs, indices and futures have none).")
        f = f.loc[[r for r in rows if r in f.index]]
        f.columns = [c.strftime("%Y") if hasattr(c, "strftime") else str(c) for c in f.columns]
        return f.iloc[:, :4]

    def news(self, sym: str) -> list[dict]:
        if self.demo:
            return [{"title": f"Demo headline {i + 1} about {sym}", "publisher": "Demo", "time": "--"} for i in range(8)]
        import yfinance as yf
        try:
            raw = yf.Ticker(sym).news or []
        except Exception as e:
            raise DataError(f"News request failed: {e}") from e
        out = []
        for n in raw[:15]:
            c = n.get("content", n)  # newer yfinance nests under "content"
            title = c.get("title") or n.get("title")
            pub = (c.get("provider") or {}).get("displayName") if isinstance(c.get("provider"), dict) else n.get("publisher")
            t = c.get("pubDate") or n.get("providerPublishTime")
            if isinstance(t, (int, float)):
                t = dt.datetime.fromtimestamp(t).strftime("%m-%d %H:%M")
            elif isinstance(t, str):
                t = t[5:16].replace("T", " ")
            link = (c.get("canonicalUrl") or {}).get("url") if isinstance(c.get("canonicalUrl"), dict) else n.get("link")
            if title:
                out.append({"title": title, "publisher": pub or "", "time": t or "", "link": link or ""})
        if not out:
            raise DataError(f"No recent headlines for '{sym}'.")
        return out

    # --- macro calendar -------------------------------------------------
    def eco(self) -> list[dict]:
        if self.demo:
            today = dt.date.today()
            names = ["Consumer Price Index", "Employment Situation", "Retail Sales", "FOMC Press Release", "GDP"]
            return [{"date": str(today + dt.timedelta(days=i * 2)), "name": n} for i, n in enumerate(names)]
        if not self.fred_key:
            raise DataError("ECO needs a free FRED key. Get one at fred.stlouisfed.org (My Account > API Keys), "
                            "then put FRED_API_KEY=yourkey in the .env file and restart.")
        import requests
        start = dt.date.today()
        end = start + dt.timedelta(days=14)
        try:
            r = requests.get("https://api.stlouisfed.org/fred/releases/dates", timeout=15, params={
                "api_key": self.fred_key, "file_type": "json", "realtime_start": str(start), "realtime_end": str(end),
                "include_release_dates_with_no_data": "true", "sort_order": "asc", "limit": 1000})
            r.raise_for_status()
        except Exception as e:
            raise DataError(f"FRED request failed: {e}") from e
        keep = ("Consumer Price", "Employment Situation", "Producer Price", "Retail", "Gross Domestic",
                "Personal Income", "Jobless", "Unemployment Insurance", "FOMC", "Job Openings", "Industrial Production",
                "Housing Starts", "Existing Home", "New Residential", "Durable", "Consumer Sentiment", "ISM", "Advance")
        rows = [{"date": d["date"], "name": d["release_name"]} for d in r.json().get("release_dates", [])
                if any(k.lower() in d["release_name"].lower() for k in keep)]
        seen, out = set(), []
        for x in rows:
            k = (x["date"], x["name"])
            if k not in seen:
                seen.add(k)
                out.append(x)
        return out[:40]

    # --- SEC filings ----------------------------------------------------
    def filings(self, sym: str) -> list[dict]:
        if self.demo:
            return [{"date": "2026-11-19", "form": "10-Q", "desc": "Quarterly report (demo)"}]
        if not self.sec_email:
            raise DataError("CF needs a contact email for SEC EDGAR. Put SEC_EMAIL=you@example.com in .env and restart.")
        import requests
        h = {"User-Agent": f"SOAL terminal {self.sec_email}"}
        try:
            if self._cik is None:
                j = requests.get("https://www.sec.gov/files/company_tickers.json", headers=h, timeout=15).json()
                self._cik = {v["ticker"].upper(): str(v["cik_str"]).zfill(10) for v in j.values()}
            cik = self._cik.get(sym.upper())
            if not cik:
                raise DataError(f"'{sym}' isn't a US-listed company on EDGAR.")
            sub = requests.get(f"https://data.sec.gov/submissions/CIK{cik}.json", headers=h, timeout=15).json()
        except DataError:
            raise
        except Exception as e:
            raise DataError(f"SEC EDGAR request failed: {e}") from e
        rec = sub.get("filings", {}).get("recent", {})
        out = []
        for d, f, desc in zip(rec.get("filingDate", []), rec.get("form", []), rec.get("primaryDocDescription", [])):
            out.append({"date": d, "form": f, "desc": desc or ""})
            if len(out) >= 20:
                break
        return out


def us_market_status(now: dt.datetime | None = None) -> str:
    """Cash session status for NYSE hours (holidays not included)."""
    from zoneinfo import ZoneInfo
    now = now or dt.datetime.now(ZoneInfo("America/New_York"))
    if now.weekday() >= 5:
        return "CLOSED (weekend)"
    t = now.hour * 60 + now.minute
    if t < 4 * 60:
        return "CLOSED"
    if t < 9 * 60 + 30:
        return "PRE-MARKET"
    if t < 16 * 60:
        return "OPEN"
    if t < 20 * 60:
        return "AFTER-HOURS"
    return "CLOSED"


def fmt_num(x: float | None, dp: int = 2) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    ax = abs(x)
    for div, suf in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if ax >= div:
            return f"{x / div:,.{dp}f}{suf}"
    return f"{x:,.{dp}f}"
