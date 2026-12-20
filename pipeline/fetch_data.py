import io
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
import pandas as pd
import yfinance as yf
from curl_cffi import requests as cffi_requests

DB_PATH = Path("data/vitals.db")
ARCHIVE_HOST = "https://nsearchives." + "nseindia.com"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://nseindia.com",
}

def get_session():
    s = cffi_requests.Session(impersonate="chrome124")
    s.headers.update(HEADERS)
    return s

def fetch_equity_master(session) -> pd.DataFrame:
    url = f"{ARCHIVE_HOST}/content/equities/EQUITY_L.csv"
    resp = session.get(url, timeout=25)
    resp.raise_for_status()
    df = pd.read_csv(io.StringIO(resp.text))
    df.columns = [c.strip() for c in df.columns]
    df["SYMBOL"] = df["SYMBOL"].astype(str).str.strip()
    df["NAME OF COMPANY"] = df["NAME OF COMPANY"].astype(str).str.strip()
    df["SERIES"] = df["SERIES"].astype(str).str.strip()
    master = df[df["SERIES"].isin(["EQ", "BE"])][["SYMBOL", "NAME OF COMPANY", "ISIN NUMBER"]].copy()

    # Enrich with official NSE industry labels for Nifty Total Market (750 stocks)
    try:
        ind_url = f"{ARCHIVE_HOST}/content/indices/ind_niftytotalmarket_list.csv"
        r2 = session.get(ind_url, timeout=20)
        if r2.status_code == 200 and "Industry" in r2.text[:120]:
            idf = pd.read_csv(io.StringIO(r2.text))
            idf.columns = [c.strip() for c in idf.columns]
            idf["SYMBOL"] = idf["Symbol"].astype(str).str.strip()
            idf["OFFICIAL_INDUSTRY"] = idf["Industry"].astype(str).str.strip()
            master = pd.merge(master, idf[["SYMBOL", "OFFICIAL_INDUSTRY"]], on="SYMBOL", how="left")
    except Exception:
        master["OFFICIAL_INDUSTRY"] = None
    return master

def fetch_latest_bhavcopy(session) -> tuple[str, pd.DataFrame]:
    for offset in range(0, 8):
        dt = datetime.now() - timedelta(days=offset)
        if dt.weekday() >= 5:
            continue
        date_str = dt.strftime("%d%m%Y")
        url = f"{ARCHIVE_HOST}/products/content/sec_bhavdata_full_{date_str}.csv"
        try:
            resp = session.get(url, timeout=20)
            if resp.status_code == 200 and "SYMBOL" in resp.text[:200]:
                df = pd.read_csv(io.StringIO(resp.text))
                df.columns = [c.strip() for c in df.columns]
                for col in df.select_dtypes(include="object").columns:
                    df[col] = df[col].astype(str).str.strip()
                df = df[df["SERIES"].isin(["EQ", "BE"])].copy()
                return dt.strftime("%Y-%m-%d"), df
        except Exception:
            pass
        time.sleep(1.0)
    raise RuntimeError("NSE bhavcopy archive unreachable")

def fetch_yahoo_fallback(master: pd.DataFrame) -> tuple[str, pd.DataFrame]:
    print("Using Yahoo Finance batch fallback...")
    sample = master.head(300).copy()
    tickers = [f"{sym}.NS" for sym in sample["SYMBOL"]]
    data = yf.download(tickers, period="5d", group_by="ticker", progress=False, threads=True)
    rows = []
    trade_date = datetime.now().strftime("%Y-%m-%d")
    for sym in sample["SYMBOL"]:
        t = f"{sym}.NS"
        try:
            sub = data[t].dropna()
            if len(sub) >= 2:
                prev_c = float(sub["Close"].iloc[-2])
                last = sub.iloc[-1]
                trade_date = str(sub.index[-1])[:10]
                rows.append({
                    "SYMBOL": sym,
                    "PREV_CLOSE": prev_c,
                    "OPEN_PRICE": float(last["Open"]),
                    "HIGH_PRICE": float(last["High"]),
                    "LOW_PRICE": float(last["Low"]),
                    "CLOSE_PRICE": float(last["Close"]),
                    "TTL_TRD_QNTY": int(last["Volume"]),
                    "DELIV_PER": 60.0,
                })
        except Exception:
            continue
    return trade_date, pd.DataFrame(rows)

def assign_bucket(symbol: str, name: str, official: object) -> str:
    if pd.notna(official) and str(official).strip() and str(official) != "None":
        return str(official).strip()
    n = f"{symbol} {name}".upper()
    if any(k in n for k in ["PHARMA", "LAB", "BIO", "HEALTH", "HOSPITAL", "DRUG", "MED"]):
        return "Healthcare"
    if any(k in n for k in ["BANK", "FINANC", "CAPIT", "INVEST", "INSUR", "AMC", "STOCK"]):
        return "Financial Services"
    if any(k in n for k in ["SOFT", "TECH", "INFO", "SYSTEM", "DIGITAL", "DATA", "CYBER"]):
        return "Information Technology"
    if any(k in n for k in ["STEEL", "IRON", "METAL", "ALUMIN", "COPPER", "ZINC", "ALLOY"]):
        return "Metals & Mining"
    if any(k in n for k in ["AUTO", "MOTOR", "TYRE", "GEAR", "FORG", "WHEEL", "TRACTOR"]):
        return "Automobile and Auto Components"
    if any(k in n for k in ["CHEM", "POLY", "PETRO", "FERTIL", "AGRO", "PESTICIDE"]):
        return "Chemicals"
    if any(k in n for k in ["POWER", "ENERGY", "SOLAR", "ELECTR", "CABLE", "TRANSFOR"]):
        return "Capital Goods & Power"
    if any(k in n for k in ["INFRA", "CONSTR", "CEMENT", "ENGINEER", "BUILD", "REALTY"]):
        return "Construction & Materials"
    if any(k in n for k in ["FOOD", "CONSUMER", "RETAIL", "TEXTIL", "APPAREL", "HOTEL", "SUGAR"]):
        return "Fast Moving Consumer Goods"
    return "Diversified & Industrial"

def compute_vitals(chg: float, deliv: float, close: float, high: float) -> tuple[int, str]:
    score = 50 + min(25, max(-20, int(chg * 3)))
    if deliv >= 60:
        score += 18
        tag = f"DELIV {deliv:.0f}%"
    elif chg >= 5:
        score += 15
        tag = "MOMENTUM +5%"
    elif close >= high * 0.99:
        score += 12
        tag = "STRONG CLOSE"
    else:
        tag = f"DELIV {deliv:.0f}%"
    return max(10, min(99, score)), tag

def run():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    session = get_session()
    print("Fetching NSE equity master list...")
    master = fetch_equity_master(session)
    print(f"Loaded {len(master)} listed symbols.")

    try:
        trade_date, bhav = fetch_latest_bhavcopy(session)
        print(f"Downloaded NSE Bhavcopy for {trade_date} ({len(bhav)} rows).")
    except Exception as e:
        print(f"NSE Bhavcopy skipped ({e}); switching to Yahoo Finance fallback...")
        trade_date, bhav = fetch_yahoo_fallback(master)

    for col in ["PREV_CLOSE", "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "TTL_TRD_QNTY", "DELIV_PER"]:
        bhav[col] = pd.to_numeric(bhav[col], errors="coerce").fillna(0.0)

    merged = pd.merge(bhav, master, on="SYMBOL", how="inner")
    merged["pct_change"] = ((merged["CLOSE_PRICE"] - merged["PREV_CLOSE"]) / merged["PREV_CLOSE"].replace(0, pd.NA) * 100).fillna(0.0)
    merged["industry"] = merged.apply(lambda r: assign_bucket(r["SYMBOL"], r["NAME OF COMPANY"], r.get("OFFICIAL_INDUSTRY")), axis=1)

    records = []
    for _, r in merged.iterrows():
        vital, tag = compute_vitals(r["pct_change"], r["DELIV_PER"], r["CLOSE_PRICE"], r["HIGH_PRICE"])
        records.append((
            r["SYMBOL"], r["NAME OF COMPANY"], r["ISIN NUMBER"], r["industry"], trade_date,
            round(float(r["OPEN_PRICE"]), 2), round(float(r["HIGH_PRICE"]), 2),
            round(float(r["LOW_PRICE"]), 2), round(float(r["CLOSE_PRICE"]), 2),
            round(float(r["pct_change"]), 2), int(r["TTL_TRD_QNTY"]),
            round(float(r["DELIV_PER"]), 1), vital, tag,
        ))

    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS daily_stocks (
            symbol TEXT PRIMARY KEY, company_name TEXT, isin TEXT, industry TEXT,
            trade_date TEXT, open REAL, high REAL, low REAL, close REAL,
            pct_change REAL, volume INTEGER, deliv_per REAL, vital_score INTEGER, tag TEXT
        )
    """)
    conn.execute("DELETE FROM daily_stocks")
    conn.executemany("INSERT INTO daily_stocks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", records)
    conn.commit()
    conn.close()
    print(f"SUCCESS: Saved {len(records)} stocks for {trade_date} into {DB_PATH}.")

if __name__ == "__main__":
    run()
