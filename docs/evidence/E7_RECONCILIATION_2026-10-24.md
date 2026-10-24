# E7 RECONCILIATION — "Shots on Target" on slate 2026-10-23

**Status:** **RESOLVED.** The −114 / −414 delta is a **market-id scope difference inside one
unchanged file**, not data drift, not a re-scrape, not an odds/suspension/specifier filter.
**Measured:** 2026-10-24. Every number below was produced by a command in §8.
**Scope of writes:** two new probes under `.tmp/` and this file. No engine source, no
`SOURCE_MANIFEST.md`, no git state change.

---

## 1. The two figures, reproduced from one artifact

Both totals come from **the same, single, unmodified scrape**, with **no filter of any kind
applied to either**. They differ only in the set of market ids the counting loop touches.

| | id set | ids | market instances | outcome rows |
|---|---|---|---|---|
| **Original (E7 as written)** | every id whose `name` matches `/shots?\s*on\s*target|\bsot\b/i` | 14 | **5,508** | **13,496** |
| **"Re-measurement" of 10-24** | only the 6 ids the E7 row itself enumerates | 6 | **5,394** | **13,082** |
| **Delta** | 8 ids dropped | −8 | **−114** | **−414** |

Both reproduce **exactly, with zero residue** (`MATCH: original=True remeasure=True`,
`.tmp/e7_reconcile_out.txt`). No rounding, no "approximately".

### The artifact

`.tmp/fixtures/archive/sportybet_2026-10-23.json.gz`

| field | value | read from |
|---|---|---|
| `date` | `2026-10-23` | top-level JSON field |
| `scraped_at` | `2026-10-23T06:27:02Z` | top-level JSON field |
| `events` | 347 | `len(doc["events"])` |
| `coverage.eventsForDate` | 347 (`apiTotalNum` 355, `coveragePct` 97.7, `pages` 11) | `coverage` |
| `coverage.enriched` | 347 / `enrichedPct` 100.0 | `coverage` |
| total market instances | 59,485 | sum over `events[].odds.allMarkets[]` |
| total outcome rows | 244,729 | sum of `len(market.outcomes)` |
| distinct market ids | 291 | — |
| `sha256` (decompressed) | `065a8795ae6faf8651ba7696e7473864681b3f922472ac513673c284a7fced33` | computed, **equals** `archive/sportybet_2026-10-23.sha256` verbatim |
| decompressed size | 47,789,548 bytes | — |

Two provenance checks tie this artifact to the plan's cited path:
1. Its `sha256` matches its own `.sha256` sidecar **and** the duplicate
   `sportybet_2026-10-23_20261023T065143Z_065a8795ae6f.sha256` — same digest, so the
   timestamped `.gz` and the convenience `.gz` are the same bytes.
2. Its decompressed size (47,789,548) is **exactly** the byte length that
   `.tmp/fixtures/sportybet_today.json` reported at the start of this session
   (`10/23/2026 7:30:51 AM`, 47,789,548 bytes). The archive **is** the 10-23 live sidecar,
   frozen.

The plan's E7 row cites `.tmp/fixtures/sportybet_today.json`. That path no longer holds
10-23 data — see §6, which is an evidence-hygiene finding and **not** the explanation.


---

## 2. Id-by-id table — every id whose name mentions "shot"

All rows are unfiltered counts from the 10-23 archive. `SOT?` = matched by the
`/shots?\s*on\s*target|\bsot\b/i` name rule; those rows are the 14 ids that make up the
**5,508 / 13,496** freeze. The 6 rows marked ★ are the ids the E7 row enumerates, i.e. the
**5,394 / 13,082** freeze.

| id | group | name | instances | outcomes | out/inst | events | SOT? | in 5,508? | in 5,394? |
|---|---|---|---|---|---|---|---|---|---|
| 776 | Players | Player shots | 311 | 1,437 | 4.6 | 18 | – | no | no |
| 777 | Players | Player shots on goal | 309 | 1,545 | 5.0 | 18 | – | no | no |
| 800054 | Match | Match Shots Outside Box | 18 | 97 | 5.4 | 18 | – | no | no |
| 800231 ★ | Players | Player SOT outside box | 1,050 | 2,362 | 2.0 | 18 | Y | **yes** | **yes** |
| 800233 ★ | Players | Player left foot shots on target | 1,050 | 2,216 | 2.0 | 18 | Y | **yes** | **yes** |
| 800234 ★ | Players | Player right foot SOT | 1,050 | 2,644 | 2.0 | 18 | Y | **yes** | **yes** |
| 800261 ★ | Players | Player 2nd half shots on target | 1,050 | 2,858 | 2.0 | 18 | Y | **yes** | **yes** |
| 800285 ★ | Players | Player 1st half shots on target | 1,050 | 2,714 | 2.0 | 18 | Y | **yes** | **yes** |
| 800287 | Teams | Team 2nd half shots on target | 18 | 180 | 10.0 | 18 | Y | **yes** | no |
| 830162 | Players | H2H Player Shots on Target | 19 | 57 | 3.0 | 19 | Y | **yes** | no |
| 830230 | Players | H2H Player total shots | 19 | 57 | 3.0 | 19 | – | no | no |
| 900318 | Match | Shots on Target 1X2 | 23 | 69 | 3.0 | 23 | Y | **yes** | no |
| 900320 | Match | Shots 1X2 | 19 | 57 | 3.0 | 19 | – | no | no |
| 900393 ★ | Match | Shots on Target Over/Under | 144 | 288 | 2.0 | 23 | Y | **yes** | **yes** |
| 900394 | Match | Shots Over/Under *(true Shots, not SOT)* | 148 | 296 | 2.0 | 22 | – | **no** | no |
| 900546 | Teams | Home Team Shots on Target O/U | 16 | 32 | 2.0 | 10 | Y | **yes** | no |
| 900547 | Teams | Away Team Shots on Target O/U | 16 | 32 | 2.0 | 10 | Y | **yes** | no |
| 900550 | Match | 1st Half Shots On Target Total | 9 | 18 | 2.0 | 7 | Y | **yes** | no |
| 900552 | Teams | Home Team Shots Over/Under | 84 | 168 | 2.0 | 21 | – | no | no |
| 900553 | Teams | Away Team Shots Over/Under | 87 | 174 | 2.0 | 21 | – | no | no |
| 900556 | Match | 1st Half Shots Over/Under | 12 | 24 | 2.0 | 6 | – | no | no |
| 900654 | Teams | 1st H Home Shots on Target O/U | 7 | 14 | 2.0 | 6 | Y | **yes** | no |
| 900655 | Teams | 1st H Away Shots on Target O/U | 6 | 12 | 2.0 | 6 | Y | **yes** | no |
| 900678 | Teams | 1st Half Away Team Shots O/U | 6 | 12 | 2.0 | 6 | – | no | no |
| 900679 | Teams | 1st Half Home Team Shots O/U | 9 | 18 | 2.0 | 9 | – | no | no |

**Column sums.**

- 14 SOT-named ids: `1,050 × 5 = 5,250` player instances plus
  `18+19+23+144+16+16+9+7+6 = 258` non-player → **5,508 instances**.
  Outcomes: `2,362+2,216+2,644+2,858+2,714 = 12,794` player plus
  `180+57+69+288+32+32+18+14+12 = 702` → **13,496 outcomes**.
- 6 plan-enumerated ids: `144 + 5,250` = **5,394 instances**; `288 + 12,794` =
  **13,082 outcomes**.

**True Shots (900394) is in neither figure.** Both freezes are SOT-only, so neither is
contaminated by the id that `market_map.py:389-391` aliases onto `shots_over_*`. The delta
is therefore not a "Shots vs SOT" confusion either.

---

## 3. Delta decomposition — the 8 ids in the original but not in the re-measurement

| id | group | name | instances | outcomes |
|---|---|---|---|---|
| 800287 | Teams | Team 2nd half shots on target | 18 | 180 |
| 830162 | Players | H2H Player Shots on Target | 19 | 57 |
| 900318 | Match | Shots on Target 1X2 | 23 | 69 |
| 900546 | Teams | Home Team Shots on Target O/U | 16 | 32 |
| 900547 | Teams | Away Team Shots on Target O/U | 16 | 32 |
| 900550 | Match | 1st Half Shots On Target Total | 9 | 18 |
| 900654 | Teams | 1st H Home Shots on Target O/U | 7 | 14 |
| 900655 | Teams | 1st H Away Shots on Target O/U | 6 | 12 |
| **SUM** | | | **114** | **414** |

**This decomposition is unique, not merely plausible.** The nine candidate extra ids in the
archive (`800287, 830162, 900318, 900546, 900547, 900550, 900654, 900655, 900394`) were
searched exhaustively over all 2⁹−1 = 511 subsets for a combination summing to 114 instances
**or** 414 outcomes. Exactly one subset qualifies — the eight listed above (§8, command 2).
So the delta cannot be explained by any other choice of ids in this file.

**And it closes the E7 row's own arithmetic gap.** The row said `144 + 12,794 does not add to
13,496`, so "other components" must exist. They do, and they are exactly these eight:

- instances: `5,508 − 5,394 = 114` = the eight ids' instance sum.
- outcomes: `13,496 − 13,082 = 414` = the eight ids' outcome sum.
- residue after the decomposition: **0 / 0**.

Distribution of the 414 outcomes: one id contributes 10 rows per fixture (800287 — a
both-team 2+/3+/4+/5+/6+ team ladder, e.g. `Ipswich 2+ … Nottingham Forest 6+`), two
contribute 3 (830162, 900318), five contribute 2.


---

## 4. Hypothesis tests — five killed, one survives

All tests run against the 14-id set (the original freeze) unless stated. Full output:
`.tmp/e7_reconcile_out.txt`.

| # | Hypothesis | Measurement | Verdict |
|---|---|---|---|
| **H1** | Outcome filter `odds > 0` | outcomes with `odds <= 0` on the 14 SOT ids = **5**; unparsable odds = **0**. Dropping them yields 5,508 / **13,491** | **KILLED** — moves outcomes by 5, not 414, and instances by 0 |
| **H2** | Specifier de-duplication | exact `(eventId, id, specifier, title)` duplicate rows on the 14 ids = **0**. De-dup yields 5,508 instances | **KILLED** — zero duplicates exist; delta needs 114 |
| **H3** | Suspended markets dropped | `market.status` **key is absent** from every market in the file (`statuses` = `{'None': n}` for all 25 shot ids). Suspended instances = **0 / 0** | **KILLED** (test is vacuous — nothing to filter on) |
| **H4** | Live-only / `isActive` outcome filter | `isActive` **key is absent** from **13,496 of 13,496** SOT outcomes | **KILLED** — an `isActive` truthiness filter returns 0 rows, not 13,082 |
| **H5** | A second scrape of the same day overwrote the first | see §4.1 | **KILLED** as the numeric source; survives only as an evidence-hygiene defect (§6) |
| **H6** | One id (800285) missing from one run | 800285 **is present** in the 10-23 archive: **1,050 inst / 2,714 outs**. Player outcomes `12,794 − 2,714 = 10,080` | **KILLED for this delta** — it explains the *retracted* 10,080 four-id sum, not −114/−414 |
| **H7** | **Id-set scope difference** | original = 14 name-matched ids; re-measurement = the 6 ids the E7 row itself lists | **SURVIVES — sole explanation; reproduces both figures exactly** |

### 4.1 H5 in detail — why "a second scrape" is tempting and still wrong

The cited path is a **live, overwritten file**, so this hypothesis had to be tested — and the
file's behaviour during this session shows why:

| observation | `date` | `scraped_at` | `events` | SOT totals (14-id rule) |
|---|---|---|---|---|
| `sportybet_today.json` at session start (dir listing: 47,789,548 B, mtime `10/23 07:30:51`) | — | — | — | byte size equals the archive's decompressed size |
| same path, first probe read | `2026-10-24` | `2026-10-24T05:06:59Z` | 50 | 30 inst / 61 outs |
| same path, second read | `2026-10-24` | `2026-10-24T05:08:39Z` | 100 | 54 inst / 111 outs |
| same path, third read (8,527,167 B, mtime `10/24 06:08:40`) | `2026-10-24` | `2026-10-24T05:10:48Z` | 150 | 16,394 inst / 65,945 outs overall |
| `sportybet_today.json.18336.836f1bab.remerge.tmp` | `2026-10-20` | `2026-10-20T08:49:23Z` | 174 | 4,174 inst / 10,368 outs |
| same live path, final re-run of the probe | `2026-10-24` | (still writing) | (grew again) | 1,385 inst / 3,307 outs |

The live path was rewritten **at least three times while this reconciliation ran** (50 → 100 →
150 → … events) by a paginated re-scrape of a *different* day, so the last row is a moving
target rather than a stable snapshot. The repo already documents this:
`tools/oracle_engine/golden.py:3` — *"The live sidecar (`.tmp/fixtures/sportybet_today.json`)
is overwritten every morning, so there was no way to prove a Python-engine change improved
anything."*

H5 is real as a **hazard** but false as an **explanation**: no alternative snapshot's SOT
census equals 5,394/13,082 (nearest: 4,174/10,368 on 10-20; 54/111 on the 10-24 partial). The
re-measurement's numbers are reachable only from the **10-23 archive**, under the narrow
6-id scope.

---

## 5. Verdict and the named cause

**Resolved. Cause: the two figures measure different id sets in the same file.**

- The **original 5,508 / 13,496** is the honest "SOT present in the scrape" number: every
  market id whose name contains *shots on target* / *SOT* — 14 such ids, 347 events, no
  filter. It is correct and should not be retracted.
- The **re-measurement 5,394 / 13,082** is a **subset**: the sum of the components the E7 row
  had already enumerated (`144 inst / 288 outs` on 900393 plus the five player ids at
  `5,250 inst / 12,794 outs`). Internally consistent, and presumably produced by a probe that
  seeded its id list from the row's own text. It under-counts by exactly the eight ids the row
  never named.

Nothing in the data drifted. Nothing was filtered. One scrape, 347 events, both numbers,
`scraped_at = 2026-10-23T06:27:02Z`, checksum-verified — the delta is **scope**, and the eight
missing ids are the entire delta.

**What I cannot prove, and will not invent:** which exact command emitted each figure. The
probe the E7 row cites, `.tmp/audit_family_totals.py`, counts **outcomes only**
(`byid[mid] += len(m.outcomes)`, line 29) and never counts market instances — so the
`5,508 instances` half of the row did not come from the script it cites, and no probe artifact
in `.tmp/` records the re-measurement's id list. What *is* proven is the stronger property:
each figure is **exactly** reproduced by one specific id set, and only one subset of this
file's ids can produce the re-measurement's exact pair (§3).

---

## 6. Evidence-hygiene finding (separate defect, worth fixing)

The E7 row pins its number to `.tmp/fixtures/sportybet_today.json` — a **mutable** path a
morning cron overwrites. Measured today that path holds a `2026-10-24` scrape still being
written during this session (§4.1). A reader following the plan's citation can no longer
reproduce either figure. The reproducible, digest-pinned artifact is
`.tmp/fixtures/archive/sportybet_2026-10-23.json.gz`
(`sha256 065a8795…fced33`, `date 2026-10-23`, `scraped_at 2026-10-23T06:27:02Z`).

---

## 7. Consequence for the plan's E7 row

Replace the "flagged, not yet reconciled" clause with: **`5,508 inst / 13,496 out` is correct
over the 14 name-matched SOT ids; the 10-24 "re-measurement" of `5,394 / 13,082` is that set
minus 8 ids (800287, 830162, 900318, 900546, 900547, 900550, 900654, 900655) and is a
measurement-scope regression, not a data change — cite the sha256-pinned archive, not
`sportybet_today.json`, and state the id set explicitly.**

---

## 8. Reproduction

Commands actually run (PowerShell, repo root). Outputs saved next to the probes.

```text
# 1. Both totals + delta decomposition + all hypothesis tests
python .tmp\e7_reconcile.py            -> .tmp\e7_reconcile_out.txt

# 2. Uniqueness of the delta decomposition (exhaustive over 2^9-1 = 511 subsets)
python -c "import itertools
comp={'800287':(18,180),'830162':(19,57),'900318':(23,69),'900546':(16,32),
'900547':(16,32),'900550':(9,18),'900654':(7,14),'900655':(6,12),'900394':(148,296)}
for r in range(1,10):
    for k in itertools.combinations(comp,r):
        i=sum(comp[x][0] for x in k); o=sum(comp[x][1] for x in k)
        if i==114 or o==414: print(r,i,o,k)"
# -> 8 114 414 ('800287','830162','900318','900546','900547','900550','900654','900655')

# 3. Sidecar inventory / provenance, both candidate files
python .tmp\e7_probe_inventory.py      -> .tmp\e7_probe_inventory_out.txt, _out2.txt

# 4. Artifact integrity: decompressed sha256 vs the shipped .sha256 sidecar
python -c "import gzip,hashlib
print(hashlib.sha256(gzip.open(
  r'.tmp/fixtures/archive/sportybet_2026-10-23.json.gz','rb').read()).hexdigest())"
# -> 065a8795ae6faf8651ba7696e7473864681b3f922472ac513673c284a7fced33
Get-Content .tmp\fixtures\archive\sportybet_2026-10-23.sha256
# -> 065a8795ae6faf8651ba7696e7473864681b3f922472ac513673c284a7fced33
```

**Files written by this reconciliation**

- `.tmp/e7_probe_inventory.py` — per-id instance + outcome inventory and provenance for any sidecar
- `.tmp/e7_reconcile.py` — both freezes, delta decomposition, H1–H6 tests
- `.tmp/e7_probe_inventory_out.txt`, `.tmp/e7_probe_inventory_out2.txt`,
  `.tmp/e7_reconcile_out.txt` — captured outputs
- `docs/evidence/E7_RECONCILIATION_2026-10-24.md` — this report

No engine source, no `SOURCE_MANIFEST.md`, and no pre-existing probe script was modified; no
git state was changed.

