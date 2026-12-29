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


# Headline relevance: market-moving terms score up, personal-finance and
# lifestyle pieces score down. Matching is on whole-word-ish stems.
_MARKET_TERMS = (
    # macro / rates
    "fed", "fomc", "powell", "rate", "rates", "yield", "yields", "treasury", "treasuries",
    "inflation", "cpi", "pce", "jobs", "payrolls", "unemployment", "gdp", "recession",
    "minutes", "bond", "bonds", "economy", "economic",
    # markets
    "stocks", "stock market", "s&p", "nasdaq", "dow", "futures", "rally", "selloff",
    "sell-off", "oil", "crude", "opec", "gold", "bitcoin", "crypto", "dollar", "volatility",
    # policy / geopolitics
    "tariff", "tariffs", "export", "curbs", "sanctions", "strike", "strikes", "attack",
    "attacks", "war", "military", "iran", "china", "beijing", "russia", "ukraine",
    "hormuz", "cuba", "trade", "truce", "shutdown", "congress", "white house",
    # corporate
    "earnings", "guidance", "merger", "acquisition", "acquire", "deal", "layoffs",
    "ipo", "antitrust", "chip", "chips", "semiconductor", "ai",
)
_SOFT_PATTERNS = re.compile(
    r"^(i[’']m|i |my |how to|should i|what to)|here[’']s (how|why|what)|\b(my|your|you)\b|\?$|"
    r"retire|retirement|insurance|travel|holiday gift|recipe|movies?\b|spark", re.I)
# Words that name an event; two headlines sharing one are the same story.
_ANCHORS = ("cuba", "iran", "hormuz", "china", "beijing", "russia", "ukraine", "opec",
            "minutes", "tariff", "tariffs", "curbs", "shutdown", "cpi", "pce", "payrolls")


_COMMON = {"stocks", "stock", "market", "markets", "investors", "shares", "trump", "says",
           "after", "could", "would", "their", "about", "other", "plus", "ahead", "what",
           "where", "which", "while", "amid", "today", "week", "year", "years", "first",
           "biggest", "makes", "make", "takes", "says", "report", "reports", "next", "moves"}


def _distinct(title):
    """Distinctive words (len >= 5, not common or generic market vocabulary):
    two headlines sharing 2+ of them are the same story."""
    words = set(re.findall(r"[a-z]+", title.lower().replace("’", "'")))
    return {w for w in words if len(w) >= 5 and w not in _COMMON and w not in _MARKET_TERMS}


def _terms(title):
    t = " " + re.sub(r"[^a-z0-9&\- ]", " ", title.lower()) + " "
    return {w for w in _MARKET_TERMS if f" {w} " in t}


def headline_score(title):
    return len(_terms(title)) - (3 if _SOFT_PATTERNS.search(title) else 0)


def top_headlines(items, start, end, n=5, feed_order=HEADLINE_FEEDS):
    """Top n headlines in [start, end] from feed_order (CNBC Earnings never
    included), most market-moving first. Ties keep the editors' order
    (round-robin across feeds by RSS rank). Deduped by title, and one
    headline per event (shared anchor term such as 'cuba'). Headlines that
    score <= 0 only fill remaining slots."""
    queues = []
    for src in feed_order:
        q = sorted((i for i in items if i["source"] == src and start <= i["published"] <= end
                    and not i["title"].endswith("- Top Stories")),
                   key=lambda i: i.get("rank", 0))
        queues.append(q)
    editor, seen = [], set()
    while any(queues):  # round-robin = editors' order across feeds
        for q in queues:
            while q:
                it = q.pop(0)
                k = _norm(it["title"])
                if k not in seen:
                    seen.add(k)
                    editor.append(it)
                    break
    ranked = sorted(enumerate(editor), key=lambda p: (-max(headline_score(p[1]["title"]), 0), p[0]))
    out, used, picked = [], set(), []
    # Pass 1: neutral or better. Pass 2: soft pieces, only if slots remain.
    for keep in (lambda sc: sc >= 0, lambda sc: sc < 0):
        for _, it in ranked:
            if len(out) == n:
                break
            anchors = _terms(it["title"]) & set(_ANCHORS)
            words = _distinct(it["title"])
            if (not keep(headline_score(it["title"])) or anchors & used
                    or any(len(words & w) >= 2 for w in picked)):
                continue
            used |= anchors
            picked.append(words)
            out.append(it)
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
