"""Known-answer tests for the analytics library."""
import numpy as np
import pandas as pd
import pytest

from analytics import attribution as at, pe_metrics as pm, returns_risk as rr


def test_xirr_simple():
    d = pd.to_datetime(["2020-01-01", "2020-12-31"])
    assert pm.xirr(d, [-100, 110]) == pytest.approx(0.10, abs=2e-4)


def test_xirr_no_sign_change_is_nan():
    assert np.isnan(pm.xirr(pd.to_datetime(["2020-01-01", "2021-01-01"]), [-100, -5]))


def test_multiples():
    m = pm.multiples(100, 80, 50)
    assert m["TVPI"] == pytest.approx(1.3) and m["DPI"] == pytest.approx(0.8) and m["RVPI"] == pytest.approx(0.5)


def test_pme_equals_one_when_fund_replicates_index():
    idx_d = pd.to_datetime(["2020-01-31", "2021-01-31", "2022-01-31"])
    idx_l = np.array([100.0, 120.0, 150.0])
    d = pd.to_datetime(["2020-01-31", "2022-01-31"])
    cf = [-100.0, 150.0]                                   # earns exactly the index
    assert pm.ks_pme(d, cf, 0.0, "2022-01-31", idx_d, idx_l) == pytest.approx(1.0)
    assert pm.direct_alpha(d, cf, 0.0, "2022-01-31", idx_d, idx_l) == pytest.approx(0.0, abs=1e-6)


def test_mirr_equals_irr_when_rates_equal_irr():
    d = pd.to_datetime(["2020-01-01", "2021-01-01", "2022-01-01"])
    cf = [-100.0, 0.0, 121.0]
    irr = pm.xirr(d, cf)
    assert pm.mirr(d, cf, irr, irr) == pytest.approx(irr, abs=1e-6)


def test_modified_dietz_no_flows():
    nav = pd.DataFrame({"quarter_end": pd.to_datetime(["2020-03-31", "2020-06-30"]), "nav_usd": [100.0, 105.0]})
    cf = pd.DataFrame({"quarter_end": pd.to_datetime([]), "value_date": pd.to_datetime([]), "amount_usd": []})
    r = rr.modified_dietz(cf, nav)
    assert r.ret.iloc[-1] == pytest.approx(0.05)


def test_geltner_identity_without_autocorrelation():
    rng = np.random.default_rng(0)
    s = pd.Series(rng.normal(0.02, 0.05, 400))
    u, rho = rr.geltner_unsmooth(s)
    assert abs(rho) < 0.12 and u.std() == pytest.approx(s.std(), rel=0.2)


def test_brinson_effects_sum_to_active_return():
    q = pd.Timestamp("2020-03-31")
    seg = pd.DataFrame({"quarter_end": [q, q], "segment": ["A", "B"], "bmv": [60.0, 40.0], "ret": [0.10, -0.02]})
    bm = pd.DataFrame({"A": [0.05], "B": [0.01]}, index=[q])
    summ, per = at.brinson_fachler(seg, {"A": 0.5, "B": 0.5}, bm)
    assert summ.total.sum() == pytest.approx(summ.attrs["active"], abs=1e-12)
    assert summ.attrs["R_p"] == pytest.approx(0.6 * 0.10 + 0.4 * -0.02)
