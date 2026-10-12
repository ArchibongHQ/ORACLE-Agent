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
  (after `injuries` / `referee-assignments`). Optional opt-in hook in
  `tools/acquire_daily.py` (`ORACLE_ACQUIRE_AIMODE_GAPS=on`, default off).

## How it works
1. Fixtures come from `.tmp/fixtures/sportybet_today.json` (virtual/SRL and youth/women/reserve
   teams skipped; already-started fixtures skipped; biggest market book first).
2. ONE question per fixture covers injuries AND referee. The raw answer is cached in
   `.tmp/aimode/raw_<date>.json`; reruns and the second tool never re-query.
3. Pure parsers turn the answer into structured fields. A name needs an explicit status
   word (out / doubtful / suspended); otherwise the entry is `unknown`, never guessed.
4. Output goes to the files the existing consumers already read:
   - `.tmp/oracle-store/injuries.json` -> `scrape_fixtures._load_injuries_table` -> `liveInjuries`
   - `.tmp/oracle-store/referee_assignments.json` -> `_load_referee_assignments_table` -> `referee`
   Entries carry `source: "google_ai_mode"`, `fetchedAt`, `evidence` (raw excerpt). Entries from
   another source (API-Football, EPL article scrape) are never overwritten. Only parsed
   players / a parsed referee name are written; "unknown" and "none reported" stay in
   `.tmp/aimode/injuries_<date>.json` / `referee_<date>.json`.
5. The sidecar picks the data up at its NEXT scrape (the merge happens at scrape time).

## Controls
| Env / flag | Default | Meaning |
|---|---|---|
| `ORACLE_FETCH_AIMODE_GAPS=off` | on | skip both gap-fill steps |
| `ORACLE_GAPFILL_AIMODE_MAX_QUERIES` | 40 | live Google queries per run (each is a real page load) |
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
  `none_reported`, but the legacy reader still sees `count: 0` for it.
