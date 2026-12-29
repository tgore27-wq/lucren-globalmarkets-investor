from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

import earnings_results as er
import generate_report as gr

NY = ZoneInfo("America/New_York")


def _frame(rows):
    idx = pd.DatetimeIndex([pd.Timestamp(t, tz=NY) for t, *_ in rows], name="Earnings Date")
    return pd.DataFrame([r[1:] for r in rows], index=idx,
                        columns=["EPS Estimate", "Reported EPS", "Surprise(%)"])


def test_window_close():
    s, e = er.earnings_window("close", "2026-12-24")
    assert s == datetime(2026, 12, 23, 16, 0, tzinfo=NY)
    assert e == datetime(2026, 12, 24, 16, 0, tzinfo=NY)


def test_window_open_and_weekly():
    s, e = er.earnings_window("open", "2026-12-28")
    assert (s, e) == (datetime(2026, 12, 24, 16, 0, tzinfo=NY), datetime(2026, 12, 28, 9, 30, tzinfo=NY))
    s, e = er.earnings_window("weekly", "2026-12-14")
    assert (s, e) == (datetime(2026, 12, 11, 16, 0, tzinfo=NY), datetime(2026, 12, 18, 16, 0, tzinfo=NY))


def test_collect_filters_window_and_unreported():
    frames = {"NKE": _frame([("2026-12-17 16:00", 0.37, 0.37, -0.85),
                             ("2027-03-30 16:00", 0.23, float("nan"), float("nan"))]),
              "MU": _frame([("2026-12-17 16:00", 3.9, float("nan"), float("nan"))]),
              "FDX": _frame([("2026-12-16 16:00", 4.0, 4.2, 5.0)])}
    s, e = er.earnings_window("close", "2026-12-18")
    got = er.collect(frames, s, e)
    assert [(r["ticker"], r["actual"], r["surprise"]) for r in got] == [("NKE", 0.37, -0.85)]


def test_result_label():
    assert er.result_label(2.5) == "Beat"
    assert er.result_label(-0.85) == "In line"
    assert er.result_label(-3) == "Miss"
    assert er.result_label(float("nan")) == "—"


def test_reaction_session():
    amc = datetime(2026, 12, 17, 16, 0, tzinfo=NY)
    bmo = datetime(2026, 12, 17, 7, 0, tzinfo=NY)
    assert er.reaction_session(amc) == "2026-12-18"
    assert er.reaction_session(bmo) == "2026-12-17"
    assert er.reaction_session(datetime(2026, 12, 24, 16, 0, tzinfo=NY)) == "2026-12-28"


def test_open_reaction_dash_when_no_premarket():
    rows = [{"ticker": "NKE", "when": datetime(2026, 12, 17, 16, 0, tzinfo=NY),
             "est": 0.37, "actual": 0.37, "surprise": -0.85}]
    lines = gr.earnings_results_section(rows, "Earnings Results — Overnight & Pre-Market",
                                        reactions={}, names={"NKE": "Nike"})
    assert "| NKE | Nike | $0.37 | $0.37 | -0.85% | In line | — |" in lines


def test_weekly_reaction_next_session_for_after_close():
    idx = pd.bdate_range("2026-12-14", periods=5)
    bars = pd.DataFrame({("NKE", "Close"): [100, 100, 100, 100, 90.0]}, index=idx)
    bars.columns = pd.MultiIndex.from_tuples(bars.columns)
    rows = [{"ticker": "NKE", "when": datetime(2026, 12, 17, 16, 0, tzinfo=NY)}]
    assert er.weekly_reactions(rows, bars) == {"NKE": -10.0}


def test_earnings_results_empty():
    lines = gr.earnings_results_section([], "Earnings Results", reactions={}, names={})
    assert "| — | No S&P 500 earnings reported in this window. | — | — | — | — | — |" in lines


def test_cache_roundtrip_mixed_dst_offsets():
    df = _frame([("2026-12-17 16:00", 0.37, 0.37, -0.85), ("2026-06-30 16:00", 0.13, 0.72, 466.13)])
    back = er._json_to_frame(er._frame_to_json(df))
    assert list(back.index) == list(df.index)
    assert back.iloc[0]["Reported EPS"] == 0.37


def test_stale_tickers_only_pending_in_window():
    cache = {"NKE": er._frame_to_json(_frame([("2026-12-17 16:00", 0.37, float("nan"), float("nan"))])),
             "AAPL": er._frame_to_json(_frame([("2026-10-30 16:00", 1.7, 1.8, 5.0)])),
             "FDX": er._frame_to_json(_frame([("2026-12-17 16:00", 4.0, 4.2, 5.0)]))}
    s, e = er.earnings_window("close", "2026-12-18")
    assert er.stale_tickers(["NKE", "AAPL", "FDX", "MU"], cache, s, e) == ["NKE", "MU"]


def test_cache_expiry_uses_stored_fetch_time(tmp_path, monkeypatch):
    import json, time as _t
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"fetched": _t.time() - 8 * 24 * 3600,
                             "data": {"NKE": er._frame_to_json(_frame([("2026-10-01 16:00", 1, 1, 0)]))}}))
    monkeypatch.setattr(er, "CACHE", f)
    monkeypatch.setattr(er, "_CACHE", None)
    assert er._load_cache() == {}          # older than a week -> start fresh, even if mtime is new


def test_failed_lookup_cached_empty_not_stale():
    cache = {"BRK.B": []}
    s, e = er.earnings_window("close", "2026-12-18")
    assert er.stale_tickers(["BRK.B"], cache, s, e) == []
