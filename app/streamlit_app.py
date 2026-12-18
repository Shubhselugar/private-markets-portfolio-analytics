"""PIP Analytics - private markets monitor.   streamlit run app/streamlit_app.py"""
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core import data as dl, ui  # noqa: E402

st.set_page_config(page_title="PIP Analytics", page_icon="◆", layout="wide", initial_sidebar_state="expanded")
ui.inject_css()
ui.register_template()

D = dl.load()
dim = D["dim"]

# ------------------------------------------------------------------- global filters
with st.sidebar:
    st.markdown("## PIP Analytics")
    st.caption("Private Investment Portfolio monitor. Synthetic data, 1992 to 2026.")
    qlist = [q for q in D["quarters"]][-60:]
    asof = st.select_slider("As-of quarter", options=qlist, value=qlist[-1],
                            format_func=lambda d: f"{pd.Timestamp(d).year} Q{pd.Timestamp(d).quarter}", key="f_asof")

    def ms(label, col, key):
        opts = sorted(dim[col].dropna().unique())
        return st.multiselect(label, opts, key=key, placeholder="All")

    with st.expander("Portfolio scope", expanded=True):
        ents = ms("Legal entity", "entity_name", "f_ent")
        dom = st.segmented_control("Domicile", ["Onshore", "Offshore"], selection_mode="multi", key="f_dom")
        cus = st.segmented_control("Holding", ["Custody", "Non-custody"], selection_mode="multi", key="f_cus")
    with st.expander("Investment attributes", expanded=True):
        ac = ms("Asset class", "asset_class", "f_ac")
        stg = ms("Strategy", "strategy", "f_stg")
        ft = ms("Fund type", "fund_type", "f_ft")
        rg = ms("Geography", "region", "f_rg")
        vmin, vmax = int(dim.vintage.min()), int(dim.vintage.max())
        vint = st.slider("Vintage", vmin, vmax, (vmin, vmax), key="f_vint")
        stat = st.segmented_control("Status", ["Active", "Liquidated"], selection_mode="multi", key="f_stat")
    with st.expander("Display", expanded=False):
        speed = st.slider("Ticker speed", 20, 160, 70, 10, key="f_speed")

    if st.button("Reset filters", width="stretch"):
        for k in list(st.session_state.keys()):
            if k.startswith("f_"):
                del st.session_state[k]
        st.rerun()

filters = dict(entities=ents, domicile=dom, custody=cus, asset_class=ac, strategy=stg, fund_type=ft,
               region=rg, vintage=vint, status=stat, asof=asof)
F = dl.apply_filters(D, filters)
if not F["ids"]:
    st.warning("No investments match these filters. Widen the selection in the sidebar.")
    st.stop()
R = dl.compute(F["ids"], F["asof"])
if R.get("empty"):
    st.warning("No cash flows on or before this as-of date for the selected investments.")
    st.stop()
st.session_state["D"], st.session_state["R"] = D, R

ui.ticker(ui.build_ticker_items(D, R), asof=pd.Timestamp(asof).strftime("%d %b %Y"), speed=speed)

V = Path(__file__).parent / "views"
pages = {
    "Portfolio": [
        st.Page(V / "overview.py", title="Command center", icon=":material/space_dashboard:", default=True),
        st.Page(V / "performance.py", title="Performance & PME", icon=":material/trending_up:"),
        st.Page(V / "risk.py", title="Risk lab", icon=":material/monitor_heart:"),
        st.Page(V / "attribution.py", title="Attribution", icon=":material/account_tree:"),
        st.Page(V / "pacing.py", title="Pacing & liquidity", icon=":material/water_drop:"),
    ],
    "Drill-down": [
        st.Page(V / "fund.py", title="Fund x-ray", icon=":material/search:"),
    ],
    "Engine room": [
        st.Page(V / "quality.py", title="Data quality & lineage", icon=":material/verified:"),
        st.Page(V / "methodology.py", title="Methodology", icon=":material/function:"),
    ],
}
st.navigation(pages).run()
