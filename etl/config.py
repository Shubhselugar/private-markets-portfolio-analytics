"""Central configuration: paths, synonym dictionaries and business rules."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "raw"
STAGING = ROOT / "staging"
WAREHOUSE = ROOT / "warehouse"
DB_PATH = WAREHOUSE / "pip.duckdb"
ASOF = "2026-06-30"

# ---- header synonyms -> canonical column (used for header-row detection) -------------
LEDGER_COLS = {
    "date": "value_date", "txn dt": "value_date", "value date": "value_date",
    "investment": "investment_name", "fund": "investment_name", "investment name": "investment_name",
    "transaction type": "txn_type_raw", "type": "txn_type_raw", "activity": "txn_type_raw",
    "amount": "amount_raw", "amt (local)": "amount_raw", "local amount": "amount_raw",
    "currency": "currency", "ccy": "currency", "local ccy": "currency",
    "dr/cr": "drcr", "base amount (usd)": "amount_usd_src",
}
LEDGER_REQUIRED = {"value_date", "investment_name", "txn_type_raw", "amount_raw"}

# ---- transaction type taxonomy --------------------------------------------------------
TXN_MAP = {
    "capital call": "Capital Call", "call": "Capital Call", "drawdown": "Capital Call",
    "contribution": "Capital Call",
    "management fee": "Management Fee", "mgmt fee": "Management Fee", "fee": "Management Fee",
    "return of capital": "Return of Capital", "dist roc": "Return of Capital",
    "distribution - roc": "Return of Capital",
    "recallable dist": "Recallable Distribution", "dist - recallable": "Recallable Distribution",
    "distribution - recallable": "Recallable Distribution",
    "realized gain": "Realized Gain", "dist gain": "Realized Gain", "distribution - gain": "Realized Gain",
    "income": "Income", "interest/dividend": "Income", "income distribution": "Income",
    "reversal": "Reversal",
    "pending": "Pending",
}
CONTRIBUTION_TYPES = {"Capital Call", "Management Fee"}
DISTRIBUTION_TYPES = {"Return of Capital", "Recallable Distribution", "Realized Gain", "Income"}

# ---- master-data normalisation ---------------------------------------------------------
STRATEGY_MAP = {"buyout": "Buyout", "lbo": "Buyout", "venture capital": "Venture Capital", "vc": "Venture Capital",
                "growth equity": "Growth Equity", "growth": "Growth Equity", "secondaries": "Secondaries",
                "private credit": "Private Credit", "credit": "Private Credit",
                "distressed debt": "Distressed Debt", "distressed": "Distressed Debt",
                "real estate": "Real Estate", "re": "Real Estate", "infrastructure": "Infrastructure",
                "infra": "Infrastructure"}
REGION_MAP = {"north america": "North America", "na": "North America", "n. america": "North America",
              "europe": "Europe", "eu": "Europe", "asia pacific": "Asia Pacific", "apac": "Asia Pacific",
              "global": "Global", "emerging markets": "Emerging Markets", "em": "Emerging Markets"}
CUSTODY_TRUE = {"y", "yes", "custodied", "true", "1"}

# token expansions applied before matching names
NAME_TOKENS = {"CAP": "CAPITAL", "PTNRS": "PARTNERS", "FD": "FUND", "OPPS": "OPPORTUNITIES",
               "INFRA": "INFRASTRUCTURE", "SEC": "SECONDARY"}
NAME_PHRASES = {" RE ": " REAL ESTATE "}
FUZZY_ACCEPT = 90      # rapidfuzz score to auto-accept a match
FUZZY_REVIEW = 80      # below accept but above review -> matched + flagged for review

# ---- business-rule tolerances ---------------------------------------------------------
ROLLFORWARD_TOL = 1.00          # local currency units
REVERSAL_WINDOW_DAYS = 31
FX_RECON_TOL = 0.005            # 0.5% tolerance between source USD and recomputed USD
