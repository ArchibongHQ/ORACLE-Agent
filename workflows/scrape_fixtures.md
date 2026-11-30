# SOP: Fixture Scraper

## Objective

Populate `.tmp/fixtures/today.txt` with today's fixture schedule from multiple sources, deduplicated and normalised to UTC ISO-8601. Runs automatically via the worker cron so `today.txt` is always fresh before the 6:00am batch reads it.

## Required Inputs

- Network access to all scraped sites
- Python 3.9+ with all deps: `pip install -r requirements.txt`
- Chromium browser for Playwright sites: `python -m playwright install chromium`
- `.tmp/fixtures/` directory (created automatically if absent)

## Cron Schedule

| Time (local) | Trigger | Purpose |
| --- | --- | --- |
| 00:00 | Standalone scrape | Overnight fixture additions |
| 06:00 | Pre-step inside `runDailyBatch()` | Ensures today.txt is fresh before batch analysis |
| 11:45 | Standalone scrape | Mid-day refresh for CLI users |

The 6am scrape fires as the first step of `runDailyBatch()` in `apps/worker/src/index.ts`, not as
a separate cron entry — a standalone 06:00 scrape was removed when the daily batch moved to that
exact time, since both running at once raced the same `sportybet_today.json` write.

## Manual Run

```bash
# Scrape today (UTC)
python tools/scrape_fixtures.py

# Scrape a specific date
python tools/scrape_fixtures.py --date 2026-06-10

# Dry run — print results without writing to today.txt
python tools/scrape_fixtures.py --dry-run

# Skip Playwright scrapers (faster, ESPN + Sky Sports + BBC only)
python tools/scrape_fixtures.py --no-playwright

# Quiet — suppress log output
python tools/scrape_fixtures.py --quiet
```

## Output Format

`.tmp/fixtures/today.txt` — one fixture per line:

```text
Arsenal vs Chelsea, Premier League, 2026-06-07T15:00:00Z
FC Tokyo vs Cerezo Osaka, J League, 2026-06-07T05:00:00Z
```

## Sources

Sources run in order. All failures are non-fatal — a failed source is skipped with a WARN log.

| Source | Method | Status | Timezone | Notes |
| --- | --- | --- | --- | --- |
| **ESPN** | stdlib urllib, JSON API | ✅ Working | UTC | Primary; all 16 ORACLE leagues; no key |
| **Sky Sports** | requests, HTML entity JSON | ✅ Working | BST/GMT | Best on UK match days |
| **LiveScore** | requests, REST API | ✅ Working | UTC (Unix ts) | `prod-cdn-mev-api.livescore.com/api/v2/date` — no browser needed |
| **BBC Sport** | Playwright, screen-reader spans | ✅ Working | BST/GMT | "X versus Y kick off H:MM" pattern; date-specific URL |
| **Flashscore** | Playwright, JS DOM walk | ✅ Working | CET/CEST | Widest coverage; `headerLeague__wrapper` + `aria-label` |
| **BetExplorer** | Playwright, table DOM | ✅ Working | CET/CEST | Date URL `?yr=&mo=&dy=`; `js-tournament` league headers |
| **365Scores** | Playwright + `__INITIAL_STATE__` | ⚠️ Partial | CET/CEST | Returns 0 on quiet days; `window.__INITIAL_STATE__` not populated |
| **OneFootball** | Playwright + `__NEXT_DATA__` | ⚠️ Partial | UTC | Competition-specific URL; generalise when daily feed found |
| **SportyBet** | Playwright, JS state + DOM | ✅ Working | WAT (UTC+1) | Nigeria `/today` URL; DOM walk fallback; timezone fixed to WAT |
| **WhoScored** | Playwright | ❌ Blocked | BST/GMT | Cloudflare JS challenge — returns [] |

### ESPN League Slugs

| Slug | ORACLE League |
| --- | --- |
| `eng.1` | Premier League |
| `eng.2` | Championship |
| `esp.1` | La Liga |
| `ger.1` | Bundesliga |
| `ita.1` | Serie A |
| `fra.1` | Ligue 1 |
| `ned.1` | Eredivisie |
| `por.1` | Primeira Liga |
| `bel.1` | Belgian Pro League |
| `sco.1` | Scottish Premiership |
| `uefa.champions` | Champions League |
| `uefa.europa` | Europa League |
| `uefa.europa.conf` | Conference League |
| `jpn.1` | J League |
| `usa.1` | MLS |
| `fifa.world` | World Cup |

All 16 leagues fetched in parallel via `ThreadPoolExecutor(max_workers=4)`.

## Deduplication

Two fixtures are the same if their normalised dedup key matches:

```python
key = f"{normalise(home)}_vs_{normalise(away)}_{YYYY-MM-DD}"
```

`normalise()` lowercases, strips common suffixes (FC, AFC, SC, etc.), strips punctuation, and collapses whitespace. Existing lines in `today.txt` are preserved; only genuinely new fixtures are appended.

**Cross-source name variance**: Different providers use slightly different team names (e.g. "Yokohama F Marinos" vs "Yokohama F. Marinos"). Normalisation catches most cases. For mismatches that slip through, the batch analysis will process each as a separate fixture — the Odds API entry (with odds) takes precedence.

## Timezone Handling

- **ESPN**: UTC natively — no conversion needed
- **Sky Sports / BBC Sport / WhoScored**: BST (UTC+1, April–October) or GMT (UTC, November–March)
- **Flashscore / BetExplorer / 365Scores**: CEST (UTC+2, April–October) or CET (UTC+1, November–March)
- **LiveScore**: UTC natively (Unix timestamps from API)
- **SportyBet**: WAT (UTC+1, year-round, no DST)
- **OneFootball**: UTC natively (Next.js SSR)

Timezone offsets are approximated by calendar month. Daylight saving transitions mid-month may cause a 1-hour error on transition days (rare, acceptable).

## Edge Cases & Known Constraints

| Scenario | Behaviour |
| --- | --- |
| Off-season (no matches today) | ESPN returns 0; today.txt retains its last content |
| ESPN 429 / timeout | That league skipped with WARN; others continue |
| Sky Sports / BBC HTML structure change | Parser fails gracefully; other sources still run |
| WhoScored Cloudflare challenge | Detected by page title; returns [] immediately |
| Playwright not installed | Warning printed; falls back to ESPN + Sky Sports + BBC |
| `requests` not installed | Sky Sports and BBC silently skipped |
| Scrape failure in worker | `scrapeFixtures()` always resolves (non-fatal); batch continues with existing today.txt |
| Playwright sites redesign selectors | Returns [] gracefully; other sources still written |

## WhoScored Note

WhoScored uses Cloudflare with JavaScript fingerprinting. Standard Playwright (even with `AutomationControlled` disabled) is detected and served a challenge page. The scraper checks the page title and returns `[]` immediately. If future versions of `playwright-stealth` or Cloudflare bypass tools become available, this can be wired in as a drop-in replacement.

## Per-Fixture Stats Enrichment (`_fetch_fixture_detail`)

Separate from the fixture-listing scrape above: once a fixture is on `today.txt`, `_fetch_fixture_detail(event_id)` enriches it with odds + stats via SportyBet's underlying Sportradar gismo API. This is a different mechanism from the multi-source scrape and runs per-fixture, not once-daily.

**First-attempt data-acquisition mechanism (mandatory ordering):** Always call the **no-auth gismo host first** — `stats.fn.sportradar.com/sportybet/en/Etc:UTC/gismo/{query}` via plain `urllib.request` with just `_SB_HDR` (a `User-Agent` string, no token). This is what `_sb_get()`/`_gismo_doc()` already do for every call in `_fetch_fixture_detail()`. Only fall back to the SIR-widget-token-harvest technique (see `/sportybet-stats-probe` skill) if a query is later found that the no-auth host doesn't serve — to date (2026-06-23), every gismo query probed (including the new possession/corners endpoints below) returns identical data from both hosts, so the token-harvest path has never actually been needed in production and should stay a documented fallback, not the default.

**This table was stale for a long time — the "9-call pipeline + calls 10/11" framing undercounted the real endpoint set even before the 2026-07-20 pass below (a full code audit that session found 15 numbered calls already present). Verify against `_fetch_fixture_detail()`'s own `# N.` comments before trusting this table's count in future sessions — it has drifted from the real code more than once.**

| # | Endpoint | Parser | Output key |
| --- | --- | --- | --- |
| 1 | `factsCenter/event` (not gismo — SportyBet's own facts center) | `_parse_odds`/`_parse_half_markets`/`_parse_combo_markets`/`_parse_all_markets` | `odds.*` incl. `odds.allMarkets` (900+ markets, unconditional) |
| 2 | `gismo/match_info/{mid}` | inline | `home_id`/`away_id`/`home_uid`/`away_uid`/`season_id`/`statscoverage` |
| 3 | `gismo/stats_match_form/{mid}` | `_parse_form()` | `stats.form.{home,away}` |
| 4 | `gismo/stats_season_tables/{season_id}` | `_parse_standings()` | `stats.standings.{home,away}` — pos/points/played/gf/ga, **w/d/l/diff [2026-07-20]** |
| 5 | `gismo/stats_season_goals/{season_id}` | `_parse_goals()` | `stats.goals.{home,away}` |
| 6 | `gismo/stats_team_versusrecent/{home_uid}/{away_uid}` | `_parse_h2h()` | `stats.h2h` — total/home_wins/away_wins/draws/matches[] |
| 7 | `gismo/stats_season_overunder/{season_id}` | `_parse_overunder()` | `stats.overunder.{home,away}` — over15/25/35_pct, **ht_over05/15_pct [2026-07-20]** |
| 8 | `gismo/stats_season_fixtures/{season_id}` | `_parse_rest_congestion()` | `stats.congestion.{home,away}` |
| 9 | `gismo/match_funfacts/{mid}` | `_parse_funfacts()` | `stats.commentary` |
| 10 | `gismo/stats_season_uniqueteamstats/{season_id}` | `_parse_possession_value()` | `stats.possessionValue.{home,away}` — shots/corners/possession |
| 11 | `gismo/stats_team_lastxextended/{home_id}` and `/{away_id}` | `_parse_recent_form_corners()`/`_parse_recent_form_goals()`/`_parse_recent_match_details()` (+ **`_parse_recent_match_details_long()` [2026-10-17]**: matches 6-30 kept as `{cf, ca, date}` corner rows: `matches[5:30]`, the newest 5 stay with Recent5) | `stats.recentCorners`/`recentCornersAgainst`/`recentGoals`/`recentMatchDetails` (+ `recentMatchDetails_long`, read by the Recent10 corner group) |
| 12 | `gismo/stats_season_teamscoringconceding/{season_id}/{uid}/10` (×2) | `_parse_scoring_conceding()` | `stats.scoringConceding.{home,away}` |
| 13 | `gismo/stats_season_teamdisciplinary/{season_id}/{uid}` (×2) | `_parse_disciplinary()` | `stats.disciplinary.{home,away}` — yellow_avg/red_avg/**total_avg [2026-07-20]**, **yellowred_avg/penalties_against_avg [2026-10-17]**. There is NO fouls key on this endpoint (live-checked 2026-10-17: `foulsaverage` never existed, `fouls_avg` was always empty and is removed) |
| 14 | `gismo/stats_season_teampositionhistory/{season_id}/{uid}` (×2) | `_parse_position_history()` | `stats.positionHistory.{home,away}` |
| 15 | `gismo/stats_season_topgoals/{season_id}` | `_parse_top_goals()` | `stats.topGoals.{home,away}` |
| 16 | `gismo/stats_team_squad/{home_uid}` and `/{away_uid}` **[new, 2026-07-20]** | `_parse_squad_averages()` | `stats.squadAverages.{home,away}` — avg_age/avg_height_cm/avg_weight_kg |
| 17 | `gismo/stats_season_injuries/{season_id}` **[WS6 D6, 2026-10-17]** (season doc, memoised) | `_parse_season_injuries()` → `_parse_availability()` | `stats.availability.{home,away}.{missing,doubtful,missing_usual_starters,missing_top_scorer,keyPlayerPresent}` — also folded into the event-level `availability` by `_merge_event_availability()` |
| 18 | `gismo/stats_team_averagesquad/{uid}` (×2) **[WS6 D6]** | `_parse_average_squad()` | `stats.availability.<side>.formation` (+ usual-XI ids used for the compare) |
| 19 | `gismo/match_squads/{mid}` **[WS6 D6]** (filled near kick-off) | `_parse_match_squads()` | `stats.availability.<side>.confirmed_xi` (+ confirmed-XI compare) |
| 20 | `gismo/stats_team_nextx/{uid}/5` (×2) **[WS6 D7]** | inside `_parse_rest_congestion()` | `stats.congestion.<side>.{next_opponent,next_competition,rotation_risk}` |
| 21 | `match_info` (call #2, no new call) **[WS6 D8]** + `stats_team_info/{away_uid}` stadium + Open-Meteo elevation (cached `.tmp/cache/elevation.json`) + **[L2]** Open-Meteo match-day forecast at the real stadium `googlecoords` (`_forecast_for_venue`, kickoff hour to +2 h UTC: max wind, summed rain, temp at kickoff, worst WMO code; cached `.tmp/cache/forecast.json`, 6 h TTL; 3-failure breaker; used only when the legacy `ORACLE_FETCH_WEATHER` table gave nothing; **`ORACLE_FETCH_FORECAST`**, default on, `off` makes zero calls; feeds only `stats.conditions`, never the TS `fetched.weather` lambda penalty) | `_parse_conditions()` / `_parse_venue()` | `stats.conditions.{referee,weather,pitchcondition,temperature,wind,travel_km,altitude_m,away_home_altitude_m,wind_kmh,precip_mm,temp_c,weather_code}`, `stats.venue.{googlecoords,pitchsize}` |
| 22 | `stats_team_info/{uid}` (call #19 above, no new call) **[WS6]** | `_parse_team_profile(…, kickoff_uts)` | `stats.teamProfiles.<side>.{manager_since,manager_days}` and `stats.teamInfo.<side>.manager_days` (the key the engine reads) |
| 23 | **[PR 9, 2026-11-24] budgeted extra pass** `_run_gismo_extra()` after the whole card (not inside `_fetch_fixture_detail`): season docs first (one request per season), then per-match, then per-team; `ORACLE_GISMO_EXTRA_BUDGET` requests (default 150, `0` = off), 4 workers, 120 s cap and never past the enrichment budget. All logged only. | `stats_season_referees/{season}` (roster only: NO card counts or games) · `stats_formtable/{season}/2` (= 1st-half table; path is `/{season}/{tabletype}/{matchtype}`) · `stats_season_leaguesummary/{season}` · `stats_season_topcards/{season}` (uid-keyed) · `stats_season_meta/{season}` · `match_insights/{mid}` · `stats_match_get/{mid}` · `stats_team_transfers/{uid}` (uid-keyed; the `_id` silently returns ANOTHER team) | `stats.referees` / `formtable` / `leagueSummary` / `topCards` / `seasonMeta` / `matchInsights` / `matchGet` / `teamTransfers`; flagged hooks `ORACLE_STATS_REFEREES` (CARDS) and `ORACLE_STATS_FH_TABLE` (HALVES), both default off |

### WS6 data acquisition (2026-10-17.1) — new datum -> where it lands

| Datum | Source (live-checked 2026-10-16) | Output key |
|---|---|---|
| D1 home/away table | `stats_season_tables` row `winHome…posAway` | `stats.standings.<side>.venue.{home,away}.{played,w,d,l,gf,ga,points,pos}` |
| D2 position history | `stats_season_teampositionhistory/{season}/{uid}` -> `currentseason[uid]` (the old parser looked for a key that does not exist: 0/131 coverage) | `stats.positionHistory.<side>.{trend_last5,rounds,tableSize}` |
| D3 full over/under | `stats_season_overunder` per-team `total/home/away` blocks, lines 0.5–5.5, `p1`/`p2` | `stats.overunder.<side>.{over05…over55_pct,ht_*,sh_*,matches,venue{…},total{…}}` |
| D3 scoring/conceding | `stats_season_teamscoringconceding/{season}/{uid}/10` (last-10 window) | `stats.scoringConceding.<side>.{total,home,away}.*`, `minutes.{scored,conceded}`; half-time fields ONLY where the league records half-time scores (El Salvador's second tier has none: omitted, not 0) |
| seasonHalves | same doc: `goalsscoredfirsthalf`/`goalsconcededfirsthalf` vs totals | `stats.seasonHalves.<side>.{goals_p1,goals_p2,matches}` (absent without half-time data) |
| D4 league baselines | `stats_season_overunder.league.totals` + finished fixtures of the SAME tournament sample (BTTS) + `uniqueteamstats` (corners/cards x2 = per MATCH; `conversion` = league goals / league shots on target) | `stats.league.{matches,goals_ft_avg,goals_p1_avg,goals_p2_avg,over,btts_rate,btts_matches,corners_avg,cards_avg,conversion}` |
| D5 team season stats | `stats_season_uniqueteamstats` | `stats.possessionValue.<side>.{goals_scored_avg,goals_conceded_avg,offsides_avg,freekicks_avg,yellow_cards_avg,red_cards_avg,clean_sheets,matches,conversion}` (`conversion` = goals / all shots, per team) |
| D6 availability | rows 17–19 above | see table above |
| D7 next match | row 20 above | `rotation_risk` only when BOTH tournament ids are known |
| D8 conditions | row 21 above | `stats.conditions.*` |
| D9 line movement | no scraper change. The ENGINE stamps `odds_open` on a candidate that an earlier run of the date priced, from the append-only store `odds_open_<date>.json` next to `method_<date>.json` (`run._stamp_odds_open`; first write wins; absent-then-repriced candidates keep their first price; a first sighting stamps nothing). `tools/settlement/learning.py::build_rows` stores `odds_open` and `movement = (odds_open - closing)/odds_open`, NULL without a stamp (the board price is not a fallback: it makes movement a function of clv). Limit: a date analysed once has no movement | `learning row.{odds_open,movement}` |
| D10 Understat advanced | `tools/fetch_xg.py --advanced-only` (`understat.com/getLeagueData/{slug}/{season}`, plain HTTP, six leagues EPL/La_liga/Bundesliga/Serie_A/Ligue_1/RFPL) -> `.tmp/xg/understat_adv_*.json` -> `build_xg_table.py` (rolling window) | `xg.<side>.{npxg,npxga,ppda,oppda,deep,deep_allowed}`; absent for every other league, never estimated |
| D11 specials history [WS9-A] | `match_details/{mid}` for each team's last <=10 matches (ids from the lastx docs above; cached forever in `.tmp/cache/match_details/`; empty/unparseable docs are NOT cached) | `stats.specialsRecent.<side>.{n,for,against}` — per-match averages of corners/cards/yellow/red/offsides/fouls/shots/sot. Cost bounds: only the 10 most recent matches per team are tried, and uncached fetches share a per-run budget `ORACLE_SPECIALS_FETCH_BUDGET` (default 300, `<=0` = unbounded; cached reads are free). `corners_1h`/`cards_1h` are NOT produced yet: the real feed's half split has not been captured (see the xfail test in `tools/test_scrape_specials.py`), so 1H corner/card markets stay unsettled. Switch off with `ORACLE_FETCH_SPECIALS=off` |

**statscoverage as a data-quality reason [2026-10-17]:** the event's `statscoverage` flags (`leaguetable`, `formtable`, `headtohead`, `complexstat`) that are explicitly False are appended to a non-applicable family's reason in the method census (engine `source_families.COVERAGE_REASONS`, verifier `aux["na_reasons"]`). The ledger scan (`test_data_ledger.py`) also follows `_safe(_parse_x, ...)` parsers, loop-written keys and the event `xg.<side>.*` block.

**Caching:** season-level docs (`stats_season_x/{season}`, one slash) are memoised per run by `_gismo_doc`; the new season doc `stats_season_injuries` rides on that. Per-team docs (position history, scoring/conceding, nextx, averagesquad) are not repeated per season. Each new block is wrapped in `_safe()` so one parser failure never nulls a fixture's odds/stats.

**Rule:** a new field is not done until it has a `contract/data_ledger.json` entry and a consumer (and is listed in `tools/test_gismo_raw_fields.py` as parsed or ignored-with-reason).

**No real xG field exists anywhere in SportyBet/Sportradar's gismo API** (confirmed via non-headless Playwright capture of the Sportradar SIR widget, 93 captured responses, 2026-06-23 — see memory `oracle_sportybet_possession_value_endpoints.md`). `shots_on_target_avg` + `shots_off_target_avg` from endpoint #10 is the closest available shot-volume proxy for xG, and feeds the engine's possession-value feature-store work as such — it is NOT real xG and must not be relabelled as one downstream.

Endpoint #10 is keyed by team **`_id`** (matching `home_id`/`away_id` from `match_info`, NOT `home_uid`/`away_uid` — confirmed live 2026-06-23; this differs from `stats_season_overunder`, which is `uid`-keyed). Endpoint #11's per-match `corners` field is `{home, away}` keyed by venue, not by queried side — the parser matches each match's `teams.home/away._id` against the queried team id to pick the right side. **Endpoint #16 is `uid`-keyed** (confirmed live 2026-07-20 against a real MLS Next Pro fixture — passing `_id` silently returns an empty `players[]`, not an error, same trap class as #7).

**H2H aggregate stats [2026-07-20]:** `packages/runtime/src/selectFixtures.ts`'s `computeH2hAggregate()` derives BTTS%/Over1.5%/Over2.5% from endpoint #6's `matches[]` — a pure TS-side computation, not a new gismo call. H2H-specific corners/cards were live-checked and confirmed genuinely absent from endpoint #6's per-match objects (unlike endpoint #11's, which do carry corners) — do not re-probe this without a new reason to suspect the schema changed; see `_parse_h2h`'s docstring for the exact confirmed key list.

**Squad-averages data quality [2026-07-20]:** endpoint #16's `height`/`weight` fields use `0` as Sportradar's null sentinel for an unmeasured player (not a real 0cm/0kg) — confirmed on a real lower-tier roster (4/13 and 4/19 players had `height=0`). `_parse_squad_averages()` excludes zero-valued height/weight from the average; a missing sentinel pattern was NOT observed for `birthdate` (age), so that field has no equivalent filter.

**Win Probability, standings W/D/L "used for analysis," and engine-coefficient wiring [2026-07-20]:** see `packages/engine/src/marketsV3/engines/corners.ts`'s `heightCornersAdjustment()` (a small, bounded squad-height nudge on corners pricing) and `packages/runtime/src/sportyBetStats.ts`'s `buildMotivation()` (extended with a position-trend dampening refinement). Both are deliberately narrow, bounded extensions of already-live mechanisms — not new free-floating coefficients — per this codebase's established discipline for activating a new signal without its own walk-forward validation cycle first. Full rationale in the session's plan file (referenced from `handoff.md`).

## Enrichment Budget, Timeout Ladder & Failure Telemetry (2026-10-03)

**Timeout ladder — the inner stop must fire before the outer kill:**

| Layer | Value | Where |
|---|---|---|
| Enrichment budget (`ORACLE_ENRICH_BUDGET_SEC`) | 1200s (20 min) default | `tools/scrape_fixtures.py` `enrich_sportybet_events` |
| Top-up budget (`ORACLE_TOPUP_BUDGET_SEC`) | 0 = unbounded (runs to completion) since 2026-10-12; was 600s | `tools/scrape_fixtures.py` `--enrich-missing` |
| Process kill (`ACQUIRE_PY_TIMEOUT_MS`) | 40 min | `apps/worker/src/dailyAcquisition.ts` (+ `goalsAccumulator.ts`) |
| Top-up kill (`TOPUP_ENRICH_TIMEOUT_MS`) | 60 min (was 15) | same file — backstop for the unbounded top-up |
| Downstream wait (`ACQUIRE_CHAIN_TIMEOUT_MS`) | 130 min (was 80) | same file — report/batch wait for the acquire job |

Pinned by `apps/worker/test/timeoutLadder.test.ts`. Before this, a 30-min budget sat under a 25-min kill: the kill always won (`timed out after 1500000ms`, `acquired:0`, no lake write), and the 20-min chain wait logged "proceeding anyway" every day.

**The budget really stops work now.** The pool is shut down with `cancel_futures=True` (a `with ThreadPoolExecutor` exit waits for every queued fixture — the old "stop" only stopped reading results), and the loop polls with `wait(timeout=5)` so the budget is checked even when no fixture completes.

**Gismo memo.** `_gismo_doc` memoises per query per pass (in-flight dedupe; `None` cached too). Season-level docs (`stats_season_*/{season}`) are shared across every fixture in a league — on a 683-fixture card this removes thousands of duplicate calls. Reset by `_sb_timing_reset()`.

**Failure kinds.** The `[enrich-timing]` line now ends with e.g. `failures=N http_429=… timeout=… conn=… http_4xx=…`. `_sb_get` retries a 429/503 once (Retry-After, else ~2s). If failures are mostly `timeout`/`conn` rather than `http_429`, reduce workers for large cards instead (`swarm_max_workers` call site).

## Generic All-Markets Capture (`_parse_all_markets`, added 2026-06-23)

A single live SportyBet fixture carries 900+ markets in its `markets[]` array (machine-verified: 951 on `sr:match:66457034`, Portugal vs Uzbekistan). `_parse_all_markets()` captures EVERY market unconditionally into `odds.allMarkets` — id, name, desc, group, specifier, outcomes (each outcome's `desc` is already a human-readable label straight from the API, e.g. "Over 1.5", "Yes"). This is layered on top of, not instead of, the existing 10 hand-picked typed fields and the new `_parse_half_markets()` typed accessors for named exotics users actually reference by name (Win Either Half, Both Halves Over/Under X.5, 1st/2nd-half O/U — exact market IDs in that function's docstring). Three tiers, one shared `markets_payload`, zero extra fetches.

## New Stats Sources (probed + wired 2026-06-23)

Per-team supplementary stats sources, each a standalone `tools/fetch_*.py` / `tools/scrape_*.py` module (not part of the fixture-listing scrape above — called separately, same "never blocks, degrades to None" convention):

| Source | Tool | Method | Status | Notes |
| --- | --- | --- | --- | --- |
| **FotMob** | `tools/fetch_fotmob.py` | Playwright headless, response interception | ✅ Working | Plain HTTP 401s — FotMob added a crypto-signed `X-Fm-Req` header (~Oct 2024) that a real browser computes correctly but bare `requests` can't replicate without reverse-engineering the secret (the `soccerdata` library removed FotMob support over this rather than maintain a workaround). Team-ID resolved via the site's own rendered search page, then the team-overview page's own API calls are intercepted. |
| **Transfermarkt** | `tools/scrape_transfermarkt_live.py` | Plain `requests`, no auth | ✅ Working | Genuinely zero browser/GPU footprint — distinct from `tools/fetch_transfermarkt.py` (the historical Kaggle-CSV-based GBM-feature builder; same site, different purpose, don't confuse the two). Team search ranks by an opaque relevance order, NOT a name match — filter candidates by checking the result's display label actually contains the query (live-verified: searching "Arsenal" returns unrelated "SD Tenisca" before "Arsenal FC"). |
| **Sofascore** | `tools/fetch_sofascore.py` | Playwright **non-headless** (`headless=False`), response interception | ✅ Working | `api.sofascore.com` 403s even through Playwright in headless mode — this is the one site in this codebase where headless itself fails a TLS/JS fingerprint check, not just the usual ORB-blocked-request issue `--disable-blink-features` fixes everywhere else. Team search has no working API either (also 403s) — resolved via the site's own rendered search box, reading result links straight out of the DOM after typing. Captures events/last, events/next, standings/seasons live; player-statistics/seasons needs a separate tab click, not currently captured. |
| **FBref** | — | — | ❌ Blocked | Genuine interactive Cloudflare challenge (identical ~27.6KB "Just a moment..." shell in headless AND non-headless). Not bypassed — CAPTCHA-class block, out of scope per owner's "probe, don't bypass" constraint. |
| **footystats.org** | — | — | ❌ Blocked | Same Cloudflare challenge as FBref. |
| **ESPN FC (RSS)** | — | — | ❌ Blocked | RSS endpoints return HTTP 202 with an empty body (bot-mitigation gate) on every URL variant tried. ESPN's JSON fixture API (used elsewhere in this same file for fixture listing) is unaffected — only the RSS news feed is blocked. |
| **WhoScored `/Fixtures`** | — | — | ❌ Blocked (path-specific) | A fake-200 fingerprint-script gate (`cx-resources.oddschecker.com/fingerprint/verify-client.js`), not a visible Cloudflare challenge — distinct from this file's existing `WhoScoredScraper` Cloudflare-challenge finding above. Notably NOT site-wide: `/Teams/.../Show/...` pages load fine in both headless modes — an unexploited source for team-level data if ever prioritised. |

The Athletic, Sky Sports, and BBC Sport are wired as RSS sources in `tools/enrich_news.py` (`source="rss_news"`), not here — see `workflows/news_intel.md`.

## Scrape Swarm (Kimi → Haiku fallback, added 2026-06-23)

`tools/swarm_dispatch.py` provides shard fan-out + an LLM extraction-fallback layer for both this scraper and `enrich_news.py`. The LLM is a resilience layer over the existing deterministic fetch code (invoked only when a shard's deterministic parse comes back empty — selector or schema drift), not a replacement for it; the urllib/Playwright fetch code is unchanged and still does 100% of the actual HTTP/browser work.

Two SEPARATE concurrency-cap functions — do not conflate them:

- `swarm_max_workers(n)` — thin, network-only shards (plain HTTP fetch, LLM-fallback call). Capped at 8 on local Windows, one worker per shard on a VPS (`ORACLE_IS_VPS=true`).
- `browser_swarm_max_workers(n)` — Playwright/browser-page shards (real Chromium renderer process per worker). Capped at 4 on local Windows, one worker per shard on a VPS.

**Why two functions, not one:** reusing the thin-worker cap (8) for a browser-page workload caused two real BSODs (`0x50`/`0x3B`) within ~10 minutes on this box's integrated GPU — see memory `oracle_swarm_gpu_bsod_incident`. Any new concurrency-tuned call site must pick the correct one for its workload type; if a third workload class is ever added (e.g. a heavier per-worker subprocess), give it its own cap function rather than reusing either of these.

LLM extraction fallback cascade (`llm_extract_fallback`): Kimi K2.6 (Moonshot API, `KIMI_API_KEY`) first, then the local Claude Code CLI pinned to `--model haiku` (free, no network dependency) as fallback, then `None`. Haiku is appropriate here specifically because this is data-extraction, not analysis/decision-making — the codebase's "Opus/Fable only" rule (`packages/llm/src/callClaudeCode.ts`) is scoped to the decision layer, not the acquisition layer.

### Cloud portability

Claude Code cloud sessions/routines CANNOT run Playwright — the security proxy lacks HTTP CONNECT (anthropics/claude-code#11791), and this applies at every network-access level. Pure-HTTP paths (ESPN/Sky fixture listing, the entire SportyBet gismo sidecar via `urllib`) work in cloud; all Playwright scrapers must run either on this box or on GitHub Actions runners (`.github/workflows/browser-scrape.yml` — the nightly off-box browser tier committing to the `data` branch; it currently ships Understat only — FotMob is deferred because its team list comes from the worker's on-disk sidecar).

The browser-page caps in `tools/swarm_dispatch.py` apply only on local Windows; GH runners/Linux are uncapped but must keep politeness pacing.

## [2026-10-03] Enrich top-up and table-first season goals

- `python tools/scrape_fixtures.py --enrich-missing` enriches only sidecar events with odds AND stats None and merges them back by eventId (full list + `coverage` preserved, checkpoints included). The worker runs it once after the main scrape when `coverage.enrichedPct` < 95 (fail-open, 60 min kill, `ORACLE_TOPUP_BUDGET_SEC` default 0 = unbounded since 2026-10-12). Never call `enrich_sportybet_events` on a subset without `on_checkpoint`: its default checkpoint overwrites the sidecar with only that subset.
- `stats_season_goals` sums a goals-by-minute breakdown and undercounts on low-coverage leagues (Cymru 143528: 1.41 goals/match league-wide, Connah's Quay scoredsum 4 vs table gf 27). `merge_goals` is now table-first per side; season_goals is used only where the table has no row, and dropped when the league total is < `_SEASON_GOALS_MIN_LEAGUE_GPM` (1.6). `repair_event_goals(event)` repairs an already-scraped sidecar event (goals + proxy xG; real xG untouched).
