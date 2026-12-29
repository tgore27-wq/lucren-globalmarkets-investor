"""
news_feeds.py — top-tier market headlines (CNBC, MarketWatch) for the
narrative fill. Headlines are selected per report window, so a report never
gets news from outside the session it describes.
"""
import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime, time, timedelta, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import requests

NY = ZoneInfo("America/New_York")
FEEDS = [
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),            # US Top News
    ("CNBC Economy", "https://www.cnbc.com/id/20910258/device/rss/rss.html"),
    ("CNBC Investing", "https://www.cnbc.com/id/15839069/device/rss/rss.html"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("CNBC Earnings", "https://www.cnbc.com/id/15839135/device/rss/rss.html"),    # narrative only
]
HEADLINE_FEEDS = ("CNBC", "CNBC Economy", "CNBC Investing", "MarketWatch")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
NO_NEWS = "(No headlines available for this report window — do not reference specific news.)"


def parse_rss(xml_text, source):
    """[{title, source, published (UTC)}] from an RSS document; items whose
    title or date can't be parsed are skipped."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    out = []
    rank = 0
    for item in root.iter("item"):
        title = html.unescape((item.findtext("title") or "").strip())
        try:
            pub = parsedate_to_datetime((item.findtext("pubDate") or "").strip())
            if pub.tzinfo is None:
                pub = pub.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError, IndexError):
            continue
        if title:
            out.append({"title": title, "source": source, "rank": rank,
                        "published": pub.astimezone(timezone.utc)})
            rank += 1
    return out


def _norm(title):
    return re.sub(r"[^a-z0-9]", "", title.lower())


def select_headlines(items, start, end, limit=30):
    """Items published in [start, end], newest first, deduped by title,
    channel-title items dropped."""
    seen, out = set(), []
    for it in sorted(items, key=lambda i: i["published"], reverse=True):
        if not (start <= it["published"] <= end):
            continue
        if it["title"].endswith("- Top Stories"):
            continue
        k = _norm(it["title"])
        if k in seen:
            continue
        seen.add(k)
        out.append(it)
        if len(out) == limit:
            break
    return out


def top_headlines(items, start, end, n=5, feed_order=HEADLINE_FEEDS):
    """Top n headlines in [start, end]: round-robin across feed_order, each
    feed in its editors' order (RSS rank). CNBC Earnings is never included."""
    queues = []
    for src in feed_order:
        q = sorted((i for i in items if i["source"] == src and start <= i["published"] <= end
                    and not i["title"].endswith("- Top Stories")),
                   key=lambda i: i.get("rank", 0))
        queues.append(q)
    seen, out = set(), []
    while any(queues) and len(out) < n:
        for q in queues:
            while q:
                it = q.pop(0)
                k = _norm(it["title"])
                if k not in seen:
                    seen.add(k)
                    out.append(it)
                    break
            if len(out) == n:
                break
    return out


def _et(day, hh, mm):
    d = datetime.strptime(day, "%Y-%m-%d").date() if isinstance(day, str) else day
    return datetime.combine(d, time(hh, mm), tzinfo=NY).astimezone(timezone.utc)


def report_window(fname, report_date):
    """(start, end) in UTC for the session a report describes.
    Open: prior session 16:00 ET -> 09:30 ET. Close: 09:30 -> 16:30 ET.
    Weekly (report_date = Monday): prior Friday 16:00 -> Friday 17:00 ET.
    Monthly: the calendar month."""
    from generate_report import prev_session
    if fname.startswith("Open_"):
        return _et(prev_session(report_date), 16, 0), _et(report_date, 9, 30)
    if fname.startswith("Close_"):
        return _et(report_date, 9, 30), _et(report_date, 16, 30)
    d = datetime.strptime(report_date, "%Y-%m-%d").date()
    if fname.startswith("Weekly_"):
        monday = d - timedelta(days=d.weekday())
        return _et(monday - timedelta(days=3), 16, 0), _et(monday + timedelta(days=4), 17, 0)
    first = d.replace(day=1)
    nxt = (first + timedelta(days=32)).replace(day=1)
    return _et(first, 0, 0), _et(nxt, 0, 0)


def format_headlines(items):
    if not items:
        return NO_NEWS
    return "\n".join(f"• [{i['source']}] {i['title']}" for i in items)


def fetch_all():
    """Every feed's items; each feed fails on its own."""
    out = []
    for source, url in FEEDS:
        try:
            r = requests.get(url, headers={"User-Agent": UA}, timeout=15)
            out += parse_rss(r.text, source)
        except Exception as e:
            print(f"  [news] {source}: {e}")
    return out


def headlines_for(items, fname, report_date, limit=30):
    start, end = report_window(fname, report_date)
    return format_headlines(select_headlines(items, start, end, limit))
