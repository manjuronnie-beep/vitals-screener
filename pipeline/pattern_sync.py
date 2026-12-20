import json, sqlite3
from pathlib import Path
import numpy as np
import yfinance as yf

DB_PATH = Path("data/vitals.db")

def _norm(arr: np.ndarray) -> list[float]:
    lo, hi = float(arr.min()), float(arr.max())
    if hi - lo < 1e-9:
        return [0.5] * len(arr)
    return [round(float((v - lo) / (hi - lo)), 4) for v in arr]

def build_price_shapes(max_symbols: int = 600):
    if not DB_PATH.exists():
        return
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS price_shapes (
            symbol TEXT PRIMARY KEY,
            s30 TEXT,
            s60 TEXT
        )
    """)
    syms = [r[0] for r in conn.execute(
        "SELECT symbol FROM daily_stocks ORDER BY volume DESC LIMIT ?", (max_symbols,)
    ).fetchall()]

    saved = 0
    for i in range(0, len(syms), 100):
        batch = syms[i:i + 100]
        tickers = [f"{s}.NS" for s in batch]
        df = yf.download(tickers, period="4mo", group_by="ticker", progress=False, threads=True)
        for s in batch:
            try:
                closes = df[f"{s}.NS"]["Close"].dropna().to_numpy(dtype=float)
                if len(closes) >= 60:
                    conn.execute(
                        "INSERT OR REPLACE INTO price_shapes VALUES (?, ?, ?)",
                        (s, json.dumps(_norm(closes[-30:])), json.dumps(_norm(closes[-60:]))),
                    )
                    saved += 1
            except Exception:
                continue
        conn.commit()
    conn.close()
    print(f"Saved {saved} normalized 30D/60D chart shapes.")

if __name__ == "__main__":
    build_price_shapes()
