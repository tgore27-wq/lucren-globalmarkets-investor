import pandas as pd
import glance
import movers
import generate_report as gr


def _rows(lines):
    return [l for l in lines if l.startswith("| ") and not l.startswith("| Item") and not l.startswith("|--")]


def test_glance_formats():
    prices = {"5Y Yield": {"close": 4.862, "daily": -0.3},
              "WTI Crude Oil": {"close": 80.93, "daily": -0.44},
              "Bitcoin (BTC)": {"close": 49187.5, "daily": 4.66},
              "DXY": {"close": 98.4, "daily": 0.1}}
    lines = glance.glance_section(prices, "Session close, Thu Dec 24")
    assert lines[0] == "## Markets at a Glance"
    assert "As of Session close, Thu Dec 24" in lines
    for row in ["| 5Y | 4.86% | — |", "| Oil | $80.93 | -0.44% |",
                "| Bitcoin | $49,188 | +4.66% |", "| Dollar (DXY) | 98.40 | +0.10% |"]:
        assert row in lines


def test_glance_missing_item_dash():
    rows = _rows(glance.glance_section({}, "x"))
    assert len(rows) == 9
    assert all(r.split("|")[2].strip() == "—" for r in rows)
    assert all("|  |" not in r for r in rows)


def test_futures_rows():
    prior = {"S&P 500": {"close": 7430.93, "weekly": 1.78, "ytd": 8.55}}
    # Day % is futures vs the future's own prior-session close (NQ tracks the
    # Nasdaq-100, not the Composite, so index closes can't be the base).
    rows = glance.futures_rows({"ES=F": 7480.5, "NQ=F": 28086.25}, prior,
                               {"ES=F": 7430.93, "NQ=F": 27900.0})
    sp = next(r for r in rows if r["name"] == "S&P 500")
    assert sp["level"] == 7480.5 and round(sp["day"], 2) == 0.67
    assert sp["week"] == 1.78 and sp["ytd"] == 8.55
    nq = next(r for r in rows if r["name"] == "Nasdaq-100")
    assert round(nq["day"], 2) == 0.67


def test_futures_rows_no_prev_close_is_dash():
    rows = glance.futures_rows({"NQ=F": 28086.25}, {"Nasdaq": {"close": 25187.15}}, {})
    assert next(r for r in rows if r["name"] == "Nasdaq-100")["day"] is None


def test_nasdaq_futures_tile_uses_ndx_week_ytd_not_composite():
    prior = {"Nasdaq": {"close": 25091.0, "weekly": -0.38, "ytd": 7.95}}
    ndx = {"weekly": -0.51, "ytd": 12.40}
    rows = glance.futures_rows({"NQ=F": 28139.5}, prior, {"NQ=F": 28184.0}, ndx=ndx)
    nq = next(r for r in rows if r["name"] == "Nasdaq-100")
    assert (nq["week"], nq["ytd"]) == (-0.51, 12.40)
    rows = glance.futures_rows({"NQ=F": 28139.5}, prior, {"NQ=F": 28184.0})
    nq = next(r for r in rows if r["name"] == "Nasdaq-100")
    assert nq["week"] is None and nq["ytd"] is None  # never the Composite's


def test_scoreboard_open_fallback_label():
    prior = {"S&P 500": {"close": 7430.93, "daily": 0.71, "weekly": 1.78, "ytd": 8.55,
                         "date": "2026-12-24"}}
    text = gr.build_open_report("2026-12-28", {}, {}, [], [], [], [], [], None, "",
                                prices_prior=prior, futures=None)
    sec = text.split("## Index Scoreboard", 1)[1].split("\n## ", 1)[0]
    label = [l for l in sec.splitlines() if l.strip()][0]
    assert label.startswith("Prior close") and "(futures unavailable)" in label
    assert "| S&P 500 | 7,430.93 | +0.71% | +1.78% | +8.55% |" in sec


def test_glance_holiday_uses_last_session():
    prices = {"S&P 500": {"close": 7430.93, "date": "2026-12-24", "daily": 0.71}}
    text = gr.build_close_report("2026-12-25", prices, {}, [], [], [], [], [], [], [], None, "")
    sec = text.split("## Markets at a Glance", 1)[1].split("\n## ", 1)[0]
    assert "Thu Dec 24" in sec and "market closed" in sec


def test_last_price_before():
    idx = pd.DatetimeIndex(["2026-12-28 08:00", "2026-12-28 09:25", "2026-12-28 09:35"],
                           tz="America/New_York")
    cols = pd.MultiIndex.from_tuples([("ES=F", "Close")])
    df = pd.DataFrame([[7400.0], [7410.0], [7420.0]], index=idx, columns=cols)
    assert movers.last_price_before(df, "2026-12-28") == {"ES=F": 7410.0}


def test_glance_weekly_uses_week_change():
    prices = {"Bitcoin (BTC)": {"close": 49873.28, "daily": 1.41, "weekly": 7.48}}
    lines = glance.glance_section(prices, "Week close", pct_key="weekly")
    assert "| Item | Value | Week % |" in lines and "| Bitcoin | $49,873 | +7.48% |" in lines


def test_weekly_scoreboard_week_month_ytd():
    prices = {"S&P 500": {"close": 7430.93, "daily": 0.71, "weekly": 1.78, "monthly": 3.19,
                          "ytd": 8.55, "date": "2026-12-24"}}
    lines = gr.page1_sections("weekly", "2026-12-25", prices, week=("2026-12-21", "2026-12-25"))
    assert "| Index | Level | Week % | Month % | YTD % |" in lines
    assert "| S&P 500 | 7,430.93 | +1.78% | +3.19% | +8.55% |" in lines


def test_tile_sub_labels_follow_headers():
    import convert_to_pdf as cp
    rows = [{"name": "S&P 500", "level": 1.0, "day": 1.0, "week": 2.0, "ytd": 3.0}]
    md = "\n".join(["# T", "", "---", ""] + glance.scoreboard_section(rows, "x", cols=("Week %", "Month %", "YTD %")))
    html = cp.render_html(md)
    assert "<b>Month</b>" in html and "<b>YTD</b>" in html


def test_open_report_nasdaq100_tile_end_to_end():
    prior = {"S&P 500": {"close": 7419.0, "daily": -0.2, "weekly": -0.16, "ytd": 8.38, "date": "2026-12-28"},
             "Nasdaq": {"close": 25091.0, "daily": -0.3, "weekly": -0.38, "ytd": 7.95, "date": "2026-12-28"}}
    text = gr.build_open_report("2026-12-29", {}, {}, [], [], [], [], [], None, "",
                                prices_prior=prior, futures={"ES=F": 7479.0, "NQ=F": 28139.5},
                                futures_prev={"ES=F": 7480.5, "NQ=F": 28184.6},
                                ndx={"weekly": -0.51, "ytd": 12.40})
    sec = text.split("## Index Scoreboard", 1)[1].split("\n## ", 1)[0]
    assert "| Nasdaq-100 | 28,139.50 | -0.16% | -0.51% | +12.40% |" in sec
    assert "| Nasdaq |" not in sec
