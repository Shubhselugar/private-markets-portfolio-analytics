"""
Synthetic private-markets data generator.

Simulates ~440 private-market investments (1992 -> 2026Q2) with a Takahashi-Alexander
style cash-flow engine driven by simulated public-market indices, appraisal-smoothed NAVs,
fees, recallable distributions and income. It then writes the data out the way it would
arrive in real life: hundreds of inconsistent Excel workbooks from different source
systems (ledgers, custodian valuations, GP capital-account statements, a master file),
with deliberately injected data-quality problems for the ETL to fix.

All names, numbers and entities are fictional.

Ground truth is saved to data/_truth so the ETL can be reconciled end-to-end.
"""
from __future__ import annotations

import math
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "raw"
TRUTH = ROOT / "data" / "_truth"
SEED = 42
ASOF = pd.Timestamp("2026-06-30")
rng = np.random.default_rng(SEED)

# --------------------------------------------------------------------------------------
# 1. Market environment: monthly benchmark indices and FX
# --------------------------------------------------------------------------------------
MONTHS = pd.period_range("1992-01", "2026-06", freq="M")
QUARTERS = pd.period_range("1992Q1", "2026Q2", freq="Q")

INDEX_SPEC = {
    "Global Equity TR": dict(mu=0.0082, sd=0.042, start=100.0),
    "Leveraged Loan TR": dict(mu=0.0052, sd=0.011, start=100.0),
    "Real Assets TR": dict(mu=0.0058, sd=0.024, start=100.0),
}
SHOCKS = {  # month -> {index: extra log-return}
    **{p: {"Global Equity TR": -0.014} for p in pd.period_range("2000-09", "2002-09", freq="M")},
    **{p: {"Global Equity TR": -0.05, "Leveraged Loan TR": -0.025, "Real Assets TR": -0.025}
       for p in pd.period_range("2008-09", "2009-02", freq="M")},
    **{p: {"Real Assets TR": -0.02} for p in pd.period_range("2009-03", "2009-09", freq="M")},
    pd.Period("2020-02", "M"): {"Global Equity TR": -0.09, "Leveraged Loan TR": -0.03},
    pd.Period("2020-03", "M"): {"Global Equity TR": -0.13, "Leveraged Loan TR": -0.11, "Real Assets TR": -0.07},
    pd.Period("2020-04", "M"): {"Global Equity TR": 0.10, "Leveraged Loan TR": 0.05},
    **{p: {"Global Equity TR": -0.015, "Real Assets TR": -0.008} for p in pd.period_range("2022-01", "2022-09", freq="M")},
}


def simulate_indices() -> pd.DataFrame:
    out = {}
    z = rng.standard_normal((len(MONTHS), 3))
    corr = np.array([[1, .55, .6], [.55, 1, .45], [.6, .45, 1]])
    z = z @ np.linalg.cholesky(corr).T
    for j, (name, sp) in enumerate(INDEX_SPEC.items()):
        lr = sp["mu"] - 0.5 * sp["sd"] ** 2 + sp["sd"] * z[:, j]
        lr += np.array([SHOCKS.get(m, {}).get(name, 0.0) for m in MONTHS])
        out[name] = sp["start"] * np.exp(np.cumsum(lr))
    df = pd.DataFrame(out, index=MONTHS)
    return df


def simulate_fx() -> pd.DataFrame:
    spec = {"EUR": (1.10, 0.0, 0.025), "GBP": (1.62, -0.0008, 0.022),
            "INR": (0.040, -0.0035, 0.018), "JPY": (0.0080, 0.0, 0.028)}
    out = {}
    for c, (s0, drift, sd) in spec.items():
        # Ornstein-Uhlenbeck in log space around a drifting anchor (keeps crosses realistic)
        x = np.empty(len(MONTHS)); x[0] = np.log(s0)
        for t in range(1, len(MONTHS)):
            anchor = np.log(s0) + drift * t
            x[t] = x[t - 1] + 0.03 * (anchor - x[t - 1]) + drift + sd * 0.8 * rng.standard_normal()
        out[c] = np.exp(x)
    df = pd.DataFrame(out, index=MONTHS)  # USD per 1 unit of currency
    df["USD"] = 1.0
    return df


# --------------------------------------------------------------------------------------
# 2. Universe: GPs, funds, investments
# --------------------------------------------------------------------------------------
STRAT = {
    "Buyout":          dict(ac="Private Equity", idx="Global Equity TR", beta=1.10, alpha=0.0105, idio=0.045, life=12, ip=5, rc=[.25, .33, .40, .50, .60], bow=2.6, inc=0.000, series="Buyout Fund"),
    "Venture Capital": dict(ac="Private Equity", idx="Global Equity TR", beta=1.35, alpha=0.0085, idio=0.075, life=13, ip=5, rc=[.20, .30, .35, .45, .50], bow=3.4, inc=0.000, series="Ventures"),
    "Growth Equity":   dict(ac="Private Equity", idx="Global Equity TR", beta=1.20, alpha=0.0095, idio=0.060, life=11, ip=5, rc=[.25, .35, .45, .55, .60], bow=2.8, inc=0.000, series="Growth Partners"),
    "Secondaries":     dict(ac="Private Equity", idx="Global Equity TR", beta=0.90, alpha=0.0110, idio=0.035, life=9,  ip=4, rc=[.45, .55, .60, .60], bow=1.6, inc=0.000, series="Secondary Opportunities"),
    "Private Credit":  dict(ac="Private Debt",   idx="Leveraged Loan TR", beta=0.55, alpha=0.0140, idio=0.012, life=8,  ip=4, rc=[.35, .45, .55, .60], bow=1.5, inc=0.018, series="Credit Opportunities"),
    "Distressed Debt": dict(ac="Private Debt",   idx="Leveraged Loan TR", beta=0.85, alpha=0.0120, idio=0.035, life=9,  ip=4, rc=[.30, .40, .50, .55], bow=2.0, inc=0.006, series="Special Situations"),
    "Real Estate":     dict(ac="Real Assets",    idx="Real Assets TR", beta=0.70, alpha=0.0095, idio=0.025, life=10, ip=4, rc=[.30, .40, .50, .55], bow=2.2, inc=0.010, series="Real Estate Partners"),
    "Infrastructure":  dict(ac="Real Assets",    idx="Real Assets TR", beta=0.60, alpha=0.0150, idio=0.020, life=13, ip=5, rc=[.25, .35, .45, .50, .55], bow=2.0, inc=0.012, series="Infrastructure Fund"),
}
STRAT_W = np.array([.27, .13, .10, .08, .14, .07, .11, .10])
FUND_TYPES = ["Primary", "Secondary", "Co-Investment", "Fund-of-Funds"]
GEOS = ["North America", "Europe", "Asia Pacific", "Global", "Emerging Markets"]
ENTITIES = pd.DataFrame([
    ("PPA", "Pension Plan A", "Onshore", "Layout C"),
    ("END", "University Endowment Trust", "Onshore", "Layout C"),
    ("INS", "Insurance General Account", "Onshore", "Layout B"),
    ("SOV", "Sovereign Mandate II", "Offshore", "Layout B"),
    ("CAY", "Offshore Feeder (Cayman) Ltd", "Offshore", "Layout C"),
    ("DEL", "Onshore Holdings (Delaware) LP", "Onshore", "Layout C"),
], columns=["entity_code", "entity_name", "domicile", "ledger_layout"])
ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"]
PRE = ["North", "Blue", "Granite", "Summit", "Harbor", "Cedar", "Iron", "Silver", "Red", "Oak", "Pine",
       "Sterling", "Atlas", "Meridian", "Beacon", "Crescent", "Falcon", "Horizon", "Keystone", "Light",
       "Maple", "Orion", "Pinnacle", "Quarry", "Ridge", "Sable", "Tidal", "Vantage", "Willow", "Apex"]
SUF = ["bridge", "stone", "field", "gate", "wood", "point", "haven", "crest", "view", "brook", "line", "rock"]
KIND = ["Capital", "Partners", "Equity", "Investors", "Advisors", "Asset Management"]


def build_universe() -> tuple[pd.DataFrame, pd.DataFrame]:
    gps, used = [], set()
    while len(gps) < 115:
        n = f"{rng.choice(PRE)}{rng.choice(SUF)} {rng.choice(KIND)}"
        if n.split()[0] not in used:
            used.add(n.split()[0]); gps.append(n)
    gp_df = pd.DataFrame({"gp": gps})
    gp_df["strategy"] = rng.choice(list(STRAT), size=len(gp_df), p=STRAT_W)
    gp_df["skill"] = rng.normal(0, 0.0055, len(gp_df))
    gp_df["geo"] = rng.choice(GEOS, len(gp_df), p=[.45, .25, .12, .12, .06])
    funds = []
    for _, g in gp_df.iterrows():
        n_f = int(rng.integers(1, 7))
        first = int(rng.integers(1992, 2021))
        v = first
        for k in range(n_f):
            if v > 2024:
                break
            funds.append(dict(gp=g.gp, strategy=g.strategy, geo=g.geo, skill=g.skill + rng.normal(0, .002),
                              vintage=v, fund_name=f"{g.gp.split()[0]} {STRAT[g.strategy]['series']} {ROMAN[k]}, L.P."))
            v += int(rng.integers(3, 6))
    fdf = pd.DataFrame(funds).reset_index(drop=True)
    fdf["fund_id"] = [f"F{i:04d}" for i in range(1, len(fdf) + 1)]
    inv = []
    for _, f in fdf.iterrows():
        n_ent = 2 if rng.random() < 0.16 else 1
        ents = rng.choice(ENTITIES.entity_code, n_ent, replace=False)
        ccy = {"Europe": rng.choice(["EUR", "GBP", "USD"], p=[.6, .25, .15]),
               "Asia Pacific": rng.choice(["USD", "INR", "JPY"], p=[.6, .25, .15]),
               "Emerging Markets": rng.choice(["USD", "INR"], p=[.7, .3])}.get(f.geo, "USD")
        for e in ents:
            inv.append(dict(fund_id=f.fund_id, entity_code=e, currency=ccy,
                            fund_type=rng.choice(FUND_TYPES, p=[.68, .12, .14, .06]) if f.strategy != "Secondaries" else "Secondary",
                            commitment=float(np.round(np.exp(rng.normal(math.log(40e6), 0.7)) / 1e5) * 1e5)
                            * ({"INR": 80.0, "JPY": 140.0}.get(ccy, 1.0)),
                            custody=rng.random() < 0.45))
    idf = pd.DataFrame(inv).merge(fdf, on="fund_id")
    idf["investment_id"] = [f"INV{i:05d}" for i in range(1, len(idf) + 1)]
    return fdf, idf


# --------------------------------------------------------------------------------------
# 3. Cash-flow engine
# --------------------------------------------------------------------------------------
def rand_day(q: pd.Period, lo=0.0, hi=1.0) -> pd.Timestamp:
    s, e = q.start_time.normalize(), q.end_time.normalize()
    span = (e - s).days
    return s + pd.Timedelta(days=int(rng.integers(int(span * lo), max(int(span * hi), int(span * lo) + 1))))


def simulate(idf: pd.DataFrame, qidx: pd.DataFrame):
    qret = qidx.pct_change().fillna(0.0)
    cfs, navs = [], []
    for _, r in idf.iterrows():
        sp = STRAT[r.strategy]
        C = r.commitment
        start_q = pd.Period(f"{r.vintage}Q{int(rng.integers(1, 5))}", "Q")
        ext = int(rng.integers(0, 3))
        qs = [q for q in QUARTERS if q >= start_q]
        unfunded, nav, cost, rep_prev = C, 0.0, 0.0, 0.0
        for k, q in enumerate(qs):
            age = k / 4
            yr = int(age)
            beg = nav
            # --- contributions
            if age < sp["ip"]:
                rate = sp["rc"][min(yr, len(sp["rc"]) - 1)] / 4
                call = rate * unfunded * rng.uniform(0.55, 1.45)
            else:
                call = (0.015 / 4) * unfunded if rng.random() < 0.3 else 0.0
            call = min(call, unfunded)
            fee = (0.0175 / 4) * C if age < sp["ip"] else (0.0100 / 4) * beg
            fee = max(0.0, min(fee, unfunded - call))
            unfunded -= call + fee
            # --- return (appraisal smoothed)
            true_r = sp["alpha"] + r.skill + sp["beta"] * qret.loc[q, sp["idx"]] + sp["idio"] * rng.standard_normal()
            rep_r = 0.5 * true_r + 0.5 * rep_prev
            rep_prev = rep_r
            nav = beg * (1 + rep_r) + call
            cost += call
            # --- distributions
            inc = sp["inc"] * beg
            rd_y = min((age / sp["life"]) ** sp["bow"], 1.0)
            rd_q = 1 - (1 - rd_y) ** 0.25
            lumpy = 0.0 if (r.strategy == "Venture Capital" and rng.random() < 0.45) else rng.uniform(0.5, 1.5)
            dist = min(rd_q * nav * lumpy, nav)
            liquidate = age >= sp["life"] + ext
            if liquidate:
                dist, inc = nav, 0.0
            inc = min(inc, nav - dist)
            nav = nav - dist - inc
            roc = min(dist, cost * (dist / max(nav + dist, 1e-9))) if dist > 0 else 0.0
            cost -= roc
            gain = dist - roc
            recall = 0.0
            if dist > 0 and age < sp["ip"] and rng.random() < 0.05:
                recall = 0.25 * roc
                unfunded += recall
            # --- record cash flows (investor perspective: calls/fees = outflows)
            def add(t, amt, d):
                if amt > 1.0:
                    cfs.append((r.investment_id, d, t, float(round(amt, 2))))
            if call > 0:
                if rng.random() < 0.3 and call > 2e5:
                    a = call * rng.uniform(0.3, 0.7)
                    add("Capital Call", a, rand_day(q, 0, .5)); add("Capital Call", call - a, rand_day(q, .5, 1))
                else:
                    add("Capital Call", call, rand_day(q))
            add("Management Fee", fee, q.start_time.normalize() + pd.Timedelta(days=14))
            add("Return of Capital", roc - recall, rand_day(q))
            add("Recallable Distribution", recall, rand_day(q))
            add("Realized Gain", gain, rand_day(q))
            add("Income", inc, q.end_time.normalize() - pd.Timedelta(days=10))
            navs.append((r.investment_id, q.end_time.normalize(), beg, call + fee, dist + inc, fee, inc,
                         nav - beg - call + dist + inc, nav, liquidate))
            if liquidate or q.end_time.normalize() >= ASOF:
                break
    cf = pd.DataFrame(cfs, columns=["investment_id", "date", "type", "amount"])
    cf = cf[cf.date <= ASOF].reset_index(drop=True)
    nv = pd.DataFrame(navs, columns=["investment_id", "quarter_end", "begin", "contrib", "dist", "fees",
                                     "income", "gain", "end", "liquidated"])
    return cf, nv


# --------------------------------------------------------------------------------------
# 4. Messy writers
# --------------------------------------------------------------------------------------
ABBR = [("Capital", "Cap."), ("Partners", "Ptnrs"), ("Fund", "Fd"), ("Opportunities", "Opps"),
        ("Infrastructure", "Infra"), ("Real Estate", "RE"), ("Secondary", "Sec.")]


def name_variant(name: str, style: int) -> str:
    n = name
    if style == 1:
        n = n.replace(", L.P.", " LP")
    elif style == 2:
        n = n.upper().replace(", L.P.", " L.P.")
    elif style == 3:
        for a, b in ABBR:
            n = n.replace(a, b)
        n = n.replace(", L.P.", "")
    elif style == 4:
        n = n.replace(", L.P.", "").replace(" ", "  ", 1) + " "
    return n


def typo(s: str) -> str:
    words = s.split(" ")
    cand = [i for i, w in enumerate(words) if len(w) > 5 and w.isalpha()]
    if not cand:
        return s
    i = int(rng.choice(cand)); w = words[i]; j = int(rng.integers(1, len(w) - 2))
    words[i] = w[:j] + w[j + 1] + w[j] + w[j + 2:]
    return " ".join(words)


TYPE_SYN = {
    "Layout A": {"Capital Call": ["Capital Call", "CALL"], "Management Fee": ["Mgmt Fee"],
                 "Return of Capital": ["Return of Capital"], "Recallable Distribution": ["Recallable Dist"],
                 "Realized Gain": ["Realized Gain"], "Income": ["Income"], "Reversal": ["REVERSAL"]},
    "Layout B": {"Capital Call": ["Drawdown", "Contribution"], "Management Fee": ["Fee", "Management Fee"],
                 "Return of Capital": ["Dist ROC"], "Recallable Distribution": ["Dist - Recallable"],
                 "Realized Gain": ["Dist Gain"], "Income": ["Interest/Dividend"], "Reversal": ["Reversal"]},
    "Layout C": {"Capital Call": ["Capital Call", "Contribution"], "Management Fee": ["Management Fee"],
                 "Return of Capital": ["Distribution - ROC"], "Recallable Distribution": ["Distribution - Recallable"],
                 "Realized Gain": ["Distribution - Gain"], "Income": ["Income Distribution"], "Reversal": ["Reversal"]},
}
OUTFLOW = {"Capital Call", "Management Fee"}


def fmt_date(d: pd.Timestamp, layout: str):
    if layout == "Layout A":
        return d.to_pydatetime() if rng.random() > 0.04 else d.strftime("%Y%m%d")
    if layout == "Layout B":
        return d.strftime("%d/%m/%Y")
    return d.strftime("%b %d, %Y") if rng.random() < 0.6 else d.strftime("%Y-%m-%d")


def fmt_amt(x: float, layout: str):
    if layout == "Layout A":
        return round(x, 2) if rng.random() > 0.05 else f"{x:,.2f}"
    if layout == "Layout B":
        return f"{abs(x):,.2f}" if rng.random() < 0.5 else round(abs(x), 2)
    return f"({abs(x):,.2f})" if x < 0 else f"{x:,.2f}"


def write_ledgers(cf, idf, fx_m, junk_log):
    out = RAW / "cashflows"
    out.mkdir(parents=True, exist_ok=True)
    cf = cf.merge(idf[["investment_id", "entity_code", "fund_name", "currency"]], on="investment_id")
    cf["year"] = cf.date.dt.year
    cf["q"] = cf.date.dt.quarter
    ent_layout = dict(zip(ENTITIES.entity_code, ENTITIES.ledger_layout))
    # stable per (entity, investment) name style, mimicking how each system stores names
    style = {k: int(rng.choice([0, 1, 2, 3, 4], p=[.35, .2, .15, .2, .1])) for k in cf.investment_id.unique()}
    n_files = 0
    for (ent, yr), g in cf.groupby(["entity_code", "year"]):
        layout = ent_layout[ent]
        if ent in ("PPA", "END") and yr < 2010:
            layout = "Layout A"  # pre-migration legacy system
        wb = Workbook(write_only=True)
        restate_next = []
        for qn in range(1, 5):
            ws = wb.create_sheet(f"Q{qn}")
            rows = g[g.q == qn].sort_values("date")
            if layout == "Layout A":
                ws.append(["Date", "Investment", "Transaction Type", "Amount", "Currency"])
            elif layout == "Layout B":
                ws.append([f"{ENTITIES.set_index('entity_code').entity_name[ent]} - Private Markets Ledger"])
                ws.append([f"Quarter: Q{qn} {yr}"]); ws.append([])
                ws.append(["Txn Dt", "Fund", "Type", "Amt (Local)", "CCY", "Dr/Cr"])
            else:
                ws.append([f"PM-LEDGER EXPORT | {ent} | {yr}-Q{qn} | generated by PMS v4"]); ws.append([])
                ws.append(["Value Date", "Investment Name", "Activity", "Local Amount", "Local CCY", "Base Amount (USD)"])
            total = 0.0
            emitted = []
            for t in rows.itertuples():
                emitted.append(t)
            for t in restate_next:
                emitted.append(t); junk_log["restated"] += 1
            restate_next = []
            for t in emitted:
                nm = name_variant(t.fund_name, style[t.investment_id])
                if rng.random() < 0.02:
                    nm = typo(nm); junk_log["typo"] += 1
                signed = -t.amount if t.type in OUTFLOW else t.amount
                ccy = t.currency if rng.random() > 0.01 else None
                if ccy is None:
                    junk_log["missing_ccy"] += 1
                tname = rng.choice(TYPE_SYN[layout][t.type])
                reps = 2 if rng.random() < 0.012 else 1
                if reps == 2:
                    junk_log["dup"] += 1
                for _ in range(reps):
                    _emit(ws, layout, t.date, nm, tname, signed, ccy, t.currency, fx_m, junk_log)
                total += signed
                if rng.random() < 0.004:  # erroneous booking + reversal
                    bad = signed * rng.uniform(0.5, 2.0)
                    _emit(ws, layout, t.date, nm, tname, bad, ccy, t.currency, fx_m, junk_log, nosign=True)
                    _emit(ws, layout, t.date + pd.Timedelta(days=int(rng.integers(1, 20))), nm,
                          TYPE_SYN[layout]["Reversal"][0], -bad, ccy, t.currency, fx_m, junk_log, nosign=True)
                    junk_log["reversal_pairs"] += 1
                if qn < 4 and rng.random() < 0.003:
                    restate_next.append(t)
                if rng.random() < 0.01:
                    ws.append([]); junk_log["blank"] += 1
                if rng.random() < 0.002:
                    ws.append([fmt_date(t.date, layout), nm, "Pending", "TBD", t.currency]); junk_log["pending"] += 1
            if len(rows):
                if layout == "Layout C":
                    ws.append([None, "Total", None, fmt_amt(total, layout)])
                else:
                    ws.append(["Total", None, None, round(total, 2)])
        wb.save(out / f"CF_Ledger_{yr}_{ent}.xlsx")
        n_files += 1
    return n_files


def _emit(ws, layout, d, nm, tname, signed, ccy, true_ccy, fx_m, junk_log, nosign=False):
    if layout == "Layout A":
        amt = signed
        if not nosign and rng.random() < 0.005:
            amt = -amt; junk_log["wrong_sign"] += 1
        ws.append([fmt_date(d, layout), nm, tname, fmt_amt(amt, layout), ccy])
    elif layout == "Layout B":
        ws.append([fmt_date(d, layout), nm, tname, fmt_amt(signed, layout), ccy, "Dr" if signed < 0 else "Cr"])
    else:
        usd = signed * fx_m.loc[pd.Period(d, "M"), true_ccy]
        ws.append([fmt_date(d, layout), nm, tname, fmt_amt(signed, layout), ccy, round(usd, 2)])


def write_master(idf, junk_log):
    out = RAW / "master"; out.mkdir(parents=True, exist_ok=True)
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Investments")
    ws.append(["PRIVATE MARKETS - INVESTMENT MASTER (EXPORT)"])
    ws.append([f"Extracted: {ASOF.date()}  |  Confidential - synthetic data"])
    ws.append([])
    ws.append(["Investment Name", "Legal Entity", "GP / Manager", "Strategy", "Asset Class", "Region",
               "Fund Type", "Vintage", "Commitment", "Currency", "Custody"])
    strat_alias = {"Buyout": ["Buyout", "LBO"], "Venture Capital": ["Venture Capital", "VC"],
                   "Growth Equity": ["Growth Equity", "Growth"], "Secondaries": ["Secondaries"],
                   "Private Credit": ["Private Credit", "Credit"], "Distressed Debt": ["Distressed Debt", "Distressed"],
                   "Real Estate": ["Real Estate", "RE"], "Infrastructure": ["Infrastructure", "Infra"]}
    geo_alias = {"North America": ["North America", "NA", "N. America"], "Europe": ["Europe", "EU"],
                 "Asia Pacific": ["Asia Pacific", "APAC"], "Global": ["Global"], "Emerging Markets": ["Emerging Markets", "EM"]}
    ent_name = dict(zip(ENTITIES.entity_code, ENTITIES.entity_name))
    rows = []
    for r in idf.itertuples():
        e = ent_name[r.entity_code]
        e = e.upper() if rng.random() < 0.1 else e
        v = rng.choice([r.vintage, f"VY{r.vintage}", f"{r.vintage}.0"], p=[.7, .2, .1])
        c = rng.choice([r.commitment, f"{r.commitment:,.0f}", f"{r.commitment / 1e6:.1f}m"], p=[.6, .3, .1])
        cust = rng.choice(["Y", "Yes", "Custodied"]) if r.custody else rng.choice(["N", "No", "Non-Custody"])
        rows.append([r.fund_name, e, r.gp, rng.choice(strat_alias[r.strategy]), STRAT[r.strategy]["ac"],
                     rng.choice(geo_alias[r.geo]), r.fund_type, v, c, r.currency, cust])
    for i in rng.choice(len(rows), 6, replace=False):
        rows.append(list(rows[i])); rows[-1][0] = rows[-1][0] + " "; junk_log["master_dup"] += 1
    for k in range(3):
        rows.append([f"TEST - DO NOT USE {k}", "Pension Plan A", "Test GP", "Buyout", "Private Equity",
                     "NA", "Primary", 2020, 1, "USD", "N"])
    order = rng.permutation(len(rows))
    for i in order:
        ws.append(rows[i])
    ws2 = wb.create_sheet("Name Mapping")
    ws2.append(["Source Alias", "Master Investment Name", "Maintained By"])
    for r in idf.sample(frac=0.35, random_state=SEED).itertuples():
        ws2.append([name_variant(r.fund_name, 3), r.fund_name, "Ops"])
    ws3 = wb.create_sheet("Entities")
    ws3.append(["Entity Code", "Entity Name", "Domicile"])
    for r in ENTITIES.itertuples():
        ws3.append([r.entity_code, r.entity_name, r.domicile])
    wb.save(out / "Investment_Master_Export.xlsx")


def write_valuations(nv, idf, fx_m, junk_log):
    cust_dir = RAW / "valuations" / "custodian"; gp_dir = RAW / "valuations" / "gp_statements"
    cust_dir.mkdir(parents=True, exist_ok=True); gp_dir.mkdir(parents=True, exist_ok=True)
    nv = nv.merge(idf[["investment_id", "fund_name", "gp", "entity_code", "currency", "custody"]], on="investment_id")
    nv["q"] = nv.quarter_end.dt.to_period("Q")
    ent_name = dict(zip(ENTITIES.entity_code, ENTITIES.entity_name))
    prev_nav = {}
    n = 0
    for q, g in nv.groupby("q"):
        qe = q.end_time.normalize()
        # ---------- custodian file
        wb = Workbook(write_only=True); ws = wb.create_sheet("Holdings")
        ws.append(["GLOBAL CUSTODY SERVICES"]); ws.append([f"Statement Date: {qe.strftime('%d-%b-%Y')}"])
        ws.append(["Report: Alternative Investments Holdings"]); ws.append([]); ws.append([])
        ws.append(["Account No", "Entity", "Security Description", "Market Value (Local)", "Local Ccy",
                   "FX Rate", "Market Value (USD)", "Price Date"])
        for r in g[g.custody].itertuples():
            if r.end <= 0 and r.liquidated:
                continue
            val, pdte = r.end, qe
            if rng.random() < 0.08 and r.investment_id in prev_nav:  # stale price carried forward
                val, pdte = prev_nav[r.investment_id], (q - 1).end_time.normalize(); junk_log["stale_price"] += 1
            fx = fx_m.loc[pd.Period(qe, "M"), r.currency]
            desc = r.fund_name.upper().replace(",", "")[:40]
            ws.append([f"AC-{r.entity_code}-{abs(hash(r.investment_id)) % 99999:05d}", ent_name[r.entity_code], desc,
                       round(val, 2), r.currency, round(fx, 6), round(val * fx, 2), pdte.strftime("%d-%b-%Y")])
        wb.save(cust_dir / f"Custodian_Valuation_{q.year}Q{q.quarter}.xlsx"); n += 1
        # ---------- GP capital-account statements, one sheet per GP
        wb = Workbook(write_only=True)
        nc = g[~g.custody]
        for gp, gg in nc.groupby("gp"):
            ws = wb.create_sheet(gp[:31])
            ws.append([f"{gp} - Partners' Capital Account Statements"]); ws.append([])
            for r in gg.itertuples():
                if q == QUARTERS[-1] and rng.random() < 0.06:
                    junk_log["late_statement"] += 1; continue
                if q != QUARTERS[-1] and rng.random() < 0.006:
                    junk_log["missing_statement"] += 1; continue
                end = r.end
                if rng.random() < 0.015:
                    end = end * rng.choice([1.1, 0.9, 10.0]); junk_log["rollforward_break"] += 1
                contrib = r.contrib
                if rng.random() < 0.01:
                    contrib = 0.0; junk_log["timing_break"] += 1
                ws.append([r.fund_name]); ws.append(["Partner:", ent_name[r.entity_code]])
                ws.append(["Period:", f"{q.start_time.strftime('%m/%d/%Y')} - {qe.strftime('%m/%d/%Y')}", "Currency:", r.currency])
                ws.append(["Beginning Capital Balance", round(r.begin, 2)])
                ws.append(["Capital Contributions", round(contrib, 2)])
                ws.append(["Distributions", round(-(r.dist), 2)])
                ws.append(["Management Fees", round(-r.fees, 2)])
                ws.append(["Net Investment Income", round(r.income, 2)])
                ws.append(["Net Realized/Unrealized Gain (Loss)", round(r.gain - r.income, 2)])
                ws.append(["Ending Capital Balance", round(end, 2)])
                ws.append([])
        if not wb.worksheets:
            wb.create_sheet("Empty")
        wb.save(gp_dir / f"GP_Capital_Statements_{q.year}Q{q.quarter}.xlsx"); n += 1
        for r in g.itertuples():
            prev_nav[r.investment_id] = r.end
    return n


def write_reference(idx_m, fx_m):
    out = RAW / "reference"; out.mkdir(parents=True, exist_ok=True)
    wb = Workbook(write_only=True); ws = wb.create_sheet("FX (USD per unit)")
    ws.append(["Month End", *[c for c in ["EUR", "GBP", "INR", "JPY"]]])
    for m, r in fx_m.iterrows():
        ws.append([m.end_time.strftime("%Y-%m-%d"), *[round(r[c], 6) for c in ["EUR", "GBP", "INR", "JPY"]]])
    wb.save(out / "FX_Rates_Monthly.xlsx")
    wb = Workbook(write_only=True); ws = wb.create_sheet("Index Levels")
    ws.append(["Benchmark index levels - total return, base 100 (synthetic)"])
    ws.append(["Date", *idx_m.columns])
    for m, r in idx_m.iterrows():
        vals = [round(v, 4) for v in r.values]
        if rng.random() < 0.01:
            vals[int(rng.integers(0, 3))] = "#N/A"
        ws.append([m.end_time.strftime("%d/%m/%Y"), *vals])
    wb.save(out / "Benchmark_Index_Levels.xlsx")
    wb = Workbook(write_only=True); ws = wb.create_sheet("Policy Weights")
    ws.append(["Strategy", "Policy Weight", "Benchmark"])
    pol = {"Buyout": .28, "Venture Capital": .10, "Growth Equity": .10, "Secondaries": .07, "Private Credit": .17,
           "Distressed Debt": .06, "Real Estate": .12, "Infrastructure": .10}
    for s, w in pol.items():
        ws.append([s, w, STRAT[s]["idx"]])
    wb.save(out / "Policy_Benchmark.xlsx")


def main():
    for d in (RAW, TRUTH):
        if d.exists():
            shutil.rmtree(d)
    TRUTH.mkdir(parents=True)
    idx_m = simulate_indices(); fx_m = simulate_fx()
    qidx = idx_m.groupby(idx_m.index.asfreq("Q")).last()
    fdf, idf = build_universe()
    print(f"GPs/funds/investments: {fdf.gp.nunique()}/{len(fdf)}/{len(idf)}")
    cf, nv = simulate(idf, qidx)
    print(f"cash flows: {len(cf):,}  nav rows: {len(nv):,}")
    junk = {k: 0 for k in ["typo", "dup", "missing_ccy", "reversal_pairs", "restated", "blank", "pending",
                           "wrong_sign", "master_dup", "stale_price", "late_statement", "missing_statement",
                           "rollforward_break", "timing_break"]}
    n1 = write_ledgers(cf, idf, fx_m, junk)
    write_master(idf, junk)
    n2 = write_valuations(nv, idf, fx_m, junk)
    write_reference(idx_m, fx_m)
    idf.to_parquet(TRUTH / "investments.parquet"); cf.to_parquet(TRUTH / "cashflows.parquet")
    nv.to_parquet(TRUTH / "nav.parquet")
    pd.Series(junk).to_csv(TRUTH / "injected_issues.csv")
    print(f"ledger files: {n1}, valuation files: {n2}, reference: 3, master: 1")
    print("injected issues:", junk)


if __name__ == "__main__":
    main()
