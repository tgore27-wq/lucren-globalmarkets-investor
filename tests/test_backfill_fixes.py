"""Final-review fixes: no other date's data on a report date."""
from datetime import datetime, timezone

import generate_report as gr
import movers
import street_view as sv


def _ms(day):
    return datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000


CNN = {"fear_and_greed": {"score": 52.3, "rating": "neutral"},
       "fear_and_greed_historical": {"data": [
           {"x": _ms("2026-12-23"), "y": 61.6, "rating": "greed"},
           {"x": _ms("2026-12-24"), "y": 58.2, "rating": "greed"},
           {"x": _ms("2026-12-28") + 3600e3, "y": 52.3, "rating": "neutral"}]}}


def test_fear_greed_picks_report_date():
    assert gr.pick_fear_greed(CNN, "2026-12-24", today="2026-12-28") == (58, "Greed")


def test_fear_greed_missing_past_date_is_none():
    assert gr.pick_fear_greed(CNN, "2026-12-25", today="2026-12-28") == (None, "")


def test_fear_greed_today_uses_current():
    assert gr.pick_fear_greed(CNN, "2026-12-28", today="2026-12-28") == (52, "Neutral")


def test_holiday_close_movers_closed_row():
    rows = gr.closed_market_rows(7)
    assert rows == ["| — | Market closed — no US session | — | — | — | — | — |"]


def test_daily_changes_skips_ticker_missing_target_bar(make_bars):
    bars = make_bars({"AAA": [10, 12, float("nan")], "BBB": [10, 10, 10.5]})
    uni = [{"ticker": t, "company": t, "sector": ""} for t in ("AAA", "BBB")]
    ch = movers.daily_changes(bars, uni, "2026-12-16")
    assert [m["ticker"] for m in ch] == ["BBB"]


def test_street_view_stale_hides_consensus():
    cons = {"NVDA": {"buy": 51, "hold": 12, "sell": 2, "mean": 233.0, "current": 141.0}}
    m = {"ticker": "NVDA", "company": "Nvidia", "pct": 1.0}
    lines = sv.format_street_view([("Mega-Caps", [m])], cons, "2026-12-28", "Street View", stale=True)
    assert "| NVDA | Nvidia | +1.00% | — | — | — |" in lines
    assert any("current-only" in l for l in lines)


def test_consensus_is_stale():
    assert gr.consensus_is_stale("2026-10-13", today="2026-12-28") is True
    assert gr.consensus_is_stale("2026-12-24", today="2026-12-28") is False


def test_post_window_matches_label():
    assert movers.SESSION_WINDOWS["post"] == ("16:00", "16:19")


def test_upgrades_frame_memoized(monkeypatch):
    import yfinance as yf
    calls = []

    class T:
        def __init__(self, t):
            calls.append(t)
            self.upgrades_downgrades = None
    monkeypatch.setattr(yf, "Ticker", T)
    sv._upgrades_frame.cache_clear()
    sv._upgrades_frame("AAA"); sv._upgrades_frame("AAA")
    assert calls == ["AAA"]


def test_holiday_close_report_uses_closed_rows():
    text = (gr.build_close_report("2026-12-25", {}, {}, [{"ticker": "OLD", "company": "", "close": 1.0, "pct": 1.0, "vol_ratio": None}],
                                            [], [], [], [], [], [], None, ""))
    assert "OLD" not in text and text.count("Market closed — no US session") == 3  # gainers, losers, unusual volume
