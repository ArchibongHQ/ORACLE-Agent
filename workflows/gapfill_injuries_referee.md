# Gap-fill: injuries + referee via Google AI Mode

## Objective
Fill `liveInjuries` and `referee` on the SportyBet sidecar without any API key
(CLAUDE.md section 6: a missing key is never a blocker). Keyed/structured sources
run first; Google AI Mode ("udm=50") through Playwright is the keyless fallback.

## Tools
- `tools/fetch_injuries_aimode.py` - injuries, suspensions, doubts per fixture.
- `tools/fetch_referee_aimode.py` - match referee (+ avg yellow cards / penalties if stated).
- Both reuse `tools/scrape_google_ai.py` (`_scrape_url`, launch args, UA). No new browser layer.
- Wired as steps `injuries-aimode` / `referee-aimode` in `tools/gapfill_daily.py`
  (after `injuries` / `referee-assignments`), followed by step `sidecar-remerge`.
- `tools/remerge_sidecar_gaps.py` - re-applies the two store files to the day's existing sidecar.
- Hook in `tools/acquire_daily.py`: runs both fetchers + the re-merge right after the sidecar is
  written. **Default ON** since 2026-10-12 (`ORACLE_ACQUIRE_AIMODE_GAPS=off` disables).
  It blocks the 09:30 acquire, so it is bounded: ONE query budget (max 15) and a 300 s wall-clock
  budget over all three scripts (see Query budget below).

## How it works
1. Fixtures come from `.tmp/fixtures/sportybet_today.json` (virtual/SRL and youth/women/reserve
   teams skipped; already-started fixtures skipped; biggest market book first). The run date is
   `--date`, else today (UTC). If the sidecar's own `date` differs (the 07:00 gap-fill runs before
   the day's ~09:30 scrape, so the file on disk is still yesterday's) the fetchers print
   `skipped: sidecar date X != run date Y` and gap-fill reports `skipped:sidecar date X != card date Y`;
   no queries, nothing written. Pass `--date <sidecar date>` to override.
2. ONE question per fixture covers injuries AND referee. The raw answer is cached in
   `.tmp/aimode/raw_<date>.json`; reruns and the second tool never re-query.
   **Query budget:** cached fixtures are not counted against a fetcher's `--max-queries`, so a second
   LIVE fetcher would get a fresh budget and double the cap. Therefore the orchestrators (gap-fill and
   the acquire hook) run the injuries fetcher live and the referee fetcher always `--offline` on the
   answers it just cached - the cap is per run, not per fetcher. The acquire hook: max 15 queries
   (`ORACLE_ACQUIRE_AIMODE_MAX_QUERIES` cannot raise it), injuries `--deadline-s 200` (stops starting
   queries by itself so the browser closes cleanly), subprocess timeouts 240/30/30 s, 300 s total.
3. Pure parsers turn the answer into structured fields. A name needs an explicit status
   word (out / doubtful / suspended); otherwise the entry is `unknown`, never guessed.
4. Output goes to the files the existing consumers already read:
   - `.tmp/oracle-store/injuries.json` -> `scrape_fixtures._load_injuries_table` -> `liveInjuries`
   - `.tmp/oracle-store/referee_assignments.json` -> `_load_referee_assignments_table` -> `referee`
   Entries carry `source: "google_ai_mode"`, `fetchedAt`, `evidence` (raw excerpt). Entries from
   another source (API-Football, EPL article scrape) are never overwritten. Only parsed
   players / a parsed referee name are written; "unknown" and "none reported" stay in
   `.tmp/aimode/injuries_<date>.json` / `referee_<date>.json`.
   A side of an otherwise-found row whose status is `unknown` (the answer said nothing about it) is
   stored with `count: null` and `injuries: null`, never `0` / `[]`.
5. `scrape_fixtures.py` merges the store files only at scrape time, so `tools/remerge_sidecar_gaps.py`
   re-applies them to the EXISTING `.tmp/fixtures/sportybet_today.json` (gap-fill step
   `sidecar-remerge`, and at the end of the acquire hook). It imports scrape_fixtures' own loaders
   (`_load_injuries_table`/`_injuries_for`, `_load_referee_assignments_table`/`_referee_for`), so
   there is no second copy of the merge logic. Fill-only: a non-empty existing `liveInjuries` or a
   named `referee` is never overwritten, unmatched fixtures stay untouched, a missing/malformed store
   file is a no-op, a second run changes nothing and does not rewrite the file. Write is a uniquely
   named temp file (pid + random, so overlapping runs never collide) + replace; mtime and size are
   re-checked immediately before the replace and, if the sidecar changed on disk during the run (a
   scrape), nothing is written. A side the store marks `unknown` is written as `"away": null` in the
   sidecar `liveInjuries` block (the legacy loader drops the status and turns null counts into 0, so
   remerge re-marks it).
   Failure or skip never fails the job (`failed:`/`skipped:` in the gap-fill summary).
6. **Picks do not use this data yet.** `liveInjuries` / `referee` are carried on the sidecar for
   audit and future wiring; the pick engine does not read them, so filling them changes no slip today.

## Controls
| Env / flag | Default | Meaning |
|---|---|---|
| `ORACLE_FETCH_AIMODE_GAPS=off` | on | skip both gap-fill steps |
| `ORACLE_ACQUIRE_AIMODE_GAPS=off` | on | skip the acquire-time hook (fetchers + re-merge) |
| `ORACLE_ACQUIRE_AIMODE_MAX_QUERIES` | 15 (hard max 15) | live queries in the acquire hook, injuries+referee TOGETHER (referee runs `--offline`) |
| `ORACLE_GAPFILL_AIMODE_MAX_QUERIES` | 40 | live Google queries per gap-fill run, all spent by the injuries step (referee runs `--offline`) |
| `--deadline-s` | 0 (off) | stop starting new live queries after N seconds (hook: 200, gap-fill: 1380) |
| `--date` | today UTC | run date; a sidecar with a different date is skipped |
| `--offline` / `--fixture-file` | - | no browser: parse the cache / canned answers (tests) |
| `--sleep-s` | 6 | pause between queries (+0-2 s jitter) |

## Edge cases
- Captcha / "unusual traffic" page: run stops, exit 3, step shows `failed:rc=3`. Never bypassed;
  retry later or from another network. A cookie-consent overlay does not block the answer.
- 3 empty answers in a row: run stops (Google is not serving us).
- Playwright missing: exit 2 -> `failed`, the job still completes.
- AI Mode text is LLM-generated: treat as low-confidence. Averages have no stated sample size;
  the `evidence` field keeps the original wording for audit.
- A side whose players are not listed shows `home_status`/`away_status` = `unknown` or
  `none_reported`. `none_reported` is stored as `count: 0`; `unknown` as `count: null` (and `null` in the
  sidecar block). `scrape_fixtures._load_injuries_table` (scrape-time path) still coerces null to 0 and
  drops the status - until that reader is changed, an `unknown` side written at SCRAPE time reads as 0;
  the remerge step corrects it on the sidecar afterwards.
- Orphaned Chromium: if the hook's backstop timeout ever kills the fetcher, Playwright's browser child may
  outlive it. `--deadline-s` exists so the normal path exits cleanly first.
