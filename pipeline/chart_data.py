import pandas as pd
import yfinance as yf

def get_ohlcv_indicators(symbol: str, period: str = "6mo") -> dict:
    df = yf.Ticker(f"{symbol}.NS").history(period=period)
    if df is None or df.empty:
        return {}
    df = df.tail(120).copy()
    dates = [str(idx)[:10] for idx in df.index]

    # ECharts candlestick expects [open, close, low, high]
    ohlc = [
        [round(float(r["Open"]), 2), round(float(r["Close"]), 2),
         round(float(r["Low"]), 2), round(float(r["High"]), 2)]
        for _, r in df.iterrows()
    ]
    vols = [
        {"value": int(r["Volume"]),
         "itemStyle": {"color": "#22c55e" if r["Close"] >= r["Open"] else "#ef4444"}}
        for _, r in df.iterrows()
    ]

    ema20 = [round(v, 2) for v in df["Close"].ewm(span=20).mean()]
    ema50 = [round(v, 2) for v in df["Close"].ewm(span=50).mean()]

    # Wilder-smoothed RSI (14)
    delta = df["Close"].diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, pd.NA)
    rsi = [round(float(v), 1) if pd.notna(v) else 50.0 for v in (100 - (100 / (1 + rs)))]

    return {
        "dates": dates, "ohlc": ohlc, "vols": vols,
        "ema20": ema20, "ema50": ema50, "rsi": rsi,
    }

import json, sqlite3
from pathlib import Path
import numpy as np

DB_PATH = Path("data/vitals.db")

def find_similar_charts(symbol: str, window: int = 60, top_k: int = 12) -> list[dict]:
    if not DB_PATH.exists():
        return []
    col = "s30" if window == 30 else "s60"
    conn = sqlite3.connect(DB_PATH)
    conn.execute("CREATE TABLE IF NOT EXISTS price_shapes (symbol TEXT PRIMARY KEY, s30 TEXT, s60 TEXT)")
    rows = conn.execute(f"""
        SELECT p.symbol, p.{col}, d.company_name, d.industry, d.close, d.pct_change, d.vital_score, d.tag, d.open, d.high, d.low
        FROM price_shapes p JOIN daily_stocks d ON p.symbol = d.symbol
    """).fetchall()
    conn.close()

    shape_map = {r[0]: np.array(json.loads(r[1]), dtype=float) for r in rows if r[1]}
    target = shape_map.get(symbol)
    if target is None:
        hist = yf.Ticker(f"{symbol}.NS").history(period="4mo")["Close"].dropna().to_numpy(dtype=float)
        if len(hist) < window:
            return []
        seg = hist[-window:]
        target = (seg - seg.min()) / max(1e-9, (seg.max() - seg.min()))

    t_norm = target - target.mean()
    t_denom = np.linalg.norm(t_norm)
    if t_denom < 1e-9:
        return []

    matches = []
    for r in rows:
        sym = r[0]
        if sym == symbol or sym not in shape_map:
            continue
        cand = shape_map[sym]
        if len(cand) != len(target):
            continue
        c_norm = cand - cand.mean()
        c_denom = np.linalg.norm(c_norm)
        if c_denom < 1e-9:
            continue
        corr = float(np.dot(t_norm, c_norm) / (t_denom * c_denom))
        sim_pct = round(max(0.0, corr) * 100, 1)
        matches.append({
            "symbol": sym, "similarity": sim_pct, "company_name": r[2],
            "industry": r[3], "close": r[4], "pct_change": r[5],
            "vital_score": r[6], "tag": r[7], "open": r[8], "high": r[9], "low": r[10],
        })
    return sorted(matches, key=lambda x: x["similarity"], reverse=True)[:top_k]
