import movers
import generate_report as gr


def _uni(tickers):
    return [{"ticker": t, "company": t + " Inc", "sector": "X"} for t in tickers]


def test_rank_movers_orders_and_limits(make_bars):
    bars = make_bars({"AAA": [10, 11], "BBB": [10, 9], "CCC": [10, 10.5], "DDD": [10, 8]})
    g, l = movers.rank_movers(movers.daily_changes(bars, _uni("AAA BBB CCC DDD".split()), "2026-12-15"), n=2)
    assert [m["ticker"] for m in g] == ["AAA", "CCC"] and round(g[0]["pct"], 2) == 10.0
    assert [m["ticker"] for m in l] == ["DDD", "BBB"]
    assert g[0]["company"] == "AAA Inc" and g[0]["close"] == 11


def test_rank_movers_uses_last_bar_on_or_before(make_bars):
    bars = make_bars({"AAA": [10, 11, 50]})  # 12-14, 12-15, 12-16
    ch = movers.daily_changes(bars, _uni(["AAA"]), "2026-12-15")
    assert round(ch[0]["pct"], 2) == 10.0


def test_daily_changes_week_reference(make_bars):
    # 12-14 Mon .. 12-18 Fri, then 12-21 Mon..12-22; week_start 12-21 -> ref = 12-18 close
    bars = make_bars({"AAA": [10, 10, 10, 10, 20, 21, 22]})
    ch = movers.daily_changes(bars, _uni(["AAA"]), "2026-12-22", week_start="2026-12-21")
    assert round(ch[0]["pct"], 2) == 10.0


def test_vol_ratio(make_bars):
    closes = [10] * 21
    vols = [100] * 20 + [300]
    ch = movers.daily_changes(make_bars({"AAA": closes}, {"AAA": vols}), _uni(["AAA"]), "2027-01-31")
    assert round(ch[0]["vol_ratio"], 2) == round(300 / ((100 * 19 + 300) / 20), 2)


def test_vol_ratio_none_when_short(make_bars):
    ch = movers.daily_changes(make_bars({"AAA": [10, 11]}), _uni(["AAA"]), "2026-12-15")
    assert ch[0]["vol_ratio"] is None


def test_gainer_rows_no_blank_cells():
    rows = gr.gainer_loser_rows([{"ticker": "AAA", "company": "", "sector": "", "close": 11.0, "pct": 10.0, "vol_ratio": None}])
    assert len(rows) == 5
    assert all("|  |" not in r and "| |" not in r for r in rows)
    assert rows[0].startswith("| 1 | AAA | — | 11.00 | +10.00% | — |")


def test_cell():
    assert gr.cell(None) == "—" and gr.cell("") == "—" and gr.cell(float("nan")) == "—" and gr.cell(3) == "3"


def _intraday(rows):
    """rows: {timestamp_str: {ticker: price}} -> yfinance-style 5m frame in ET."""
    import pandas as pd
    idx = pd.DatetimeIndex([pd.Timestamp(k, tz="America/New_York") for k in rows])
    tickers = sorted({t for v in rows.values() for t in v})
    cols = {(t, "Close"): [rows[k].get(t, float("nan")) for k in rows] for t in tickers}
    df = pd.DataFrame(cols, index=idx)
    df.columns = pd.MultiIndex.from_tuples(df.columns)
    return df


def test_rank_extended_pre_window():
    df = _intraday({
        "2026-12-28 08:00": {"AAA": 105, "BBB": 95},
        "2026-12-28 10:00": {"AAA": 200, "BBB": 95},
        "2026-12-24 08:00": {"AAA": 300, "BBB": 1},
    })
    g, l = movers.rank_extended(df, {"AAA": 100, "BBB": 100}, _uni(["AAA", "BBB"]), "pre", "2026-12-28", n=1)
    assert g[0]["ticker"] == "AAA" and round(g[0]["pct"], 2) == 5.0 and g[0]["close"] == 105
    assert l[0]["ticker"] == "BBB" and round(l[0]["pct"], 2) == -5.0


def test_rank_extended_post_window():
    df = _intraday({"2026-12-28 15:55": {"AAA": 100}, "2026-12-28 16:10": {"AAA": 90},
                    "2026-12-28 17:00": {"AAA": 50}})  # 17:00 is past the 4:20 PM label
    g, l = movers.rank_extended(df, {"AAA": 100}, _uni(["AAA"]), "post", "2026-12-28", n=1)
    assert l == [] or l[0]["ticker"] == "AAA"
    assert round((g + l)[0]["pct"], 2) == -10.0


def test_extended_movers_old_date_empty(monkeypatch):
    import yfinance as yf
    def boom(*a, **k):
        raise AssertionError("network called")
    monkeypatch.setattr(yf, "download", boom)
    assert movers.fetch_extended_movers("pre", "2026-09-01") == ([], [])


def test_mover_rows_padded_no_blanks():
    rows = gr.mover_rows([{"ticker": "AAA", "company": "A Inc", "pct": -2.5}])
    assert rows == ["| AAA | A Inc | -2.50% | — |", "| — | — | — | — |", "| — | — | — | — |"]


def test_compute_changes_prev_close_and_open_rows():
    bars = {"2026-12-22": {"c": 100.0, "o": 99.0}, "2026-12-23": {"c": 110.0, "o": 101.0}}
    ch = gr.compute_changes(bars, "2026-12-23")
    assert ch["prev_close"] == 100.0
    # Open rows were removed in step 2 (Open now shows the prior session's close rows).
    assert "| 101.00 | 110.00 | +10.00% |" in gr.idx_row_close("S&P 500", ch)


# --- Task 2: week-to-date Weekly % -------------------------------------------
import generate_report as gr


def _bars(pairs):
    return {d: {"c": c, "o": c} for d, c in pairs}


def test_weekly_is_week_to_date():
    bars = _bars([("2026-12-16", 90), ("2026-12-17", 95), ("2026-12-18", 100),
                  ("2026-12-21", 101), ("2026-12-22", 102), ("2026-12-23", 102.5),
                  ("2026-12-24", 103)])
    assert gr.compute_changes(bars, "2026-12-24")["weekly"] == 3.0


def test_weekly_none_without_prior_week():
    bars = _bars([("2026-12-21", 101), ("2026-12-22", 102), ("2026-12-24", 103)])
    assert gr.compute_changes(bars, "2026-12-24")["weekly"] is None


def test_open_report_uses_prior_session_prices():
    prior = {"S&P 500": {"close": 7400.0, "open": 7390.0, "daily": 0.5}}
    today = {"S&P 500": {"close": 9999.0, "open": 9990.0, "daily": 9.0}}
    text = gr.build_open_report("2026-12-28", today, {}, [], [], [], [], [], None, "",
                                prices_prior=prior)
    assert "7,400.00" in text and "9,999.00" not in text
    assert "## Major Indices — Prior Session" in text


# --- Task 3: same-day yields, bps --------------------------------------------
def test_bps_change():
    assert gr.bps_change({"close": 5.028, "prev_close": 4.99}) == 4
    assert gr.bps_change({"close": None}) is None
    assert gr.bps_change({}) is None


def test_yield_rows_no_bare_bps():
    prices = {"10Y Yield": {"close": 5.03, "prev_close": 4.99, "date": "2026-12-24"},
              "5Y Yield": {"close": 4.86, "prev_close": 5.00, "date": "2026-12-24"},
              "DXY": {"close": 98.4, "daily": 0.1}}
    macro = {"2Y Yield": 4.40, "2Y Yield date": "2026-12-23", "2Y Yield prev": 4.42}
    text = gr.build_close_report("2026-12-24", prices, macro, [], [], [], [], [], [], [],
                                 None, "")
    assert "| 10-Year Treasury Yield | 5.03% | +4 bps |" in text
    assert "| 5-Year Treasury Yield | 4.86% | -14 bps |" in text
    assert "as of Dec 23" in text
    assert "| bps |" not in text
    assert "98.40" in text


# --- Task 7: Unusual Volume ---------------------------------------------------
def _m(t, r, pct=1.0):
    return {"ticker": t, "company": t + " Inc", "sector": "", "close": 1.0, "pct": pct, "vol_ratio": r}


def test_unusual_volume_threshold_and_order():
    got = movers.unusual_volume([_m("A", 1.2), _m("B", 3.0), _m("C", None), _m("D", 1.5),
                                 _m("E", 2.0)], n=5, min_ratio=1.5)
    assert [m["ticker"] for m in got] == ["B", "E", "D"]


def test_weekly_vol_ratio(make_bars):
    # 22 bars from 2026-11-20 (Fri); week starts Mon 2026-12-14 (bars 17..21 -> 5 bars)
    n = 25
    vols = [1_000_000] * 20 + [3_000_000] * 5
    bars = make_bars({"AAA": [100 + i for i in range(n)]}, {"AAA": vols}, start="2026-11-09")
    week_start = str(bars.index[20].date())
    ch = movers.daily_changes(bars, [{"ticker": "AAA", "company": "A"}], str(bars.index[-1].date()),
                              week_start=week_start)
    assert round(ch[0]["vol_ratio"], 2) == 3.0


def test_unusual_volume_holiday():
    text = gr.build_close_report("2026-12-25", {}, {}, [], [], [], [], [], [], [], None, "",
                                 unusual=[_m("OLD", 4.0)])
    sec = text.split("## Unusual Volume", 1)[1].split("\n## ", 1)[0]
    assert "Market closed — no US session" in sec and "OLD" not in sec


def test_unusual_volume_section_rows():
    lines = gr.unusual_volume_section([_m("NVDA", 2.44, 3.1)], "Unusual Volume (S&P 500)", True)
    assert "| NVDA | NVDA Inc | +3.10% | 2.4x |" in lines
    empty = gr.unusual_volume_section([], "Unusual Volume (S&P 500)", True)
    assert "| — | No unusual volume this session. | — | — |" in empty


def test_mover_rows_empty_says_not_available():
    rows = gr.mover_rows([])
    assert rows == ["| — | Not available for this session | — | — |"]
