import numpy as np
import pandas as pd
import yfinance as yf

TF_RULES = {"1D": None, "1W": "W-FRI", "1M": "ME", "3M": "QE", "6M": "2QE"}

def _supertrend(df: pd.DataFrame, period: int = 10, mult: float = 3.0):
    h, l, c = df["High"], df["Low"], df["Close"]
    tr = pd.concat([h - l, (h - c.shift(1)).abs(), (l - c.shift(1)).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / period, adjust=False).mean()
    hl2 = (h + l) / 2.0
    upper, lower, close = (hl2 + mult * atr).to_numpy(copy=True), (hl2 - mult * atr).to_numpy(copy=True), c.to_numpy(copy=True)
    st = np.full(len(df), np.nan)
    bull = True
    for i in range(1, len(df)):
        if close[i - 1] <= upper[i - 1]:
            upper[i] = min(upper[i], upper[i - 1])
        if close[i - 1] >= lower[i - 1]:
            lower[i] = max(lower[i], lower[i - 1])
        if bull and close[i] < lower[i]:
            bull = False
        elif not bull and close[i] > upper[i]:
            bull = True
        st[i] = lower[i] if bull else upper[i]
    return pd.Series(st, index=df.index)

def _adx(df: pd.DataFrame, period: int = 14):
    h, l, c = df["High"], df["Low"], df["Close"]
    up, dn = h.diff(), -l.diff()
    pdm, ndm = up.where((up > dn) & (up > 0), 0.0), dn.where((dn > up) & (dn > 0), 0.0)
    tr = pd.concat([h - l, (h - c.shift(1)).abs(), (l - c.shift(1)).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / period, adjust=False).mean().replace(0, np.nan)
    pdi = 100 * (pdm.ewm(alpha=1 / period, adjust=False).mean() / atr)
    ndi = 100 * (ndm.ewm(alpha=1 / period, adjust=False).mean() / atr)
    dx = 100 * ((pdi - ndi).abs() / (pdi + ndi).replace(0, np.nan))
    return dx.ewm(alpha=1 / period, adjust=False).mean(), pdi, ndi

def get_ohlcv_indicators(symbol: str, tf: str = "1D") -> dict:
    df = yf.Ticker(f"{symbol}.NS").history(period="2y")
    if df is None or df.empty:
        return {}
    rule = TF_RULES.get(tf)
    if rule:
        df = df.resample(rule).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna()
    if df.empty:
        return {}
    c, h, l, v = df["Close"], df["High"], df["Low"], df["Volume"]
    ema20, ema50, ema200 = c.ewm(span=20, min_periods=20).mean(), c.ewm(span=50, min_periods=50).mean(), c.ewm(span=200, min_periods=200).mean()
    st = _supertrend(df)
    bb_mid, bb_std = c.rolling(20).mean(), c.rolling(20).std()
    bb_up, bb_lo = bb_mid + 2 * bb_std, bb_mid - 2 * bb_std
    tenkan, kijun = (h.rolling(9).max() + l.rolling(9).min()) / 2, (h.rolling(26).max() + l.rolling(26).min()) / 2
    span_a, span_b = ((tenkan + kijun) / 2).shift(26), ((h.rolling(52).max() + l.rolling(52).min()) / 2).shift(26)
    vwap = (((h + l + c) / 3) * v).rolling(20).sum() / v.rolling(20).sum().replace(0, np.nan)
    delta = c.diff()
    rs = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean() / (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean().replace(0, pd.NA)
    rsi = 100 - (100 / (1 + rs))
    adx, pdi, ndi = _adx(df)
    obv = (np.sign(c.diff()).fillna(0) * v).cumsum() / 1e5
    macd = c.ewm(span=12).mean() - c.ewm(span=26).mean()
    macd_sig = macd.ewm(span=9).mean()
    macd_hist = macd - macd_sig
    df = df.tail(120)
    idx = df.index
    fmt = lambda s, d=2: [round(float(x), d) if pd.notna(x) else None for x in s.loc[idx]]
    return {
        "dates": [str(i)[:10] for i in idx],
        "ohlc": [[round(float(r["Open"]), 2), round(float(r["Close"]), 2), round(float(r["Low"]), 2), round(float(r["High"]), 2)] for _, r in df.iterrows()],
        "vols": [{"value": int(r["Volume"]), "itemStyle": {"color": "#22c55e" if r["Close"] >= r["Open"] else "#ef4444"}} for _, r in df.iterrows()],
        "ema20": fmt(ema20), "ema50": fmt(ema50), "ema200": fmt(ema200),
        "st": fmt(st), "st_bull": fmt(st.where(c >= st)), "st_bear": fmt(st.where(c < st)), "bb_up": fmt(bb_up), "bb_lo": fmt(bb_lo),
        "tenkan": fmt(tenkan), "kijun": fmt(kijun), "span_a": fmt(span_a), "span_b": fmt(span_b),
        "vwap": fmt(vwap), "rsi": fmt(rsi, 1),
        "adx": fmt(adx, 1), "pdi": fmt(pdi, 1), "ndi": fmt(ndi, 1),
        "obv": fmt(obv, 2), "macd": fmt(macd, 2), "macd_sig": fmt(macd_sig, 2), "macd_hist": fmt(macd_hist, 2),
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
