"""
movers.py — per-company movers computed from bulk yfinance bars.

Every function here takes data and returns rows, so the ranking logic is
unit-testable without the network. A "Mover" is a plain dict:
    {"ticker", "company", "sector", "close", "pct", "vol_ratio"}
"""
import math

import pandas as pd

VOL_AVG_BARS = 20


def _series(bars, ticker, field):
    try:
        return bars[ticker][field].dropna()
    except Exception:
        return pd.Series(dtype=float)


def daily_changes(bars, universe, as_of, week_start=None):
    """One Mover per ticker with >= 2 closes on/before as_of.

    pct is last close vs. prior close; with week_start it is last close vs.
    the last close strictly before week_start (same convention as
    market_breadth.compute_breadth). vol_ratio is the last bar's volume over
    the 20-bar average (None with fewer than 20 volume bars)."""
    if bars is None or getattr(bars, "empty", True) or not isinstance(bars.columns, pd.MultiIndex):
        return []
    target = pd.Timestamp(as_of)
    monday = pd.Timestamp(week_start) if week_start else None
    info = {u["ticker"]: u for u in universe}
    # The session being reported: the latest bar date on/before as_of across
    # the whole frame. A ticker whose own last close is older (halt, late
    # print) is skipped rather than ranked on a previous day's move.
    session_dates = bars.index[bars.index <= target]
    if len(session_dates) == 0:
        return []
    session = session_dates.max()
    out = []
    for ticker in sorted({t for t, _ in bars.columns}):
        closes = _series(bars, ticker, "Close")
        closes = closes[closes.index <= target]
        if len(closes) < 2 or closes.index[-1] != session:
            continue
        last = float(closes.iloc[-1])
        ref = float(closes.iloc[-2])
        if monday is not None:
            before = closes[closes.index < monday]
            if not before.empty:
                ref = float(before.iloc[-1])
            else:
                ref = float(closes[closes.index >= monday].iloc[0])
        if not ref:
            continue
        vols = _series(bars, ticker, "Volume")
        vols = vols[vols.index <= closes.index[-1]]
        vol_ratio = None
        if monday is not None:
            # Weekly: this week's mean volume vs the 20 bars before the week.
            prior = vols[vols.index < monday]
            this_week = vols[vols.index >= monday]
            if len(prior) >= VOL_AVG_BARS and not this_week.empty:
                avg = float(prior.tail(VOL_AVG_BARS).mean())
                if avg and not math.isnan(avg):
                    vol_ratio = float(this_week.mean()) / avg
        elif len(vols) >= VOL_AVG_BARS:
            avg = float(vols.tail(VOL_AVG_BARS).mean())
            if avg and not math.isnan(avg):
                vol_ratio = float(vols.iloc[-1]) / avg
        u = info.get(ticker, {})
        out.append({
            "ticker": ticker,
            "company": u.get("company", ""),
            "sector": u.get("sector", ""),
            "close": last,
            "pct": (last / ref - 1) * 100,
            "vol_ratio": vol_ratio,
        })
    return out


def unusual_volume(changes, n=5, min_ratio=1.5):
    """Movers whose volume ratio is at least min_ratio, highest first.
    None when there is no data at all (the bar source failed)."""
    if not changes:
        return None
    hits = [m for m in changes if m.get("vol_ratio") is not None and m["vol_ratio"] >= min_ratio]
    return sorted(hits, key=lambda m: -m["vol_ratio"])[:n]


def rank_movers(changes, n=5):
    """(gainers desc, losers asc), n each. A ticker is never in both lists."""
    ordered = sorted(changes, key=lambda m: m["pct"])
    k = min(n, len(ordered) // 2) if len(ordered) < 2 * n else n
    losers = ordered[:k]
    gainers = list(reversed(ordered[-k:])) if k else []
    return gainers, losers


ET = "America/New_York"
SESSION_WINDOWS = {"pre": ("04:00", "09:29"), "post": ("16:00", "16:19")}  # post matches the 4:20 PM label
MAX_INTRADAY_AGE_DAYS = 55  # yfinance keeps ~60 days of 5m bars


def _window_last(intraday, report_date, start, end):
    """{ticker: last Close} inside [start, end] ET on report_date."""
    if intraday is None or getattr(intraday, "empty", True):
        return {}
    idx = intraday.index
    idx = idx.tz_localize(ET) if idx.tz is None else idx.tz_convert(ET)
    frame = intraday.copy()
    frame.index = idx
    window = frame[frame.index.strftime("%Y-%m-%d") == report_date].between_time(start, end)
    out = {}
    for ticker in sorted({t for t, _ in frame.columns}):
        s = _series(window, ticker, "Close")
        if not s.empty:
            out[ticker] = float(s.iloc[-1])
    return out


def last_price_before(intraday, report_date, hhmm="09:29"):
    """Last price from 04:00 to hhmm ET on report_date, per ticker."""
    return _window_last(intraday, report_date, "04:00", hhmm)


def extended_changes(intraday, prev_close, session, report_date):
    """{ticker: % change} of the last extended-hours price vs prev_close."""
    start, end = SESSION_WINDOWS[session]
    last = _window_last(intraday, report_date, start, end)
    return {t: (p / prev_close[t] - 1) * 100 for t, p in last.items() if prev_close.get(t)}


def rank_extended(intraday, prev_close, universe, session, report_date, n=5):
    """Extended-hours movers: last price inside the session window on
    report_date vs. prev_close[ticker]. Gainers are pct > 0 (desc), losers
    pct < 0 (asc). Tickers with no bars in the window are skipped."""
    start, end = SESSION_WINDOWS[session]
    last = _window_last(intraday, report_date, start, end)
    info = {u["ticker"]: u for u in universe}
    rows = []
    for ticker, price in last.items():
        ref = prev_close.get(ticker)
        if not ref:
            continue
        u = info.get(ticker, {})
        rows.append({"ticker": ticker, "company": u.get("company", ""),
                     "sector": u.get("sector", ""), "close": price,
                     "pct": (price / ref - 1) * 100, "vol_ratio": None})
    gainers = sorted((r for r in rows if r["pct"] > 0), key=lambda r: -r["pct"])[:n]
    losers = sorted((r for r in rows if r["pct"] < 0), key=lambda r: r["pct"])[:n]
    return gainers, losers


def fetch_intraday(tickers, report_date):
    """5-minute bars incl. extended hours for report_date, or None when the
    date is past yfinance's intraday window or the download fails."""
    from datetime import datetime
    import yfinance as yf
    age = (datetime.now() - datetime.strptime(report_date, "%Y-%m-%d")).days
    if age > MAX_INTRADAY_AGE_DAYS:
        print(f"  [intraday] {report_date} older than {MAX_INTRADAY_AGE_DAYS}d — no intraday data.")
        return None
    nxt = (pd.Timestamp(report_date) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    try:
        df = yf.download(list(tickers), start=report_date, end=nxt, interval="5m",
                         prepost=True, progress=False, threads=True, group_by="ticker")
        return None if df is None or df.empty else df
    except Exception as e:
        print(f"  [intraday] download failed: {e}")
        return None


def fetch_extended_movers(session, report_date, n=5):
    """S&P 500 pre-market ('pre') or after-hours ('post') movers for
    report_date. Returns ([], []) when report_date is too old for yfinance
    intraday data, or on any failure."""
    from datetime import datetime
    import yfinance as yf
    import market_breadth

    age = (datetime.now() - datetime.strptime(report_date, "%Y-%m-%d")).days
    if age > MAX_INTRADAY_AGE_DAYS:
        print(f"  [extended movers] {report_date} older than {MAX_INTRADAY_AGE_DAYS}d — no intraday data.")
        return [], []
    label = "pre-market" if session == "pre" else "after-hours"
    print(f"Fetching {label} movers (S&P 500, yfinance)...")
    try:
        universe = market_breadth.get_sp500_universe()
        daily = market_breadth.get_sp500_bars()
        prev_close = {}
        target = pd.Timestamp(report_date)
        for u in universe:
            c = _series(daily, u["ticker"], "Close")
            if session == "pre":
                c = c[c.index < target]       # prior session's close
            else:
                c = c[c.index == target]      # must be the report date's own close
            if not c.empty:
                prev_close[u["ticker"]] = float(c.iloc[-1])
        nxt = (pd.Timestamp(report_date) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        intraday = yf.download([u["ticker"] for u in universe], start=report_date,
                               end=nxt, interval="5m", prepost=True, progress=False,
                               threads=True, group_by="ticker")
        g, l = rank_extended(intraday, prev_close, universe, session, report_date, n)
        print(f"  {label}: +{[m['ticker'] for m in g]} -{[m['ticker'] for m in l]}")
        return g, l
    except Exception as e:
        print(f"  [extended movers] failed: {e}")
        return [], []
