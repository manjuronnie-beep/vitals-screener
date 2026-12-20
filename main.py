from pipeline.chart_data import get_ohlcv_indicators
from pipeline.custom_ratios import load_custom_ratios, save_custom_ratio
import os, sqlite3, sys
from pathlib import Path
from nicegui import app, run, ui
app.add_static_files("/static", "static")
from pipeline.screener_engine import PRESETS, run_screener_query
from pipeline.fundamentals import (
    get_company_vitals, get_note, save_note
)

DB_PATH = Path("data/vitals.db")

def load_grouped_stocks(mode: str, query: str):
    if not DB_PATH.exists():
        return "", {}
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    if query:
        q = f"%{query}%"
        sql = ("SELECT * FROM daily_stocks WHERE "
               "symbol LIKE ? OR company_name LIKE ? "
               "OR industry LIKE ? OR tag LIKE ? "
               "ORDER BY vital_score DESC LIMIT 120")
        rows = conn.execute(sql, (q, q, q, q)).fetchall()
    elif mode == "Short":
        sql = ("SELECT * FROM daily_stocks WHERE "
               "pct_change >= 2.0 AND volume >= 50000 "
               "ORDER BY pct_change DESC LIMIT 100")
        rows = conn.execute(sql).fetchall()
    elif mode == "Mid":
        sql = ("SELECT * FROM daily_stocks WHERE "
               "pct_change >= 1.5 AND deliv_per >= 55 "
               "ORDER BY vital_score DESC LIMIT 100")
        rows = conn.execute(sql).fetchall()
    else:
        sql = ("SELECT * FROM daily_stocks WHERE "
               "deliv_per >= 70 AND volume >= 10000 "
               "ORDER BY deliv_per DESC LIMIT 100")
        rows = conn.execute(sql).fetchall()
    td = rows[0]["trade_date"] if rows else ""
    grp = {}
    for r in rows:
        grp.setdefault(r["industry"], []).append(dict(r))
    conn.close()
    return td, grp

def make_bar(o: float, h: float, l: float, c: float):
    clr = "#22c55e" if c >= o else "#ef4444"
    return {
        "data": [{"y": [o, l, h, c], "type": "scatter",
                  "mode": "lines",
                  "line": {"color": clr, "width": 2.5}}],
        "layout": {
            "margin": {"l": 2, "r": 2, "t": 2, "b": 2},
            "height": 28, "width": 72,
            "xaxis": {"visible": False},
            "yaxis": {"visible": False},
            "paper_bgcolor": "rgba(0,0,0,0)",
            "plot_bgcolor": "rgba(0,0,0,0)",
        },
        "config": {"displayModeBar": False,
                   "staticPlot": True},
    }

def render_table(title: str, block: dict):
    ui.label(title).classes(
        "text-xs font-bold text-emerald-400 mt-2")
    cols = block.get("cols", [])
    rows = block.get("rows", [])
    if not cols or not rows:
        ui.label("No data available.").classes(
            "text-xs text-slate-500 italic")
        return
    t_cols = [{"name": "metric", "label": "Item",
               "field": "metric", "align": "left"}]
    for c in cols:
        t_cols.append({"name": c, "label": c,
                       "field": c, "align": "right"})
    ui.table(columns=t_cols, rows=rows,
             row_key="metric").props(
        "dense flat dark bordered").classes("w-full text-xs")

def get_bse_news(symbol: str):
    if not DB_PATH.exists():
        return []
    conn = sqlite3.connect(DB_PATH)
    conn.execute("CREATE TABLE IF NOT EXISTS bse_alerts (id TEXT PRIMARY KEY, symbol TEXT, company TEXT, category TEXT, headline TEXT, dt_str TEXT)")
    rows = conn.execute("SELECT category, headline, dt_str FROM bse_alerts WHERE symbol = ? ORDER BY dt_str DESC LIMIT 10", (symbol,)).fetchall()
    conn.close()
    return rows

def build_echart_opt(d: dict) -> dict:
    return {
        "backgroundColor": "#020617",
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "cross"}},
        "legend": {"data": ["Price", "EMA20", "EMA50", "RSI"], "textStyle": {"color": "#94a3b8", "fontSize": 10}, "top": 0},
        "axisPointer": {"link": [{"xAxisIndex": "all"}]},
        "grid": [
            {"left": "12%", "right": "4%", "top": "12%", "height": "44%"},
            {"left": "12%", "right": "4%", "top": "60%", "height": "14%"},
            {"left": "12%", "right": "4%", "top": "78%", "height": "16%"},
        ],
        "xAxis": [
            {"type": "category", "data": d["dates"], "axisLabel": {"show": False}, "gridIndex": 0},
            {"type": "category", "data": d["dates"], "axisLabel": {"show": False}, "gridIndex": 1},
            {"type": "category", "data": d["dates"], "axisLabel": {"color": "#64748b", "fontSize": 9}, "gridIndex": 2},
        ],
        "yAxis": [
            {"scale": True, "splitLine": {"lineStyle": {"color": "#1e293b"}}, "axisLabel": {"color": "#94a3b8", "fontSize": 9}, "gridIndex": 0},
            {"splitNumber": 2, "axisLabel": {"show": False}, "splitLine": {"show": False}, "gridIndex": 1},
            {"min": 0, "max": 100, "splitNumber": 2, "axisLabel": {"color": "#94a3b8", "fontSize": 9}, "splitLine": {"lineStyle": {"color": "#1e293b"}}, "gridIndex": 2},
        ],
        "dataZoom": [{"type": "inside", "xAxisIndex": [0, 1, 2], "start": 45, "end": 100}],
        "series": [
            {"name": "Price", "type": "candlestick", "data": d["ohlc"], "xAxisIndex": 0, "yAxisIndex": 0,
             "itemStyle": {"color": "#22c55e", "color0": "#ef4444", "borderColor": "#22c55e", "borderColor0": "#ef4444"}},
            {"name": "EMA20", "type": "line", "data": d["ema20"], "showSymbol": False, "lineStyle": {"width": 1.3, "color": "#38bdf8"}, "xAxisIndex": 0, "yAxisIndex": 0},
            {"name": "EMA50", "type": "line", "data": d["ema50"], "showSymbol": False, "lineStyle": {"width": 1.3, "color": "#f59e0b"}, "xAxisIndex": 0, "yAxisIndex": 0},
            {"name": "Vol", "type": "bar", "data": d["vols"], "xAxisIndex": 1, "yAxisIndex": 1},
            {"name": "RSI", "type": "line", "data": d["rsi"], "showSymbol": False, "lineStyle": {"width": 1.3, "color": "#a855f7"}, "xAxisIndex": 2, "yAxisIndex": 2},
        ],
    }

@ui.page("/")
def index():
    ui.dark_mode().enable()
    ui.add_head_html("<link rel=\"manifest\" href=\"/static/manifest.json\"><link rel=\"apple-touch-icon\" href=\"/static/icon.png\">")
    st = {"mode": "Mid", "query": "", "ind": None, "view": "Cards"}
    with ui.left_drawer(value=False).classes(
        "bg-slate-900 border-r border-slate-800 p-3"
    ) as l_draw:
        ui.label("INDUSTRY BREADTH").classes(
            "text-xs font-bold text-slate-400 mb-2")
        d_list = ui.column().classes("w-full gap-1")
    with ui.right_drawer(value=False).classes(
        "bg-slate-900 border-l border-slate-800 p-3 w-full"
    ) as r_draw:
        d_box = ui.column().classes("w-full gap-2")

    async def open_vitals(s: dict, refresh: bool = False):
        d_box.clear()
        r_draw.show()
        with d_box:
            ui.label(s["symbol"]).classes(
                "font-mono text-xl font-bold text-sky-400")
            ui.spinner("dots", size="sm", color="emerald")
        data = await run.io_bound(
            get_company_vitals, s["symbol"], refresh)
        note = get_note(s["symbol"])
        d_box.clear()
        with d_box:
            with ui.row().classes(
                "w-full justify-between items-center"):
                ui.label(s["symbol"]).classes(
                    "font-mono text-xl font-bold text-sky-400")
                with ui.row().classes("gap-1"):
                    ui.link("Screener", f"https://screener.in{s['symbol']}/", new_tab=True).classes("text-xs text-emerald-400 underline")
                    ui.link("BSE", f"https://bseindia.com{s['symbol'].lower()}/", new_tab=True).classes("text-xs text-amber-400 underline")
                                    with ui.row().classes("items-center gap-1"):
                    ui.button(
                        "Open on Screener.in",
                        icon="open_in_new",
                        on_click=lambda _, sym=s["symbol"]: ui.navigate.to(
                            f"https://screener.in{sym}/",
                            new_tab=True,
                        ),
                    ).props("outline dense no-caps size=sm color=emerald")
                    ui.button(icon="close", on_click=r_draw.hide).props("flat dense")
            with ui.tabs().classes("w-full text-xs") as tabs:
                t1 = ui.tab("Vitals")
                tc = ui.tab("Chart")
                t2 = ui.tab("P&L")
                t3 = ui.tab("BS/CF")
                t4 = ui.tab("Thesis")
                t5 = ui.tab("News")
            with ui.tab_panels(tabs, value=t1).classes(
                "w-full bg-transparent p-0"):
                with ui.tab_panel(tc).classes("p-1"):
                    cd = get_ohlcv_indicators(s["symbol"])
                    if cd:
                        ui.echart(build_echart_opt(cd)).classes("w-full h-96")
                    else:
                        ui.label("No OHLCV history available.").classes("text-xs text-slate-500")
                with ui.tab_panel(t1).classes("p-1 gap-2"):
                    for k, sc in data["rings"].items():
                        ui.label(f"{k}: {sc}/100").classes("text-xs")
                        ui.linear_progress(
                            value=sc / 100, show_value=False,
                            color="emerald")
                    for k, v in data["summary"].items():
                        ui.label(f"{k}: {v}").classes(
                            "text-xs font-mono text-slate-300")
                with ui.tab_panel(t2).classes("p-1"):
                    render_table("QUARTERLY", data["quarterly"])
                    render_table("ANNUAL P&L", data["annual"])
                with ui.tab_panel(t3).classes("p-1"):
                    render_table("BALANCE SHEET", data["balance_sheet"])
                    render_table("CASH FLOW", data["cash_flow"])
                with ui.tab_panel(t5).classes("p-1 gap-2"):
                    ui.label("RECENT BSE FILINGS").classes("text-xs font-bold text-amber-400")
                    alerts = get_bse_news(s["symbol"])
                    if not alerts:
                        ui.label("No recent BSE filings matched for this ticker.").classes("text-xs text-slate-500 italic")
                    for cat, hd, dt_s in alerts:
                        with ui.card().classes("w-full bg-slate-950 p-2 border border-slate-800"):
                            with ui.row().classes("w-full justify-between items-center"):
                                ui.badge(cat, color="amber").props("dense outline")
                                ui.label(dt_s).classes("text-xs font-mono text-slate-500")
                            ui.label(hd).classes("text-xs text-slate-200 mt-1")
                with ui.tab_panel(t4).classes("p-1 gap-2"):
                    h_in = ui.toggle(["Short", "Mid", "Long"],
                                     value=note["horizon"]).props("dense")
                    th_in = ui.textarea("Thesis",
                        value=note["thesis"]).classes("w-full")
                    iv_in = ui.input("Invalidation Rule",
                        value=note["invalidation"]).classes("w-full")
                    ui.button("Save", on_click=lambda: (
                        save_note(s["symbol"], h_in.value,
                                  th_in.value, iv_in.value),
                        ui.notify("Saved", color="positive")))

    with ui.header().classes(
        "bg-slate-950 border-b border-slate-800 px-3 py-2 justify-between"):
        with ui.row().classes("items-center gap-2"):
            ui.button(icon="menu",
                      on_click=l_draw.toggle).props("flat dense")
            ui.label("VITALS").classes("font-bold text-emerald-400")
        with ui.row().classes("items-center gap-1"):
            ui.toggle(["Short", "Mid", "Long"], value="Mid",
                on_change=lambda e: (
                    st.update({"mode": e.value, "ind": None}),
                    feed.refresh())).props("no-caps dense color=emerald")
            ui.button(icon="refresh", on_click=lambda: os.execv(
                sys.executable, [sys.executable] + sys.argv)
            ).props("flat dense color=grey")

    with ui.column().classes("w-full p-3 gap-3 bg-slate-950 min-h-screen"):
        q_box = ui.input(
            placeholder="Query: CHG > 3 AND DELIV > 65 (or ticker)...",
            on_change=lambda e: (
                st.update({"query": e.value, "ind": None}),
                feed.refresh())).classes("w-full").props("dense outlined clearable")
        with ui.dialog() as r_dlg, ui.card().classes("bg-slate-900 border border-slate-700 w-80 p-4"):
            ui.label("CREATE CUSTOM RATIO").classes("text-xs font-bold text-emerald-400")
            r_name = ui.input("Name (e.g. EARNYIELD)").classes("w-full").props("dense outlined dark")
            r_form = ui.input("Formula (e.g. 100 / PE)").classes("w-full").props("dense outlined dark")
            r_filt = ui.input("Optional Screen (e.g. EARNYIELD > 5)").classes("w-full").props("dense outlined dark")
            ui.label("Vars: PRICE, CHG, DELIV, VOL, VITAL, MCAP, PE, ROE, OPM, DE").classes("text-xs text-slate-400")
            with ui.row().classes("w-full justify-end gap-2 mt-2"):
                ui.button("Cancel", on_click=r_dlg.close).props("flat dense color=grey")
                ui.button("Save", on_click=lambda: (
                    save_custom_ratio(r_name.value, r_form.value, r_filt.value),
                    r_dlg.close(), ui.notify("Custom ratio saved!", color="positive"), feed.refresh()
                )).props("dense color=emerald")

        with ui.row().classes("w-full items-center justify-between gap-1"):
            with ui.row().classes("gap-1 flex-wrap"):
                for label, formula in PRESETS.items():
                    ui.button(label, on_click=lambda _, f=formula: (
                        q_box.set_value(f),
                        st.update({"query": f, "ind": None}),
                        feed.refresh())).props("outline dense size=xs color=emerald")
                for cr in load_custom_ratios():
                    if cr["filter"]:
                        ui.button(cr["name"], on_click=lambda _, f=cr["filter"]: (
                            q_box.set_value(f), st.update({"query": f, "ind": None}), feed.refresh()
                        )).props("outline dense size=xs color=amber")
                ui.button("+ RATIO", on_click=r_dlg.open).props("dense size=xs color=sky")
            ui.toggle(["Cards", "Table"], value="Cards",
                on_change=lambda e: (st.update({"view": e.value}), feed.refresh())
            ).props("no-caps dense size=sm color=sky")

        @ui.refreshable
        def feed():
            td, flat = run_screener_query(st["query"], st["mode"])
            grp = {}
            for r in flat:
                grp.setdefault(r["industry"], []).append(r)
            d_list.clear()
            with d_list:
                for ind, items in sorted(
                    grp.items(), key=lambda x: len(x[1]), reverse=True):
                    r = ui.row().classes(
                        "w-full justify-between py-2 border-b border-slate-800")
                    r.on("click", lambda _, i=ind: (
                        st.update({"ind": i}), l_draw.hide(), feed.refresh()))
                    with r:
                        ui.label(ind).classes("text-xs truncate w-44")
                        ui.badge(str(len(items)), color="emerald")
            ui.label(f"NSE EOD · {td} · {len(flat)} matches").classes("text-xs text-slate-400")
            if st["view"] == "Table":
                cols = [
                    {"name": "symbol", "label": "Stock", "field": "symbol", "align": "left", "sortable": True},
                    {"name": "close", "label": "CMP", "field": "close", "sortable": True},
                    {"name": "pct_change", "label": "Chg%", "field": "pct_change", "sortable": True},
                    {"name": "deliv_per", "label": "Deliv%", "field": "deliv_per", "sortable": True},
                    {"name": "pe", "label": "P/E", "field": "pe", "sortable": True},
                    {"name": "roe", "label": "ROE%", "field": "roe", "sortable": True},
                    {"name": "vital_score", "label": "Vital", "field": "vital_score", "sortable": True},
                ]
                tbl = ui.table(columns=cols, rows=flat, row_key="symbol", pagination=15).props("dense flat dark bordered").classes("w-full text-xs")
                tbl.on("rowClick", lambda e: open_vitals(e.args[1]))
                return
            for ind, items in sorted(
                grp.items(), key=lambda x: len(x[1]), reverse=True):
                if st["ind"] and ind != st["ind"]:
                    continue
                with ui.expansion(f"{ind} · {len(items)}", value=True).classes(
                    "w-full bg-slate-900 border border-slate-800"):
                    for s in items[:15]:
                        c = ui.card().classes(
                            "w-full bg-slate-950 p-2.5 mb-2 cursor-pointer")
                        c.on("click", lambda _, x=s: open_vitals(x))
                        with c:
                            with ui.row().classes("w-full justify-between"):
                                ui.label(s["symbol"]).classes(
                                    "font-mono font-bold text-sky-400")
                                ui.label(
                                    f"₹{s['close']} ({s['pct_change']:+.2f}%)"
                                ).classes("font-mono text-sm text-emerald-400")
                            with ui.row().classes("w-full justify-between mt-1"):
                                ui.badge(f"Vital {s['vital_score']}/100",
                                         color="teal").props("outline dense")
                                ui.badge(s.get("bse_cat") or s["tag"], color="amber").props("outline dense")
                                ui.plotly(make_bar(
                                    s["open"], s["high"], s["low"], s["close"]))

        feed()

ui.run(host="0.0.0.0", port=8080, reload=False, title="Vitals Screener", favicon="static/icon.png")
