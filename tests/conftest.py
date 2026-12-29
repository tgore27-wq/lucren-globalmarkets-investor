import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _make_bars(closes, volumes=None, start="2026-12-14"):
    """Build a yfinance-style multi-ticker frame: (ticker, field) columns,
    one business-day row per close."""
    n = max(len(v) for v in closes.values())
    idx = pd.bdate_range(start, periods=n)
    cols = {}
    for t, vals in closes.items():
        vals = list(vals) + [float("nan")] * (n - len(vals))
        cols[(t, "Close")] = vals
        vol = (volumes or {}).get(t, [1_000_000] * n)
        cols[(t, "Volume")] = list(vol) + [float("nan")] * (n - len(vol))
    df = pd.DataFrame(cols, index=idx)
    df.columns = pd.MultiIndex.from_tuples(df.columns)
    return df


@pytest.fixture
def make_bars():
    return _make_bars
