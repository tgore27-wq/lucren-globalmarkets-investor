import pandas as pd

import generate_report as gr
import street_view as sv


def _ud(rows, firm_col="Firm"):
    df = pd.DataFrame(rows, columns=["date", firm_col, "ToGrade", "FromGrade", "Action",
                                     "priceTargetAction", "currentPriceTarget", "priorPriceTarget"])
    return df.set_index(pd.DatetimeIndex(pd.to_datetime(df.pop("date")), name="GradeDate"))


def test_parse_rating_actions_firm_fallback():
    row = ["2026-12-23 09:00", "Bernstein", "Buy", "Hold", "up", "Raises", 380.0, 370.0]
    for col in ("Firm", "GradeCompany"):
        got = sv.parse_rating_actions(_ud([row], col), "AAPL", "Apple", "2026-12-22", "2026-12-24")
        assert got[0]["firm"] == "Bernstein" and got[0]["target"] == "$370 → $380"  # prior → new (step 2)
        assert got[0]["action"] == "up" and got[0]["from"] == "Hold" and got[0]["to"] == "Buy"
    zero = ["2026-12-23 09:00", "Bernstein", "Buy", "Hold", "up", "Announces", 0.0, 0.0]
    assert sv.parse_rating_actions(_ud([zero]), "AAPL", "Apple", "2026-12-22", "2026-12-24")[0]["target"] == "—"


def test_parse_rating_actions_window():
    rows = [["2026-11-12 09:00", "A", "Buy", "Hold", "up", "", 1.0, 0.0],
            ["2026-12-23 18:00", "B", "Sell", "Hold", "down", "", 2.0, 0.0],
            ["2026-12-25 09:00", "C", "Buy", "Hold", "up", "", 3.0, 0.0]]
    got = sv.parse_rating_actions(_ud(rows), "X", "X Co", "2026-12-22", "2026-12-24")
    assert [g["firm"] for g in got] == ["B"]


def test_classify_actions():
    acts = [{"action": "up", "to": "Buy"}, {"action": "down", "to": "Hold"},
            {"action": "init", "to": "Outperform"}, {"action": "init", "to": "Neutral"},
            {"action": "main", "to": "Buy"}]
    up, down = sv.classify_actions(acts)
    assert [a["to"] for a in up] == ["Buy", "Outperform"] and [a["to"] for a in down] == ["Hold"]


def test_analyst_section_omits_empty():
    assert gr.analyst_section("## Analyst Actions — Today", [], []) == []
    up = [{"ticker": "AAPL", "company": "Apple", "from": "Hold", "to": "Buy", "firm": "B", "target": "—"}]
    lines = gr.analyst_section("## Analyst Actions — Today", up, [])
    text = "\n".join(lines)
    assert "### Upgrades" in text and "### Downgrades" not in text
    assert "| AAPL | Apple | Hold | Buy | B | — |" in text


def _m(t, pct, sector="Energy", company=None):
    return {"ticker": t, "company": company or t + " Co", "sector": sector, "close": 100.0, "pct": pct, "vol_ratio": None}


def test_top_sectors_ranks_and_leaders():
    etf_pct = {"XLE": 1.8, "XLK": -0.5, "XLU": 0.9, "XLB": 0.2, "XLF": None}
    changes = [_m("E1", 3), _m("E2", 1), _m("E3", 5), _m("E4", -1),
               _m("U1", 2, "Utilities"), _m("B1", 1, "Materials"), _m("K1", 9, "Information Technology")]
    out = sv.top_sectors(etf_pct, changes)
    assert [s["etf"] for s in out] == ["XLE", "XLU", "XLB"]
    assert out[0]["sector"] == "Energy" and out[0]["pct"] == 1.8
    assert [m["ticker"] for m in out[0]["leaders"]] == ["E3", "E1", "E2"]


def test_street_view_dedupes():
    nvda = _m("NVDA", 4.0, "Information Technology")
    blocks = sv.build_blocks(
        sp_g=[nvda], sp_l=[_m("XOM", -2)],
        ndx_changes=[_m("NVDA", 4.0), _m("AMD", 3.0), _m("INTC", -3.0)],
        sectors=[{"etf": "XLK", "sector": "Information Technology", "pct": 1.0, "leaders": [nvda]}],
        megacaps=["NVDA", "AAPL"],
        changes_by_ticker={"AAPL": _m("AAPL", 0.5)},
    )
    seen = [m["ticker"] for _, ms in blocks for m in ms]
    assert seen.count("NVDA") == 1
    assert blocks[0][0] == "S&P 500 Movers" and "NVDA" in [m["ticker"] for m in blocks[0][1]]
    assert [b for b, _ in blocks] == ["S&P 500 Movers", "Nasdaq-100 Movers", "Mega-Caps"]  # XLK block empty -> dropped


def test_street_row_missing_consensus():
    lines = sv.format_street_view([("S&P 500 Movers", [_m("T", 1.0, company="Co")])], {}, "2026-12-28", "Street View")
    assert "| T | Co | +1.00% | — | — | — |" in lines


def test_upside_math():
    cons = {"NVDA": {"buy": 51, "hold": 12, "sell": 2, "mean": 233.39, "current": 141.85}}
    lines = sv.format_street_view([("Mega-Caps", [_m("NVDA", -3.1, company="Nvidia")])], cons, "2026-12-28", "Street View")
    assert "| NVDA | Nvidia | -3.10% | Buy 51 · Hold 12 · Sell 2 | $233 | +64.53% |" in lines
    assert "Wall Street consensus as of 2026-12-28. Source: analyst ratings via Yahoo Finance." in lines and not any(l.startswith("*") for l in lines)
    assert lines[0] == "## Street View"


def test_consensus_from_frames():
    rec = pd.DataFrame([{"period": "0m", "strongBuy": 11, "buy": 40, "hold": 12, "sell": 2, "strongSell": 0},
                        {"period": "-1m", "strongBuy": 1, "buy": 1, "hold": 1, "sell": 1, "strongSell": 1}])
    c = sv.consensus_from(rec, {"current": 141.85, "mean": 233.39})
    assert c == {"buy": 51, "hold": 12, "sell": 2, "mean": 233.39, "current": 141.85}
    assert sv.consensus_from(None, None) is None


def test_prev_session_skips_weekends_and_holidays():
    assert gr.prev_session("2026-12-28") == "2026-12-24"   # Mon -> skips weekend + Christmas
    assert gr.prev_session("2026-12-24") == "2026-12-23"


def test_window_start_skips_holidays():
    assert sv._window_start("2026-12-28", 2) == "2026-12-24"


# --- Task 10: deferred minors ------------------------------------------------
import math as _math
import pandas as _pd


def _mv(t, pct, sector="Information Technology"):
    return {"ticker": t, "company": t, "sector": sector, "pct": pct, "close": 1.0, "vol_ratio": None}


def test_nan_target_dash():
    lines = sv.format_street_view([("S&P 500 Movers", [_mv("AAA", 1.0)])],
                                  {"AAA": {"buy": 1, "hold": 0, "sell": 0, "mean": float("nan"), "current": 10.0}},
                                  "2026-12-29", "Street View")
    row = next(l for l in lines if l.startswith("| AAA"))
    assert "nan" not in row.lower() and row.endswith("| — | — |")


def test_prior_target_rendering():
    df = _pd.DataFrame({"Firm": ["MS"], "ToGrade": ["Buy"], "FromGrade": ["Hold"], "Action": ["up"],
                        "currentPriceTarget": [380.0], "priorPriceTarget": [370.0]},
                       index=_pd.DatetimeIndex(["2026-12-24"]))
    out = sv.parse_rating_actions(df, "AAA", "A", "2026-12-24", "2026-12-24")
    assert out[0]["target"] == "$370 → $380"


def test_blocks_refill_after_dedupe():
    sp_g = [_mv("A1", 9), _mv("A2", 8)]
    ndx = [_mv("A1", 9), _mv("A2", 8)] + [_mv(f"N{i}", 7 - i) for i in range(6)] \
        + [_mv(f"L{i}", -1 - i) for i in range(6)]
    blocks = dict(sv.build_blocks(sp_g, [], ndx, [], [], {}))
    n = blocks["Nasdaq-100 Movers"]
    assert len([m for m in n if m["pct"] > 0]) == 5 and len([m for m in n if m["pct"] < 0]) == 5
    assert not {"A1", "A2"} & {m["ticker"] for m in n}


def test_sector_block_refills_after_dedupe():
    changes = [_mv(f"T{i}", 10 - i) for i in range(6)]
    sectors = sv.top_sectors({"XLK": 1.0}, changes, n=1, per=3)
    blocks = dict(sv.build_blocks([changes[0], changes[1]], [], [], sectors, [], {}))
    sec = next(v for k, v in blocks.items() if k.startswith("Information Technology"))
    assert [m["ticker"] for m in sec] == ["T2", "T3", "T4"]
