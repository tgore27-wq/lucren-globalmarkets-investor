# Replace Broken Data Sources — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every empty or junk data section of the Open, Close and Weekly reports gets real, same-day data. The new sections are Street View (Wall Street consensus), Nasdaq-100 movers, the top 3 sectors and Global Market Movers.

**Architecture:** New data logic goes in small, flat modules beside the existing scripts, matching the `market_breadth.py` pattern:
- `movers.py`, `street_view.py`, `global_markets.py`, `news_feeds.py`.
- In each module, the network fetch is a thin wrapper around a pure function that takes data and returns rows, so the logic can be unit-tested without the network.
- `generate_report.py` wires these modules in and drops its dead FMP and Finnhub code paths.
- The S&P 500 daily bars are downloaded **once per process** (an in-memory cache in `market_breadth`) and shared by breadth, movers, sectors and Street View.

**Tech Stack:** Python 3.14 at `/usr/local/bin/python3`, yfinance 1.4.1, pandas, requests, `xml.etree` (for RSS), and pytest (test-only, in `.venv`).

**Spec:** `docs/superpowers/specs/2026-12-28-data-sources-design.md`

## Global Constraints
- **Work in a git worktree on branch `feat/data-sources`** (under `.claude/worktrees/`). The main checkout must stay on `main`, because cron runs `run_report.sh` from it and pushes to the **public** repo. Never push, and never merge to `main`, without TGore's approval.
- The cron interpreter is `/usr/local/bin/python3`. New code may only use packages it already has (yfinance, pandas, requests, stdlib). pytest lives only in `.venv` (`python3 -m venv --system-site-packages .venv`), and `.venv/` goes in `.gitignore`.
- No blank table cells anywhere: every missing value renders as `—`, using `cell()` from Task 1.
- Any source can fail on its own: catch the error, print one `  [source] …` log line, and render `—` rows. Never raise out of a fetcher.
- Never show stale data as current. Analyst actions appear only if dated within 2 trading days. Global indices are ranked only if they traded in the session. Consensus is labelled `Consensus as of YYYY-MM-DD` (the fetch date).
- Never ask Claude to compute dates. Don't touch the holiday logic.
- `run_report.sh` must still stage only `$MD`. Leave `post_discord.py`'s private-ideas guard untouched.
- Keep `FINNHUB_API_KEY` and `FMP_API_KEY` in `.env` (option B may reuse FMP). Delete only the dead code that uses them.
- New on-disk caches (`ndx_universe_cache.json`, `marketcap_cache.json`) are gitignored, the same as `sp500_universe_cache.json`.
- The full run must fit in its 10-minute head start. Log each task's added wall time in its verification step.

## Review Focus
1. **Backfill dates (step 3) where the source only has current or future data.** This applies to AV earnings (future only), yfinance 5-minute pre-market data (about the last 60 days), RSS headlines (current only) and consensus (current only). Expected: those sections render `—` or "no headlines for this window", never another day's data. Tests: `test_extended_movers_old_date_empty` (Task 3), `test_earnings_past_week_dashes` (Task 4), `test_select_headlines_window` (Task 8).
2. **US market holiday, or a run before Yahoo prints today's bar.** On holidays, yfinance serves the prior session as "today". Expected: movers use the last bar on or before the report date (as breadth already does), and global indices whose bar date ≠ report date are listed as Closed. Tests: `test_rank_movers_uses_last_bar_on_or_before` (Task 1), `test_rank_global_closed` (Task 7).
3. **A ticker in more than one Street View block** (e.g. NVDA is a mega-cap and also moved most). Expected: it appears once, in its first block. Test: `test_street_view_dedupes` (Task 6).
4. **A Yahoo column rename, or a ticker with no consensus** (ERIE returns 404). Expected: that row shows `—` cells and the rest renders. Tests: `test_parse_rating_actions_firm_fallback` (Task 5), `test_street_row_missing_consensus` (Task 6).
5. **The Claude fill step "improving" new real-data tables or inventing catalysts.** Expected: Street View, Global Movers and mover tables pass through unchanged, and a catalyst is filled only from a supplied headline, otherwise `—`. Test: `test_system_prompt_protects_new_tables` (Task 8).

---

### Task 1: Test harness, shared S&P bars, and S&P 500 movers

**Files:**
- Modify: `.gitignore` (add `.venv/`, `ndx_universe_cache.json`, `marketcap_cache.json`)
- Create: `tests/conftest.py` (put the repo root on `sys.path`, plus a `make_bars(closes: dict[str, list[float]], volumes=None, start="2026-12-14")` fixture that builds a yfinance-style `(ticker, field)` MultiIndex DataFrame with `Close` and `Volume`)
- Create: `movers.py`, `tests/test_movers.py`
- Modify: `market_breadth.py` (add a cached bars getter, used by `fetch_market_breadth`)
- Modify: `generate_report.py` (add `cell()`, rewrite `gainer_loser_rows`, remove `fetch_gainers_losers`, wire the close report to S&P movers)

**Interfaces:**
- Produces: `cell(v) -> str` in `generate_report.py`: returns `"—"` for `None`, `""` or NaN, else `str(v)`.
- Produces: `market_breadth.get_sp500_bars() -> pd.DataFrame | None`, memoized per process (`functools.lru_cache`). `fetch_market_breadth` calls it instead of downloading for every date.
- Produces: the `Mover` dict `{"ticker": str, "company": str, "sector": str, "close": float, "pct": float, "vol_ratio": float | None}`.
- Produces: `movers.daily_changes(bars, universe, as_of: str, week_start: str | None = None) -> list[Mover]`. It uses the last bar on or before `as_of`. With `week_start`, the reference is the last close before `week_start`, matching `compute_breadth`. `vol_ratio` is the last bar's volume ÷ the 20-bar average (`None` if under 20 bars).
- Produces: `movers.rank_movers(changes: list[Mover], n: int = 5) -> tuple[list[Mover], list[Mover]]`. Gainers sorted by pct descending, losers ascending.
- Produces: `gainer_loser_rows(items: list[Mover]) -> list[str]` in the format `| {i} | {ticker} | {company} | {close:.2f} | {fmt_pct(pct)} | {vol_ratio:.1f}x | — |`. Pads to 5 rows with `| — | — | — | — | — | — | — |`.

- [ ] **Step 1: Create the worktree and test environment.** `git worktree add .claude/worktrees/data-sources -b feat/data-sources`, then copy the untracked `docs/superpowers/` (spec and plan) from the main checkout into the worktree, then `python3 -m venv --system-site-packages .venv && ./.venv/bin/pip install pytest` inside the worktree.
- [ ] **Step 2: Write the failing tests** in `tests/test_movers.py`:
```python
def test_rank_movers_orders_and_limits(make_bars):
    bars = make_bars({"AAA": [10, 11], "BBB": [10, 9], "CCC": [10, 10.5], "DDD": [10, 8]})
    uni = [{"ticker": t, "company": t + " Inc", "sector": "X"} for t in "AAA BBB CCC DDD".split()]
    g, l = movers.rank_movers(movers.daily_changes(bars, uni, "2026-12-15"), n=2)
    assert [m["ticker"] for m in g] == ["AAA", "CCC"] and round(g[0]["pct"], 2) == 10.0
    assert [m["ticker"] for m in l] == ["DDD", "BBB"]

def test_rank_movers_uses_last_bar_on_or_before(make_bars):
    bars = make_bars({"AAA": [10, 11, 50]})               # bars dated 12-14, 12-15, 12-16
    ch = movers.daily_changes(bars, [{"ticker": "AAA", "company": "", "sector": ""}], "2026-12-15")
    assert round(ch[0]["pct"], 2) == 10.0                  # the 12-16 bar is ignored

def test_gainer_rows_no_blank_cells():
    rows = gr.gainer_loser_rows([{"ticker": "AAA", "company": "", "sector": "", "close": 11.0, "pct": 10.0, "vol_ratio": None}])
    assert len(rows) == 5 and all("|  |" not in r and "| |" not in r for r in rows)
```
- [ ] **Step 3: Run** `./.venv/bin/pytest tests/test_movers.py -v`. Expected: it FAILS because `movers` and `cell` don't exist yet.
- [ ] **Step 4: Implement** the interfaces above. In `main()`, replace `fetch_gainers_losers()` with `rank_movers(daily_changes(get_sp500_bars(), get_sp500_universe(), report_date))`, computed per report date inside the date loop. `build_close_report` keeps its parameters.
- [ ] **Step 5: Run the tests.** Expected: PASS.
- [ ] **Step 6: Live check.** `/usr/local/bin/python3 generate_report.py --date 2026-12-24 --type close`. Expected: Top Gainers/Losers list 5 S&P 500 names each, with company names and no blank cells. The log shows only one breadth bar download.
- [ ] **Step 7: Commit.** Run `git add` with the explicit file paths only, then `git commit -m "feat: S&P 500 movers from shared bars; no blank mover cells"`.

### Task 2: Nasdaq-100 universe and market caps

**Files:**
- Modify: `market_breadth.py`, `tests/test_movers.py`

**Interfaces:**
- Produces: `market_breadth.get_ndx_universe() -> list[{"ticker","company","sector"}]`. Reads the Wikipedia page `https://en.wikipedia.org/wiki/Nasdaq-100`, picking the first table that has a `Ticker` column. It is cached in `ndx_universe_cache.json` for 7 days, with the same stale-cache fallback as `get_sp500_universe`. Tickers use `-` instead of `.`.
- Produces: `market_breadth.get_ndx_bars() -> pd.DataFrame | None`. Memoized, with `period="3mo"`.
- Produces: `market_breadth.get_market_caps(tickers: list[str]) -> dict[str, float]`. Uses `yf.Ticker(t).fast_info["marketCap"]` with 8 threads, cached in `marketcap_cache.json` for 7 days. Tickers that fail are left out.
- Produces: `market_breadth.top_by_market_cap(n: int = 10) -> list[str]`, the S&P 500 tickers sorted by cap.

- [ ] **Step 1: Write the failing test** `test_parse_ndx_table`. Given a saved HTML snippet (fixture string) containing a 3-row `Ticker | Company | GICS Sector` table, the parse helper `market_breadth._parse_ndx_html(html) -> list[dict]` returns 3 dicts, with `BRK.B` converted to `BRK-B`.
- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement** the interfaces.
- [ ] **Step 4: Run it.** Expected: PASS. Live check: `/usr/local/bin/python3 -c "import market_breadth as m; print(len(m.get_ndx_universe()), m.top_by_market_cap(10))"` prints about 100 and 10 recognizable mega-caps. Log the first-run cap fetch time; it should be under 60s.
- [ ] **Step 5: Commit.** `feat: Nasdaq-100 universe and market-cap cache`

### Task 3: Pre-market and after-hours movers (replaces FMP)

**Files:**
- Modify: `movers.py`, `tests/test_movers.py`, `generate_report.py` (delete `_fmp_ok`, `fmp_valid`, `fetch_premarket_movers`, `fetch_afterhours_movers` and `FMP_BASE`; rewrite `mover_rows`)

**Interfaces:**
- Consumes: `Mover`, `get_sp500_bars`, `get_sp500_universe`.
- Produces: `movers.rank_extended(intraday: pd.DataFrame, prev_close: dict[str, float], universe, session: str, report_date: str, n: int = 5) -> tuple[list[Mover], list[Mover]]`.
  - `session="pre"` uses bars from 04:00 to 09:29 ET on `report_date`. `session="post"` uses 16:00 to 19:59 ET.
  - `pct` is the last price in that window vs. `prev_close`. For `pre`, `prev_close` is the prior session's close; for `post`, it is the `report_date` close.
  - `close` holds the latest extended-hours price.
  - Tickers with no bars in the window are skipped.
- Produces: `movers.fetch_extended_movers(session: str, report_date: str, n: int = 5)`, which does a bulk `yf.download(tickers, period="5d", interval="5m", prepost=True, group_by="ticker")`. It returns `([], [])` immediately if `report_date` is more than 55 days before today.
- Produces: `mover_rows(items: list[Mover]) -> list[str]` in the format `| {ticker} | {company} | {fmt_pct(pct)} | — |`, padded to 3 rows with `| — | — | — | — |`.
- The close report's section heading becomes `## After-Hours Movers (early, as of 4:20 PM ET)`.

- [ ] **Step 1: Write the failing tests.**
  - `test_rank_extended_pre_window`: a 5-minute fixture with bars at 08:00 (AAA 105, BBB 95) and 10:00 (AAA 200), with `prev_close` of AAA 100 and BBB 100. Assert the gainer is AAA at `+5.0` (the 10:00 bar is ignored) and the loser is BBB at `-5.0`.
  - `test_extended_movers_old_date_empty`: `fetch_extended_movers("pre", "2026-09-01") == ([], [])` with no network call (monkeypatch `yf.download` to raise).
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** the interfaces and wire them into `main()`, replacing the FMP calls.
- [ ] **Step 4: Run them.** Expected: PASS. Live: `--date 2026-12-28 --type open` shows 3 pre-market gainers and 3 losers that are S&P 500 names, or `—` rows if run outside a session. Report the time this adds.
- [ ] **Step 5: Commit.** `feat: S&P 500 pre-market/after-hours movers via yfinance; drop FMP`

### Task 4: Earnings calendar from Alpha Vantage (replaces Nasdaq)

**Files:**
- Modify: `generate_report.py` (delete `_fetch_nasdaq_earnings_day`, `_NASDAQ_HEADERS` and `_NASDAQ_TIME_LABELS`; rewrite `fetch_earnings_calendar`), `tests/test_earnings.py`

**Interfaces:**
- Consumes: `get_sp500_universe`, `get_market_caps`.
- Produces: `pick_notable_earnings(csv_text: str, week_dates: list[str], caps: dict[str, float]) -> list[dict]`. It returns 5 dicts `{"day","date"}`, plus `{"ticker","company","time","eps_est"}` when an S&P 500 ticker in `caps` reports that day. The largest cap wins.
  - `time` maps `pre-market`→`Pre`, `post-market`→`After`, and anything else→`TBD`.
  - `eps_est` is `""` when blank, so it renders `—`.
- Produces: `fetch_earnings_calendar(report_date) -> list[dict]` (same shape as today). It makes one AV call (`function=EARNINGS_CALENDAR&horizon=3month`) and caches the CSV per process.
- The fill prompt's rule 11 changes its source name from "(Nasdaq)" to "(Alpha Vantage)".

- [ ] **Step 1: Write the failing tests.**
  - `test_pick_notable_largest_cap`: a CSV with 2026-12-29 rows for ZZZ (not in caps), AAA (cap 1e11, `pre-market`, est 1.25) and BBB (cap 5e11, `post-market`). Assert Tue → BBB / `After`, and that the other days have no `ticker`.
  - `test_earnings_past_week_dashes`: for week dates with no CSV rows, all 5 entries lack `ticker`, and the rendered table rows contain `—` and no blank cells.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS. Live: the earnings table for `--date 2026-12-28 --type open` shows real S&P names, or `—` for empty holiday days.
- [ ] **Step 5: Commit.** `feat: earnings calendar from AV filtered to S&P 500; drop Nasdaq`

### Task 5: Fear & Greed headers, and analyst-actions fix with freshness gate

**Files:**
- Modify: `generate_report.py` (`fetch_fear_greed` headers; delete `_finnhub_ok`, `finnhub_valid`, `FINNHUB_BASE` and the Finnhub branch of `fetch_analyst_actions`), `street_view.py` (create), `tests/test_street_view.py`

**Interfaces:**
- `fetch_fear_greed` sends `User-Agent` (Chrome 131 macOS string), `Accept: application/json, text/plain, */*`, `Referer: https://www.cnn.com/` and `Origin: https://www.cnn.com`.
- Produces: `street_view.parse_rating_actions(df: pd.DataFrame, ticker: str, company: str, start: str, end: str) -> list[dict]`. Each dict is `{"ticker","company","from","to","firm","target","action"}`.
  - Keep rows with a date in [start, end].
  - `firm = row.get("Firm") or row.get("GradeCompany") or "—"`.
  - `target = f"${currentPriceTarget:,.0f}"` if it is > 0, else `"—"`.
  - `action` is one of `up`, `down`, `init`, `main`, `reit`.
- Produces: `street_view.fetch_analyst_actions(report_date: str, max_age_trading_days: int = 2) -> tuple[list, list]`.
  - Scans the whole S&P 500 universe with 8 threads. `start` = the trading day `max_age_trading_days − 1` sessions before `report_date`, using `is_trading_day` from `generate_report`.
  - Upgrades = `up`, plus `init` with a Buy-type `to`. Downgrades = `down`. Capped at 6 each, largest cap first.
- The builders render the Upgrades and Downgrades sub-tables **only if that list is non-empty**. Otherwise they omit the sub-table, heading included. When both are empty, the whole old "Analyst Actions" section is dropped, and Street View (Task 6) takes its place.

- [ ] **Step 1: Write the failing tests.**
  - `test_parse_rating_actions_firm_fallback`: one DataFrame uses the `Firm` column, another uses `GradeCompany`, and both give `firm == "Bernstein"`. A `currentPriceTarget` of 0 gives `target == "—"`.
  - `test_parse_rating_actions_window`: rows dated 11-12 and 12-23 with window 12-22..12-24 → only the 12-23 row.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement**, and wire `street_view.fetch_analyst_actions` into `main()` (open, close and weekly; weekly uses a window of `monday`–`friday`).
- [ ] **Step 4: Run them.** Expected: PASS. Live: Fear & Greed logs a number, and analyst actions log `0/0` (Yahoo is frozen at 11-12) with no Analyst Actions sub-tables in the output.
- [ ] **Step 5: Commit.** `fix: analyst actions Firm column, price targets, freshness gate; CNN F&G headers; drop Finnhub`

### Task 6: Street View, 11 sector ETFs, and top-3 sectors

**Files:**
- Modify: `street_view.py`, `tests/test_street_view.py`, `generate_report.py` (add `XLC`, `XLB` and `XLP` to `ETFS`; add `ETF_GICS`; insert the Street View section in all three builders)

**Interfaces:**
- Consumes: `Mover`, `daily_changes`, `rank_movers`, `get_ndx_universe`, `get_ndx_bars`, `top_by_market_cap`.
- `ETFS` gains `"XLC": "Communication Services"`, `"XLB": "Materials"` and `"XLP": "Consumer Staples"`.
- `ETF_GICS = {"XLK":"Information Technology","XLF":"Financials","XLV":"Health Care","XLE":"Energy","XLY":"Consumer Discretionary","XLI":"Industrials","XLU":"Utilities","XLRE":"Real Estate","XLC":"Communication Services","XLB":"Materials","XLP":"Consumer Staples"}`.
- Produces: `street_view.fetch_consensus(tickers: list[str]) -> dict[str, dict]`, using 8 threads.
  - Each value is `{"buy": strongBuy+buy, "hold": hold, "sell": sell+strongSell, "mean": analyst_price_targets["mean"], "current": analyst_price_targets["current"]}`, taken from the `period == "0m"` row of `recommendations`.
  - Tickers that fail are left out.
- Produces: `street_view.top_sectors(etf_pct: dict[str, float], changes: list[Mover], n: int = 3, per: int = 3) -> list[dict]`. Each dict is `{"etf","sector","pct","leaders": list[Mover]}`.
  - `leaders` are the `per` S&P names with `sector == ETF_GICS[etf]` and the highest `pct`.
  - ETFs with a `None` pct are skipped.
- Produces: `street_view.build_blocks(sp_g, sp_l, ndx_changes: list[Mover], sectors: list[dict], megacaps: list[str], changes_by_ticker: dict[str, Mover]) -> list[tuple[str, list[Mover]]]`. It returns the blocks in this order:
  1. `"S&P 500 Movers"`: 5 gainers + 5 losers.
  2. `"Nasdaq-100 Movers"`: the top 5 and bottom 5 of `ndx_changes`.
  3. One block per sector, titled `"{sector} ({etf} {fmt_pct})"`.
  4. `"Mega-Caps"`.
  A ticker already shown is skipped in later blocks, and empty blocks are dropped.
- Produces: `street_view.format_street_view(blocks, consensus, as_of_fetch: str, title: str) -> list[str]`. It renders a `## {title}` heading, the line `*Wall Street consensus as of {as_of_fetch}. Source: analyst ratings via Yahoo Finance.*`, then for each block a `### {block}` heading and a table with columns `| Ticker | Company | Move | Consensus | Avg Target | Upside |`.
  - Consensus renders as `Buy {b} · Hold {h} · Sell {s}`. Avg Target renders as `$1,234`. Upside is `(mean/current − 1)` passed through `fmt_pct`.
  - Any missing value renders `—`.
- Titles: `Street View — How Wall Street Sees Today's Movers` for Open and Close, and `Street View — The Week's Movers` for Weekly (week changes via `week_start`).
- Placement: in Open and Close, the section goes where "Analyst Actions" was. If fresh analyst sub-tables exist (Task 5), they follow directly after Street View.
- Signed % only, no ▲/▼ glyphs. This is my call, to avoid PDF font risk.

- [ ] **Step 1: Write the failing tests.**
  - `test_top_sectors_ranks_and_leaders`: etf_pct `{"XLE": 1.8, "XLK": -0.5, "XLU": 0.9, "XLB": 0.2, "XLF": None}` with movers spread across sectors → `["XLE","XLU","XLB"]`, and XLE's leaders are its top-3 Energy names by pct.
  - `test_street_view_dedupes`: NVDA appears in S&P gainers, NDX movers and the megacaps → it appears exactly once, under "S&P 500 Movers".
  - `test_street_row_missing_consensus`: a ticker missing from `consensus` renders `| T | Co | +1.00% | — | — | — |`.
  - `test_upside_math`: mean 233.39 and current 141.85 → `+64.53%`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** and wire into the three builders and `main()`. Sector ETF % values come from the existing `prices[etf]["daily"]` (and `"weekly"` for the weekly report).
- [ ] **Step 4: Run them.** Expected: PASS. Live: the close report for 2026-12-24 shows four blocks, 30–40 rows, no duplicates, no blank cells, and the Sector ETFs table has 11 rows. Report the time this adds; the Polygon rate limit means the 3 extra ETFs cost about 36s.
- [ ] **Step 5: Commit.** `feat: Street View (consensus, Nasdaq-100 movers, top-3 sectors, mega-caps); 11 sector ETFs`

### Task 7: Global Market Movers

**Files:**
- Create: `global_markets.py`, `tests/test_global_markets.py`
- Modify: `generate_report.py` (replace `INTL_INDICES` with the 17 entries; replace the Open report's "International Markets — Overnight" table; add sections to Close, after Major Indices, and to Weekly, after "Major Indices — Week in Review")

**Interfaces:**
- `INTL_INDICES` (keep the name, since `fetch_prices` and `compute_prices_for_date` use it) = the 17 entries, as `country → (index name, ticker)`:

  | Country | Index | Ticker |
  |---|---|---|
  | Japan | Nikkei 225 | `^N225` |
  | South Korea | KOSPI | `^KS11` |
  | Hong Kong | Hang Seng | `^HSI` |
  | China | Shanghai Comp. | `000001.SS` |
  | Taiwan | TAIEX | `^TWII` |
  | India | Nifty 50 | `^NSEI` |
  | Australia | ASX 200 | `^AXJO` |
  | Germany | DAX | `^GDAXI` |
  | UK | FTSE 100 | `^FTSE` |
  | France | CAC 40 | `^FCHI` |
  | Eurozone | Euro Stoxx 50 | `^STOXX50E` |
  | Switzerland | SMI | `^SSMI` |
  | Spain | IBEX 35 | `^IBEX` |
  | Italy | FTSE MIB | `FTSEMIB.MI` |
  | Canada | TSX | `^GSPTSE` |
  | Brazil | Bovespa | `^BVSP` |
  | Mexico | IPC | `^MXX` |

- Produces: `global_markets.rank_global(rows: list[dict], is_fresh: Callable[[str], bool], key: str = "daily", n: int = 5) -> tuple[list, list, list[str]]`.
  - Each row is `{"country","index_name","close","date",key}`.
  - It returns `(top, bottom, closed_names)`. Rows that aren't fresh, or whose `key` is `None`, go to `closed_names` as `"{index_name}"`.
  - With fewer than 10 fresh rows, it splits them evenly with no overlap.
- Produces: `global_markets.format_global_table(top, bottom, closed, title: str, pct_label: str) -> list[str]`.
  - Renders a `## {title}` heading and a table with columns `| Rank | Index | Country | Close | {pct_label} |`. Rows run top 1–5, then one separator row `| — | — | — | — | — |`, then bottom 1–5.
  - If `closed` is non-empty, a line `*Closed: A, B, C*` follows the table.
- Freshness: Open and Close use `is_fresh = lambda d: d == report_date`. Weekly uses `monday <= d <= friday` with `key="weekly"`.
- Titles:
  - Open: `Global Markets — Overnight Leaders & Laggards` (Daily %).
  - Close: `Global Markets — Today` (Daily %).
  - Weekly: `Global Markets — Week in Review` (Weekly %).

- [ ] **Step 1: Write the failing tests.**
  - `test_rank_global_top_bottom`: 12 fresh rows → 5 top sorted descending, 5 bottom sorted ascending, no overlap.
  - `test_rank_global_closed`: DAX dated 12-23 with report date 12-24 → DAX is in `closed` and not ranked.
  - `test_format_global_no_blank_cells`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** and wire. Grep `fill_narratives.py` and `convert_to_pdf.py` for "International Markets" and update any references.
- [ ] **Step 4: Run them.** Expected: PASS. Live: Open 2026-12-24 shows the ranked table with a Closed line. Report the time this adds (11 more yfinance histories).
- [ ] **Step 5: Commit.** `feat: Global Market Movers across 17 major indices with closed-market rule`

### Task 8: News headlines from CNBC and MarketWatch, plus prompt guardrails

**Files:**
- Create: `news_feeds.py`, `tests/test_news_feeds.py`
- Modify: `fill_narratives.py` (replace `fetch_news`; fetch the feeds once per run and select per file; update the system prompt)

**Interfaces:**
- `FEEDS = [("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"), ("CNBC Markets", "https://www.cnbc.com/id/20910258/device/rss/rss.html"), ("CNBC Earnings", "https://www.cnbc.com/id/15839135/device/rss/rss.html"), ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories")]`
- Produces: `news_feeds.parse_rss(xml_text: str, source: str) -> list[dict]`. Each dict is `{"title","source","published": datetime (UTC aware)}`. HTML entities are unescaped, and items that don't parse are skipped.
- Produces: `news_feeds.select_headlines(items, start: datetime, end: datetime, limit: int = 30) -> list[dict]`.
  - Keeps items with `start <= published <= end`, deduped by lowercased alphanumeric title, newest first.
  - It drops the channel-title item (e.g. "MarketWatch.com - Top Stories").
- Produces: `news_feeds.fetch_all() -> list[dict]` (fetches every feed with a browser UA, each failing on its own) and `news_feeds.format_headlines(items) -> str`, which gives `• [Source] Title` per line, or `(No headlines available for this report window — do not reference specific news.)`.
- Windows, in ET:
  - Open: from the prior day at 16:00 to the report date at 09:30.
  - Close: from the report date at 09:30 to 16:30.
  - Weekly: from the prior Friday at 16:00 to this Friday at 17:00.
  - Derive the report type from the filename prefix (`Open_`, `Close_`, `Weekly_`).
- Prompt changes:
  - Rule 14 now reads: "Catalyst columns: fill ONLY from a supplied headline that names that company; otherwise write `—`."
  - Add a rule that the Street View, Global Markets, Top Gainers/Losers and Pre-Market/After-Hours tables are pre-filled real data and must be left exactly as written.
  - Rule 3 adds: "If the news context says no headlines are available, do not reference specific news events."

- [ ] **Step 1: Write the failing tests.**
  - `test_parse_rss_cnbc_fixture` uses a 2-item RSS fixture with `&apos;` and a CDATA title.
  - `test_select_headlines_window` checks that items outside the window are excluded, duplicates are collapsed, and the channel title is dropped.
  - `test_system_prompt_protects_new_tables` asserts that `"Street View"`, `"Global Markets"` and `"otherwise write \`—\`"` appear in `fill_narratives.SYSTEM_PROMPT` (use the existing constant's actual name).
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS. Live: `/usr/local/bin/python3 -c "import news_feeds as n; print(len(n.fetch_all()))"` prints 50 or more.
- [ ] **Step 5: Commit.** `feat: CNBC/MarketWatch headlines for narratives; tighten catalyst and table guardrails`

### Task 9: End-to-end verification (still on the branch)

- [ ] **Step 1:** Run `./.venv/bin/pytest -v`. Expected: all tests pass.
- [ ] **Step 2:** Generate the reports into the worktree only, without running `run_report.sh` (it pushes and posts): `/usr/local/bin/python3 generate_report.py --date 2026-12-24 --type both` and `--date 2026-12-28 --type open`, then `--date 2026-12-24 --type weekly`. Time each run. Expected: each finishes in under 8 minutes.
- [ ] **Step 3:** Run `fill_narratives.py` on one Open and one Close file (in the worktree). Then check that the pre-filled real-data tables are byte-identical before and after the fill, by diffing the extracted sections.
- [ ] **Step 4:** Run `grep -nE '\|\s*\|' Open/Open_12-24-26.md Close/Close_12-24-26.md Weekly/Weekly_12-21-26.md`. Expected: no empty cells in the generated, non-narrative sections.
- [ ] **Step 5:** Convert to PDF with `convert_to_pdf.py`, then **visually render** every page that contains Street View, Global Markets and the mover tables (as memory requires for pages 4–5) and check for column overlap.
- [ ] **Step 6:** Report the results to TGore, with the PDF sent via SendUserFile. Do **not** merge to `main` or push until TGore approves. After approval, merge `feat/data-sources` into `main` locally. The next cron run then pushes the code to the public repo, so confirm TGore is fine with the tests and docs becoming public, or gitignore them first.
