import generate_report as gr

NARRATIVE_OK = {"Key Levels to Watch", "Morning Setup — Key Levels to Watch"}

PRICES = {n: {"close": 100.0, "open": 99.0, "daily": 1.0, "weekly": 2.0, "monthly": 3.0,
              "3month": 4.0, "6month": 5.0, "ytd": 6.0, "date": "2026-12-24", "prev_close": 99.0}
          for n in list(gr.INDICES) + list(gr.CRYPTO) + list(gr.COMMODITIES_POLY)
          + list(gr.COMMODITIES_YF) + list(gr.VIX_TICKERS) + list(gr.YIELD_YF) + list(gr.MACRO_YF)}


def _blank_cells(md):
    sec, bad = None, []
    for line in md.splitlines():
        if line.startswith("## "):
            sec = line[3:]
        if line.startswith("|") and not line.startswith("|--") and sec not in NARRATIVE_OK:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if any(c == "" for c in cells):
                bad.append(f"[{sec}] {line}")
    return bad


def test_no_blank_data_cells_close():
    md = gr.build_close_report("2026-12-24", PRICES, {"2Y Yield": 4.4, "2Y Yield date": "2026-12-24"},
                               [], [], [], [], [], [], [], 52, "Neutral")
    assert _blank_cells(md) == []


def test_no_blank_data_cells_open():
    md = gr.build_open_report("2026-12-24", PRICES, {"2Y Yield": 4.4}, [], [], [], [], [], 52, "Neutral",
                              prices_prior=PRICES)
    assert _blank_cells(md) == []


def test_econ_rows_empty_state():
    assert gr.econ_rows([]) == ["| — | No scheduled US releases | — | — | — |"]
    assert gr.econ_rows([], include_actual=True) == ["| — | No scheduled US releases | — | — | — | — | — |"]


def _raw_bars():
    import pandas as pd
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-11-02", "2026-12-25")]
    keys = (list(gr.INDICES) + [f"intl_{c}" for c in gr.INTL_INDICES] + list(gr.ETFS) + list(gr.CRYPTO)
            + list(gr.COMMODITIES_POLY) + list(gr.COMMODITIES_YF) + list(gr.VIX_TICKERS)
            + list(gr.YIELD_YF) + list(gr.MACRO_YF))
    return {k: {d: {"o": 100.0 + i, "c": 100.5 + i, "h": 101.0 + i, "l": 99.0 + i}
                for i, d in enumerate(days)} for k in keys}


def test_week_high_low():
    bars = {"2026-12-18": {"h": 30, "l": 10}, "2026-12-21": {"h": 20, "l": 15},
            "2026-12-23": {"h": 25, "l": 12}, "2026-12-28": {"h": 99, "l": 1}}
    assert gr.week_high_low(bars, "2026-12-21", "2026-12-25") == (25, 12)


def test_no_blank_data_cells_weekly():
    md = gr.build_weekly_report("2026-12-21", _raw_bars(), {"2Y Yield": 4.3}, {"2Y Yield": 4.4},
                                [], [], [], 52, "Neutral")
    assert _blank_cells(md) == []


def test_econ_rows_unavailable_when_none():
    assert gr.econ_rows(None) == ["| — | Calendar not available for this date | — | — | — |"]


def test_econ_calendar_none_outside_feed_week(monkeypatch):
    monkeypatch.setattr(gr, "_load_ff_calendar", lambda: [
        {"date": "2026-12-28T08:30:00-05:00", "country": "USD", "impact": "High", "title": "X"},
        {"date": "2027-01-01T10:00:00-05:00", "country": "USD", "impact": "Low", "title": "Y"}])
    assert gr.fetch_economic_calendar("2026-11-20") is None
    assert gr.fetch_economic_calendar("2026-12-29") == []
    assert len(gr.fetch_economic_calendar("2026-12-28")) == 1


def test_prompt_rules_numbered_and_cover_new_tables():
    import re
    import fill_narratives as fn
    nums = [int(n) for n in re.findall(r"^(\d+)\. ", fn.SYSTEM_PROMPT, re.M)]
    assert nums == list(range(1, len(nums) + 1))
    for t in ["Markets at a Glance", "Index Scoreboard", "Top Headlines", "Unusual Volume",
              "Earnings Results", "Fed Watch — Market-Implied Odds"]:
        assert t in fn.SYSTEM_PROMPT
    assert "Do not write rate-move probabilities" in fn.SYSTEM_PROMPT
    assert "fill ONLY from a supplied headline" not in fn.SYSTEM_PROMPT


def test_market_status_early_close():
    close = gr.build_close_report("2026-12-24", {}, {}, [], [], [], [], [], [], [], None, "")
    assert "**Market Status:** Early close: 1:00 PM ET" in close
    opn = gr.build_open_report("2026-12-24", {}, {}, [], [], [], [], [], None, "")
    assert "**Market Status:** Pre-Market / Opening · Early close: 1:00 PM ET" in opn
    normal = gr.build_close_report("2026-12-23", {}, {}, [], [], [], [], [], [], [], None, "")
    assert "**Market Status:** Closed" in normal


def test_fg_gauge_reads_dash_format():
    import convert_to_pdf as cp
    assert cp.extract_fg_number("**CNN Fear & Greed Index:** 52 — Neutral")[0] == 52
    assert cp.extract_fg_number("**CNN Fear & Greed Index:** 19 — Extreme Fear")[0] == 19


def test_fed_rate_is_target_range():
    md = gr.build_close_report("2026-12-24", {}, {"Fed Target Low": 4.0, "Fed Target High": 4.25,
                                                  "Fed Funds Rate": 3.88}, [], [], [], [], [], [], [], None, "")
    assert "**Current Fed Funds Rate:** 4.00–4.25% (target range)" in md
    assert "3.88" not in md


def test_aaii_line_not_blank_template():
    md = gr.build_close_report("2026-12-24", {}, {}, [], [], [], [], [], [], [], None, "")
    assert "Bulls  %" not in md


def test_fg_gauge_uses_index_bullet_not_reading():
    import convert_to_pdf as cp, re
    md = "\n".join(["# T", "", "---", "", "## Sentiment Gauges", "",
                    "- **CNN Fear & Greed Index:** 52 — Neutral",
                    "- **Reading:** At 52, the Fear & Greed Index sits in Neutral; not fearful."])
    html = cp.render_html(md)
    assert "left:52%" in html
