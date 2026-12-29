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
    out = []
    for ticker in sorted({t for t, _ in bars.columns}):
        closes = _series(bars, ticker, "Close")
        closes = closes[closes.index <= target]
        if len(closes) < 2:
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
        if len(vols) >= VOL_AVG_BARS:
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


def rank_movers(changes, n=5):
    """(gainers desc, losers asc), n each. A ticker is never in both lists."""
    ordered = sorted(changes, key=lambda m: m["pct"])
    k = min(n, len(ordered) // 2) if len(ordered) < 2 * n else n
    losers = ordered[:k]
    gainers = list(reversed(ordered[-k:])) if k else []
    return gainers, losers
