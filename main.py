from pipeline.image_matcher import match_image_chart
import os, sqlite3, sys
from pathlib import Path
from nicegui import app, run, ui
from pipeline.chart_data import find_similar_charts, get_ohlcv_indicators
from pipeline.custom_ratios import load_custom_ratios, save_custom_ratio
from pipeline.fundamentals import get_company_vitals, get_note, save_note
from pipeline.screener_engine import PRESETS, run_screener_query

app.add_static_files("/static", "static")
DB_PATH = Path("data/vitals.db")

def make_bar(o: float, h: float, l: float, c: float):
    clr = "#22c55e" if c >= o else "#ef4444"
    return {
        "data": [{"y": [o, l, h, c], "type": "scatter", "mode": "lines", "line": {"color": clr, "width": 2.5}}],
        "layout": {"margin": {"l": 2, "r": 2, "t": 2, "b": 2}, "height": 28, "width": 72, "xaxis": {"visible": False}, "yaxis": {"visible": False}, "paper_bgcolor": "rgba(0,0,0,0)", "plot_bgcolor": "rgba(0,0,0,0)"},
        "config": {"displayModeBar": False, "staticPlot": True},
    }

def build_echart_opt(d: dict, overlays: list, osc: str) -> dict:
    series = [
        {"name": "Price", "type": "candlestick", "data": d["ohlc"], "xAxisIndex": 0, "yAxisIndex": 0,
         "itemStyle": {"color": "#22c55e", "color0": "#ef4444", "borderColor": "#22c55e", "borderColor0": "#ef4444"}},
        {"name": "Vol", "type": "bar", "data": d["vols"], "xAxisIndex": 1, "yAxisIndex": 1},
    ]
    ln = lambda name, key, clr, w=1.2, dash="solid": {"name": name, "type": "line", "data": d.get(key, []), "showSymbol": False, "lineStyle": {"width": w, "color": clr, "type": dash}, "xAxisIndex": 0, "yAxisIndex": 0}
    if "EMA" in overlays:
        series += [ln("EMA20", "ema20", "#38bdf8"), ln("EMA50", "ema50", "#f59e0b"), ln("EMA200", "ema200", "#f43f5e", 1.5)]
    if "SuperTrend" in overlays:
        series += [ln("ST Bull", "st_bull", "#22c55e", 1.7), ln("ST Bear", "st_bear", "#ef4444", 1.7)]
    if "Bollinger" in overlays:
        series += [ln("BB Up", "bb_up", "#818cf8", 1.0, "dashed"), ln("BB Lo", "bb_lo", "#818cf8", 1.0, "dashed")]
    if "Ichimoku" in overlays:
        series += [ln("Tenkan", "tenkan", "#22d3ee", 1.0), ln("Kijun", "kijun", "#fb7185", 1.0), ln("SpanA", "span_a", "#34d399", 0.9, "dotted"), ln("SpanB", "span_b", "#f87171", 0.9, "dotted")]
    if "VWAP" in overlays:
        series.append(ln("VWAP20", "vwap", "#eab308", 1.5))

    y_osc = {"scale": True, "splitLine": {"lineStyle": {"color": "#1e293b"}}, "axisLabel": {"color": "#94a3b8", "fontSize": 9}, "gridIndex": 2}
    if osc == "RSI":
        y_osc.update({"min": 0, "max": 100, "splitNumber": 2})
        series.append({"name": "RSI", "type": "line", "data": d["rsi"], "showSymbol": False, "lineStyle": {"width": 1.3, "color": "#a855f7"}, "xAxisIndex": 2, "yAxisIndex": 2})
    elif osc == "ADX":
        series += [
            {"name": "ADX", "type": "line", "data": d["adx"], "showSymbol": False, "lineStyle": {"width": 1.5, "color": "#facc15"}, "xAxisIndex": 2, "yAxisIndex": 2},
            {"name": "+DI", "type": "line", "data": d["pdi"], "showSymbol": False, "lineStyle": {"width": 1.0, "color": "#22c55e"}, "xAxisIndex": 2, "yAxisIndex": 2},
            {"name": "-DI", "type": "line", "data": d["ndi"], "showSymbol": False, "lineStyle": {"width": 1.0, "color": "#ef4444"}, "xAxisIndex": 2, "yAxisIndex": 2},
        ]
    elif osc == "OBV":
        series.append({"name": "OBV(L)", "type": "line", "data": d["obv"], "showSymbol": False, "lineStyle": {"width": 1.4, "color": "#38bdf8"}, "areaStyle": {"opacity": 0.12}, "xAxisIndex": 2, "yAxisIndex": 2})
    elif osc == "MACD":
        series += [
            {"name": "Hist", "type": "bar", "data": d["macd_hist"], "itemStyle": {"color": "#64748b"}, "xAxisIndex": 2, "yAxisIndex": 2},
            {"name": "MACD", "type": "line", "data": d["macd"], "showSymbol": False, "lineStyle": {"width": 1.3, "color": "#38bdf8"}, "xAxisIndex": 2, "yAxisIndex": 2},
            {"name": "Signal", "type": "line", "data": d["macd_sig"], "showSymbol": False, "lineStyle": {"width": 1.3, "color": "#f97316"}, "xAxisIndex": 2, "yAxisIndex": 2},
        ]
    return {
        "backgroundColor": "#020617",
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "cross"}},
        "legend": {"textStyle": {"color": "#94a3b8", "fontSize": 9}, "top": 0},
        "axisPointer": {"link": [{"xAxisIndex": "all"}]},
        "grid": [
            {"left": "13%", "right": "3%", "top": "12%", "height": "45%"},
            {"left": "13%", "right": "3%", "top": "60%", "height": "13%"},
            {"left": "13%", "right": "3%", "top": "76%", "height": "18%"},
        ],
        "xAxis": [
            {"type": "category", "data": d["dates"], "axisLabel": {"show": False}, "gridIndex": 0},
            {"type": "category", "data": d["dates"], "axisLabel": {"show": False}, "gridIndex": 1},
            {"type": "category", "data": d["dates"], "axisLabel": {"color": "#64748b", "fontSize": 9}, "gridIndex": 2},
        ],
        "yAxis": [
            {"scale": True, "splitLine": {"lineStyle": {"color": "#1e293b"}}, "axisLabel": {"color": "#94a3b8", "fontSize": 9}, "gridIndex": 0},
            {"splitNumber": 2, "axisLabel": {"show": False}, "splitLine": {"show": False}, "gridIndex": 1},
            y_osc,
        ],
        "dataZoom": [{"type": "inside", "xAxisIndex": [0, 1, 2], "start": 40, "end": 100}],
        "series": series,
    }

def render_table(title: str, block: dict):
    ui.label(title).classes("text-xs font-bold text-emerald-400 mt-2")
    cols, rows = block.get("cols", []), block.get("rows", [])
    if not cols or not rows:
        ui.label("No statement data available.").classes("text-xs text-slate-500 italic")
        return
    t_cols = [{"name": "metric", "label": "Item", "field": "metric", "align": "left"}] + [{"name": c, "label": c, "field": c, "align": "right"} for c in cols]
    ui.table(columns=t_cols, rows=rows, row_key="metric").props("dense flat dark bordered").classes("w-full text-xs")

def get_bse_news(symbol: str):
    if not DB_PATH.exists():
        return []
    conn = sqlite3.connect(DB_PATH)
    conn.execute("CREATE TABLE IF NOT EXISTS bse_alerts (id TEXT PRIMARY KEY, symbol TEXT, company TEXT, category TEXT, headline TEXT, dt_str TEXT)")
    rows = conn.execute("SELECT category, headline, dt_str FROM bse_alerts WHERE symbol = ? ORDER BY dt_str DESC LIMIT 10", (symbol,)).fetchall()
    conn.close()
    return rows

import yfinance as yf

def fetch_live_quote(symbol: str) -> dict:
    try:
        fi = yf.Ticker(f"{symbol}.NS").fast_info
        lp = fi.get("last_price") or fi.get("lastPrice")
        pc = fi.get("previous_close") or fi.get("previousClose")
        if lp and pc:
            chg = ((float(lp) - float(pc)) / float(pc)) * 100.0
            return {"price": round(float(lp), 2), "chg": round(chg, 2)}
    except Exception:
        pass
    return {}

@ui.page("/")
def index():
    ui.dark_mode().enable()
    ui.add_head_html('<link rel="manifest" href="/static/manifest.json"><link rel="apple-touch-icon" href="/static/icon.png">')
    st = {"mode": "Mid", "query": "", "ind": None, "view": "Cards"}

    with ui.left_drawer(value=False).classes("bg-slate-900 border-r border-slate-800 p-3") as l_draw:
        ui.label("INDUSTRY BREADTH").classes("text-xs font-bold text-slate-400 mb-2")
        d_list = ui.column().classes("w-full gap-1")
    with ui.right_drawer(value=False).classes("bg-slate-900 border-l border-slate-800 p-3 w-full") as r_draw:
        d_box = ui.column().classes("w-full gap-2")

    async def open_vitals(s: dict, refresh: bool = False):
        d_box.clear()
        r_draw.show()
        with d_box:
            ui.label(s["symbol"]).classes("font-mono text-xl font-bold text-sky-400")
            ui.spinner("dots", size="sm", color="emerald")
        try:
            data = await run.io_bound(get_company_vitals, s["symbol"], refresh)
            try:
                cd = await run.io_bound(get_ohlcv_indicators, s["symbol"])
            except Exception:
                cd = {}
        except Exception as err:
            d_box.clear()
            with d_box:
                ui.label(f"Error loading {s['symbol']}: {err}").classes("text-xs text-rose-400")
            return
        note = get_note(s["symbol"])
        d_box.clear()
        with d_box:
            with ui.row().classes("w-full justify-between items-center"):
                with ui.row().classes("items-center gap-2"):
                    ui.label(s["symbol"]).classes("font-mono text-xl font-bold text-sky-400")
                    live_lbl = ui.label(f"₹{s['close']} ({s['pct_change']:+.2f}%)").classes("font-mono text-xs text-slate-300")
                async def refresh_live():
                    live_lbl.set_text("Fetching...")
                    q = await run.io_bound(fetch_live_quote, s["symbol"])
                    if q:
                        clr = "text-emerald-400" if q["chg"] >= 0 else "text-rose-400"
                        live_lbl.classes(replace=f"font-mono text-xs font-bold {clr}")
                        live_lbl.set_text(f"₹{q['price']} ({q['chg']:+.2f}%) LIVE")
                    else:
                        live_lbl.set_text(f"₹{s['close']} (EOD)")
                        ui.notify("Intraday quote unavailable right now", color="warning")
                with ui.row().classes("items-center gap-2"):
                    ui.button("Live", icon="bolt", on_click=refresh_live).props("outline dense no-caps size=xs color=amber")
                    ui.link("Screener.in ↗", "https://" + "www.screener.in" + "/company/" + s["symbol"] + "/", new_tab=True).classes("text-xs font-bold text-emerald-400 border border-emerald-500/50 rounded px-2 py-1 no-underline")
                    ui.button(icon="sync", on_click=lambda: open_vitals(s, True)).props("flat dense size=sm color=grey")
                    ui.button(icon="close", on_click=r_draw.hide).props("flat dense")
            with ui.tabs().classes("w-full text-xs") as tabs:
                t1 = ui.tab("Vitals")
                tc = ui.tab("Chart")
                tsim = ui.tab("Similar")
                t2 = ui.tab("P&L")
                t3 = ui.tab("BS/CF")
                t4 = ui.tab("Thesis")
                t5 = ui.tab("News")
            with ui.tab_panels(tabs, value=t1).classes("w-full bg-transparent p-0"):
                with ui.tab_panel(t1).classes("p-1 gap-2"):
                    for k, sc in data["rings"].items():
                        ui.label(f"{k}: {sc}/100").classes("text-xs")
                        ui.linear_progress(value=sc / 100, show_value=False, color="emerald")
                    for k, v in data["summary"].items():
                        ui.label(f"{k}: {v}").classes("text-xs font-mono text-slate-300")
                with ui.tab_panel(tc).classes("p-1 gap-2"):
                    c_state = {"tf": "1D", "data": cd, "ov": ["EMA", "SuperTrend"], "osc": "RSI"}
                    chart_holder = ui.column().classes("w-full")
                    with ui.dialog().props("maximized") as fs_dlg, ui.card().classes("bg-slate-950 w-full h-full p-2 gap-1"):
                        with ui.row().classes("w-full justify-between items-center px-1"):
                            ui.label(f"{s['symbol']} · FULL CHART").classes("font-mono font-bold text-sky-400 text-sm")
                            ui.toggle(["1D", "1W", "1M", "3M", "6M"], value="1D", on_change=lambda e: switch_tf(e.value)).props("no-caps dense size=xs color=emerald")
                            ui.button(icon="close", on_click=fs_dlg.close).props("flat dense color=white")
                        with ui.row().classes("w-full items-center gap-1 flex-wrap px-1"):
                            ui.select(["EMA", "SuperTrend", "Bollinger", "Ichimoku", "VWAP"], multiple=True, value=["EMA", "SuperTrend"], label="Overlays",
                                      on_change=lambda e: (c_state.update({"ov": e.value}), draw_charts())).props("dense outlined dark use-chips options-dense").classes("flex-1 text-xs")
                            ui.toggle(["RSI", "ADX", "OBV", "MACD"], value="RSI",
                                      on_change=lambda e: (c_state.update({"osc": e.value}), draw_charts())).props("no-caps dense size=xs color=purple")
                        fs_holder = ui.column().classes("w-full flex-1")
                    def draw_charts():
                        chart_holder.clear()
                        fs_holder.clear()
                        d_cur = c_state["data"]
                        if not d_cur:
                            with chart_holder:
                                ui.label("No OHLCV data.").classes("text-xs text-slate-500")
                            return
                        opt = build_echart_opt(d_cur, c_state["ov"], c_state["osc"])
                        with chart_holder:
                            ui.echart(opt).classes("w-full").style("height: 420px")
                        with fs_holder:
                            ui.echart(opt).classes("w-full").style("height: calc(100vh - 140px)")
                    async def switch_tf(tf_val: str):
                        c_state["tf"] = tf_val
                        chart_holder.clear()
                        with chart_holder:
                            ui.spinner("dots", size="sm", color="emerald")
                        c_state["data"] = await run.io_bound(get_ohlcv_indicators, s["symbol"], tf_val)
                        draw_charts()
                    with ui.row().classes("w-full justify-between items-center"):
                        ui.toggle(["1D", "1W", "1M", "3M", "6M"], value="1D", on_change=lambda e: switch_tf(e.value)).props("no-caps dense size=xs color=emerald")
                        ui.button("Full Screen", icon="fullscreen", on_click=fs_dlg.open).props("outline dense no-caps size=xs color=sky")
                    with ui.row().classes("w-full items-center gap-1 flex-wrap"):
                        ui.select(["EMA", "SuperTrend", "Bollinger", "Ichimoku", "VWAP"], multiple=True, value=["EMA", "SuperTrend"], label="Overlays",
                                  on_change=lambda e: (c_state.update({"ov": e.value}), draw_charts())).props("dense outlined dark use-chips options-dense").classes("flex-1 text-xs")
                        ui.toggle(["RSI", "ADX", "OBV", "MACD"], value="RSI",
                                  on_change=lambda e: (c_state.update({"osc": e.value}), draw_charts())).props("no-caps dense size=xs color=purple")
                    draw_charts()
                with ui.tab_panel(tsim).classes("p-1 gap-2"):
                    sim_box = ui.column().classes("w-full gap-1.5")
                    def load_sim(win: int = 60):
                        sim_box.clear()
                        with sim_box:
                            matches = find_similar_charts(s["symbol"], win)
                            if not matches:
                                ui.label("No shape data available yet.").classes("text-xs text-slate-500")
                            for m in matches:
                                mc = ui.card().classes("w-full bg-slate-950 p-2 border border-slate-800 cursor-pointer")
                                mc.on("click", lambda _, x=m: open_vitals(x))
                                with mc:
                                    with ui.row().classes("w-full justify-between items-center"):
                                        ui.label(m["symbol"]).classes("font-mono font-bold text-sky-400 text-sm")
                                        ui.badge(f"{m['similarity']}% Match", color="emerald").props("dense")
                                    with ui.row().classes("w-full justify-between items-center mt-1"):
                                        ui.label(f"₹{m['close']} ({m['pct_change']:+.2f}%)").classes("font-mono text-xs text-slate-300")
                                        ui.label(m["industry"]).classes("text-xs text-slate-500 truncate w-36 text-right")
                    with ui.row().classes("w-full justify-between items-center"):
                        ui.label("PATTERN TWINS").classes("text-xs font-bold text-emerald-400")
                        ui.toggle({30: "30D Swing", 60: "60D Base"}, value=60, on_change=lambda e: load_sim(e.value)).props("no-caps dense size=xs color=emerald")
                    load_sim(60)
                with ui.tab_panel(t2).classes("p-1"):
                    render_table("QUARTERLY", data["quarterly"])
                    render_table("ANNUAL P&L", data["annual"])
                with ui.tab_panel(t3).classes("p-1"):
                    render_table("BALANCE SHEET", data["balance_sheet"])
                    render_table("CASH FLOW", data["cash_flow"])
                with ui.tab_panel(t4).classes("p-1 gap-2"):
                    h_in = ui.toggle(["Short", "Mid", "Long"], value=note["horizon"]).props("dense")
                    th_in = ui.textarea("Thesis", value=note["thesis"]).classes("w-full")
                    iv_in = ui.input("Invalidation Rule", value=note["invalidation"]).classes("w-full")
                    ui.button("Save", on_click=lambda: (save_note(s["symbol"], h_in.value, th_in.value, iv_in.value), ui.notify("Saved", color="positive")))
                with ui.tab_panel(t5).classes("p-1 gap-2"):
                    alerts = get_bse_news(s["symbol"])
                    if not alerts:
                        ui.label("No recent BSE filings matched.").classes("text-xs text-slate-500 italic")
                    for cat, hd, dt_s in alerts:
                        with ui.card().classes("w-full bg-slate-950 p-2 border border-slate-800"):
                            ui.badge(cat, color="amber").props("dense outline")
                            ui.label(hd).classes("text-xs text-slate-200 mt-1")

    with ui.header().classes("bg-slate-950 border-b border-slate-800 px-3 py-2 justify-between"):
        with ui.row().classes("items-center gap-2"):
            ui.button(icon="menu", on_click=l_draw.toggle).props("flat dense")
            ui.label("VITALS").classes("font-bold text-emerald-400")
        with ui.row().classes("items-center gap-1"):
            ui.toggle(["Short", "Mid", "Long"], value="Mid", on_change=lambda e: (st.update({"mode": e.value, "ind": None}), feed.refresh())).props("no-caps dense color=emerald")
            ui.button(icon="refresh", on_click=lambda: os.execv(sys.executable, [sys.executable] + sys.argv)).props("flat dense color=grey")

    with ui.column().classes("w-full p-3 gap-3 bg-slate-950 min-h-screen"):
        with ui.dialog() as r_dlg, ui.card().classes("bg-slate-900 border border-slate-700 w-80 p-4"):
            ui.label("CREATE CUSTOM RATIO").classes("text-xs font-bold text-emerald-400")
            r_name = ui.input("Name (e.g. EARNYIELD)").classes("w-full").props("dense outlined dark")
            r_form = ui.input("Formula (e.g. 100 / PE)").classes("w-full").props("dense outlined dark")
            r_filt = ui.input("Optional Screen (e.g. EARNYIELD > 5)").classes("w-full").props("dense outlined dark")
            with ui.row().classes("w-full justify-end gap-2 mt-2"):
                ui.button("Cancel", on_click=r_dlg.close).props("flat dense color=grey")
                ui.button("Save", on_click=lambda: (save_custom_ratio(r_name.value, r_form.value, r_filt.value), r_dlg.close(), ui.notify("Saved!", color="positive"), feed.refresh())).props("dense color=emerald")

        q_box = ui.input(placeholder="Query: CHG > 3 AND DELIV > 65 (or ticker)...", on_change=lambda e: (st.update({"query": e.value, "ind": None}), feed.refresh())).classes("w-full").props("dense outlined clearable")
        with ui.dialog() as scan_dlg, ui.card().classes("bg-slate-900 border border-slate-700 w-80 p-4 gap-2"):
            ui.label("AI CHART PATTERN FINDER").classes("text-xs font-bold text-emerald-400")
            win_sel = ui.toggle({30: "30D Swing", 60: "60D Base"}, value=60).props("no-caps dense size=xs color=emerald")
            scan_res = ui.column().classes("w-full gap-1.5 max-h-80 overflow-y-auto")
            async def on_chart_upload(e):
                scan_res.clear()
                with scan_res:
                    ui.spinner("dots", size="sm", color="emerald")
                    ui.label("Tracing pattern & scanning NSE stocks...").classes("text-xs text-slate-400")
                raw = await e.file.read()
                try:
                    hits = await run.io_bound(match_image_chart, raw, e.file.content_type or "image/png", win_sel.value)
                except Exception as err:
                    scan_res.clear()
                    with scan_res:
                        ui.label(str(err)).classes("text-xs text-rose-400")
                    return
                scan_res.clear()
                with scan_res:
                    if not hits:
                        ui.label("No close matches found.").classes("text-xs text-slate-400")
                    for m in hits:
                        mc = ui.card().classes("w-full bg-slate-950 p-2 border border-slate-800 cursor-pointer")
                        mc.on("click", lambda _, x=m: (scan_dlg.close(), open_vitals(x)))
                        with mc:
                            with ui.row().classes("w-full justify-between items-center"):
                                ui.label(m["symbol"]).classes("font-mono font-bold text-sky-400 text-xs")
                                ui.badge(f"{m['similarity']}% Match", color="emerald").props("dense")
                            ui.label(f"₹{m['close']} ({m['pct_change']:+.2f}%) · {m['industry']}").classes("text-xs text-slate-400 truncate")
            ui.upload(label="Upload Chart Screenshot", auto_upload=True, on_upload=on_chart_upload).props("accept=image/* flat dense color=emerald").classes("w-full")
            ui.button("Close", on_click=scan_dlg.close).props("flat dense color=grey").classes("self-end")

        with ui.row().classes("w-full items-center justify-between gap-1"):
            with ui.row().classes("gap-1 flex-wrap"):
                for label, formula in PRESETS.items():
                    ui.button(label, on_click=lambda _, f=formula: (q_box.set_value(f), st.update({"query": f, "ind": None}), feed.refresh())).props("outline dense size=xs color=emerald")
                for cr in load_custom_ratios():
                    if cr["filter"]:
                        ui.button(cr["name"], on_click=lambda _, f=cr["filter"]: (q_box.set_value(f), st.update({"query": f, "ind": None}), feed.refresh())).props("outline dense size=xs color=amber")
                ui.button("+ RATIO", on_click=r_dlg.open).props("dense size=xs color=sky")
                ui.button("SCAN CHART", icon="image_search", on_click=scan_dlg.open).props("dense size=xs color=purple")
            ui.toggle(["Cards", "Table"], value="Cards", on_change=lambda e: (st.update({"view": e.value}), feed.refresh())).props("no-caps dense size=sm color=sky")

        @ui.refreshable
        def feed():
            td, flat = run_screener_query(st["query"], st["mode"])
            grp = {}
            for r in flat:
                grp.setdefault(r["industry"], []).append(r)
            d_list.clear()
            with d_list:
                for ind, items in sorted(grp.items(), key=lambda x: len(x[1]), reverse=True):
                    r = ui.row().classes("w-full justify-between py-2 border-b border-slate-800")
                    r.on("click", lambda _, i=ind: (st.update({"ind": i}), l_draw.hide(), feed.refresh()))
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
            for ind, items in sorted(grp.items(), key=lambda x: len(x[1]), reverse=True):
                if st["ind"] and ind != st["ind"]:
                    continue
                with ui.expansion(f"{ind} · {len(items)}", value=True).classes("w-full bg-slate-900 border border-slate-800"):
                    for s in items[:15]:
                        c = ui.card().classes("w-full bg-slate-950 p-2.5 mb-2 cursor-pointer")
                        c.on("click", lambda _, x=s: open_vitals(x))
                        with c:
                            with ui.row().classes("w-full justify-between"):
                                ui.label(s["symbol"]).classes("font-mono font-bold text-sky-400")
                                ui.label(f"₹{s['close']} ({s['pct_change']:+.2f}%)").classes("font-mono text-sm text-emerald-400")
                            with ui.row().classes("w-full justify-between mt-1"):
                                ui.badge(f"Vital {s['vital_score']}/100", color="teal").props("outline dense")
                                ui.badge(s.get("bse_cat") or s["tag"], color="amber").props("outline dense")
                                ui.plotly(make_bar(s["open"], s["high"], s["low"], s["close"]))

        feed()

ui.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), reload=False, title="Vitals Screener", favicon="static/icon.png")
