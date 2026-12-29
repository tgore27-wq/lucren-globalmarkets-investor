"""Page-1 data sections: the Markets at a Glance strip and the Index Scoreboard.

Both read the same `prices` dict the detail tables use, so page 1 always
matches the rest of the report. Open-report futures are the one exception:
their level is live, while Week and YTD stay the index's prior-session values.
"""

GLANCE_ITEMS = [
    ("5Y", "5Y Yield", "yield"),
    ("10Y", "10Y Yield", "yield"),
    ("Oil", "WTI Crude Oil", "price"),
    ("Gold", "Gold (XAU)", "price"),
    ("Silver", "Silver (XAG)", "price"),
    ("Bitcoin", "Bitcoin (BTC)", "price"),
    ("Ethereum", "Ethereum (ETH)", "price"),
    ("VIX", "VIX", "level"),
    ("Dollar (DXY)", "DXY", "level"),
]

FUTURES = {"ES=F": "S&P 500", "NQ=F": "Nasdaq", "YM=F": "Dow Jones", "RTY=F": "Russell 2000"}

DASH = "—"


def _pct(v):
    return DASH if v is None else f"{'+' if v >= 0 else ''}{v:.2f}%"


def _value(v, kind):
    if v is None:
        return DASH
    if kind == "yield":
        return f"{v:.2f}%"
    if kind == "price":
        return f"${v:,.0f}" if v >= 1000 else f"${v:,.2f}"
    return f"{v:,.2f}"


def glance_section(prices, as_of_label, pct_key="daily"):
    """pct_key "weekly" for the Weekly report (matches its tables)."""
    head = "Week %" if pct_key == "weekly" else "Day %"
    out = ["## Markets at a Glance", "", f"As of {as_of_label}", "",
           f"| Item | Value | {head} |", "|------|-------|-------|"]
    for label, key, kind in GLANCE_ITEMS:
        d = prices.get(key) or {}
        day = DASH if kind == "yield" else _pct(d.get(pct_key))
        out.append(f"| {label} | {_value(d.get('close'), kind)} | {day} |")
    return out


def index_rows(prices, names, day_key="daily", week_key="weekly"):
    """Scoreboard rows from compute_changes dicts. Weekly report: day_key
    "weekly", week_key "monthly" (columns Week / Month / YTD)."""
    return [{"name": n, "level": (prices.get(n) or {}).get("close"),
             "day": (prices.get(n) or {}).get(day_key),
             "week": (prices.get(n) or {}).get(week_key),
             "ytd": (prices.get(n) or {}).get("ytd")} for n in names]


# NQ=F tracks the Nasdaq-100, not the Composite the report's tables use,
# so its tile is labelled (and its Week/YTD taken from ^NDX) accordingly.
FUTURES_LABEL = {"NQ=F": "Nasdaq-100"}


def futures_rows(futures_last, prior, futures_prev, ndx=None):
    """Level = live futures price; Day % = vs that future's prior-session
    close; Week/YTD = the tracked index's prior-session values (ndx =
    compute_changes for ^NDX; without it the Nasdaq-100 tile shows dashes,
    never the Composite's numbers)."""
    rows = []
    for sym, name in FUTURES.items():
        p = (ndx or {}) if sym in FUTURES_LABEL else (prior.get(name) or {})
        lvl, ref = futures_last.get(sym), futures_prev.get(sym)
        rows.append({"name": FUTURES_LABEL.get(sym, name), "level": lvl,
                     "day": (lvl / ref - 1) * 100 if lvl and ref else None,
                     "week": p.get("weekly"), "ytd": p.get("ytd")})
    return rows


def scoreboard_section(rows, label, cols=("Day %", "Week %", "YTD %")):
    out = ["## Index Scoreboard", "", label, "",
           f"| Index | Level | {cols[0]} | {cols[1]} | {cols[2]} |",
           "|-------|-------|-------|--------|-------|"]
    for r in rows:
        lvl = DASH if r.get("level") is None else f"{r['level']:,.2f}"
        out.append(f"| {r['name']} | {lvl} | {_pct(r.get('day'))} | "
                   f"{_pct(r.get('week'))} | {_pct(r.get('ytd'))} |")
    return out
