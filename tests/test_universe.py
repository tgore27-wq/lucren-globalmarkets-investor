import market_breadth as mb

HTML = """<table><tr><th>Ticker</th><th>Company</th><th>ISIN</th><th>ICB Industry[2]</th></tr>
<tr><td>AAPL</td><td>Apple Inc.</td><td>US0378331005</td><td>Technology</td></tr>
<tr><td>BRK.B</td><td>Berkshire</td><td>X</td><td>Financials</td></tr>
<tr><td>NVDA</td><td>Nvidia</td><td>Y</td><td>Technology</td></tr></table>
<table><tr><th>Other</th></tr><tr><td>x</td></tr></table>"""


def test_parse_ndx_table():
    u = mb._parse_ndx_html(HTML)
    assert [x["ticker"] for x in u] == ["AAPL", "BRK-B", "NVDA"]
    assert u[0] == {"ticker": "AAPL", "company": "Apple Inc.", "sector": "Technology"}


def test_top_by_market_cap(monkeypatch):
    monkeypatch.setattr(mb, "get_sp500_universe", lambda: [{"ticker": t} for t in "A B C D".split()])
    monkeypatch.setattr(mb, "get_market_caps", lambda ts: {"A": 1, "B": 9, "C": 5})
    assert mb.top_by_market_cap(2) == ["B", "C"]


def test_top_by_market_cap_one_per_company(monkeypatch):
    uni = [{"ticker": "GOOGL", "company": "Alphabet Inc. (Class A)"},
           {"ticker": "GOOG", "company": "Alphabet Inc. (Class C)"},
           {"ticker": "MSFT", "company": "Microsoft"}]
    monkeypatch.setattr(mb, "get_sp500_universe", lambda: uni)
    monkeypatch.setattr(mb, "get_market_caps", lambda ts: {"GOOGL": 9, "GOOG": 8, "MSFT": 5})
    assert mb.top_by_market_cap(2) == ["GOOGL", "MSFT"]
