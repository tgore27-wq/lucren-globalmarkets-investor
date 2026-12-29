import global_markets as gm


def _row(name, pct, date="2026-12-24", key="daily"):
    return {"country": name + "land", "index_name": name, "close": 1000.0, "date": date, key: pct}


def test_rank_global_top_bottom():
    rows = [_row(f"I{i}", float(i)) for i in range(12)]
    top, bottom, closed = gm.rank_global(rows, lambda d: d == "2026-12-24")
    assert [r["index_name"] for r in top] == ["I11", "I10", "I9", "I8", "I7"]
    assert [r["index_name"] for r in bottom] == ["I0", "I1", "I2", "I3", "I4"]
    assert closed == []


def test_rank_global_closed():
    rows = [_row("DAX", 9.0, date="2026-12-23"), _row("FTSE", 1.0), _row("CAC", -1.0), _row("SMI", None)]
    top, bottom, closed = gm.rank_global(rows, lambda d: d == "2026-12-24")
    assert closed == ["DAX", "SMI"]
    assert [r["index_name"] for r in top] == ["FTSE"] and [r["index_name"] for r in bottom] == ["CAC"]


def test_rank_global_few_rows_no_overlap():
    rows = [_row(n, p) for n, p in [("A", 3.0), ("B", 2.0), ("C", 1.0)]]
    top, bottom, _ = gm.rank_global(rows, lambda d: True)
    assert not ({r["index_name"] for r in top} & {r["index_name"] for r in bottom})


def test_format_global_no_blank_cells():
    rows = [_row("Nikkei 225", 0.36), _row("KOSPI", -0.94)]
    top, bottom, _ = gm.rank_global(rows, lambda d: True)
    lines = gm.format_global_table(top, bottom, ["DAX"], "Global Markets — Today", "Daily %")
    assert lines[0] == "## Global Markets — Today"
    assert "| 1 | Nikkei 225 | Nikkei 225land | 1,000.00 | +0.36% |" in lines
    assert "| — | Laggards | — | — | — |" in lines
    assert lines[2] == "Not ranked (market closed): DAX" and not any("*" in l for l in lines)
    assert all("| |" not in l and "|  |" not in l for l in lines)


def test_global_section_excludes_countries():
    import generate_report as gr
    prices = {f"intl_{c}": {"close": 1.0, "daily": 1.0, "date": "2026-12-24"} for c in gr.INTL_INDICES}
    text = "\n".join(gr.global_section(prices, "T", "Daily %", lambda d: True, exclude=gr.AMERICAS_EX_US))
    assert "TSX" not in text and "Bovespa" not in text and "IPC" not in text and "Nikkei 225" in text
