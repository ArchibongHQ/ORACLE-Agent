# WS7 data-effect table (availability only) — 2026-10-17

Command: `py -3 -X utf8 tools/data_effect_table.py --sidecar <live 2026-10-16 sidecar, read-only> --out-dir <scratch> --n 60`
(then `--reuse-after` to re-run the engine comparison without re-fetching).

**What it compares.** The 2026-10-16 sidecar exactly as the old scraper wrote it (BEFORE) versus the same sidecar where
60 sampled fixtures (every k-th, sorted by league) had `stats` / `statscoverage` re-fetched with the current
`_fetch_fixture_detail` (AFTER). Odds, xG and availability are untouched. Engine: normative profile, analyst off, clock
2026-10-16T11:10:19Z (scrape time + 5 min), method 2026-10-17.1.

| Measure (60 sampled fixtures) | BEFORE | AFTER |
|---|---|---|
| Families applicable per fixture (mean) | 3.00 | 5.02 |
| Season / Recent5 / H2H / Table applicable | 45 / 52 / 29 / 45 | 49 / 54 / 39 / 49 |
| **SeasonVenue** applicable (new) | – | 46 |
| **ShotsProxy** applicable (new) | – | 34 |
| Context applicable (fixtures) | 8 | 28 |
| Context signals agreeing (1 / 2 / 3) | 8 / 0 / 0 | 20 / 7 / 1 |
| xG(real) applicable | 1 | 2 |
| INSUFFICIENT_DATA among the 60 | 0 | 0 |
| Fixtures with a pick | 19 | 26 |

**Reading it.** The new scraper roughly adds two voting families per fixture (SeasonVenue on 46/60, ShotsProxy on 34/60) and
makes the votes-only Context family applicable on 28/60 instead of 8/60. INSUFFICIENT_DATA is 0 in both arms inside this
sample, so the sample says nothing about that rejection class (it was 2 of 277 on the whole slate).

**Honest limit — do not read the pick change as evidence.** This sidecar was scraped 2026-10-16 12:05 UTC and every one of its
games had finished when this ran (2026-10-17 00:30 UTC). Gismo's "last matches" documents therefore already contain each
fixture's own result, so Recent form and H2H in the AFTER arm see the future. Availability counts (what data exists) are valid;
pick counts (19 → 26) are contaminated and prove nothing about selection quality. A clean read needs a sidecar whose fixtures
have not kicked off: run the same command on the first archived sidecar after deploy (`.tmp/fixtures/archive/`).

**Not measured.** Per-signal Context names (the family stores only the agreeing count), slip membership, stakes, and any
calibration effect. The new families' weights stay at their starting values until the learning loop has ≥ 300 graded rows per family.
