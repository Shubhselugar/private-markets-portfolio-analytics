"""Stage 2 - Transform. Cleansing, standardisation, entity resolution, business rules."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from rapidfuzz import fuzz, process

from . import config as C


# =============================================================================== DQ log
@dataclass
class DQ:
    issues: list = field(default_factory=list)       # rule-level summary
    exceptions: list = field(default_factory=list)   # row-level samples

    def add(self, stage, rule, severity, n, action, sample: pd.DataFrame | None = None):
        self.issues.append(dict(stage=stage, rule=rule, severity=severity, rows_affected=int(n), action=action))
        if sample is not None and len(sample):
            s = sample.head(200).copy()
            s = s.astype(str)
            for rec in s.to_dict("records"):
                self.exceptions.append(dict(stage=stage, rule=rule, record=str(rec)[:600]))


# ======================================================================== small parsers
def parse_amount(s: pd.Series) -> pd.Series:
    def one(v):
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return np.nan
        if isinstance(v, (int, float, np.number)):
            return float(v)
        t = str(v).strip()
        neg = t.startswith("(") and t.endswith(")")
        t = re.sub(r"[(),\sA-Za-z$]", "", t)
        try:
            x = float(t)
        except ValueError:
            return np.nan
        return -x if neg else x
    return s.map(one)


def parse_dates(s: pd.Series) -> pd.Series:
    out = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
    is_dt = s.map(lambda v: hasattr(v, "year"))
    out[is_dt] = pd.to_datetime(s[is_dt])
    txt = s[~is_dt].astype(str).str.strip()
    for fmt in ("%Y%m%d", "%d/%m/%Y", "%Y-%m-%d", "%b %d, %Y", "%d-%b-%Y"):
        miss = out.isna() & ~is_dt
        if not miss.any():
            break
        out[miss] = pd.to_datetime(txt[miss[~is_dt]], format=fmt, errors="coerce")
    return out


def norm_name(n: str) -> str:
    n = f" {str(n).upper()} "
    n = re.sub(r"[.,]", " ", n)
    n = re.sub(r"\bL\s*P\b", " ", n)
    for a, b in C.NAME_PHRASES.items():
        n = n.replace(a, b)
    toks = [C.NAME_TOKENS.get(t, t) for t in n.split()]
    return " ".join(toks)


# ============================================================================ master data
def clean_master(master: pd.DataFrame, aliases: pd.DataFrame, entities: pd.DataFrame, dq: DQ):
    m = master.copy()
    m.columns = [str(c).strip() for c in m.columns]
    n0 = len(m)
    test = m["Investment Name"].astype(str).str.contains("TEST - DO NOT USE", case=False)
    dq.add("master", "Test/placeholder records removed", "Low", test.sum(), "Dropped", m[test])
    m = m[~test]
    m["Investment Name"] = m["Investment Name"].astype(str).str.strip().str.replace(r"\s+", " ", regex=True)
    ent = entities.rename(columns={"Entity Code": "entity_code", "Entity Name": "entity_name", "Domicile": "domicile"})
    emap = {e.lower(): c for e, c in zip(ent.entity_name, ent.entity_code)}
    m["entity_code"] = m["Legal Entity"].astype(str).str.strip().str.lower().map(emap)
    dups = m.duplicated(["Investment Name", "entity_code"])
    dq.add("master", "Duplicate investment records (whitespace variants)", "Medium", dups.sum(), "De-duplicated", m[dups])
    m = m[~dups]
    m["strategy"] = m["Strategy"].astype(str).str.strip().str.lower().map(C.STRATEGY_MAP)
    m["region"] = m["Region"].astype(str).str.strip().str.lower().map(C.REGION_MAP)
    dq.add("master", "Region codes ('NA', 'EU', 'APAC'...) standardised", "Low",
           (m["Region"].astype(str).str.strip() != m["region"]).sum(), "Mapped to full names")
    unk = m.region.isna() | m.strategy.isna()
    dq.add("master", "Unmapped region or strategy", "High", unk.sum(), "Flagged", m[unk])
    m["vintage"] = m["Vintage"].astype(str).str.extract(r"(\d{4})")[0].astype(int)

    def commit(v):
        if isinstance(v, (int, float)):
            return float(v)
        t = str(v).strip().lower().replace(",", "")
        return float(t[:-1]) * 1e6 if t.endswith("m") else float(t)
    m["commitment"] = m["Commitment"].map(commit)
    fixed = m["Commitment"].map(lambda v: isinstance(v, str)).sum()
    dq.add("master", "Commitment stored as text / '25.0m' shorthand", "Low", fixed, "Parsed to numeric")
    m["custody"] = m["Custody"].astype(str).str.strip().str.lower().isin(C.CUSTODY_TRUE)
    m = m.sort_values(["vintage", "Investment Name", "entity_code"]).reset_index(drop=True)
    m["investment_id"] = [f"I{i:04d}" for i in range(1, len(m) + 1)]
    m["fund_key"] = m["Investment Name"].map(norm_name)
    dim = m.rename(columns={"Investment Name": "investment_name", "GP / Manager": "gp", "Asset Class": "asset_class",
                            "Fund Type": "fund_type", "Currency": "currency"})[
        ["investment_id", "investment_name", "fund_key", "entity_code", "gp", "strategy", "asset_class", "region",
         "fund_type", "vintage", "commitment", "currency", "custody"]]
    dim = dim.merge(ent[["entity_code", "entity_name", "domicile"]], on="entity_code", how="left")
    al = aliases.rename(columns={"Source Alias": "alias", "Master Investment Name": "master"})
    al["alias_key"] = al.alias.map(norm_name)
    al["fund_key"] = al.master.map(norm_name)
    dq.add("master", "Records in master after cleansing", "Info", len(dim), f"{n0} rows read")
    return dim, ent, al[["alias_key", "fund_key"]].drop_duplicates()


# ======================================================================== entity resolution
class Resolver:
    """exact key -> alias table -> prefix (truncated custodian names) -> fuzzy (rapidfuzz)."""

    def __init__(self, dim: pd.DataFrame, aliases: pd.DataFrame):
        self.by_ent = {e: dict(zip(g.fund_key, g.investment_id)) for e, g in dim.groupby("entity_code")}
        self.alias = dict(zip(aliases.alias_key, aliases.fund_key))
        self.log = []

    def resolve(self, ent: str, raw: str):
        key = norm_name(raw)
        cands = self.by_ent.get(ent, {})
        if key in cands:
            return cands[key], "exact", 100.0
        if self.alias.get(key) in cands:
            return cands[self.alias[key]], "alias table", 100.0
        pref = [k for k in cands if k.startswith(key) and len(key) >= 20]
        if len(pref) == 1:
            return cands[pref[0]], "prefix (truncated)", 99.0
        # guard-rail: a fund series number (I, II, III...) must match exactly - "Fund II" is never "Fund III"
        last = key.split()[-1] if key else ""
        pool = [k for k in cands if k.split()[-1] == last] or list(cands)
        if pool:
            best = process.extractOne(key, pool, scorer=fuzz.ratio)
            if best and best[1] >= C.FUZZY_REVIEW:
                return cands[best[0]], "fuzzy" if best[1] >= C.FUZZY_ACCEPT else "fuzzy (review)", float(best[1])
        return None, "unmatched", 0.0

    def map_frame(self, df: pd.DataFrame, ent_col: str, name_col: str, source: str) -> pd.DataFrame:
        u = df[[ent_col, name_col]].drop_duplicates()
        res = [self.resolve(e, n) for e, n in zip(u[ent_col], u[name_col])]
        u = u.assign(investment_id=[r[0] for r in res], match_method=[r[1] for r in res],
                     match_score=[r[2] for r in res])
        self.log.append(u.rename(columns={ent_col: "entity_code", name_col: "source_name"}).assign(source=source))
        return df.merge(u, on=[ent_col, name_col], how="left")


# ===================================================================================== FX
def clean_fx(fx: pd.DataFrame) -> pd.DataFrame:
    f = fx.rename(columns={"Month End": "month_end"})
    f["month_end"] = pd.to_datetime(f.month_end)
    long = f.melt("month_end", var_name="currency", value_name="usd_per_ccy")
    usd = f[["month_end"]].assign(currency="USD", usd_per_ccy=1.0)
    long = pd.concat([long, usd], ignore_index=True)
    long["month"] = long.month_end.dt.to_period("M")
    return long


def clean_benchmarks(bm: pd.DataFrame, dq: DQ) -> pd.DataFrame:
    b = bm.rename(columns={"Date": "date"})
    b["date"] = pd.to_datetime(b.date, format="%d/%m/%Y")
    cols = [c for c in b.columns if c != "date"]
    na = 0
    for c in cols:
        b[c] = pd.to_numeric(b[c], errors="coerce")
        na += b[c].isna().sum()
        b[c] = np.exp(np.log(b[c]).interpolate(limit_direction="both"))   # log-linear interpolation
    dq.add("reference", "Benchmark '#N/A' levels", "Medium", na, "Log-linear interpolation")
    return b.melt("date", var_name="benchmark", value_name="level")


# ================================================================================ ledgers
def transform_ledgers(raw: pd.DataFrame, dim: pd.DataFrame, res: Resolver, fx: pd.DataFrame, dq: DQ):
    df = raw.copy()
    n_in = len(df)
    df["investment_name"] = df.investment_name.astype("string").str.strip()
    vd = df.value_date.astype("string").str.strip().str.lower()
    junk = df.investment_name.isna() | df.investment_name.str.lower().eq("total") | vd.eq("total")
    tot = df.investment_name.str.lower().eq("total") | vd.eq("total")
    dq.add("ledger", "Subtotal ('Total') rows", "Low", tot.sum(), "Dropped")
    dq.add("ledger", "Blank rows", "Low", (junk & ~tot).sum(), "Dropped")
    df = df[~junk].copy()

    df["txn_type"] = df.txn_type_raw.astype(str).str.strip().str.lower().map(C.TXN_MAP)
    unk = df.txn_type.isna()
    dq.add("ledger", "Unmapped transaction type", "High", unk.sum(), "Quarantined", df[unk])
    df = df[~unk]
    df["amount"] = parse_amount(df.amount_raw)
    pend = df.txn_type.eq("Pending") | df.amount.isna()
    dq.add("ledger", "Pending / unparseable amounts ('TBD')", "Medium", pend.sum(), "Quarantined", df[pend])
    df = df[~pend].copy()
    txt_amt = df.amount_raw.map(lambda v: isinstance(v, str)).sum()
    dq.add("ledger", "Amounts stored as text (commas, parentheses)", "Low", txt_amt, "Parsed to numeric")
    # Dr/Cr convention (Layout B stores absolute values)
    b = df.layout.eq("Layout B")
    df.loc[b, "amount"] = np.where(df.loc[b, "drcr"].astype(str).str.upper().eq("DR"),
                                   -df.loc[b, "amount"].abs(), df.loc[b, "amount"].abs())
    df["value_date"] = parse_dates(df.value_date)
    bad_d = df.value_date.isna()
    dq.add("ledger", "Unparseable dates", "High", bad_d.sum(), "Quarantined", df[bad_d])
    df = df[~bad_d]
    n_fmt = raw.value_date.map(lambda v: isinstance(v, str)).sum()
    dq.add("ledger", "Dates stored as text in 4 different formats", "Low", n_fmt, "Parsed (multi-format)")
    out_of_period = df.value_date.dt.year != df.file_year
    dq.add("ledger", "Value date outside file period", "Medium", out_of_period.sum(), "Kept (flagged)", df[out_of_period])

    # --- entity resolution
    df = res.map_frame(df, "entity_code", "investment_name", "ledger")
    um = df.investment_id.isna()
    dq.add("ledger", "Investment name could not be resolved", "High", um.sum(), "Quarantined", df[um])
    df = df[~um].copy()
    nm = df.match_method.value_counts()
    dq.add("ledger", "Names resolved via alias table", "Info", nm.get("alias table", 0), "Mapped")
    dq.add("ledger", "Names resolved via fuzzy matching", "Medium",
           nm.get("fuzzy", 0) + nm.get("fuzzy (review)", 0), "Mapped (score logged)")

    # --- reversals: pair each reversal with the booking it cancels (same inv, -amount, <=31d before)
    df["amt_r"] = df.amount.round(2)
    rev = df[df.txn_type.eq("Reversal")].copy()
    cand = df[~df.txn_type.eq("Reversal")].reset_index().rename(columns={"index": "orig_idx"})
    rev = rev.reset_index().rename(columns={"index": "rev_idx"})
    rev["key"] = -rev.amt_r
    pair = rev.merge(cand[["orig_idx", "investment_id", "amt_r", "value_date"]],
                     left_on=["investment_id", "key"], right_on=["investment_id", "amt_r"], suffixes=("", "_o"))
    lag = (pair.value_date - pair.value_date_o).dt.days
    pair = pair[(lag >= 0) & (lag <= C.REVERSAL_WINDOW_DAYS)].drop_duplicates("rev_idx").drop_duplicates("orig_idx")
    drop = set(pair.rev_idx) | set(pair.orig_idx)
    dq.add("ledger", "Erroneous bookings cancelled by reversals", "Medium", len(pair),
           "Both legs removed", df.loc[list(pair.orig_idx)[:50]])
    orphan = rev[~rev.rev_idx.isin(pair.rev_idx)]
    dq.add("ledger", "Orphan reversals (no matching original)", "High", len(orphan), "Quarantined", orphan)
    df = df.drop(index=list(drop) + list(orphan.rev_idx))

    # --- sign convention by transaction type (investor view: contributions < 0)
    exp_neg = df.txn_type.isin(C.CONTRIBUTION_TYPES)
    wrong = (exp_neg & (df.amount > 0)) | (~exp_neg & (df.amount < 0))
    dq.add("ledger", "Sign inconsistent with transaction type", "High", wrong.sum(), "Sign corrected", df[wrong])
    df["amount"] = np.where(exp_neg, -df.amount.abs(), df.amount.abs())

    # --- duplicates: same-sheet duplicates and cross-period restatements
    key = ["investment_id", "value_date", "txn_type", "amt_r"]
    dmask = df.duplicated(key, keep="first")
    same_sheet = df[dmask].merge(df[~dmask][key + ["source_file", "source_sheet"]], on=key, suffixes=("", "_k"))
    restated = (same_sheet.source_sheet != same_sheet.source_sheet_k) | (same_sheet.source_file != same_sheet.source_file_k)
    dq.add("ledger", "Exact duplicate rows within a sheet", "Medium", (~restated).sum(), "De-duplicated")
    dq.add("ledger", "Restated transactions repeated in a later period file", "Medium", restated.sum(), "De-duplicated")
    df = df[~dmask].copy()

    # --- currency completion & validation against master
    df = df.merge(dim[["investment_id", "currency"]].rename(columns={"currency": "ccy_master"}), on="investment_id")
    miss = df.currency.isna() | df.currency.astype(str).str.strip().eq("")
    dq.add("ledger", "Missing currency", "Medium", miss.sum(), "Filled from investment master")
    df["currency"] = df.currency.where(~miss, df.ccy_master)
    mism = df.currency != df.ccy_master
    dq.add("ledger", "Currency differs from master", "High", mism.sum(), "Master currency applied", df[mism])
    df["currency"] = df.ccy_master

    # --- FX to USD at month-end rate of the value date
    df["month"] = df.value_date.dt.to_period("M")
    df = df.merge(fx[["month", "currency", "usd_per_ccy"]], on=["month", "currency"], how="left")
    df["amount_usd"] = df.amount * df.usd_per_ccy
    src = pd.to_numeric(df.amount_usd_src, errors="coerce")
    has = src.notna() & (src != 0)
    brk = has & ((df.amount_usd - src).abs() / src.abs() > C.FX_RECON_TOL)
    dq.add("ledger", "Source-system USD vs recomputed USD outside 0.5%", "Medium", brk.sum(),
           "Recomputed USD used", df[brk])

    df["flow"] = np.where(df.txn_type.isin(C.CONTRIBUTION_TYPES), "Contribution", "Distribution")
    df["quarter"] = df.value_date.dt.to_period("Q")
    df["quarter_end"] = df.quarter.dt.end_time.dt.normalize()
    df = df.sort_values(["investment_id", "value_date"]).reset_index(drop=True)
    df["cashflow_id"] = np.arange(1, len(df) + 1)
    dq.add("ledger", "Ledger rows: read -> loaded", "Info", len(df), f"{n_in:,} read")
    cols = ["cashflow_id", "investment_id", "entity_code", "value_date", "quarter_end", "txn_type", "flow",
            "amount", "currency", "usd_per_ccy", "amount_usd", "layout", "source_file", "source_sheet", "source_row",
            "investment_name", "match_method", "match_score"]
    return df[cols].rename(columns={"investment_name": "source_name", "amount": "amount_local"})


# ============================================================================= valuations
def transform_custodian(cu: pd.DataFrame, ent: pd.DataFrame, res: Resolver, dq: DQ):
    c = cu.copy()
    emap = {e.lower(): k for e, k in zip(ent.entity_name, ent.entity_code)}
    c["entity_code"] = c.Entity.astype(str).str.lower().map(emap)
    c = res.map_frame(c, "entity_code", "Security Description", "custodian")
    um = c.investment_id.isna()
    dq.add("custodian", "Holdings not resolved to an investment", "High", um.sum(), "Quarantined", c[um])
    c = c[~um]
    c["price_date"] = pd.to_datetime(c["Price Date"], format="%d-%b-%Y")
    c["statement_date"] = pd.to_datetime(c.statement_date)
    c["stale"] = c.price_date < c.statement_date
    dq.add("custodian", "Stale prices (price date before statement date)", "Medium", c.stale.sum(),
           "NAV rolled forward with interim cash flows")
    return c.rename(columns={"Market Value (Local)": "nav_local"})[
        ["investment_id", "statement_date", "price_date", "stale", "nav_local", "source_file", "source_row"]]


def transform_gp(gp: pd.DataFrame, ent: pd.DataFrame, res: Resolver, dq: DQ):
    g = gp.copy()
    emap = {e.lower(): k for e, k in zip(ent.entity_name, ent.entity_code)}
    g["entity_code"] = g.partner.astype(str).str.lower().map(emap)
    g = res.map_frame(g, "entity_code", "fund_name_raw", "gp_statement")
    um = g.investment_id.isna()
    dq.add("gp_statement", "Statements not resolved to an investment", "High", um.sum(), "Quarantined", g[um])
    g = g[~um].copy()
    num = ["begin", "contributions", "distributions", "fees", "income", "gain", "end"]
    g[num] = g[num].astype(float).fillna(0.0)
    g["end_computed"] = g[["begin", "contributions", "distributions", "fees", "income", "gain"]].sum(axis=1)
    g["rf_diff"] = g.end - g.end_computed
    g = g.sort_values(["investment_id", "period_end"])
    g["next_begin"] = g.groupby("investment_id").begin.shift(-1)
    brk = g.rf_diff.abs() > C.ROLLFORWARD_TOL
    # continuity test decides which side of the break is wrong
    end_ok = brk & ((g.next_begin - g.end).abs() <= C.ROLLFORWARD_TOL)
    comp_ok = brk & ~end_ok
    g["nav_local"] = np.where(comp_ok, np.where(g.next_begin.notna() & ((g.next_begin - g.end_computed).abs() > C.ROLLFORWARD_TOL),
                                                 g.next_begin, g.end_computed), g.end)
    g["rollforward_break"] = brk
    g["nav_rule"] = np.select([end_ok, comp_ok], ["Reported ending kept (component error)",
                                                  "Ending restated from roll-forward/continuity"], "Reported")
    dq.add("gp_statement", "Capital-account roll-forward breaks", "High", brk.sum(),
           "Resolved via continuity with next period's opening balance", g[brk])
    dq.add("gp_statement", "  of which: ending balance mis-stated", "High", comp_ok.sum(), "Ending restated")
    dq.add("gp_statement", "  of which: movement line mis-stated", "Medium", end_ok.sum(), "Ending kept; line flagged")
    return g


# ============================================================================== NAV panel
def build_nav_panel(cf: pd.DataFrame, cust: pd.DataFrame, gp: pd.DataFrame, dim: pd.DataFrame,
                    fx: pd.DataFrame, asof: str, dq: DQ):
    """Quarterly NAV panel per investment with source hierarchy:
       reported (fresh) -> stale custodian price rolled forward -> roll-forward estimate."""
    asof = pd.Timestamp(asof)
    rep = pd.concat([
        cust[~cust.stale].assign(quarter_end=cust.statement_date, nav_source="Custodian")[["investment_id", "quarter_end", "nav_local", "nav_source"]],
        gp.assign(quarter_end=gp.period_end, nav_source=np.where(gp.rollforward_break, "GP statement (restated)", "GP statement"))[["investment_id", "quarter_end", "nav_local", "nav_source"]],
    ])
    rep = rep.drop_duplicates(["investment_id", "quarter_end"])
    q_flows = (cf.assign(call=np.where(cf.txn_type.eq("Capital Call"), -cf.amount_local, 0.0),
                         dist=np.where(cf.flow.eq("Distribution"), cf.amount_local, 0.0))
               .groupby(["investment_id", "quarter_end"])[["call", "dist"]].sum().reset_index())
    first = cf.groupby("investment_id").quarter_end.min()
    last_cf = cf.groupby("investment_id").quarter_end.max()
    last_rep = rep.groupby("investment_id").quarter_end.max()
    panels = []
    for inv, q0 in first.items():
        q_last_nonzero = rep[(rep.investment_id == inv) & (rep.nav_local > 0)].quarter_end.max()
        end = asof
        zero_rep = rep[(rep.investment_id == inv) & (rep.nav_local <= 0)].quarter_end
        if len(zero_rep):
            end = zero_rep.min()
        elif pd.notna(q_last_nonzero) and last_cf[inv] > q_last_nonzero and last_cf[inv] < asof - pd.Timedelta(days=100):
            end = last_cf[inv]
        qs = pd.period_range(q0, end, freq="Q").end_time.normalize()
        panels.append(pd.DataFrame({"investment_id": inv, "quarter_end": qs}))
    p = pd.concat(panels, ignore_index=True)
    p = p.merge(rep, on=["investment_id", "quarter_end"], how="left").merge(q_flows, on=["investment_id", "quarter_end"], how="left")
    p[["call", "dist"]] = p[["call", "dist"]].fillna(0.0)
    navs, srcs = [], []
    for inv, g in p.groupby("investment_id", sort=False):
        last = 0.0
        for nav, src, call, dist in zip(g.nav_local, g.nav_source, g.call, g.dist):
            if pd.isna(nav):
                last = max(last + call - dist, 0.0)
                navs.append(last); srcs.append("Roll-forward estimate")
            else:
                last = nav; navs.append(nav); srcs.append(src)
    p["nav_local"], p["nav_source"] = navs, srcs
    p = p.merge(dim[["investment_id", "currency"]], on="investment_id")
    p["month"] = p.quarter_end.dt.to_period("M")
    p = p.merge(fx[["month", "currency", "usd_per_ccy"]], on=["month", "currency"], how="left")
    p["nav_usd"] = p.nav_local * p.usd_per_ccy
    est = p.nav_source.eq("Roll-forward estimate") & (p.nav_local > 0)
    dq.add("nav", "Quarters without a fresh valuation", "Medium", est.sum(),
           "NAV = last reported NAV + calls - distributions (lag-adjusted)")
    latest = p[p.quarter_end.eq(asof)]
    dq.add("nav", f"Investments whose {asof.date()} NAV is lag-adjusted", "Medium",
           latest.nav_source.eq("Roll-forward estimate").sum(), "Flagged on dashboard")
    return p.drop(columns=["month"])


def reconcile_ledger_vs_gp(cf: pd.DataFrame, gp: pd.DataFrame, dq: DQ) -> pd.DataFrame:
    led = (cf[cf.flow.eq("Contribution")].groupby(["investment_id", "quarter_end"]).amount_local.sum()
           .mul(-1).rename("ledger_contrib").reset_index())
    s = gp[["investment_id", "period_end", "contributions", "source_file", "gp_sheet"]].rename(
        columns={"period_end": "quarter_end", "contributions": "statement_contrib"})
    r = s.merge(led, on=["investment_id", "quarter_end"], how="left").fillna({"ledger_contrib": 0.0})
    r["difference"] = r.statement_contrib - r.ledger_contrib
    br = r[r.difference.abs() > 1.0].copy()
    br["break_type"] = np.where(br.statement_contrib.eq(0), "Timing (not yet on statement)", "Amount mismatch")
    dq.add("reconciliation", "Ledger vs GP statement contribution breaks", "High", len(br), "Logged to recon_breaks")
    return br
