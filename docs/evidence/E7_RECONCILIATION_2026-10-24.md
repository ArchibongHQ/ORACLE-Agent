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

---

# 9. Lead follow-up (2026-10-24) — reproduction re-run, the brief's arithmetic corrected, provenance closed on both sides

**Status of this section: RESOLVED. Residual = `0 / 0` rows — nothing left to pick up.**

This section does not retract §1–§8. It (a) re-derives every number from a **fresh probe**, (b)
corrects one figure in the follow-up brief, and (c) closes the single caveat §5 explicitly left
open. §1–§8's own figures are unchanged because every one of them re-measures exactly.

## 9.1 Correction first: the delta is −114 instances / −**414** outcomes. It is not "114 in both".

The follow-up brief stated the pair "re-measures as 5,394 / 13,082 — a delta of 114 in both". The
second 114 is arithmetically false. Three independent measurements, all run in this session:

| check | arithmetic | result |
|---|---|---|
| direct subtraction | `13,496 − 13,082 = 414` | outcome delta is **414**, not 114 |
| named-field decomposition, same eight rows | instances `18+19+23+16+16+9+7+6 = 114`; outcomes `180+57+69+32+32+18+14+12 = 414` | two *different* sums from the *same* rows |
| exhaustive, all 2⁹−1 = 511 subsets of the nine candidate ids | subsets with `inst==114 or outs==414` → **1 hit** (the eight ids); subsets with `inst==114 AND outs==114` → **0 hits** | "114 in both" is unreachable in this file |

The primary source already had it right: `docs/evidence/COVERAGE_AUDIT_VERIFICATION_2026-10-24.md:61-62`
writes "(delta −114 / −414)", and `HANDOFF.md:59-60` writes "5,508/13,496 quoted vs 5,394/13,082
measured". So the "114 in both" phrasing is a transcription slip that carried the instance delta into
the outcome column — **not** a second, unexplained residual. There is no second 114 to explain.

## 9.2 Independent reproduction (fresh probe, before any of §1–§8's id lists were reused)

Run as one read-only snippet piped to `python -` from the repo root (writes nothing to disk):

```python
import gzip, json, re, collections
d = json.load(gzip.open(".tmp/fixtures/archive/sportybet_2026-10-23.json.gz","rt",encoding="utf-8"))
SOT = re.compile(r"shots?\s*on\s*target|\bsot\b", re.I)
inst, outs, names = collections.Counter(), collections.Counter(), {}
for ev in d["events"]:
    for m in (ev.get("odds") or {}).get("allMarkets") or []:
        mid = str(m.get("id")); inst[mid] += 1
        outs[mid] += len(m.get("outcomes") or []); names[mid] = m.get("name") or ""
A = sorted(i for i in inst if SOT.search(names[i]))
B = ["900393","800231","800233","800234","800261","800285"]
ai, ao = sum(inst[i] for i in A), sum(outs[i] for i in A)
bi, bo = sum(inst[i] for i in B), sum(outs[i] for i in B)
print(len(A), ai, ao); print(len(B), bi, bo); print(ai-bi, ao-bo)
```

```text
date='2026-10-23' scraped_at='2026-10-23T06:27:02Z' events=347
SET A name-regex : 14 ids  5508 inst  13496 outs
SET B plan-listed:  6 ids  5394 inst  13082 outs
A-B             : inst 5508-5394=114 ; outs 13496-13082=414
overlap |A&B|=6  |A-B|=8  |B-A|=0
```

Artifact integrity re-checked this session, both directions:

```text
decompressed bytes 47789548
sha256 065a8795ae6faf8651ba7696e7473864681b3f922472ac513673c284a7fced33
.sha256 sidecar   065a8795ae6faf8651ba7696e7473864681b3f922472ac513673c284a7fced33   <- identical
```

`.tmp/fixtures/sportybet_2026-10-23.json` (uncompressed, mtime 10/24 06:37:49) is the **same bytes**
— 47,789,548 B, same digest — so it is the decompressed archive, **not** a second snapshot of 10-23.

## 9.3 Provenance now closed on **both** sides — §5's caveat is superseded

§5 said: *"What I cannot prove, and will not invent: which exact command emitted each figure … no
probe artifact in `.tmp/` records the re-measurement's id list."* **The id list is on disk, in
prose, in two places.** Both were found this session and both were read, not inferred.

**(1) The re-measurement's scope, verbatim** —
`docs/evidence/COVERAGE_AUDIT_VERIFICATION_2026-10-24.md:61-62`:

> §1b E7 claims SOT "5,508 market instances / 13,496 outcomes". My components measure 900393 plus the
> five player ids = **5,394 instances / 13,082 outcomes** (delta −114 / −414).

and the same document at `:98-104` spells the composition out with the ids:

> **288 match-level outcomes (id 900393, 144 instances) + 12,794 player-level outcomes over the five
> ids the plan itself lists** — 800231 2,362 · 800233 2,216 · 800234 2,644 · 800261 2,858 · 800285 2,714.

That closes it with named fields:

- instances: `144 + (1,050 + 1,050 + 1,050 + 1,050 + 1,050) = 144 + 5,250 = 5,394`
- outcomes: `288 + (2,362 + 2,216 + 2,644 + 2,858 + 2,714) = 288 + 12,794 = 13,082`

Both reproduced exactly from the archive by the §9.2 probe (`five player ids = 5,250 inst / 12,794 outs`).

**(2) The E7 row's own text** — `.tmp/v_plan1.txt:22` (the plan under review, mtime 10/24 03:01:44):

> | E7 | "Shots on Target" present in the scrape (10-23, measured) | **5,508 market instances / 13,496
> outcomes** — match-level id 900393 = 144 inst / 288 out; player-level SOT (800231/33/34/61/85) =
> 10,080 outcomes | `.tmp/fixtures/sportybet_today.json` (`.tmp/audit_family_totals.py`) …

**So the re-measurement is not a mystery probe.** It is a *component check of exactly the ids the E7
row enumerated* — 900393 plus the five player ids. That is precisely SET B, which is why it lands
114 / 414 below the headline. The eight SOT-named ids the E7 row never named are the whole delta.

The E7 row also shows why it cannot close against the quoted total: it **lists 800285** in the id
list but states the player total as **10,080 = `2,362+2,216+2,644+2,858`** — the four-id sum,
omitting 800285's 2,714. Measured: `12,794 − 10,080 = 2,714` = 800285 exactly. So the row's own
components (`144 inst / 288+10,080 out`) sum to `5,394 / 10,368`, which matches neither 5,508 nor
13,496. §3's "the E7 row's own arithmetic gap" is therefore more than an omission of "other
components" — the row mis-added its own player subtotal.

## 9.4 Hypothesis matrix — ten candidates tested, one survives

Every row below is a measurement run this session against the pinned archive, not an argument.

| # | Hypothesis | Measurement | Verdict |
|---|---|---|---|
| **H8** | A market-type **alias merged two ids** before the 2026-10-24 SOT/shots split, so one id's rows were absorbed and lost | `.tmp/audit_out2.txt` (captured 01:34:02, **before** `market_map.py`'s split landed at 10:07:33) prints the alias check: `900393 -> shots_over_9_5`, `900394 -> MarketMap(market_type=None, …, 'no_contract_type:900394')`, `contract has sot_* : NONE`. Pre-split **only 900393** fed `shots_*`; 900394 was refused, not merged. And a merge could only **add** 900394's `148 inst / 296 outs` → `5,656 / 13,792` | **KILLED twice** — no two-id merge ever existed, and its arithmetic has the wrong sign |
| **H9** | An id appears in **both** the numerator and denominator sets (double-counted, then de-duplicated) | The two sets overlap in **6** ids, and `B` has **0** ids outside `A` (`B` ⊂ `A`). A de-duplicated union returns `A` = 5,508 / 13,496; a sum with the overlap kept returns `10,902 / 26,578` | **KILLED** — neither yields 5,394 / 13,082 |
| **H10** | Filter changed: **finished vs scheduled** fixtures | Events carry no `status` field. Bucketing `kickoff_utc < scraped_at (2026-10-23T06:27:02Z)` → exactly **1** event (`sr:match:74873382 Ferrymead Bays v Cashmere Technical`, 06:15Z), and it carries **0** SOT markets / **0** SOT outcomes | **KILLED** — a finished-only filter removes 0 rows, not 114 |
| **H11** | A dedupe rule collapsed **114 duplicate outcome rows** | Within `(eventId, marketId)`: exact duplicate outcome **descs** = **0** extras; duplicate outcome **ids** = **0** extras. De-dup leaves 13,496 unchanged | **KILLED** — zero duplicate outcome rows exist anywhere in SET A |
| **H12** | Sidecar snapshot taken at a **different time of day** | Only **one** snapshot of 10-23 exists: `sportybet_2026-10-23.json.gz` and `sportybet_2026-10-23_20261023T065143Z_065a8795ae6f.json.gz` share gz digest `B9ADCDBC…`; the uncompressed `.json` decompresses to the same bytes. `date=2026-10-23`, `scraped_at=2026-10-23T06:27:02Z`, 347 events | **KILLED** — there is no second 10-23 snapshot to differ from |
| **H13** | Count taken over a **different date key** | All 347 events bucket to `kickoff_utc` date `2026-10-23`: `347 events / 5,508 inst / 13,496 outs`, and no other bucket exists (`missing kickoff_utc = 0`) | **KILLED** — a kickoff-date key reproduces 5,508 / 13,496 exactly |
| **H14** | The re-measurement was taken off a **different day's file** | Scanned every archived snapshot under the 14-id rule: 10-18 `4,254/10,402` · 10-19 `4,382/10,576` · 10-20 `4,174/10,368` · 10-21 `3,567/8,856` · 10-22 `7,074/17,464` (plus its early 16-event twin `932/2,304`) · 10-23 `5,508/13,496` · 10-24 `11,860/29,017` | **KILLED** — no snapshot on disk yields 5,394 / 13,082 under either scope |
| **H15** | A **line-collapse** dedupe (distinct `(eventId, id)`) discarded per-line market instances | Measured `212` instances (loss **5,296**). Distinct `(eventId, id, specifier)` → `5,508` (loss 0); adding `desc` → `5,508` (loss 0) | **KILLED** — the loss is 5,296 or 0, never 114 |
| **H16** | A **different** id (not one of the eight) was dropped | Dropping any single id from SET A gives remainders in `4,458 … 5,502`; none equals 5,508 and none equals 13,496. Exhaustive over all 511 subsets of the nine candidate ids: exactly **one** hits 114 inst or 414 outs — the eight | **KILLED** — the eight-id set is the unique decomposition |
| **H17** | **Id-set scope difference**: original = 14 name-matched ids; re-measurement = the 6 the E7 row enumerates | Reproduces `5,508 / 13,496` and `5,394 / 13,082` from one unmodified file, zero residue; the 8 omitted ids sum to exactly `114 / 414` (`18+19+23+16+16+9+7+6` / `180+57+69+32+32+18+14+12`) | **SURVIVES — sole explanation; now corroborated by the re-measurement's own written scope (§9.3)** |

**Kill rationale, one line each:** H8 has the wrong sign and no merge ever occurred; H9, H13, H15 and
H16 cannot land on the target pair at all; H10, H11 and H12 have nothing to filter or duplicate and
only one 10-23 snapshot exists; H14 is excluded by scanning every snapshot in the repo.

## 9.5 Row sets compared, and what is *still* not provable

**Sets compared** (both from the same unmodified `sportybet_2026-10-23.json.gz`, no filter applied to
either, `scraped_at = 2026-10-23T06:27:02Z`, 347 events, 59,485 market instances, 244,729 outcome
rows, 291 distinct ids):

| set | rule | ids | instances | outcomes |
|---|---|---|---|---|
| **A** — original 5,508 / 13,496 | every id whose `name` matches the SOT name rule (case-insensitive `shots? on target` or `sot`) | **14** | **5,508** | **13,496** |
| **B** — re-measurement 5,394 / 13,082 | the ids the E7 row enumerates: `900393` + `800231/33/34/61/85` | **6** | **5,394** | **13,082** |
| **A\B** — the entire delta | `800287, 830162, 900318, 900546, 900547, 900550, 900654, 900655` | **8** | **114** | **414** |
| **B\A** | — | **0** | 0 | 0 |

`A\B` instance sum `18+19+23+16+16+9+7+6 = 114`; outcome sum
`180+57+69+32+32+18+14+12 = 414`. **Residual after decomposition: `0 / 0` rows.** There is no
leftover row set to hand to the next person.

**What remains unprovable, stated rather than invented:**

- **No artefact on disk emits `5,508 instances`.** The probe the E7 row cites,
  `.tmp/audit_family_totals.py`, counts **outcomes only** — `byid[mid] += len(m.get("outcomes") or [])`
  (line 29) — and reads the **mutable** path (line 18, `.tmp/fixtures/sportybet_today.json`). Its
  captured output `.tmp/audit_out2.txt` (01:34:02, nine seconds after the script's mtime) prints
  per-id *outcome* counts only: `900393 → 288`, `900394 → 296`, `800261 → 2,858`, `800234 → 2,644`,
  `800231 → 2,362`, `800233 → 2,216`. So the `5,508 instances` half of the E7 row did not come from
  the script it cites. **The rule that produces it is pinned** (§9.4 H16: the 14-id name rule, not
  reachable by dropping any single id); **the emitting command is not.**
- **Inference, flagged as inference:** because those captured outcome counts match the 10-23 archive
  exactly, `sportybet_today.json` still held **10-23** content at 01:34. The 03:08 component check
  (`COVERAGE_AUDIT_VERIFICATION`) read the same content. That is consistent with both figures
  describing one scrape — and it is why the mutable-path hazard in §6 did **not** distort either
  figure, though the hazard itself is unchanged and still worth fixing.

## 9.6 Two citation defects in §1–§8 (measured; no count changes)

1. **§2 (line 102) repeats a wrong line citation.** It says `market_map.py:389-391` aliases 900393
   onto `shots_over_*`. Measured: lines 389–391 are inside `_cards` (the card ladder). The SOT/shots
   separation comment block is **`market_map.py:319-332`**; the live mapping branches are
   **`:497-502`**. (The plan's own E8 row in `.tmp/v_plan1.txt:23` carries the same wrong citation,
   so §2 inherited it.)
2. **§2 (line 102) states as current fact something that is now stale.** "`market_map.py:389-391`
   aliases onto `shots_over_*`" was true at the 01:34 capture (`900393 -> shots_over_9_5`,
   `sot_* : NONE`). As of `market_map.py`'s mtime `10/24 10:07:33`, 900393 maps to `sot_*`
   (`:497-499`) and 900394 to `shots_*` (`:500-502`). This does **not** touch any count — the counts
   are per raw market id, not per mapped type — but the sentence reads as live fact and is not.

Neither defect changes 5,508, 13,496, 5,394, 13,082, 114 or 414.

## 9.7 Reproduction — this follow-up

Everything above was produced by read-only probes piped to `python -` on stdin from the repo root
(**no files written anywhere in the repo**; `.tmp/` is git-ignored at `.gitignore:22`):

```text
# 14-id vs 6-id totals, overlap, alias arithmetic, date-key and finished/scheduled tests
python -  -> SET A 14 ids / 5508 inst / 13496 outs ; SET B 6 ids / 5394 / 13082 ; A-B 114 / 414
             |A&B|=6  |A-B|=8  |B-A|=0
             900394 merge would give +148/+296  (= 5,656 / 13,792)
             kickoff buckets: only 2026-10-23 (347 events); 1 pre-kickoff event, 0 SOT rows

# dedupe rules: duplicate outcome descs / ids, and line-collapse variants
python -  -> dup-desc extras 0 ; dup-id extras 0 ; (event,id)=212 ; (event,id,spec)=5508

# snapshot scan: every archived .json.gz under the 14-id rule
python -  -> 10-18 4254/10402 ; 10-19 4382/10576 ; 10-20 4174/10368 ; 10-21 3567/8856
             10-22 7074/17464 (+ early 16-event twin 932/2304) ; 10-23 5508/13496 ; 10-24 11860/29017
             -> no file yields 5394/13082

# uniqueness over all 511 subsets of the nine candidate ids
python -  -> 1 hit (rank 8, inst 114, outs 414) ; 0 hits for inst==114 AND outs==114

# artifact integrity
python -  -> decompressed 47,789,548 B
             sha256 065a8795ae6faf8651ba7696e7473864681b3f922472ac513673c284a7fced33
Get-Content .tmp\fixtures\archive\sportybet_2026-10-23.sha256  -> same digest
Get-FileHash .tmp\fixtures\archive\sportybet_2026-10-2*.gz     -> 10-23 pair identical (B9ADCDBC…)
```

**Files written by this follow-up:** `docs/evidence/E7_RECONCILIATION_2026-10-24.md` only (this
section, appended; §1–§8 left intact). No probe script, no engine source, no `SOURCE_MANIFEST.md`, no
test, and no `.tmp` artefact was created or modified, and **no commit was made**.

## 9.8 Bottom line for the plan's E7 row

- **Delta: `−114 instances` / `−414 outcomes`.** Not "114 in both" — that figure is arithmetically
  impossible in this file (§9.1).
- **Cause: measurement scope, now proven from both sides' own words.** `5,508 / 13,496` is the
  14-id name rule; `5,394 / 13,082` is a component check of the six ids the E7 row itself lists
  (`900393` + `800231/33/34/61/85`). The eight ids the row never named are the entire delta.
- **Nothing drifted, nothing was filtered, nothing was deduped, and only one 10-23 snapshot exists.**
  One scrape, one digest, both numbers.
- **Action on the E7 row:** keep `5,508 / 13,496`, state the 14-id scope explicitly, and **fix the
  row's own player subtotal** — it lists 800285 but sums only four ids (`10,080`); the five-id sum is
  `12,794`. The row's `13,496` headline and its `10,080` component cannot both be right. **And quote
  the delta as −114 / −414.**

