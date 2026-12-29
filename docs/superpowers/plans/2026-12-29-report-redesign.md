# Report Redesign (Step 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Open, Close and Weekly reports get the approved front page and section order, four new data sections, market-implied Fed Watch odds, and the listed accuracy fixes, without ever showing another date's data.

**Architecture:**
- Builders in `generate_report.py` keep emitting markdown sections. A new `report_layout.py` reorders the finished markdown by a per-report-type order list, so builder code barely moves.
- New data logic lives in small modules (`glance.py`, `earnings_results.py`, `fedwatch.py`), each a pure function plus a thin fetch wrapper.
- `convert_to_pdf.py` (Playwright Chromium) gets three title-matched renderers (strip, tiles, headlines) and italic support.

**Tech Stack:** Python 3.14 (`/usr/local/bin/python3`), yfinance 1.4.1, pandas, requests, Playwright Chromium (already used by the converter), pytest in `.venv`.

**Spec:** `docs/superpowers/specs/2026-12-28-report-redesign-design.md` (visual reference: `docs/superpowers/specs/assets/page1-v3.html`)

## Global Constraints
- Branch `feat/data-sources`, in worktree `.claude/worktrees/data-sources`. Never merge or push without TGore's approval. Never run `run_report.sh` or `post_discord.py`.
- Cron interpreter: `/usr/local/bin/python3`, with no new packages. Tests: `./.venv/bin/pytest -q`.
- No blank table cells: missing data renders `—` via `cell()`. Every source fails on its own and logs one `  [source] …` line.
- Never show another date's data on a report date. Open uses the **prior session** for every index, ETF, commodity, crypto, yield and glance value. Only futures, pre-market movers and overnight global indices are "live" in the Open report.
- Page 1 numbers must equal the detail-table numbers in the same report, because both come from the same `prices`/`macro` dicts.
- Claude writes only the narrative fields. Every new section is a fully populated table, so `guard_against_corruption` locks it, and prompt rule 17 lists it.
- Keep the heading text `## 1. Market Summary` exactly (`generate_monthly.extract_week_summary` reads it). The Monthly report is untouched.
- After any converter change, render page 1 and every page with a new section for Open, Close and Weekly to PNG, and look at them.
- Run time must stay under 8 minutes per report type (today: about 3.5).

## Review Focus
1. **A backfill date older than about 55 days.** Futures and pre-market are unavailable. Expect "Prior close (futures unavailable)" tiles and "—" earnings reactions, never today's values. Tests: `test_scoreboard_open_fallback_label` (Task 4), `test_open_reaction_dash_when_no_premarket` (Task 8).
2. **A US holiday report date** (Thanksgiving 2026-11-26, Christmas 2026-12-25). Expect the strip and tiles to show the last session with its date, and Unusual Volume and Earnings Results to say no session. Tests: `test_glance_holiday_uses_last_session` (Task 4), `test_unusual_volume_holiday` (Task 7).
3. **A section title not in the order list** (e.g. Analyst Actions appearing only when fresh). It must land in "others", never be dropped. Test: `test_reorder_keeps_unknown_sections` (Task 1).
4. **A missing fed funds futures contract, or a meeting outside the FOMC table.** Expect Fed Watch to read "Not available for this date", never a guess. Test: `test_fedwatch_missing_contract` (Task 9).
5. **Claude emitting `*italic*` or `**bold**` in narrative text.** It must render as styling, never as literal asterisks. Test: `test_md_inline_italic` (Task 6).

---

### Task 1: Section order engine, plus Key Levels in Close and Weekly

**Files:**
- Create: `report_layout.py`, `tests/test_layout.py`
- Modify: `generate_report.py` (each builder's return passes through `report_layout.reorder`; Close and Weekly gain a Key Levels section)

**Interfaces:**
- Produces: `report_layout.split_sections(md: str) -> tuple[str, list[tuple[str, str]]]`. Returns the preamble (everything before the first `## `) and `(title, text)` pairs. Each section text runs from its `## ` line up to the next `## `, and the `---` separators are dropped.
- Produces: `report_layout.ORDER: dict[str, list[str]]`, keyed `"open"`, `"close"` and `"weekly"`. Each list holds regex patterns matched case-insensitively against section titles. The literal token `"*OTHERS*"` marks where unmatched sections go, in their original order.
- Produces: `report_layout.reorder(md: str, kind: str) -> str`. It rejoins the sections with `\n\n---\n\n`.
- ORDER for `close`:
  `["markets at a glance", "index scoreboard", "market tone", "top headlines", "top gainers", "top losers", "sector etfs", "global markets", "street view", "unusual volume", "earnings results", "*OTHERS*", "after-hours movers", "^1\\. market summary", "key levels", "^2\\. opportunities", "^3\\. risks"]`
- ORDER for `open`: the same skeleton, with `"pre-market movers"` replacing top gainers/losers and no after-hours entry. `*OTHERS*` order follows the spec's list: major indices, crypto, commodities, volatility, breadth, yield, earnings calendar, economic calendar, fed watch, sentiment, geopolitical, analyst actions. Encode these explicitly after `*OTHERS*`'s slot so the relative order is pinned.
- ORDER for `weekly`: `"top gainers of the week"`, `"top losers of the week"`, `"sector performance"`, then the same as close from `"global markets"` onward.
- Close and Weekly add `## Key Levels to Watch` with the same columns as the Open's `Morning Setup — Key Levels to Watch` table (rows S&P 500, Nasdaq, BTC, Gold; blank for Claude).

- [ ] **Step 1: Write the failing tests** in `tests/test_layout.py`:
  - `test_reorder_close_skeleton`: given md with sections in the order Market Tone, Major Indices — Final, Top Gainers, 1. Market Summary, Global Markets — Today, 3. Risks, 2. Opportunities, Key Levels to Watch, Street View, the result's titles are `[Market Tone, Top Gainers, Global Markets — Today, Street View, Major Indices — Final, 1. Market Summary, Key Levels to Watch, 2. Opportunities, 3. Risks]`.
  - `test_reorder_keeps_unknown_sections`: a `## Analyst Actions — Today` section and a `## Mystery` section both survive and land between Street View and `1. Market Summary`.
  - `test_reorder_preserves_preamble_and_content`: the `# Title` and `**Generated:**` preamble lines are unchanged, and the multiset of non-separator lines is identical before and after.
  - `test_close_has_key_levels_before_opportunities`: the titles from `build_close_report` (with minimal empty inputs, as in step 1's holiday test) end with `[..., "1. Market Summary", "Key Levels to Watch", "2. Opportunities", "3. Risks"]`.
- [ ] **Step 2: Run** `./.venv/bin/pytest tests/test_layout.py -q`. Expected: FAIL (no module).
- [ ] **Step 3: Implement** `report_layout.py`, add the Key Levels sections, and make each `build_*_report` return `report_layout.reorder(md, kind)`.
- [ ] **Step 4: Run the full suite.** Expected: all pass, including step 1's 51 tests.
- [ ] **Step 5: Commit.** `feat: section order engine; Key Levels in Close/Weekly`

### Task 2: One price fetch per run, week-to-date Weekly %, and a prior-session Open

**Files:**
- Modify: `generate_report.py` (`compute_changes`, `main`, `build_open_report` titles), `tests/test_movers.py`

**Interfaces:**
- `compute_changes(bars_dict, target_date, close_key="c")["weekly"]` becomes **the change vs. the last close strictly before the Monday of `actual_date`'s week**. Return `None` if there is no such bar. The other keys are unchanged.
- `main()` always uses the batch path: `raw_bars = fetch_bars_all(lookback_start, end_date)` once, and `get_prices = lambda d: compute_prices_for_date(raw_bars, d)`. `lookback_start` is the earliest report date minus 400 days, so YTD works for every backfill date. Delete the single-date `fetch_prices` path.
- Open report: `prices_prior = get_prices(prev_session(report_date))` feeds the indices, ETFs, crypto, commodities, VIX and credit rows. `prices = get_prices(report_date)` feeds only the `intl_*` rows. Pass both to `build_open_report(..., prices_prior=...)`.
- Open section titles change: `Major Indices — Open` → `Major Indices — Prior Session`, `Sector ETFs — Open` → `Sector ETFs — Prior Session`, `Crypto — Open` → `Crypto — Prior Close`, `Commodities — Open` → `Commodities — Prior Close`. Their "Open" price column is replaced by "Close".

- [ ] **Step 1: Write the failing tests.**
  - `test_weekly_is_week_to_date`: bars Fri 12-18 = 100, Mon 12-21 = 101, ..., Thu 12-24 = 103 → `weekly == 3.0`. A 5-bars-back figure would differ; include bars on 12-16 and 12-17 so it does.
  - `test_weekly_none_without_prior_week`: only this week's bars → `weekly is None`.
  - `test_open_report_uses_prior_session_prices`: `build_open_report` given `prices_prior` with S&P close 7,400 and `prices` with S&P close 9,999 → the text contains `7,400.00` and not `9,999.00`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the suite.** Expected: PASS. Live: `--date 2026-12-24 --type close` prints S&P Weekly `+1.78%` (verified earlier against yfinance).
- [ ] **Step 5: Commit.** `fix: week-to-date Weekly %, single bar fetch, Open on prior session`

### Task 3: Same-day yields, real DXY, Ethereum, and bps changes

**Files:**
- Modify: `generate_report.py` (`FRED_SERIES`, `YIELD_YF`, `CRYPTO`, `fetch_bars_all`, the Yield Curve rows in all three builders, the macro DXY line), `tests/test_movers.py`

**Interfaces:**
- Add to `raw_bars` via yfinance: `"5Y Yield": "^FVX"`, `"10Y Yield": "^TNX"`, `"DXY": "DX-Y.NYB"`, in a new dict `MACRO_YF`. `compute_prices_for_date` includes them under those names.
- Remove `"10Y Yield"` and `"DXY"` from `FRED_SERIES`. Keep `"2Y Yield": "DGS2"` and `"Fed Funds Rate"`. `fetch_fred` also returns `"2Y Yield date"`.
- Add `"Ethereum (ETH)": "X:ETHUSD"` to `CRYPTO`.
- Produces: `bps_change(d: dict) -> int | None`, defined as `round((close − prev_close) × 100)` for a yield dict from `compute_changes`.
- Yield Curve rows: `10-Year | {close:.2f}% | {bps:+d} bps`, plus a new `5-Year` row in the same format. The `2-Year` row shows its value and `as of {date}` when the date ≠ the report session date. The 2s10s spread uses `prices["10Y Yield"]` and the FRED 2Y.
- Every "DXY" reading in the builders comes from `prices["DXY"]`.

- [ ] **Step 1: Write the failing tests.**
  - `test_bps_change`: `{close: 5.028, prev_close: 4.99}` → `4`. `{close: None}` → `None`.
  - `test_yield_rows_no_bare_bps`: the yield section of `build_close_report` with a 10Y of 5.03 / prev 4.99 contains `| 5.03% | +4 bps |` and no line matching `\| bps \|`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the suite.** Expected: PASS. Live: Close 2026-12-24 shows a 10Y of 5.03% and a DXY of about 98–100 (not about 125), and the Crypto table has an Ethereum row.
- [ ] **Step 5: Commit.** `fix: same-day 5Y/10Y yields, ICE DXY, Ethereum, bps changes`

### Task 4: Markets at a Glance and the Index Scoreboard (futures in the Open report)

**Files:**
- Create: `glance.py`, `tests/test_glance.py`
- Modify: `generate_report.py` (the three builders emit both sections), `movers.py` (reuse the intraday helper)

**Interfaces:**
- `GLANCE_ITEMS = [("5Y", "5Y Yield", "yield"), ("10Y", "10Y Yield", "yield"), ("Oil", "WTI Crude Oil", "price"), ("Gold", "Gold (XAU)", "price"), ("Silver", "Silver (XAG)", "price"), ("Bitcoin", "Bitcoin (BTC)", "price"), ("Ethereum", "Ethereum (ETH)", "price"), ("VIX", "VIX", "level"), ("Dollar (DXY)", "DXY", "level")]`. The second element is the `prices` key. Check the actual WTI key in `COMMODITIES_YF` and use it.
- Produces: `glance.glance_section(prices: dict, as_of_label: str) -> list[str]`. Returns `## Markets at a Glance`, a line `As of {as_of_label}`, and a table `| Item | Value | Day % |`.
  - Yields render `4.86%` with Day % `—`.
  - Prices render `$80.93`, or `$49,188` when ≥ 1,000 (no cents).
  - VIX and DXY render `14.82` with their day %.
  - Missing items render `—`.
- Produces: `glance.scoreboard_section(rows: list[dict], label: str) -> list[str]`. Each row is `{"name", "level", "day", "week", "ytd"}`. Returns `## Index Scoreboard`, a line `{label}`, and a table `| Index | Level | Day % | Week % | YTD % |`.
- Produces: `glance.futures_rows(futures_last: dict[str, float], prior: dict) -> list[dict]`. The futures map is `ES=F→S&P 500`, `NQ=F→Nasdaq`, `YM=F→Dow Jones`, `RTY=F→Russell 2000`.
  - `level` is the futures price, and `day` is `(level / prior[name]["close"] − 1) × 100`.
  - `week` and `ytd` come from `prior[name]`.
- Produces: `movers.last_price_before(intraday: pd.DataFrame, report_date: str, hhmm: str = "09:29") -> dict[str, float]`, the last close in 04:00–`hhmm` ET on `report_date` (refactored out of `rank_extended`). Also `movers.fetch_intraday(tickers, report_date) -> pd.DataFrame | None`, which applies the existing 55-day guard.
- Labels:
  - Close: `Session close, {Thu Dec 24}`.
  - Weekly: `Week of {Mon Dec 21}–{Fri Dec 25}` (the large figure is the week %; build its rows with `day = week`).
  - Open with futures: `Futures, pre-market {Mon Dec 28}`.
  - Open fallback: `Prior close {Thu Dec 24} (futures unavailable)`.
- Spec note: the spec's "Open uses the latest value before 09:30" is satisfied by the prior-session close. The spec's one-source rule makes page 1 equal the Open detail tables, which are prior-session. (Planning ruling.)
- Glance `as_of_label`: Close → the report session date. Open → `Prior close {date}`. Weekly → `Friday close {date}`. On a holiday Close, use the last session's date, e.g. `Last session Thu Dec 24 (market closed)`.

- [ ] **Step 1: Write the failing tests** in `tests/test_glance.py`:
  - `test_glance_formats`: prices with 5Y 4.862, WTI 80.93 (daily −0.44), BTC 49187.5 (daily 4.66), DXY 98.4 (daily 0.1) → rows `| 5Y | 4.86% | — |`, `| Oil | $80.93 | -0.44% |`, `| Bitcoin | $49,188 | +4.66% |`, `| Dollar (DXY) | 98.40 | +0.10% |`.
  - `test_glance_missing_item_dash`: an empty `prices` gives every Value cell `—` and no blank cell.
  - `test_futures_rows`: ES 7,480.5 with a prior S&P close of 7,430.93 (week 1.78, ytd 8.55) → day `+0.67%` (round 2), week 1.78, ytd 8.55.
  - `test_scoreboard_open_fallback_label`: with no intraday data, the Open builder's scoreboard label starts with `Prior close` and contains `(futures unavailable)`.
  - `test_glance_holiday_uses_last_session`: a Close for 2026-12-25 has a glance label containing `Thu Dec 24` and `market closed`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** and emit both sections in all three builders (Task 1's ORDER puts them first).
- [ ] **Step 4: Run the suite.** Expected: PASS. Live: Open 2026-12-28 shows futures tiles, and Close 2026-12-24's scoreboard numbers equal its `Major Indices — Final` row values.
- [ ] **Step 5: Commit.** `feat: Markets at a Glance strip data and Index Scoreboard (futures for Open)`

### Task 5: Top Headlines

**Files:**
- Modify: `news_feeds.py`, `generate_report.py` (builders and `main`), `tests/test_news_feeds.py`

**Interfaces:**
- `FEEDS` becomes `[("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"), ("CNBC Economy", "https://www.cnbc.com/id/20910258/device/rss/rss.html"), ("CNBC Investing", "https://www.cnbc.com/id/15839069/device/rss/rss.html"), ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"), ("CNBC Earnings", "https://www.cnbc.com/id/15839135/device/rss/rss.html")]`.
- `parse_rss` adds `"rank": int` (0-based position in its feed).
- Produces: `news_feeds.top_headlines(items, start, end, n=5, feed_order=("CNBC", "CNBC Economy", "CNBC Investing", "MarketWatch")) -> list[dict]`.
  - Filter to the window and drop the channel-title items.
  - Round-robin across `feed_order` by ascending `rank`, deduping by normalized title, and stop at `n`.
  - CNBC Earnings is never included.
- Produces: `headlines_section(items: list[dict]) -> list[str]` in `generate_report.py`. Returns `## Top Headlines` and a table `| Source | Headline |`. The source label renders `CNBC` for every CNBC feed and `MW` for MarketWatch. When empty, the single row is `| — | No headlines available for this session. |`.
- `main()` calls `news_feeds.fetch_all()` once per run. Each builder receives `headlines=news_feeds.top_headlines(items, *news_feeds.report_window(fname, date))`.

- [ ] **Step 1: Write the failing tests.**
  - `test_top_headlines_round_robin`: CNBC ranks 0, 1, 2; Economy ranks 0, 1; MW rank 0 → the order is CNBC#0, Economy#0, MW#0, CNBC#1, Economy#1 (Investing is absent).
  - `test_top_headlines_excludes_earnings_feed_and_window`.
  - `test_headlines_section_empty`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the suite.** Expected: PASS.
- [ ] **Step 5: Commit.** `feat: Top Headlines (real, source-tagged, editor order); fix CNBC feed labels`

### Task 6: PDF converter page 1 (strip, tiles, headlines, italics)

**Files:**
- Modify: `convert_to_pdf.py` (`classify`, new renderers, CSS, `md_inline`), `tests/test_convert.py` (create)

**Interfaces:**
- `classify()` adds `'glance'` (title matches `markets at a glance`), `'scoreboard'` (`index scoreboard`) and `'headlines'` (`top headlines`).
- `render_glance_node(node) -> str` draws the strip (gray rounded band, wrapping inline items with bold labels and colored %), following `.strip` in `assets/page1-v3.html`, plus the "As of" line in small muted text.
- `render_scoreboard_node(node) -> str` draws a 4-column grid of tiles (`.tiles`/`.tile` in the mockup): name, large level, large colored Day %, and a divider row with Week and YTD. The label line sits above it.
- `render_headlines_node(node) -> str` draws each row as a source tag plus the headline (`.hl`/`.src` in the mockup, with MW in the brown tag color).
- `md_inline` also converts `*text*` → `<em>text</em>` (not inside `**…**`). Table cells in `render_plain_table`/`render_heatmap_table` pass through `md_inline(esc(...))`.
- Reuse the converter's existing palette constants and fonts. Copy the mockup's CSS values (sizes, spacing), not its font families.

- [ ] **Step 1: Write the failing tests** in `tests/test_convert.py`, on the HTML from `render_html` (no PDF needed):
  - `test_md_inline_italic`: `md_inline("a *b* **c**")` → `a <em>b</em> <strong>c</strong>`.
  - `test_glance_renders_strip`: the markdown glance section → HTML contains `class="strip"` and `$80.93`, and no `|`.
  - `test_scoreboard_renders_four_tiles`: 4 rows → exactly 4 `class="tile"` elements, each with `Week` and `YTD`.
  - `test_headlines_render_tags`: an MW row → HTML contains `class="src mw"`.
  - `test_page1_order`: in a full generated Close markdown, the HTML positions satisfy strip < tiles < hero < headlines < the first movers block.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the suite.** Expected: PASS. Then generate Close 2026-12-24 and convert it, render page 1 to PNG (PyMuPDF), and **look at it next to `page1-v3.pdf`**: strip above tiles, tiles with Week/YTD, tone box, headlines, and the first data section starting on page 1.
- [ ] **Step 5: Commit.** `feat: PDF page 1 (glance strip, scoreboard tiles, headlines); italic support`

### Task 7: Unusual Volume

**Files:**
- Modify: `movers.py` (weekly volume ratio), `generate_report.py` (`unusual_volume_section`, builders), `tests/test_movers.py`

**Interfaces:**
- `daily_changes(..., week_start=...)` sets `vol_ratio` = the mean volume of bars ≥ `week_start` ÷ the mean volume of the 20 bars before `week_start` (`None` if fewer than 20).
- Produces: `movers.unusual_volume(changes: list[Mover], n: int = 5, min_ratio: float = 1.5) -> list[Mover]`, sorted by `vol_ratio` descending.
- Produces: `unusual_volume_section(rows, title: str, session_open: bool) -> list[str]` in `generate_report.py`. The table is `| Ticker | Company | Move | Volume vs 20-day Avg |`, with the ratio rendered `2.4x`.
  - With no rows: `| — | No unusual volume this session. | — | — |`.
  - When `session_open` is False: `| — | Market closed — no US session | — | — |`.
- Titles: Close `Unusual Volume (S&P 500)`, Open `Unusual Volume — Prior Session (S&P 500)`, Weekly `Unusual Volume — Week (S&P 500)`.

- [ ] **Step 1: Write the failing tests.** `test_unusual_volume_threshold_and_order`, `test_weekly_vol_ratio`, and `test_unusual_volume_holiday` (the Close for 12-25 shows the closed row).
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the suite.** Expected: PASS.
- [ ] **Step 5: Commit.** `feat: Unusual Volume section`

### Task 8: Earnings Results

**Files:**
- Create: `earnings_results.py`, `tests/test_earnings_results.py`
- Modify: `generate_report.py` (builders, `main`), `movers.py` (expose all extended changes)

**Interfaces:**
- Produces: `earnings_results.earnings_window(kind: str, report_date: str) -> tuple[datetime, datetime]` (ET-aware), where `kind` is `"open"`, `"close"` or `"weekly"`:
  - close: (`prev_session` 16:00, report 16:00].
  - open: (`prev_session` 16:00, report 09:30].
  - weekly (report_date = Monday): (prior Friday 16:00, Friday 16:00].
- Produces: `earnings_results.collect(frames: dict[str, pd.DataFrame], start, end) -> list[dict]`. `frames` holds per-ticker `get_earnings_dates` frames. Returns `{"ticker", "when": datetime, "est", "actual", "surprise"}` for rows in the window that have a non-NaN `Reported EPS`.
- Produces: `earnings_results.result_label(surprise_pct) -> str`: `Beat` if > 2, `Miss` if < −2, `In line` otherwise, and `—` if NaN.
- Produces: `earnings_results.fetch_frames(tickers) -> dict`, memoized per process (`lru_cache` per ticker), 8 threads, `limit=8`, with a failure count logged.
- Reaction:
  - Close: the ticker's `daily_changes` pct on the report date.
  - Open: the ticker's pre-market pct, from a new `movers.extended_changes(intraday, prev_close, universe, "pre", report_date) -> dict[str, float]` (the full map, refactored out of `rank_extended`). When there is no intraday data, use `—`.
  - Weekly: the pct on the first session whose open is after `when`. That is the same day if `when` is before 09:30, else the next session.
- The section `Earnings Results` (Open: `Earnings Results — Overnight & Pre-Market`; Weekly: `Earnings Results — Week`) has the table `| Ticker | Company | EPS Est | EPS Actual | Surprise | Result | Stock Reaction |`. Sort by market cap and cap at 10 rows. With no rows: `| — | No S&P 500 earnings reported in this window. | — | — | — | — | — |`.

- [ ] **Step 1: Write the failing tests.**
  - `test_window_close`: Close 2026-12-24 → (12-23 16:00 ET, 12-24 16:00 ET).
  - `test_collect_filters_window_and_unreported`.
  - `test_result_label` (2.5 → Beat, −0.85 → In line, −3 → Miss).
  - `test_open_reaction_dash_when_no_premarket`.
  - `test_weekly_reaction_next_session_for_after_close`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the suite.** Expected: PASS. Live: Close 2026-12-17 lists NKE (EPS 0.37 vs 0.37, In line), as verified on 12-28.
- [ ] **Step 5: Commit.** `feat: Earnings Results (beat/miss and stock reaction)`

### Task 9: Fed Watch, market-implied probabilities

**Files:**
- Create: `fedwatch.py`, `tests/test_fedwatch.py`
- Modify: `generate_report.py` (the Fed Watch sections in all three builders; `FOMC_MEETINGS` next to `US_MARKET_HOLIDAYS`), `fill_narratives.py` (remove the probability instruction, if any)

**Interfaces:**
- `FOMC_MEETINGS: list[str]`: the second-day decision dates for 2026 and 2027, **verified from https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm** via the web-fetch agent before coding. Record the fetch in the ledger.
- Produces: `fedwatch.contract_symbol(year: int, month: int) -> str`, e.g. `(2027, 1)` → `"ZQF27.CBT"`. Month codes: `FGHJKMNQUVXZ`.
- Produces: `fedwatch.implied_path(meetings: list[str], futures: dict[str, float], start_rate: float, as_of: str) -> list[dict]`. For each of the next two meetings after `as_of`, it returns `{"meeting", "expected_rate"}`, using the CME method:
  - With `N` = days in the meeting month, `d` = the meeting day, `avg` = 100 − that month's contract price, and `r0` = the rate expected going into the month, the expected rate after the meeting is `r1 = (avg − r0·d/N) / ((N − d)/N)`.
  - `r0` is `start_rate` for the first meeting and the previous `r1` for the next one.
  - If the meeting falls in the last 7 days of the month, use the next month's contract instead: `r1 = 100 − next_price`.
  - A missing contract → return `[]`.
- Produces: `fedwatch.distribution(expected_rate: float, current_mid: float) -> dict[str, float]`, the cumulative CME binary split:
  - `steps = (expected − current_mid) / 0.25`, `n = floor(|steps|)`, `frac = |steps| − n`. Probability `1 − frac` goes to `n` steps and `frac` to `n + 1` steps, in the sign's direction.
  - Map step counts to the buckets `≥50 bp cut`, `25 bp cut`, `Hold`, `25 bp hike`, `≥50 bp hike`, summing everything ≥2 steps into the ≥50 buckets.
  - Drop buckets below 1%. Values are percentages that round to a 100 total.
- `start_rate` = FRED `DFF` (the effective rate) on/before `as_of`. `current_mid` = the midpoint of FRED `DFEDTARU`/`DFEDTARL` on/before `as_of`.
- Futures prices come from the daily close on/before `as_of` (yfinance history; backfill-safe).
- Section rows (Fed Watch, replacing the probability prose): `| Meeting | Implied Rate | Odds |`, e.g. `| Jan 27 | 3.82% | Hold 70% · 25 bp cut 30% |`, followed by the line `Market-implied, from fed funds futures (CME method). Not CME FedWatch data.` On failure: `| — | Not available for this date | — |`.

- [ ] **Step 1: Write the failing tests.**
  - `test_contract_symbol`.
  - `test_implied_path_hand_example`: Jan meeting on day 27 of 31, start 3.88, Jan contract 96.10 (avg 3.90) → `r1 = (3.90 − 3.88·27/31)/(4/31)`, to 4 dp.
  - `test_distribution_split`: expected 3.82 with mid 3.875 → steps −0.22 → Hold 78%, 25 bp cut 22%.
  - `test_distribution_two_steps`: expected 3.30 with mid 3.875 → steps −2.3 → `≥50 bp cut` 100%.
  - `test_fedwatch_missing_contract` → `[]`, and the section shows "Not available for this date".
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Verify the FOMC dates** (web fetch), then implement.
- [ ] **Step 4: Run the suite.** Expected: PASS. Live: Close 2026-12-24 shows two meetings with odds summing to 100%.
- [ ] **Step 5: Commit.** `feat: Fed Watch market-implied odds from fed funds futures`

### Task 10: Accuracy sweep, step-1 deferred minors, and prompt rules

**Files:**
- Modify: `generate_report.py`, `street_view.py`, `market_breadth.py`, `fill_narratives.py`, and the tests

**Interfaces and decisions:**
- **Data blank cells.** Generate Open, Close and Weekly for 12-24 and list every blank cell in a *data* column (not Signal/Notes/Reading columns, which Claude fills). Fill each from data (e.g. VIX day change = `fmt_pct(daily)`, crypto and commodity YTD = `fmt_pct(ytd)`), or `—`. The Put/Call rows render `—` with the Signal column text `No free data source`.
- **`street_view`:**
  - NaN `mean`/`current` → `—` (`math.isfinite`).
  - Analyst Actions show the target as `"$370 → $380"` when `priorPriceTarget` > 0.
  - `build_blocks` refills the Nasdaq-100 (to 5 up and 5 down) and each sector (to 3) from the next-ranked names after dedupe.
- **`market_breadth`:**
  - `get_ndx_bars(start: str)` takes the earliest needed date (callers pass `earliest_report_date − 30d`); drop `period="3mo"`.
  - The market-cap cache stores `{ticker: [cap, epoch]}`, with per-entry 7-day expiry, and still reads the old flat format.
- **`fill_narratives.SYSTEM_PROMPT`:**
  - Renumber the rules 1..N in order.
  - Delete rule 14's catalyst instruction.
  - Extend rule 17 with: Markets at a Glance, Index Scoreboard, Top Headlines, Unusual Volume, Earnings Results, Fed Watch odds table.
  - Add: "Do not write rate-move probabilities; the Fed Watch odds table is the only source."
- **Tests:**
  - `test_no_blank_data_cells_close` (the generated Close markdown has no `| |` in non-narrative sections, using an allowlist of narrative section titles).
  - `test_nan_target_dash`.
  - `test_prior_target_rendering`.
  - `test_blocks_refill_after_dedupe`.
  - `test_cap_cache_per_entry_expiry`.
  - `test_prompt_rules_numbered_and_cover_new_tables`.

- [ ] **Step 1:** Write the failing tests above.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the suite. Expected: PASS.
- [ ] **Step 5: Commit.** `fix: data blank cells, street view refill/NaN/prior targets, NDX window, cap cache, prompt rules`

### Task 11: End-to-end verification

- [ ] **Step 1:** Run `./.venv/bin/pytest -q`. Expected: all pass.
- [ ] **Step 2:** Generate, timing each run (expected under 8 minutes):
  - `--date 2026-12-24 --type both`
  - `--date 2026-12-24 --type weekly`
  - `--date 2026-12-28 --type open`
  - `--date 2026-11-20 --type close`
  - `--date 2026-11-26 --type close` (Thanksgiving)
- [ ] **Step 3:** Run `fill_narratives.py` on the 12-24 Open, the 12-24 Close and the 12-21 Weekly. Check that every new data section is byte-identical before and after (as in step 1's check).
- [ ] **Step 4:** Check consistency in each report: the scoreboard numbers equal the detail rows, and the glance values equal the Crypto, Commodities, Yield and DXY rows.
- [ ] **Step 5:** Check the backfill rules:
  - Nov 20: no futures (fallback label), no Dec headlines, consensus dashes, its own Fear & Greed.
  - Nov 26: closed rows.
- [ ] **Step 6:** Convert all five to PDF, render every page to PNG, and look at page 1 and every new section. Send the Close and Open 12-24 PDFs to TGore. **Do not merge or push.**
