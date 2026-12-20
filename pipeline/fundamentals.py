import json
import sqlite3
from datetime import datetime
from pathlib import Path
import pandas as pd
import yfinance as yf

DB_PATH = Path("data/vitals.db")

def _init_tables(conn: sqlite3.Connection):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS fundamentals_cache (
            symbol TEXT PRIMARY KEY,
            updated_at TEXT,
            payload TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS trade_notes (
            symbol TEXT PRIMARY KEY,
            horizon TEXT,
            thesis TEXT,
            invalidation TEXT,
            updated_at TEXT
        )
    """)
    conn.commit()

def _df_to_crores(df: pd.DataFrame, row_map: list[tuple[str, list[str]]]) -> tuple[list[str], list[dict]]:
    if df is None or df.empty:
        return [], []
    cols = [str(c)[:10] for c in df.columns[:5]]
    rows = []
    for label, keys in row_map:
        key = next((k for k in keys if k in df.index), None)
        if not key:
            continue
        row = {"metric": label}
        for raw_c, col_lbl in zip(df.columns[:5], cols):
            val = df.loc[key, raw_c]
            if pd.isna(val):
                row[col_lbl] = "-"
            elif "EPS" in label:
                row[col_lbl] = f"{float(val):.2f}"
            else:
                row[col_lbl] = f"{float(val) / 1e7:,.0f}"
        rows.append(row)
    return cols, rows

def get_company_vitals(symbol: str, force_refresh: bool = False) -> dict:
    conn = sqlite3.connect(DB_PATH)
    _init_tables(conn)

    if not force_refresh:
        cur = conn.execute("SELECT payload FROM fundamentals_cache WHERE symbol = ?", (symbol,)).fetchone()
        if cur:
            conn.close()
            return json.loads(cur[0])

    t = yf.Ticker(f"{symbol}.NS")
    info = t.info or {}

    mcap_cr = round((info.get("marketCap") or 0) / 1e7, 0)
    pe = info.get("trailingPE")
    pb = info.get("priceToBook")
    roe = round((info.get("returnOnEquity") or 0) * 100, 1)
    de = round((info.get("debtToEquity") or 0) / 100, 2) if info.get("debtToEquity") else 0.0
    opm = round((info.get("operatingMargins") or 0) * 100, 1)
    rev_g = round((info.get("revenueGrowth") or 0) * 100, 1)
    insider = round((info.get("heldPercentInsiders") or 0) * 100, 1)
    inst = round((info.get("heldPercentInstitutions") or 0) * 100, 1)
    h52 = info.get("fiftyTwoWeekHigh")
    l52 = info.get("fiftyTwoWeekLow")

    q_cols, q_rows = _df_to_crores(t.quarterly_income_stmt, [
        ("Sales (Cr)", ["Total Revenue", "Operating Revenue"]),
        ("Op Profit", ["Operating Income", "EBITDA"]),
        ("Net Profit", ["Net Income", "Net Income Common Stockholders"]),
        ("EPS (Rs)", ["Basic EPS", "Diluted EPS"]),
    ])
    a_cols, a_rows = _df_to_crores(t.income_stmt, [
        ("Sales (Cr)", ["Total Revenue", "Operating Revenue"]),
        ("Op Profit", ["Operating Income", "EBITDA"]),
        ("Interest", ["Interest Expense"]),
        ("Net Profit", ["Net Income", "Net Income Common Stockholders"]),
        ("EPS (Rs)", ["Basic EPS", "Diluted EPS"]),
    ])
    bs_cols, bs_rows = _df_to_crores(t.balance_sheet, [
        ("Equity", ["Stockholders Equity", "Total Equity Gross Minority Interest"]),
        ("Borrowings", ["Total Debt"]),
        ("Fixed Assets", ["Net PPE"]),
        ("Total Assets", ["Total Assets"]),
    ])
    cf_cols, cf_rows = _df_to_crores(t.cash_flow, [
        ("Operating CF", ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"]),
        ("CapEx", ["Capital Expenditure"]),
        ("Free CF", ["Free Cash Flow"]),
    ])

    cfo = info.get("operatingCashflow") or 0
    pat = info.get("netIncomeToCommon") or 0
    cash_sc = min(98, max(35, int((cfo / pat) * 75))) if (pat > 0 and cfo > 0) else (72 if cfo > 0 else 40)
    gov_sc = min(96, max(45, int(50 + insider * 0.65 - min(25, de * 15))))
    gro_sc = min(98, max(30, int(50 + rev_g * 0.8 + opm * 0.7)))
    val_sc = 85 if (pe and 0 < pe < 18) else (70 if (pe and pe < 30) else (52 if pe else 60))

    payload = {
        "summary": {
            "Market Cap": f"Rs {mcap_cr:,.0f} Cr" if mcap_cr else "-",
            "Stock P/E": f"{pe:.1f}" if pe else "-",
            "Price / Book": f"{pb:.2f}" if pb else "-",
            "ROE": f"{roe}%" if roe else "-",
            "OPM": f"{opm}%" if opm else "-",
            "Debt / Equity": f"{de:.2f}",
            "52W H / L": f"{h52} / {l52}" if h52 else "-",
            "Prom / Inst": f"{insider}% / {inst}%",
        },
        "rings": {
            "Cash Reality (CFO/PAT)": cash_sc,
            "Governance & Balance Sheet": gov_sc,
            "Growth & Margin Quality": gro_sc,
            "Valuation Comfort": val_sc,
        },
        "quarterly": {"cols": q_cols, "rows": q_rows},
        "annual": {"cols": a_cols, "rows": a_rows},
        "balance_sheet": {"cols": bs_cols, "rows": bs_rows},
        "cash_flow": {"cols": cf_cols, "rows": cf_rows},
    }

    conn.execute(
        "INSERT OR REPLACE INTO fundamentals_cache VALUES (?, ?, ?)",
        (symbol, datetime.now().strftime("%Y-%m-%d %H:%M"), json.dumps(payload)),
    )
    conn.commit()
    conn.close()
    return payload

def get_note(symbol: str) -> dict:
    conn = sqlite3.connect(DB_PATH)
    _init_tables(conn)
    row = conn.execute("SELECT horizon, thesis, invalidation FROM trade_notes WHERE symbol = ?", (symbol,)).fetchone()
    conn.close()
    if row:
        return {"horizon": row[0], "thesis": row[1], "invalidation": row[2]}
    return {"horizon": "Mid", "thesis": "", "invalidation": ""}

def save_note(symbol: str, horizon: str, thesis: str, invalidation: str):
    conn = sqlite3.connect(DB_PATH)
    _init_tables(conn)
    conn.execute(
        "INSERT OR REPLACE INTO trade_notes VALUES (?, ?, ?, ?, ?)",
        (symbol, horizon, thesis, invalidation, datetime.now().strftime("%Y-%m-%d %H:%M")),
    )
    conn.commit()
    conn.close()
