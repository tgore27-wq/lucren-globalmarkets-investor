"""Market-implied FOMC odds from 30-day fed funds futures (CME's method).

Each ZQ contract settles at 100 - the month's average effective fed funds
rate. For a meeting on day d of an N-day month, with rate r0 going in and r1
after:  avg = r0*d/N + r1*(N-d)/N.  Solve for r1; if the meeting is in the
month's last 7 days the month says little, so use next month's contract
(r1 = 100 - next). The implied move vs the current effective rate, in 25 bp
steps, is split between the two nearest outcomes. Labelled as market-implied
(not CME FedWatch data).
"""
import calendar
import math
from datetime import datetime

MONTH_CODES = "FGHJKMNQUVXZ"
STEP = 0.25
BUCKETS = {-2: "≥50 bp cut", -1: "25 bp cut", 0: "Hold", 1: "25 bp hike", 2: "≥50 bp hike"}


def contract_symbol(year, month):
    return f"ZQ{MONTH_CODES[month - 1]}{year % 100:02d}.CBT"


def _next_month(y, m):
    return (y + 1, 1) if m == 12 else (y, m + 1)


def base_rate(dff, mid_at_dff, mid_now, mid_now_date, as_of, meetings):
    """Effective rate in force on as_of: the current target-range midpoint
    plus DFF's usual spread to its range (DFF posts a day late and lags a
    decision). None when a decision on/before as_of postdates the range
    observation — the new range isn't known yet, so no guess."""
    if any(mid_now_date <= m <= as_of for m in meetings):
        return None
    return mid_now + (dff - mid_at_dff)


def implied_path(meetings, futures, start_rate, as_of, n=2):
    """[{meeting, expected_rate}] for the next n meetings after as_of;
    [] if any needed contract price is missing."""
    upcoming = [m for m in sorted(meetings) if m > as_of][:n]
    out, r0 = [], start_rate
    for m in upcoming:
        d = datetime.strptime(m, "%Y-%m-%d")
        N = calendar.monthrange(d.year, d.month)[1]
        nxt = "%04d-%02d" % _next_month(d.year, d.month)
        if d.day > N - 7 and not any(x.startswith(nxt) for x in meetings):
            price = futures.get(contract_symbol(*_next_month(d.year, d.month)))
            if price is None:
                return []
            r1 = 100 - price
        else:
            price = futures.get(contract_symbol(d.year, d.month))
            if price is None:
                return []
            avg = 100 - price
            r1 = (avg - r0 * d.day / N) / ((N - d.day) / N)
        out.append({"meeting": m, "expected_rate": r1})
        r0 = r1
    return out


def _round_to_100(probs):
    """Largest-remainder rounding of {k: share 0..1} to integer % summing to 100."""
    raw = {k: v * 100 for k, v in probs.items()}
    floor = {k: int(math.floor(v)) for k, v in raw.items()}
    short = 100 - sum(floor.values())
    for k in sorted(raw, key=lambda k: raw[k] - floor[k], reverse=True)[:short]:
        floor[k] += 1
    return floor


def distribution(expected_rate, base_rate):
    """Cumulative odds after a meeting vs base_rate: {bucket: %}, buckets
    under 1% dropped. Moves of 2+ steps fold into the ≥50 bp buckets."""
    steps = (expected_rate - base_rate) / STEP
    sign = 1 if steps >= 0 else -1
    n = math.floor(abs(steps))
    frac = abs(steps) - n
    shares = {}
    for k, p in ((sign * n, 1 - frac), (sign * (n + 1), frac)):
        b = BUCKETS[max(-2, min(2, k))]
        shares[b] = shares.get(b, 0) + p
    pct = _round_to_100(shares)
    return {b: v for b, v in pct.items() if v >= 1}


def fetch_futures(meetings, as_of, history):
    """{symbol: last daily close on/before as_of} for the contracts the next
    two meetings need. history(symbol) -> {YYYY-MM-DD: {"c": close}}."""
    syms = set()
    for m in [x for x in sorted(meetings) if x > as_of][:2]:
        d = datetime.strptime(m, "%Y-%m-%d")
        syms.add(contract_symbol(d.year, d.month))
        syms.add(contract_symbol(*_next_month(d.year, d.month)))
    out = {}
    for s in syms:
        bars = history(s)
        before = [k for k in sorted(bars) if k <= as_of]
        if before:
            out[s] = bars[before[-1]]["c"]
    return out
