from datetime import datetime, timezone

import news_feeds as nf

RSS = """<?xml version="1.0"?><rss><channel><title>MarketWatch.com - Top Stories</title>
<item><title><![CDATA[Stocks rally as Fed&apos;s Powell signals pause]]></title>
<pubDate>Wed, 23 Dec 2026 15:10:00 GMT</pubDate></item>
<item><title>Oil &amp; gas slide</title><pubDate>Thu, 24 Dec 2026 01:30:00 -0500</pubDate></item>
<item><title>Bad date item</title><pubDate>not a date</pubDate></item>
</channel></rss>"""


def test_parse_rss_cnbc_fixture():
    items = nf.parse_rss(RSS, "CNBC")
    assert [i["title"] for i in items] == ["Stocks rally as Fed's Powell signals pause", "Oil & gas slide"]
    assert items[1]["published"] == datetime(2026, 12, 24, 6, 30, tzinfo=timezone.utc)
    assert items[0]["source"] == "CNBC"


def test_select_headlines_window():
    t = lambda h: datetime(2026, 12, 23, h, tzinfo=timezone.utc)
    items = [{"title": "A story", "source": "CNBC", "published": t(10)},
             {"title": "A Story!", "source": "MarketWatch", "published": t(11)},
             {"title": "Old", "source": "CNBC", "published": t(1)},
             {"title": "MarketWatch.com - Top Stories", "source": "MarketWatch", "published": t(12)}]
    got = nf.select_headlines(items, t(5), t(20))
    assert [g["title"] for g in got] == ["A Story!"]


def test_report_window_close_et():
    start, end = nf.report_window("Close_12-23-26.md", "2026-12-23")
    assert start == datetime(2026, 12, 23, 14, 30, tzinfo=timezone.utc)   # 09:30 ET
    assert end == datetime(2026, 12, 23, 21, 30, tzinfo=timezone.utc)     # 16:30 ET


def test_report_window_open_spans_prior_close():
    start, end = nf.report_window("Open_12-28-26.md", "2026-12-28")
    assert start == datetime(2026, 12, 24, 21, 0, tzinfo=timezone.utc)    # prior session 16:00 ET
    assert end == datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc)


def test_format_headlines_empty():
    assert "do not reference specific news" in nf.format_headlines([])
    assert nf.format_headlines([{"title": "X", "source": "CNBC"}]) == "• [CNBC] X"


def test_system_prompt_protects_new_tables():
    import fill_narratives as fn
    assert "Street View" in fn.SYSTEM_PROMPT and "Global Markets" in fn.SYSTEM_PROMPT
    assert "never infer a catalyst" in fn.SYSTEM_PROMPT   # step 2: catalyst cells are protected "—"
    assert "infer from the biggest daily movers" not in fn.SYSTEM_PROMPT


# --- Task 5: Top Headlines ---------------------------------------------------
from datetime import datetime as _dt, timezone as _tz
import generate_report as _gr

_T = _dt(2026, 12, 24, 15, 0, tzinfo=_tz.utc)


def _it(src, rank, title=None, when=_T):
    return {"title": title or f"{src} story {rank}", "source": src, "rank": rank, "published": when}


def test_parse_rss_sets_rank():
    xml = ("<rss><channel><item><title>A</title><pubDate>Thu, 24 Dec 2026 15:00:00 GMT</pubDate></item>"
           "<item><title>B</title><pubDate>Thu, 24 Dec 2026 14:00:00 GMT</pubDate></item></channel></rss>")
    assert [i["rank"] for i in nf.parse_rss(xml, "CNBC")] == [0, 1]


def test_top_headlines_market_moving_first():
    # Dec 29 2026 feed: the market-moving stories must beat lifestyle and
    # personal-finance pieces, whatever the feed's own order.
    titles = [("CNBC", "Starbucks to test new food items in 2027 as turnaround gains steam"),
              ("MarketWatch", "Here’s how to get your spark back at work in the new year"),
              ("CNBC", "Trump says U.S. has 'total control' of Hormuz as Iran questions Washington's commitment to talks"),
              ("MarketWatch", "I’m 32 and want to invest in prediction markets. Is this a bad way to diversify my portfolio?"),
              ("CNBC", "Treasury yields rise, leaving 10-year yield above 5%, as investors look ahead to Fed minutes"),
              ("CNBC", "Cuba posed ‘direct threat to our homeland’, says Trump after U.S. attacks island"),
              ("CNBC", "Tougher U.S. chip curbs put Washington and Beijing’s trade truce to test")]
    items = [_it(src, r, title=t) for r, (src, t) in enumerate(titles)]
    start, end = _dt(2026, 12, 24, 0, tzinfo=_tz.utc), _dt(2026, 12, 25, tzinfo=_tz.utc)
    got = [i["title"] for i in nf.top_headlines(items, start, end)]
    assert any("Cuba" in t for t in got) and any("chip curbs" in t for t in got)
    assert any("Treasury yields" in t for t in got) and any("Hormuz" in t for t in got)
    assert not any(t.startswith(("I’m 32", "Here’s how")) for t in got)


def test_top_headlines_one_story_per_event():
    titles = ["Trump says U.S. launched a ‘precision strike’ against Cuba",
              "Cuba posed ‘direct threat to our homeland’, says Trump after U.S. attacks island",
              "American Airlines pauses Cuba flights until at least Jan. 2, following post-attack ban by FAA",
              "Treasury yields rise as investors look ahead to Fed minutes"]
    items = [_it("CNBC", r, title=t) for r, t in enumerate(titles)]
    start, end = _dt(2026, 12, 24, 0, tzinfo=_tz.utc), _dt(2026, 12, 25, tzinfo=_tz.utc)
    got = [i["title"] for i in nf.top_headlines(items, start, end)]
    assert sum("Cuba" in t for t in got) == 1 and len(got) == 2


def test_top_headlines_fills_with_editor_order_when_nothing_scores():
    items = [_it("CNBC", 1), _it("CNBC", 0), _it("MarketWatch", 0)]
    start, end = _dt(2026, 12, 24, 0, tzinfo=_tz.utc), _dt(2026, 12, 25, tzinfo=_tz.utc)
    got = [(i["source"], i["rank"]) for i in nf.top_headlines(items, start, end)]
    assert got == [("CNBC", 0), ("MarketWatch", 0), ("CNBC", 1)]


def test_top_headlines_excludes_earnings_feed_and_window():
    early = _dt(2026, 12, 23, 1, tzinfo=_tz.utc)
    items = [_it("CNBC Earnings", 0), _it("CNBC", 0, when=early), _it("MarketWatch", 0),
             _it("CNBC Investing", 0, title="MarketWatch story 0")]  # dup title
    start, end = _dt(2026, 12, 24, 0, tzinfo=_tz.utc), _dt(2026, 12, 25, tzinfo=_tz.utc)
    got = nf.top_headlines(items, start, end)
    # dedupe keeps the first feed in feed order (Investing precedes MarketWatch)
    assert [(i["source"], i["title"]) for i in got] == [("CNBC Investing", "MarketWatch story 0")]


def test_headlines_section_empty():
    lines = _gr.headlines_section([])
    assert lines[0] == "## Top Headlines"
    assert "| — | No headlines available for this session. |" in lines


def test_headlines_section_source_tags():
    lines = _gr.headlines_section([_it("CNBC Economy", 0, "Fed holds"), _it("MarketWatch", 0, "Stocks rise | again")])
    assert "| CNBC | Fed holds |" in lines
    assert "| MW | Stocks rise / again |" in lines


def test_explainer_loses_to_news_on_same_event():
    titles = ["The Iran war tested crypto. Here's how Dubai and bitcoin fared",
              "Trump says U.S. has 'total control' of Hormuz as Iran questions Washington's commitment to talks"]
    items = [_it("CNBC", r, title=t) for r, t in enumerate(titles)]
    start, end = _dt(2026, 12, 24, 0, tzinfo=_tz.utc), _dt(2026, 12, 25, tzinfo=_tz.utc)
    got = [i["title"] for i in nf.top_headlines(items, start, end)]
    assert got[0].startswith("Trump says U.S. has")


def test_same_story_different_wording_kept_once():
    titles = ["Cyber stocks are up on Alphabet's AI breach — plus, our next moves on Anthropic, SpaceX",
              "Google says attacker stole code of Gemini AI models in cyber breach",
              "Treasury yields rise as investors look ahead to Fed minutes",
              "Stocks slip as investors weigh Treasury yields"]
    items = [_it("CNBC", r, title=t) for r, t in enumerate(titles)]
    start, end = _dt(2026, 12, 24, 0, tzinfo=_tz.utc), _dt(2026, 12, 25, tzinfo=_tz.utc)
    got = [i["title"] for i in nf.top_headlines(items, start, end)]
    assert sum("breach" in t for t in got) == 1
    # common market words ("stocks", "investors", "treasury", "yields") alone don't merge stories
    assert len(got) == 3
