import re
import report_layout as rl
import generate_report as gr


def _md(titles):
    out = ["# Title", "**Generated:** 9:00 AM ET", "", "---", ""]
    for t in titles:
        out += [f"## {t}", "", f"body of {t}", "", "---", ""]
    return "\n".join(out)


def _titles(md):
    return [l[3:] for l in md.splitlines() if l.startswith("## ")]


def test_reorder_close_skeleton():
    md = _md(["Market Tone", "Major Indices — Final", "Top Gainers (S&P 500)", "1. Market Summary",
              "Global Markets — Today", "3. Risks", "2. Opportunities", "Key Levels to Watch",
              "Street View — Today"])
    assert _titles(rl.reorder(md, "close")) == [
        "Market Tone", "Top Gainers (S&P 500)", "Global Markets — Today", "Street View — Today",
        "Major Indices — Final", "1. Market Summary", "Key Levels to Watch",
        "2. Opportunities", "3. Risks"]


def test_reorder_keeps_unknown_sections():
    md = _md(["Market Tone", "1. Market Summary", "Mystery", "Analyst Actions — Today",
              "Street View — Today", "3. Risks"])
    t = _titles(rl.reorder(md, "close"))
    assert set(t) == {"Market Tone", "1. Market Summary", "Mystery", "Analyst Actions — Today",
                      "Street View — Today", "3. Risks"}
    sv, ms = t.index("Street View — Today"), t.index("1. Market Summary")
    assert sv < t.index("Mystery") < ms and sv < t.index("Analyst Actions — Today") < ms


def test_reorder_preserves_preamble_and_content():
    md = _md(["3. Risks", "Market Tone", "Crypto — 4PM ET Snapshot"])
    out = rl.reorder(md, "close")
    assert out.splitlines()[:2] == ["# Title", "**Generated:** 9:00 AM ET"]
    strip = lambda s: sorted(l for l in s.splitlines() if l.strip() not in ("", "---"))
    assert strip(out) == strip(md)


def test_close_has_key_levels_before_opportunities():
    text = gr.build_close_report("2026-12-25", {}, {}, [], [], [], [], [], [], [], None, "")
    t = _titles(text)
    assert t[-4:] == ["1. Market Summary", "Key Levels to Watch", "2. Opportunities", "3. Risks"]
    assert text.rstrip().endswith("`Open/Open_12-25-26.md`*")


def test_weekly_has_market_tone_first():
    import inspect
    src = inspect.getsource(gr.build_weekly_report)
    assert '"## Market Tone"' in src
