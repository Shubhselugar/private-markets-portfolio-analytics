"""Orchestrates Extract -> Transform -> Load into a DuckDB warehouse (star schema).

    python -m etl.run_pipeline                    # read raw Excel files directly (parallel)
    python -m etl.run_pipeline --ledger-source vba  # use the VBA-consolidated staging workbook
"""
from __future__ import annotations

import argparse
import time
from datetime import datetime

import duckdb
import pandas as pd

from . import config as C
from . import extract as E
from . import transform as T


class Timer:
    def __init__(self):
        self.rows = []

    def step(self, name, fn, *a, **k):
        t = time.perf_counter()
        out = fn(*a, **k)
        dt = time.perf_counter() - t
        self.rows.append(dict(step=name, seconds=round(dt, 2)))
        print(f"  [{dt:6.2f}s] {name}")
        return out


def run(ledger_source: str = "raw", workers: int = 8):
    t0 = time.perf_counter()
    tm, dq = Timer(), T.DQ()
    print("EXTRACT")
    master, aliases, entities = tm.step("master data", E.extract_master)
    fx_raw, bm_raw, policy = tm.step("reference data", E.extract_reference)
    if ledger_source == "vba":
        led_raw, led_log, n_led = tm.step("ledgers (VBA staging)", E.extract_ledgers_from_vba)
    else:
        led_raw, led_log, n_led = tm.step("ledgers (parallel)", E.extract_ledgers, workers)
    cu_raw, gp_raw, n_cu, n_gp = tm.step("valuations (parallel)", E.extract_valuations, workers)
    print(f"  files: ledgers={n_led} custodian={n_cu} gp={n_gp} | ledger rows={len(led_raw):,}")

    print("TRANSFORM")
    dim, ent, al = tm.step("master cleanse", T.clean_master, master, aliases, entities, dq)
    res = T.Resolver(dim, al)
    fx = tm.step("fx", T.clean_fx, fx_raw)
    bm = tm.step("benchmarks", T.clean_benchmarks, bm_raw, dq)
    cf = tm.step("ledger cleanse + resolution", T.transform_ledgers, led_raw, dim, res, fx, dq)
    cu = tm.step("custodian valuations", T.transform_custodian, cu_raw, ent, res, dq)
    gp = tm.step("gp capital accounts", T.transform_gp, gp_raw, ent, res, dq)
    nav = tm.step("nav panel", T.build_nav_panel, cf, cu, gp, dim, fx, C.ASOF, dq)
    recon = tm.step("ledger vs statement recon", T.reconcile_ledger_vs_gp, cf, gp, dq)

    # derived attributes on the investment dimension
    life = nav.groupby("investment_id").agg(first_q=("quarter_end", "min"), last_q=("quarter_end", "max"))
    dim = dim.merge(life, on="investment_id", how="left")
    latest = nav.sort_values("quarter_end").groupby("investment_id").tail(1).set_index("investment_id")
    dim["status"] = ["Active" if (lq == pd.Timestamp(C.ASOF) and latest.loc[i, "nav_local"] > 0) else "Liquidated"
                     for i, lq in zip(dim.investment_id, dim.last_q)]
    policy = policy.rename(columns={"Strategy": "strategy", "Policy Weight": "policy_weight", "Benchmark": "benchmark"})
    strat_bm = policy[["strategy", "benchmark"]]
    dim = dim.merge(strat_bm, on="strategy", how="left")

    print("LOAD")
    C.WAREHOUSE.mkdir(exist_ok=True)
    if C.DB_PATH.exists():
        C.DB_PATH.unlink()
    con = duckdb.connect(str(C.DB_PATH))
    names = pd.concat(res.log, ignore_index=True)
    inv_files = pd.DataFrame(
        [dict(source="Ledger", files=n_led), dict(source="Custodian valuation", files=n_cu),
         dict(source="GP capital statement", files=n_gp), dict(source="Master / reference", files=4)])
    tables = {
        "dim_investment": dim, "dim_entity": ent, "fact_cashflow": cf,
        "fact_nav": nav, "fact_capital_account": gp.drop(columns=["next_begin"]),
        "fact_benchmark": bm, "fact_fx": fx.drop(columns=["month"]), "ref_policy": policy,
        "dq_issues": pd.DataFrame(dq.issues), "dq_exceptions": pd.DataFrame(dq.exceptions),
        "name_resolution": names, "recon_breaks": recon, "etl_sheet_log": led_log,
        "etl_file_inventory": inv_files,
    }
    for name, df in tables.items():
        df = df.copy()
        for c in df.columns:
            if isinstance(df[c].dtype, pd.PeriodDtype):
                df[c] = df[c].astype(str)
            elif df[c].dtype == object:
                df[c] = df[c].map(lambda v: None if v is None else (v if isinstance(v, (str, bool, int, float)) else str(v)))
        con.register("tmp_df", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM tmp_df")
        con.unregister("tmp_df")
    total = time.perf_counter() - t0
    run_log = pd.DataFrame(tm.rows).assign(run_at=datetime.now().isoformat(timespec="seconds"),
                                           ledger_source=ledger_source)
    con.register("tmp_df", run_log); con.execute("CREATE TABLE etl_run_log AS SELECT * FROM tmp_df")
    con.execute("CREATE TABLE etl_meta AS SELECT ? AS asof, ? AS total_seconds, ? AS raw_ledger_rows",
                [C.ASOF, round(total, 2), len(led_raw)])
    # analytical views
    con.execute("""
        CREATE VIEW v_cashflow_enriched AS
        SELECT c.*, d.strategy, d.asset_class, d.region, d.fund_type, d.vintage, d.custody, d.gp,
               d.domicile, d.investment_name
        FROM fact_cashflow c JOIN dim_investment d USING (investment_id)""")
    # portable copy of every table for the app (pandas only - no native DB driver required)
    tdir = C.WAREHOUSE / "tables"; tdir.mkdir(exist_ok=True)
    for (name,) in con.execute("SELECT table_name FROM information_schema.tables WHERE table_type='BASE TABLE'").fetchall():
        con.execute(f"SELECT * FROM {name}").df().to_csv(tdir / f"{name}.csv.gz", index=False)
    con.close()
    print(f"DONE in {total:.1f}s -> {C.DB_PATH}")
    print(pd.DataFrame(dq.issues).to_string(index=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger-source", choices=["raw", "vba"], default="raw")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    run(a.ledger_source, a.workers)
