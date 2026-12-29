"""Final whole-branch review findings: each test reproduces one finding."""
import sys, types
import pytest
import fedwatch, movers, earnings_results
import generate_report as gr


# C1: after a rate decision, the base must be the new range, not the lagging DFF
def test_base_rate_uses_current_range_plus_dff_spread():
    b = fedwatch.base_rate(dff=3.88, mid_at_dff=3.875, mid_now=3.625,
                           mid_now_date="2026-12-10", as_of="2026-12-10",
                           meetings=["2026-12-09"])
    assert b == pytest.approx(3.63)


def test_base_rate_none_when_new_range_not_posted():
    assert fedwatch.base_rate(3.88, 3.875, 3.875, "2026-12-09", "2026-12-09",
                              ["2026-12-09"]) is None


# I2: a late-month meeting followed by a meeting next month uses its own contract
def test_late_month_meeting_with_meeting_next_month():
    r0 = 4.125
    fut = {fedwatch.contract_symbol(2027, 10): 100 - r0,
           fedwatch.contract_symbol(2027, 11): 100 - (r0 - 0.25 * 13 / 30),
           fedwatch.contract_symbol(2027, 12): 100 - (r0 - 0.25)}
    p = fedwatch.implied_path(["2027-10-27", "2027-11-17"], fut, r0, "2027-10-01")
    assert p[0]["expected_rate"] == pytest.approx(r0)
    assert p[1]["expected_rate"] == pytest.approx(r0 - 0.25)


# I3: Close on a holiday says no session, never the prior day's reactions
def test_close_earnings_on_holiday_is_closed():
    lines = gr.earnings_results_lines("close", "2026-11-26", "Earnings Results")
    assert any("Market closed — no US session" in l for l in lines)


# I4: a failed source never reads as "none happened"
def test_earnings_failure_is_not_available(monkeypatch):
    def boom():
        raise RuntimeError("down")
    monkeypatch.setattr(gr.market_breadth, "get_sp500_universe", boom)
    lines = "\n".join(gr.earnings_results_lines("close", "2026-12-24", "Earnings Results"))
    assert "Not available — data source failed" in lines
    assert "No S&P 500 earnings" not in lines


def test_unusual_volume_no_data_is_none():
    assert movers.unusual_volume([]) is None
    lines = "\n".join(gr.unusual_volume_section(None, "Unusual Volume (S&P 500)", True))
    assert "Not available — data source failed" in lines


# I5: failed lookups are not cached; a mass failure raises
def test_failed_lookups_not_cached_and_mass_failure_raises(monkeypatch, tmp_path):
    fake = types.ModuleType("yfinance")
    class T:
        def __init__(self, t): pass
        def get_earnings_dates(self, limit=8): raise RuntimeError("429")
    fake.Ticker = T
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    monkeypatch.setattr(earnings_results, "CACHE", tmp_path / "c.json")
    monkeypatch.setattr(earnings_results, "_CACHE", None)
    with pytest.raises(RuntimeError):
        earnings_results.fetch_frames([f"T{i}" for i in range(40)], "2026-12-23", "2026-12-24")
    assert not any(k.startswith("T") for k in (earnings_results._CACHE or {}))


# I6: a backfilled Open can't show Europe's same-day close as "overnight"
def test_open_backfill_excludes_europe():
    ex = gr.open_global_exclude("2026-12-24", today="2026-12-29")
    assert {"Germany", "UK", "France", "Canada"} <= ex and "Japan" not in ex
    assert "Germany" not in gr.open_global_exclude("2026-12-29", today="2026-12-29")
