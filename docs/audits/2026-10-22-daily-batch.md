# 2026-10-22 daily batch audit

Scope: the board delivered for 2026-10-22 (built 2026-10-21T23:47Z from a
00:05 WAT chain), plus the CP-1 work packages that landed the same day.
Every number below is read out of the artifacts in
`.tmp/frozen_2026-10-22/` — none is estimated.

## 0. What the run produced

| step | result |
|---|---|
| events scraped | **16** |
| fixtures analysed | 12 |
| candidates scored | **1,332** |
| picks | 5 (all STRONG; 0 SUPPORTED) |
| no-bet fixtures | 11 (7 `NO_MARKET_PASSES`, 2 `BETTING_CLOSED`, 2 no candidates) |
| audit gate | checked 5, passed 5, failed 0 |
| stakes | 5 x 1,000 naira = 5,000 naira, expected gain 708.26 |
| verifier | 3 PASS, 2 `SAFETY_ONLY`, `dropped_candidates: 0` |
| STE | 0 errors, 0 warnings, 2,155 nodes |

## 1. The five picks

| fixture | league | KO (UTC) | market | odds | edge |
|---|---|---|---|---|---|
| Palmeiras v Fluminense | Libertadores | 00:30 | Shots on Target Over 9.5 | 2.09 | +14.4pp |
| Santa Fe v Jaguares | Liga DIMAYOR | 01:20 | Corners Under 9.5 | 1.78 | +10.3pp |
| Atlas v America | Liga MX | 01:00 | Away Team Corners Over 5.5 | 2.15 | +9.6pp |
| Puebla v Monterrey | Liga MX | 01:00 | Corners Over 10.5 | 2.15 | +8.5pp |
| Toluca v Tijuana | Liga MX | 01:00 | Corners Over 10.5 | 2.15 | +14.4pp |

Three of the five are Liga MX corners bets that kick off in the same
minute. One is a Colombian corners bet. One is a Brazilian shots-on-target
bet. **No goals market was picked at all.**

## 2. Findings

Each finding states what happened, the evidence, why it matters, and what
the owner could decide. Nothing here is changed without that decision;
the CP-1 items are already merged and named in section 3.

### A1 - The board was built from 16 events, not the usual ~160

The scraper returned 16 fixtures. The previous two days returned 161 and
174 (`method_2026-10-21.json`, `method_2026-10-20.json`). The chain ran at
00:05 WAT, roughly six hours after the SportyBet board for a European
matchday is published, and of the 16 events it did find, one had already
passed kickoff (`BETTING_CLOSED`, "kickoff within 25 min of NOW or
started": Belgrano v Universitario, KO 00:00Z).

Why it matters: selection quality is bounded by what was scraped. A
12-fixture universe cannot produce a diversified board, and a chain that
starts after midnight can only see the tail of the previous day's card.

Decision taken (owner D1, 2026-10-22): the main chain moves to 06:00 WAT
plus a 21:30 early card. WP-8a implements it, and the re-acquisition
measured in section 5b is the evidence it works: the same day, the same
scraper, **113 events of 132** at 09:38Z against 16 at 00:05. The clock
was the defect; the scraper was never broken.


### A2 - The count models claim edges that cannot be real, and they are the families that win the ranking

Of 1,332 scored candidates, **98 (7.4%) claim an edge of 30pp or more and
43 (3.2%) claim 50pp or more**, with a maximum of **+84pp** (Shots on
Target). Every extreme claim sits in a negative-binomial count family:
shots 49, shots-on-target 19, corners 17, cards 6, booking points 2.

A 40-80 point edge over a de-vigged price is not a found edge; it is a
model that has left its data behind. The overdispersion parameter that
controls the tail of those distributions (`specials.phi_default`: cards
1.3, fouls 1.15, offsides 1.25, shots 1.1, sot 1.1) is a hand-set constant
per stat, not fitted to results.

Why it matters: the single-pick ranking is by edge (`rank_R`), so the
families that can produce the largest numbers are the families that fill
the board. That is what happened today - five of five picks are count
markets.

### A3 - Goal markets were scored, priced, and never chosen

131 goal-family candidates (Over/Under, team totals, BTTS, first half)
cleared the 3pp edge floor. None was picked.

The sharpest case is the fixture the *other* engine also liked:

| engine | market | model % | fair % | edge |
|---|---|---|---|---|
| directive (this board) | Over 1.5 goals @1.44 | 69.5% raw, 67.3% after recalibration (b=0.893) | 66.9% | **+0.8pp** |
| independent (`oracle_indep_top39`) | Over 1.5 goals @1.44 | 86.8% (77.1% shrunk) | 67.3% | **+19.5pp** (+9.8 shrunk) |

Same fixture (Palmeiras v Fluminense), same price, same market. The
directive engine reads total goal expectancy near 2.2 goals; the
independent ensemble reads 3.43 (home 2.13, away 1.30) from an xG + venue
+ H2H blend, and finds 11 of 13 supporting signals. The recalibration
slope then takes another 11 points off the directive probability.

Why it matters: this is not a price disagreement, it is a disagreement
about how many goals the match will contain. When the goal model is low
across the board, every goal pick dies at the 3pp floor and the board
falls through to count markets by default.

### A4 - Three legs, one league, one kickoff minute

Atlas v America, Puebla v Monterrey and Toluca v Tijuana are all Liga MX,
all corners, all KO 01:00Z. The stake plan's same-league guard
(`same_league_full_max: 3`) only limits *stake size*; it does not stop the
board from being one weather system, one referee cohort and one league
tempo away from a 3-leg loss.

Why it matters: five legs at 1,000 naira look diversified and are not.
Correlation is the one risk a per-leg edge cannot see.

### A5 - Two of five picks cannot be checked by the verifier

`verify_2026-10-22.json` records `unmodelled_picks: 2`, both
`SAFETY_ONLY`:

- `Shots on Target Over/Under Over 9.5` - `LABEL_UNKNOWN`,
  `METHOD_UNMODELLED`
- `Corners - Over/Under Under 9.5` - `LABEL_UNKNOWN`, `METHOD_UNMODELLED`

The other three pass. So 40% of the shipped stake has no second opinion.

Why it matters: the verifier is the only independent check on a pick. A
pick it cannot model is not "safe", it is unchecked - and today the two
unchecked picks come from exactly the families A2 shows are capable of
printing implausible edges.

### A6 - The funnel cannot be replayed

Candidates carry `edge`, `ev`, `opposing_groups`, `sop_reasons` - but no
rejection code. Only one `closest` candidate per fixture is annotated, and
for today's no-bet records even that is absent: `census.closest_headline`
reports `{NONE: 2, FLAGS: 3, AWAY_FORM: 1, P: 1}` - seven fixture-level
reasons standing in for 1,327 unpicked candidates.

Why it matters: "why was this not picked?" is the question the owner asks
most often, and today it can only be answered for one candidate per
fixture.

### A7 - The acquisition step is invisible while it runs

`tools/acquire_daily.py` prints progress on every fetch
(`[acquire_daily] ...`, flushed), but `acquireDaily()` writes that stdout
only in its completion handler (`runPythonScript(...).then(({stdout}) =>
process.stdout.write(stdout))`). While the scrape runs, the log shows
nothing at all - no stage, no event count, no percentage. The only bound
is the 40-minute kill timer (`ACQUIRE_PY_TIMEOUT_MS`), whose comment
records a normal run as about 9 minutes.

Observed today: a one-shot `--run-acquire-now` printed its config banner
and then nothing for 15 minutes, its child at 0% CPU with no open sockets.
That is either a hung request or a slow one, and the log cannot tell the
two apart - which is the defect. The scrape was killed and re-run inside
the chain.

Why it matters: the 16-event run produced no error, no warning and no log
line. The failure mode is silence, and silence looks like success.

### A8 - Checked and cleared: `gmu` is not a bug

`gmu` is one value per day (1.497 today) across all fixtures, which looks
like a missing per-fixture lambda. It is not: `source_families.league_mu`
returns a global mean `gmu` *and* a per-league `mus` map, and
`directive_select` reads `mus.get(key, gmu)`. `mu_league` does vary per
fixture (1.105 Libertadores, 1.475 Liga MX, 1.425 DIMAYOR). Recorded here
so the next reader does not have to re-derive it.

### A9 - `main` was red before CP-1

`tools/oracle_engine/test_directive_select.py` asserted that `dnb_h` is a
"retired / banned market". The 2026-10-21 owner activation put `dnb_h`
inside `allowed_markets.ids`. The test had been red since that day while
every suite that was actually run stayed green - the file was simply not
in the gate. Fixed in CP-1 (commit `54cd4b39`) by replacing the example
with Correct Score and asserting the contract directly.

Why it matters: a red test nobody runs is not a gate.

### A10 - One fixture carries a placeholder event id

`sr:match:111111114530623` (Porongos de Trinidad v Deportivo Italiano,
Copa Uruguay) is not a SportyBet id shape - the others are 8-digit
(`sr:match:74781110`). It came through with `xg_present: false` and zero
candidates. Any bookkeeping keyed on this id (settlement, CLV, the
learning ledger) will never match a result.

Why it matters: a fixture that cannot be resolved becomes a permanently
unsettled record, and the learning loop silently loses it.

Checked and cleared while auditing this record: `cup_exclusion:
CUP_FIXTURE` does *not* block single picks. Palmeiras v Fluminense is a
cup fixture, carries the same label, and was picked. The label only gates
slip membership (`GOALS` slip) and the asymmetry screen.

### A11 - The enrichment that feeds the analyst was mostly missing

`.tmp/stats/2026-10-22_gapfill_summary.json`:

| enrichment | status | rows |
|---|---|---|
| injuries | ok | 6 |
| injuries-aimode | **failed:rc=3** - "Google served a captcha / unusual-traffic page; not bypassed" | 6 added, 12 total |
| referee-aimode | ok | 6 |
| referee-assignments | **skipped: no rows written** | **0** |
| squad-availability | ok | 0 added |

The engine's own reach counters agree: `analyst:availability` reached **2 of
16** fixtures, `analyst:referee` **2 of 16**.

Why it matters: two of the model's inputs are effectively absent. Referee
data feeds the card model (`specials.cards_referee_weight` blends the
referee rate once he has `cards_referee_min_matches` matches) - with zero
assignments there is no blend, so cards fall back to the default
overdispersion, and today 6 card candidates claimed >=30pp edges. Team
news reached the analyst on two fixtures out of sixteen.

Note the captcha refusal is correct behaviour (the fetcher does not bypass
a captcha). The defect is that a blocked enrichment is not surfaced
anywhere the owner sees - the chain printed one `PARTIAL` line and
carried on.

That reading is confirmed by the 09:5x re-run in section 5b: the same
`fetch_injuries_aimode.py` and `fetch_referee_aimode.py` printed `ok`.
The gap was transient, not structural - which makes it worse, not better,
because a transient failure that prints one `PARTIAL` line and exits 0 is
indistinguishable from a clean run.



## 3. What CP-1 changed today

| WP | change | evidence |
|---|---|---|
| 1a | every allowed market renders; two picks no longer hidden | board 3 -> 5 picks; `hidden_not_allowed` gone from the method file |
| 1b | the audit gate sees every pick; count markets resolve to a contract type | `audit.checked 3 -> 5`, `passed 5`, `failed []` |
| 2 | the verifier reports failures instead of deleting legs | `engine_universe.dropped_candidates: 0` |
| 3 | the board tells the truth about what the analyst did; money in naira | `slip_notes_seven` counts verdicts; `did not lower it` gone; `Stake (naira)` replaces `Stake (units)` |
| 5 | flat 1,000 naira per single, count guardrails | `stakes_wp5.json`: 5 x 1,000 = 5,000, expected gain 708.26 |
| 8a | one 06:00 chain plus a 21:30 early card | `apps/worker/test/dailySchedule.test.ts` |

Gates run for CP-1: pytest `tools/` selection **355 passed, 1 skipped**;
vitest **engine 2072 / runtime 1593 / worker 282 / notify 127 / booking
201 / bot 49 / web 25 / cli 14**, all passing; worker `tsc --noEmit`
clean.

### 3b - WP-2's fix, measured against the codes that shipped

The delivered artifact held two codes, and both were short:

| slip | the method's own legs | the delivered code |
|---|---|---|
| `TOP39` | 5 legs, product **36.972743** | 4 legs @ **20.771204** |
| `CORNERS_OVER` | 3 legs, product **2.174976** | 1 leg @ **1.18** |

The arithmetic names the missing legs exactly. `36.972743 / 20.771204 =
1.78` - the leg that vanished from `TOP39` is Santa Fe Corners Under 9.5
@1.78. In `CORNERS_OVER` two of the three legs vanished, leaving only the
first, `Away Team Total Corners Over 1.5 @1.18`.

So the pre-fix verifier did not merely "flag" those legs, it removed them
from the coupon after the board had ranked them. WP-2 inverts that: the
verifier raises a finding and the leg stays, which is why
`engine_universe.dropped_candidates` now reads 0 while the two
`SAFETY_ONLY` picks in A5 are still on the card, labelled.

`packages/runtime/test/directiveBookingCodes.test.ts` pins the new
behaviour (`legCount === slipIds(...).length`), 23 tests passing. The live
coupons were **not** re-booked: minting a second set of codes on the
operator's site for a card already delivered is an action for the owner to
choose, not one this audit takes on its own.


## 4. Recommendations for owner decision

Each one is written as a decision, not a wish. "Effect" is what the change
would have done to today's slate, computed from today's artifacts.

### R1 - Stop letting unfitted count models set the board (approve / hold)

Fit the overdispersion `phi` per stat from settled count results. Until a
stat has enough settled legs to fit, cap its declared edge at 20pp and
mark those picks SUPPORTED rather than STRONG.

Why: A2. 98 candidates claimed >=30pp today; the maximum was +84pp. Those
numbers are produced by a constant phi, not by information.

Effect on today: the +84pp and +76pp shots claims stop being rankable, and
the board cannot fill itself from the count families alone.

Risk: thin slates get thinner. That is the honest outcome - a thin slate
is a small board, not a large board of invented edges.

### R2 - Reconcile the goal model with the xG blend (approve / hold)

All 16 fixtures carried xG (`xg_present: true`). The directive engine still
priced Palmeiras at ~2.2 total goals from the league mean while the
independent ensemble read 3.43 from xG + venue + H2H. Either blend xG into
the directive lambda for fixtures that have it, or report the gap on the
board every day so the owner sees it.

Why: A3. This single disagreement decided the whole shape of today's
board - the goal picks died at the floor.

Effect on today: Palmeiras Over 1.5 @1.44 (+19.5pp on the independent
engine, 11 of 13 signals) becomes visible to the ranking instead of
reading +0.8pp.

Risk: xG coverage is not uniform; the blend needs a fallback to the
league mean, which is what runs today.

### R3 - Close the verifier's count-market blind spot (approve / hold)

Add SOT Over/Under and corners Under rows to `oracle_verify` so no pick
can ship as `METHOD_UNMODELLED`. Until then, print a "no second check"
chip on the card for every SAFETY_ONLY pick.

Why: A5. 2 of 5 picks (40% of the stake) had no independent price.

Effect on today: the chip would have appeared on the SOT 9.5 and Corners
U 9.5 legs - the two the owner can least afford to take on trust.

Risk: writing verifier rows is real modelling work; the chip is a one-hour
stopgap and should land first.

### R4 - Add a diversity guard to the single list (approve / hold)

Cap the single list at 2 picks per league and 2 per market family, in
selection, not only in staking.

Why: A4. Three of five legs were Liga MX corners at the same kickoff
minute. `same_league_full_max` only shrank the stake; it did not remove
the correlation.

Effect on today: the board would have kept the two highest-edge Liga MX
corners legs and passed on the third, leaving room for the next-best
fixture.

Risk: it will sometimes drop a high-edge leg for a lower-edge one. That is
the point: edge does not price correlation.

### R5 - Make the funnel replayable (approve / hold)

Record up to three rejection codes on every candidate (`why_rejected`),
and keep `closest_candidate` even when the fixture is closed.

Why: A6. 1,327 unpicked candidates today, seven fixture-level reasons.

Effect: "why was this not picked?" becomes answerable per candidate for
every day, which is what the owner's reviews keep asking.

Risk: method files grow. Measured today: 1,332 candidates, so the write is
in the low megabytes - acceptable, or truncate to the top 3 codes.

### R6 - Make acquisition observable and bounded (approve / hold)

Pipe the child's stdout into the run log, put a 25-minute wall-clock
timeout on it, and make "events >= 100" an explicit precondition of the
chain that alerts on Telegram instead of building a 16-event board.

Why: A7 and A1. Today's run produced 16 events and no diagnostics
anywhere.

Effect: the 16-event day either does not ship or ships with a visible
warning.

Risk: a hard precondition can block a legitimate small card (international
breaks). Use a warning threshold plus an owner override flag.

### R7 - Clip non-conforming event ids at the scrape boundary (approve / hold)

`sр:match:111111114530623` should not reach the engine. Reject or repair
ids that do not match the `sr:match:<digits>` shape, and count them.

Why: A10. That record can never settle, so it can never teach the model
anything.

Effect: one fewer permanently unsettled fixture, and a counter that shows
when the scraper starts inventing ids.

## 5. Gate state

Recorded at the moment of this audit:

- CP-1 suites: green (see section 3).
- Frozen 2026-10-22 board re-render: 5 picks, STE 0/0, QC 10/10 pass,
  verifier `dropped_candidates: 0`.
- Services: restarted under `scripts/supervise.mjs` at 10:06 WAT; bot
  heartbeat refreshed from 09:07Z (stale 60 min) to 10:09Z.
- WP-5 staking re-run on the frozen method file: 5 singles, 5 full size,
  0 reduced, **N5,000** in all, expected gain **N+708.26**.
- `packages/runtime/test/directiveBookingCodes.test.ts`: 23/23 passing.

### 5b - The real chain, run for the first time on this box

`--run-daily-chain` at 10:26 WAT, done in **2018.1s** (33.6 min):

```
[stats-gapfill]   done in 227.1s (PARTIAL)
[live-xg]         already refreshed today - skipping
[acquire_daily]   fetch_injuries_aimode.py ok
[acquire_daily]   fetch_referee_aimode.py ok
[acquire_daily]   remerge_sidecar_gaps.py ok
[acquire_daily]   lake write - fixtures:113 odds:2477 stats:2673
acquired:113
[scrape] WARN: SportyBet PARTIAL CARD: 113 events for 2026-10-22
              vs API totalNum=132 (85.6% coverage)
[unified-batch]   skip - already fresh for today
[fixture-report]  skip - already delivered for 2026-10-22
[daily-run]       chain done in 2018.1s
```

Three things this settles:

1. **The acquisition gate passes.** 113 events acquired, lake written with
   113 fixtures / 2,477 odds rows / 2,673 stat rows - against `>100`
   required, and against the 16 events the 00:05 run scraped for the same
   day. A1 was a clock problem, and it is now measured rather than argued:
   8 events at 00:44, 139 at 06:0x, **113 at 09:38**, 16 at 00:05.
2. **The enrichment gap in A11 was transient, and invisible.** The same
   injuries and referee fetchers that failed the captcha at 00:05 printed
   `ok` at 09:5x. Nothing in the log distinguishes a permanent gap from a
   temporary one - which is A7 and R6, not a second finding.
3. **The day was already spent.** `unified-batch` and `fixture-report`
   both no-opped: the 00:05 run had already analysed and delivered
   2026-10-22. That is the single-run-per-day guard doing its job, and it
   means the 113-event board cannot be seen until the next 06:00 chain -
   which is exactly what WP-8a's clock change is for.

The frozen board analysed in sections 1-4 is therefore the 16-event card,
not the 113-event one. Its findings stand on their own (they are about how
the model chooses when it has candidates), but the reader should know that
tomorrow's card will have seven times the fixture pool behind it.





