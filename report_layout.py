"""Reorder a generated report's `## ` sections into the reader-facing order.

Builders emit sections in whatever order is convenient; `reorder` puts them
in the order TGore approved (page-1 items first, Key Levels second to last,
Opportunities/Risks last). Sections no pattern matches are never dropped:
they go where the ``*OTHERS*`` token sits, in their original order.
"""
import re

OTHERS = "*OTHERS*"

_MIDDLE = ["global markets", "street view", "unusual volume", "earnings results",
           "major indices", "crypto", "commodities", "volatility", "market breadth",
           "yield curve", "earnings calendar", "economic", "fed watch", "sentiment",
           "geopolitical", "analyst actions", OTHERS]
_PAGE1 = ["markets at a glance", "index scoreboard", "market tone", "top headlines"]
_TAIL = [r"^1\. market summary", "key levels", r"^2\. opportunities", r"^3\. risks"]

ORDER = {
    "close": _PAGE1 + ["top gainers", "top losers", "sector etfs"] + _MIDDLE
             + ["after-hours movers"] + _TAIL,
    "open": _PAGE1 + ["pre-market movers", "sector etfs"] + _MIDDLE + _TAIL,
    "weekly": _PAGE1 + ["top gainers of the week", "top losers of the week",
                        "sector performance"] + _MIDDLE + _TAIL,
}


def split_sections(md):
    """Return (preamble, [(title, text), ...]); `---` separators are dropped."""
    lines = md.splitlines()
    pre, sections, cur = [], [], None
    for line in lines:
        if line.startswith("## "):
            cur = [line[3:].strip(), [line]]
            sections.append(cur)
        elif cur is None:
            pre.append(line)
        else:
            cur[1].append(line)

    def trim(block):
        while block and block[-1].strip() in ("", "---"):
            block.pop()
        return "\n".join(block)

    return trim(pre), [(t, trim(b)) for t, b in sections]


def reorder(md, kind):
    preamble, sections = split_sections(md)
    order = ORDER[kind]
    slots = {i: [] for i in range(len(order))}
    others_at = order.index(OTHERS)
    for title, text in sections:
        t = title.lower()
        idx = next((i for i, p in enumerate(order)
                    if p != OTHERS and re.search(p, t)), others_at)
        slots[idx].append(text)
    body = [text for i in range(len(order)) for text in slots[i]]
    return "\n\n---\n\n".join([preamble] + body) if body else preamble
