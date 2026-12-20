import ast, operator, sqlite3
from pathlib import Path

DB_PATH = Path("data/vitals.db")
OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub,
    ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.USub: operator.neg,
}

def _eval_node(node, env: dict):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name):
        val = env.get(node.id.upper())
        if val is None:
            raise ValueError("Missing variable")
        return float(val)
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        right = _eval_node(node.right, env)
        if isinstance(node.op, ast.Div) and right == 0:
            raise ZeroDivisionError()
        return OPS[type(node.op)](_eval_node(node.left, env), right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
        return OPS[type(node.op)](_eval_node(node.operand, env))
    raise ValueError("Unsupported syntax")

def eval_formula(expr: str, env: dict):
    try:
        tree = ast.parse(expr.strip(), mode="eval")
        return round(_eval_node(tree.body, env), 2)
    except Exception:
        return None

def load_custom_ratios() -> list[dict]:
    if not DB_PATH.exists():
        return []
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS custom_ratios (
            name TEXT PRIMARY KEY,
            formula TEXT,
            preset_filter TEXT
        )
    """)
    rows = conn.execute("SELECT name, formula, preset_filter FROM custom_ratios").fetchall()
    conn.close()
    return [{"name": r[0], "formula": r[1], "filter": r[2]} for r in rows]

def save_custom_ratio(name: str, formula: str, preset_filter: str = ""):
    clean_name = "".join(c for c in name.upper() if c.isalnum() or c == "_")
    if not clean_name or not formula.strip():
        return False
    conn = sqlite3.connect(DB_PATH)
    load_custom_ratios()
    conn.execute(
        "INSERT OR REPLACE INTO custom_ratios VALUES (?, ?, ?)",
        (clean_name, formula.strip().upper(), preset_filter.strip().upper()),
    )
    conn.commit()
    conn.close()
    return True
