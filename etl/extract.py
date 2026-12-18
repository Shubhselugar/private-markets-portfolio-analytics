"""Stage 1 - Extract. Reads every source workbook in parallel, detects headers and
returns raw-but-tabular frames with full lineage (file / sheet / row)."""
from __future__ import annotations

import re
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

from . import config as C


def _rows(path: Path):
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            yield ws.title, [tuple(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()


def _norm_hdr(v) -> str:
    return str(v).strip().lower() if v is not None else ""


def detect_header(rows, synonyms: dict, required: set, scan: int = 15):
    for i, r in enumerate(rows[:scan]):
        mapped = {j: synonyms[_norm_hdr(v)] for j, v in enumerate(r) if _norm_hdr(v) in synonyms}
        if required.issubset(set(mapped.values())):
            return i, mapped
    return None, None


# ------------------------------------------------------------------------------ ledgers
def read_ledger_file(path: str) -> tuple[pd.DataFrame, list[dict]]:
    path = Path(path)
    m = re.match(r"CF_Ledger_(\d{4})_([A-Z]{3})\.xlsx", path.name)
    year, ent = int(m.group(1)), m.group(2)
    frames, log = [], []
    for sheet, rows in _rows(path):
        h, mapped = detect_header(rows, C.LEDGER_COLS, C.LEDGER_REQUIRED)
        if h is None:
            log.append(dict(file=path.name, sheet=sheet, header_row=None, rows_read=len(rows), note="no header"))
            continue
        recs = []
        for k, r in enumerate(rows[h + 1:], start=h + 2):
            d = {mapped[j]: r[j] for j in mapped if j < len(r)}
            d["source_row"] = k
            recs.append(d)
        df = pd.DataFrame(recs)
        if df.empty:
            continue
        layout = "Layout B" if "drcr" in df else ("Layout C" if "amount_usd_src" in df else "Layout A")
        df["layout"] = layout
        df["source_file"], df["source_sheet"], df["entity_code"], df["file_year"] = path.name, sheet, ent, year
        frames.append(df)
        log.append(dict(file=path.name, sheet=sheet, header_row=h + 1, rows_read=len(df), note=layout))
    return (pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()), log


def extract_ledgers(workers: int = 8):
    files = sorted((C.RAW / "cashflows").glob("CF_Ledger_*.xlsx"))
    with ProcessPoolExecutor(workers) as ex:
        res = list(ex.map(read_ledger_file, map(str, files), chunksize=4))
    df = pd.concat([r[0] for r in res if not r[0].empty], ignore_index=True)
    log = pd.DataFrame([x for r in res for x in r[1]])
    for c in ["drcr", "amount_usd_src", "currency"]:
        if c not in df:
            df[c] = None
    return df, log, len(files)


def extract_ledgers_from_vba() -> tuple[pd.DataFrame, pd.DataFrame, int]:
    """Consume the output of vba/modConsolidateLedgers.bas instead of reading raw files."""
    p = C.STAGING / "VBA_Consolidated_Ledger.xlsx"
    df = pd.read_excel(p, sheet_name="Consolidated")
    log = pd.read_excel(p, sheet_name="Log")
    df = df.rename(columns={"amount_local": "amount_raw"})
    df["entity_code"] = df.source_file.str.extract(r"_([A-Z]{3})\.xlsx")[0]
    df["file_year"] = df.source_file.str.extract(r"_(\d{4})_")[0].astype(int)
    return df, log, df.source_file.nunique()


# --------------------------------------------------------------------------- valuations
def read_custodian_file(path: str) -> pd.DataFrame:
    path = Path(path)
    recs, stmt_date = [], None
    for sheet, rows in _rows(path):
        for r in rows[:5]:
            if r and isinstance(r[0], str) and r[0].startswith("Statement Date:"):
                stmt_date = datetime.strptime(r[0].split(":", 1)[1].strip(), "%d-%b-%Y")
        h = next((i for i, r in enumerate(rows[:15]) if r and "Security Description" in r), None)
        if h is None:
            continue
        cols = [str(c) for c in rows[h]]
        for k, r in enumerate(rows[h + 1:], start=h + 2):
            if not any(r):
                continue
            d = dict(zip(cols, r)); d["source_row"] = k
            recs.append(d)
    df = pd.DataFrame(recs)
    df["statement_date"] = stmt_date
    df["source_file"] = path.name
    return df


GP_LINES = {"Beginning Capital Balance": "begin", "Capital Contributions": "contributions",
            "Distributions": "distributions", "Management Fees": "fees",
            "Net Investment Income": "income", "Net Realized/Unrealized Gain (Loss)": "gain",
            "Ending Capital Balance": "end"}


def read_gp_file(path: str) -> pd.DataFrame:
    """Parses semi-structured capital-account blocks (one sheet per GP, one block per fund)."""
    path = Path(path)
    out = []
    for sheet, rows in _rows(path):
        i = 0
        while i < len(rows):
            r = rows[i]
            nxt = rows[i + 1] if i + 1 < len(rows) else None
            if r and isinstance(r[0], str) and nxt and nxt[0] == "Partner:":
                blk = dict(fund_name_raw=r[0], partner=nxt[1], source_file=path.name, source_sheet=sheet,
                           source_row=i + 1, gp_sheet=sheet)
                per = rows[i + 2]
                a, b = [s.strip() for s in per[1].split("-")]
                blk["period_start"] = datetime.strptime(a, "%m/%d/%Y")
                blk["period_end"] = datetime.strptime(b, "%m/%d/%Y")
                blk["currency"] = per[3] if len(per) > 3 else None
                j = i + 3
                while j < len(rows) and rows[j] and rows[j][0] in GP_LINES:
                    blk[GP_LINES[rows[j][0]]] = rows[j][1]
                    j += 1
                out.append(blk)
                i = j
            else:
                i += 1
    return pd.DataFrame(out)


def extract_valuations(workers: int = 8):
    cust = sorted((C.RAW / "valuations" / "custodian").glob("*.xlsx"))
    gp = sorted((C.RAW / "valuations" / "gp_statements").glob("*.xlsx"))
    with ProcessPoolExecutor(workers) as ex:
        c = list(ex.map(read_custodian_file, map(str, cust), chunksize=4))
        g = list(ex.map(read_gp_file, map(str, gp), chunksize=4))
    return (pd.concat(c, ignore_index=True), pd.concat([x for x in g if not x.empty], ignore_index=True),
            len(cust), len(gp))


# ---------------------------------------------------------------------------- reference
def extract_master():
    p = C.RAW / "master" / "Investment_Master_Export.xlsx"
    raw = pd.read_excel(p, sheet_name="Investments", header=None, keep_default_na=False, na_values=[""])  # "NA" = North America, not missing
    h = raw.index[raw.iloc[:, 0].astype(str).str.strip().eq("Investment Name")][0]
    master = raw.iloc[h + 1:].copy()
    master.columns = raw.iloc[h].tolist()
    master["source_row"] = master.index + 1
    aliases = pd.read_excel(p, sheet_name="Name Mapping")
    entities = pd.read_excel(p, sheet_name="Entities")
    return master.reset_index(drop=True), aliases, entities


def extract_reference():
    fx = pd.read_excel(C.RAW / "reference" / "FX_Rates_Monthly.xlsx")
    bm = pd.read_excel(C.RAW / "reference" / "Benchmark_Index_Levels.xlsx", header=1)
    pol = pd.read_excel(C.RAW / "reference" / "Policy_Benchmark.xlsx")
    return fx, bm, pol
