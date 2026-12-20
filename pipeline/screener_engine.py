from pipeline.custom_ratios import eval_formula, load_custom_ratios
import json, re, sqlite3
from pathlib import Path

DB_PATH = Path("data/vitals.db")

FIELDS = {
    "PRICE": "d.close", "CMP": "d.close",
    "CHG": "d.pct_change", "CHANGE": "d.pct_change",
    "DELIV": "d.deliv_per", "DELIVERY": "d.deliv_per",
    "VOL": "d.volume", "VOLUME": "d.volume",
    "VITAL": "d.vital_score", "SCORE": "d.vital_score",
    "MCAP": "mcap", "PE": "pe", "PB": "pb",
    "ROE": "roe", "OPM": "opm", "DE": "de",
    "PROMOTER": "promoter",
}

PRESETS = {
    "High Delivery +3%": "CHG > 3 AND DELIV > 65 AND VOL > 50000",
    "Vitals Leaders": "VITAL >= 88 AND DELIV > 60",
    "Value & Quality": "PE > 0 AND PE < 25 AND ROE > 15 AND DE < 0.5",
    "Under ₹500 Swing": "PRICE < 500 AND CHG > 2.5 AND DELIV > 60",
}

RULE_RE = re.compile(
    r"^\s*([A-Z_]+)\s*(>=|<=|>|<|=)\s*(-?\d+(?:\.\d+)?)\s*$"
)

def parse_query(raw: str, extra_fields: dict = None):
    all_f = {**FIELDS, **(extra_fields or {})}
    txt = raw.strip().upper()
    if not any(op in txt for op in [">", "<", "="]):
        return None, []
    clauses, params = [], []
    for part in re.split(r"\s+AND\s+", txt):
        m = RULE_RE.match(part)
        if not m or m.group(1) not in all_f:
            return None, []
        clauses.append(f"{all_f[m.group(1)]} {m.group(2)} ?")
        params.append(float(m.group(3)))
    return " AND ".join(clauses), params

def _num(val: str):
    if not val or val == "-":
        return None
    cleaned = re.sub(r"[^0-9.\-]", "", str(val))
    try:
        return float(cleaned)
    except ValueError:
        return None

def run_screener_query(raw_query: str, mode: str):
    if not DB_PATH.exists():
        return "", []
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS fundamentals_cache (
            symbol TEXT PRIMARY KEY, updated_at TEXT, payload TEXT
        )
    """)
    rows = conn.execute("""
        SELECT d.*, f.payload, b.category AS bse_cat, b.headline AS bse_head FROM daily_stocks d
        LEFT JOIN fundamentals_cache f ON d.symbol = f.symbol LEFT JOIN (SELECT symbol, category, headline FROM bse_alerts WHERE symbol != '' GROUP BY symbol ORDER BY dt_str DESC) b ON d.symbol = b.symbol
    """).fetchall()
    conn.close()

    custom_list = load_custom_ratios()
    extra_f = {c['name']: c['name'].lower() for c in custom_list}
    enriched = []
    for r in rows:
        item = dict(r)
        s = json.loads(item.pop("payload") or "{}").get("summary", {})
        item["mcap"] = _num(s.get("Market Cap"))
        item["pe"] = _num(s.get("Stock P/E"))
        item["pb"] = _num(s.get("Price / Book"))
        item["roe"] = _num(s.get("ROE"))
        item["opm"] = _num(s.get("OPM"))
        item["de"] = _num(s.get("Debt / Equity"))
        prom = (s.get("Prom / Inst") or "").split("/")[0]
        item["promoter"] = _num(prom)
        env = {k: item.get(v.replace("d.", "")) for k, v in FIELDS.items()}
        for cr in custom_list:
            item[cr["name"].lower()] = eval_formula(cr["formula"], env)
        enriched.append(item)

    td = enriched[0]["trade_date"] if enriched else ""
    where_sql, params = parse_query(raw_query, extra_f)
    if where_sql:
        out = []
        for it in enriched:
            ok = True
            for cond, pval in zip(where_sql.split(" AND "), params):
                col, op, _ = cond.split()
                v = it.get(col.replace("d.", ""))
                if v is None:
                    ok = False; break
                if op == ">" and not (v > pval): ok = False
                elif op == "<" and not (v < pval): ok = False
                elif op == ">=" and not (v >= pval): ok = False
                elif op == "<=" and not (v <= pval): ok = False
                elif op == "=" and not (v == pval): ok = False
            if ok:
                out.append(it)
        return td, sorted(out, key=lambda x: x["vital_score"], reverse=True)[:120]

    q = raw_query.strip().upper()
    if q:
        q_ns = q.replace(" ", "")
        out = [x for x in enriched if q_ns in x["symbol"].replace(" ", "")
               or q_ns in x["company_name"].upper().replace(" ", "")
               or q in x["industry"].upper()]
    elif mode == "Short":
        out = [x for x in enriched if x["pct_change"] >= 2.0 and x["volume"] >= 50000]
    elif mode == "Mid":
        out = [x for x in enriched if x["pct_change"] >= 1.5 and x["deliv_per"] >= 55]
    else:
        out = [x for x in enriched if x["deliv_per"] >= 70 and x["volume"] >= 10000]
    return td, sorted(out, key=lambda x: x["vital_score"], reverse=True)[:120]
