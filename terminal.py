"""SOAL terminal: a Bloomberg-style market terminal in your Windows terminal.

Run:      python terminal.py            (live, free delayed data)
          python terminal.py --demo     (made-up data, works offline)
Browser:  textual serve "python terminal.py"

Read-only. It shows data; it cannot place orders anywhere.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from plotext._dict import themes as _pt_themes
from rich.console import Group
from rich.table import Table
from rich.text import Text
from textual import work
from textual.worker import Worker, WorkerState
import traceback
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Grid, Horizontal, Vertical, VerticalScroll
from textual.widgets import DataTable, Input, Static
from textual_plotext import PlotextPlot

import backtest as bt
import chart_server
import volatility as vol
from data import WEI, DataError, Source, fmt_num, us_market_status

HERE = Path(__file__).resolve().parent
load_dotenv(HERE / ".env")
ET = ZoneInfo("America/New_York")

# ------------------------------------------------------------------ look
AMBER, WHITE, GREEN, RED, DIM, BLUE = "#ffb000", "#ffffff", "#00d26a", "#ff3b30", "#8a6a1a", "#4aa8ff"
AMBER_RGB, GREEN_RGB, RED_RGB, BLUE_RGB, GREY_RGB = (255, 176, 0), (0, 210, 106), (255, 59, 48), (74, 168, 255), (110, 100, 80)
_pt_themes["bbg"] = [(0, 0, 0), (0, 0, 0), AMBER_RGB, "default", _pt_themes["dark"][4]]
SPARK = "▁▂▃▄▅▆▇█"

# ------------------------------------------------------------------ universe
MONITOR = [("^GSPC", "SPX", "S&P 500"), ("^NDX", "NDX", "Nasdaq 100"), ("^DJI", "INDU", "Dow Jones"),
           ("^RUT", "RTY", "Russell 2000"), ("^VIX", "VIX", "Volatility"), ("^STOXX50E", "SX5E", "Euro Stoxx 50"),
           ("^FTSE", "UKX", "FTSE 100"), ("^GDAXI", "DAX", "DAX"), ("^N225", "NKY", "Nikkei 225"),
           ("^HSI", "HSI", "Hang Seng"), ("000001.SS", "SHCOMP", "Shanghai"), ("^KS11", "KOSPI", "KOSPI")]
WATCH = [("MES=F", "MES"), ("ES=F", "ES"), ("NQ=F", "NQ"), ("SPY", "SPY"), ("QQQ", "QQQ"),
         ("IWM", "IWM"), ("NVDA", "NVDA"), ("AAPL", "AAPL"), ("TSLA", "TSLA")]
TILES = [("EURUSD=X", "EURUSD", 4), ("JPY=X", "USDJPY", 2), ("GBPUSD=X", "GBPUSD", 4), ("DX-Y.NYB", "DXY", 2),
         ("CL=F", "WTI", 2), ("BZ=F", "BRENT", 2), ("GC=F", "GOLD", 1), ("HG=F", "COPPER", 3),
         ("BTC-USD", "BTC", 0), ("ETH-USD", "ETH", 0), ("SOL-USD", "SOL", 2), ("NG=F", "NATGAS", 3)]
SECTORS = [("XLK", "Info Tech"), ("XLF", "Financials"), ("XLY", "Cons Disc"), ("XLI", "Industrials"),
           ("XLV", "Health Care"), ("XLC", "Comm Svcs"), ("XLE", "Energy"), ("XLP", "Staples"),
           ("XLU", "Utilities"), ("XLB", "Materials"), ("XLRE", "Real Estate"), ("SMH", "Semis")]
ALL_QUOTES = list(dict.fromkeys([s for s, *_ in MONITOR] + [s for s, _ in WATCH] + [s for s, *_ in TILES] + [s for s, _ in SECTORS]))

ALIASES = {"MES": "MES=F", "ES": "ES=F", "NQ": "NQ=F", "SPX": "^GSPC", "NDX": "^NDX", "VIX": "^VIX",
           "DJI": "^DJI", "RUT": "^RUT", "BTC": "BTC-USD", "ETH": "ETH-USD", "OIL": "CL=F", "GOLD": "GC=F"}
FUNCS = {"GP", "GIP", "DES", "FA", "CN", "CF"}
PERIODS = {"1M": 21, "3M": 63, "6M": 126, "1Y": 252, "2Y": 504, "5Y": 1260, "10Y": 2520}
TABS = [("F1", "HELP"), ("F2", "SOAL"), ("F3", "MES"), ("F4", "NEWS"), ("F5", "REFRESH"), ("F6", "WEI"), ("F7", "ECO"), ("F8", "BT"), ("F9", "WEB CHART")]

HELP_ROWS = [
    ("MES GIP / F3", "Intraday chart, today's 2-min candles, with SOAL levels drawn on MES"),
    ("NVDA GP", "Daily candles + 50/200-day averages (add 1M 3M 6M 1Y 2Y 5Y)"),
    ("NVDA GIP", "Intraday chart for any ticker"),
    ("NVDA DES / FA / CN / CF", "Description · financials · news · SEC filings"),
    ("SOAL / F2", "Full SOAL plan vs live MES, zone and volatility check"),
    ("WEI / F6", "World equity indices"),
    ("ECO / F7", "Economic calendar (needs FRED_API_KEY in .env)"),
    ("BT NVDA SMA 50 200 / F8", "Backtest vs buy & hold, out-of-sample + luck check"),
    ("WEB / F9", "Open the TradingView-style MES chart with SOAL lines in your browser"),
    ("TRIALS RESET", "Reset the luck-check try counter"),
    ("F5", "Refresh all market panels now"),
    ("ESC / QUIT", "Back to the command line / close the terminal (Ctrl+C won't close it)"),
]


def updown(x: float) -> str:
    return GREEN if x > 0 else RED if x < 0 else AMBER


def pct_text(x: float, fmt: str | None = None) -> Text:
    return Text(fmt if fmt is not None else f"{x:+.2f}%", style=updown(x), justify="right")


def sparkline(vals: list[float], width: int = 12) -> Text:
    v = [x for x in vals if x == x]
    if len(v) < 2:
        return Text("")
    if len(v) > width:
        step = len(v) / width
        v = [v[int(i * step)] for i in range(width - 1)] + [v[-1]]
    lo, hi = min(v), max(v)
    rng = hi - lo or 1
    s = "".join(SPARK[min(7, int((x - lo) / rng * 7.999))] for x in v)
    return Text(s, style=GREEN if v[-1] >= v[0] else RED)


def last_box(last: float, chg: float, dp: int = 2) -> Text:
    bg = "#0e4d24" if chg > 0 else "#5c1111" if chg < 0 else "#2a2a2a"
    return Text(f" {last:,.{dp}f} ", style=f"bold {WHITE} on {bg}", justify="right")


def heat_bg(p: float) -> str:
    steps = [(-2, "#8b1414"), (-1, "#6a1010"), (-0.3, "#4a0e0e"), (0.3, "#262626"), (1, "#0e4422"), (2, "#14632f")]
    for lim, col in steps:
        if p < lim:
            return col
    return "#1c8a42"


class Tile(Static):
    pass


class Terminal(App):
    TITLE = "SOAL terminal"
    CSS = """
    Screen { background: #000000; color: #FFB000; layout: vertical; }
    #titlebar, #tabs, #tape, #breaking, #status { height: 1; background: #000000; }
    #titlebar { color: #8a6a1a; }
    #cmdrow { height: 1; background: #000000; }
    #prompt { width: 2; color: #FFB000; text-style: bold; }
    #cmd { height: 1; border: none; padding: 0; background: #000000; color: #FFFFFF; width: 1fr; }
    #cmd:focus { border: none; }
    #cmd > .input--placeholder { color: #8a6a1a; }
    #cmd > .input--cursor { background: #FFB000; color: #000000; }
    #grid { layout: grid; grid-size: 3 3; grid-columns: 1.12fr 1.25fr 1fr; grid-rows: 1fr 1fr 1fr; height: 1fr; }
    .panel { border: solid #FFB000; border-title-color: #FFB000; border-title-background: #000000;
             border-title-style: bold; border-subtitle-color: #8a6a1a; background: #000000; }
    DataTable { background: #000000; color: #FFB000; scrollbar-size-vertical: 1;
                scrollbar-color: #8a6a1a; scrollbar-background: #000000; }
    DataTable > .datatable--header { background: #000000; color: #8a6a1a; text-style: bold; }
    DataTable > .datatable--cursor { background: #000000; }
    DataTable > .datatable--hover { background: #000000; }
    #right1 { layout: vertical; }
    #watch { height: 1fr; }
    #soalbox { height: 7; padding: 0 1; }
    #watch { min-height: 5; }
    #news, #info { padding: 0 1; scrollbar-size-vertical: 1; scrollbar-color: #8a6a1a; scrollbar-background: #000000; }
    #tiles { layout: grid; grid-size: 3 4; grid-gutter: 0 1; padding: 0 1; }
    Tile { height: 1fr; padding: 0 1; background: #141414; }
    #heat { layout: grid; grid-size: 4 3; grid-gutter: 0 0; padding: 0; }
    #heat Tile { padding: 0 1; }
    #curvebox { layout: vertical; }
    #curve { height: 1fr; }
    #curvetxt { height: 2; padding: 0 1; }
    #btbox { layout: vertical; }
    #btplot { height: 1fr; }
    #btstats { height: auto; padding: 0 1; }
    """
    BINDINGS = [
        Binding("f1", "cmd('HELP')", "Help"),
        Binding("f2", "cmd('SOAL')", "SOAL"),
        Binding("f3", "cmd('MES GIP')", "MES"),
        Binding("f4", "cmd('CN')", "News"),
        Binding("f5", "refresh_all", "Refresh"),
        Binding("f6", "cmd('WEI')", "WEI"),
        Binding("f7", "cmd('ECO')", "ECO"),
        Binding("f8", "bt_active", "BT"),
        Binding("f9", "cmd('WEB')", "Web chart"),
        Binding("escape", "focus_cmd", "Command line", show=False),
        Binding("ctrl+c", "no_quit", "", show=False, priority=True),
        Binding("ctrl+q", "no_quit", "", show=False, priority=True),
    ]

    def __init__(self, demo: bool = False):
        super().__init__()
        self.src = Source(demo=demo)
        self.demo = demo
        self.active = "MES=F"
        self.chart_mode = "GIP"
        self.last_world = "—"
        self.quotes: dict = {}
        self.sparks: dict = {}
        self.trials: dict[str, list[float]] = {}
        self.tape_text = Text("loading markets …", style=DIM)
        self.tape_off = 0
        self.crawl_text = Text("")
        self.crawl_off = 0
        self.tab = "F3"

    # ------------------------------------------------------------- layout
    def compose(self) -> ComposeResult:
        yield Static(id="titlebar")
        yield Static(id="tabs")
        with Horizontal(id="cmdrow"):
            yield Static(">", id="prompt")
            yield Input(placeholder="type a command and press Enter:  MES GIP · SOAL · NVDA GP · WEI · BT NVDA SMA 50 200 · HELP", id="cmd")
        yield Static(id="tape")
        with Grid(id="grid"):
            mon = DataTable(id="monitor", classes="panel", cursor_type="none", show_cursor=False)
            mon.border_title = "MARKET MONITOR · indices"
            yield mon
            ch = PlotextPlot(id="chart", classes="panel")
            ch.border_title = "MES · INTRADAY"
            yield ch
            with Vertical(id="right1"):
                w = DataTable(id="watch", classes="panel", cursor_type="none", show_cursor=False)
                w.border_title = "SOAL WATCH · futures & ETFs"
                yield w
                sb = Static(id="soalbox", classes="panel")
                sb.border_title = "SOAL LEVELS · MES"
                yield sb
            nw = VerticalScroll(Static(id="newstext"), id="news", classes="panel")
            nw.border_title = "TOP NEWS · market"
            yield nw
            with Grid(id="tiles", classes="panel") as tg:
                tg.border_title = "FX · COMMODITIES · CRYPTO"
                for sym, name, _ in TILES:
                    yield Tile(Text(name, style="bold " + AMBER), id="t_" + name)
            with Vertical(id="curvebox", classes="panel") as cb:
                cb.border_title = "US TREASURY CURVE"
                cb.border_subtitle = "today  ·  1 month ago"
                yield PlotextPlot(id="curve")
                yield Static(id="curvetxt")
            with Vertical(id="btbox", classes="panel") as b:
                b.border_title = "BACKTEST"
                yield PlotextPlot(id="btplot")
                yield Static("F8 or  BT NVDA SMA 50 200  tests a rule against buy & hold.", id="btstats")
            inf = VerticalScroll(Static(id="infotext"), id="info", classes="panel")
            inf.border_title = "HELP"
            yield inf
            with Grid(id="heat", classes="panel") as hg:
                hg.border_title = "SECTOR HEATMAP"
                for sym, name in SECTORS:
                    yield Tile(Text(name, style="bold " + WHITE), id="h_" + sym)
        yield Static(id="breaking")
        yield Static(id="status")

    def on_mount(self) -> None:
        mon = self.query_one("#monitor", DataTable)
        mon.add_column("TICKER", key="t")
        mon.add_column("NAME", key="n", width=12)
        mon.add_column("LAST", key="l")
        mon.add_column("NET", key="c")
        mon.add_column("%CHG", key="p")
        mon.add_column("TREND", key="s")
        w = self.query_one("#watch", DataTable)
        for c in ("SYM", "LAST", "%CHG", "VOL"):
            w.add_column(c)
        for pid in ("#chart", "#btplot", "#curve"):
            self.query_one(pid, PlotextPlot).theme = "bbg"
        self.query_one("#cmd", Input).focus()
        self.web = chart_server.start(self.src)
        self.show_help()
        self.tick()
        self.set_interval(1, self.tick)
        self.set_interval(0.25, self.scroll_tapes)
        self.set_interval(60, self.action_refresh_all)
        self.set_interval(300, self.load_spark)
        self.set_interval(600, self.load_news)
        self.set_interval(1800, self.load_curve)
        self.action_refresh_all()
        self.load_spark()
        self.load_news()
        self.load_curve()

    # ------------------------------------------------------------- bars
    def tick(self) -> None:
        now = dt.datetime.now(ET)
        ms = us_market_status(now)
        t = Text()
        t.append("● ", style=RED)
        t.append("● ", style=AMBER)
        t.append("● ", style=GREEN)
        t.append("SOAL TERMINAL", style="bold " + AMBER)
        t.append(" · python terminal.py · yahoo data · textual ui", style=DIM)
        right = Text()
        right.append(f"MKT {ms}", style="bold " + (GREEN if ms == "OPEN" else RED if ms.startswith("CLOSED") else AMBER))
        right.append(f"   {now:%a %d %b %Y  %H:%M:%S} ET", style="bold " + WHITE)
        width = max(10, self.size.width - len(t.plain) - len(right.plain) - 1)
        t.append(" " * width)
        t.append_text(right)
        self.query_one("#titlebar", Static).update(t)
        tb = Text()
        for k, lbl in TABS:
            on = k == self.tab
            tb.append(f" {k} {lbl} ", style=("bold #000000 on " + AMBER) if on else AMBER)
            tb.append(" ")
        self.query_one("#tabs", Static).update(tb)
        mode = "DEMO DATA (not real)" if self.demo else "Yahoo delayed · read-only · no orders"
        st = Text()
        st.append(f" ACTIVE {self.active}", style="bold " + WHITE)
        st.append(f"   panels updated {self.last_world}", style=AMBER)
        st.append(f"   {mode}", style=RED if self.demo else DIM)
        st.append("   ESC command · type QUIT to close", style=DIM)
        self.query_one("#status", Static).update(st)

    def scroll_tapes(self) -> None:
        for wid, attr_t, attr_o, prefix in (("#tape", "tape_text", "tape_off", None), ("#breaking", "crawl_text", "crawl_off", " BREAKING ")):
            txt: Text = getattr(self, attr_t)
            if not txt.plain:
                continue
            w = max(10, self.size.width - (len(prefix) if prefix else 0))
            loop = txt + Text("   ") + txt
            off = getattr(self, attr_o) % (len(txt.plain) + 3)
            view = loop[off:off + w]
            if prefix:
                out = Text()
                out.append(prefix, style="bold #000000 on " + RED)
                out.append(" ")
                out.append_text(view)
                view = out
            self.query_one(wid, Static).update(view)
            setattr(self, attr_o, off + 1)

    # ------------------------------------------------------------- commands
    def on_input_submitted(self, ev: Input.Submitted) -> None:
        text = ev.value.strip()
        ev.input.value = ""
        if text:
            self.run_cmd(text)

    def action_cmd(self, text: str) -> None:
        self.run_cmd(text)

    def action_no_quit(self) -> None:
        self.notify("Terminal stays open. To close it, type QUIT and press Enter.", timeout=4)

    def on_worker_state_changed(self, event: Worker.StateChanged) -> None:
        """A panel update failed: log it and keep the terminal running."""
        if event.state != WorkerState.ERROR:
            return
        err = event.worker.error
        try:
            with open(HERE / "soal_errors.log", "a", encoding="utf-8") as f:
                f.write(f"\n[{dt.datetime.now(ET):%Y-%m-%d %H:%M:%S}] {event.worker.name}: {err!r}\n")
                f.write("".join(traceback.format_exception(type(err), err, err.__traceback__)))
        except Exception:
            pass
        self.notify(f"{event.worker.name}: data hiccup ({type(err).__name__}). Retrying next refresh.", severity="warning", timeout=5)

    def action_focus_cmd(self) -> None:
        self.query_one("#cmd", Input).focus()

    def action_bt_active(self) -> None:
        self.tab = "F8"
        sym = "SPY" if self.active.endswith("=F") or self.active.startswith("^") else self.active
        self.do_bt(sym, 50, 200)

    def action_refresh_all(self) -> None:
        self.load_quotes()
        self.load_intraday()

    def run_cmd(self, text: str) -> None:
        tok = [t for t in text.upper().replace("<GO>", "").split() if t != "GO"]
        if not tok:
            return
        head = tok[0]
        if head in ("QUIT", "EXIT"):
            self.exit()
            return
        if head == "Q":
            return self.info("QUIT?", Text("Type QUIT and press Enter to close the terminal.", style=AMBER))
        if head in ("HELP", "?", "H"):
            self.tab = "F1"
            return self.show_help()
        if head == "WEB":
            import webbrowser
            if self.web is None:
                return self.info("WEB", Text("Chart server didn't start (port 8765 busy?). Close other terminals and restart.", style=RED))
            webbrowser.open(f"http://127.0.0.1:{chart_server.PORT}")
            return self.info("WEB", Text(f"Opened http://127.0.0.1:{chart_server.PORT} in your browser. It updates every 20 s while this terminal is open.", style=WHITE))
        if head == "WEI":
            self.tab = "F6"
            return self.do_wei()
        if head == "ECO":
            self.tab = "F7"
            return self.do_eco()
        if head == "SOAL":
            self.tab = "F2"
            return self.do_soal()
        if head == "TRIALS" and len(tok) > 1 and tok[1] == "RESET":
            self.trials.clear()
            return self.info("BT", Text("Backtest try counter reset to 0 for all tickers."))
        if head == "BT":
            try:
                sym = ALIASES.get(tok[1], tok[1])
                if tok[2] != "SMA":
                    raise ValueError
                fast, slow = int(tok[3]), int(tok[4])
            except (IndexError, ValueError):
                return self.info("ERROR", Text("Backtest format: BT NVDA SMA 50 200", style=RED))
            self.tab = "F8"
            return self.do_bt(sym, fast, slow)
        if head in FUNCS:
            func, arg, sym = head, (tok[1] if len(tok) > 1 else None), self.active
        else:
            sym = ALIASES.get(head, head)
            func = tok[1] if len(tok) > 1 else ("GIP" if sym.endswith("=F") else "GP")
            arg = tok[2] if len(tok) > 2 else None
            if func in PERIODS:
                func, arg = "GP", func
        if func not in FUNCS:
            return self.info("ERROR", Text(f"Unknown command '{text}'. Type HELP for the list.", style=RED))
        self.active = sym
        if func == "GP":
            self.chart_mode = "GP"
            self.tab = "F3"
            self.do_gp(sym, arg)
        elif func == "GIP":
            self.chart_mode = "GIP"
            self.tab = "F3"
            self.load_intraday()
        elif func == "DES":
            self.do_des(sym)
        elif func == "FA":
            self.do_fa(sym)
        elif func == "CN":
            self.tab = "F4"
            self.do_cn(sym)
        elif func == "CF":
            self.do_cf(sym)

    def info(self, title: str, renderable) -> None:
        box = self.query_one("#info", VerticalScroll)
        box.border_title = title
        self.query_one("#infotext", Static).update(renderable)
        box.scroll_home(animate=False)

    def info_t(self, title: str, renderable) -> None:
        self.call_from_thread(self.info, title, renderable)

    def err_t(self, title: str, e: Exception) -> None:
        self.info_t(title, Text(str(e), style=RED))

    def show_help(self) -> None:
        tb = Table(box=None, show_header=False, pad_edge=False, expand=True)
        tb.add_column(style="bold " + WHITE, no_wrap=True)
        tb.add_column(style=AMBER)
        for k, v in HELP_ROWS:
            tb.add_row(k, v)
        self.info("HELP · COMMANDS", tb)

    # ------------------------------------------------------------- market panels
    @work(thread=True, exit_on_error=False, exclusive=True, group="quotes")
    def load_quotes(self) -> None:
        try:
            q = self.src.quotes(ALL_QUOTES)
        except DataError as e:
            self.call_from_thread(self.notify, str(e), severity="error", timeout=8)
            return
        self.quotes = q
        self.call_from_thread(self.paint_markets)

    def paint_markets(self) -> None:
        q, sp = self.quotes, self.sparks
        mon = self.query_one("#monitor", DataTable)
        mon.clear()
        for sym, tick, name in MONITOR:
            d = q.get(sym)
            if not d:
                mon.add_row(Text(tick, style="bold " + AMBER), name, "—", "", "", "")
                continue
            mon.add_row(Text(tick, style="bold " + AMBER), Text(name, style=WHITE, overflow="ellipsis", no_wrap=True), last_box(d["last"], d["chg"]),
                        pct_text(d["chg"], f"{d['chg']:+,.1f}"), pct_text(d["pct"]), sparkline(sp.get(sym, []), 8))
        mon.border_subtitle = f"DataTable · {len(q)} quotes"
        w = self.query_one("#watch", DataTable)
        w.clear()
        for sym, name in WATCH:
            d = q.get(sym)
            if not d:
                w.add_row(Text(name, style="bold " + AMBER), "—", "", "")
                continue
            v = d.get("vol", float("nan"))
            w.add_row(Text(name, style="bold " + AMBER), Text(f"{d['last']:,.2f}", style=WHITE, justify="right"),
                      pct_text(d["pct"]), Text(fmt_num(v, 1) if v == v else "—", style=DIM, justify="right"))
        for sym, name, dp in TILES:
            d = q.get(sym)
            tile = self.query_one("#t_" + name, Tile)
            if not d:
                tile.update(Text(f"{name}\n—", style=AMBER))
                continue
            t = Text()
            t.append(f"{name:<8}", style="bold " + AMBER)
            t.append(f"{d['pct']:+.2f}%\n", style=updown(d["pct"]))
            t.append(f"{d['last']:,.{dp}f}", style="bold " + WHITE)
            tile.update(t)
            tile.styles.background = "#0b2a16" if d["pct"] > 0 else "#2a0b0b" if d["pct"] < 0 else "#141414"
        for sym, name in SECTORS:
            d = q.get(sym)
            tile = self.query_one("#h_" + sym, Tile)
            if not d:
                tile.update(Text(f"{name}\n—", style=WHITE))
                continue
            tile.update(Text.assemble((name + "\n", "bold " + WHITE), (f"{d['pct']:+.2f}%", WHITE)))
            tile.styles.background = heat_bg(d["pct"])
        tape = Text()
        for sym, tick, _ in MONITOR + [(s, n, "") for s, n in WATCH] + [(s, n, "") for s, n, _ in TILES]:
            d = q.get(sym)
            if d:
                tape.append(f" {tick} ", style="bold " + AMBER)
                tape.append(f"{d['last']:,.2f} ", style=WHITE)
                tape.append(f"{'▲' if d['pct'] >= 0 else '▼'}{d['pct']:+.2f}%   ", style=updown(d["pct"]))
        self.tape_text = tape
        self.last_world = dt.datetime.now(ET).strftime("%H:%M:%S")

    @work(thread=True, exit_on_error=False, exclusive=True, group="spark")
    def load_spark(self) -> None:
        try:
            self.sparks = self.src.spark([s for s, *_ in MONITOR])
        except DataError:
            return
        if self.quotes:
            self.call_from_thread(self.paint_markets)

    @work(thread=True, exit_on_error=False, exclusive=True, group="news")
    def load_news(self) -> None:
        try:
            items = self.src.news("SPY")
        except DataError as e:
            return self.call_from_thread(self.query_one("#newstext", Static).update, Text(str(e), style=RED))
        hot = ("fed", "cpi", "fomc", "powell", "rate", "jobs", "inflation", "tariff", "crash", "surge", "plunge", "record")
        tb = Table(box=None, show_header=False, pad_edge=False, expand=True)
        tb.add_column(style=DIM, no_wrap=True, width=5)
        tb.add_column(width=3, justify="right", style=AMBER)
        tb.add_column(ratio=1)
        crawl = Text()
        for i, n in enumerate(items[:14], 1):
            t = str(n["time"])
            hh = t[-5:] if len(t) >= 5 else t
            is_hot = any(k in n["title"].lower() for k in hot)
            tb.add_row(hh, f"{i})", Text(n["title"], style=("bold " + AMBER) if is_hot else WHITE, overflow="ellipsis", no_wrap=True))
            crawl.append(f"{hh}  ", style="bold " + AMBER)
            crawl.append(n["title"].upper() + "   ·   ", style=WHITE)

        def apply():
            self.query_one("#newstext", Static).update(tb)
            self.query_one("#news", VerticalScroll).border_subtitle = f"{len(items)} headlines · yahoo"
            self.crawl_text = crawl
        self.call_from_thread(apply)

    @work(thread=True, exit_on_error=False, exclusive=True, group="curve")
    def load_curve(self) -> None:
        try:
            c = self.src.curve()
        except DataError:
            return
        xs = list(range(1, len(c["tenors"]) + 1))

        def draw():
            w = self.query_one("#curve", PlotextPlot)
            p = w.plt
            p.clear_figure()
            ago = [y for y in c["ago"] if y == y]
            if len(ago) == len(xs):
                p.plot(xs, c["ago"], color=GREY_RGB, marker="braille")
            p.plot(xs, c["now"], color=AMBER_RGB, marker="braille")
            p.scatter(xs, c["now"], color=AMBER_RGB, marker="●")
            p.xticks(xs, c["tenors"])
            w.refresh()
            t = Text()
            for ten, n, a in zip(c["tenors"], c["now"], c["ago"]):
                t.append(f"{ten} ", style=DIM)
                t.append(f"{n:.3f}% ", style="bold " + WHITE)
                if a == a:
                    t.append(f"{(n - a) * 100:+.0f}bp  ", style=updown(n - a))
            self.query_one("#curvetxt", Static).update(t)
        self.call_from_thread(draw)

    # ------------------------------------------------------------- SOAL plan
    def load_plan(self) -> dict | None:
        try:
            return json.loads((HERE / "levels_today.json").read_text(encoding="utf-8"))
        except Exception:
            return None

    @staticmethod
    def zone_of(px: float, keys: list[float]) -> tuple[str, str]:
        if len(keys) < 3:
            return "—", AMBER
        hi, mid, lo = keys[0], keys[1], keys[-1]
        if px > hi:
            return "LONG ZONE", GREEN
        if px > mid:
            return "BOUNCE BAND", AMBER
        if px >= lo:
            return "NO-TRADE ZONE", WHITE
        return "SHORT ZONE", RED

    @work(thread=True, exit_on_error=False, exclusive=True, group="intraday")
    def load_intraday(self) -> None:
        sym = self.active if self.chart_mode == "GIP" else "MES=F"
        try:
            bars = self.src.intraday_bars(sym, "2m", "5d")
        except DataError as e:
            if self.chart_mode == "GIP":
                self.call_from_thread(self.notify, str(e), severity="error", timeout=6)
            return
        last_day = bars.index[-1].date()
        day = bars[[i.date() == last_day for i in bars.index]]
        if len(day) < 5:
            day = bars.tail(195)
        if sym == "MES=F":
            self.call_from_thread(self.paint_soalbox, bars)
        if self.chart_mode != "GIP":
            return
        plan = self.load_plan() if sym == "MES=F" else None
        self.call_from_thread(self.draw_intraday, sym, day, plan)

    def draw_intraday(self, sym: str, day, plan: dict | None) -> None:
        w = self.query_one("#chart", PlotextPlot)
        p = w.plt
        p.clear_figure()
        xs = list(range(len(day)))
        close = day.Close.astype(float).tolist()
        p.plot(xs, close, color=AMBER_RGB, marker="braille", fillx=False)
        volu = day.get("Volume")
        if volu is not None and float(volu.sum()) > 0:
            tp = (day.High + day.Low + day.Close) / 3
            vwap = ((tp * volu).cumsum() / volu.cumsum()).tolist()
            p.plot(xs, vwap, color=BLUE_RGB, marker="braille")
        lo, hi = min(day.Low), max(day.High)
        if plan:
            pad = (hi - lo) * 0.15 + 2
            for lv in plan.get("levels", []):
                y = float(lv["mes"])
                if lo - pad <= y <= hi + pad and lv.get("key"):
                    col = GREEN_RGB if lv.get("side") == "long" else RED_RGB if lv.get("side") == "short" else GREY_RGB
                    p.hline(y, col)
        ticks = [0, len(xs) // 2, len(xs) - 1] if len(xs) > 2 else xs
        p.xticks(ticks, [day.index[i].strftime("%H:%M") for i in ticks])
        last, first = close[-1], close[0]
        w.border_title = f"{sym.replace('=F', '')} · INTRADAY  {last:,.2f}  {last - first:+,.2f} ({(last / first - 1) * 100:+.2f}%)"
        sub = f"H {hi:,.2f}  L {lo:,.2f}"
        if volu is not None and float(volu.sum()) > 0:
            sub += f"  VWAP {vwap[-1]:,.2f}"
        if plan:
            sub += "  · lines: green long · grey bias · red breakdown"
        w.border_subtitle = sub + f" · {len(day)} bars"
        w.refresh()

    def paint_soalbox(self, bars) -> None:
        plan = self.load_plan()
        box = self.query_one("#soalbox", Static)
        if not plan:
            box.update(Text("No levels_today.json yet.", style=DIM))
            return
        px = float(bars.Close.iloc[-1])
        levels = sorted(plan["levels"], key=lambda x: -x["mes"])
        keys = [l["mes"] for l in levels if l.get("key")]
        z, zc = self.zone_of(px, keys)
        stop = float(plan.get("stop_pts", 10))
        a = float(vol.atr(bars, 30).iloc[-1])
        verdict, _ = vol.stop_check(stop, a)
        vc = {"OK": GREEN, "TIGHT": AMBER, "TOO TIGHT": RED}.get(verdict, DIM)
        up = next((l for l in reversed(levels) if l["mes"] > px), None)
        dn = next((l for l in levels if l["mes"] < px), None)
        t = Text()
        t.append(f"MES {px:,.2f}  ", style="bold " + WHITE)
        t.append(f"{z}\n", style="bold " + zc)
        if up:
            t.append(f"▲ {up['mes']:,.0f} (+{up['mes'] - px:.1f}) ", style=GREEN)
            t.append(f"{up['note'][:26]}\n", style=DIM, )
        if dn:
            t.append(f"▼ {dn['mes']:,.0f} (-{px - dn['mes']:.1f}) ", style=RED)
            t.append(f"{dn['note'][:26]}\n", style=DIM)
        t.append(f"ATR {a:.1f} vs stop {stop:g} → ", style=AMBER)
        t.append(verdict, style="bold " + vc)
        box.update(t)
        box.border_subtitle = plan.get("title", "")[:48]

    @work(thread=True, exit_on_error=False, exclusive=True, group="info")
    def do_soal(self) -> None:
        cfg = self.load_plan()
        if not cfg:
            return self.err_t("SOAL", Exception("Couldn't read levels_today.json"))
        levels = sorted(cfg["levels"], key=lambda x: -x["mes"])
        vol_line = Text("Volatility: no intraday candles yet", style=DIM)
        try:
            bars = self.src.intraday_bars("MES=F", "2m", "2d")
            px, when = float(bars.Close.iloc[-1]), bars.index[-1].strftime("%H:%M ET")
            stop = float(cfg.get("stop_pts", 10))
            a = float(vol.atr(bars, 30).iloc[-1])
            pk = vol.parkinson_points(bars, 30)
            verdict, why = vol.stop_check(stop, a)
            vst = {"OK": GREEN, "TIGHT": AMBER, "TOO TIGHT": RED}.get(verdict, DIM)
            vol_line = Text.assemble(("Volatility: ", "bold"), (f"ATR {a:.1f} · Parkinson {pk:.1f} · stop {stop:g} → ", ""),
                                     (verdict, "bold " + vst), (f"  {why}", DIM))
        except DataError as e:
            px, when = None, str(e)
        keys = [l["mes"] for l in levels if l.get("key")]
        tb = Table(box=None, header_style="bold " + DIM, pad_edge=False, expand=True)
        tb.add_column("MES", justify="right", no_wrap=True)
        tb.add_column("AWAY", justify="right", no_wrap=True)
        tb.add_column("LEVEL", ratio=1)
        placed = px is None
        for l in levels:
            if not placed and px >= l["mes"]:
                tb.add_row(Text(f"{px:,.2f}", style="bold #000000 on " + AMBER), "", Text(f"◀ MES now ({when})", style="bold " + WHITE))
                placed = True
            away = "" if px is None else f"{l['mes'] - px:+.2f}"
            st = ("bold " + GREEN) if l.get("side") == "long" else ("bold " + RED) if l.get("side") == "short" else ("bold " + WHITE if l.get("key") else AMBER)
            tb.add_row(Text(f"{l['mes']:,.0f}", style=st), Text(away, style=DIM), Text(l["note"], style=st))
        if not placed:
            tb.add_row(Text(f"{px:,.2f}", style="bold #000000 on " + AMBER), "", Text(f"◀ MES now ({when})", style="bold " + WHITE))
        z, zc = self.zone_of(px, keys) if px is not None else ("—", AMBER)
        head = Text.assemble((f"{cfg.get('title', 'SOAL plan')}\n", "bold " + WHITE), ("ZONE ", AMBER), (z, "bold " + zc),
                             (f"   {cfg.get('bias', '')}\n", AMBER))
        rules = Text("\n".join(f"• {r}" for r in cfg.get("rules", [])), style=DIM)
        self.info_t("SOAL · plan vs MES (Yahoo ~10 min delayed, trade from TopstepX)", Group(head, vol_line, Text(""), tb, Text(""), rules))

    # ------------------------------------------------------------- GP (daily)
    @work(thread=True, exit_on_error=False, exclusive=True, group="chart")
    def do_gp(self, sym: str, period: str | None) -> None:
        period = period or "6M"
        n = PERIODS.get(period, 126)
        try:
            df = self.src.daily(sym, years=max(2, int(n / 252) + 2))
        except DataError as e:
            return self.err_t("CHART", e)
        df = df.copy()
        df["SMA50"] = df.Close.rolling(50).mean()
        df["SMA200"] = df.Close.rolling(200).mean()
        d = df.iloc[-n:]
        last, prev = float(d.Close.iloc[-1]), float(d.Close.iloc[-2])

        def draw():
            w = self.query_one("#chart", PlotextPlot)
            p = w.plt
            p.clear_figure()
            p.date_form("Y-m-d")
            dates = [x.strftime("%Y-%m-%d") for x in d.index]
            if n <= 252:
                p.candlestick(dates, {"Open": d.Open.tolist(), "High": d.High.tolist(),
                                      "Low": d.Low.tolist(), "Close": d.Close.tolist()}, colors=[GREEN_RGB, RED_RGB])
            else:
                p.plot(dates, d.Close.tolist(), color=AMBER_RGB, marker="braille")
            for col, colr in (("SMA50", BLUE_RGB), ("SMA200", (230, 120, 255))):
                s = d[col].dropna()
                if len(s):
                    p.plot([x.strftime("%Y-%m-%d") for x in s.index], s.tolist(), color=colr, marker="braille", label=col)
            p.xticks([dates[0], dates[len(dates) // 2], dates[-1]])
            chg = (last / prev - 1) * 100
            w.border_title = f"{sym} · GP {period}  {last:,.2f}  {chg:+.2f}%"
            w.border_subtitle = f"daily · 50d {fmt_num(df.SMA50.iloc[-1])} · 200d {fmt_num(df.SMA200.iloc[-1])}"
            w.refresh()
        self.call_from_thread(draw)

    # ------------------------------------------------------------- DES / FA / CN / CF / WEI / ECO
    @work(thread=True, exit_on_error=False, exclusive=True, group="info")
    def do_des(self, sym: str) -> None:
        try:
            i = self.src.describe(sym)
        except DataError as e:
            return self.err_t("DES", e)
        tb = Table(box=None, show_header=False, pad_edge=False, expand=True)
        tb.add_column(style="bold " + AMBER, no_wrap=True)
        tb.add_column(style=WHITE, ratio=1)
        dy = i.get("dividendYield")
        for k, v in [("Name", i.get("longName") or i.get("shortName")), ("Sector", i.get("sector")),
                     ("Industry", i.get("industry")), ("Market cap", fmt_num(i.get("marketCap"))),
                     ("P/E ttm / fwd", f"{fmt_num(i.get('trailingPE'))} / {fmt_num(i.get('forwardPE'))}"),
                     ("Div yield", f"{dy:.2f}%" if isinstance(dy, (int, float)) else "—"),
                     ("52w range", f"{fmt_num(i.get('fiftyTwoWeekLow'))} – {fmt_num(i.get('fiftyTwoWeekHigh'))}"),
                     ("Employees", fmt_num(i.get("fullTimeEmployees"), 0) if i.get("fullTimeEmployees") else "—"),
                     ("HQ", ", ".join(x for x in (i.get("city"), i.get("country")) if x)), ("Web", i.get("website"))]:
            tb.add_row(k, str(v or "—"))
        tb.add_row("About", Text(i.get("longBusinessSummary") or "—", style=AMBER))
        self.info_t(f"DES · {sym}", tb)

    @work(thread=True, exit_on_error=False, exclusive=True, group="info")
    def do_fa(self, sym: str) -> None:
        try:
            f = self.src.financials(sym)
        except DataError as e:
            return self.err_t("FA", e)
        tb = Table(box=None, header_style="bold " + DIM, pad_edge=False, expand=True)
        tb.add_column("ANNUAL", style="bold " + AMBER, no_wrap=True)
        for c in f.columns:
            tb.add_column(str(c), justify="right", style=WHITE)
        for idx, row in f.iterrows():
            tb.add_row(idx, *[f"{v:,.2f}" if idx == "Diluted EPS" else fmt_num(v) for v in row.tolist()])
        self.info_t(f"FA · {sym} · income statement", tb)

    @work(thread=True, exit_on_error=False, exclusive=True, group="info")
    def do_cn(self, sym: str) -> None:
        try:
            items = self.src.news(sym)
        except DataError as e:
            return self.err_t("NEWS", e)
        tb = Table(box=None, show_header=False, pad_edge=False, expand=True)
        tb.add_column(style=DIM, no_wrap=True, width=11)
        tb.add_column(ratio=1)
        for n in items:
            tb.add_row(str(n["time"]), Text.assemble((n["title"], "bold " + WHITE), (f"  {n['publisher']}", DIM)))
        self.info_t(f"NEWS · {sym}", tb)

    @work(thread=True, exit_on_error=False, exclusive=True, group="info")
    def do_cf(self, sym: str) -> None:
        try:
            items = self.src.filings(sym)
        except DataError as e:
            return self.err_t("CF", e)
        tb = Table(box=None, header_style="bold " + DIM, pad_edge=False, expand=True)
        for c in ("FILED", "FORM", "DESCRIPTION"):
            tb.add_column(c, style=WHITE)
        for x in items:
            tb.add_row(x["date"], x["form"], x["desc"])
        self.info_t(f"CF · {sym} · SEC EDGAR", tb)

    @work(thread=True, exit_on_error=False, exclusive=True, group="info")
    def do_wei(self) -> None:
        try:
            q = self.src.quotes([s for s, _, _ in WEI])
        except DataError as e:
            return self.err_t("WEI", e)
        tb = Table(box=None, header_style="bold " + DIM, pad_edge=False, expand=True)
        for c, j in (("INDEX", "left"), ("REGION", "left"), ("LAST", "right"), ("NET", "right"), ("%CHG", "right")):
            tb.add_column(c, justify=j)
        for s, name, reg in WEI:
            d = q.get(s)
            if d:
                tb.add_row(Text(name, style=AMBER), Text(reg, style=DIM), Text(f"{d['last']:,.2f}", style=WHITE),
                           pct_text(d["chg"], f"{d['chg']:+,.2f}"), pct_text(d["pct"]))
            else:
                tb.add_row(name, reg, "—", "", "")
        self.info_t("WEI · world equity indices", tb)

    @work(thread=True, exit_on_error=False, exclusive=True, group="info")
    def do_eco(self) -> None:
        try:
            rows = self.src.eco()
        except DataError as e:
            return self.err_t("ECO", e)
        tb = Table(box=None, header_style="bold " + DIM, pad_edge=False, expand=True)
        tb.add_column("DATE", no_wrap=True, style=AMBER)
        tb.add_column("RELEASE", style=WHITE)
        for r in rows:
            tb.add_row(r["date"], r["name"])
        if not rows:
            tb.add_row("—", "No major releases found in the next 14 days.")
        self.info_t("ECO · next 14 days (FRED release dates)", tb)

    # ------------------------------------------------------------- BT
    @work(thread=True, exit_on_error=False, exclusive=True, group="bt")
    def do_bt(self, sym: str, fast: int, slow: int) -> None:
        self.call_from_thread(self.query_one("#btstats", Static).update, f"Backtesting {sym} SMA {fast}/{slow} …")
        try:
            df = self.src.daily(sym, years=10)
            r = bt.sma_cross(df, fast, slow)
        except (DataError, ValueError) as e:
            self.call_from_thread(self.query_one("#btstats", Static).update, Text(str(e), style=RED))
            return

        def pct(x):
            return "—" if x != x else f"{x * 100:+.1f}%"

        def num(x):
            return "—" if x != x else f"{x:.2f}"
        tb = Table(box=None, header_style="bold " + DIM, pad_edge=False, expand=True)
        for c in ("", "CAGR", "MAXDD", "SHARPE", "TRADES"):
            tb.add_column(c, justify="right" if c else "left", no_wrap=True)
        for part, label in (("in", "IN 70%"), ("oos", "OUT 30%")):
            s, b = r[part]["strat"], r[part]["bh"]
            tb.add_row(Text(f"{label} rule", style="bold " + WHITE), pct(s.cagr), pct(s.max_dd), num(s.sharpe), str(s.trades))
            tb.add_row(Text(f"{label} buy&hold", style=DIM), pct(b.cagr), pct(b.max_dd), num(b.sharpe), "1")
        o = r["oos_ret"].dropna()
        if len(o) > 1 and o.std() > 0:
            self.trials.setdefault(sym, []).append(float(o.mean() / o.std()))
        lk = bt.luck_check(r["oos_ret"], self.trials.get(sym, []))
        if lk["ok"]:
            st = "bold " + (GREEN if lk["verdict"] == "likely REAL" else AMBER if lk["verdict"] == "UNCLEAR" else RED)
            luck = Text.assemble(("LUCK CHECK ", "bold " + AMBER), (lk["verdict"], st),
                                 (f"  edge {lk['psr'] * 100:.0f}% · after {lk['trials']} {'try' if lk['trials'] == 1 else 'tries'}: {lk['dsr'] * 100:.0f}%", DIM))
        else:
            luck = Text(f"Luck check: {lk['why']}", style=DIM)
        es, eb = r["eq_strat"], r["eq_bh"]
        step = max(1, len(es) // 400)
        es, eb = es.iloc[::step], eb.iloc[::step]

        def draw():
            w = self.query_one("#btplot", PlotextPlot)
            p = w.plt
            p.clear_figure()
            p.date_form("Y-m-d")
            dates = [x.strftime("%Y-%m-%d") for x in es.index]
            p.plot(dates, eb.tolist(), color=GREY_RGB, marker="braille", label="buy & hold")
            p.plot(dates, es.tolist(), color=AMBER_RGB, marker="braille", label=f"SMA {fast}/{slow}")
            p.vline(r["split"].strftime("%Y-%m-%d"), color=(90, 90, 90))
            p.xticks([dates[0], r["split"].strftime("%Y-%m-%d"), dates[-1]])
            box = self.query_one("#btbox", Vertical)
            box.border_title = f"BACKTEST · {sym} SMA {fast}/{slow} · 10y"
            box.border_subtitle = "next-bar fills · 0.1%/trade · line = out-of-sample"
            w.refresh()
            self.query_one("#btstats", Static).update(Group(tb, luck))
        self.call_from_thread(draw)


def main() -> None:
    ap = argparse.ArgumentParser(description="SOAL Bloomberg-style terminal (read-only)")
    ap.add_argument("--demo", action="store_true", help="made-up data, no internet needed")
    a = ap.parse_args()
    if sys.platform == "win32":
        os.system("")
    Terminal(demo=a.demo).run()


if __name__ == "__main__":
    main()
