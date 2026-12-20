import json, os, sqlite3
from pathlib import Path
import numpy as np
from google import genai
from google.genai import types

DB_PATH = Path("data/vitals.db")

def extract_curve_from_image(img_bytes: bytes, mime: str = "image/png", points: int = 60) -> list[float]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Set GEMINI_API_KEY in Render Environment first.")
    client = genai.Client(api_key=api_key)
    prompt = (
        f"Extract the main stock price trend from left to right into exactly {points} "
        "evenly spaced numbers normalized between 0.0 (lowest price in chart) and 1.0 (highest price). "
        "Ignore volume bars, RSI/MACD sub-panes, and moving average lines—trace only the main price candles/line. "
        "Return ONLY a JSON array of floats."
    )
    resp = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=[types.Part.from_bytes(data=img_bytes, mime_type=mime), prompt],
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.1),
    )
    vec = np.array([float(x) for x in json.loads(resp.text)], dtype=float)
    if len(vec) != points:
        vec = np.interp(np.linspace(0, 1, points), np.linspace(0, 1, len(vec)), vec)
    return vec.tolist()

def match_image_chart(img_bytes: bytes, mime: str = "image/png", window: int = 60, top_k: int = 12) -> list[dict]:
    curve = extract_curve_from_image(img_bytes, mime, window)
    target = np.array(curve, dtype=float)
    t_norm = target - target.mean()
    t_denom = np.linalg.norm(t_norm)
    if t_denom < 1e-9 or not DB_PATH.exists():
        return []
    col = "s30" if window == 30 else "s60"
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute(f"""
        SELECT p.symbol, p.{col}, d.company_name, d.industry, d.close, d.pct_change, d.vital_score, d.tag, d.open, d.high, d.low
        FROM price_shapes p JOIN daily_stocks d ON p.symbol = d.symbol
    """).fetchall()
    conn.close()
    matches = []
    for r in rows:
        if not r[1]:
            continue
        cand = np.array(json.loads(r[1]), dtype=float)
        c_norm = cand - cand.mean()
        c_denom = np.linalg.norm(c_norm)
        if len(cand) == window and c_denom > 1e-9:
            sim = round(max(0.0, float(np.dot(t_norm, c_norm) / (t_denom * c_denom))) * 100, 1)
            matches.append({"symbol": r[0], "similarity": sim, "company_name": r[2], "industry": r[3], "close": r[4], "pct_change": r[5], "vital_score": r[6], "tag": r[7], "open": r[8], "high": r[9], "low": r[10]})
    return sorted(matches, key=lambda x: x["similarity"], reverse=True)[:top_k]
