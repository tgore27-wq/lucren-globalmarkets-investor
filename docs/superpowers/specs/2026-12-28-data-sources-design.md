# Step 1 — Replace broken data sources (design)

Date: 2026-12-28 · Status: awaiting approval

## Why
The reader is someone who checks the market daily, weekly and monthly, the way they
would scan CNBC, WSJ or Bloomberg. They should come away feeling well researched on
**how the market moved and how the professionals reacted**, in a 5–10 minute read.
Today several sections are empty or wrong because their sources died. This step makes
every data section real, current and recognizable. Step 2 (appearance, accuracy and
attractiveness) and step 3 (backfilling the missing dates) come after it, in that order.

## Goals
- Every section that is now empty or junk gets real, same-day data.
- Movers are S&P 500 names the reader recognizes, matching the "(S&P 500)" headings.
- The professional view comes from consensus data that is actually current.
- Narratives are grounded in top-tier news headlines.

## Non-goals
- No layout or visual redesign. That is step 2.
- No backfilling. That is step 3.
- No paid data source yet. A paid source is option B, to be added later.

## Anti-goals (a failure even if it runs)
- Stale data shown as today's, e.g. Yahoo's ratings frozen at 2026-11-12.
- Invented or inferred firms, targets or numbers (this breaks the anti-fabrication rules).
- A run that is slower than its 10-minute head start, or that aborts when one source fails.
- Blank table cells, which caused the PDF column-overlap bug.

## Approaches considered (analyst / professional view)
- **A. Street view on the movers (chosen).** Free yfinance consensus data:
  `recommendations` (Strong Buy, Buy, Hold, Sell counts) and `analyst_price_targets`
  (mean target). Both are confirmed current as of 2026-12-28.
- B. A paid feed (FMP or Finnhub) for real daily upgrades and downgrades. Deferred; add later.
- C. Claude pulls analyst calls out of headlines. Rejected because of the fabrication risk.

## Changes, by section

| Section | Old source (status) | New source |
|---|---|---|
| Narrative news context (`fill_narratives.fetch_news`) | AV NEWS_SENTIMENT (premium-only, always empty) | CNBC RSS (Top News, Markets, Earnings) and MarketWatch Top Stories. Keep headlines from the last 24h (7 days for weekly), dedupe, cap around 30. |
| Top Gainers / Losers (close) | AV TOP_GAINERS_LOSERS (penny stocks and warrants) | The S&P 500 daily bars `market_breadth` already downloads: the top and bottom 5 by % change on the report date. |
| Pre-Market Movers (open) | FMP (dead key) | yfinance `download(prepost=True, interval="5m")` across the S&P 500: latest pre-market price vs. the prior close, top and bottom 5. |
| After-Hours Movers (close) | FMP (dead key) | Same method, after 4 PM. The close run happens at 4:20, so the section is labelled "early after-hours". |
| Earnings Calendar (open) | Nasdaq API (hangs since about 12-18) | AV EARNINGS_CALENDAR (CSV), filtered to S&P 500 tickers. Each weekday shows the largest company by market cap, from the universe cache or yfinance `fast_info`. Fetched once per run. |
| Fear & Greed | CNN (blocked as a bot) | The same CNN endpoint with full browser headers (Accept, Referer and Origin set to cnn.com). Confirmed 200. |
| Analyst Actions | yfinance (frozen 11-12, plus the column bug) | **Street View**: consensus rating counts, average target and upside, laid out in four blocks (see "Street View layout" below). |

### Street View layout (decided with TGore 2026-12-28)
The rows are compact, one line each (e.g. `NVDA ▼3.1% · Buy (51/12/2) · $233 avg · +64%`), in four blocks:
1. **S&P 500 movers**: the day's top 5 gainers and top 5 losers.
2. **Nasdaq-100 movers**: the day's **10 biggest moves** (5 up, 5 down) among Nasdaq-100
   members. The universe comes from the Wikipedia Nasdaq-100 page, cached like the
   `sp500_universe_cache.json` pattern. Bars come from one bulk yfinance download.
3. **Top 3 sectors**: the day's **3 best-performing sector ETFs**, each with the 3 S&P 500
   stocks in that sector that rose most that day, plus their consensus. Map the ETFs to the
   GICS sector names in the S&P cache.
   - Add the missing sector ETFs **XLC, XLB and XLP**, so all 11 sectors are ranked. This
     also adds them to the existing Sector ETFs table.
4. **Mega-caps**: the top 10 S&P 500 names by market cap.

Rules for the blocks:
- A ticker that already appeared in an earlier block is shown only once, in its first block.
- The weekly report uses the week's moves and the week's sector performance.

### Global Market Movers (decided with TGore 2026-12-28)
**Top 5 and bottom 5 of the major world stock indices**, ranked by daily % change in local currency.

Universe: 17 major indices, all confirmed available on yfinance:

| Region | Indices |
|---|---|
| Asia-Pacific | Nikkei 225, KOSPI, Hang Seng, Shanghai Comp., Taiwan TAIEX, Nifty 50, ASX 200 |
| Europe | DAX, FTSE 100, CAC 40, Euro Stoxx 50, SMI, IBEX 35, FTSE MIB |
| Americas (ex-US) | TSX, Bovespa, Mexico IPC |

- **Freshness rule.** An index is ranked only if its latest bar falls on its most recent
  session for the report. Markets that were closed are listed on one line beneath the
  table ("Closed: DAX, SMI…") and never ranked on stale moves.
- **Placement (Claude's call):**
  - Open report: replaces the 6-row "International Markets — Overnight" table.
  - Close report: a new "Global Markets — Today" section after Major Indices.
  - Weekly report: the week's % change.
- Columns: Rank · Index (Country) · Close · Daily %.
- This expands `INTL_INDICES` from 6 to 17 entries. Bars come from one bulk yfinance download.

### Analyst actions details
- Fix the column bug: read `Firm` (falling back to `GradeCompany`), include
  `currentPriceTarget` / `priorPriceTarget`, and scan the whole S&P 500 in parallel
  (about 16s measured) instead of only 20 tickers.
- Render the Upgrades/Downgrades tables only if the data is dated within 2 trading days
  of the report date. Otherwise drop those sub-tables and show Street View alone. Never
  print an empty table.
- Street View always renders, from consensus data.

## Constraints
- Runs on cron from `~/Lucren`, using `/usr/local/bin/python3` and yfinance 1.4.1.
- Each source fails on its own: catch the error, log one line, and render "—"
  instead of a blank cell.
- Keep the privacy rules: `run_report.sh` stages only `$MD`, and
  `post_discord.py` refuses any file containing the private ideas section.
- Remove the dead Finnhub and FMP code paths, but keep the `.env` keys (option B may reuse FMP).
- Never ask Claude to compute dates. The holiday logic stays as it is.

## Left to the builder
- How to mark "early after-hours" in the label.
- Exact row formatting and the ▲/▼ glyph rendering in the PDF font (verify visually).

## Verification
- Generate open, close and weekly reports for 2026-12-23 and 12-24, plus today's open.
- Check every table: no blank cells, and no section silently empty.
- Render pages 4–5 of the PDF visually (as recorded in memory).
- Check that each source's failure path still produces a report, not an abort.
