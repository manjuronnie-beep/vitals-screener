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
