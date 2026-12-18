"""End-to-end: the warehouse must reconcile to the simulator's ground truth."""
from pathlib import Path

import duckdb
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
TRUTH = ROOT / "data" / "_truth"
OUT = {"Capital Call", "Management Fee"}


@pytest.fixture(scope="module")
def wh():
    con = duckdb.connect(str(ROOT / "warehouse" / "pip.duckdb"), read_only=True)
    dim = con.sql("SELECT * FROM dim_investment").df()
    cf = con.sql("SELECT * FROM fact_cashflow").df()
    nav = con.sql("SELECT * FROM fact_nav").df()
    tinv = pd.read_parquet(TRUTH / "investments.parquet")
    key = dim.merge(tinv[["investment_id", "fund_name", "entity_code"]].rename(
        columns={"investment_id": "tid", "fund_name": "investment_name"}), on=["investment_name", "entity_code"], how="left")
    return dict(dim=dim, cf=cf, nav=nav, key=key, tinv=tinv,
                tcf=pd.read_parquet(TRUTH / "cashflows.parquet"), tnav=pd.read_parquet(TRUTH / "nav.parquet"))


def test_every_investment_mapped(wh):
    assert len(wh["dim"]) == len(wh["tinv"]) and wh["key"].tid.notna().all()


def test_cashflow_row_count_matches_truth(wh):
    assert len(wh["cf"]) == len(wh["tcf"])


def test_cashflow_totals_match_per_investment(wh):
    t = wh["tcf"].assign(s=lambda d: d.amount.where(~d.type.isin(OUT), -d.amount)).groupby("investment_id").s.sum()
    e = wh["cf"].groupby("investment_id").amount_local.sum().rename("e").to_frame().join(wh["key"].set_index("investment_id").tid)
    e["t"] = e.tid.map(t)
    assert (e.e - e.t).abs().max() < 0.05


def test_transaction_types_match(wh):
    a = wh["cf"].txn_type.value_counts().sort_index()
    b = wh["tcf"].type.value_counts().sort_index()
    pd.testing.assert_series_equal(a, b, check_names=False)


def test_reported_navs_exact(wh):
    n = wh["nav"].merge(wh["key"][["investment_id", "tid"]], on="investment_id")
    n = n[n.nav_source.isin(["Custodian", "GP statement"])]
    t = wh["tnav"].rename(columns={"investment_id": "tid"})[["tid", "quarter_end", "end"]]
    x = n.merge(t, on=["tid", "quarter_end"])
    assert len(x) == len(n) and (x.nav_local - x.end).abs().max() < 0.05


def test_restated_navs_close(wh):
    n = wh["nav"].merge(wh["key"][["investment_id", "tid"]], on="investment_id")
    n = n[n.nav_source.eq("GP statement (restated)")]
    t = wh["tnav"].rename(columns={"investment_id": "tid"})[["tid", "quarter_end", "end"]]
    x = n.merge(t, on=["tid", "quarter_end"])
    assert ((x.nav_local - x.end).abs() <= 1.0).mean() > 0.95
