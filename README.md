# PIP Analytics: private-markets portfolio monitor

An end-to-end replica of a **Private Investment Portfolio (PIP) dashboard**. It starts with hundreds of messy Excel source
files, runs them through a VBA and Python ETL into a DuckDB warehouse, and serves a multi-page Streamlit app. The app
covers private-equity performance maths (XIRR, TVPI/DPI/RVPI, four PME methods), CFA-curriculum risk and attribution
analytics, and a cash-flow pacing model.

> All data is **synthetic**: fictional managers, funds and entities produced by `data_gen/generate_raw.py`.
> Nothing here comes from a real institution.

## Quick start

```bash
pip install -r requirements.txt
python data_gen/generate_raw.py          # ~1 min: writes 469 Excel files to raw/
python -m etl.run_pipeline               # ~15 s: Excel -> DuckDB warehouse/pip.duckdb
python -m pytest -q tests                # 14 tests incl. reconciliation to ground truth
streamlit run app/streamlit_app.py
```

The repo already contains a generated `raw/` folder and `warehouse/pip.duckdb`, so `streamlit run` works straight away.

## What is in the box

| Layer | Files | Highlights |
|---|---|---|
| **Source simulation** | `data_gen/generate_raw.py` | 408 investments, 115 GPs, 1992–2026. Takahashi-Alexander cash-flow engine driven by simulated equity, loan and real-asset indices. Appraisal-smoothed NAVs, fees, income and recallable distributions, plus FX for EUR/GBP/INR/JPY. |
| **Messy Excel** | `raw/` (469 files) | 197 ledger workbooks in 3 source-system layouts (with a 2010 migration), 138 custodian valuation files, 138 GP capital-statement files (one sheet per manager), master, FX, benchmarks and policy weights. |
| **Injected DQ issues** | | Name typos and abbreviations, truncated custodian names, 4 date formats, `(1,234.00)` amounts, Dr/Cr signs, duplicates, restatements, erroneous bookings with reversals, `TBD` rows, subtotal rows, missing currencies, wrong signs, stale prices, late and missing statements, roll-forward breaks, timing breaks, `#N/A` benchmark levels, `"NA"` region codes. |
| **VBA (Stage 0)** | `vba/modConsolidateLedgers.bas` | Excel macro that consolidates every ledger sheet: header-row detection, synonym column mapping, amount and date cleaning, Dr/Cr, lineage and a processing log. Its output feeds `python -m etl.run_pipeline --ledger-source vba`. |
| **ETL** | `etl/` | Parallel extract. Multi-format parsing and a transaction taxonomy. Reversal pairing. Duplicate and restatement removal. 4-step entity resolution (exact, alias, prefix, fuzzy with a fund-series guard). FX at month-end. GP roll-forward checks with a continuity test. Stale-price roll-forward. Lag-adjusted NAV. Ledger-to-statement reconciliation. Rule-level and row-level DQ logs. |
| **Warehouse** | `warehouse/pip.duckdb` | Star schema: `dim_investment`, `dim_entity`, `fact_cashflow`, `fact_nav`, `fact_capital_account`, `fact_benchmark`, `fact_fx`, plus `dq_issues`, `dq_exceptions`, `name_resolution`, `recon_breaks` and the ETL logs. |
| **Analytics** | `analytics/` | See below. |
| **App** | `app/` | 8 pages, global filters, an NSE-style live ticker (HTML/CSS/JS), and a custom theme. |

## Analytics implemented

- **Money-weighted:** XIRR (robust root bracketing), pooled IRR, MIRR, horizon IRR, TVPI/DPI/RVPI/PIC, unfunded with recallable distributions, J-curve with trough and payback, since-inception IRR path, vintage and asset-class peer quartiles.
- **Public market equivalents:** Kaplan-Schoar PME, Long-Nickels PME, PME+ (Capital Dynamics), Direct Alpha (Gredil-Griffiths-Stucke).
- **Time-weighted:** Modified Dietz quarterly returns, chain-linking, Geltner de-smoothing (AR(1)).
- **Risk (CFA):** Sharpe, Sortino, Treynor, Jensen's alpha, beta, R², M², tracking error, information ratio, max drawdown, Calmar, VaR (historical, parametric and Cornish-Fisher), CVaR/expected shortfall, skew/kurtosis, up/down capture, hit ratio, rolling beta/correlation/vol, strategy correlation matrix, manager league table.
- **Attribution:** Brinson-Fachler (allocation/selection/interaction) by strategy against an editable policy benchmark, with Carino multi-period linking.
- **Pacing:** Takahashi-Alexander forward projection with growth, call-speed, bow, NAV-shock (denominator effect), new-commitment and allocation-drift controls.

Every formula is written out on the app's **Methodology** page.

## Verification

`tests/test_reconciliation.py` proves the ETL recovers the truth from the messy files. All 61k cash flows match by count,
by type and per investment. Every reported NAV is exact, and restated GP NAVs come back within $1.
`tests/test_metrics.py` holds known-answer tests: XIRR, PME = 1 for an index replica, MIRR = IRR at the IRR rate,
Modified Dietz, Geltner, and Brinson effects summing to the active return.

## Notes

- The VBA module was written for desktop Excel and has not been executed in this build environment, which has no Excel.
  The Python extractor performs the same consolidation by default.
- Roll-forward (lag-adjusted) NAVs carry an error of a few percent against truth, by design. They estimate quarters
  where no statement arrived, and the dashboard flags them.
