# Daily Fixture and Data Acquisition: Agent Guide

Purpose: collect one day's football fixtures, odds and statistics from public
sources and combine them into one clean dataset per match. This guide covers
acquisition only. It does not cover analysis, pricing, betting or reporting.

Everything here is self-contained. No project code, paths or configuration are
needed to follow it.

---

## 0. Plain-English terms

| Term | Meaning |
|---|---|
| Fixture | One scheduled match: two teams, a competition, a kickoff time. |
| Event ID | The bookmaker's unique ID for a match, for example `sr:match:12345678`. Used to request that match's odds. |
| Listing | A bookmaker page that lists upcoming matches, grouped by competition. |
| Sweep | One query against the listing, for one time window (today, next 24 hours, next 3 days). |
| Pagination | Fetching a long list one page at a time (`pageNum=1, 2, 3...`) until a page comes back empty. |
| Odds market | A type of bet with its prices, for example "1X2" (home/draw/away) or "Over/Under 2.5 goals". |
| Gismo | The statistics API behind the bookmaker's stats pages (provided by Sportradar). Queries are named, for example `match_info/{id}`. |
| uid vs _id | A team has two IDs in gismo. Some queries key by `_id`, others by `uid`. Using the wrong one returns empty data silently. |
| xG (expected goals) | A measure of chance quality: the sum of how likely each shot was to become a goal. |
| FotMob / Understat / FBref | Football statistics websites. Sources for xG and match data. |
| Playwright | A browser-automation library. Used only as a fallback when a page has no usable API. |
| WAT | West Africa Time, UTC+1. Many listing requests and the "today" boundary use it. Always pass an explicit date. |
| Rate limit | A cap on how many requests a site accepts per minute. Exceeding it returns HTTP 429 or 503. |

---

## 1. Quick start

1. Choose the date (YYYY-MM-DD). Use WAT unless you have a reason not to.
2. Run the listing sweep (Section 3, Step 1) and confirm it returns events.
3. Run the per-match detail pass (Section 3, Step 3) on those events.
4. Run the external enrichment (Section 3, Step 4) and join it (Step 5).
5. Write the outputs (Section 4) and check coverage (Section 5).
6. If coverage is short, follow the failure rules (Section 6) before rerunning.

---

## 2. Sources

All endpoints below are unauthenticated unless marked. Send a normal browser
User-Agent header on every request.

| # | Data | Endpoint | Access |
|---|---|---|---|
| S1 | Upcoming fixtures (primary list) | `https://www.sportybet.com/api/ng/factsCenter/pcUpcomingEvents?sportId=sr%3Asport%3A1&marketId=1%2C18%2C10%2C29%2C11%2C26%2C36%2C14%2C60100&pageSize=100&pageNum={page}&todayGames=true&timeline=1.4` | Anonymous |
| S2 | Wider upcoming window | Same URL with `todayGames=false&timeline=24` | Anonymous |
| S3 | Three-day window | Same URL with `todayGames=false&timeline=3` | Anonymous |
| S4 | All odds for one match | `https://www.sportybet.com/api/ng/factsCenter/event?eventId={eventId}&productId=3` (URL-encode `eventId`) | Anonymous |
| S5 | Stats (gismo) | `https://stats.fn.sportradar.com/sportybet/en/Etc:UTC/gismo/{query}` | Anonymous |
| S6 | Fixtures cross-check | ESPN: `https://site.api.espn.com/apis/site/v2/sports/soccer/{league_slug}/scoreboard?dates=YYYYMMDD` | Anonymous |
| S7 | Fixtures cross-check | LiveScore: `https://prod-cdn-mev-api.livescore.com/api/v2/date/soccer/{YYYY-MM-DD}/1?countryCode=NG&paging=false&locale=en` | Anonymous |
| S8 | Fixtures cross-check | Sky Sports fixtures page `https://www.skysports.com/football/fixtures` (HTML) | Anonymous |
| S9 | Live xG and match data | FotMob: `https://www.fotmob.com/api/data/matches?date=YYYYMMDD` and `https://www.fotmob.com/api/data/teams?id={team_id}` | Anonymous |
| S10 | Season xG | Understat: `https://understat.com/getLeagueData/{league_slug}/{season}` | Anonymous |
| S11 | Historical results and closing odds | football-data.co.uk: `https://www.football-data.co.uk/mmz4281/{season}/{DIV}.csv` (main leagues), `https://www.football-data.co.uk/new/{CODE}.csv` (extra leagues) | Anonymous |
| S12 | Weather forecast | Open-Meteo: `https://api.open-meteo.com/v1/forecast` (hourly `temperature_2m,wind_speed_10m,precipitation,weather_code`) | Anonymous |
| S13 | Venue elevation | Open-Meteo: `https://api.open-meteo.com/v1/elevation` | Anonymous |
| S14 | Team strength ratings | ClubElo: `http://api.clubelo.com/{YYYY-MM-DD}` | Anonymous |
| S15 | Injuries | API-Football: `https://v3.football.api-sports.io` | Key `API_FOOTBALL_KEY` (optional) |
| S16 | Sharp (low-margin) odds | The Odds API: `https://api.the-odds-api.com/v4` | Key `ODDS_API_KEY` (optional) |
| S17 | Second results source | BetExplorer: `https://www.betexplorer.com/football/results/?year={y}&month={m}&day={d}` | Anonymous (HTML) |
| S18 | Fallback for any gap (xG, injuries, referee, stats) | Google AI Mode search page, read through a headless browser | Browser only |

Keys are optional. When a keyed source is missing, use the fallback in its row
(S18 or another anonymous source). A missing key is never a reason to stop.

### Links

| Source | Site | Documentation or reference |
|---|---|---|
| S1–S4 SportyBet | [sportybet.com](https://www.sportybet.com) | No public API docs. Verify endpoints with a sample request. |
| S5 Sportradar gismo | [sportradar.com](https://www.sportradar.com) | [Sportradar](https://www.sportradar.com) (the gismo stats feed is not publicly documented) |
| S6 ESPN | [espn.com](https://www.espn.com) | [ESPN site API (unofficial)](https://site.api.espn.com/apis/site/v2/sports/soccer/) |
| S7 LiveScore | [livescore.com](https://www.livescore.com) | No public API docs. |
| S8 Sky Sports | [skysports.com](https://www.skysports.com/football/fixtures) | Fixtures page, HTML only. |
| S9 FotMob | [fotmob.com](https://www.fotmob.com) | No public API docs. |
| S10 Understat | [understat.com](https://understat.com) | No public API docs. |
| S11 football-data.co.uk | [football-data.co.uk](https://www.football-data.co.uk) | [Data notes](https://www.football-data.co.uk/notes.txt) |
| S12–S13 Open-Meteo | [open-meteo.com](https://open-meteo.com) | [Forecast and elevation docs](https://open-meteo.com/en/docs) |
| S14 ClubElo | [clubelo.com](http://clubelo.com) | [ClubElo API](http://api.clubelo.com) |
| S15 API-Football | [api-football.com](https://www.api-football.com) | [API-Football documentation](https://www.api-football.com/documentation-v3) |
| S16 The Odds API | [the-odds-api.com](https://the-odds-api.com) | [The Odds API documentation](https://the-odds-api.com/liveapi/guides/v4/) |
| S17 BetExplorer | [betexplorer.com](https://www.betexplorer.com) | No public API docs. |
| S18 Google AI Mode | [google.com](https://www.google.com) | Browser automation: [Playwright docs](https://playwright.dev/python/docs/intro) |
| xG background | [FBref](https://fbref.com) | Reference for xG definitions and team/league data. |

Links marked "unofficial" or "no public API docs" describe endpoints that were
reverse-engineered from the sites' own pages. Confirm them with a sample
request before you rely on them.

---

## 3. Acquisition steps

Run the steps in order. Each step's output is the next step's input.

### Step 1: Discover today's fixtures from the listing (S1, S2, S3)

1. For each of the three sweeps (S1, S2, S3):
   - Request page 1 with `pageNum=1`.
   - Read the response. The fixtures are in `data.tournaments[]`. Each
     tournament has `id` (for example `sr:tournament:17`), `name` and
     `events[]`.
   - Request the next page (`pageNum+1`) while the page still has events.
   - Stop at the first empty page, or at page 12 (a safety cap).
   - Stop early if the response reports `totalNum` and you have collected that
     many events.
   - Wait about 0.2 seconds between requests.
2. Convert each event to a record:

   | Field | Source |
   |---|---|
   | `eventId` | `event.eventId` (keep the `sr:match:` prefix) |
   | `home` | `event.homeTeamName` |
   | `away` | `event.awayTeamName` |
   | `league` | `tournament.name` |
   | `leagueId` | `tournament.id` |
   | `kickoff_utc` | `event.estimateStartTime` (milliseconds since epoch), formatted as `YYYY-MM-DDTHH:MM:SSZ` |
   | `marketCount` | `event.totalMarketSize` (or the length of `event.markets`), 0 if missing |

3. Keep only events whose `kickoff_utc` date equals the target date.
4. Dedupe. Two sweeps can return the same match. Remove duplicates by
   `eventId`, and also by the triple (`home`, `away`, `kickoff_utc`).
5. Drop a record if `home`, `away` or `estimateStartTime` is missing. Count
   these drops.
6. Validate each `eventId` against `^sr:match:\d+$`. Drop anything that does
   not match, and count it.

Optional filter: if you only want adult men's football, drop virtual or
esports matches and youth, reserve or women's teams. Use whole-word patterns.
A plain substring test for "esport" wrongly drops real clubs such as
"Desportivo". Keep dropped counts per reason.

Record the listing telemetry: pages read, pages that answered, events seen,
duplicates removed, and the API's own total (`totalNum`). Pages that answered
matter most: an empty result with no page answering means the network failed.
An empty result with pages answering means the day genuinely has no fixtures.

Quick test (one page):

```bash
curl -s -H "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/125.0.0.0" \
  "https://www.sportybet.com/api/ng/factsCenter/pcUpcomingEvents?sportId=sr%3Asport%3A1&marketId=1%2C18%2C10%2C29%2C11%2C26%2C36%2C14%2C60100&pageSize=100&pageNum=1&todayGames=true&timeline=1.4" \
  | head -c 500
```

### Step 2: Cross-check the fixture list (S6, S7, S8, optional browser crawl)

Other sites list the same matches under different names and times. Use them to
find fixtures the bookmaker listing missed.

1. Query each source for the target date. ESPN needs one request per league
   slug. LiveScore and Sky return the day's list in one request.
2. Normalise each team name (see Step 5) and match fixtures on the unordered
   pair of team names plus the kickoff date (within 2 hours).
3. Add any unmatched source fixture as a cross-check record. Keep it separate
   from bookmaker records, because it has no odds and no `eventId`.
4. Optional: a headless browser can crawl the same sites when the plain
   requests fail. Treat it as a last resort.

Bookmaker records win on conflict. Do not replace a bookmaker `eventId` with a
source's name.

### Step 3: Fetch the detail for each bookmaker event (S4, S5)

Make these calls per event. Wait about 0.15 seconds between calls, and allow
8 seconds per call (25 seconds for the odds call, which is large).

**3a. All odds (S4).** Call the event URL with the URL-encoded `eventId`.
The response is `{ "data": { ... } }`. Each odds market is a key whose value
holds the prices, for example home/draw/away. Store the raw object. Flatten it
later only if you need it.

**3b. Stats (S5).** Call these gismo queries in this order. A query that fails
returns `null` for that field. Never stop the whole event for one failed call.

| Order | Query | Gives | ID used |
|---|---|---|---|
| 1 | `match_info/{match_no}` | Team IDs, season ID, tournament ID, coverage flags | `match_no` is the number after the last colon of `eventId` |
| 2 | `stats_match_form/{match_no}` | Recent form per team | match |
| 3 | `stats_season_tables/{season_id}` | League table (position, points, goals for/against) | season |
| 4 | `stats_season_goals/{season_id}` | Season goals scored and conceded per team | season |
| 5 | `stats_team_versusrecent/{home_uid}/{away_uid}` | Head-to-head history | **uid** |
| 6 | `stats_season_overunder/{season_id}` | Over/under percentages per team | season, **keyed by uid** |
| 7 | `stats_season_fixtures/{season_id}` | Season fixture list (for rest days and congestion) | season |
| 8 | `stats_team_nextx/{uid}/5` | Team's next 5 matches across all competitions | **uid** |
| 9 | `match_funfacts/{match_no}` | Pre-match facts text | match |
| 10 | `stats_season_uniqueteamstats/{season_id}` | Season shots, corners, possession | season |
| 11 | `stats_match_lineup/{match_no}` | Lineup and formation (post-kickoff only) | match |
| 12 | `stats_season_topgoals/{season_id}`, `stats_season_topassists/{season_id}` | Leading scorers and assisters | season |
| 13 | `stats_team_info/{uid}` | Stadium, manager, squad details | **uid** |
| 14 | `stats_match_stats/{match_no}` | Detailed match stats (post-match only) | match |
| 15 | `stats_season_injuries/{season_id}` | Season injury list | season |
| 16 | `stats_team_averagesquad/{uid}` | Average squad age and value | **uid** |
| 17 | `match_squads/{match_no}` | Confirmed squads (near kickoff) | match |

ID rules (these cause silent empty results when wrong):

- Use `uid` for `stats_team_versusrecent`, `stats_season_overunder`,
  `stats_team_nextx`, `stats_team_info`, `stats_team_averagesquad`. Read the
  `uid` values from `match_info`, not `_id`.
- Use the numeric `_id` for everything else that is team-keyed.
- Validate every ID is all digits before putting it in a URL path. Reject
  anything else. This also blocks path-traversal input.

Some queries return data only after kickoff (items 11, 14). Expect `null`
before kickoff and do not treat that as a failure.

**Season-level queries repeat for every match in a league.** Cache season
results in memory for the run (`stats_season_*` keyed by the query string), so
each season query is fetched once. Do not cache per-match or per-team queries.

**Retry rule:** on HTTP 429 or 503, wait the `Retry-After` value (cap 5 s, or
1.5–2.5 s with jitter if absent) and retry once. Any other error: no retry.

### Step 4: Fetch external enrichment (S9–S18)

Run these after Step 3, once per run (not per match) where the source is a
league or team table.

| Enrichment | Source | Scope | Notes |
|---|---|---|---|
| Live team xG | S9 FotMob | Per date | Fetch the day's matches list, match team names to FotMob team IDs, then fetch each team's page for recent xG. |
| Season xG | S10 Understat | Per league and season | One request per league. Team names differ from the bookmaker; normalise before joining. |
| Results and closing odds (history) | S11 football-data.co.uk | Per league and season | CSV files. Use for team strength and form history, not for today's prices. |
| Weather | S12 Open-Meteo | Per venue and kickoff hour | Needs venue coordinates. Get elevation (S13) only if you need it. |
| Elo ratings | S14 ClubElo | Per date | One CSV of all clubs. Join by team name. |
| Injuries | S15 API-Football (keyed) | Per team | Fallback: S18. |
| Sharp odds | S16 The Odds API (keyed) | Per event | Gives a second price set for comparison. Fallback: none needed. |
| Results cross-check | S17 BetExplorer | Per date | Use to confirm final scores after the match. |
| Any remaining gap | S18 Google AI Mode through a browser | Per team or match | Last tier. Cache every answer. Tag each value with `source: "ai_mode"` and treat it as lower confidence. |

Gap-fill order for xG, when you have many teams missing data: list the teams
with no value from S9 and S10, then query S18 for those teams, most important
first (teams playing today before teams playing later). Cap the number of
browser queries per run (for example 40 teams).

### Step 5: Combine into one record per event

1. Start from the bookmaker record (Step 1) and attach the odds (Step 3a) and
   the stats (Step 3b).
2. Normalise each team name before any join. Lowercase it, remove accents,
   remove punctuation, collapse spaces, and strip common club suffixes ("FC",
   "CF", "SC", "AFC"). Apply the same function to every source. Using two
   different normalisers silently misses matches.
3. Attach external enrichment (Step 4) by the normalised home and away names.
   Store each attached value with its source name and timestamp.
4. Record which sources contributed to each event (a list of source names).
   This tells a later agent what is missing and why.
5. Do not invent a value. A field with no source is `null`.

Combined record (shape):

```json
{
  "eventId": "sr:match:12345678",
  "home": "Team A",
  "away": "Team B",
  "league": "Premier League",
  "leagueId": "sr:tournament:17",
  "kickoff_utc": "2026-12-01T15:00:00Z",
  "marketCount": 120,
  "odds": { "<market name>": { "<side>": 1.85, "...": "..." } },
  "stats": { "standings": {}, "goals": {}, "h2h": {}, "overunder": {}, "...": {} },
  "statscoverage": { "standings_status": "ok" },
  "external": {
    "xg": { "home": {}, "away": {}, "source": "understat" },
    "weather": { "temp_c": 12.0, "precip_mm": 0.0, "source": "open-meteo" },
    "elo": { "home": 1795.2, "away": 1702.8, "source": "clubelo" }
  },
  "sources_used": ["sportybet:listing", "sportybet:event", "gismo", "understat", "open-meteo", "clubelo"]
}
```

Field names inside `odds`, `stats` and `external` depend on what each source
returns. Keep the raw values as returned. Name the keys after the source's
own names, not invented ones.

---

## 4. Outputs

Write everything under one folder per date, for example `out/YYYY-MM-DD/`.

| File | Contents |
|---|---|
| `fixtures.json` | Listing records from Step 1, after dedupe and validation. |
| `cross_check.json` | Unmatched fixtures from Step 2. |
| `events.json` | Combined records (Step 5), one per bookmaker event. |
| `coverage.json` | The numbers in Section 5. |
| `raw/` (optional) | Raw responses, cached by URL and date. Lets you rerun without requesting again. |

Write files atomically: write to a temporary file, then rename. A crash must
not leave a half-written file that looks complete.

---

## 5. Coverage checks

Write these numbers to `coverage.json` and read them before you trust the run:

| Check | Pass condition |
|---|---|
| Listing pages answered | At least 1 page answered in each sweep. |
| Events after filters | Count is within the API's `totalNum` (allow a few percent for changes during the run). |
| Duplicates removed | Reported, not hidden. |
| Dropped records by reason | Each reason is counted separately (no identity, bad start time, failed ID check, optional filter). |
| Odds present | Share of events with at least one odds market. Low values mean the odds call failed for many events. |
| Stats present | Share of events with a non-null `match_info` result. |
| External enrichment | Share of events with xG, weather and Elo. Report each one. |
| Date check | Every `kickoff_utc` falls on the target date. |

Rule of thumb: a run where the listing returned events but odds are present
for almost none of them has a problem with the detail calls, not with the
listing.

---

## 6. Failure rules

| Symptom | Likely cause | Action |
|---|---|---|
| No listing page answered | Network down, DNS failure, or site blocking | Retry later (for example after 30 minutes). Do not record an empty day. |
| Pages answered but zero events | Genuinely no fixtures for that date | Record an empty day. Check the next day is not also empty. |
| Many HTTP 429 or 503 | Rate limit | Slow down (double the wait between requests). Retry the failed calls only. |
| Odds missing for many events | Event call timing out on large events | Raise the timeout for the odds call to 25 s. Retry those events once. |
| Stats null for every event | Wrong ID type (`_id` vs `uid`) or changed endpoint | Check Section 3, Step 3b ID rules. Call `match_info` for one event by hand and inspect the IDs. |
| Keyed source returns an auth error | Missing or invalid key | Use the fallback source in Section 2. |
| Browser fallback fails repeatedly | Page structure changed | Stop using it for this run, note it in `coverage.json`, and continue with the other sources. |

Retry only the failed items, not the whole run. Keep every successful response
so the rerun costs little.

Never delete data from a previous good run to make room for a new one. If a
new run is worse than the last one, keep both and report the difference.

---

## 7. Schedule (suggested)

1. Run the full pipeline once early in the local morning. Listings are
   published ahead of matchdays, so the first run already has most fixtures.
2. Run a second pass a few hours later. It picks up late additions and fresh
   odds.
3. Run the slow external enrichment (Step 4 browser fallback, season xG) once
   a day during an off-peak window, not alongside the main run.

Run times are suggestions. Adjust them to the local timezone and the sites'
publishing times.

---

## 8. Operating rules

- Use public endpoints only. Do not log in, do not use stolen or shared
  credentials, and do not bypass access controls.
- Keep request rates low. The pacing numbers above are the minimum, not a
  target.
- Respect each site's terms of use. These endpoints are unofficial and may
  change without notice.
- Keep keys in environment variables, never in output files or logs.
- Do not redistribute the raw data. This guide is for building your own
  combined dataset.

---

## 9. Verify before relying on it

These points were not checked against live responses when this guide was
written. Confirm them on the first run:

- The exact JSON shape of the `gismo` responses beyond the fields named above.
  Save one sample per query type and inspect it.
- The market names and side names inside the odds object. They are the
  bookmaker's own; read them from one real event.
- The third listing sweep (S3) and the ESPN `dates` parameter. Compare the
  event count with a manual check on the bookmaker site.
- The Understat and FotMob team-name spellings. Expect differences; check the
  join rate in `coverage.json`.

Start by saving one full sample of each response type. Build the parser from
those samples, not from memory of this guide.
