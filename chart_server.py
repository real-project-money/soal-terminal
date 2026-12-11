"""Local chart page for the SOAL terminal (TradingView lightweight-charts).

Started by terminal.py (or run alone: python chart_server.py [--demo]).
Serves only on 127.0.0.1, so nothing is reachable from other computers.
Read-only: it shows prices and levels; it cannot place orders.

  http://127.0.0.1:8765/            the chart page
  http://127.0.0.1:8765/bars?sym=MES=F&iv=2m
"""
from __future__ import annotations

import json
import math
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import volatility as vol
from data import DataError, Source

HERE = Path(__file__).resolve().parent
PORT = 8765
ALLOWED = {"MES=F", "ES=F", "NQ=F", "SPY", "QQQ", "^GSPC", "^VIX"}
INTERVALS = {"1m": "1d", "2m": "2d", "5m": "5d", "15m": "5d"}


def _plan() -> dict | None:
    try:
        return json.loads((HERE / "levels_today.json").read_text(encoding="utf-8"))
    except Exception:
        return None


def bars_payload(src: Source, sym: str, iv: str) -> dict:
    if sym not in ALLOWED:
        raise DataError(f"symbol {sym} not allowed")
    if iv not in INTERVALS:
        iv = "2m"
    b = src.intraday_bars(sym, iv, INTERVALS[iv])
    last_day = b.index[-1].date()
    day = b[[i.date() == last_day for i in b.index]]
    if len(day) < 5:
        day = b.tail(200)
    off = int(day.index[-1].utcoffset().total_seconds()) if day.index.tz is not None else 0
    rows, vwap = [], []
    cum_pv = cum_v = 0.0
    for ts, r in day.iterrows():
        t = int(ts.timestamp()) + off  # shift so the chart's clock reads New York time
        v = float(r.get("Volume", 0) or 0)
        rows.append({"time": t, "open": float(r.Open), "high": float(r.High), "low": float(r.Low),
                     "close": float(r.Close), "volume": v})
        tp = (r.High + r.Low + r.Close) / 3
        cum_pv += tp * v
        cum_v += v
        if cum_v > 0:
            vwap.append({"time": t, "value": float(cum_pv / cum_v)})
    out = {"sym": sym, "iv": iv, "bars": rows, "vwap": vwap, "asof": day.index[-1].strftime("%H:%M ET")}
    a = float(vol.atr(b, 30).iloc[-1])
    out["atr"] = None if math.isnan(a) else round(a, 2)
    plan = _plan() if sym == "MES=F" else None
    if plan:
        stop = float(plan.get("stop_pts", 10))
        verdict, why = vol.stop_check(stop, a)
        out["plan"] = {"title": plan.get("title", ""), "bias": plan.get("bias", ""), "stop": stop,
                       "verdict": verdict, "why": why, "levels": plan.get("levels", [])}
    return out


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SOAL chart</title>
<style>
:root{--am:#ffb000;--dim:#8a6a1a;--gr:#00d26a;--rd:#ff3b30;--wh:#fff}
*{box-sizing:border-box}html,body{margin:0;height:100%;background:#000;color:var(--am);font:13px/1.4 "JetBrains Mono",Consolas,monospace}
header{display:flex;flex-wrap:wrap;gap:6px 16px;align-items:center;padding:6px 10px;border-bottom:1px solid var(--am)}
header b.brand{background:var(--am);color:#000;padding:1px 8px}
button{font:inherit;background:#000;color:var(--am);border:1px solid var(--dim);padding:3px 9px;cursor:pointer;min-height:28px}
button.on{background:var(--am);color:#000;border-color:var(--am)}
#px{color:var(--wh);font-weight:700;font-size:18px}
.info{display:flex;flex-wrap:wrap;gap:4px 18px;padding:6px 10px;border-bottom:1px solid #2a1f00}
.info span{white-space:nowrap}.dim{color:var(--dim)}.g{color:var(--gr)}.r{color:var(--rd)}.w{color:var(--wh)}
#chart{position:absolute;top:84px;left:0;right:0;bottom:22px}
footer{position:absolute;bottom:0;left:0;right:0;height:22px;padding:2px 10px;color:var(--dim);border-top:1px solid #2a1f00}
#err{color:var(--rd)}
</style></head><body>
<header>
 <b class="brand">SOAL CHART</b>
 <span id="syms"></span><span id="ivs"></span><span id="styles"></span>
 <span id="px">—</span><span id="chg"></span>
 <span class="dim" id="asof"></span><span id="err"></span>
</header>
<div class="info" id="info"><span class="dim">loading…</span></div>
<div id="chart"></div>
<footer>Yahoo data ~10 min delayed · read-only, no orders · trade from TopstepX · lines: <span class="g">green long</span> · <span class="w">white bias</span> · <span class="r">red breakdown</span> · amber stops/targets · <span style="color:#4aa8ff">blue VWAP</span></footer>
<script src="https://unpkg.com/lightweight-charts@4.2.3/dist/lightweight-charts.standalone.production.js"></script>
<script>
{
const SYMS=[["MES=F","MES"],["ES=F","ES"],["NQ=F","NQ"],["SPY","SPY"],["QQQ","QQQ"],["^VIX","VIX"]];
const IVS=["1m","2m","5m","15m"];
let sym="MES=F", iv="2m", style="LINE", lines=[], timer=null, fitted=false, lastData=null;
try{style=localStorage.getItem('soalStyle')||"LINE"}catch(e){}
const $=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function btns(id,list,get,set){$(id).innerHTML=list.map(x=>{const v=Array.isArray(x)?x[0]:x,l=Array.isArray(x)?x[1]:x;return `<button data-v="${esc(v)}" class="${get()===v?'on':''}">${esc(l)}</button>`}).join(' ');
 $(id).querySelectorAll('button').forEach(b=>b.onclick=()=>{set(b.dataset.v);fitted=false;btns(id,list,get,set);load()})}
btns('syms',SYMS,()=>sym,v=>sym=v);btns('ivs',IVS,()=>iv,v=>iv=v);
btns('styles',["LINE","CANDLES"],()=>style,v=>{style=v;try{localStorage.setItem('soalStyle',v)}catch(e){}});
const el=$('chart');
const chart=LightweightCharts.createChart(el,{autoSize:true,layout:{background:{color:'#000'},textColor:'#ffb000',fontFamily:'Consolas,monospace'},
 grid:{vertLines:{color:'#141008'},horzLines:{color:'#141008'}},rightPriceScale:{borderColor:'#5a4410'},
 timeScale:{borderColor:'#5a4410',timeVisible:true,secondsVisible:false},crosshair:{mode:0}});
const candles=chart.addCandlestickSeries({upColor:'#00d26a',downColor:'#ff3b30',borderVisible:false,wickUpColor:'#00d26a',wickDownColor:'#ff3b30'});
const area=chart.addAreaSeries({lineColor:'#ffb000',lineWidth:2,topColor:'rgba(255,176,0,0.32)',bottomColor:'rgba(255,176,0,0.0)',priceLineColor:'#ffb000',crosshairMarkerBackgroundColor:'#ffb000'});
const vwap=chart.addLineSeries({color:'#4aa8ff',lineWidth:1,priceLineVisible:false,lastValueVisible:false});
const volu=chart.addHistogramSeries({priceScaleId:'',priceFormat:{type:'volume'},lastValueVisible:false,priceLineVisible:false});
volu.priceScale().applyOptions({scaleMargins:{top:0.85,bottom:0}});
function zone(px,keys){if(keys.length<3)return['—','w'];const[hi,mid,lo]=[keys[0],keys[1],keys[keys.length-1]];
 if(px>hi)return['LONG ZONE','g'];if(px>mid)return['BOUNCE BAND',''];if(px>=lo)return['NO-TRADE ZONE','w'];return['SHORT ZONE','r']}
async function load(){
 try{
  const r=await fetch(`/bars?sym=${encodeURIComponent(sym)}&iv=${iv}`);const d=await r.json();
  if(d.error){$('err').textContent=d.error;return}$('err').textContent='';
  const isLine=style==="LINE";
  candles.setData(isLine?[]:d.bars.map(b=>({time:b.time,open:b.open,high:b.high,low:b.low,close:b.close})));
  area.setData(isLine?d.bars.map(b=>({time:b.time,value:b.close})):[]);
  vwap.setData(d.vwap);
  volu.setData(d.bars.map(b=>({time:b.time,value:b.volume,color:b.close>=b.open?'rgba(0,210,106,.35)':'rgba(255,59,48,.35)'})));
  lines.forEach(([s,l])=>s.removePriceLine(l));lines=[];
  const host=isLine?area:candles;
  const last=d.bars[d.bars.length-1],first=d.bars[0];
  const ch=last.close-first.open;
  $('px').textContent=`${sym.replace('=F','')} ${last.close.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2})}`;
  $('chg').className=ch>=0?'g':'r';$('chg').textContent=`${ch>=0?'+':''}${ch.toFixed(2)} (${(ch/first.open*100).toFixed(2)}%)`;
  $('asof').textContent=`as of ${d.asof}`;
  let info=`<span>ATR(30) <b class="w">${d.atr??'—'}</b> pts</span>`;
  if(d.plan){
   const lv=[...d.plan.levels].sort((a,b)=>b.mes-a.mes);const keys=lv.filter(l=>l.key).map(l=>l.mes);
   for(const l of lv){const c=l.side==='long'?'#00d26a':l.side==='short'?'#ff3b30':l.key?'#ffffff':'#8a6a1a';
    lines.push([host,host.createPriceLine({price:l.mes,color:c,lineWidth:l.key?2:1,lineStyle:l.key?0:2,axisLabelVisible:!!l.key,title:l.key?l.note.slice(0,34):''})])}
   const[z,zc]=zone(last.close,keys);const up=[...lv].reverse().find(l=>l.mes>last.close),dn=lv.find(l=>l.mes<last.close);
   const vc={'OK':'g','TIGHT':'','TOO TIGHT':'r'}[d.plan.verdict]??'dim';
   info=`<span>ZONE <b class="${zc}">${z}</b></span>`+
    (up?`<span class="g">▲ ${up.mes} (+${(up.mes-last.close).toFixed(1)}) <span class="dim">${esc(up.note.slice(0,30))}</span></span>`:'')+
    (dn?`<span class="r">▼ ${dn.mes} (−${(last.close-dn.mes).toFixed(1)}) <span class="dim">${esc(dn.note.slice(0,30))}</span></span>`:'')+
    `<span>ATR ${d.atr??'—'} vs stop ${d.plan.stop} → <b class="${vc}">${esc(d.plan.verdict)}</b></span>`+
    `<span class="dim">${esc(d.plan.title)}</span>`;
  }
  $('info').innerHTML=info;
  if(!fitted){chart.timeScale().fitContent();fitted=true}
 }catch(e){$('err').textContent=' connection lost — is the terminal still running?'}
}
load();timer=setInterval(load,20000);
}
</script></body></html>"""


def make_handler(src: Source):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):  # keep the terminal screen clean
            pass

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
            if u.path == "/bars":
                q = parse_qs(u.query)
                try:
                    data = bars_payload(src, q.get("sym", ["MES=F"])[0], q.get("iv", ["2m"])[0])
                except Exception as e:  # report, don't crash the server
                    data = {"error": str(e)[:200]}
                return self._send(200, json.dumps(data).encode(), "application/json")
            self._send(404, b"not found", "text/plain")
    return H


def start(src: Source, port: int = PORT) -> ThreadingHTTPServer | None:
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(src))
    except OSError:
        return None  # port busy: another terminal is already serving it
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


if __name__ == "__main__":
    import argparse
    import webbrowser
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    a = ap.parse_args()
    s = start(Source(demo=a.demo))
    print(f"SOAL chart on http://127.0.0.1:{PORT}  (Ctrl+C to stop)")
    webbrowser.open(f"http://127.0.0.1:{PORT}")
    threading.Event().wait()
