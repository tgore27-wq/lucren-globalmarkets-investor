"""
street_view.py — how Wall Street sees the day's movers.

Two free yfinance feeds:
- per-ticker rating changes (upgrades_downgrades). Yahoo stopped updating this
  feed on 2026-11-12, so it is shown only when fresh (freshness gate).
- consensus (recommendations + analyst_price_targets), which is current.
"""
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
        tgt = row.get("currentPriceTarget")
        try:
            tgt = float(tgt)
        except (TypeError, ValueError):
            tgt = 0.0
        out.append({
            "ticker": ticker,
            "company": company,
            "from": str(row.get("FromGrade") or "—"),
            "to": str(row.get("ToGrade") or "—"),
            "firm": str(firm or "—"),
            "target": f"${tgt:,.0f}" if tgt > 0 else "—",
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
    from generate_report import is_trading_day
    d = datetime.strptime(report_date, "%Y-%m-%d")
    found = 1
    while found < trading_days:
        d -= timedelta(days=1)
        if is_trading_day(d.strftime("%Y-%m-%d")):
            found += 1
    return d.strftime("%Y-%m-%d")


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

        def one(u):
            try:
                df = yf.Ticker(u["ticker"]).upgrades_downgrades
                return parse_rating_actions(df, u["ticker"], u["company"], start, report_date)
            except Exception:
                return []

        with ThreadPoolExecutor(8) as ex:
            actions = [a for rows in ex.map(one, universe) for a in rows]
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
