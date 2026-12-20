import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
from pipeline.fundamentals import _init_tables, get_company_vitals

DB_PATH = Path("data/vitals.db")

def run_batch(limit: int = 80):
    if not DB_PATH.exists():
        return
    conn = sqlite3.connect(DB_PATH)
    _init_tables(conn)
    cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    rows = conn.execute(
        """
        SELECT d.symbol FROM daily_stocks d
        LEFT JOIN fundamentals_cache f ON d.symbol = f.symbol
        WHERE f.symbol IS NULL OR f.updated_at < ?
        ORDER BY d.volume DESC LIMIT ?
        """,
        (cutoff, limit),
    ).fetchall()
    conn.close()

    print(f"Pre-caching fundamentals for {len(rows)} stocks...")
    ok = 0
    for (sym,) in rows:
        try:
            get_company_vitals(sym, force_refresh=True)
            ok += 1
        except Exception as e:
            print(f"Skip {sym}: {e}")
        time.sleep(0.6)
    print(f"Cached {ok}/{len(rows)} company fundamentals.")

if __name__ == "__main__":
    run_batch()
