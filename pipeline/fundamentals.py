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
    hist = t.history(period="1y")
    inc, bs = t.income_stmt, t.balance_sheet
    sh = info.get("sharesOutstanding") or (bs.loc["Ordinary Shares Number"].iloc[0] if (bs is not None and not bs.empty and "Ordinary Shares Number" in bs.index) else 0)
    last_px = float(hist["Close"].iloc[-1]) if not hist.empty else 0.0
    mcap_cr = round(((info.get("marketCap") or (sh * last_px)) or 0) / 1e7, 0)
    net_inc_lat = float(inc.loc["Net Income"].iloc[0]) if (inc is not None and not inc.empty and "Net Income" in inc.index) else 0.0
    eq_lat = float(bs.loc["Stockholders Equity"].iloc[0]) if (bs is not None and not bs.empty and "Stockholders Equity" in bs.index) else 0.0
    debt_lat = float(bs.loc["Total Debt"].iloc[0]) if (bs is not None and not bs.empty and "Total Debt" in bs.index) else 0.0
    pe = info.get("trailingPE") or (round((mcap_cr * 1e7) / net_inc_lat, 1) if (mcap_cr > 0 and net_inc_lat > 0) else None)
    pb = info.get("priceToBook") or (round((mcap_cr * 1e7) / eq_lat, 2) if (mcap_cr > 0 and eq_lat > 0) else None)
    roe = round(((info.get("returnOnEquity") or (net_inc_lat / eq_lat if eq_lat > 0 else 0)) * 100), 1)
    de = round(((info.get("debtToEquity") / 100) if info.get("debtToEquity") else (debt_lat / eq_lat if eq_lat > 0 else 0.0)), 2)
    op_key = next((k for k in ["Operating Income", "EBIT"] if inc is not None and not inc.empty and k in inc.index), None)
    rev_key = next((k for k in ["Total Revenue", "Operating Revenue"] if inc is not None and not inc.empty and k in inc.index), None)
    op_inc = float(inc.loc[op_key].iloc[0]) if op_key else 0.0
    rev_lat = float(inc.loc[rev_key].iloc[0]) if rev_key else 0.0
    opm_val = info.get("operatingMargins") or (op_inc / rev_lat if rev_lat > 0 and op_inc != 0 else None)
    opm = round(opm_val * 100, 1) if opm_val is not None else None
    rev_g = round((info.get("revenueGrowth") or 0) * 100, 1)
    mh = getattr(t, "major_holders", None)
    ins_mh, inst_mh = None, None
    if mh is not None and not mh.empty:
        for idx, row in mh.iterrows():
            lbl = f"{idx} {' '.join(str(v) for v in row.values)}".lower()
            nums = [float(str(v).replace("%", "")) for v in row.values if str(v).replace("%", "").replace(".", "").isdigit()]
            val = nums[0] / 100.0 if nums and nums[0] > 1 else (nums[0] if nums else None)
            if "insider" in lbl and val is not None:
                ins_mh = val
            elif "institution" in lbl and val is not None:
                inst_mh = val
    ins_raw = info.get("heldPercentInsiders") or ins_mh
    inst_raw = info.get("heldPercentInstitutions") or inst_mh
    insider = round(ins_raw * 100, 1) if ins_raw else None
    inst = round(inst_raw * 100, 1) if inst_raw else None
    h52 = info.get("fiftyTwoWeekHigh") or (round(float(hist["High"].max()), 2) if not hist.empty else None)
    l52 = info.get("fiftyTwoWeekLow") or (round(float(hist["Low"].min()), 2) if not hist.empty else None)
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

    cf_df = t.cash_flow
    cfo_stmt = float(cf_df.loc["Operating Cash Flow"].iloc[0]) if (cf_df is not None and not cf_df.empty and "Operating Cash Flow" in cf_df.index) else 0.0
    cfo = info.get("operatingCashflow") or cfo_stmt
    pat = info.get("netIncomeToCommon") or 0
    cash_sc = min(98, max(35, int((cfo / pat) * 75))) if (pat > 0 and cfo > 0) else (72 if cfo > 0 else 40)
    gov_sc = min(96, max(45, int(50 + (insider if insider is not None else 40) * 0.65 - min(25, de * 15))))
    gro_sc = min(98, max(30, int(50 + rev_g * 0.8 + opm * 0.7)))
    val_sc = 85 if (pe and 0 < pe < 18) else (70 if (pe and pe < 30) else (52 if pe else 60))

    payload = {
        "summary": {
            "Market Cap": f"Rs {mcap_cr:,.0f} Cr" if mcap_cr else "-",
            "Stock P/E": f"{pe:.1f}" if pe else "-",
            "Price / Book": f"{pb:.2f}" if pb else "-",
            "ROE": f"{roe}%" if roe else "-",
            "OPM": f"{opm}%" if opm is not None else "-",
            "Debt / Equity": f"{de:.2f}",
            "52W H / L": f"{h52} / {l52}" if h52 else "-",
            "Prom / Inst": f"{insider}% / {inst}%" if (insider is not None or inst is not None) else "- / - (Check Screener)",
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
