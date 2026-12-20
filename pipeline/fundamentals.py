import json, sqlite3
from datetime import datetime
from pathlib import Path
import pandas as pd
import yfinance as yf

import requests as req

def _fetch_nse_holdings(symbol: str):
    url = "https://" + "www.screener.in" + "/company/" + symbol + "/"
    try:
        r = req.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=12)
        if r.status_code != 200:
            return None, None
        tables = pd.read_html(r.text)
        for df in tables:
            first_col = df.iloc[:, 0].astype(str).str.lower()
            if first_col.str.contains("promoter").any():
                prom_row = df[first_col.str.contains("promoter")].iloc[0]
                prom = float(str(prom_row.iloc[-1]).replace("%", "").strip())
                fii, dii = 0.0, 0.0
                if first_col.str.contains("fii").any():
                    fii = float(str(df[first_col.str.contains("fii")].iloc[0].iloc[-1]).replace("%", "").strip() or 0)
                if first_col.str.contains("dii").any():
                    dii = float(str(df[first_col.str.contains("dii")].iloc[0].iloc[-1]).replace("%", "").strip() or 0)
                return round(prom, 1), round(fii + dii, 1)
    except Exception:
        pass
    return None, None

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

def _df_to_crores(df, row_map):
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

def _pick(df, keys):
    if df is None or df.empty:
        return 0.0
    k = next((x for x in keys if x in df.index), None)
    if not k:
        return 0.0
    val = df.loc[k].dropna()
    return float(val.iloc[0]) if not val.empty else 0.0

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
    inc, bs, cf = t.income_stmt, t.balance_sheet, t.cash_flow

    sh = info.get("sharesOutstanding") or _pick(bs, ["Ordinary Shares Number", "Share Issued"])
    px = float(hist["Close"].iloc[-1]) if not hist.empty else 0.0
    mcap_cr = round(((info.get("marketCap") or (sh * px)) or 0) / 1e7, 0)
    pat = _pick(inc, ["Net Income", "Net Income Common Stockholders"])
    eq = _pick(bs, ["Stockholders Equity", "Total Equity Gross Minority Interest"])
    debt = _pick(bs, ["Total Debt"])
    rev = _pick(inc, ["Total Revenue", "Operating Revenue"])
    op_inc = _pick(inc, ["Operating Income", "EBIT"])
    cfo = info.get("operatingCashflow") or _pick(cf, ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"])

    pe = info.get("trailingPE") or (round((mcap_cr * 1e7) / pat, 1) if (mcap_cr > 0 and pat > 0) else None)
    pb = info.get("priceToBook") or (round((mcap_cr * 1e7) / eq, 2) if (mcap_cr > 0 and eq > 0) else None)
    roe = round(((info.get("returnOnEquity") or (pat / eq if eq > 0 else 0)) * 100), 1)
    de = round(((info.get("debtToEquity") / 100) if info.get("debtToEquity") else (debt / eq if eq > 0 else 0.0)), 2)
    opm_v = info.get("operatingMargins") or (op_inc / rev if (rev > 0 and op_inc != 0) else None)
    opm = round(opm_v * 100, 1) if opm_v is not None else None
    rev_g = round((info.get("revenueGrowth") or 0) * 100, 1)

    ins_r, inst_r = info.get("heldPercentInsiders"), info.get("heldPercentInstitutions")
    mh = getattr(t, "major_holders", None)
    if (not ins_r or not inst_r) and mh is not None and not mh.empty:
        for idx, row in mh.iterrows():
            lbl = f"{idx} {' '.join(str(v) for v in row.values)}".lower()
            nums = [float(str(v).replace("%", "")) for v in row.values if str(v).replace("%", "").replace(".", "").isdigit()]
            val = (nums[0] / 100.0 if nums[0] > 1 else nums[0]) if nums else None
            if "insider" in lbl and val and not ins_r:
                ins_r = val
            elif "institution" in lbl and val and not inst_r:
                inst_r = val
    insider = round(ins_r * 100, 1) if ins_r else None
    inst = round(inst_r * 100, 1) if inst_r else None
    if insider is None:
        insider, inst = _fetch_nse_holdings(symbol)
    h52 = info.get("fiftyTwoWeekHigh") or (round(float(hist["High"].max()), 2) if not hist.empty else None)
    l52 = info.get("fiftyTwoWeekLow") or (round(float(hist["Low"].min()), 2) if not hist.empty else None)

    cash_sc = min(98, max(35, int((cfo / pat) * 75))) if (pat > 0 and cfo > 0) else (72 if cfo > 0 else 40)
    gov_sc = min(96, max(45, int(50 + (insider if insider is not None else 40) * 0.65 - min(25, de * 15))))
    gro_sc = min(98, max(30, int(50 + rev_g * 0.8 + (opm or 0) * 0.7)))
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
            "Prom / Inst": f"{insider}% / {inst}%" if (insider is not None or inst is not None) else "- / - (See Screener)",
        },
        "rings": {
            "Cash Reality (CFO/PAT)": cash_sc,
            "Governance & Balance Sheet": gov_sc,
            "Growth & Margin Quality": gro_sc,
            "Valuation Comfort": val_sc,
        },
        "quarterly": dict(zip(["cols", "rows"], _df_to_crores(t.quarterly_income_stmt, [("Sales (Cr)", ["Total Revenue", "Operating Revenue"]), ("Op Profit", ["Operating Income", "EBIT"]), ("Net Profit", ["Net Income", "Net Income Common Stockholders"]), ("EPS (Rs)", ["Basic EPS", "Diluted EPS"])]))),
        "annual": dict(zip(["cols", "rows"], _df_to_crores(inc, [("Sales (Cr)", ["Total Revenue", "Operating Revenue"]), ("Op Profit", ["Operating Income", "EBIT"]), ("Interest", ["Interest Expense"]), ("Net Profit", ["Net Income", "Net Income Common Stockholders"]), ("EPS (Rs)", ["Basic EPS", "Diluted EPS"])]))),
        "balance_sheet": dict(zip(["cols", "rows"], _df_to_crores(bs, [("Equity", ["Stockholders Equity", "Total Equity Gross Minority Interest"]), ("Borrowings", ["Total Debt"]), ("Fixed Assets", ["Net PPE"]), ("Total Assets", ["Total Assets"])]))),
        "cash_flow": dict(zip(["cols", "rows"], _df_to_crores(cf, [("Operating CF", ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"]), ("CapEx", ["Capital Expenditure"]), ("Free CF", ["Free Cash Flow"])]))),
    }
    conn.execute("INSERT OR REPLACE INTO fundamentals_cache VALUES (?, ?, ?)", (symbol, datetime.now().strftime("%Y-%m-%d %H:%M"), json.dumps(payload)))
    conn.commit()
    conn.close()
    return payload

def get_note(symbol: str) -> dict:
    conn = sqlite3.connect(DB_PATH)
    _init_tables(conn)
    row = conn.execute("SELECT horizon, thesis, invalidation FROM trade_notes WHERE symbol = ?", (symbol,)).fetchone()
    conn.close()
    return {"horizon": row[0], "thesis": row[1], "invalidation": row[2]} if row else {"horizon": "Mid", "thesis": "", "invalidation": ""}

def save_note(symbol: str, horizon: str, thesis: str, invalidation: str):
    conn = sqlite3.connect(DB_PATH)
    _init_tables(conn)
    conn.execute("INSERT OR REPLACE INTO trade_notes VALUES (?, ?, ?, ?, ?)", (symbol, horizon, thesis, invalidation, datetime.now().strftime("%Y-%m-%d %H:%M")))
    conn.commit()
    conn.close()
