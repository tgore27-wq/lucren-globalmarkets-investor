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
        assert got[0]["firm"] == "Bernstein" and got[0]["target"] == "$380"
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
