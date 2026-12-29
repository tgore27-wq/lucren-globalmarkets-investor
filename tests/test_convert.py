import convert_to_pdf as cp
import generate_report as gr
import glance

PRICES = {"S&P 500": {"close": 7430.93, "daily": 0.71, "weekly": 1.78, "ytd": 8.55, "date": "2026-12-24"},
          "WTI Crude Oil": {"close": 80.93, "daily": -0.44}}


def _doc(lines):
    return "\n".join(["# Market Close Report — December 24, 2026 (Thursday)",
                      "**Generated:** 4:30 PM ET", "", "---", ""] + lines)


def test_md_inline_italic():
    assert cp.md_inline("a *b* **c**") == "a <em>b</em> <strong>c</strong>"


def test_glance_renders_strip():
    html = cp.render_html(_doc(glance.glance_section(PRICES, "Session close, Thu Dec 24")))
    body = html.split("<body>", 1)[1]
    assert 'class="strip"' in body and "$80.93" in body
    assert "|" not in body


def test_scoreboard_renders_four_tiles():
    rows = glance.index_rows(PRICES, list(gr.INDICES))
    html = cp.render_html(_doc(glance.scoreboard_section(rows, "Session close, Thu Dec 24")))
    assert html.count('class="tile"') == 4
    tiles = html.split('class="tile"')[1:]
    assert all("Week" in t and "YTD" in t for t in tiles)


def test_headlines_render_tags():
    lines = gr.headlines_section([{"source": "MarketWatch", "title": "Stocks rise"},
                                  {"source": "CNBC", "title": "Fed holds"}])
    html = cp.render_html(_doc(lines))
    assert 'class="src mw"' in html and 'class="src"' in html


def test_page1_order():
    g = [{"ticker": "AAA", "company": "A Inc", "close": 10.0, "pct": 5.0, "vol_ratio": 2.0}]
    md = gr.build_close_report("2026-12-24", PRICES, {}, g, g, [], [], [], [], [], None, "",
                               headlines=[{"source": "CNBC", "title": "Fed holds"}])
    html = cp.render_html(md)
    pos = [html.index(k) for k in ('class="strip"', 'class="tiles"', 'class="hero"',
                                   'class="headlines"', 'class="movers-section"')]
    assert pos == sorted(pos)


def test_scoreboard_label_not_repeated_when_same_as_glance():
    rows = glance.index_rows(PRICES, list(gr.INDICES))
    lbl = "Session close, Thu Dec 24"
    html = cp.render_html(_doc(glance.glance_section(PRICES, lbl) + [""] + glance.scoreboard_section(rows, lbl)))
    assert html.count(lbl) == 1


def test_movers_not_kept_whole_so_page1_can_start_it():
    css = cp.build_css()
    assert ".movers-section, .analyst-section { page-break-inside:avoid" not in css
