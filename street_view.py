"""
street_view.py — how Wall Street sees the day's movers.

Two free yfinance feeds:
- per-ticker rating changes (upgrades_downgrades). Yahoo stopped updating this
  feed on 2026-11-12, so it is shown only when fresh (freshness gate).
- consensus (recommendations + analyst_price_targets), which is current.
"""
import math
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

BUY_GRADES = ("buy", "outperform", "overweight", "strong buy", "positive",
              "accumulate", "market outperform", "sector outperform")


def parse_rating_actions(df, ticker, company, start, end):
    """Rating changes for one ticker dated within [start, end] (inclusive,
    by calendar date). Tolerates the Firm/GradeCompany column rename."""
    if df is None or getattr(df, "empty", True):
        return []
    dates = pd.to_datetime(df.index).strftime("%Y-%m-%d")
    out = []
    for d, (_, row) in zip(dates, df.iterrows()):
        if not (start <= d <= end):
            continue
        firm = row.get("Firm") if "Firm" in row else row.get("GradeCompany")
        def _num(v):
            try:
                v = float(v)
            except (TypeError, ValueError):
                return 0.0
            return v if math.isfinite(v) else 0.0
        tgt, prior = _num(row.get("currentPriceTarget")), _num(row.get("priorPriceTarget"))
        if tgt > 0 and prior > 0 and round(prior) != round(tgt):
            target = f"${prior:,.0f} → ${tgt:,.0f}"
        else:
            target = f"${tgt:,.0f}" if tgt > 0 else "—"
        out.append({
            "ticker": ticker,
            "company": company,
            "from": str(row.get("FromGrade") or "—"),
            "to": str(row.get("ToGrade") or "—"),
            "firm": str(firm or "—"),
            "target": target,
            "action": str(row.get("Action") or "").lower(),
            "date": d,
        })
    return out


def classify_actions(actions):
    """(upgrades, downgrades): upgrades are 'up' plus initiations at a
    Buy-type grade; downgrades are 'down'."""
    up = [a for a in actions if a["action"] == "up"
          or (a["action"] == "init" and a["to"].strip().lower() in BUY_GRADES)]
    down = [a for a in actions if a["action"] == "down"]
    return up, down


def _window_start(report_date, trading_days):
    """The trading day (trading_days - 1) sessions before report_date."""
    from datetime import datetime, timedelta
    from generate_report import prev_session
    d = report_date
    for _ in range(trading_days - 1):
        d = prev_session(d)
    return d


import functools


@functools.lru_cache(maxsize=None)
def _upgrades_frame(ticker):
    """Per-ticker rating history; date-independent, so fetched once per
    process even when many report dates are generated."""
    import yfinance as yf
    return yf.Ticker(ticker).upgrades_downgrades


def fetch_analyst_actions(report_date, max_age_trading_days=2, start=None):
    """Upgrades/downgrades across the S&P 500 dated within the last
    max_age_trading_days sessions (or from `start` if given), largest market
    cap first, 6 each. Returns ([], []) when the feed has nothing fresh."""
    import yfinance as yf
    import market_breadth
    print("Fetching analyst actions (yfinance, S&P 500)...")
    start = start or _window_start(report_date, max_age_trading_days)
    try:
        universe = market_breadth.get_sp500_universe()

        failed = []

        def one(u):
            try:
                df = _upgrades_frame(u["ticker"])
                return parse_rating_actions(df, u["ticker"], u["company"], start, report_date)
            except Exception:
                failed.append(u["ticker"])
                return []

        with ThreadPoolExecutor(8) as ex:
            actions = [a for rows in ex.map(one, universe) for a in rows]
        if failed:
            print(f"  [analyst actions] {len(failed)} tickers failed to fetch")
        up, down = classify_actions(actions)
        if up or down:
            caps = market_breadth.get_market_caps(sorted({a["ticker"] for a in up + down}))
            key = lambda a: -caps.get(a["ticker"], 0)
            up, down = sorted(up, key=key)[:6], sorted(down, key=key)[:6]
        print(f"  Upgrades: {len(up)}  Downgrades: {len(down)} (window {start}..{report_date})")
        return up, down
    except Exception as e:
        print(f"  [analyst actions] failed: {e}")
        return [], []


ETF_GICS = {
    "XLK": "Information Technology", "XLF": "Financials", "XLV": "Health Care",
    "XLE": "Energy", "XLY": "Consumer Discretionary", "XLI": "Industrials",
    "XLU": "Utilities", "XLRE": "Real Estate", "XLC": "Communication Services",
    "XLB": "Materials", "XLP": "Consumer Staples",
}


def consensus_from(recommendations, price_targets):
    """Consensus dict from yfinance frames, or None if unusable."""
    try:
        rec = recommendations[recommendations["period"] == "0m"].iloc[0]
        return {
            "buy": int(rec["strongBuy"]) + int(rec["buy"]),
            "hold": int(rec["hold"]),
            "sell": int(rec["sell"]) + int(rec["strongSell"]),
            "mean": (price_targets or {}).get("mean"),
            "current": (price_targets or {}).get("current"),
        }
    except Exception:
        return None


_CONSENSUS = {}


def fetch_consensus(tickers):
    """{ticker: consensus} via yfinance (8 threads), memoized per process
    (consensus is current-only, so it never differs between report dates).
    Failures are omitted and counted in the log."""
    import yfinance as yf

    def one(t):
        try:
            tk = yf.Ticker(t)
            return t, consensus_from(tk.recommendations, tk.analyst_price_targets)
        except Exception:
            return t, None

    wanted = list(dict.fromkeys(tickers))
    todo = [t for t in wanted if t not in _CONSENSUS]
    with ThreadPoolExecutor(8) as ex:
        for t, c in ex.map(one, todo):
            _CONSENSUS[t] = c
    missing = sum(1 for t in todo if not _CONSENSUS.get(t))
    if missing:
        print(f"  [consensus] no data for {missing}/{len(todo)} tickers")
    return {t: _CONSENSUS[t] for t in wanted if _CONSENSUS.get(t)}


def top_sectors(etf_pct, changes, n=3, per=3):
    """The n best sector ETFs by pct, each with its `per` best S&P names."""
    ranked = sorted(((e, p) for e, p in etf_pct.items() if p is not None and e in ETF_GICS),
                    key=lambda x: -x[1])[:n]
    out = []
    for etf, p in ranked:
        sector = ETF_GICS[etf]
        ranked_names = sorted((m for m in changes if m.get("sector") == sector),
                              key=lambda m: -m["pct"])
        out.append({"etf": etf, "sector": sector, "pct": p, "leaders": ranked_names[:per],
                    "candidates": ranked_names, "per": per})
    return out


def build_blocks(sp_g, sp_l, ndx_changes, sectors, megacaps, changes_by_ticker):
    """Ordered (title, movers) blocks; a ticker appears once, in its first
    block; empty blocks are dropped."""
    from generate_report import fmt_pct
    seen = set()

    def take(cands, k):
        """First k candidates not already shown in an earlier block."""
        out = []
        for m in cands:
            if len(out) == k:
                break
            if m["ticker"] not in seen:
                out.append(m)
                seen.add(m["ticker"])
        return out

    blocks = []

    def add(title, ms):
        if ms:
            blocks.append((title, ms))

    add("S&P 500 Movers", take(list(sp_g) + list(sp_l), len(sp_g) + len(sp_l)))
    ndx_up = sorted((m for m in ndx_changes if m["pct"] > 0), key=lambda m: -m["pct"])
    ndx_dn = sorted((m for m in ndx_changes if m["pct"] < 0), key=lambda m: m["pct"])
    add("Nasdaq-100 Movers", take(ndx_up, 5) + take(ndx_dn, 5))
    for sct in sectors:
        add(f"{sct['sector']} ({sct['etf']} {fmt_pct(sct['pct'])})",
            take(sct.get("candidates", sct["leaders"]), sct.get("per", len(sct["leaders"]))))
    mega = [changes_by_ticker.get(t) or {"ticker": t, "company": "", "pct": None} for t in megacaps]
    add("Mega-Caps", take(mega, len(mega)))
    return blocks


def format_street_view(blocks, consensus, as_of_fetch, title, stale=False):
    """stale=True (a past report date): consensus is current-only, so the
    consensus/target/upside cells are '—' rather than another date's data."""
    from generate_report import cell, fmt_pct
    if stale:
        consensus = {}
        note = ("Wall Street consensus is current-only and not available for past "
                "report dates; moves shown are for the report date.")
    else:
        note = f"Wall Street consensus as of {as_of_fetch}. Source: analyst ratings via Yahoo Finance."
    L = [f"## {title}", "", note]
    for block, ms in blocks:
        L += ["", f"### {block}",
              "| Ticker | Company | Move | Consensus | Avg Target | Upside |",
              "|--------|---------|------|-----------|------------|--------|"]
        for m in ms:
            c = consensus.get(m["ticker"]) or {}
            cons = (f"Buy {c['buy']} · Hold {c['hold']} · Sell {c['sell']}"
                    if c.get("buy") is not None else None)
            mean, cur = c.get("mean"), c.get("current")
            mean = mean if isinstance(mean, (int, float)) and math.isfinite(mean) and mean > 0 else None
            cur = cur if isinstance(cur, (int, float)) and math.isfinite(cur) and cur > 0 else None
            target = f"${mean:,.0f}" if mean else None
            upside = fmt_pct(round((mean / cur - 1) * 100, 2)) if mean and cur else None
            L.append(f"| {cell(m['ticker'])} | {cell(m.get('company'))} | "
                     f"{cell(fmt_pct(m.get('pct')))} | {cell(cons)} | {cell(target)} | {cell(upside)} |")
    return L
