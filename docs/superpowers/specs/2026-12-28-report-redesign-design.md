# Step 2: Report redesign (look, accuracy, investor appeal)

Date: 2026-12-28 · Status: builder-checked, pending TGore's approval
Builds on: `2026-12-28-data-sources-design.md` (step 1, branch `feat/data-sources`, not merged)

## Why
The reader checks the market every day, week and month, the way they'd scan CNBC, WSJ or
Bloomberg. They should feel well researched on **how the market moved and how professionals
reacted**. A long report is fine, but **the most important sections must be skimmable**: anyone
who reads only page 1 still gets the day. Step 3 (backfilling Oct 13 – Dec 25) follows. Every
change here must keep the backfill rule: **never show another date's data as the report date's.**

## Goals
- A page 1 that works as a front page: the ticker strip, index tiles, Market Tone, real top
  headlines, and the start of the first data section.
- Section order puts what investors want first. Key Levels comes second to last and
  Opportunities/Risks last.
- Four new sections: index futures (Open), Earnings Results, Markets at a Glance, and Unusual Volume.
- Fed Watch probabilities come from market data, not prose written by Claude.
- Known accuracy defects are fixed (listed below).

## Non-goals
- **The Monthly report** (`generate_monthly.py`) is untouched in this step.
- No new paid data sources. Option B (a paid analyst feed) is still deferred.
- The "other topics" sections are **not merged or condensed**. TGore wants each kept as its own
  section.
- No change to delivery: `run_report.sh`, the git push of `$MD` only, Discord posting, and the
  private-ideas guard all stay as they are.

## Anti-goals (a failure even if it runs)
- Page 1 numbers that disagree with the tables later in the same report.
- Any headline, catalyst, probability or number that Claude wrote or guessed.
- Backfilled reports carrying data from another date: today's futures, today's headlines, or
  today's consensus.
- Blank table cells, or literal markdown symbols (`*`, `**`) visible in the PDF.
- A run that exceeds its 10-minute head start (today it takes about 3.5 minutes).

## Approaches considered (decided with TGore)
- **A. Markdown stays the single source (chosen).** The generator writes new sections
  (`## Markets at a Glance`, `## Major Indices` / futures, `## Top Headlines`) as plain markdown.
  `convert_to_pdf.py` recognizes them by title, the same way it already recognizes `hero` and
  `movers`, and renders the strip and tiles. Narrative fill and `guard_against_corruption` keep
  working as they do today.
- B. A JSON sidecar that drives page 1. Rejected: two copies of every number, and extra risk in
  the git and Discord steps.
- C. A template rewrite of the 800-line converter. Rejected: a large rebuild for no visible gain
  over A.

**Rendering engine:** `convert_to_pdf.py` already prints through headless Chromium (Playwright),
so CSS grid and flex are available. My notes about xhtml2pdf are out of date. The mockups the
reader approved were printed with Chrome.

## Page 1 (approved by TGore from PDF mockups)
Top to bottom, the same structure in Open, Close and Weekly:
1. **Header:** the kicker "GlobalMarkets Investor", a title with the full weekday and date, and a
   meta line with the generated time plus a session badge (e.g. "Early close: 1:00 PM ET",
   "Market closed: Christmas Day").
2. **Markets at a Glance strip** (*above* the tiles). One wrapping row, in this order: 5Y yield,
   10Y yield, Oil (WTI), Gold, Silver, Bitcoin, Ethereum, VIX, Dollar (DXY). Each item shows its
   level, plus a signed day % for the priced items (yields show the level only).
3. **Four index tiles:** S&P 500, Nasdaq, Dow, Russell 2000. Each tile shows a large level, a
   large day %, and below a divider **Week** (change from the prior Friday's close) and **YTD**
   (change from the prior year's last close).
   - **Close:** the session close.
   - **Open:** **index futures** (ES=F, NQ=F, YM=F, RTY=F). The large figures are the last
     futures price before 9:30 ET and its % vs. the prior session's index close (the implied
     open), with tiles labeled "Futures".
     - **Week and YTD** on these tiles are the *index's* Week and YTD as of the prior session's
       close, not computed from futures. That avoids carrying the futures premium into every
       figure, and it lets the tiles be checked against the Prior Session table. (Claude's call.)
     - When futures intraday data is unavailable for the date (more than about 55 days old), the
       tiles show the prior session's index close and day %, with the same Week and YTD, labeled
       "Prior close (futures unavailable)".
   - **Weekly:** the large figure is the week %, and the sub-row shows YTD and Friday's close.
4. **Market Tone box:** a tone pill, an italic thesis line, and 4 TL;DR bullets. Claude writes
   these, as today.
5. **Top Headlines:** 5 headlines, printed exactly as published, each tagged with its source.
   They come from the report window only (`news_feeds.report_window`). "Popular" means feed
   order, i.e. the editors' placement; take items in the order each feed lists them,
   interleaving the feeds in this order: CNBC US Top News (`100003114`), CNBC Economy
   (`20910258`, which step 1 mislabeled "CNBC Markets"; fix the label), CNBC Investing
   (`15839069`, a new feed), MarketWatch Top Stories. CNBC Earnings (`15839135`) stays in the
   narrative context but is not shown in Top Headlines. Dedupe. When there are no headlines for the window, show one line: "No headlines
   available for this session."
6. **The first data section starts on page 1** and flows onward: Pre-Market Movers (Open) or Top
   Gainers/Losers (Close and Weekly).

Mockups: `page1-v3.pdf`, sent to TGore on 2026-12-28; the HTML is in the session scratchpad. Copy
the HTML into `docs/superpowers/specs/assets/` as the visual reference.

## Section order
| Order | Open (9:30 AM) | Close (4:30 PM) | Weekly |
|---|---|---|---|
| Page 1 | Header · Glance strip · Futures tiles · Market Tone · Top Headlines | Header · Glance strip · Index tiles · Market Tone · Top Headlines | Header · Glance strip · Week tiles · Market Tone · Top Headlines |
| 1 | Pre-Market Movers | Top Gainers / Top Losers (S&P 500) | Top Gainers / Losers of the Week |
| 2 | Sector ETFs | Sector ETFs | Sector Performance |
| 3 | Global Markets (overnight) | Global Markets (today) | Global Markets (week) |
| 4 | Street View | Street View | Street View |
| 5 | Unusual Volume (prior session) | Unusual Volume | Unusual Volume (week) |
| 6 | Earnings Results (overnight and prior session) | Earnings Results (today's reports) | Earnings Results (week) |
| 7… | Other topics, each its own section (below) | Other topics, incl. After-Hours Movers | Other topics |
| Second to last | Key Levels | Key Levels | Key Levels |
| Last | Opportunities / Risks | Opportunities / Risks | Opportunities / Risks |

**Other topics**, all kept as separate sections, in their current relative order: Major Indices
detail table (full multi-period columns), Crypto, Commodities, Volatility & Options, Market
Breadth, Yield Curve & Credit, Earnings Calendar, Economic Calendar / Releases, Fed Watch,
Sentiment Gauges, Geopolitical & Macro, Analyst Actions (only when fresh), and After-Hours Movers
(Close only). Placing Unusual Volume and Earnings Results in slots 5–6 is Claude's call.

**Market Summary is kept** as its own section, placed just before Key Levels. TGore asked that
sections stay separate, and `generate_monthly.extract_week_summary` reads the Weekly's
`## 1. Market Summary`, so dropping it would silently break the untouched Monthly report. The
section heading keeps its exact text `## 1. Market Summary`. (Revised after the builder check.)

## New sections
### Markets at a Glance
- **One number per item, one source.** Every strip value is read from the same `prices`/`macro`
  data the detail sections use (Claude's call, settling builder question 1), so page 1 always
  matches the tables:
  - Gold and Silver: Polygon spot (`C:XAUUSD`, `C:XAGUSD`, already in `COMMODITIES_POLY`).
  - Oil: the existing commodities source.
  - Bitcoin: Polygon `X:BTCUSD`. Add Ethereum `X:ETHUSD` to `CRYPTO` so it appears in the
    Crypto section too.
  - VIX: the existing source.
- **Yields:** 5Y and 10Y switch to yfinance `^FVX` / `^TNX` everywhere, including Yield Curve &
  Credit. FRED `DGS10` posts a day late, so a 4:20 PM Close was showing the previous day's yield.
  The 2Y stays on FRED `DGS2` (yfinance has no 2Y), and the table shows its as-of date when it
  differs from the report date. The 2s10s spread uses those two values, with the 2Y's date shown.
- **Dollar:** switch to the real **ICE Dollar Index, `DX-Y.NYB`** (about 98–100), and use it in
  the strip and in Geopolitical & Macro. The current FRED `DTWEXBGS` is the Fed's broad
  trade-weighted index (about 125), published weekly and late, so labeling it "DXY" is wrong.
  DXY gets a day %.
- Values are as of the report session. Open uses the latest value before 09:30 ET; on backfill
  that is the prior session's close.
- The section is written as a 2-column markdown table (`Item | Value`) titled
  `## Markets at a Glance`; the converter renders it as the strip.

### Unusual Volume
- The top 5 S&P 500 names by `vol_ratio` (from `movers.daily_changes`; at least 20 bars of history
  required), with columns Ticker · Company · Move · Volume vs 20-day avg.
- Exclude ratios below 1.5x, and say "No unusual volume today" if none qualify.
- Open uses the prior session. Weekly uses the week's total volume vs. the average 5-day volume.

### Earnings Results
- S&P 500 companies whose earnings date falls in the window. The window is: Close = today's
  pre-market and during-session reports plus last night's after-close reports; Open = last
  night's after-close plus this morning's pre-market; Weekly = Monday to Friday.
- Data comes from yfinance `get_earnings_dates` (EPS Estimate, Reported EPS, Surprise %), with
  candidate tickers taken from the AV earnings CSV already fetched in step 1. Columns: Ticker ·
  Company · EPS Est · EPS Actual · Surprise · Result (Beat/Miss/In line, where in line means a
  surprise within ±2%) · Stock reaction. (Claude's call, settling builder question 5.)
  - **Stock reaction, Close:** the report date's session % move. An after-close report from last
    night reacts today; a pre-market report from today also reacts today.
  - **Stock reaction, Open:** the pre-market % (from the Task-3 extended-hours data). Where
    intraday data isn't available (backfill older than about 55 days), show "—". Never use the
    prior session's move, which happened before the report came out.
  - **Stock reaction, Weekly:** the move on the first full session after the report.
- Order by market cap and cap at 10 rows.
- Revenue is not shown: there's no free source.
- On backfill, use the same data. Reported EPS is historical, so it is valid for past dates.

### Fed Watch probabilities
- Remove the Claude-written "Rate Change Probability" prose.
- Compute **market-implied probabilities** from 30-day fed funds futures (`ZQ<month><yy>.CBT` on
  yfinance; the implied average rate is 100 − price), using CME's FedWatch method for the next
  two FOMC meetings. (Claude's call, settling builder question 6.)
  - Show a **cumulative** distribution of the target range after each meeting, relative to the
    current range.
  - Buckets: "≥50 bp cut", "25 bp cut", "Hold", "25 bp hike", "≥50 bp hike". Omit buckets below 1%.
  - The second meeting is computed on top of the first's implied distribution, following CME's
    published method.
- Label it "Market-implied, from fed funds futures (CME method). Not CME FedWatch data."
- FOMC meeting dates for **2026 (needed for the backfill) and 2027**: **the builder must verify
  these against federalreserve.gov** and hardcode them next to `US_MARKET_HOLIDAYS`.
- The current target range comes from FRED (`DFEDTARU` / `DFEDTARL`).
- On backfill, use the futures prices as of the report date. If they're unavailable, the line
  reads "Not available for this date".

## Accuracy fixes
1. **The "Weekly %" column is a rolling 5-trading-day change**, not week-to-date (on Dec 24 the
   S&P showed +3.26% where the true figure is +1.78%). Change it everywhere to "change vs. the
   prior Friday's close". This covers the indices, ETFs, crypto, commodities and weekly global
   (a step-1 review minor).
2. **The Open report's index and ETF tables show the report date's close** on backfill. The
   Open's Major Indices detail table moves to the prior session (titled "Prior Session") and
   futures take page 1. Open Sector ETFs also use the prior session.
3. **Yield Curve "Daily Chg" shows a bare "bps".** Compute the day's change in basis points from
   FRED.
4. **Blank cells in existing sections** (VIX change, Put/Call rows, Crypto/Commodity YTD, and so
   on): fill them from data where it's available, otherwise "—". Put/Call has no free source, so
   it renders "—" with a note.
5. **Literal markdown in the PDF:** `md_inline` handles `*italic*` in both prose and table cells,
   so Claude's italics render correctly.
6. **Deferred minors from the step-1 review that matter for step 3:**
   - NDX bars `period="3mo"` → derive `start` from the earliest date being generated.
   - Refill the Nasdaq-100 and sector blocks after dedupe.
   - NaN target → "—".
   - Show `priorPriceTarget` in Analyst Actions as "Old → New".
   - Market-cap cache entries get their own timestamp.
   - Renumber the prompt rules and drop rule 14's catalyst instruction, since the guard reverts
     it anyway.
7. **Weekly "Top Headlines" and "Week" tiles** use the Friday-to-Friday window.

## Constraints
- Work on branch `feat/data-sources` in its worktree. No merge or push without TGore's approval.
  The cron interpreter is `/usr/local/bin/python3`, and pytest lives in `.venv`.
- No blank cells. Every source fails on its own, rendering "—" and logging one line.
- Claude may only write the Market Tone thesis and bullets, Key Levels, Opportunities/Risks,
  Geopolitical & Macro, Fed commentary, and the existing narrative fields. Every new section is
  data, guarded by `guard_against_corruption` and prompt rule 17. Add the new section titles to
  rule 17.
- After any converter change, visually render page 1 and every page with a new or reordered
  section, for Open, Close and Weekly (as memory requires).
- The privacy rules from step 1 are unchanged.

## Left to the builder
- The exact CSS, reusing the converter's palette (`INK`, the gold accent) and fonts so the
  mockup's look carries over.
- How the converter detects the new sections. Title matching is the suggestion, following
  `classify()`.
- The futures "last price before 09:30" method (5-minute bars, `prepost=True`).
- Exact wording of empty-state lines.

## Verification
- Generate Open, Close and Weekly for 2026-12-24, plus an Open for 2026-12-28 and a Close for
  2026-11-20 (a backfill-style date). Render the PDFs and compare page 1 against `page1-v3.pdf`.
- Check that page 1 numbers equal the detail tables' numbers in the same report.
- Check that the Nov 20 report shows no futures, headlines or consensus from Dec 28.
