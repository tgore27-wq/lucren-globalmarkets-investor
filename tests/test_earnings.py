import generate_report as gr

CSV = """symbol,name,reportDate,fiscalDateEnding,estimate,currency,timeOfTheDay
ZZZ,ZED CORP,2026-12-29,2026-11-30,0.10,USD,pre-market
AAA,AAA INCORPORATED,2026-12-29,2026-11-30,1.25,USD,pre-market
BBB,BBB INCORPORATED,2026-12-29,2026-11-30,,USD,post-market
CCC,CCC INC,2026-12-31,2026-11-30,0.5,USD,
"""
WEEK = ["2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31", "2027-01-01"]
CAPS = {"AAA": 1e11, "BBB": 5e11, "CCC": 2e10}
NAMES = {"AAA": "Aaa Inc.", "BBB": "Bbb Corp.", "CCC": "Ccc Co."}


def test_pick_notable_largest_cap():
    wk = gr.pick_notable_earnings(CSV, WEEK, CAPS, NAMES)
    assert [e["day"] for e in wk] == ["Mon", "Tue", "Wed", "Thu", "Fri"]
    tue = wk[1]
    assert tue["ticker"] == "BBB" and tue["company"] == "Bbb Corp." and tue["time"] == "After" and tue["eps_est"] == ""
    assert wk[3]["ticker"] == "CCC" and wk[3]["time"] == "TBD"
    assert "ticker" not in wk[2]


def test_days_before_csv_coverage_are_unavailable():
    wk = gr.pick_notable_earnings(CSV, WEEK, CAPS, NAMES)
    assert wk[0].get("unavailable") is True      # 12-28 precedes the first CSV date
    assert not wk[2].get("unavailable")          # 12-30 is inside coverage, just empty


def test_earnings_past_week_dashes():
    past = ["2026-10-12", "2026-10-13", "2026-10-14", "2026-10-15", "2026-10-16"]
    wk = gr.pick_notable_earnings(CSV, past, CAPS, NAMES)
    rows = gr.earnings_rows(wk)
    assert len(rows) == 5 and all("|  |" not in r and "| |" not in r for r in rows)
    assert all("not available" in r and "*" not in r for r in rows)


def test_pick_notable_bad_csv():
    wk = gr.pick_notable_earnings('{"Information": "rate limit"}', WEEK, CAPS, NAMES)
    assert all(e.get("unavailable") for e in wk)
