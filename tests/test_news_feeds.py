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
    assert "otherwise write `—`" in fn.SYSTEM_PROMPT
    assert "infer from the biggest daily movers" not in fn.SYSTEM_PROMPT
