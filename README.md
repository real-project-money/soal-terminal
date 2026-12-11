# SOAL terminal

A Bloomberg-style market terminal that runs in your Windows terminal (or your browser), built from the @qwinsi0x prompt and set up for SOAL trading.

**Read-only.** It shows data. It cannot log in to Topstep or Schwab and cannot place orders.

## Install (one time)

1. Download this repo (green **Code** button → **Download ZIP**, or `git clone`) and unzip it somewhere you'll keep it.
2. Double-click **install.bat**. It installs the Python packages and creates your `.env` file.
3. Optional: open `.env` in Notepad and add:
   - `FRED_API_KEY=` a free key from fred.stlouisfed.org (My Account → API Keys). Needed for `ECO`.
   - `SEC_EMAIL=` your email. SEC EDGAR asks for a contact address. Needed for `CF`.

You need Python 3.10 or newer. If `install.bat` says Python isn't found, install it from python.org and tick "Add python.exe to PATH".

## Run

| File | What it does |
|---|---|
| `run_terminal.bat` | The terminal with live (delayed) data |
| `run_demo.bat` | Made-up data, works offline. Status bar says DEMO DATA |
| `run_in_browser.bat` | Same terminal in a browser tab (`textual serve`) |

Use **Windows Terminal** for the best look: full colors and box lines. Make the window big or maximised.

## Commands

| Type | Shows |
|---|---|
| `NVDA GP` | Daily candles + 50/200-day averages. Add a period: `NVDA GP 1Y` (1M 3M 6M 1Y 2Y 5Y 10Y) |
| `NVDA DES` | Company description |
| `NVDA FA` | Financials, last 4 years |
| `NVDA CN` | Company news |
| `NVDA CF` | SEC filings |
| `NVDA` | Make NVDA active and chart it |
| `GP` `DES` `FA` `CN` | Run on the active ticker |
| `WEI` | World equity indices |
| `ECO` | Economic releases, next 14 days |
| `BT NVDA SMA 50 200` | Backtest the 50/200 crossover vs buy & hold over 10 years |
| `TRIALS RESET` | Reset the try counter used by the luck check |
| `SOAL` | Today's SOAL levels vs the MES price (from `levels_today.json`) |
| `HELP` / `Q` | Command list / quit |

Shortcuts: `MES` `ES` `NQ` `SPX` `NDX` `VIX` `BTC` `ETH` `OIL` `GOLD`. Keys: F1 help · F2 SOAL · F3 WEI · F5 refresh WORLD · Esc back to the command line.

## Panels

- **WORLD**: indices, futures (incl. MES), FX, the 10-year yield, BTC and ETH. Refreshes every 60 s.
- **CHART**: the last `GP` you ran.
- **NEWS / INFO**: news by default. `DES`, `FA`, `CF`, `WEI`, `ECO`, `SOAL` and `HELP` show here too.
- **BACKTEST**: equity curve and stats for the last `BT`.

## Backtest rules (same as the tweet)

- Long when the fast average is above the slow one at the close, flat otherwise.
- Fills at the **next bar's open**.
- **0.1% per trade** for fees and slippage, on every entry and exit.
- The last **30%** of the data is held out and reported separately as **out-of-sample**. Judge a rule by that row.

## Luck check (on every `BT`)

Under the backtest stats you get a verdict on the **out-of-sample** result: **likely REAL**, **UNCLEAR** or **likely LUCK**.

- **Real edge chance** (Probabilistic Sharpe, Bailey & López de Prado 2012): how likely the rule's true Sharpe is above zero, given how many days were tested and how lumpy the returns were.
- **After N tries** (Deflated Sharpe, 2014): the same, but it raises the bar for every rule you've tested on that ticker this session. Try 20 rules and keep the best, and the best one usually looks good by luck. This number corrects for that.
- Verdict: 95%+ after tries = likely real · 80–95% = unclear · under 80% = likely luck.
- The try counter resets when you close the terminal, or with `TRIALS RESET`.

## Updating SOAL levels

Edit `levels_today.json` each evening, with your own levels (the one here is a made-up example). Each level has `mes`, `note`, and optionally `"key": true` (the 3 main lines) and `"side"`. The zone readout uses the key lines: top = long line, middle = bias line, bottom = breakdown line.

## Differences from the tweet, and why

- **Yahoo Finance directly instead of the full OpenBB install.** OpenBB's yfinance provider pulls the same data, but the full OpenBB package is very large and often fails to install on Windows.
- **Crypto from Yahoo instead of Binance via ccxt.** Binance.com blocks US users.
- **Own backtest code instead of vectorbt.** Same rules, far lighter install, and easy to check.

## Limits

- Free Yahoo data is **delayed** (futures about 10 minutes). Never time a trade from this screen: use your broker's platform.
- `ECO` lists release dates from FRED, without times.
- Yahoo sometimes rate-limits. If a panel shows an error, wait a minute and press F5 or rerun the command.
- Backtests are simplified history tests. Past results don't promise future ones.

## Disclaimer

For education and charting only. Not financial advice. Trading futures involves substantial risk of loss.
