"""Earnings Results: S&P 500 companies that reported in a report's window,
with EPS estimate vs. actual, beat/miss, and the stock's reaction.

Source: yfinance get_earnings_dates (EPS Estimate, Reported EPS, Surprise %).
The Alpha Vantage calendar lists upcoming dates only, so the candidates are
the whole S&P 500, cached on disk for a day.
"""
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

NY = ZoneInfo("America/New_York")
CACHE = Path(__file__).parent / "earnings_dates_cache.json"
CACHE_TTL = 7 * 24 * 3600   # whole-file refresh weekly; pending names refetched per run
IN_LINE_BAND = 2.0


def _at(day, hh, mm):
    return datetime.strptime(day, "%Y-%m-%d").replace(hour=hh, minute=mm, tzinfo=NY)


def earnings_window(kind, report_date):
    """[start, end) in ET. close: prior close -> today's close; open: prior
    close -> 9:30; weekly (report_date = Monday): prior Fri close -> Fri close.
    yfinance stamps after-close reports 16:00, so a 16:00 report belongs to
    the NEXT window (it reacts the next session)."""
    from generate_report import prev_session
    if kind == "close":
        return _at(prev_session(report_date), 16, 0), _at(report_date, 16, 0)
    if kind == "open":
        return _at(prev_session(report_date), 16, 0), _at(report_date, 9, 30)
    monday = datetime.strptime(report_date, "%Y-%m-%d")
    fri = (monday + timedelta(days=4)).strftime("%Y-%m-%d")
    prior_fri = (monday - timedelta(days=3)).strftime("%Y-%m-%d")
    return _at(prior_fri, 16, 0), _at(fri, 16, 0)


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v


def collect(frames, start, end):
    """Reported rows with start <= when < end, from {ticker: DataFrame}."""
    out = []
    for ticker, df in frames.items():
        if df is None or df.empty:
            continue
        for when, row in df.iterrows():
            w = when.to_pydatetime()
            actual = _num(row.get("Reported EPS"))
            if actual is None or not (start <= w < end):
                continue
            out.append({"ticker": ticker, "when": w, "est": _num(row.get("EPS Estimate")),
                        "actual": actual, "surprise": _num(row.get("Surprise(%)"))})
    return out


def result_label(surprise_pct):
    s = _num(surprise_pct)
    if s is None:
        return "—"
    return "Beat" if s > IN_LINE_BAND else "Miss" if s < -IN_LINE_BAND else "In line"


def reaction_session(when):
    """First US session whose open (9:30 ET) comes after the report time."""
    from generate_report import is_session
    day = when.astimezone(NY)
    d = day.date() if day.hour * 60 + day.minute < 9 * 60 + 30 else day.date() + timedelta(days=1)
    for _ in range(10):
        if is_session(d.strftime("%Y-%m-%d")):
            return d.strftime("%Y-%m-%d")
        d += timedelta(days=1)
    return None


def weekly_reactions(rows, bars):
    """{ticker: % move on the reaction session} from daily close bars."""
    out = {}
    for r in rows:
        day = reaction_session(r["when"])
        try:
            closes = bars[(r["ticker"], "Close")].dropna()
        except KeyError:
            continue
        ts = pd.Timestamp(day) if day else None
        if ts is None or ts not in closes.index:
            continue
        i = closes.index.get_loc(ts)
        if i >= 1:
            out[r["ticker"]] = round((closes.iloc[i] / closes.iloc[i - 1] - 1) * 100, 2)
    return out


def _frame_to_json(df):
    return [[str(i), _num(r.get("EPS Estimate")), _num(r.get("Reported EPS")),
             _num(r.get("Surprise(%)"))] for i, r in df.iterrows()]


def _json_to_frame(rows):
    if not rows:
        return pd.DataFrame(columns=["EPS Estimate", "Reported EPS", "Surprise(%)"])
    idx = pd.to_datetime([r[0] for r in rows], utc=True).tz_convert(NY)
    return pd.DataFrame([r[1:] for r in rows], index=idx,
                        columns=["EPS Estimate", "Reported EPS", "Surprise(%)"])


def stale_tickers(tickers, cache, start, end, slack=timedelta(days=2)):
    """Tickers to (re)fetch: not cached, or with an earnings date near the
    window that has no Reported EPS yet (the report may have landed)."""
    out = []
    for t in tickers:
        rows = cache.get(t)
        if rows is None:
            out.append(t)
            continue
        df = _json_to_frame(rows)
        near = df[(df.index >= start - slack) & (df.index <= end + slack)]
        if not near.empty and near["Reported EPS"].isna().any():
            out.append(t)
    return out


_CACHE = None
_FETCHED = None


def _load_cache():
    """Cached rows, or {} when absent or older than CACHE_TTL (by the fetch
    time stored in the file — rewriting the file must not extend its life)."""
    global _FETCHED
    try:
        blob = json.loads(CACHE.read_text())
    except (OSError, ValueError):
        blob = {}
    if not isinstance(blob, dict) or time.time() - blob.get("fetched", 0) >= CACHE_TTL:
        _FETCHED = time.time()
        return {}
    _FETCHED = blob["fetched"]
    return blob.get("data", {})


def fetch_frames(tickers, start, end):
    """{ticker: earnings-dates frame}. The disk cache is reused for a week;
    names with a pending report near [start, end) are refetched."""
    global _CACHE
    if _CACHE is None:
        _CACHE = _load_cache()
    missing = stale_tickers(tickers, _CACHE, start, end)
    if missing:
        import yfinance as yf
        print(f"Fetching earnings dates for {len(missing)} S&P 500 names (yfinance)...")

        def one(t):
            try:
                return t, _frame_to_json(yf.Ticker(t).get_earnings_dates(limit=8))
            except Exception:
                return t, None
        with ThreadPoolExecutor(8) as ex:
            got = list(ex.map(one, missing))
        fails = sum(1 for _, v in got if v is None)
        if fails:
            print(f"  [earnings results] {fails} of {len(missing)} lookups failed")
        for t, v in got:
            # Failed lookups are NOT cached: the next run retries them.
            if v is not None:
                _CACHE[t] = v
        CACHE.write_text(json.dumps({"fetched": _FETCHED, "data": _CACHE}))
        if len(missing) >= 20 and fails > 0.05 * len(missing):
            raise RuntimeError(f"{fails} of {len(missing)} earnings lookups failed")
    return {t: _json_to_frame(_CACHE[t]) for t in tickers if t in _CACHE}
