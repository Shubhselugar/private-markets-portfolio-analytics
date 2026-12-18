"""Visual system: tokens, CSS, plotly template, ticker, KPI strip and formatters."""
from __future__ import annotations

import html
import json

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

INK = "#0E1A2B"; PANEL = "#13243A"; PANEL2 = "#182D47"; LINE = "rgba(201,212,227,0.10)"
TEXT = "#DCE4EE"; MUTED = "#8FA3BC"; BRASS = "#C9A227"; MINT = "#3DDC97"; CORAL = "#FF6B6B"
SERIES = ["#C9A227", "#4FC3C9", "#9AA5FF", "#3DDC97", "#E8C9A0", "#6FA8FF", "#FF9F7A", "#B98BD9"]
AC_COLORS = {"Private Equity": "#C9A227", "Private Debt": "#4FC3C9", "Real Assets": "#9AA5FF"}

FONTS = ("https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1"
         "&family=Manrope:wght@400;500;600;700;800&display=swap")

CSS = f"""
<style>
@import url('{FONTS}');
html, body, .stApp, .stMarkdown, p, div, label, input, textarea, button, li, td, th {{
  font-family: 'Manrope', system-ui, sans-serif; font-feature-settings: "tnum" 1, "lnum" 1;
}}
[data-testid="stIconMaterial"], .material-symbols-rounded, span[class*="material"] {{
  font-family: 'Material Symbols Rounded' !important; font-feature-settings: normal; }}
.stApp {{ background: radial-gradient(1200px 600px at 85% -10%, #1B3352 0%, {INK} 55%) fixed; }}
[data-testid="stHeader"] {{ background: transparent; height: 0; }}
.block-container {{ padding-top: 0.6rem !important; padding-bottom: 3rem; max-width: 1480px; }}
[data-testid="stSidebar"] {{ background: #0B1624; border-right: 1px solid {LINE}; }}
[data-testid="stSidebar"] h2 {{ font-family: 'Instrument Serif', serif !important; font-weight: 400; font-size: 1.7rem; color: {TEXT}; }}
[data-testid="stSidebarNav"] a span {{ font-weight: 600; }}
h1, h2, h3 {{ color: {TEXT}; letter-spacing: -0.01em; }}
.page-title {{ font-family: 'Instrument Serif', serif; font-size: 3.1rem; line-height: 1.02; color: {TEXT};
              margin: 0.9rem 0 0.2rem 0; }}
.page-sub {{ color: {MUTED}; font-size: 0.98rem; margin-bottom: 1.1rem; max-width: 78ch; }}
.sec {{ font-family: 'Instrument Serif', serif; font-size: 1.65rem; color: {TEXT}; margin: 1.6rem 0 0.1rem 0; }}
.sec-sub {{ color: {MUTED}; font-size: 0.88rem; margin-bottom: 0.6rem; }}
/* KPI ledger strip: one surface, hairline dividers - not a card grid */
.strip {{ display: grid; grid-template-columns: repeat(var(--n), minmax(0, 1fr)); background: {PANEL};
         border: 1px solid {LINE}; border-radius: 14px; overflow: hidden; margin: 0.3rem 0 0.4rem 0; }}
.kpi {{ padding: 14px 18px 13px 18px; border-left: 1px solid {LINE}; min-width: 0; }}
.kpi:first-child {{ border-left: none; }}
.kpi .l {{ color: {MUTED}; font-size: 0.78rem; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.kpi .v {{ color: {TEXT}; font-size: 1.55rem; font-weight: 700; letter-spacing: -0.02em; margin-top: 2px; white-space: nowrap; }}
.kpi .d {{ font-size: 0.78rem; font-weight: 600; margin-top: 1px; color: {MUTED}; white-space: nowrap; }}
.kpi.hero .v {{ color: {BRASS}; }}
.up {{ color: {MINT} !important; }} .dn {{ color: {CORAL} !important; }}
@media (max-width: 900px) {{ .strip {{ grid-template-columns: repeat(2, 1fr); }} .kpi {{ border-left: none; border-top: 1px solid {LINE}; }} }}
/* plot + table panels */
[data-testid="stPlotlyChart"] {{ border-radius: 12px; overflow: hidden; outline: 1px solid {LINE}; outline-offset: -1px; }}
[data-testid="stDataFrame"] {{ border: 1px solid {LINE}; border-radius: 12px; overflow: hidden; }}
[data-testid="stExpander"] {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 12px; }}
.stTabs [data-baseweb="tab-list"] {{ gap: 4px; border-bottom: 1px solid {LINE}; }}
.stTabs [data-baseweb="tab"] {{ height: 40px; padding: 0 16px; color: {MUTED}; font-weight: 600; }}
.stTabs [aria-selected="true"] {{ color: {BRASS} !important; }}
.pill {{ display:inline-block; padding: 2px 10px; border-radius: 999px; font-size: .78rem; font-weight: 700;
        border: 1px solid {LINE}; color: {TEXT}; background: {PANEL2}; margin-right: 6px; }}
.pill.gold {{ color: #1a1405; background: {BRASS}; border-color: {BRASS}; }}
.pill.mint {{ color: #06281a; background: {MINT}; border-color: {MINT}; }}
.pill.coral {{ color: #2b0707; background: {CORAL}; border-color: {CORAL}; }}
.flow {{ display:flex; gap: 0; align-items: stretch; margin: 6px 0 4px 0; flex-wrap: wrap; }}
.flow .st {{ flex: 1 1 150px; background: {PANEL}; border: 1px solid {LINE}; padding: 12px 14px; position: relative; }}
.flow .st:first-child {{ border-radius: 12px 0 0 12px; }} .flow .st:last-child {{ border-radius: 0 12px 12px 0; }}
.flow .st b {{ display:block; color: {BRASS}; font-size: 1.25rem; }}
.flow .st span {{ color: {MUTED}; font-size: .8rem; }}
.flow .st em {{ display:block; font-style: normal; color: {TEXT}; font-weight: 700; font-size: .9rem; margin-bottom: 2px; }}
.note {{ color: {MUTED}; font-size: .8rem; }}
div[data-testid="stMetric"] {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 12px; padding: 10px 14px; }}
:focus-visible {{ outline: 2px solid {BRASS} !important; outline-offset: 2px; }}
</style>
"""


def inject_css():
    st.markdown(CSS, unsafe_allow_html=True)


def register_template():
    t = go.layout.Template()
    t.layout = go.Layout(
        paper_bgcolor=PANEL, plot_bgcolor=PANEL,
        font=dict(family="Manrope, sans-serif", color=TEXT, size=12),
        colorway=SERIES, hovermode="x unified",
        hoverlabel=dict(bgcolor=PANEL2, bordercolor=BRASS, font=dict(color=TEXT, family="Manrope")),
        xaxis=dict(gridcolor="rgba(201,212,227,0.06)", zeroline=False, linecolor=LINE, tickcolor=LINE,
                   tickfont=dict(color=MUTED)),
        yaxis=dict(gridcolor="rgba(201,212,227,0.06)", zeroline=False, linecolor=LINE, tickfont=dict(color=MUTED)),
        legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0, font=dict(color=MUTED), bgcolor="rgba(0,0,0,0)"),
        margin=dict(l=16, r=16, t=40, b=16),
        title=dict(font=dict(family="Manrope", size=14, color=TEXT), x=0.01, xanchor="left"),
    )
    pio.templates["vault"] = t
    pio.templates.default = "vault"


# ------------------------------------------------------------------------- formatters
def money(x, dp=2) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "–"
    a = abs(x); s = "-" if x < 0 else ""
    if a >= 1e9:
        return f"{s}${a/1e9:.{dp}f}bn"
    if a >= 1e6:
        return f"{s}${a/1e6:.{dp-1 if dp>1 else dp}f}m"
    if a >= 1e3:
        return f"{s}${a/1e3:.0f}k"
    return f"{s}${a:.0f}"


def pct(x, dp=1, sign=False) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "–"
    return f"{x*100:+.{dp}f}%" if sign else f"{x*100:.{dp}f}%"


def mult(x, dp=2) -> str:
    return "–" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.{dp}f}x"


def num(x, dp=2) -> str:
    return "–" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.{dp}f}"


# ---------------------------------------------------------------------------- layout
def title(t: str, sub: str = ""):
    st.markdown(f'<div class="page-title">{html.escape(t)}</div>'
                + (f'<div class="page-sub">{sub}</div>' if sub else ""), unsafe_allow_html=True)


def section(t: str, sub: str = ""):
    st.markdown(f'<div class="sec">{html.escape(t)}</div>' + (f'<div class="sec-sub">{sub}</div>' if sub else ""),
                unsafe_allow_html=True)


def strip(items: list[dict]):
    """items: dict(label, value, delta=None, good=None, hero=False, help=None)"""
    cells = []
    for it in items:
        cls = "kpi hero" if it.get("hero") else "kpi"
        d = it.get("delta")
        dcls = "" if it.get("good") is None else ("up" if it["good"] else "dn")
        tip = f' title="{html.escape(it["help"])}"' if it.get("help") else ""
        cells.append(f'<div class="{cls}"{tip}><div class="l">{html.escape(it["label"])}</div>'
                     f'<div class="v">{it["value"]}</div>'
                     + (f'<div class="d {dcls}">{d}</div>' if d else '<div class="d">&nbsp;</div>') + "</div>")
    st.markdown(f'<div class="strip" style="--n:{len(items)}">{"".join(cells)}</div>', unsafe_allow_html=True)


def flow(stages: list[tuple[str, str, str]]):
    """Pipeline diagram: (stage name, big number, caption)."""
    h = "".join(f'<div class="st"><em>{html.escape(a)}</em><b>{b}</b><span>{html.escape(c)}</span></div>'
                for a, b, c in stages)
    st.markdown(f'<div class="flow">{h}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------------------- ticker
def ticker(items: list[dict], asof: str, speed: int = 70):
    """NSE-style scrolling tape. items: dict(sym, val, chg (fraction), kind)"""
    payload = json.dumps(items)
    page = f"""
<!doctype html><html><head><meta charset="utf-8">
<link href="{FONTS}" rel="stylesheet">
<style>
  :root {{ --ink:{INK}; --brass:{BRASS}; --mint:{MINT}; --coral:{CORAL}; --muted:{MUTED}; --text:{TEXT}; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: transparent; font-family: Manrope, sans-serif; font-feature-settings: "tnum" 1; overflow: hidden; }}
  .bar {{ display: flex; align-items: stretch; height: 44px; border: 1px solid rgba(201,212,227,.12);
          border-radius: 10px; background: #0A1422; overflow: hidden; }}
  .badge {{ flex: 0 0 auto; display: flex; align-items: center; gap: 8px; padding: 0 14px; background: var(--brass);
            color: #17120a; font-weight: 800; font-size: 12px; letter-spacing: .02em; }}
  .dot {{ width: 8px; height: 8px; border-radius: 50%; background: #17120a; animation: pulse 1.6s infinite; }}
  @keyframes pulse {{ 0%,100% {{ opacity: 1 }} 50% {{ opacity: .25 }} }}
  .viewport {{ position: relative; flex: 1 1 auto; overflow: hidden;
               mask-image: linear-gradient(90deg, transparent, #000 40px, #000 calc(100% - 40px), transparent); }}
  .track {{ position: absolute; top: 0; left: 0; height: 100%; display: flex; align-items: center; white-space: nowrap;
            will-change: transform; }}
  .item {{ display: inline-flex; align-items: baseline; gap: 8px; padding: 0 22px; border-right: 1px solid rgba(201,212,227,.08);
           font-size: 13px; cursor: default; }}
  .sym {{ color: var(--text); font-weight: 700; }}
  .kind {{ color: var(--muted); font-size: 10.5px; font-weight: 600; }}
  .val {{ color: var(--text); font-weight: 600; }}
  .chg {{ font-weight: 700; }}
  .up {{ color: var(--mint); }} .dn {{ color: var(--coral); }} .flat {{ color: var(--muted); }}
  .item.flash .val {{ animation: flash .9s ease; }}
  @keyframes flash {{ 0% {{ color: var(--brass) }} 100% {{ color: var(--text) }} }}
  .clock {{ flex: 0 0 auto; display: flex; flex-direction: column; justify-content: center; padding: 0 14px;
            border-left: 1px solid rgba(201,212,227,.12); color: var(--muted); font-size: 11px; line-height: 1.25; text-align: right; }}
  .clock b {{ color: var(--text); font-size: 13px; }}
  @media (prefers-reduced-motion: reduce) {{ .track {{ animation: none !important; }} }}
</style></head><body>
<div class="bar">
  <div class="badge"><span class="dot"></span>PIP LIVE TAPE</div>
  <div class="viewport" id="vp"><div class="track" id="tr"></div></div>
  <div class="clock"><b id="clk">--:--:--</b><span>IST, data as of {html.escape(asof)}</span></div>
</div>
<script>
const items = {payload};
const tr = document.getElementById('tr');
function fmt(it) {{
  const c = it.chg; const cls = c == null ? 'flat' : (c > 0 ? 'up' : (c < 0 ? 'dn' : 'flat'));
  const arrow = c == null ? '' : (c > 0 ? '▲' : (c < 0 ? '▼' : '■'));
  const chg = c == null ? '' : `${{arrow}} ${{(c*100).toFixed(2)}}%`;
  return `<span class="item"><span class="kind">${{it.kind}}</span><span class="sym">${{it.sym}}</span>`+
         `<span class="val">${{it.val}}</span><span class="chg ${{cls}}">${{chg}}</span></span>`;
}}
const html = items.map(fmt).join('');
tr.innerHTML = html + html;                    // duplicated for a seamless loop
let x = 0, last = performance.now(), paused = false, speed = {speed};
tr.addEventListener('mouseenter', () => paused = true);
tr.addEventListener('mouseleave', () => paused = false);
const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
function step(t) {{
  const dt = (t - last) / 1000; last = t;
  if (!paused && !reduce) {{
    x -= speed * dt;
    const half = tr.scrollWidth / 2;
    if (-x >= half) x += half;
    tr.style.transform = `translateX(${{x}}px)`;
  }}
  requestAnimationFrame(step);
}}
requestAnimationFrame(step);
// flash a random quote every 2.5s, like a live board
setInterval(() => {{
  const els = tr.querySelectorAll('.item'); if (!els.length) return;
  const e = els[Math.floor(Math.random() * els.length)];
  e.classList.remove('flash'); void e.offsetWidth; e.classList.add('flash');
}}, 2500);
function tick() {{
  const d = new Date().toLocaleTimeString('en-IN', {{ timeZone: 'Asia/Kolkata', hour12: false }});
  document.getElementById('clk').textContent = d;
}}
tick(); setInterval(tick, 1000);
</script></body></html>"""
    st.iframe(page, height=48)


def build_ticker_items(D: dict, R: dict) -> list[dict]:
    items = []
    asof = R["asof"]
    bm = D["bm"]
    w = bm.pivot(index="date", columns="benchmark", values="level").sort_index()
    w = w[w.index <= asof + pd.Timedelta(days=1)]
    for b in w.columns:
        s = w[b].dropna()
        items.append(dict(kind="INDEX", sym=b.replace(" TR", ""), val=f"{s.iloc[-1]:,.2f}", chg=s.iloc[-1] / s.iloc[-2] - 1))
    fx = D["fx"]; fx = fx[fx.month_end <= asof + pd.Timedelta(days=1)]
    for c in ["EUR", "GBP", "INR", "JPY"]:
        s = fx[fx.currency == c].sort_values("month_end").usd_per_ccy
        if c in ("INR", "JPY"):
            items.append(dict(kind="FX", sym=f"USD/{c}", val=f"{1/s.iloc[-1]:,.2f}", chg=s.iloc[-2] / s.iloc[-1] - 1))
        else:
            items.append(dict(kind="FX", sym=f"{c}/USD", val=f"{s.iloc[-1]:.4f}", chg=s.iloc[-1] / s.iloc[-2] - 1))
    p = R["pool"]
    md = R["md"].dropna(subset=["ret"])
    items.append(dict(kind="PORTFOLIO", sym="NAV", val=money(p["nav"]), chg=md.ret.iloc[-1] if len(md) else None))
    items.append(dict(kind="PORTFOLIO", sym="Net IRR", val=pct(p["irr"]), chg=None))
    items.append(dict(kind="PORTFOLIO", sym="TVPI", val=mult(p["TVPI"]), chg=None))
    items.append(dict(kind="PORTFOLIO", sym="KS-PME", val=mult(p.get("ks_pme")), chg=None))
    # investment movers: quarterly Modified Dietz at fund level
    nav = R["nav"]
    qs = sorted(nav.quarter_end.unique())
    if len(qs) >= 2:
        t1, t0 = qs[-1], qs[-2]
        a = nav[nav.quarter_end == t1].set_index("investment_id").nav_usd
        b = nav[nav.quarter_end == t0].set_index("investment_id").nav_usd
        cf = R["cf"]; f = cf[(cf.value_date > t0) & (cf.value_date <= t1)].groupby("investment_id").amount_usd.sum()
        df = pd.DataFrame({"a": a, "b": b}).dropna()
        df = df[df.b > 5e6]
        df["flow_in"] = -f.reindex(df.index).fillna(0)
        df["r"] = (df.a - df.b - df.flow_in) / (df.b + 0.5 * df.flow_in)
        df = df.join(R["dim"][["investment_name"]])
        mv = pd.concat([df.nlargest(6, "r"), df.nsmallest(4, "r")])
        for r in mv.itertuples():
            nm = r.investment_name.replace(", L.P.", "")
            items.append(dict(kind="FUND", sym=nm[:30], val=money(r.a), chg=float(r.r)))
    return items


def plot(fig, h: int = 380, key=None):
    fig.update_layout(height=h)
    st.plotly_chart(fig, width="stretch", config={"displaylogo": False, "displayModeBar": "hover"}, key=key)
