import pandas as pd
import streamlit as st

from analytics.pacing import DEFAULTS
from app.core import ui

ui.title("Methodology", "Every number on this dashboard, and the formula behind it.")

t1, t2, t3, t4, t5 = st.tabs(["Money-weighted", "Public market equivalents", "Time-weighted & risk", "Attribution", "Pacing & data"])

with t1:
    ui.section("Net IRR (XIRR)", "Solves for the rate that sets the present value of dated cash flows to zero. "
               "Contributions are negative, distributions positive, and the closing NAV is a final inflow.")
    st.latex(r"\sum_{i} \frac{CF_i}{(1+IRR)^{(d_i-d_0)/365.25}} + \frac{NAV_T}{(1+IRR)^{(T-d_0)/365.25}} = 0")
    st.markdown("Pooled IRR aggregates every investment's flows by date, as if the portfolio were one fund.")
    ui.section("Multiples")
    st.latex(r"TVPI=\frac{D+NAV}{PI}\qquad DPI=\frac{D}{PI}\qquad RVPI=\frac{NAV}{PI}\qquad PIC=\frac{PI}{Commitment}")
    ui.section("Modified IRR", "Removes IRR's implicit assumption that distributions are reinvested at the IRR itself.")
    st.latex(r"MIRR=\left(\frac{\sum_{CF>0} CF_t(1+r_{re})^{n-t}}{\sum_{CF<0}|CF_t|(1+r_{fin})^{-t}}\right)^{1/n}-1")
    ui.section("Horizon IRR", "Opening NAV is treated as a contribution at the start date and closing NAV as a distribution.")
    st.latex(r"-NAV_{t_0}+\sum_{t_0<d_i\le t_1}\frac{CF_i}{(1+r)^{\tau_i}}+\frac{NAV_{t_1}}{(1+r)^{\tau_1}}=0")
    ui.section("Unfunded commitment")
    st.latex(r"U = Commitment - (Calls + Fees) + Recallable\ distributions")

with t2:
    ui.section("Kaplan-Schoar PME", "Wealth ratio of fund cash flows to the index, each compounded to today with the index.")
    st.latex(r"KS\text{-}PME=\frac{\sum_t D_t\,\frac{I_T}{I_t}+NAV_T}{\sum_t C_t\,\frac{I_T}{I_t}}")
    ui.section("Direct alpha (Gredil, Griffiths & Stucke)", "IRR of index-compounded cash flows: the annual excess return over the index.")
    st.latex(r"\sum_t \frac{CF_t\,\frac{I_T}{I_t}}{(1+\alpha)^{\tau_t}} + NAV_T = 0,\qquad \delta=\ln(1+\alpha)")
    ui.section("Long-Nickels PME", "Buys the index with every call and sells it with every distribution. "
               "The replica can go negative when a fund distributes heavily, a known weakness that PME+ fixes.")
    st.latex(r"NAV^{PME}_T=-\sum_t CF_t\,\frac{I_T}{I_t},\qquad IRR_{LN}=IRR\big(CF_t,\ NAV^{PME}_T\big)")
    ui.section("PME+ (Capital Dynamics)", "Scales distributions by lambda so the index replica ends at the fund's NAV.")
    st.latex(r"\lambda=\frac{\sum_t C_t\frac{I_T}{I_t}-NAV_T}{\sum_t D_t\frac{I_T}{I_t}},\qquad IRR_{PME+}=IRR\big(C_t,\ \lambda D_t,\ NAV_T\big)")

with t3:
    ui.section("Modified Dietz quarterly return")
    st.latex(r"R=\frac{EMV-BMV-CF}{BMV+\sum_i w_i CF_i},\qquad w_i=\frac{D-d_i}{D}")
    st.markdown("Quarterly returns are chain-linked (geometric) into time-weighted returns, then annualised.")
    ui.section("Geltner de-smoothing", "Appraisal-based NAVs are autocorrelated, so they understate risk. "
               "The AR(1) coefficient rho is estimated from the series itself.")
    st.latex(r"r^*_t=\frac{r_t-\rho\,r_{t-1}}{1-\rho}")
    ui.section("Risk-adjusted ratios")
    st.latex(r"Sharpe=\frac{R_p-R_f}{\sigma_p}\quad Sortino=\frac{R_p-MAR}{\sigma_{down}}\quad Treynor=\frac{R_p-R_f}{\beta_p}")
    st.latex(r"\alpha_J=R_p-[R_f+\beta_p(R_m-R_f)]\quad IR=\frac{R_p-R_b}{TE}\quad M^2=R_f+Sharpe_p\cdot\sigma_b")
    st.latex(r"Calmar=\frac{R_p^{ann}}{|MDD|}\qquad MDD=\min_t\left(\frac{W_t}{\max_{s\le t}W_s}-1\right)")
    ui.section("Value at risk")
    st.latex(r"VaR^{param}_{c}=-(\mu+z_{1-c}\sigma),\qquad CVaR_c=-E[r\mid r\le -VaR_c]")
    st.latex(r"z_{CF}=z+\tfrac{(z^2-1)S}{6}+\tfrac{(z^3-3z)K}{24}-\tfrac{(2z^3-5z)S^2}{36}")
    st.markdown("Cornish-Fisher adjusts the normal quantile for skewness S and excess kurtosis K.")

with t4:
    ui.section("Brinson-Fachler")
    st.latex(r"A_i=(w_{p,i}-w_{b,i})(R_{b,i}-R_b)\quad S_i=w_{b,i}(R_{p,i}-R_{b,i})\quad I_i=(w_{p,i}-w_{b,i})(R_{p,i}-R_{b,i})")
    st.markdown("Portfolio weights are beginning-of-quarter NAV shares; benchmark weights come from the editable policy mix; "
                "segment benchmarks are the mapped public indices.")
    ui.section("Carino linking", "Makes single-period effects add up to the multi-period geometric active return.")
    st.latex(r"k_t=\frac{\ln(1+R_{p,t})-\ln(1+R_{b,t})}{R_{p,t}-R_{b,t}},\quad K=\frac{\ln(1+R_p)-\ln(1+R_b)}{R_p-R_b},\quad E=\sum_t E_t\frac{k_t}{K}")

with t5:
    ui.section("Takahashi-Alexander pacing model")
    st.latex(r"C_t=RC_{age}\,U_t\qquad D_t=RD_t\,NAV_t(1+G)\qquad RD_t=\max\!\left(Y,(age/L)^B\right)")
    st.latex(r"NAV_{t+1}=NAV_t(1+G)+C_t-D_t\qquad U_{t+1}=U_t-C_t")
    st.dataframe(pd.DataFrame(DEFAULTS).T.rename(columns={"G": "Growth", "Y": "Yield", "B": "Bow", "L": "Life (yrs)", "RC": "Call rates by year"}),
                 width="stretch")
    ui.section("Data pipeline")
    st.markdown("""
- **Sources**: 197 ledger workbooks from three source-system layouts, 138 custodian valuation files, 138 GP capital-statement files
  (one sheet per manager), an investment master, FX rates, benchmark levels and the policy mix.
- **Stage 0 (optional, Excel)**: `vba/modConsolidateLedgers.bas` consolidates every ledger sheet with header detection and lineage.
- **Extract**: parallel read; the header row is found by scanning for known column synonyms.
- **Transform**: multi-format date and amount parsing, Dr/Cr conventions, a transaction taxonomy, reversal pairing (31-day window),
  de-duplication of in-sheet duplicates and restatements, and name resolution in four steps: exact, alias table, prefix for
  truncated custodian names, then fuzzy matching with a guard that requires the fund series number to match.
  Also currency completion, FX at month-end, custodian stale-price detection, GP roll-forward checks with a continuity test,
  ledger-to-statement reconciliation, and a lag-adjusted NAV where statements are missing.
- **Load**: a DuckDB star schema (`dim_investment`, `fact_cashflow`, `fact_nav`, `fact_capital_account`, …) plus data-quality tables.
- **Verification**: `tests/test_reconciliation.py` checks the warehouse against the simulator's ground truth.
""")
    st.markdown('<span class="note">All data is synthetic, produced by data_gen/generate_raw.py. Names, managers and entities are fictional.</span>',
                unsafe_allow_html=True)
