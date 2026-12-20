import sqlite3
from datetime import datetime
from pathlib import Path
from bse import BSE

DB_PATH = Path("data/vitals.db")

def classify_headline(text: str) -> str:
    t = text.upper()
    if any(k in t for k in ["ORDER", "AWARD", "CONTRACT", "LOA", "WORK ORDER"]):
        return "ORDER WIN"
    if any(k in t for k in ["INSIDER", "SAST", "ACQUISITION", "PROMOTER", "PLEDGE", "BULK"]):
        return "INSIDER / DEAL"
    if any(k in t for k in ["DIVIDEND", "BONUS", "SPLIT", "BUYBACK", "RIGHTS"]):
        return "CORP ACTION"
    if any(k in t for k in ["FINANCIAL RESULT", "AUDITED", "UNAUDITED", "QUARTER"]):
        return "RESULTS"
    return "FILING"

def fetch_bse_announcements(max_pages: int = 8):
    if not DB_PATH.exists():
        return
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS bse_alerts (
            id TEXT PRIMARY KEY,
            symbol TEXT,
            company TEXT,
            category TEXT,
            headline TEXT,
            dt_str TEXT
        )
    """)
    sym_rows = conn.execute("SELECT symbol, company_name FROM daily_stocks").fetchall()
    name_to_sym = {r[1].upper()[:18]: r[0] for r in sym_rows}
    valid_syms = {r[0] for r in sym_rows}

    saved = 0
    with BSE(download_folder="/tmp") as bse:
        for page in range(1, max_pages + 1):
            res = bse.announcements(page_no=page)
            rows = res.get("Table") or []
            if not rows:
                break
            for item in rows:
                comp = str(item.get("SLONGNAME") or "").strip()
                head = str(item.get("NEWSSUB") or item.get("HEADLINE") or "").strip()
                dt_str = str(item.get("DT_TM") or datetime.now().strftime("%Y-%m-%d"))[:16]
                nid = str(item.get("NEWSID") or f"{comp}_{dt_str}_{head[:20]}")
                sym = next((s for s in valid_syms if s == comp.upper().split()[0]), None)
                if not sym:
                    sym = name_to_sym.get(comp.upper()[:18], "")
                cat = classify_headline(head)
                conn.execute(
                    "INSERT OR REPLACE INTO bse_alerts VALUES (?, ?, ?, ?, ?, ?)",
                    (nid, sym, comp, cat, head, dt_str),
                )
                saved += 1
    conn.commit()
    conn.close()
    print(f"Saved {saved} BSE announcements into {DB_PATH}.")

if __name__ == "__main__":
    fetch_bse_announcements()
