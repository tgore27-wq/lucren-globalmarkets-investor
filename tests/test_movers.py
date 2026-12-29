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
