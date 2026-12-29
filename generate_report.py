#!/usr/bin/env python3
"""
GlobalMarkets Investor Daily/Weekly Report Generator
Populates Open, Close, and Weekly investor report templates.

Data sources:
  Polygon.io       — Sector ETFs, BTC, ETH, Gold, Silver  (free tier)
  yfinance         — Indices, Intl Markets, VIX, HYG/LQD, WTI, Nat Gas
  Alpha Vantage    — Top Gainers / Losers                  (free tier)
  FRED API         — 10Y Yield, 2Y Yield, Fed Funds Rate, DXY
  Forex Factory    — Economic Calendar
  yfinance         — Analyst consensus / rating changes (street_view.py)
  yfinance         — Pre/After-Hours Movers (S&P 500)
  CNN              — Fear & Greed Index

Usage:
  python generate_report.py                              # today, open + close
  python generate_report.py --date 2026-06-18            # specific date
  python generate_report.py --dates 2026-06-16 2026-06-17 2026-06-18
  python generate_report.py --type open
  python generate_report.py --type close
  python generate_report.py --type weekly                # week containing today
  python generate_report.py --type weekly --date 2026-06-16
"""

import argparse
import functools
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

import pandas as pd
import requests
import yfinance as yf

import market_breadth
import movers
import street_view
import report_layout
import glance
import news_feeds
import earnings_results
import fedwatch
import global_markets

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

REPORTS_DIR = Path(__file__).parent

def load_env():
    cfg = {}
    env_file = REPORTS_DIR / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip()
    return cfg

ENV = load_env()
POLYGON_KEY  = ENV.get("POLYGON_API_KEY", "")
AV_KEY       = ENV.get("ALPHA_VANTAGE_API_KEY", "")
FINNHUB_KEY  = ENV.get("FINNHUB_API_KEY", "")
FMP_KEY      = ENV.get("FMP_API_KEY", "")
FRED_KEY     = ENV.get("FRED_API_KEY", "")

POLYGON_BASE = "https://api.polygon.io"
AV_BASE      = "https://www.alphavantage.co/query"
FRED_BASE    = "https://api.stlouisfed.org/fred"

# ---------------------------------------------------------------------------
# Ticker maps
# ---------------------------------------------------------------------------

INDICES = {
    "S&P 500":      "^GSPC",
    "Nasdaq":       "^IXIC",
    "Dow Jones":    "^DJI",
    "Russell 2000": "^RUT",
}

INTL_INDICES = {
    "Japan":       ("Nikkei 225",     "^N225"),
    "South Korea": ("KOSPI",          "^KS11"),
    "Hong Kong":   ("Hang Seng",      "^HSI"),
    "China":       ("Shanghai Comp.", "000001.SS"),
    "Taiwan":      ("TAIEX",          "^TWII"),
    "India":       ("Nifty 50",       "^NSEI"),
    "Australia":   ("ASX 200",        "^AXJO"),
    "Germany":     ("DAX",            "^GDAXI"),
    "UK":          ("FTSE 100",       "^FTSE"),
    "France":      ("CAC 40",         "^FCHI"),
    "Eurozone":    ("Euro Stoxx 50",  "^STOXX50E"),
    "Switzerland": ("SMI",            "^SSMI"),
    "Spain":       ("IBEX 35",        "^IBEX"),
    "Italy":       ("FTSE MIB",       "FTSEMIB.MI"),
    "Canada":      ("TSX",            "^GSPTSE"),
    "Brazil":      ("Bovespa",        "^BVSP"),
    "Mexico":      ("IPC",            "^MXX"),
}

ETFS = {
    "XLK":  "Technology",
    "XLF":  "Financials",
    "XLV":  "Healthcare",
    "XLE":  "Energy",
    "XLY":  "Consumer Discretionary",
    "XLI":  "Industrials",
    "XLU":  "Utilities",
    "XLRE": "Real Estate",
    "XLC":  "Communication Services",
    "XLB":  "Materials",
    "XLP":  "Consumer Staples",
}

CRYPTO = {
    "Bitcoin (BTC)":  "X:BTCUSD",
    "Ethereum (ETH)": "X:ETHUSD",
}

COMMODITIES_POLY = {
    "Gold (XAU)":   "C:XAUUSD",
    "Silver (XAG)": "C:XAGUSD",
}

COMMODITIES_YF = {
    "WTI Crude Oil": "CL=F",
    "Natural Gas":   "NG=F",
}

VIX_TICKERS = {
    "VIX":   "^VIX",
    "VIX9D": "^VIX9D",
}

YIELD_YF = {
    "HYG": "HYG",
    "LQD": "LQD",
}

# Same-day market quotes (FRED's DGS10 posts a day late; DTWEXBGS is the
# Fed's broad trade-weighted dollar, not ICE DXY).
MACRO_YF = {
    "5Y Yield":  "^FVX",
    "10Y Yield": "^TNX",
    "DXY":       "DX-Y.NYB",
}

FRED_SERIES = {
    "2Y Yield":       "DGS2",
    "Fed Funds Rate": "FEDFUNDS",      # monthly average (lags) — not shown in reports
    "Fed Target Low":  "DFEDTARL",
    "Fed Target High": "DFEDTARU",
}

DISCLAIMER = (
    "\n---\n\n"
    "*This report is for informational purposes only and does not constitute "
    "investment advice. All market data is sourced from publicly available "
    "information. Past performance is not indicative of future results. "
    "Please consult a licensed financial advisor before making investment decisions.*"
)

# ---------------------------------------------------------------------------
# Polygon helpers
# ---------------------------------------------------------------------------

_poly_call_times = []

def _poly_rate_limit():
    now = time.time()
    _poly_call_times[:] = [t for t in _poly_call_times if now - t < 60]
    if len(_poly_call_times) >= 5:
        sleep_for = 61 - (now - _poly_call_times[0])
        if sleep_for > 0:
            print(f"  [rate limit] waiting {sleep_for:.0f}s ...", flush=True)
            time.sleep(sleep_for)
    _poly_call_times.append(time.time())


def poly_range(ticker, start_date, end_date):
    _poly_rate_limit()
    url = (f"{POLYGON_BASE}/v2/aggs/ticker/{ticker}/range/1/day"
           f"/{start_date}/{end_date}?adjusted=true&sort=asc&limit=500"
           f"&apiKey={POLYGON_KEY}")
    try:
        r = requests.get(url, timeout=15)
        data = r.json()
        if data.get("status") not in ("OK", "DELAYED") or not data.get("results"):
            return []
        return data["results"]
    except Exception as e:
        print(f"  [Polygon error] {ticker}: {e}")
        return []


def bars_to_dict(bars):
    result = {}
    for b in bars:
        d = datetime.fromtimestamp(b["t"] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        result[d] = b
    return result

# ---------------------------------------------------------------------------
# yfinance helpers
# ---------------------------------------------------------------------------

def yf_history(ticker, period="1y"):
    try:
        t = yf.Ticker(ticker)
        return t.history(period=period, interval="1d", auto_adjust=True)
    except Exception as e:
        print(f"  [yfinance error] {ticker}: {e}")
        return None


def week_high_low(bars, monday, friday):
    """(max high, min low) over bars dated monday..friday; None if absent."""
    wk = [b for d, b in bars.items() if monday <= d <= friday and "h" in b]
    if not wk:
        return None, None
    return max(b["h"] for b in wk), min(b["l"] for b in wk)


def yf_bars_to_dict(df):
    result = {}
    if df is None or df.empty:
        return result
    for idx, row in df.iterrows():
        d = idx.strftime("%Y-%m-%d")
        result[d] = {"o": round(float(row["Open"]), 4),
                     "c": round(float(row["Close"]), 4),
                     "h": round(float(row["High"]), 4),
                     "l": round(float(row["Low"]), 4)}
    return result

# ---------------------------------------------------------------------------
# FRED helpers
# ---------------------------------------------------------------------------

def fred_latest(series_id, target_date):
    try:
        url = (f"{FRED_BASE}/series/observations"
               f"?series_id={series_id}&sort_order=desc&limit=5"
               f"&observation_end={target_date}&api_key={FRED_KEY}&file_type=json")
        r = requests.get(url, timeout=10)
        obs = r.json().get("observations", [])
        for o in obs:
            if o["value"] not in (".", ""):
                return float(o["value"]), o["date"]
    except Exception as e:
        print(f"  [FRED error] {series_id}: {e}")
    return None, None


def fetch_fred(target_date):
    print("Fetching macro data (FRED)...")
    result = {}
    for label, series in FRED_SERIES.items():
        val, date = fred_latest(series, target_date)
        result[label] = val
        result[f"{label} date"] = date
        print(f"  {label}: {val} ({date})")
    if result.get("2Y Yield date"):
        prev_day = (datetime.strptime(result["2Y Yield date"], "%Y-%m-%d")
                    - timedelta(days=1)).strftime("%Y-%m-%d")
        result["2Y Yield prev"], _ = fred_latest("DGS2", prev_day)
    return result

# ---------------------------------------------------------------------------
# Alpha Vantage — Top Gainers / Losers
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Forex Factory — Economic Calendar
# ---------------------------------------------------------------------------

FF_CALENDAR_URLS = [
    "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
    "https://nfs.faireconomy.media/ff_calendar_nextweek.json",
]

_ff_cache = {}

def _load_ff_calendar():
    if _ff_cache:
        return _ff_cache.get("events", [])
    events = []
    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
    for url in FF_CALENDAR_URLS:
        try:
            r = requests.get(url, timeout=15, headers=headers)
            if r.status_code == 429:
                retry = int(r.headers.get("retry-after", 60))
                print(f"  [ForexFactory] Rate limited — waiting {retry}s ...", flush=True)
                time.sleep(retry + 2)
                r = requests.get(url, timeout=15, headers=headers)
            if r.status_code == 200 and r.text.strip():
                events.extend(r.json())
        except Exception as e:
            print(f"  [ForexFactory] {url}: {e}")
    _ff_cache["events"] = events
    return events


def fetch_economic_calendar(target_date):
    print("Fetching economic calendar (Forex Factory)...")
    all_events = _load_ff_calendar()
    # Forex Factory serves the current week (Sun-Sat) only: outside it the
    # answer is "unknown" (None), not "no releases" ([]).
    dates = sorted(e.get("date", "")[:10] for e in all_events if e.get("date"))
    if not dates:
        return None
    first = datetime.strptime(dates[0], "%Y-%m-%d")
    sunday = first - timedelta(days=(first.weekday() + 1) % 7)
    if not (sunday.strftime("%Y-%m-%d") <= target_date <= (sunday + timedelta(days=6)).strftime("%Y-%m-%d")):
        return None
    filtered = []
    for e in all_events:
        raw_date = e.get("date", "")
        try:
            event_date = raw_date[:10]
        except Exception:
            continue
        if event_date != target_date:
            continue
        country = e.get("country", "").upper()
        if country not in ("USD", ""):
            continue
        impact = e.get("impact", "").lower()
        if impact not in ("high", "medium"):
            continue
        try:
            dt = datetime.fromisoformat(raw_date)
            time_et = dt.strftime("%I:%M %p").lstrip("0")
        except Exception:
            time_et = ""
        filtered.append({
            "_raw_date": raw_date,
            "time":      time_et,
            "event":     e.get("title", ""),
            "forecast":  e.get("forecast", ""),
            "previous":  e.get("previous", ""),
            "actual":    e.get("actual", ""),
            "impact":    e.get("impact", "").capitalize(),
        })

    def sort_key(ev):
        try:
            return datetime.fromisoformat(ev.get("_raw_date", "1970-01-01"))
        except Exception:
            return datetime.min
    filtered.sort(key=sort_key)
    print(f"  {len(filtered)} USD high/medium impact events on {target_date}")
    return filtered

# ---------------------------------------------------------------------------
# Alpha Vantage — Earnings Calendar (S&P 500 only)
# ---------------------------------------------------------------------------

_AV_TIME_LABELS = {"pre-market": "Pre", "post-market": "After"}
_EARNINGS_CSV = None


def pick_notable_earnings(csv_text, week_dates, caps, names):
    """One entry per weekday {"day","date"}; adds {"ticker","company","time",
    "eps_est"} for the largest-cap S&P 500 company (a key of caps) reporting
    that day. Days before the CSV's first reportDate (or every day, if the
    CSV is unusable) get "unavailable": True — AV only lists upcoming dates."""
    import csv, io as _io
    rows = []
    try:
        rows = [r for r in csv.DictReader(_io.StringIO(csv_text)) if r.get("reportDate")]
    except Exception:
        rows = []
    first = min((r["reportDate"] for r in rows), default=None)
    out = []
    for label, day in zip(["Mon", "Tue", "Wed", "Thu", "Fri"], week_dates):
        entry = {"day": label, "date": day}
        if first is None or day < first:
            entry["unavailable"] = True
        else:
            todays = [r for r in rows if r["reportDate"] == day and r.get("symbol") in caps]
            if todays:
                top = max(todays, key=lambda r: caps[r["symbol"]])
                entry.update({
                    "ticker": top["symbol"],
                    "company": names.get(top["symbol"], top.get("name", "")),
                    "time": _AV_TIME_LABELS.get((top.get("timeOfTheDay") or "").strip(), "TBD"),
                    "eps_est": (top.get("estimate") or "").strip(),
                })
        out.append(entry)
    return out


def earnings_rows(week):
    rows = []
    for e in week:
        day = cell(e.get("day"))
        if e.get("ticker"):
            rows.append(f"| {day} | {cell(e['ticker'])} | {cell(e.get('company'))} | "
                        f"{cell(e.get('time'))} | {cell(e.get('eps_est'))} | — | — |")
        elif e.get("unavailable"):
            rows.append(f"| {day} | — | Earnings data not available for this date | — | — | — | — |")
        else:
            rows.append(f"| {day} | — | No major earnings scheduled | — | — | — | — |")
    return rows


def fetch_earnings_calendar(report_date):
    """Largest S&P 500 company reporting each weekday (Mon-Fri) of the week
    containing report_date. Alpha Vantage EARNINGS_CALENDAR (one call per
    process), filtered to S&P 500 members, ranked by market cap."""
    global _EARNINGS_CSV
    print("Fetching earnings calendar (Alpha Vantage)...")
    d = datetime.strptime(report_date, "%Y-%m-%d")
    monday = d - timedelta(days=d.weekday())
    week_dates = [(monday + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(5)]
    if _EARNINGS_CSV is None:
        try:
            r = requests.get(AV_BASE, params={"function": "EARNINGS_CALENDAR",
                             "horizon": "3month", "apikey": AV_KEY}, timeout=30)
            _EARNINGS_CSV = r.text
        except Exception as e:
            print(f"  [AV earnings] {e}")
            _EARNINGS_CSV = ""
    universe = market_breadth.get_sp500_universe()
    names = {u["ticker"]: u["company"] for u in universe}
    reporting = set()
    try:
        import csv, io as _io
        reporting = {r.get("symbol") for r in csv.DictReader(_io.StringIO(_EARNINGS_CSV))
                     if r.get("reportDate") in week_dates and r.get("symbol") in names}
    except Exception:
        pass
    caps = market_breadth.get_market_caps(sorted(reporting)) if reporting else {}
    week = pick_notable_earnings(_EARNINGS_CSV, week_dates, caps, names)
    found = sum(1 for e in week if e.get("ticker"))
    print(f"  {found}/5 weekdays with a notable earnings report")
    return week

# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# CNN Fear & Greed
# ---------------------------------------------------------------------------

_FG_DATA = None


def pick_fear_greed(data, report_date, today=None):
    """(score, label) for report_date from CNN's graphdata payload. Today
    uses the live reading; past dates use that day's historical entry, or
    (None, "") when CNN has none (never another day's value)."""
    today = today or datetime.now().strftime("%Y-%m-%d")
    try:
        if report_date == today:
            fg = data.get("fear_and_greed", {})
            score, rating = fg.get("score"), fg.get("rating", "")
        else:
            score = rating = None
            for pt in data.get("fear_and_greed_historical", {}).get("data", []):
                day = datetime.fromtimestamp(pt["x"] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
                if day == report_date:
                    score, rating = pt.get("y"), pt.get("rating", "")
        if score in (None, ""):
            return None, ""
        return round(float(score)), (rating or "").replace("_", " ").title()
    except Exception:
        return None, ""


def fetch_fear_greed(report_date):
    """CNN Fear & Greed for report_date (one request per process)."""
    global _FG_DATA
    print("Fetching CNN Fear & Greed...")
    if _FG_DATA is None:
        try:
            r = requests.get(
                "https://production.dataviz.cnn.io/index/fearandgreed/graphdata",
                headers={
                    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                                   "Chrome/131.0.0.0 Safari/537.36"),
                    "Accept": "application/json, text/plain, */*",
                    "Referer": "https://www.cnn.com/",
                    "Origin": "https://www.cnn.com",
                },
                timeout=10)
            _FG_DATA = r.json()
        except Exception as e:
            print(f"  [CNN F&G error]: {e}")
            _FG_DATA = {}
    score, label = pick_fear_greed(_FG_DATA, report_date)
    print(f"  Fear & Greed ({report_date}): {score} — {label}")
    return score, label

# ---------------------------------------------------------------------------
# Calculation helpers
# ---------------------------------------------------------------------------

def pct(new, old):
    if old and old != 0:
        return round((new - old) / abs(old) * 100, 2)
    return None

def cell(v):
    """Table-cell text: never blank (blank cells break xhtml2pdf widths)."""
    if v is None:
        return "—"
    if isinstance(v, float) and v != v:
        return "—"
    s = str(v).strip()
    return s if s else "—"

def fmt_pct(val):
    if val is None:
        return "—"
    sign = "+" if val >= 0 else ""
    return f"{sign}{val:.2f}%"

def fmt_price(val, decimals=2):
    if val is None:
        return "—"
    return f"{val:,.{decimals}f}"

def format_breadth_table(breadth, header="## Market Breadth"):
    """Shared by Open, Close, and Weekly builders. breadth is the dict
    from market_breadth.fetch_market_breadth(), or None. Labeled
    'S&P 500 ...' throughout — NOT 'NYSE'/'Nasdaq', since the universe
    is the S&P 500 constituent list, which spans both exchanges."""
    lines = ["", "---", "", header, "",
             "| Indicator | Value | Signal |",
             "|-----------|-------|--------|"]
    if not breadth:
        lines += [
            "| S&P 500 Advance / Decline | — / — | *Data not available* |",
            "| S&P 500 Above 50-Day MA | — % | *Data not available* |",
            "| S&P 500 Above 200-Day MA | — % | *Data not available* |",
            "| S&P 500 New 52-Week Highs | — | *Data not available* |",
            "| S&P 500 New 52-Week Lows | — | *Data not available* |",
        ]
        return lines
    adv, decl = breadth["advances"], breadth["declines"]
    signal = "Breadth bullish" if adv > decl else ("Breadth bearish" if decl > adv else "Breadth flat")
    ma50, ma200 = breadth["pct_above_50dma"], breadth["pct_above_200dma"]
    highs, lows = breadth["new_52wk_highs"], breadth["new_52wk_lows"]
    highs_signal = "Expanding leadership" if highs > lows else ("Narrow" if lows > highs else "Balanced")
    lows_signal = "Elevated" if lows > highs else ("Contained" if highs > lows else "Balanced")
    lines += [
        f"| S&P 500 Advance / Decline | {adv} / {decl} | {signal} |",
        f"| S&P 500 Above 50-Day MA | {ma50}% | {'Healthy' if ma50 > 60 else 'Weak'} (> 60% healthy) |",
        f"| S&P 500 Above 200-Day MA | {ma200}% | {'Bull market' if ma200 > 70 else 'Below bull threshold'} (> 70%) |",
        f"| S&P 500 New 52-Week Highs | {highs} | {highs_signal} |",
        f"| S&P 500 New 52-Week Lows | {lows} | {lows_signal} |",
    ]
    return lines

def format_weekly_movers_table(movers, title):
    """movers: list of (pct_change, ticker, company, sector) tuples,
    best-first for gainers / worst-first for losers, from
    market_breadth.fetch_market_breadth()'s top_gainers/top_losers
    (weekly-referenced when fetch_market_breadth() was called with
    week_start, i.e. pct_change reflects the prior Friday's close vs.
    the as_of_date's close, not day-over-day)."""
    lines = ["", "---", "", title, "",
             "| Rank | Ticker | Company | Sector | Weekly % | Catalyst |",
             "|------|--------|---------|--------|----------|---------|"]
    if not movers:
        lines.append("| — | — | *Data not available — weekly per-company movers* | — | — | — |")
        return lines
    for i, (pct_chg, ticker, company, sector) in enumerate(movers, 1):
        lines.append(f"| {i} | {ticker} | {company} | {sector} | {pct_chg:+.1f}% | — |")
    return lines

def nth_prev_trading_date(bars_dict, target_date, n):
    dates = sorted(bars_dict.keys())
    before = [d for d in dates if d <= target_date]
    if not before:
        return None
    idx = len(before) - 1
    ref_idx = idx - n
    return dates[ref_idx] if ref_idx >= 0 else None


def compute_changes(bars_dict, target_date, close_key="c"):
    dates = sorted(bars_dict.keys())
    before = [d for d in dates if d <= target_date]
    if not before:
        return {}
    actual_date = before[-1]
    close = bars_dict[actual_date][close_key]
    result = {
        "close":  close,
        "open":   bars_dict[actual_date].get("o"),
        "date":   actual_date,
        "prev_close": bars_dict[before[-2]][close_key] if len(before) >= 2 else None,
    }
    # YTD: compare to Dec 31 of prior year
    year = int(actual_date[:4])
    jan1 = f"{year}-01-01"
    ytd_ref = nth_prev_trading_date(bars_dict, jan1, 0)
    if ytd_ref and ytd_ref in bars_dict:
        result["ytd"] = pct(close, bars_dict[ytd_ref][close_key])
    else:
        result["ytd"] = None

    for label, n in {"daily":1, "monthly":21, "3month":63, "6month":126}.items():
        ref = nth_prev_trading_date(bars_dict, actual_date, n)
        result[label] = pct(close, bars_dict[ref][close_key]) if ref and ref in bars_dict else None
    # Week-to-date: vs the last close strictly before this week's Monday.
    ad = datetime.strptime(actual_date, "%Y-%m-%d")
    monday = (ad - timedelta(days=ad.weekday())).strftime("%Y-%m-%d")
    prior_week = [d for d in dates if d < monday]
    result["week_ref"] = bars_dict[prior_week[-1]][close_key] if prior_week else None
    result["weekly"] = pct(close, result["week_ref"]) if prior_week else None
    return result

# ---------------------------------------------------------------------------
# Fetch all price data (single date)
# ---------------------------------------------------------------------------

def fetch_bars_all(lookback_start, end_date):
    """Fetch raw bars for all tickers once; reuse across multiple dates."""
    raw = {}
    print("Fetching indices (yfinance)...")
    for name, ticker in INDICES.items():
        df = yf_history(ticker, period="2y")
        raw[name] = yf_bars_to_dict(df)
        print(f"  {name}: {len(raw[name])} bars")

    print("Fetching international indices (yfinance)...")
    for country, (index_name, ticker) in INTL_INDICES.items():
        df = yf_history(ticker, period="1y")
        raw[f"intl_{country}"] = yf_bars_to_dict(df)
        print(f"  {country}: {len(raw[f'intl_{country}'])} bars")

    print("Fetching sector ETFs (Polygon)...")
    for ticker in ETFS:
        bars = poly_range(ticker, lookback_start, end_date)
        raw[ticker] = bars_to_dict(bars)
        print(f"  {ticker}: {len(raw[ticker])} bars")

    print("Fetching crypto (Polygon)...")
    for name, ticker in CRYPTO.items():
        bars = poly_range(ticker, lookback_start, end_date)
        raw[name] = bars_to_dict(bars)
        print(f"  {name}: {len(raw[name])} bars")

    print("Fetching Gold/Silver (Polygon)...")
    for name, ticker in COMMODITIES_POLY.items():
        bars = poly_range(ticker, lookback_start, end_date)
        raw[name] = bars_to_dict(bars)
        print(f"  {name}: {len(raw[name])} bars")

    print("Fetching WTI + Natural Gas (yfinance)...")
    for name, ticker in COMMODITIES_YF.items():
        df = yf_history(ticker, period="2y")
        raw[name] = yf_bars_to_dict(df)
        print(f"  {name}: {len(raw[name])} bars")

    print("Fetching VIX/VIX9D (yfinance)...")
    for name, ticker in VIX_TICKERS.items():
        df = yf_history(ticker, period="1y")
        raw[name] = yf_bars_to_dict(df)
        print(f"  {name}: {len(raw[name])} bars")

    print("Fetching 5Y/10Y yields + ICE DXY (yfinance)...")
    for name, ticker in MACRO_YF.items():
        df = yf_history(ticker, period="2y")
        raw[name] = yf_bars_to_dict(df)
        print(f"  {name}: {len(raw[name])} bars")

    print("Fetching HYG/LQD (yfinance)...")
    for name, ticker in YIELD_YF.items():
        df = yf_history(ticker, period="2y")
        raw[name] = yf_bars_to_dict(df)
        print(f"  {name}: {len(raw[name])} bars")

    return raw


def compute_prices_for_date(raw_bars, report_date):
    data = {}
    for name in INDICES:
        data[name] = compute_changes(raw_bars.get(name, {}), report_date)
    for country in INTL_INDICES:
        key = f"intl_{country}"
        ch = compute_changes(raw_bars.get(key, {}), report_date)
        ch["country"] = country
        ch["index_name"] = INTL_INDICES[country][0]
        data[key] = ch
    for ticker, sector in ETFS.items():
        ch = compute_changes(raw_bars.get(ticker, {}), report_date)
        ch["sector"] = sector
        data[ticker] = ch
    for name in CRYPTO:
        data[name] = compute_changes(raw_bars.get(name, {}), report_date)
    for name in COMMODITIES_POLY:
        data[name] = compute_changes(raw_bars.get(name, {}), report_date)
    for name in COMMODITIES_YF:
        data[name] = compute_changes(raw_bars.get(name, {}), report_date)
    for name in VIX_TICKERS:
        data[name] = compute_changes(raw_bars.get(name, {}), report_date)
    for name in YIELD_YF:
        data[name] = compute_changes(raw_bars.get(name, {}), report_date)
    for name in MACRO_YF:
        data[name] = compute_changes(raw_bars.get(name, {}), report_date)
    return data

# ---------------------------------------------------------------------------
# Yield curve helpers (2Y from FRED already in macro dict)
# ---------------------------------------------------------------------------

def bps_change(d, ref_key="prev_close"):
    """Day change of a yield in basis points; None when either side is missing."""
    c, r = (d or {}).get("close"), (d or {}).get(ref_key)
    if c is None or r is None:
        return None
    return round((c - r) * 100)


def fmt_bps(v):
    return f"{v:+d} bps" if v is not None else "—"


def fmt_yield(v):
    return f"{v:.2f}%" if v is not None else "—"


def two_year_cell(macro, session_date):
    """2Y from FRED (no same-day free quote); flag its as-of date when stale."""
    y2, d = macro.get("2Y Yield"), macro.get("2Y Yield date")
    if y2 is None:
        return "—"
    if d and d != session_date:
        return f"{y2:.2f}% (as of {datetime.strptime(d, '%Y-%m-%d').strftime('%b %-d')})"
    return f"{y2:.2f}%"


def yield_rows(prices, macro, session_date):
    """Treasury rows for the Open/Close Yield Curve table (4 columns)."""
    y10 = prices.get("10Y Yield", {})
    y5 = prices.get("5Y Yield", {})
    y2, y2p = macro.get("2Y Yield"), macro.get("2Y Yield prev")
    y2_bps = round((y2 - y2p) * 100) if y2 is not None and y2p is not None else None
    spread = compute_spread(y10.get("close"), y2)
    return [
        f"| 2-Year Treasury Yield | {two_year_cell(macro, session_date)} | {fmt_bps(y2_bps)} | Most Fed-sensitive tenor |",
        f"| 5-Year Treasury Yield | {fmt_yield(y5.get('close'))} | {fmt_bps(bps_change(y5))} | Medium-term rate path |",
        f"| 10-Year Treasury Yield | {fmt_yield(y10.get('close'))} | {fmt_bps(bps_change(y10))} | Long-term growth / inflation |",
        f"| 2Y / 10Y Spread | {fmt_bps(spread)} | — | {cell(spread_signal(spread))} |",
    ]


def fed_range(macro):
    lo, hi = macro.get("Fed Target Low"), macro.get("Fed Target High")
    return f"{lo:.2f}–{hi:.2f}% (target range)" if lo is not None and hi is not None else "—"


def compute_spread(y10, y2):
    if y10 is not None and y2 is not None:
        spread_bps = round((y10 - y2) * 100)
        return spread_bps
    return None

def spread_signal(bps):
    if bps is None:
        return ""
    if bps < 0:
        return "Inverted — recession risk"
    if bps < 50:
        return "Flat — growth concern"
    return "Normal"

# ---------------------------------------------------------------------------
# Table row builders
# ---------------------------------------------------------------------------

def idx_row_close(name, d):
    return (f"| {name} | {fmt_price(d.get('open'))} | {fmt_price(d.get('close'))} "
            f"| {fmt_pct(d.get('daily'))} | {fmt_pct(d.get('weekly'))} "
            f"| {fmt_pct(d.get('monthly'))} | {fmt_pct(d.get('3month'))} "
            f"| {fmt_pct(d.get('6month'))} |")

def idx_row_weekly(name, d):
    return (f"| {name} | {fmt_price(d.get('week_ref'))} | {fmt_price(d.get('close'))} "
            f"| {fmt_pct(d.get('weekly'))} | {fmt_pct(d.get('monthly'))} | {fmt_pct(d.get('3month'))} "
            f"| {fmt_pct(d.get('6month'))} | {fmt_pct(d.get('ytd'))} |")

def asset_row_close(name, d):
    return (f"| {name} | {fmt_price(d.get('open'))} | {fmt_price(d.get('close'))} "
            f"| {fmt_pct(d.get('daily'))} | {fmt_pct(d.get('weekly'))} "
            f"| {fmt_pct(d.get('monthly'))} | {fmt_pct(d.get('3month'))} "
            f"| {fmt_pct(d.get('6month'))} |")

def asset_row_weekly(name, d):
    return idx_row_weekly(name, d)

def etf_row_close(ticker, d):
    sector = d.get("sector", ticker)
    return (f"| {sector} | {ticker} | {fmt_price(d.get('open'))} | {fmt_price(d.get('close'))} "
            f"| {fmt_pct(d.get('daily'))} | {fmt_pct(d.get('weekly'))} "
            f"| {fmt_pct(d.get('monthly'))} | {fmt_pct(d.get('3month'))} "
            f"| {fmt_pct(d.get('6month'))} |")

def etf_row_weekly(ticker, d, sp_weekly=None):
    sector = d.get("sector", ticker)
    w = d.get("weekly")
    rel = fmt_pct(round(w - sp_weekly, 2)) if w is not None and sp_weekly is not None else "—"
    return (f"| {sector} | {ticker} | {fmt_price(d.get('week_ref'))} | {fmt_price(d.get('close'))} "
            f"| {fmt_pct(w)} | {fmt_pct(d.get('monthly'))} | {fmt_pct(d.get('3month'))} "
            f"| {fmt_pct(d.get('6month'))} | {rel} |")

AMERICAS_EX_US = {"Canada", "Brazil", "Mexico"}
EUROPE = {"Germany", "UK", "France", "Eurozone", "Switzerland", "Spain", "Italy"}


def open_global_exclude(report_date, today=None):
    """Countries left out of the Open's overnight table. On a backfilled
    date Europe's same-day row would be its full close (final 11:30 ET),
    which a 9:20 reader couldn't have had — so Europe is left out too."""
    today = today or datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    return AMERICAS_EX_US | (EUROPE if report_date < today else set())

def global_section(prices, title, pct_label, is_fresh, key="daily", exclude=()):
    """Global Market Movers section from a prices dict holding intl_<country>.
    `exclude`: countries left out entirely (e.g. the Americas from the Open
    report — they trade alongside the US, so have no 'overnight' session)."""
    rows = []
    for country, (index_name, _) in INTL_INDICES.items():
        if country in exclude:
            continue
        d = dict(prices.get(f"intl_{country}", {}) or {})
        d["country"], d["index_name"] = country, index_name
        rows.append(d)
    top, bottom, closed = global_markets.rank_global(rows, is_fresh, key=key)
    return ["", "---", ""] + global_markets.format_global_table(top, bottom, closed, title,
                                                              pct_label, key=key)

def gainer_loser_rows(items, is_gainer=True):
    """items: movers.Mover dicts. Columns: Rank | Ticker | Company | Close |
    Daily % | Volume vs Avg | Catalyst."""
    rows = []
    for i, x in enumerate(items, 1):
        vr = x.get("vol_ratio")
        rows.append(f"| {i} | {cell(x.get('ticker'))} | {cell(x.get('company'))} "
                    f"| {cell(fmt_price(x.get('close')))} | {cell(fmt_pct(x.get('pct')))} "
                    f"| {cell(f'{vr:.1f}x' if vr else None)} | — |")
    while len(rows) < 5:
        rows.append("| — | — | — | — | — | — | — |")
    return rows

def analyst_section(title, upgrades, downgrades):
    """Analyst rating-change section, or [] when there is nothing fresh.
    Each sub-table appears only if it has rows (no empty tables)."""
    if not upgrades and not downgrades:
        return []
    L = ["", "---", "", title]
    for name, items in (("Upgrades", upgrades), ("Downgrades", downgrades)):
        if not items:
            continue
        L += ["", f"### {name}",
              "| Ticker | Company | From | To | Firm | Price Target |",
              "|--------|---------|------|----|------|--------------|"]
        L += [f"| {cell(x.get('ticker'))} | {cell(x.get('company'))} | {cell(x.get('from'))} "
              f"| {cell(x.get('to'))} | {cell(x.get('firm'))} | {cell(x.get('target'))} |"
              for x in items]
    return L

def econ_rows(events, include_actual=False):
    if events is None:
        return ["| — | Calendar not available for this date | — | — | — | — | — |" if include_actual
                else "| — | Calendar not available for this date | — | — | — |"]
    rows = []
    for e in events:
        t      = e.get("time", "")
        name   = e.get("event", "")
        actual = e.get("actual", "")
        est    = e.get("forecast", "")
        prev   = e.get("previous", "")
        impact = e.get("impact", "").capitalize()
        if include_actual:
            beat_miss = ""
            if actual and est:
                try:
                    a = float(actual.replace("%","").replace("K","000").replace("M","000000"))
                    f = float(est.replace("%","").replace("K","000").replace("M","000000"))
                    beat_miss = "Beat" if a > f else ("Miss" if a < f else "In Line")
                except Exception:
                    pass
            rows.append(f"| {cell(t)} | {cell(name)} | {cell(actual)} | {cell(est)} | {cell(prev)} "
                        f"| {cell(beat_miss)} | |")   # Market Reaction: Claude's
        else:
            rows.append(f"| {cell(t)} | {cell(name)} | {cell(est)} | {cell(prev)} | {cell(impact)} |")
    if not rows:
        rows.append("| — | No scheduled US releases | — | — | — | — | — |" if include_actual
                    else "| — | No scheduled US releases | — | — | — |")
    return rows

def mover_rows(items):
    """items: movers.Mover dicts. Columns: Ticker | Company | % Change | Catalyst."""
    rows = [f"| {cell(x.get('ticker'))} | {cell(x.get('company'))} | {cell(fmt_pct(x.get('pct')))} | — |"
            for x in items]
    if not rows:
        # No extended-hours data (e.g. dates past Yahoo's ~55-day intraday
        # limit). All-dash rows get stripped by the PDF converter, leaving
        # a bare header — say so instead.
        return ["| — | Not available for this session | — | — |"]
    while len(rows) < 3:
        rows.append("| — | — | — | — |")
    return rows

def term_structure_signal(spread):
    if spread is None:
        return "—"
    return ("Backwardation = short-term fear spike" if spread > 0
            else "Contango = calm near term")


def vix_signal(val):
    if val is None:
        return ""
    if val > 30:
        return "Extreme Fear — hedging spike"
    if val > 20:
        return "Elevated — risk-off"
    if val > 15:
        return "Moderate"
    return "Low — complacency"

def fg_label_detail(score):
    if score is None:
        return ""
    if score <= 25:
        return "Extreme Fear"
    if score <= 45:
        return "Fear"
    if score <= 55:
        return "Neutral"
    if score <= 75:
        return "Greed"
    return "Extreme Greed"

# ---------------------------------------------------------------------------
# US market holidays (NYSE/Nasdaq full closures)
# ---------------------------------------------------------------------------

# NYSE 1:00 PM ET early closes (nyse.com holiday calendar).
US_EARLY_CLOSES = {
    "2026-11-27": "1:00 PM ET",
    "2026-12-24": "1:00 PM ET",
    "2027-11-26": "1:00 PM ET",
}

US_MARKET_HOLIDAYS = {
    "2026-01-01": "New Year's Day",
    "2026-01-19": "Martin Luther King Jr. Day",
    "2026-02-16": "Presidents' Day",
    "2026-04-03": "Good Friday",
    "2026-05-25": "Memorial Day",
    "2026-06-19": "Juneteenth",
    "2026-07-03": "Independence Day (observed)",
    "2026-09-07": "Labor Day",
    "2026-11-26": "Thanksgiving Day",
    "2026-12-25": "Christmas Day",
    "2027-01-01": "New Year's Day",
    "2027-01-18": "Martin Luther King Jr. Day",
    "2027-02-15": "Presidents' Day",
    "2027-03-26": "Good Friday",
    "2027-05-31": "Memorial Day",
    "2027-06-18": "Juneteenth (observed)",
    "2027-07-05": "Independence Day (observed)",
    "2027-09-06": "Labor Day",
    "2027-11-25": "Thanksgiving Day",
    "2027-12-24": "Christmas Day (observed)",
}

def market_holiday(date_str):
    """Return holiday name if US equity markets are closed on date_str, else None."""
    return US_MARKET_HOLIDAYS.get(date_str)

# ---------------------------------------------------------------------------
# Open report builder
# ---------------------------------------------------------------------------

KEY_LEVELS = [
    "## Key Levels to Watch", "",
    "| Index / Asset | Support | Resistance | Key Level | Notes |",
    "|---------------|---------|------------|-----------|-------|",
    "| S&P 500 | | | | |",
    "| Nasdaq | | | | |",
    "| BTC | | | | |",
    "| Gold | | | | |",
]


def _short(d):
    return datetime.strptime(d, "%Y-%m-%d").strftime("%a %b %-d")


def futures_prev_close(report_date):
    """{symbol: daily close of the last session before report_date}."""
    out = {}
    for sym in glance.FUTURES:
        bars = yf_bars_to_dict(yf_history(sym, period="2y"))
        before = [d for d in sorted(bars) if d < report_date]
        if before:
            out[sym] = bars[before[-1]]["c"]
    return out


def ndx_changes(report_date):
    """Nasdaq-100 (^NDX) changes as of the last session before report_date."""
    try:
        return compute_changes(yf_bars_to_dict(yf_history("^NDX", period="2y")),
                               prev_session(report_date))
    except Exception as e:
        print(f"  [^NDX] failed: {e}")
        return {}


def page1_sections(kind, report_date, prices, futures=None, week=None, futures_prev=None, ndx=None):
    """Markets at a Glance + Index Scoreboard markdown for page 1.

    prices: the dict the report's detail tables use (Open: prior session).
    futures: {"ES=F": last, ...} pre-9:30 prices (Open only), or None.
    week: (monday, friday) for the Weekly report."""
    names = list(INDICES)
    sess = (prices.get("S&P 500") or {}).get("date")
    if kind == "weekly":
        mon, fri = week
        g_label = f"Week close {_short(sess)}" if sess else "Week close"
        rows = glance.index_rows(prices, names, day_key="weekly", week_key="monthly")
        s_label = f"Week of {_short(mon)}–{_short(fri)}"
        return (glance.glance_section(prices, g_label, pct_key="weekly") + ["", "---", ""]
                + glance.scoreboard_section(rows, s_label, cols=("Week %", "Month %", "YTD %"))
                + ["", "---", ""])
    elif kind == "open":
        g_label = f"Prior close {_short(sess)}" if sess else "Prior close"
        if futures and any(futures.get(f) for f in glance.FUTURES):
            rows = glance.futures_rows(futures, prices, futures_prev or {}, ndx=ndx)
            s_label = f"Futures, pre-market {_short(report_date)}"
        else:
            rows = glance.index_rows(prices, names)
            s_label = (f"Prior close {_short(sess)} (futures unavailable)" if sess
                       else "Prior close (futures unavailable)")
    else:
        if sess and sess != report_date:
            g_label = s_label = f"Last session {_short(sess)} (market closed)"
        else:
            g_label = s_label = f"Session close, {_short(report_date)}"
        rows = glance.index_rows(prices, names)
    return (glance.glance_section(prices, g_label) + ["", "---", ""]
            + glance.scoreboard_section(rows, s_label) + ["", "---", ""])


def headlines_section(items):
    """Top Headlines table: source tag + headline exactly as published."""
    out = ["## Top Headlines", "", "| Source | Headline |", "|--------|----------|"]
    for it in items:
        tag = "MW" if it["source"] == "MarketWatch" else "CNBC"
        out.append(f"| {tag} | {it['title'].replace('|', '/')} |")
    if not items:
        out.append("| — | No headlines available for this session. |")
    return out + ["", "---", ""]


def unusual_volume_section(rows, title, session_open):
    out = [f"## {title}", "", "| Ticker | Company | Move | Volume vs 20-day Avg |",
           "|--------|---------|------|----------------------|"]
    if not session_open:
        out.append("| — | Market closed — no US session | — | — |")
    elif rows is None:
        out.append("| — | Not available — data source failed | — | — |")
    elif not rows:
        out.append("| — | No unusual volume this session. | — | — |")
    for m in (rows if session_open and rows else []):
        out.append(f"| {m['ticker']} | {cell(m.get('company'))} | {fmt_pct(m.get('pct'))} "
                   f"| {m['vol_ratio']:.1f}x |")
    return out + ["", "---", ""]


EARN_CLOSED = "| — | Market closed — no US session | — | — | — | — | — |"
EARN_FAILED = "| — | Not available — data source failed | — | — | — | — | — |"


def earnings_results_section(rows, title, reactions, names, caps=None):
    """Beat/miss table, largest companies first, at most 10 rows."""
    out = [f"## {title}", "",
           "| Ticker | Company | EPS Est | EPS Actual | Surprise | Result | Stock Reaction |",
           "|--------|---------|---------|------------|----------|--------|----------------|"]
    rows = sorted(rows, key=lambda r: -((caps or {}).get(r["ticker"]) or 0))[:10]
    for r in rows:
        eps = lambda v: f"${v:.2f}" if v is not None else "—"
        out.append(f"| {r['ticker']} | {cell(names.get(r['ticker']))} | {eps(r.get('est'))} "
                   f"| {eps(r.get('actual'))} | {cell(fmt_pct(r.get('surprise')))} "
                   f"| {earnings_results.result_label(r.get('surprise'))} "
                   f"| {cell(fmt_pct(reactions.get(r['ticker'])))} |")
    if not rows:
        out.append("| — | No S&P 500 earnings reported in this window. | — | — | — | — | — |")
    return out + ["", "---", ""]


def earnings_results_lines(kind, report_date, title, sp_changes=None):
    """Earnings Results section for one report (kind: open/close/weekly;
    weekly report_date = Monday)."""
    if kind == "close" and not is_session(report_date):
        return earnings_results_section([], title, {}, {})[:4] + [EARN_CLOSED, "", "---", ""]
    try:
        universe = market_breadth.get_sp500_universe()
        names = {u["ticker"]: u.get("company", "") for u in universe}
        start, end = earnings_results.earnings_window(kind, report_date)
        frames = earnings_results.fetch_frames([u["ticker"] for u in universe], start, end)
        rows = earnings_results.collect(frames, start, end)
        tickers = [r["ticker"] for r in rows]
        bars = market_breadth.get_sp500_bars()
        if kind == "close":
            reactions = {m["ticker"]: m["pct"] for m in (sp_changes or [])}
        elif kind == "weekly":
            reactions = earnings_results.weekly_reactions(rows, bars)
        else:
            prev_close = {}
            for t in tickers:
                try:
                    c = bars[(t, "Close")].dropna()
                except KeyError:
                    continue
                c = c[c.index < pd.Timestamp(report_date)]
                if not c.empty:
                    prev_close[t] = float(c.iloc[-1])
            intraday = movers.fetch_intraday(tickers, report_date) if tickers else None
            reactions = movers.extended_changes(intraday, prev_close, "pre", report_date)
        caps = market_breadth.get_market_caps(tickers) if tickers else {}
        print(f"  earnings results ({kind}): {tickers}")
        return earnings_results_section(rows, title, reactions, names, caps)
    except Exception as e:
        print(f"  [earnings results] failed: {e}")
        return earnings_results_section([], title, {}, {})[:4] + [EARN_FAILED, "", "---", ""]


# FOMC policy-decision dates (second day of each meeting), verified 2026-12-29
# against https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm
FOMC_MEETINGS = [
    "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17",
    "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09",
    "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09",
    "2027-07-28", "2027-09-15", "2027-10-27", "2027-11-17",
]


def next_fomc(as_of):
    nxt = next((m for m in FOMC_MEETINGS if m > as_of), None)
    if not nxt:
        return ""
    d = datetime.strptime(nxt, "%Y-%m-%d")
    return f"{(d - timedelta(days=1)).strftime('%b %-d')}–{d.strftime('%-d, %Y')}"


def fed_odds_section(path):
    out = ["## Fed Watch — Market-Implied Odds", "",
           "| Meeting | Implied Rate | Odds |", "|---------|--------------|------|"]
    for p in path:
        odds = " · ".join(f"{k} {v}%" for k, v in
                          sorted(p["odds"].items(), key=lambda kv: -kv[1]))
        out.append(f"| {_short(p['meeting'])[4:]} | {p['expected_rate']:.2f}% | {odds} |")
    if not path:
        out.append("| — | Not available for this date | — |")
    out += ["", "Market-implied, from fed funds futures (CME method). Not CME FedWatch data.",
            "", "---", ""]
    return out


def _range_mid(date):
    lo, d1 = fred_latest("DFEDTARL", date)
    hi, d2 = fred_latest("DFEDTARU", date)
    if lo is None or hi is None or d1 != d2:
        return None, None
    return (lo + hi) / 2, d1


def fed_base_rate(as_of):
    """Effective fed funds rate in force on as_of (see fedwatch.base_rate)."""
    dff, dff_date = fred_latest("DFF", as_of)
    if dff is None:
        return None
    mid_at_dff, _ = _range_mid(dff_date)
    mid_now, now_date = _range_mid(as_of)
    if mid_at_dff is None or mid_now is None:
        return None
    return fedwatch.base_rate(dff, mid_at_dff, mid_now, now_date, as_of, FOMC_MEETINGS)


def fed_odds_lines(as_of):
    """Fed odds section as of a session date (backfill-safe: futures and
    FRED values are the ones on/before as_of)."""
    try:
        futures = fedwatch.fetch_futures(
            FOMC_MEETINGS, as_of, lambda s: yf_bars_to_dict(yf_history(s, period="2y")))
        eff = fed_base_rate(as_of)
        path = fedwatch.implied_path(FOMC_MEETINGS, futures, eff, as_of) if eff is not None else []
        for p in path:
            p["odds"] = fedwatch.distribution(p["expected_rate"], eff)
        print(f"  fed odds as of {as_of}: {[(p['meeting'], p['odds']) for p in path]}")
        return fed_odds_section(path)
    except Exception as e:
        print(f"  [fed odds] failed: {e}")
        return fed_odds_section([])


def finish_report(L, kind, footer):
    """Reorder sections into reader order, then append disclaimer + footer."""
    body = report_layout.reorder("\n".join(L), kind)
    return "\n".join([body, DISCLAIMER, footer])


def build_open_report(report_date, prices, macro, pre_gainers, pre_losers,
                      upgrades, downgrades, econ_events, fg_score, fg_label,
                      earnings=None, breadth=None, street=None, prices_prior=None,
                      futures=None, futures_prev=None, headlines=None, unusual=None, ndx=None,
                      earnings_res=None, fed_odds=None):
    fdate  = datetime.strptime(report_date, "%Y-%m-%d").strftime("%m-%d-%y")
    dstr   = datetime.strptime(report_date, "%Y-%m-%d").strftime("%B %-d, %Y")
    dow    = datetime.strptime(report_date, "%Y-%m-%d").strftime("%A")
    now_et = datetime.now().strftime("%I:%M %p")

    # Everything except overnight global indices is the prior session's
    # (Open runs at 9:20 AM; the report date has no close yet).
    intl_prices = prices
    prices = prices_prior if prices_prior is not None else prices

    y10  = prices.get("10Y Yield", {}).get("close")
    y2   = macro.get("2Y Yield")
    fed  = macro.get("Fed Funds Rate")
    dxy  = prices.get("DXY", {}).get("close")
    spread_bps = compute_spread(y10, y2)

    yield_val = f"{y10:.2f}%" if y10 else ""
    y2_val    = f"{y2:.2f}%" if y2 else ""
    fed_val   = fed_range(macro)
    dxy_val   = f"{dxy:,.2f}" if dxy else ""
    spread_str = f"{spread_bps:+d} bps" if spread_bps is not None else ""
    spread_sig = spread_signal(spread_bps)

    hyg = prices.get("HYG", {})
    lqd = prices.get("LQD", {})
    vix  = prices.get("VIX", {})
    vix9 = prices.get("VIX9D", {})
    vix_val  = vix.get("close")
    vix9_val = vix9.get("close")
    vix_spread = round(vix9_val - vix_val, 2) if vix_val and vix9_val else None

    fg_str = f"{fg_score} — {fg_label or fg_label_detail(fg_score)}" if fg_score else ""

    L = []
    L += [
        f"# Market Open Report — {dstr} ({dow})",
        f"**Report Type:** Open",
        f"**Generated:** {now_et} ET",
        f"**Market Status:** {'CLOSED — ' + market_holiday(report_date) if market_holiday(report_date) else 'Pre-Market / Opening' + (' · Early close: ' + US_EARLY_CLOSES[report_date] if report_date in US_EARLY_CLOSES else '')}",
        "", "---", "",
    ] + page1_sections("open", report_date, prices, futures=futures,
                       futures_prev=futures_prev, ndx=ndx) + headlines_section(headlines or []) \
      + unusual_volume_section(unusual, "Unusual Volume — Prior Session (S&P 500)", True) \
      + (earnings_res or []) + [
        "## Market Tone",
        "**Overall:** Bullish / Cautiously Bullish / Neutral / Cautious / Bearish",
        "",
        "**TL;DR:**",
        "- ",
        "- ",
        "- ",
        "- ",
    ]
    L += global_section(intl_prices, "Global Markets — Overnight Leaders & Laggards", "Daily %",
                        lambda d: d == report_date, exclude=open_global_exclude(report_date))

    L += ["", "---", "",
        "## Major Indices — Prior Session", "",
        "| Index | Open | Close | Daily % | Weekly % | Monthly % | 3 Month % | 6 Month % |",
        "|-------|------|-------------|---------|----------|-----------|-----------|-----------|",
    ]
    for name in INDICES:
        L.append(idx_row_close(name, prices.get(name, {})))

    L += ["", "---", "",
        "## Crypto — Prior Close", "",
        "| Asset | Open | Close | Daily % | Weekly % | Monthly % | 3 Month % | 6 Month % |",
        "|-------|------|-------------|---------|----------|-----------|-----------|-----------|",
    ]
    for name in CRYPTO:
        L.append(asset_row_close(name, prices.get(name, {})))

    L += ["", "---", "",
        "## Commodities — Prior Close", "",
        "| Asset | Open | Close | Daily % | Weekly % | Monthly % | 3 Month % | 6 Month % |",
        "|-------|------|-------------|---------|----------|-----------|-----------|-----------|",
    ]
    for name in list(COMMODITIES_POLY) + list(COMMODITIES_YF):
        L.append(asset_row_close(name, prices.get(name, {})))

    L += ["", "---", "",
        "## Sector ETFs — Prior Session", "",
        "| Sector | ETF | Open | Close | Daily % | Weekly % | Monthly % | 3 Month % | 6 Month % |",
        "|--------|-----|------|-------------|---------|----------|-----------|-----------|-----------|",
    ]
    for ticker in ETFS:
        L.append(etf_row_close(ticker, prices.get(ticker, {})))

    L += ["", "---", "",
        "## Volatility & Options Sentiment", "",
        "| Indicator | Value | Signal |",
        "|-----------|-------|--------|",
        f"| VIX (30-day implied vol) | {fmt_price(vix_val)} | {vix_signal(vix_val)} |",
        f"| VIX9D (9-day implied vol) | {fmt_price(vix9_val)} | Near-term implied vol |",
        f"| VIX9D vs VIX Spread | {fmt_price(vix_spread)} | {term_structure_signal(vix_spread)} |",
        "| Equity Put/Call Ratio | — | No free data source |",
        "| Total Put/Call Ratio | — | No free data source |",
    ]

    L += format_breadth_table(breadth)

    L += ["", "---", "",
        "## Yield Curve & Credit", "",
        "| Indicator | Value | Daily Chg | Signal |",
        "|-----------|-------|-----------|--------|",
    ] + yield_rows(prices, macro, prices.get("S&P 500", {}).get("date") or report_date) + [
        f"| HYG (High Yield Corp Bond) | {fmt_price(hyg.get('open'))} | {fmt_pct(hyg.get('daily'))} | Risk appetite proxy |",
        f"| LQD (Inv. Grade Corp Bond) | {fmt_price(lqd.get('open'))} | {fmt_pct(lqd.get('daily'))} | Credit quality gauge |",
    ]

    L += ["", "---", "",
        "## Earnings Calendar — This Week", "",
        "| Day | Ticker | Company | Time | EPS Est | Rev Est | Implied Move |",
        "|-----|--------|---------|------|---------|---------|--------------|",
    ]
    L += earnings_rows(earnings or [])

    L += ["", "---", "",
        "## Today's Economic Calendar", "",
        "| Time (ET) | Event | Forecast | Previous | Importance |",
        "|-----------|-------|----------|----------|------------|",
    ]
    L += econ_rows(econ_events)

    L += ["", "---", "",
        "## Fed Watch", "",
        f"- **Next FOMC Meeting:** {next_fomc(report_date)}",
        f"- **Current Fed Funds Rate:** {fed_val}",
        f"- **Overnight Fed Commentary:**",
    ]
    L += fed_odds or []

    L += ["", "---", "",
        "## Pre-Market Movers", "",
        "### Pre-Market Gainers",
        "| Ticker | Company | % Change | Catalyst |",
        "|--------|---------|----------|---------|",
    ]
    L += mover_rows(pre_gainers)
    L += ["", "### Pre-Market Losers",
        "| Ticker | Company | % Change | Catalyst |",
        "|--------|---------|----------|---------|",
    ]
    L += mover_rows(pre_losers)

    L += street or []
    L += analyst_section("## Analyst Actions — Overnight", upgrades, downgrades)

    L += ["", "---", "",
        "## Geopolitical & Macro Developments", "",
        "- **Global:**",
        "- **US:**",
        "- **Energy Markets:**",
        f"- **Currency (DXY):** {dxy_val}",
        f"- **Bond Market (10Y Yield):** {yield_val}",
    ]

    L += ["", "---", "",
        "## Morning Setup — Key Levels to Watch", "",
        "| Index / Asset | Support | Resistance | Key Level | Notes |",
        "|---------------|---------|------------|-----------|-------|",
        "| S&P 500 | | | | |",
        "| Nasdaq | | | | |",
        "| BTC | | | | |",
        "| Gold | | | | |",
    ]

    L += ["", "---", "",
        "## Sentiment Gauges", "",
        f"- **CNN Fear & Greed Index:** {fg_str}",
        "- **AAII Sentiment (latest weekly):** — (no free data source)",
        "- **Reading:**",
    ]

    L += ["", "---", "",
        "## 1. Market Summary", "",
        "[Fill in]", "", "---", "",
        "## 2. Opportunities", "",
        "- ",
        "- ",
        "- ",
        "", "---", "",
        "## 3. Risks", "",
        "- ",
        "- ",
        "- ",
    ]

    return finish_report(L, "open", f"\n*File: `Open/Open_{fdate}.md` | Next: `Close/Close_{fdate}.md`*")

# ---------------------------------------------------------------------------
# Close report builder
# ---------------------------------------------------------------------------

def build_close_report(report_date, prices, macro, gainers, losers,
                       ah_gainers, ah_losers, upgrades, downgrades, econ_events,
                       fg_score, fg_label, breadth=None, street=None, headlines=None,
                       unusual=None, earnings_res=None, fed_odds=None):
    fdate  = datetime.strptime(report_date, "%Y-%m-%d").strftime("%m-%d-%y")
    dstr   = datetime.strptime(report_date, "%Y-%m-%d").strftime("%B %-d, %Y")
    dow    = datetime.strptime(report_date, "%Y-%m-%d").strftime("%A")
    now_et = datetime.now().strftime("%I:%M %p")

    y10  = prices.get("10Y Yield", {}).get("close")
    y2   = macro.get("2Y Yield")
    fed  = macro.get("Fed Funds Rate")
    dxy  = prices.get("DXY", {}).get("close")
    spread_bps = compute_spread(y10, y2)

    yield_val  = f"{y10:.2f}%" if y10 else ""
    y2_val     = f"{y2:.2f}%" if y2 else ""
    fed_val    = fed_range(macro)
    dxy_val    = f"{dxy:,.2f}" if dxy else ""
    spread_str = f"{spread_bps:+d} bps" if spread_bps is not None else ""
    spread_sig = spread_signal(spread_bps)

    hyg = prices.get("HYG", {})
    lqd = prices.get("LQD", {})
    vix  = prices.get("VIX", {})
    vix9 = prices.get("VIX9D", {})
    vix_val  = vix.get("close")
    vix9_val = vix9.get("close")
    vix_spread = round(vix9_val - vix_val, 2) if vix_val and vix9_val else None

    fg_str = f"{fg_score} — {fg_label or fg_label_detail(fg_score)}" if fg_score else ""

    L = []
    L += [
        f"# Market Close Report — {dstr} ({dow})",
        f"**Report Type:** Close",
        f"**Generated:** {now_et} ET",
        f"**Market Status:** {'CLOSED ALL DAY — ' + market_holiday(report_date) if market_holiday(report_date) else ('Early close: ' + US_EARLY_CLOSES[report_date] if report_date in US_EARLY_CLOSES else 'Closed')}",
        "", "---", "",
    ] + page1_sections("close", report_date, prices) + headlines_section(headlines or []) \
      + unusual_volume_section(unusual, "Unusual Volume (S&P 500)", is_session(report_date)) \
      + (earnings_res or []) + [
        "## Market Tone",
        "**Overall:** Bullish / Cautiously Bullish / Neutral / Cautious / Bearish",
        "",
        "**TL;DR:**",
        "- ",
        "- ",
        "- ",
        "- ",
        "", "---", "",
        "## Major Indices — Final", "",
        "| Index | Open | Close | Daily % | Weekly % | Monthly % | 3 Month % | 6 Month % |",
        "|-------|------|-------|---------|----------|-----------|-----------|-----------|",
    ]
    for name in INDICES:
        L.append(idx_row_close(name, prices.get(name, {})))

    L += global_section(prices, "Global Markets — Today", "Daily %",
                        lambda d: d == report_date)

    L += ["", "---", "",
        "## Crypto — 4PM ET Snapshot", "",
        "| Asset | Open | Close | Daily % | Weekly % | Monthly % | 3 Month % | 6 Month % |",
        "|-------|------|-------|---------|----------|-----------|-----------|-----------|",
    ]
    for name in CRYPTO:
        L.append(asset_row_close(name, prices.get(name, {})))

    L += ["", "---", "",
        "## Commodities — Close", "",
        "| Asset | Open | Close | Daily % | Weekly % | Monthly % | 3 Month % | 6 Month % |",
        "|-------|------|-------|---------|----------|-----------|-----------|-----------|",
    ]
    for name in list(COMMODITIES_POLY) + list(COMMODITIES_YF):
        L.append(asset_row_close(name, prices.get(name, {})))

    L += ["", "---", "",
        "## Sector ETFs — Close", "",
        "| Sector | ETF | Open | Close | Daily % | Weekly % | Monthly % | 3 Month % | 6 Month % |",
        "|--------|-----|------|-------|---------|----------|-----------|-----------|-----------|",
    ]
    for ticker in ETFS:
        L.append(etf_row_close(ticker, prices.get(ticker, {})))

    L += ["", "---", "",
        "## Volatility & Options Sentiment", "",
        "| Indicator | Value | Change | Signal |",
        "|-----------|-------|--------|--------|",
        f"| VIX Close (30-day implied vol) | {fmt_price(vix_val)} | {fmt_pct(vix.get('daily'))} | {cell(vix_signal(vix_val))} |",
        f"| VIX9D Close (9-day implied vol) | {fmt_price(vix9_val)} | {fmt_pct(vix9.get('daily'))} | Near-term implied vol |",
        f"| VIX9D vs VIX Spread | {fmt_price(vix_spread)} | — | {term_structure_signal(vix_spread)} |",
        "| Equity Put/Call Ratio (close) | — | — | No free data source |",
        "| Total Put/Call Ratio (close) | — | — | No free data source |",
    ]

    L += format_breadth_table(breadth)

    L += ["", "---", "",
        "## Yield Curve & Credit", "",
        "| Indicator | Value | Daily Chg | Signal |",
        "|-----------|-------|-----------|--------|",
    ] + yield_rows(prices, macro, prices.get("S&P 500", {}).get("date") or report_date) + [
        f"| HYG (High Yield Corp Bond) | {fmt_price(hyg.get('close'))} | {fmt_pct(hyg.get('daily'))} | Risk appetite proxy |",
        f"| LQD (Inv. Grade Corp Bond) | {fmt_price(lqd.get('close'))} | {fmt_pct(lqd.get('daily'))} | Credit quality gauge |",
    ]

    L += ["", "---", "",
        "## Top Gainers (S&P 500)", "",
        "| Rank | Ticker | Company | Close | Daily % | Volume vs Avg | Catalyst |",
        "|------|--------|---------|-------|---------|---------------|---------|",
    ]
    L += gainer_loser_rows(gainers, True) if is_session(report_date) else closed_market_rows(7)

    L += ["", "---", "",
        "## Top Losers (S&P 500)", "",
        "| Rank | Ticker | Company | Close | Daily % | Volume vs Avg | Catalyst |",
        "|------|--------|---------|-------|---------|---------------|---------|",
    ]
    L += gainer_loser_rows(losers, False) if is_session(report_date) else closed_market_rows(7)

    L += street or []
    L += analyst_section("## Analyst Actions — Today", upgrades, downgrades)

    L += ["", "---", "",
        "## Economic Releases — Today's Results", "",
        "| Time (ET) | Event | Actual | Forecast | Previous | Beat / Miss | Market Reaction |",
        "|-----------|-------|--------|----------|----------|-------------|----------------|",
    ]
    L += econ_rows(econ_events, include_actual=True)

    L += ["", "---", "",
        "## Fed Watch", "",
        f"- **Today's Fed Activity:**",
        f"- **Current Fed Funds Rate:** {fed_val}",
        f"- **Next FOMC Meeting:** {next_fomc(report_date)}",
        f"- **Notable Fed Speaker(s) Today:**",
        f"- **Key Quote:**",
    ]
    L += fed_odds or []

    L += ["", "---", "",
        "## Sentiment Gauges", "",
        f"- **CNN Fear & Greed Index:** {fg_str}",
        "- **AAII Sentiment (latest weekly):** — (no free data source)",
        "- **Reading:**",
    ]

    L += ["", "---", "",
        "## Geopolitical & Macro Developments", "",
        "- **Global:**",
        "- **US:**",
        "- **Energy Markets:**",
        f"- **Currency (DXY):** {dxy_val}",
        f"- **Bond Market (10Y Yield):** {yield_val}",
    ]

    L += ["", "---", "",
        "## After-Hours Movers (early, as of 4:20 PM ET)", "",
        "### After-Hours Gainers",
        "| Ticker | Company | % Change | Catalyst |",
        "|--------|---------|----------|---------|",
    ]
    L += mover_rows(ah_gainers)
    L += ["", "### After-Hours Losers",
        "| Ticker | Company | % Change | Catalyst |",
        "|--------|---------|----------|---------|",
    ]
    L += mover_rows(ah_losers)

    L += ["", "---", "",
        "## 1. Market Summary", "",
        "[Fill in]", "", "---", "",
        "## 2. Opportunities", "",
        "- ",
        "- ",
        "- ",
        "", "---", "",
        "## 3. Risks", "",
        "- ",
        "- ",
        "- ",
    ]

    L += ["", "---", ""] + KEY_LEVELS
    return finish_report(L, "close", f"\n*File: `Close/Close_{fdate}.md` | Previous: `Open/Open_{fdate}.md`*")

# ---------------------------------------------------------------------------
# Weekly report builder
# ---------------------------------------------------------------------------

def week_bounds(any_date_str):
    """Return (monday_str, friday_str) for the ISO week containing any_date_str."""
    d = datetime.strptime(any_date_str, "%Y-%m-%d")
    monday = d - timedelta(days=d.weekday())
    friday = monday + timedelta(days=4)
    return monday.strftime("%Y-%m-%d"), friday.strftime("%Y-%m-%d")


def build_weekly_report(week_date, raw_bars, macro_mon, macro_fri,
                        econ_week_events, upgrades, downgrades, fg_score, fg_label,
                        breadth=None, street=None, headlines=None, unusual=None,
                        earnings_res=None, fed_odds=None):
    monday_str, friday_str = week_bounds(week_date)
    monday = datetime.strptime(monday_str, "%Y-%m-%d")
    friday = datetime.strptime(friday_str, "%Y-%m-%d")
    week_dates = [(monday + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(5)]
    day_names = ["Mon", "Tue", "Wed", "Thu", "Fri"]

    fdate   = monday.strftime("%m-%d-%y")
    mon_str = monday.strftime("%B %-d")
    fri_str = friday.strftime("%B %-d, %Y")
    now_et  = datetime.now().strftime("%B %-d, %Y %I:%M %p")

    # Get Friday prices (for weekly table) and compute Mon open from bars
    fri_prices = compute_prices_for_date(raw_bars, friday_str)
    mon_prices = compute_prices_for_date(raw_bars, monday_str)

    # macro_mon is FRED as of the PRIOR Friday (week-to-date baseline).
    y10_d = fri_prices.get("10Y Yield", {})
    y10  = y10_d.get("close")
    y2   = macro_fri.get("2Y Yield")
    fed  = macro_fri.get("Fed Funds Rate")
    dxy  = fri_prices.get("DXY", {}).get("close")
    y10_mon = y10_d.get("week_ref")
    y2_mon  = macro_mon.get("2Y Yield")
    spread_bps_fri = compute_spread(y10, y2)
    spread_bps_mon = compute_spread(y10_mon, y2_mon)

    fg_str = f"{fg_score} — {fg_label or fg_label_detail(fg_score)}" if fg_score else ""

    # Count trading days (skip weekends)
    trading_days = [d for d in week_dates
                    if datetime.strptime(d, "%Y-%m-%d").weekday() < 5]
    # Remove days with no data
    trading_days_with_data = [d for d in trading_days
                               if compute_prices_for_date(raw_bars, d).get("S&P 500", {}).get("close")]

    # Daily breakdown: day-over-day % for each index
    def daily_pcts_for_index(bars_key):
        bd = raw_bars.get(bars_key, {})
        pcts = []
        for d in week_dates:
            dobj = datetime.strptime(d, "%Y-%m-%d")
            if dobj.weekday() >= 5:
                pcts.append("")
                continue
            if d not in bd:
                pcts.append("Closed" if market_holiday(d) else "—")
                continue
            dates_sorted = sorted(bd.keys())
            before = [x for x in dates_sorted if x <= d]
            if len(before) < 2:
                pcts.append("")
                continue
            cur = bd[before[-1]]["c"]
            prev = bd[before[-2]]["c"]
            pcts.append(fmt_pct(pct(cur, prev)))
        return pcts

    # Best/worst ETF for week
    etf_weekly = {}
    for ticker in ETFS:
        w = fri_prices.get(ticker, {}).get("weekly")
        if w is not None:
            etf_weekly[ticker] = w
    best_etf = max(etf_weekly, key=etf_weekly.get) if etf_weekly else ""
    worst_etf = min(etf_weekly, key=etf_weekly.get) if etf_weekly else ""
    best_sector  = ETFS.get(best_etf, best_etf)
    worst_sector = ETFS.get(worst_etf, worst_etf)

    L = []
    L += [
        f"# Weekly Market Recap — Week of {mon_str} to {fri_str}",
        f"**Report Type:** Weekly",
        f"**Generated:** {now_et} ET",
        f"**Trading Days This Week:** {len(trading_days_with_data)}",
        "", "---", "",
    ] + page1_sections("weekly", friday_str, fri_prices, week=(monday_str, friday_str)) \
      + headlines_section(headlines or []) \
      + unusual_volume_section(unusual, "Unusual Volume — Week (S&P 500)", True) \
      + (earnings_res or []) + [
        "## Market Tone",
        "**Overall:** Bullish / Cautiously Bullish / Neutral / Cautious / Bearish",
        "",
        "**TL;DR:**",
        "- ",
        "- ",
        "- ",
        "- ",
        "", "---", "",
        "## Major Indices — Week in Review", "",
        "| Index | Prev. Fri Close | Fri Close | Weekly % | Monthly % | 3 Month % | 6 Month % | YTD % |",
        "|-------|-----------------|-----------|----------|-----------|-----------|-----------|-------|",
    ]
    for name in INDICES:
        L.append(idx_row_weekly(name, fri_prices.get(name, {})))

    L += ["", "### Index Daily Breakdown",
        "| Index | Mon % | Tue % | Wed % | Thu % | Fri % | Weekly % |",
        "|-------|-------|-------|-------|-------|-------|----------|",
    ]
    for name, ticker in INDICES.items():
        pcts = daily_pcts_for_index(name)
        weekly = fmt_pct(fri_prices.get(name, {}).get("weekly"))
        L.append(f"| {name} | {' | '.join(pcts)} | {weekly} |")

    L += global_section(fri_prices, "Global Markets — Week in Review", "Weekly %",
                        lambda d: monday_str <= d <= friday_str, key="weekly")

    L += ["", "---", "",
        "## Crypto — Week in Review", "",
        "| Asset | Prev. Fri Close | Fri Close | Weekly % | Monthly % | 3 Month % | 6 Month % | YTD % |",
        "|-------|-----------------|-----------|----------|-----------|-----------|-----------|-------|",
    ]
    for name in CRYPTO:
        L.append(asset_row_weekly(name, fri_prices.get(name, {})))

    L += ["", "---", "",
        "## Commodities — Week in Review", "",
        "| Asset | Prev. Fri Close | Fri Close | Weekly % | Monthly % | 3 Month % | 6 Month % | YTD % |",
        "|-------|-----------------|-----------|----------|-----------|-----------|-----------|-------|",
    ]
    for name in list(COMMODITIES_POLY) + list(COMMODITIES_YF):
        L.append(asset_row_weekly(name, fri_prices.get(name, {})))

    L += ["", "---", "",
        "## Sector Performance — Week", "",
        "| Sector | ETF | Prev. Fri Close | Fri Close | Weekly % | Monthly % | 3 Month % | 6 Month % | Relative to S&P |",
        "|--------|-----|----------|-----------|----------|-----------|-----------|-----------|----------------|",
    ]
    for ticker in ETFS:
        L.append(etf_row_weekly(ticker, fri_prices.get(ticker, {}), fri_prices.get("S&P 500", {}).get("weekly")))
    L += [
        "",
        f"**Best sector this week:** {best_sector} ({best_etf}) {fmt_pct(etf_weekly.get(best_etf))}",
        f"**Worst sector this week:** {worst_sector} ({worst_etf}) {fmt_pct(etf_weekly.get(worst_etf))}",
        "**Sector rotation narrative:**",
    ]

    vix_fri  = fri_prices.get("VIX", {})
    vix9_fri = fri_prices.get("VIX9D", {})
    vix_mon  = mon_prices.get("VIX", {})
    vix9_mon = mon_prices.get("VIX9D", {})
    vix_fri_val  = vix_fri.get("close")
    vix9_fri_val = vix9_fri.get("close")
    vix_mon_val  = vix_fri.get("week_ref")     # prior Friday close (week-to-date)
    vix9_mon_val = vix9_fri.get("week_ref")
    vix_hi, vix_lo = week_high_low(raw_bars.get("VIX", {}), monday_str, friday_str)
    vix9_hi, vix9_lo = week_high_low(raw_bars.get("VIX9D", {}), monday_str, friday_str)

    L += ["", "---", "",
        "## Volatility & Options — Weekly", "",
        "| Indicator | Prev. Fri Close | Fri Close | Weekly Chg | Week High | Week Low |",
        "|-----------|-----------------|-----------|------------|-----------|----------|",
        f"| VIX (30-day) | {fmt_price(vix_mon_val)} | {fmt_price(vix_fri_val)} | {fmt_pct(vix_fri.get('weekly'))} | {fmt_price(vix_hi)} | {fmt_price(vix_lo)} |",
        f"| VIX9D (9-day) | {fmt_price(vix9_mon_val)} | {fmt_price(vix9_fri_val)} | {fmt_pct(vix9_fri.get('weekly'))} | {fmt_price(vix9_hi)} | {fmt_price(vix9_lo)} |",
        "",
        "**Put/Call ratio trend this week:**",
        "**Volatility interpretation:**",
    ]

    L += format_breadth_table(breadth, header="## Market Breadth — Friday Snapshot")

    hyg_fri = fri_prices.get("HYG", {})
    lqd_fri = fri_prices.get("LQD", {})
    y5_d = fri_prices.get("5Y Yield", {})
    y10_val = fmt_yield(y10)
    y10_mon_val = fmt_yield(y10_mon)
    y2_bps = round((y2 - y2_mon) * 100) if y2 is not None and y2_mon is not None else None
    spread_bps_fri = compute_spread(y10, y2)
    spread_bps_mon = compute_spread(y10_mon, y2_mon)
    spread_chg = (spread_bps_fri - spread_bps_mon
                  if spread_bps_fri is not None and spread_bps_mon is not None else None)

    L += ["", "---", "",
        "## Yield Curve & Credit — Weekly", "",
        "| Indicator | Prev. Fri Close | Fri Close | Weekly Chg | Signal |",
        "|-----------|-----------------|-----------|------------|--------|",
        f"| 2-Year Treasury Yield | {fmt_yield(y2_mon)} | {two_year_cell(macro_fri, friday_str)} | {fmt_bps(y2_bps)} | Fed-sensitive |",
        f"| 5-Year Treasury Yield | {fmt_yield(y5_d.get('week_ref'))} | {fmt_yield(y5_d.get('close'))} | {fmt_bps(bps_change(y5_d, 'week_ref'))} | Medium-term rate path |",
        f"| 10-Year Treasury Yield | {y10_mon_val} | {y10_val} | {fmt_bps(bps_change(y10_d, 'week_ref'))} | Growth / inflation |",
        f"| 2Y / 10Y Spread | {fmt_bps(spread_bps_mon)} | {fmt_bps(spread_bps_fri)} | {fmt_bps(spread_chg)} | {cell(spread_signal(spread_bps_fri))} |",
        f"| HYG (High Yield) | {fmt_price(hyg_fri.get('week_ref'))} | {fmt_price(hyg_fri.get('close'))} | {fmt_pct(hyg_fri.get('weekly'))} | Risk appetite |",
        f"| LQD (Inv. Grade) | {fmt_price(lqd_fri.get('week_ref'))} | {fmt_price(lqd_fri.get('close'))} | {fmt_pct(lqd_fri.get('weekly'))} | Credit quality |",
    ]

    L += format_weekly_movers_table(
        breadth.get("top_gainers") if breadth else None,
        "## Top Gainers of the Week (S&P 500)")
    L += format_weekly_movers_table(
        breadth.get("top_losers") if breadth else None,
        "## Top Losers of the Week (S&P 500)")

    L += street or []
    L += analyst_section("## Analyst Actions — Week in Review", upgrades, downgrades)

    L += ["", "---", "",
        "## Economic Releases — This Week", "",
        "| Day | Event | Actual | Forecast | Previous | Beat / Miss | Market Reaction |",
        "|-----|-------|--------|----------|----------|-------------|----------------|",
    ]
    known = [(d, ev) for d, ev in econ_week_events if ev is not None]
    if not known:
        L.append("| — | Calendar not available for this week | — | — | — | — | — |")
    elif not any(ev for _, ev in known):
        L.append("| — | No scheduled US releases | — | — | — | — | — |")
    else:
        for day_str, day_events in known:
            day_label = datetime.strptime(day_str, "%Y-%m-%d").strftime("%a")
            for e in day_events:
                actual = e.get("actual", "")
                est = e.get("forecast", "")
                prev = e.get("previous", "")
                beat_miss = ""
                if actual and est:
                    try:
                        a = float(actual.replace("%","").replace("K","000").replace("M","000000"))
                        f = float(est.replace("%","").replace("K","000").replace("M","000000"))
                        beat_miss = "Beat" if a > f else ("Miss" if a < f else "In Line")
                    except Exception:
                        pass
                L.append(f"| {day_label} | {cell(e.get('event'))} | {cell(actual)} | {cell(est)} "
                         f"| {cell(prev)} | {cell(beat_miss)} | |")   # Market Reaction: Claude's

    fed_val = fed_range(macro_fri)

    L += [
        "",
        "**Most market-moving release this week:**",
        "**Data trend summary:**",
    ]

    L += ["", "---", "",
        "## Fed Watch — Weekly", "",
        "- **FOMC Activity This Week:**",
        f"- **Current Fed Funds Rate:** {fed_val}",
        "- **Fed Speakers This Week:**",
        "- **Key Quotes:**",
        f"- **Next FOMC Meeting:** {next_fomc(friday_str)}",
        "- **Fed Narrative Shift This Week (if any):**",
    ]
    L += fed_odds or []

    L += ["", "---", "",
        "## Sentiment Gauges — Weekly", "",
        f"- **CNN Fear & Greed Index (Friday):** {fg_str} | Weekly trend: Rising / Falling / Stable",
        "- **AAII Sentiment (latest weekly):** — (no free data source)",
        "- **Reading:**",
    ]

    L += ["", "---", "",
        "## Geopolitical & Macro — Week in Review", "",
        "- **Global:**",
        "- **US Policy / Politics:**",
        "- **Energy Markets:**",
        f"- **Currency (DXY):** {fmt_price(dxy)} ({fmt_pct(fri_prices.get('DXY', {}).get('weekly'))} week)",
        f"- **Bond Market (10Y Yield — start / end / change):** {y10_mon_val} / {y10_val} / {fmt_bps(bps_change(y10_d, 'week_ref'))}",
        "- **Credit Markets (HYG, LQD):**",
    ]

    L += ["", "---", "",
        "## Next Week — Economic Calendar Preview", "",
        "| Day | Event | Forecast | Previous | Importance |",
        "|-----|-------|----------|----------|------------|",
        "| — | Not published yet (the free calendar posts next week's events when the week begins) | — | — | — |",
        "",
        "**Key earnings next week:**",
        "**Key Fed speakers next week:**",
    ]

    L += ["", "---", "",
        "## 1. Market Summary", "",
        "[Fill in]", "", "---", "",
        "## 2. Opportunities", "",
        "- ",
        "- ",
        "- ",
        "", "---", "",
        "## 3. Risks", "",
        "- ",
        "- ",
        "- ",
    ]

    L += ["", "---", ""] + KEY_LEVELS
    return finish_report(L, "weekly", f"\n*File: `Weekly/Weekly_{fdate}.md`*")

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

TRADING_DAYS_2026_JUN = [
    # June 2026 — Juneteenth (6/19) is a federal holiday
    "2026-06-01","2026-06-02","2026-06-03","2026-06-04","2026-06-05",
    "2026-06-08","2026-06-09","2026-06-10","2026-06-11","2026-06-12",
    "2026-06-15","2026-06-16","2026-06-17","2026-06-18",
    "2026-06-22","2026-06-23","2026-06-24","2026-06-25","2026-06-26",
]

def closed_market_rows(ncols):
    """A single row for per-company tables on a day with no US session."""
    return ["| — | Market closed — no US session |" + " — |" * (ncols - 2)]


def consensus_is_stale(as_of, today=None, max_sessions=3):
    """True when as_of is more than max_sessions trading sessions before
    today: current-only consensus would then be another date's data."""
    today = today or datetime.now().strftime("%Y-%m-%d")
    d = today
    for _ in range(max_sessions):
        d = prev_session(d)
    return as_of < d


@functools.lru_cache(maxsize=1)
def _etf_bars():
    return yf.download(list(ETFS), period="1y", progress=False, threads=True, group_by="ticker")


def street_view_lines(as_of, title, week_start=None):
    """Street View section for the session (or week) ending as_of. Never
    raises: on failure returns a one-line 'not available' section."""
    print(f"Building Street View ({as_of}{' week' if week_start else ''})...")
    try:
        sp_uni = market_breadth.get_sp500_universe()
        sp_changes = movers.daily_changes(market_breadth.get_sp500_bars(), sp_uni,
                                          as_of, week_start=week_start)
        sp_g, sp_l = movers.rank_movers(sp_changes)
        ndx_changes = movers.daily_changes(market_breadth.get_ndx_bars(),
                                           market_breadth.get_ndx_universe(),
                                           as_of, week_start=week_start)
        etf_bars = _etf_bars()
        etf_pct = {m["ticker"]: m["pct"] for m in
                   movers.daily_changes(etf_bars, [], as_of, week_start=week_start)}
        sectors = street_view.top_sectors(etf_pct, sp_changes)
        mega = market_breadth.top_by_market_cap(10)
        blocks = street_view.build_blocks(sp_g, sp_l, ndx_changes, sectors, mega,
                                          {m["ticker"]: m for m in sp_changes})
        stale = consensus_is_stale(as_of)
        consensus = {} if stale else street_view.fetch_consensus(
            [m["ticker"] for _, ms in blocks for m in ms])
        print(f"  {sum(len(ms) for _, ms in blocks)} rows, consensus for {len(consensus)}; "
              f"top sectors {[x['etf'] for x in sectors]}")
        return ["", "---", ""] + street_view.format_street_view(
            blocks, consensus, datetime.now().strftime("%Y-%m-%d"), title, stale=stale)
    except Exception as e:
        print(f"  [street view] failed: {e}")
        return ["", "---", "", f"## {title}", "", "Street View data not available."]


def is_session(date_str):
    """True if US equities actually trade on date_str (weekday, not a
    full-closure holiday)."""
    return is_trading_day(date_str) and not market_holiday(date_str)


def prev_session(date_str):
    """The last US trading session strictly before date_str."""
    d = datetime.strptime(date_str, "%Y-%m-%d") - timedelta(days=1)
    while not is_session(d.strftime("%Y-%m-%d")):
        d -= timedelta(days=1)
    return d.strftime("%Y-%m-%d")


def is_trading_day(date_str):
    d = datetime.strptime(date_str, "%Y-%m-%d")
    if d.weekday() >= 5:
        return False
    # Juneteenth 2026
    if date_str == "2026-06-19":
        return False
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=None)
    parser.add_argument("--dates", nargs="+", default=None)
    parser.add_argument("--type", choices=["open", "close", "both", "weekly", "all"],
                        default="both")
    args = parser.parse_args()

    if args.dates:
        dates = sorted([d for d in args.dates if is_trading_day(d)])
    else:
        d = args.date or datetime.now().strftime("%Y-%m-%d")
        dates = [d]

    report_type = args.type

    print(f"\n=== GlobalMarkets Investor Report Generator ===")
    print(f"Dates: {', '.join(dates)}")
    print(f"Type : {report_type}")
    print(f"APIs : Polygon={'✓' if POLYGON_KEY else '✗'}  "
          f"AV={'✓' if AV_KEY else '✗'}  "
          f"FRED={'✓' if FRED_KEY else '✗'}\n")



    # One bar fetch per run (400 days back covers YTD for every backfill date).
    lookback_start = (datetime.strptime(dates[0], "%Y-%m-%d") - timedelta(days=400)).strftime("%Y-%m-%d")
    end_date = (datetime.strptime(dates[-1], "%Y-%m-%d") + timedelta(days=6)).strftime("%Y-%m-%d")
    raw_bars = fetch_bars_all(lookback_start, end_date)
    get_prices = lambda d: compute_prices_for_date(raw_bars, d)
    print("Fetching headlines (CNBC, MarketWatch RSS)...")
    news_items = news_feeds.fetch_all()

    # Economic calendar cache is per-session (current week only from FF)
    # For dates (generate Open/Close)
    if report_type in ("open", "close", "both", "all"):
        for report_date in dates:
            if not is_trading_day(report_date):
                print(f"  Skipping {report_date} (non-trading day)")
                continue

            fdate    = datetime.strptime(report_date, "%Y-%m-%d").strftime("%m-%d-%y")
            day_name = datetime.strptime(report_date, "%Y-%m-%d").strftime("%A")
            print(f"\n--- {report_date} ({day_name}) ---")

            fg_score, fg_label = fetch_fear_greed(report_date)
            prices  = get_prices(report_date)
            macro   = fetch_fred(report_date)
            upgr, downgr = street_view.fetch_analyst_actions(report_date)
            econ    = fetch_economic_calendar(report_date)
            breadth = market_breadth.fetch_market_breadth(report_date)

            if report_type in ("open", "both", "all"):
                pre_g, pre_l = movers.fetch_extended_movers("pre", report_date, n=3)
                earn = fetch_earnings_calendar(report_date)
                content = build_open_report(report_date, prices, macro,
                                            pre_g, pre_l, upgr, downgr, econ,
                                            fg_score, fg_label, earnings=earn,
                                            breadth=breadth,
                                            prices_prior=get_prices(prev_session(report_date)),
                                            unusual=movers.unusual_volume(movers.daily_changes(
                                                market_breadth.get_sp500_bars(),
                                                market_breadth.get_sp500_universe(),
                                                prev_session(report_date))),
                                            fed_odds=fed_odds_lines(prev_session(report_date)),
                                            earnings_res=earnings_results_lines(
                                                "open", report_date,
                                                "Earnings Results — Overnight & Pre-Market"),
                                            futures=movers.last_price_before(
                                                movers.fetch_intraday(list(glance.FUTURES), report_date),
                                                report_date),
                                            futures_prev=futures_prev_close(report_date),
                                            ndx=ndx_changes(report_date),
                                            headlines=news_feeds.top_headlines(
                                                news_items, *news_feeds.report_window("Open_", report_date)),
                                            street=street_view_lines(
                                                prev_session(report_date),
                                                "Street View — How Wall Street Sees the Last Session's Movers "
                                                f"({datetime.strptime(prev_session(report_date), '%Y-%m-%d').strftime('%a %b %-d')})"))
                out = REPORTS_DIR / "Open" / f"Open_{fdate}.md"
                out.write_text(content)
                print(f"  ✓ Open  → {out}")

            if report_type in ("close", "both", "all"):
                sp_changes = movers.daily_changes(
                    market_breadth.get_sp500_bars(),
                    market_breadth.get_sp500_universe(), report_date)
                gainers, losers = movers.rank_movers(sp_changes)
                ah_g, ah_l = movers.fetch_extended_movers("post", report_date, n=3)
                print(f"  S&P 500 movers: +{[m['ticker'] for m in gainers]} "
                      f"-{[m['ticker'] for m in losers]}")
                content = build_close_report(report_date, prices, macro,
                                             gainers, losers, ah_g, ah_l,
                                             upgr, downgr, econ, fg_score, fg_label,
                                             breadth=breadth,
                                             unusual=movers.unusual_volume(sp_changes),
                                             fed_odds=fed_odds_lines(report_date),
                                             earnings_res=earnings_results_lines(
                                                 "close", report_date, "Earnings Results", sp_changes),
                                             headlines=news_feeds.top_headlines(
                                                 news_items, *news_feeds.report_window("Close_", report_date)),
                                             street=(street_view_lines(
                                                 report_date, "Street View — How Wall Street Sees Today's Movers")
                                                 if is_session(report_date) else None))
                out = REPORTS_DIR / "Close" / f"Close_{fdate}.md"
                out.write_text(content)
                print(f"  ✓ Close → {out}")

    # Weekly reports
    if report_type in ("weekly", "all"):
        # Find unique week Mondays covered by dates
        weeks_seen = set()
        for d in dates:
            monday, _ = week_bounds(d)
            weeks_seen.add(monday)

        for monday_str in sorted(weeks_seen):
            friday_str = (datetime.strptime(monday_str, "%Y-%m-%d") + timedelta(days=4)).strftime("%Y-%m-%d")
            print(f"\n--- Weekly: {monday_str} → {friday_str} ---")

            # Collect econ events for the whole week
            week_dates = [(datetime.strptime(monday_str, "%Y-%m-%d") + timedelta(days=i)).strftime("%Y-%m-%d")
                          for i in range(5)]
            econ_week = [(d, fetch_economic_calendar(d)) for d in week_dates
                         if is_trading_day(d)]

            fg_score, fg_label = fetch_fear_greed(friday_str)
            prior_friday = (datetime.strptime(monday_str, "%Y-%m-%d") - timedelta(days=3)).strftime("%Y-%m-%d")
            macro_mon = fetch_fred(prior_friday)  # week-to-date baseline
            macro_fri = fetch_fred(friday_str)
            upgr, downgr = street_view.fetch_analyst_actions(friday_str, start=monday_str)

            week_breadth = market_breadth.fetch_market_breadth(friday_str, week_start=monday_str)
            content = build_weekly_report(
                monday_str, raw_bars, macro_mon, macro_fri,
                econ_week, upgr, downgr, fg_score, fg_label,
                breadth=week_breadth,
                unusual=movers.unusual_volume(movers.daily_changes(
                    market_breadth.get_sp500_bars(), market_breadth.get_sp500_universe(),
                    friday_str, week_start=monday_str)),
                earnings_res=earnings_results_lines("weekly", monday_str, "Earnings Results — Week"),
                fed_odds=fed_odds_lines(friday_str),
                headlines=news_feeds.top_headlines(
                    news_items, *news_feeds.report_window("Weekly_", monday_str)),
                street=street_view_lines(friday_str, "Street View — The Week's Movers",
                                         week_start=monday_str)
            )
            fdate = datetime.strptime(monday_str, "%Y-%m-%d").strftime("%m-%d-%y")
            out = REPORTS_DIR / "Weekly" / f"Weekly_{fdate}.md"
            out.write_text(content)
            print(f"  ✓ Weekly → {out}")

    print("\nDone. Manual sections to complete: Market Tone, Market Summary, Opportunities,")
    print("Risks, Key Levels, Market Breadth, Put/Call Ratio, Fed Watch details,")
    print("Geopolitical/Macro, Earnings Calendar, AAII Sentiment, Weekly Top Gainers/Losers.")


if __name__ == "__main__":
    main()
