"""
global_markets.py — leaders and laggards among major world stock indices.

Moves are in local currency (the CNBC/Bloomberg convention). An index is
ranked only if it actually traded in the session being reported; markets
that were closed are listed separately, never ranked on stale moves.
"""


def rank_global(rows, is_fresh, key="daily", n=5):
    """(top desc, bottom asc, closed index names). Rows are dicts with
    country, index_name, close, date and `key`. With fewer than 2n fresh
    rows the fresh set is split evenly so no index is in both lists."""
    fresh, closed = [], []
    for r in rows:
        if r.get(key) is None or not r.get("date") or not is_fresh(r["date"]):
            closed.append(r.get("index_name", r.get("country", "")))
        else:
            fresh.append(r)
    ordered = sorted(fresh, key=lambda r: -r[key])
    k = n if len(ordered) >= 2 * n else len(ordered) // 2
    top = ordered[:k]
    bottom = list(reversed(ordered[len(ordered) - k:])) if k else []
    if len(ordered) % 2 == 1 and len(ordered) < 2 * n:
        top = ordered[:k + 1]  # odd count: the middle index joins the leaders
    return top, bottom, closed


def format_global_table(top, bottom, closed, title, pct_label, key="daily"):
    from generate_report import cell, fmt_pct, fmt_price
    L = [f"## {title}", ""]
    if closed:
        L += [f"Not ranked (market closed): {', '.join(closed)}", ""]
    L += [f"| Rank | Index | Country | Close | {pct_label} |",
         "|------|-------|---------|-------|" + "-" * (len(pct_label) + 2) + "|"]
    for i, r in enumerate(top, 1):
        L.append(f"| {i} | {cell(r.get('index_name'))} | {cell(r.get('country'))} | "
                 f"{cell(fmt_price(r.get('close')))} | {cell(fmt_pct(r.get(key)))} |")
    L.append("| — | Laggards | — | — | — |")
    for i, r in enumerate(bottom, 1):
        L.append(f"| {i} | {cell(r.get('index_name'))} | {cell(r.get('country'))} | "
                 f"{cell(fmt_price(r.get('close')))} | {cell(fmt_pct(r.get(key)))} |")
    return L
