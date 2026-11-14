# `tools/oracle_engine/` source manifest (audit F-E drift guard)

Merged 2026-09-30 from Repo A (`C:\Users\HP PC\Documents\ORACLE\scripts/`,
separate git repo, HEAD `v4.3 conditioned DC12`). Repo A copies are
**untouched** — retirement there is owner scope (§7 D3), not this repo.

Adaptations applied at merge (mechanical, behavior-preserving):
- sibling imports → relative package imports (relative-first, absolute
  fallback for standalone use);
- `ROOT`: `parents[1]` → `parents[2]` (= repo root), `OUT_DIR` =
  `.tmp/oracle_engine/` (was `scripts/`);
- `SIDECAR`: dropped the `"ORACLE Agent"` segment (Repo A-ism);
- usage docstring → `python -m tools.oracle_engine.oracle_indep_run`;
- 2026-10-01: `sys.path` fallback kept; absolute imports converted (F-C).

Post-merge file hashes (sha256 over LF-normalized content, first 16 —
normalized so Windows CRLF and Linux LF checkouts agree; enforced by
`test_manifest.py`, which fails CI if any file changes without this
manifest being updated):

- hygiene:  8cf024f40780997b
- markets:  929f6be0a4bfe191
- model:    8eb00eeca36dd152
- run:      3a280c8f9c189817
- selftest: 626724d63e187690
- signals:  94bffb734bc7954d
- golden:   81e36be92d3b7841
- core:     d6347c42c4802428
- rank_market:         c11ef0e96c0efb9e
- manual_method_layer: 5c91abca7094b5a3
- anchor:              1b2452b6c650e964
- evidence:            7b45775141fc38a5
- gates_protocol:     914eb055424211ac
- gates_policy:       599be14d1c4aaa0e
- pivot:              3496133aaffb4eac
- selection:          aa7ffdea2540c4aa
- staking:            0f6d270bfa4cbe8d
- report:             2a3dc417f83ff650
- doctrine:           467e152a222891ad
- shadow_fields:      08ddcf8a602f7623
- analyst: a1e4b43b4c11f62c
- audit:               7a4a8933dbc1331c
- market_map:          3e83cb344b250b6e
- candidates:          86b6d87d85a2569f
- run:                 0cc8fd1fe9baed4f
- intel_contract:      2cbf538b01d61597
- intel_alignment:     9d76386a8473bec9
- directive_select:    f7d957d7c81144c4
- 2026-11-10 (v6 phase 0 docs): `analyst` a1e4b43b4c11f62c (was 1b4524ab244bebb9). Docstring only -
  the header now says the reviewer is Claude Sonnet 5.5 by default, not Opus. No code changed.
- 2026-10-29 (HFPTS engine replaces this engine; this one stays as the automatic one-shot
  fallback): `analyst` 1b4524ab244bebb9. The reviewer model is no longer pinned to Opus -
  `MODEL = SDK_MODEL` read env `ORACLE_ANALYST_MODEL`, default `claude-sonnet-5-5` (the "Sonnet
  verifier"), and `PROMPT_VERSION` is `analyst-v5` so cached Opus verdicts are not reused. New
  pure helper `leg_coverage(verdicts, leg_ids)` counts UNIQUE legs reviewed against the unique
  legs given, never above 100%: the 2026-10-28 warning "reviewed 198 of 138 legs" came from
  `directive_select.py` ~:2928 (`analyst_out["reviewed"] = len(_verdicts)` - verdicts accumulated
  over two passes) set against a single pass's `shortlisted`; `run.py` (0cc8fd1fe9baed4f) now composes the
  "analyst partial/unavailable: reviewed N of M legs" warning over the unique shipped legs
  (`directive_select._leg_ids` minus `analyst.unreviewed`); `reviewed`/`shortlisted` keep their meaning. Module docstring marks the file DEPRECATED. The CLI call now runs from an empty temp directory with skills/tools/MCP/session saving off (`_CLI_LEAN_ARGS`): ~7k input tokens (~$0.03) per call instead of ~65k (~$0.26). No probability, price, gate or
  selection weight moved; the Under-leg ban in `directive_select.py` is unchanged.
- 2026-10-24 (SOT / shots separation, review D1-D7): `market_map` 3e83cb344b250b6e
  and `run` 78c3a6505dbde7ee. `market_map` now maps SportyBet id 900393 (Shots on
  Target) to `sot_*` and id 900394 (total shots) to `shots_*`; both ladders are
  MEASURED off the pinned 2026-10-23 scrape rather than remembered — SOT 3.5-13.5,
  total shots 19.5-32.5 — and the twenty pre-split `shots_*` 4.5-13.5 names are
  refused now that nothing produces them (a stored one reads as
  `no_contract_type`, which is honest: it was priced off the SOT mean wearing a
  total-shots name). `run` resolves the census against `ROOT/.tmp` instead of the
  caller's CWD (D5) and prints exactly one coverage line on EVERY outcome,
  including an `EngineExit` (D6), so a failed run can no longer be silent about
  coverage. No probability, price or selection weight moved.
- 2026-10-21 (owner ruling Q2): `analyst` 623e91933fe46336. The review may now
  return a fourth action, `SWITCH`, which re-aims a pick at another PRICED market
  of the SAME fixture when that market is in the packet's `alternatives` and the
  cited evidence is non-context. `apply_verdicts` carries the target in
  `analyst.to` / `analystVerdict.to` so the selector can re-aim and the card can
  say where the pick moved. Badge wording is plain ("Opus moved this pick").
  No probability, price or selection weight moved.

  (oracle_indep_run.py) 3a280c8f9c189817 and `selection` aa7ffdea2540c4aa. NO gate
  value moved and no board changed. Both modules now take their gates from one
  `LEGACY_DEROGATIONS` registry that records, per gate, the shipped
  `evidence_engine.admission()` value it departs from (or `None` when the policy has
  no such gate) and why. `selection.VALUE_MIN_PROB` and `S4_BOARD_CEILING` are now
  READ from `evidence_engine.DEFAULT_PARAMS` (values unchanged: 0.50, 39), and
  `oracle_indep_run.MAX_DIVERGENCE` reads the single 0.15 declaration out of
  `selection` instead of re-typing it (it was the one number literally duplicated
  across both files). New pin `test_selection_gates.py` (16 tests): closed
  derogation set, every recorded `shipped` value re-derived from the live policy
  table, frozen policy + legacy tables, `POLICY_MARKET_GAP` (the shipped policy is
  13 goals/team-goals/BTTS kinds and answers `market_not_allowed` for
  DC/DNB/AH/1X2 — which is why `admission()` cannot be a hard gate on the legacy
  board), and the one-row-per-fixture decision for the BOARD as well as a slip
  (`evidence_engine.select()` builds its value board with `_one_per_fixture`).
  `evidence_engine.py` untouched — reference replay still 9 legs.
- 2026-10-18 (analyst failure reason, METHOD_VERSION unchanged): `analyst` records
  why a model call returned nothing (API message from the CLI envelope, timeout,
  missing binary), echoes it once to stderr, and returns it as `reason` on
  unavailable/partial results; `run.py` adds an engine warning when the analyst
  is unavailable or partial. `directive_select.py` (unguarded) carries `reason`
  and `shortlisted` into the board's `analyst` block. No scoring change: a failed
  review still passes every leg through as KEEP.
- 2026-10-18.1 (§23.13 WS9-C): `analyst` `soft_context` forwards
  `stats.specialsRecent` as `context.specials` (the count pricers' per-match
  cards/offsides/fouls/shots/SOT history reaches the veto review).

Changelog (post-merge edits reflected above):
- 2026-10-21 (same-date rewrite is non-destructive): `run.py` `a6d9eef4c49af98e`.
  The method artifact's write at `run.py:786` was an unconditional
  `os.replace`, so a later rerun of a date destroyed the evidence the delivered
  board was built from — on 2026-10-21 that turned a 0.303 verifier disagreement
  share into a reported 0.983, because the 16:43 file on disk was verified at the
  11:24 board clock. A same-date rewrite whose content DIFFERS now copies the
  outgoing bytes to `archive/method_<date>_<outgoing NOW>.json` and stamps
  `supersedes {archivedAs, archivedNow, archivedSha256}` on the replacement; a
  first write archives nothing and an identical rerun writes nothing. No number,
  gate or board moves — the write path only.
- 2026-10-21 (evidence-only engine): `run.py` hash moves for the
  `--engine evidence` dispatch only; directive mode is unchanged. The new
  `evidence_engine.py` and `test_evidence_engine.py` are outside the locked
  legacy list. Hash `f5e4686bca202d00`.
- 2026-10-16.1 (§23.11 D1): `directive_select` (stake follows the pick gate:
  `_ev_pick` stamps `p_gate`, `_contract_row` and `display_stake` read it with
  `ev_pick`; the closest candidate carries `p_gate`). `tools/staking/plan.py`
  tests `ev_pick` and runs Kelly on `p_gate`. Verifier mirrors `p_gate` and adds
  the `P_GATE_ARITH` check.
- 2026-10-15.2 (owner decisions after the 10-15 probe): `run` feeds hygiene-filtered
  events to the analyst packet and self-audit.
- 2026-10-15 (probe fix 2): `analyst` SDK fallback accepts CLAUDE_API_KEY.
- 2026-10-15 (probe fix): `analyst` `_prune` no longer raises on numpy scalars (every
  goal leg's review packet failed in-process); status judged against the whole shortlist.
- 2026-10-15 (wave B review fixes): `run` (oracle_indep_run.py) line restored to
  its real hash (the earlier entry had overwritten it with run.py's — two files
  share the stem `run`); `run.py` filters fixture cards to allowed markets;
  `selection` drops the unused band constants; `analyst` evidence roots, λ and
  corner fields in the leg packet.
- 2026-10-15 (METHOD_VERSION 2026-10-15.1, spec §23: allowed markets, seven
  slips, no price gates). `selection` hash moves: the legacy fallback's Value
  band (1.15–3.5), Banker band (1.15–1.45) and MIN_SHIPPABLE_ODDS are removed
  (owner B7); all other legacy bars stay. `run` hash moves (directive branch
  only): review_fn wiring into run_method (Opus review inside the method),
  board-level analyst call skipped in directive mode (verdicts already
  applied), legacy reserves list is [] in directive mode, viable/divergence/
  catalogue outputs filtered to allowed contract types, engineMeta.method also
  stamps seven/allowed_markets/analyst/board. `analyst` hash moves: analyst-v3
  prompt (claude-opus-5-5, per-market checklist, GAME_STATE reason),
  MAX_SHORTLIST 300, TOTAL_BUDGET_S 480, new review_method_legs stage.
  `audit` hash moves: Under 3.5/4.5 exempt from the under_leak quarantine (B12).
- 2026-10-13 (venueSplit gap-honesty fix). `candidates` and `run` hashes move;
  every other locked file is UNCHANGED. `candidates.py` no longer hardcodes
  `venueSplitUsed: None` - it reads `model.get("venueSplitUsed")` so fixtures
  whose model never reported the key are flagged `venueSplit` missing in the
  gap manifest instead of silently counted as covered. `oracle_indep_run.py`
  forwards the real `lams["venue_split_used"]` value (`bool(...)` in the
  manifest, raw in `meta.venueSplit`). A real `False` (lambda ran on
  season-overall data) counts as present-not-missing; only `None` is missing
  (pinned by `test_gap_manifest_venue_split_false_is_present_not_missing`
  in `test_report.py`).
- 2026-10-11 (METHOD_VERSION 2026-10-11.1, spec §16). `run` hash moves; every
  other locked file is UNCHANGED (legacy mode untouched). `run.py` (directive
  branch only): `engineMeta.method` also stamps `recalibration` (per class a, b,
  source, n), `benter` (alpha, beta), `method_state_sha256` (null when
  contract/method_state.json is absent) and the §16 switches (`method`), and the
  CLI prints the recalibration line. Unlocked helpers changed with it:
  `source_families` (§16.1 case-insensitive reserve pattern, §16.8 H2H
  orientation `h2h_orient`), `market_scorer` (§16.5 Shin `shin`/`fair_prop`,
  DC from the Shin 1X2 book; §16.7 `convolve_halves` + shape-aware masks;
  display-only families; recal class H), `slate_calibration` (§16.7 coherent
  grid search, §16.4 `fit_recalibration`/`apply_recalibration`),
  `directive_select` (§16.2 display-only, §16.3 evidence groups, §16.6 Benter c
  + EV gate with `EV_NEGATIVE` in why_rejected, §16.9 `load_method_state`) and
  `directive_audit` (Shin FAIR, group TIER, new EV check). Reference profile
  (switches in `reference_profile`) still reproduces myindep.json exactly.
- 2026-10-11 (review fixes: audit price trace, Under-ban pin, settlement). `run` and
  `gates_policy` hashes move; every other locked file is UNCHANGED. Legacy mode
  untouched (golden tests green). (a) `run.py` (directive branch only): the audit
  catalogue is now filled from the SIDECAR's own price of each pick's `book_as`
  outcome (`_sidecar_book_price`: `odds.allMarkets`, else the `ahLadder` rung), no
  longer from the pick itself, so the slate audit's price trace can fail; an
  unfindable price leaves no entry and the row fails closed (`no_catalogue_price`).
  (b) `gates_policy.py`: the "Both Halves Under - No" exemption
  (`_BH_UNDER_NO`, new `_BH_UNDER_NO_LABEL`) is pinned to the 1.5 line only
  (`bh_under15_no` / "Both Halves Under 1.5 - No"); `bh_under05_no` and
  `bh_under25_no` are Unders again. Mirrors `packages/engine/src/safety/underBan.ts`.
  Unlocked helpers also changed: `directive_audit._trim_slips` counts a slip leg
  under the LEG's own cap type; `directive_select` keeps a universe row's own
  `restricted` flag; `market_scorer.hcp_label` prints quarter lines exactly
  ("+0.25", whole/half lines keep the feed's "+1.0"/"-0.5" spelling).
- 2026-10-10 (W3, directive self-audit). `run` hash moves; every other locked
  file is UNCHANGED. `run.py` (directive branch only): (1) calls
  `directive_audit.audit_method` (new, unlocked helper) between `run_method` and
  `select_board` - a pick failing ODDS/FAIR/EDGE/VETO/TIER/RESTRICTED/
  ONE_PER_FIXTURE becomes NO BET `AUDIT_FAIL(<check>)`, slip legs over the CAP
  limits are trimmed; counts land in `census.directiveAudit` and
  `method_{date}.json` `audit`; (2) emits the optional slate key
  `noBetFixtures` (contract/slate.schema.json); (3) `_enrich` stamps the
  method's per-source votes (Season, Recent5, xG(real), H2H, Table, Context) as
  `tally.blocks` with `c`/`x` = green/opposing counts on method-decided rows -
  before this the tally was empty (`c=0`) while `cPrime` was 5, which the TS
  harness V-1 re-count would fail. The harness registers the source-family
  names (`PYTHON_TALLY_SOURCE_BLOCKS`). Legacy mode untouched.
- 2026-10-09 (W2, ORACLE method = directive mode). `candidates`, `run` and
  `market_map` hashes move; every other locked file is UNCHANGED. Legacy mode
  (`ORACLE_SELECTION_MODE=legacy`) is byte-for-byte (golden tests green).
  1. **`directive_select.py` REWORKED IN PLACE** to docs/method/ORACLE_METHOD.md
     (METHOD_VERSION 2026-10-09.1): §2 eligibility, §7 flags/gates, §8
     restricted list + full-ladder AH pivot (steps a-d) + the five NO BET
     reasons + closest_candidate.why_rejected, §9 K_m/K_f ranking, 12-per-type
     cap walk, goal-rich by tournament id / leagueId only, §10 slip pools, §12
     records; `normative` and `reference` (§13.1) profiles. New helper
     modules (not locked): `source_families.py` (§3, 067000ad9bc6195a),
     `market_scorer.py` (§4-§5, 6cc79fa990a517c5), `slate_calibration.py`
     (§6, 317c00bbeadf0d83); `directive_select.py` c6ac950061a04d53 (+ team Over 2.5/3.5 contract map). The
     2026-10-07 G1-G7 / F1-F10 0.60 threshold / SHRINK / PIVOT_LINES logic is
     no longer read in directive mode. Reproduces session_outputs/myindep.json
     exactly (test_reproduce_20261009.py).
  2. **`run.py`** - directive branch calls `run_method` on the RAW sidecar and
     adapts the 39-acca into slate rows; stamps `engineMeta.method`
     (METHOD_VERSION, NOW, profile, calibration, offsets, census, slips) and
     writes the §12 records to `method_{date}.json`; new `--profile`
     (normative|reference); `--inputs` optional; method picks' booked prices
     enter the audit catalogue.
  3. **`candidates.py`** - the directive-mode Under->AH pivot trigger (which
     imported the retired `gate_candidate`/`pattern_key`) is off: the method's
     §8.2 pivot replaces it. Legacy branch untouched.
  4. **`market_map.py`** - id 450001 (match Goal Bounds) -> `gb_match_*` via the
     team-bounds grammar (450001 is unpriced in the legacy pricer, so no pool
     change). id 83 Draw -> `sh_draw` was tried and REVERTED: 83 is priced, so
     it moved the legacy slate (priced 10459 -> 10647 on 10-09); the method
     names its own 2H-Draw picks `sh_draw`.
- 2026-10-09 (W8 / D8). `candidates.py` hash moves again: `market_fair` applies
  the sum-2 (overlapping-cover) de-vig to the 1st-/2nd-half Double Chance books
  (ids 63 / 85) in DIRECTIVE mode only (they were normalised to 1; legacy keeps
  the old path byte-for-byte). Full-time DC (id 10) was already sum-2.
- 2026-10-09 (WS5, directive selection engine). `run`, `pivot` and
  `candidates` hashes move; every other locked file is UNCHANGED.
  1. **`directive_select.py` NEW (not in the lock list above).** The
     pattern-first selector (plan §2 G1–G7 + §8 board rules): `c` leads with
     p/edge/odds/DQ tiebreakers, senior-men's `+2` rank-only boost, D4 union
     gate, §8 tie/conflict → NO BET, 39-ceiling never padded, half-Kelly ≤5%,
     `no_bet` coverage for every analysed fixture without a pick.
  2. **`candidates.py` — D6 legacy gates demoted to `policy_risks`** in
     directive mode; `gates()` returns only the four hard rules. D2 pivot
     trigger: the best-ranked G2–G7-passing candidate being an Under.
  3. **`pivot.py` — directive ladder over `PIVOT_LINES`**, dual side agreement
     (strength score AND F1–F10 tally net ≥ 2), every passing rung returned.
  4. **`run.py` — mode dispatch** on `ORACLE_SELECTION_MODE` (default
     directive; unknown → directive + census warning); skew-tighten stays
     legacy-only; banned fixtures get a NO BET line in directive mode.
  5. **`oracle_indep_run.py` — directive mode analyses thin-data fixtures**
     (DQ deductions instead of `NO_GRANULAR` skips) so every fixture is
     listed. Legacy paths byte-for-byte (plan §6 criterion 7).
- 2026-10-08 (WS4, ten signal families). `pivot` and `candidates` hashes move;
  every other locked file is UNCHANGED.
  1. **`signal_families.py` NEW (not in the lock list above).** The ten
     independent signal families F1–F10 (plan §6): one vote per family,
     `p_f >= 0.60 → +1`, `p_f <= 0.40 → −1`, else 0; k=4 shrink on every team
     rate before use; numeric evidence strings on every non-abstain row; F7
     votes honestly with the tie-breaker subtraction left to WS5's G5 gate.
  2. **`candidates.py` — `tally` now dispatches through
     `signal_families.score_tally`.** The neutral-tally +
     `UNCOMPUTABLE_SIGNALS` interlock this replaces was explicitly temporary
     ("until WS4 scores them", plan §10.4); every claim kind the directive
     table yields now has a scorer. Legacy mode is untouched by construction:
     `claim_for` under `ORACLE_SELECTION_MODE=legacy` only ever returns the
     three kinds `evidence.score_candidate` has always scored, so the legacy
     board is byte-for-byte unchanged (plan §6 criterion 7).
  3. **`pivot.py` — `tally_side`/`evaluate_rung` forward `mu_team` and
     `league_corners_mu` into the family tally** so the pivot path reads the
     same scorer as the candidate path.
- 2026-10-08 (AH ±2.5 ship/settle alignment). `market_map`, `pivot`, `staking`
  hashes move; every other locked file is UNCHANGED. Evidence: the 2026-10-06
  run SHIPPED AH Home (+2.5) and the settlement ledger could not grade it —
  ship-ability and settle-ability must move together. Changes:
  1. **`staking.AH_ABS_LINE_BY_DIGITS` gains `"250" → 2.5** (x100 because
     `"25"` is already the 2.25 quarter line).
  2. **`market_map._AH_ABS_OK` gains `2.5`**, so AH ±2.5 maps to
     `ah_*_plus/minus250` instead of refusing. AH ±3.5 stays refused (stated
     reason kept: admitting it is a behaviour change left for a golden-day
     measurement).
  3. **`pivot.rung_market_type`** — comment-only: the "2.5 would collide with
     2.25" example is obsolete now that 2.5 has its own digit code; 2.75 is
     the current no-code example.
  The card-ladder de-vig defect (`market_fair` on nested ladders) is recorded
  in `market_map`'s KNOWN LIMITS, not fixed here — it is gated
  `UNSETTLEABLE_MARKET` so it never reaches a shipped row.
- 2026-10-07 (WS3, census display). `run.py` hash moves; every other locked
  file is UNCHANGED. `run.py` now rolls up `candidates.py`'s §3d
  `uncomputable` census into `report["census"]["uncomputable_top"]`
  (top-10 by reason, counted by `claims.UncomputableCensus`) so the report
  can surface it — display-only, no selection logic touched.
- 2026-10-07 (WS3, market translation layer). `market_map` and `candidates`
  hashes move; every other locked file is UNCHANGED.
  1. **`market_map.py` — 1X2 Home/Away now map (audit A6).** `home|1` and
     `away|2` return `match_result` with the outcome on `side`; the
     `match_result_is_favourite_leg:1` refusal is gone. The contract type is
     team-`neutral` on purpose (TS `sideOfMarket` returns `"neutral"`, pinned by
     `marketTypesContract.test.ts`), so the direction lives on the `MarketMap` and
     in the claim, not in the contract row — the same shape `dnb_*`/`ah_*` already
     use. Two bets, one type, two sides: `test_market_map` now pins
     `SAME_ID_MULTI_OUTCOME` so that is a stated law rather than an accident.
  2. **`market_map.py` — card markets.** id 800063 (Match Cards, full time) maps
     the `N+` ladder onto `cards_over_N_5`; 800060-800062 (team cards) and
     800064-800065 (half cards) are refused each with its OWN reason string,
     because mapping a team's cards or a half's cards onto a match-total type
     would name one bet as another.
  3. **`candidates.py` — `claim_for` now forwards to the new `claims.py`**, which
     owns the whole claim table (team totals, half totals, corners, cards,
     either-half, HT/FT, `dc_12`, the unions) and is MODE-GATED: under
     `ORACLE_SELECTION_MODE=legacy` it returns the pre-WS3 table, verified
     byte-identical against `git show HEAD:candidates.py` over all 8,544
     (type, side, line) combinations. The new module is deliberately NOT in the
     lock list above — see the open item reported with WS3.
  4. **`candidates.py` — `tally` no longer hands a new claim kind to the legacy
     eight-block scorer, and the two hard gate reasons are stamped.**
     `evidence.score_candidate` only knows `goals`/`btts`/`result`; given
     anything else `_b_h2h` falls through to its result branch and
     `_b_xg`/`_b_venue`/`_b_recent` fall through to their BTTS branch. Measured on
     a fully-populated fixture, `corners_over_9_5` came back c=3 x=1 on exactly
     those four blocks — a corners claim scored on a home/away win gap, enough to
     clear G5 on votes about a different market. So the new families get a
     neutral tally plus `UNCOMPUTABLE_SIGNALS` until WS4 supplies a scorer, and
     every card leg gets `UNSETTLEABLE_MARKET` (no result source in this repo
     carries a card count). Both are mode-gated, so the legacy board is
     untouched.
  5. **`candidates.py` — §3d census.** `build_fixture` publishes
     `census["uncomputable"]` / `["uncomputableTotal"]`, counted by
     `claims.UncomputableCensus`. `run.py` must roll these up by key (it already
     does this for `unshippable`/`gated`); reported as an open item, not done
     here, because `run.py` is WS5's file.
- 2026-10-07 (WS2 review, four defects closed). `run` hash moves;
  `oracle_indep_run` (`run:` at the head of the list) is UNCHANGED, as is every
  other locked file. 1. **`run.py` now forwards `inputs.lakeBaselines` into
  `analyze_fixture`.** `analyze_one` — `run.py`'s only per-fixture call site —
  called `analyze_fixture(ev, now, keep_vetoed=True)` and silently dropped the
  `league_baselines` keyword that §2a had already added. So in every directive
  run `directive_model.mu_team_for` saw no baselines on every fixture,
  `muSource` was unconditionally `"global"`, and §4.1's per-league rate was dead
  in production while `test_directive_model` proved the argument worked when a
  test supplied it by hand — the exact "correct code on an unreachable path"
  failure this manifest exists to catch. `analyze_one` and `analyze_all` both
  gained a default-`None` keyword (every existing call site unchanged) and
  `run()` passes the `lake` it already parsed at the `lake_sha` line. No-op in
  legacy mode by construction: `analyze_fixture` reads the argument only on the
  `selection_mode() == "directive"` branch, and both directions are now pinned —
  byte-identical analysis in legacy mode with and without baselines, and a
  changed `muSource`/`muTeam` in directive mode. `analyze_all`'s memo key
  already carried `lake:<sha>`, so two runs differing only by baselines still
  cannot be served from each other's cache. 2. `scrape_fixtures` and
  `directive_model` are NOT locked files, so they carry no digest; they gained
  the league-table size (§4.1's "bottom 3" half, previously undecidable) and
  the accompanying skip-when-absent guard. 3. `gates_policy` is deliberately
  NOT edited: its derby reason vocabulary is shared, hash-locked, and appears
  verbatim in legacy report text, so the plan's "reason contains 'derby'" wording
  is reconciled in `directive_model.DERBY_REASONS` and pinned by tests that
  drive the real `detect_high_stakes` instead of by rewriting the helper.
- 2026-10-07 (WS2 §2a, directive lambda model). `model` and `run` hashes move.
  `model` gains ONE keyword, `include_xg: bool = True`, on `estimate_lambdas`,
  gating only the S4 xG source: the directive model runs its own blend at the
  directive's weights (0.6/0.4) and must not receive the xG term already
  weighted at the ensemble's 0.30. Default `True` keeps every existing call site
  byte-identical, and `test_directive_model.py` pins that with a full-dict
  comparison. `run` gains the mode-gated directive lambda: `estimate_lambdas` is
  still called first and kept as the diagnostic `lamEnsemble`, and only
  `lh`/`la` are replaced, under `directive.selection_mode()`. In `legacy` mode
  `directive_lambdas` is never called and the Grid is unchanged — also pinned by
  test. `analyze_fixture` takes one new optional keyword, `league_baselines`
  (default None), used only to resolve `mu_team` by tournament id.
- 2026-10-07 (merge `origin/main` into `fix/python-lam-dc-h`; `model`,
  `run` hashes move). Both sides had independently landed the SAME
  `dc_home_lambda` + `lam_dc_h` threading change (ours as part of the
  python-evidence-ports series, theirs as `7ea6ddb` #180), so
  `pivot.py`, `candidates.py` and `test_pivot.py` auto-merged with
  content-identical results and their digests are unchanged.
  `model` moves only because our branch additionally carries the
  Phase-2 market-lambda-anchor import and the `base["diag"]` spread
  (the `70563fb` NameError fix). `run` moves because `origin/main`'s
  two-line `lam_dc_h` stamp (`dc_home_lambda(dict(grid.ft))` onto the
  model dict) had no counterpart on this branch, so the merged file is
  the union of both series. Digests recomputed from the MERGED tree,
  not taken from either side.
- 2026-10-05 (`/gstack-review` pass on the market-anchored branch; `anchor`,
  `candidates`, `gates_policy`, `model`, `run` hashes move). Six defects the
  pre-merge review surfaced, each reproduced before it was fixed:
  1. **`report._slate_row` read the Phase-2 lambda diagnostics off the wrong
     object.** `lambdaBase`/`lamMarket`/`lamStats`/`tiltPct`/`fitResidual` were
     read from `r["fixture"]` — the RAW sidecar event, which carries none of
     them — so all five were unconditionally `None` on every slate row and the
     Phase 7 price panel's lambda branch could never fire. `lambdaBase` had
     escaped only because `model_weight` consumes it earlier in `candidates`;
     the other four had no path to the row at all. Fixed by forwarding all five
     off `model` in `oracle_indep_run`, stamping them onto each candidate in
     `candidates`, and reading them off the candidate in `report`. The manifest
     claim that these keys ship was previously false.
  2. **`report.display_name` had no production caller**, so the R13 guarantee
     (duplicate fixture names disambiguated by league + kickoff) was not
     actually delivered at any of the four name sites. All four now go through
     it with the sibling fixture set.
  3. **`gates_policy.slate_sanity` did not stamp `skewTightenC`**, while the
     Phase 7 banner hardcoded "C ≥ 3" — so raising the constant would have left
     the page asserting a threshold the engine no longer applies. The constant
     is now stamped and the banner reads it, falling back to an explicit
     "not stamped" rather than inventing a number.
  4. **`oracle_indep_model._apply_market_base` swallowed every fit failure.**
     A bare `except Exception: fit = None` made a real bug inside
     `core.fit_market_lambdas` indistinguishable from a legitimately thin book:
     both stamp `lambdaBase: "stats"` with no distinguishing mark. The exception
     is still broad on purpose (a bug must not take a fixture off the board) but
     is now recorded as `lambdaFitError` on the row.
  5. **`xg_source._finite` coerced numeric STRINGS**, while the TS mirror
     requires `typeof xgf === 'number'` — so a quoted xG was REAL in Python and
     not-real in TS, the same row read two ways by the two engines. Python is
     now numbers-only. No golden fixture carries a string `xgf`, so this closes
     a gap rather than changing measured behaviour. (The TS side's case-sensitivity
     and `proxy*` gap, recorded under Phase 3 above, is closed by the same pass.)
  6. **`run.py` computed `sanityGates` over the PRE-tighten board** while its
     comment claimed POST-tighten. Kept pre-tighten deliberately — the tripwire
     watches how the board was BUILT, and a post-tighten re-measurement reports
     "within limit" for a board that visibly tripped — and the comment now says so.

  `run.py` additionally stamps `slate["calibrationFit"]` (the fitted `k` table
  actually applied, gated by `ORACLE_CALIBRATION=on`) so the Phase 7
  reproducibility footer can name the fit from the artifact instead of reading
  the fitted table off the render box — a file absent in some checkouts and
  possibly a different fit than the run used, either of which broke the
  byte-identical render the footer asserts. Declared in
  `contract/slate.schema.json`. REPORTING ONLY: no stake is scaled by `k`
  (`test_the_stake_is_not_scaled_by_the_calibration` still guards that).

  NOTE — the payload pass-through is load-bearing and was missed the first
  time. The renderer reads `.tmp/top39_final_{date}.json` (the TS payload built
  in `top39Pipeline.ts`), NOT the engine slate, and every engine-owned key
  reaches it only by being named in that payload. Stamping the slate alone left
  the footer reading "not stamped" on every run, and the unit test missed it
  because it called `repro_html()` with a hand-built dict. The key is now
  forwarded in the payload alongside the other report-only panels.

  `lambdaFitError` (defect 4) rides the ROW, not just `analysis["model"]`: it is
  stamped by `candidates.build_fixture` and read back by `report._slate_row`,
  and declared in `contract/slate.schema.json`. Without that it stopped at the
  intermediate mapping and was on no delivered row — which is exactly the
  invisibility the change was made to remove.

- 2026-10-05 (plan **Phase 7** — "report and HTML", defects **R9/R10/R13**;
  `report` hash moves; `run` + `backtest` move outside the lock).
  `build_green_flags` recommends the best GATE-PASSING leg (was `cands[0]`,
  rank order including gated rows — the card could show a gated "Over 4.0 @
  3.90" while the board shipped another leg) or "NO BET". `strength` is the
  tally's own C-minus-X score (was `overallScore`, which Python never sets —
  0 on all 77 fixtures). Slate rows carry the evidence/calibration trail:
  `tally`, `pBlend`, `calibrationK/Source`, `modelWeight`, `lambdaBase`,
  `lamMarket/lamStats/tiltPct/fitResidual`, `liveOdds/evLive` (all additive,
  declared-optional in `contract/slate.schema.json`). R13 `display_name`
  disambiguates duplicate fixture names with league + kickoff.

  Replay-memo fix (`run`, outside the lock): the in-process memo keyed on
  (sidecar, now, news) but NOT behaviour flags, so backtest replays under two
  `ORACLE_LAMBDA_BASE` values returned the first run's cached fixtures for
  the second — a confident delta of 0.0 on numbers never recomputed. The key
  now includes the three `ORACLE_*` flags. Re-measured: slates differ, joined
  delta Brier +0.0064 (n=1 — the board ships one supported row, correctly
  weak evidence, not zero).

- 2026-10-05 (plan **Phase 5** — "selection integrity", defects **R6/R12**;
  `gates_policy` + `run` hashes move).
  `slate_sanity` is EMITTED now: run.py calls it over the board and stamps
  `slate["sanityGates"]` (schema already allows the key). Two additive keys —
  `majoritySide` ("over"/"rest"/None) and `action` ("flag"/"ok") — plus the
  public `is_overish` predicate and `tighten_skewed_board`, so the tripwire,
  the majority definition and the action share one module. On a tripped board
  the majority side needs C >= `SLATE_SKEW_TIGHTEN_C` (3); thinner rows drop
  as `skew_tighten`, never padded. Verified end-to-end on the golden sidecar
  (exit 0, contract validates, sanityGates present).

  R12 dedupe needs NO new layer: S2's (fixture, view, side) substitution
  already keeps one expression per same-claim group (verified: ah_home_plus05
  vs dc_1x → one survives as `expression_substituted`), and DNB ≡ AH 0 cannot
  co-occur because AH 0 maps to the `dnb_*` token upstream in `market_map`
  (both asserted in `test_selection_staking.py`). A redundant second dedupe
  with a different ordering would be worse than the one tested layer.

- 2026-10-05 (plan **Phase 4** — "weight, damping and calibration", defects
  **R4/R5**; `anchor` + `candidates` + `run` hashes move).
  `model_weight` gains the lambda-base inner caps: 0.25 under a market base
  (the price is already inside the lambdas, so a further 0.40 blend restates
  the prior) and 0.15 under a stats fallback (the least anchored case).
  `sample_damp` now covers goals-SUM families with the same 0.4/0.6/1.0 bands:
  `min_n` counts recent-match rows and the same thin sample feeds a sum and a
  difference through the same ensemble, so the old exemption let a totals leg
  on 2 games carry more model weight than a handicap leg on 8. `MODEL_W_CAP`
  (0.40) stays the outer owner ceiling; the caps are strictly inner.
  `lambdaBase` is forwarded per-fixture through `analyze_fixture`'s `model`
  dict (not re-derived) so a thin-book market-mode fallback reports "stats".

  New `calibrate.py`: `p_final = q + k*(p_ship - q)`, one `k` per canonical
  family fitted by golden-section log-loss minimisation, `MIN_FAMILY_N = 30`
  per the owner decision (below it the family inherits the global `k`; a thin
  global runs at `k = 1`, i.e. pre-Phase-4 behaviour). Applied in
  `candidates.py` BEFORE `ev_ship`; `p_blend` kept as a diagnostic; the stake
  is deliberately NOT scaled by `k`.

  **Measured result (the honest one).** On the 134 graded rows the fitted `k`
  is 0.0 for EVERY family and globally (objective: k=0 → 0.5444, k=0.5 →
  0.5506, k=1 → 0.5622, monotonic). The engine's blend carries no information
  against the price on this data, so the best calibrated probability IS the
  price. Calibration therefore ships behind `ORACLE_CALIBRATION=on` (default
  OFF): at `k = 0`, `p_ship := q` exactly, the S1 edge `p_ship - q` is
  identically 0, and no candidate could ever pass — a fitted table must not
  silently convert the engine into a no-op. Phase 9 owns the flip decision.
  The weight caps and damping ARE live (they are the R4 fix); only the fitted
  `k` application is gated.

  Collateral, verified correct: the caps + damping take the golden day from 4
  S1 passers to 0. The old passers' edges (+2.4 to +4.5pp, EV +0.3 to +3.0%)
  collapse to ~+1pp with negative EV — including Suriname v Guatemala over15
  @1.28 ("EV +3.0%"), which the settled ledger records as a 0-0 LOSS (-1.0u).
  The tightening killed a phantom edge on a leg we know lost. `test_board_quality`
  now states the reserves contract conditionally (empty S1 is valid; reserves
  fall back to supported-eligible overflow).

- 2026-10-05 (plan **Phase 2** — "market-fitted lambda base", defect **R1**;
  `core` + `model` + `run` hashes move).
  `anchor_lambdas` had NO production call site, so lambda came 100% from 3-5
  match granular stats that were never adjusted for opponent strength. `core`
  gains `fit_market_lambdas`: a least-squares Dixon-Coles fit to the book's OWN
  de-vigged prices (1X2 weight 1.0, x.5 totals via market id 18 weight 1.0,
  BTTS id 29 weight 0.7, x.5 team totals ids 19/20 weight 0.5; whole and quarter
  lines are not fitted), minimised over (ln lh, ln la). Books with margin > 25%
  are skipped, a residual above 0.005 rejects the fit, and fewer than 5 targets or
  a missing 1X2 returns None — a thin book is a NORMAL outcome, not an error.

  Stdlib-only: a coarse log-grid followed by Nelder-Mead refinement. scipy is
  NOT a dependency and `core.py` is an exact mirror of `packages/engine/src/core/`,
  so `DC_RHO_DEFAULT` and `GRID_KMAX` are passed explicitly rather than changed.

  The stats ensemble survives only as a CAPPED TILT on the market base:
  `w = 0.15 * min(n,5)/5`, `lh = lh_mkt * exp(clamp(w*ln(lh_stats/lh_mkt), ±0.10))`,
  per team. The ±0.10 log cap is the property, not a convergence nicety: the
  uncapped version was measured producing the France v Belgium "edge" (Belgium
  at +0.57 goals against a market -1.24). `ORACLE_LAMBDA_BASE` selects the base
  and defaults to `stats` until Phase 9; anything unrecognised resolves to
  `stats`, never to a partial application of the new path.

  **Measured effect on the `la_roche` fixture** (market p(X2) = 0.458, fitted
  residual 3.8e-06): `stats` gives lambda 1.348/0.878 and p(X2) 0.539; `market`
  gives 1.700/0.977 and p(X2) **0.471**. This is the intended repair of the
  Phase 3 consequence recorded below — re-anchoring on the book directly instead
  of letting a goals proxy do it by accident — and it lands the model back on
  the price.

  Empty-source branch: `mu` now reports `lh + la` like the populated branch.
  It used to report the `LEAGUE_MU` constant (2.65) while its own lambdas summed
  to 2.7825, and `mu` is read downstream as "the total" (`oracle_indep_run.py:567`
  rounds it into the report; `pivot.py:135` pairs it with `p_under25`).

- 2026-10-05 (plan Phase 3 / defect **R2** — "proxy xG double counting";
  `model` + `evidence` + `doctrine` + `gates_protocol` + `analyst` hashes move).
  `estimate_lambdas` S4 read `ev["xg"]` with NO `src` filter, so a `gismo-proxy`
  row was accepted as real xG. That row is a fit on the SAME season goals S1/S3
  already read, so the ensemble was counting the goals signal twice and calling one
  copy "xG"; it also inflated `has_real_xg`, which feeds `anchor.model_weight`'s
  +0.10 term and therefore every shipped `p_blend`. The four copies of the
  provenance predicate are now ONE definition in the new leaf module
  `xg_source.py` (it imports nothing from the package, so `oracle_indep_model`
  can use it without a cycle, and `core.py` stays a pure mirror of the TS core).
  `gates_protocol._is_proxy_xg_side` had a latent bug — it matched ONLY
  `gismo-proxy` and did not case-fold, so a `"Gismo-Proxy"` src skipped the DQS
  proxy penalty entirely; the shared predicate fixes that.

  **Measured consequence, recorded because it moved a pinned guard.** On the
  `la_roche` fixture (proxy xG, `xgf` 1.809 / `xga` 0.616) dropping S4 moves
  lambda from 1.80/0.62 to 1.35/0.88 and p(X2) from ~0.41 to 0.539 — i.e. AWAY
  from the market, which prices p(X2) = 0.458 (1X2 1.77/3.70/4.30 de-vigged and
  fitted). That is the honest direction: the proxy was a coincidentally
  market-anchored signal, and removing a double-count cannot be justified by it
  staying near the price. It breaks
  `test_fixes_p1_followup.test_la_roche_python_model_x2_below_047_and_no_ah_away_plus_half`,
  which pinned p(X2) < 0.47 to stop AH Away +0.5 shipping. Left FAILING on
  purpose — see the note appended to that test. Plan Phase 2 (market-fitted
  lambda base) is the intended fix: it re-anchors lambda on the market directly
  instead of relying on a proxy to do it by accident.

- 2026-10-04 (the **doctrine block** is wired into the evidence tally; `evidence` +
  `candidates` hashes move). `doctrine_votes` has shipped since P3 with a docstring
  promising "ONE block vote for evidence.py's tally (`doctrine` block)" — and `doctrine`
  was never in `BLOCKS`, so the function had zero production callers and the BTB doctrine
  layer contributed nothing to corroboration. It is now called from the one place it was
  written for.

  The block **abstains by default, and that is not a stub**: of the layer's five signals
  only the A5 residual is directional — competition reliability, forecastability, model
  disagreement and market dispersion describe HOW MUCH to trust a fixture, not WHICH WAY
  it goes, so they return `supports=None` and surface through `cautions`/`consensus_adj`
  rather than as free +1 votes. `score_candidate` grew optional `lam_h`/`lam_a`/`lam_dc_h`
  so the residual (and A12 disagreement, once `lam_dc_h` is plumbed) can vote; `candidates`
  passes the model's `lh`/`la` at both `score_candidate` call sites. Without lambdas the
  block votes 0 and every existing caller's tally is unchanged.

  Adding a block changes `c`/`x`, which is the S1 corroboration gate (`C >= 2` value,
  `C >= 3` banker, `X = 0`) — so the golden replay was measured before/after rather than
  assumed. Numbers in the PR body.
- 2026-10-04 (owner rules **O2/O3 made reachable** on the candidate path; `gates_policy` +
  `candidates` hashes move). `gate_owner_overrides` reads `league_tier`, `fair_away` and
  `method_tag`, and `candidates.flags_for` supplied NONE of them — it emitted
  `"fair_away": None` literally. Consequences, both silent: **O3 could never fire**
  (`is_high_variance_league(None)` is False for every candidate, and `fair_away is not None`
  was unsatisfiable), and **O2 over-fired** (its `method_tag != "GOALS-RICH"` exemption was
  permanently true, so in a derby every Over 2.5 / BTTS-Yes leg was vetoed even when the
  manual-method layer had cleared it). `gates_policy` gains `league_tier`, a port of the TS
  table, so both engines read the same tier. `candidates` computes the manual-method tag
  once per fixture via `classify_fixture` (all inputs optional, all degrade to a documented
  default; `env_deflator` = `HIGH_STAKES_ENV_DEFLATOR` on a derby) and hoists the de-vigged
  1X2 above the candidate loop so the owner rules and the tag share it. Unchanged on purpose:
  a candidate with NO tag is still vetoed by O2 — the fail-closed reading. New:
  `test_owner_rules_live.py` (29 cases), which drives the real gate AND asserts the flags
  actually reach it through `build_fixture`, since a correct gate plus unwired flags is the
  state this found.
- 2026-10-04 (engine-merge **P8**, the TS seam; modules new, `oracle_indep_run.analyze_fixture` gains
  an additive `keep_vetoed` flag, default off = legacy output unchanged).
  `market_map` (SportyBet id+specifier+outcome -> contract MarketType; 1X2 Home/Away deliberately
  unshippable because `match_result` = favourite's win; AH +-2.5 unshippable (no such rung
  exists in the contract) and +-3.5 left fail-closed pending a decision — the ORIGINAL reason,
  "TS prices `ah_*35` as -3.25", was a real TS pricer defect and is FIXED upstream in #148, so
  this line is now a choice rather than a workaround), `candidates` (priced entry -> canonical candidate: anchor blend, C'/X', gates,
  pivot; legacy `_gate_notes` kept/dropped table in its docstring) and `run` (CLI `python -m
  tools.oracle_engine run`; deterministic, atomic write, schema-validated, analyst + audit stages,
  4-process pool). Independent review fixed 7 defects (shadow receipt counted Supported rows,
  non-atomic slate write, stale-slate acceptance, caption counts, Supported odds floor 1.15,
  H2H clock, harness statuses). penaltyblog note: docs/evidence/PENALTYBLOG_EVALUATION_2026-10-04.md.
- 2026-10-04 (engine-merge **P1 follow-up**, verifier-found defects in the §1.4 fixes; red test first).
  * AH (`oracle_indep_markets._ah_line`): real markets 16/66/88 carry ONE signed number
    (`hcp=-0.5`); the earlier fix demanded `home:away`, so 0/1098 AH markets priced on
    10-02 (now 1098/1098; colon form is the European handicap 14/65/87 and is refused on
    16/66/88; quarter lines refused rather than settled as full win/loss).
  * DNB (`derived_fair`): market 11 = h/(h+a); 12/13 drop their own push outcome. The
    earlier tests locked in the wrong maths. `draw_regime` now reads `n_draw`.
  * `now` threaded `analyze_fixture` -> `estimate_lambdas` / `context` -> `h2h_rates`
    (replays were reading the wall clock). La Roche p(X2)=0.412 now asserted through
    the Python model path (committed fixture). Known: legacy `ev_of` still trusts an
    over-confident modelProb (e.g. Wisloka DNB +32.6%); the new run.py path bounds it
    with G1 at 15/10pp vs the market's own fair.
- 2026-10-04 (engine-merge **P1**, §1.4 bug 8 — "production bypasses core.py").
  Red test first in `test_fixes_devig.py`; watched fail with
  `AssertionError: analyze_fixture still calls the legacy multiplicative devig`.
  - Both de-vig call sites in `analyze_fixture` routed through the shared
    `core.py`, replacing the legacy `oracle_indep_model.devig`:
    * `was :382` — the 1X2 reference (`devig1`) is now `core.devig_shin`,
      the 1X2 default the TS core uses and the method `parity_cases.json`
      records for every three-way book. This dictionary feeds `derived_fair`,
      so the old error propagated into every DC-1X and no-bet fair.
    * `was :416` — the own-market fair is now `core.devig_power` for a
      two-way book, `core.devig_shin` for three, matching the shape rule the
      frozen contract records (270 power / 90 shin / 0 multiplicative).
      `DevigInputError` now DROPS the market rather than normalising garbage,
      consistent with how `_shrink` already treats an unusable book.
  - **Why this was the worst of the nine.** `test_core_parity.py` asserts
    `core.py` reproduces TS across 360 frozen cases. Production never called
    `core.py`, so every one of those assertions was checking code that never
    ran — the tests were validating the maths in a drawer nobody opened. A
    green parity suite proved nothing about the engine's actual output.
  - `devig` removed from `run.py`'s imports. It and `model.Grid` stay
    importable from their own modules (`oracle_indep_selftest.py` and older
    parity fixtures reference them); what matters is that no PRODUCTION path
    reaches for them, which `test_fixes_devig.py::test_bug8_*` now pins.
  - `test_bug8_*` asserts against comment-stripped source, because the first
    draft of that test was satisfied by the very comment recording the old
    call — a source-scanning test that rots into passing while the code is
    wrong.
  - `run` hash recalculated above.
  - **Follow-on caught during review, not by any test.** Changing the own-market
    tag to `own-market:<method>` collided with a consumer that compared the tag
    for EQUALITY: `score_candidate`'s -4.0 "1X2 reference missing" penalty on
    market ids 10-13. An exact match would have stopped firing and silently
    deleted the penalty — the full suite stayed green because a vanishing
    penalty only shifts ranking, no assertion moves. The guard is now a
    `startswith("own-market")` prefix test, and two tests pin the tag shape to
    its own predicate. Both were mutation-checked: reverting the guard to exact
    equality fails them (2 failed, 36 passed); restored, 38 pass.
  - `run` hash recalculated again after the guard fix.
  - **`/gstack-review` follow-up: §1.4.8 named TWO offenders; only one was a
    defect.** The plan reads "Production bypasses `core.py`. It uses the legacy
    multiplicative `devig` AND `model.Grid`". The de-vig was a real defect and
    is fixed. THE GRID IS NOT, and routing it through the core would be a
    REGRESSION:
    * `core.dixon_coles_grid` -> `{(home, away): p}`, 2-D, full time only.
    * `oracle_indep_model.Grid` -> 4-D (1Hh, 1Ha, 2Hh, 2Aa) joint carrying
      `.ft` / `.h1` / `.h2` / `.htft` marginals.
    * Production prices HT/FT markets off `grid.htft`
      (`oracle_indep_markets.py:392`). core's grid has no `.htft`, so the swap
      raises `AttributeError` on that path.
    * It would also turn nothing green: the frozen parity contract covers seven
      FULL-TIME markets only (1X2, Double Chance, Draw No Bet, GG/NG, Handicap,
      Home O/U, Over/Under). Half-time sits outside parity scope entirely.
    Left alone deliberately, and pinned by
    `test_bug8_the_grid_deliberately_stays_on_the_legacy_half_split_grid` so the
    next reader to see "production bypasses core.py" does not "finish the job".
  - **Numerical finding from that review.** The two grids' FULL-TIME marginals
    agree to ~2e-6 (0.0002pp) but are NOT bit-identical, because
    `oracle_indep_model.poisson_pmf` renormalises each half over its own
    truncated range while `core.poisson_pmf` does not. Four orders of magnitude
    under the 0.5pp parity tolerance and far too small to price anything, but
    it does mean production's full-time grid was never numerically identical to
    the core's. Recorded rather than silently tolerated.
- 2026-10-04 (engine-merge **P1**, §1.4 bugs 4, 5, 6, 7, 9). Each written
  as a **red test first** in `test_fixes_devig.py` and watched fail. Together
  these are the "model reads fields it does not understand" cluster — five
  places where the engine read a plausible number that was not the one the plan
  intended. 31 fix tests now, 8 for these five bugs.
  - **bug 4 — "xG source divides by 2.65"** (`model.py` :337-338). `xgf_h` and
    `xga_a` are PER-TEAM rates, so their product is per-team; dividing by
    `LEAGUE_MU` (a MATCH total) halved it. Observed red: `xG source 0.8151 !=
    per-team 1.6302`. This source carries the TOP weight (0.30), so halving the
    most-trusted input made the engine systematically pessimistic about scoring
    on EVERY fixture with xG. New named constant `PER_TEAM_MU = LEAGUE_MU / 2`
    so the factor of two is documented rather than rediscovered.
  - **bug 5 — "season-goals source hardcodes n=8"** (`model.py` :322-325). The
    shrinkage count was the literal 8 for both sides while the sidecar carries
    its own `n` (which can be 1), so a single game was believed at eight games'
    strength — the plan's 2-6 scoreline yielding lambda 3.6. `n` is now read
    per side; an absent `n` yields 0 (full shrinkage to the league prior) rather
    than a fabricated 8 or the other side's count.
  - **bug 6 — "standings divide by min(played)"** (`model.py` :357-361). Two
    defects. (a) Standing totals are CUMULATIVE, so dividing BOTH teams' totals
    by `min(played)` inflated the longer-running team — 45 in 30 read as 45/6 =
    7.50 goals/game. (b) `(num(x) or 0)` turned a MISSING total into a genuine
    zero, so a team with unrecorded goals conceded was read as conceding none:
    the best defensive record in the league, invented from absent data. Each
    team is now divided by its own `played`, and a missing total drops the
    source instead of fabricating it.
  - **bug 7 — H2H** (`model.py` :158, :179-181). Three defects in one function.
    (a) Goals were read unoriented, so a team's average reported as the SUM of
    its home and away rates; now oriented on the per-meeting `home_team` via a
    new `ours` parameter, and only when BOTH named sides are ours.
    (b) home/away/draw counts were never tallied, so `draw_regime` always saw
    0% H2H draws — a draw-heavy rivalry and a never-drawn one looked identical.
    Now returns `n_home`/`n_away`/`n_draw`/`draw_rate` (including on the empty
    early-return, so a caller cannot mistake an absent key for a real 0).
    (c) `datetime.now()` made recency depend on WHEN the engine ran, breaking
    `--now` replays; `now` is now injected. Both call sites pass `ours`.
  - **bug 9 — "cards per team are halved"** (`model.py` :652). `per_team`
    divided each team's OWN per-game average by the number of TEAMS, halving
    it, while `lam_total` stayed the correct sum — so the two fields
    contradicted each other by exactly 2x on every fixture with disciplinary
    data. The even split of `CARDS_MU` is retained for the no-evidence case,
    which is the one place dividing by 2 is right.
  - `model` and `signals` hashes recalculated above. `markets` and `run`
    unchanged since the previous entry.
- 2026-10-04 (engine-merge **P6/P7 modules**, new files, not yet wired — wiring is P8).
  `audit` (pre-ship row-level fail-CLOSED quarantine: price drift > 5pp, kickoff passed or
  <10 min lead, unmapped market, Under leak, duplicate fixture; infrastructure errors fail
  OPEN; ported from `tools/oracle_audit/board_gate.py`, which was deleted in P10 (settle_daily / reliability_curves / fit_rho now use tools/settlement); previously
  settle_daily / reliability_curves / fit_rho still import it) and `analyst` (Opus
  KEEP/DOWNGRADE/VETO stage via `claude -p`, cited-key validation, tree-kill timeout,
  per-pick cache, replay mode, injected-news clause, `analyst-v2` prompt). An independent
  adversarial review found 9 defects across the first drafts (wrong-side drift pass,
  int catalogue keys mass-quarantine, dead kickoff buffer, whole-packet evidence cite,
  ...); all fixed with tests before commit.
- 2026-10-04 (engine-merge **P3/P4/P5 modules**, new files, not yet wired — wiring is P8).
  `gates_protocol` (DQS, VL-1..10, nullMap, plausibility), `gates_policy`
  (G1-G7 with G1 vs the market's OWN fair, Under ban, S5, O1-O3, news, regime/GEM,
  slate sanity), `pivot` (full AH ladder -1.5..+1.5, same-line de-vig, push-aware
  EV), `selection` (Selection v3 tracks + C'/X' gate/veto/rank + Supported tier),
  `staking`, `report` (slate report keys + selection adapter), `doctrine` and
  `shadow_fields` (reachable TS layers ported). Shared candidate contract is
  documented in `selection.py`: `p_ship` = P(win | no push), comparable to
  `q_fair`; `p_push` is separate. An independent adversarial review found 12
  defects across the first drafts (pivot/selection key mismatch, p_ship meaning,
  S2 ignoring direction, G6 dead, detect_regime KeyError on real data...); all
  fixed with tests before commit. `evidence.py`: standings block now needs
  >=4 games per side.
- 2026-10-04 (engine-merge **P2**, anchor + evidence). Two NEW modules, no
  existing file touched.
  * `anchor.py` — market-as-prior blend (`pBlend = (1-w)*q + w*p`, w <= 0.40,
    side-family sample damping) and the continuous lambda-anchor weight
    `0.5*K/(n+K)` (no n<6 cliff). Ports TS ~6185-6314 / ~1665-1680.
  * `evidence.py` — direction-aware C'/X' tally, ONE vote per data block (8
    blocks), real xG only, H2H oriented by per-meeting home_team, a
    `greenFlagScore` that exists before any ranking can read it. Replaces the
    per-fixture, directionless, string-deduplicated TS count.
- 2026-10-04 (engine-merge **P3/P4/P5 modules**, new files, not yet wired — wiring is P8).
- 2026-10-04 (engine-merge **P1**, §1.4 bugs 1 + 2). Both were written as
  **red tests first** in `test_fixes_devig.py` (9 tests) and watched fail.
  - **bug 1 — "AH is never priced"** (`markets.py` :196, :222-227, :318-324).
    Markets 16 / 66 / 88 read the handicap from `spec["total"]` (the GOALS
    line), but the sidecar carries it in `hcp` as `home:away`. So `line` was
    None for every AH market and the pricer returned None — the market was
    silently UNPRICED, which is worse than mispriced: a wrong price looks like
    a finding, while a missing one leaves no trace at all. New `_ah_line()`
    reads `hcp` and falls back to `total` if a sidecar ever carries it there.
  - **bug 2 — "HNB/ANB fairs are wrong"** (`run.py` :381-386). Both no-bet
    legs used `h + a` as the denominator, pricing a no-bet market as though
    the draw and the loss were the same outcome. A no-bet bet PUSHES on the
    draw, so the home leg is h/(h+d) and the away leg is a/(d+a). The two
    errors push value in OPPOSITE directions (home under-priced ~8pp, away
    over-priced ~12pp on a 40/25/35 grid), so this could manufacture edge on
    either side. `price_goal_market` already computed these correctly from the
    model grid (`markets.py` :204-212) — the inline block was overriding the
    correct value with the wrong one. The block is now extracted as
    `derived_fair()` so the tests call PRODUCTION code rather than restating
    the arithmetic; the bug survived precisely because no test did.
  - `markets` and `run` hashes recalculated above. `model` is untouched.
- 2026-10-03 (engine-merge **P1**, foundation — SCOPE WIDENED by the P0
  reachability pass, `docs/PORT_REACHABILITY_2026-10-03.md`): two new ports,
  neither of which was in the plan's P1 row:
  * `rank_market.py` — TS `rankMarket` (`oracleBetMarketEngine.ts` :2510), the
    A-E ranking framework. The plan §4.1 listed it as NOT PORTED ("patterns
    trap-ranking"); it is REACHABLE and load-bearing, because
    `runOracleBetMarketEngine` :9414-:9418 computes the TOP-LEVEL
    `verdictSummary.confidence` from `top.overallScore`. Also carries
    `confidence_of`, so the one live reader of the score is pinned by a test,
    and `parse_strong_bar`, which reads the committed
    `docs/strong_bar_calibration.json` (85 / **0.85**) rather than the
    hard-coded 85 / 0.65 fallback — the calibrated `prob_gt` is the strict half
    of the STRONG conjunction, so using the fallback would over-label STRONG
    picks by a wide margin.
  * `manual_method_layer.py` — TS `classifyFixture` (`manualMethodLayer.ts`
    :94). Plan §4.1 listed it as NOT PORTED; it ships `methodTag` /
    `methodPick` / `methodConfidence` on EVERY row plus again in
    `fixtureReports`. Its `methodTag` is also read at :10218 and :9799, but
    BOTH of those live inside `selectLumpedSlate` (:9923), which
    `ORACLE_SELECTION_V3=on` never reaches — so this is an OUTPUT obligation,
    not a selection gate. Recorded here because a future phase that revives
    `selectLumpedSlate` must also port that gate.
  * Both are placed at **P1, not P4**: P1 is where the candidate object is first
    built, so a wrong port surfaces in golden replay instead of silently at
    cutover. `contract/slate.schema.json` gains the nine row keys these and the
    two shadow modules produce as DECLARED-OPTIONAL properties (P0's doc found
    them entirely undeclared, so a board could drop `overallScore` and still
    validate while the confidence field read nothing). Optional, not required,
    because the 2026-10-02 TS golden snapshot is the authority on required-ness.
  * `test_rank_and_manual_method.py` — 61 tests. `test_manifest.py` widened to
    lock the two new ports. No pre-existing module's hash changes: P1 adds two
    modules and declares nine schema keys; it moves no pricing logic.
- 2026-10-03 (engine-merge **P0**, contract + seam scaffold): new `contract.py`
  — the Python half of the shared TS↔Python contract. It loads
  `contract/slate.schema.json` and `contract/market_types.json` (both GENERATED
  by `packages/engine/src/marketsV3/marketTypes.ts` and locked by
  `packages/engine/test/marketTypesContract.test.ts`) and exposes
  `validate_slate`, `market_label`, `is_under_market`, `contract_version`.
  Also new: `test_slate_contract.py` (the pytest mirror of
  `packages/runtime/test/slateContract.test.ts`), `port_reachability.py`
  (resolves the real call sites of every plan §4.1 "not ported" candidate — it
  found FOUR of them are reachable, see `docs/PORT_REACHABILITY_2026-10-03.md`),
  and `snapshot_ts_slate.py` (writes the committed golden key map
  `docs/evidence/golden/2026-10-02/ts_slate_keys.json`).
  No existing module's hash changes: P0 adds a contract, it does not move any
  pricing logic. `requirements.txt` gains `jsonschema` — `contract.py` REFUSES
  to validate (and therefore to ship) a slate without it, because a missing
  dependency must never read as a pass.
- 2026-10-02 (overhaul P4/T1+E5): new `core.py` — the canonical Python
  probability core (Poisson grid, de-vig power + Shin, market margin, the
  calibration shrink) extracted so `oracle_indep_run.py` and the TS engine
  price the SAME numbers; `test_core_parity.py` pins the cross-language
  contract against `docs/evidence/golden/2026-10-02/parity_cases.json`.
  `run:` recalculated because E5 re-expressed the calibration shrink as
  `p_s = q + SHRINK_ALPHA*(p - q)` — shrunk toward the DE-VIGGED MARKET
  probability `q` rather than toward 0.5. The old form
  `p_s = 0.5 + (p - 0.5)*0.40` shrank every probability toward a coin flip
  regardless of what the market actually believed, so a 0.80 model reading on a
  0.73 market became 0.66 instead of 0.765 — i.e. it threw away the one piece of
  information the price already carried. `SHRINK_ALPHA` stays an UNCALIBRATED
  midpoint, documented as such, and is not tuned to satisfy a test.
- 2026-10-02 (overhaul P0/G1): `--sidecar <path>` (frozen capture, .gz-aware)
  + `--now <iso>` on `oracle_indep_run`, so the engine replays the committed
  2026-10-02 golden deterministically; new `golden.py` loader mirrors
  `packages/runtime/src/goldenReplay.ts` (same path/date/clock constants).
- 2026-10-01 (flip-on): crown default support→ev (explicit support rollback);
  ORACLE_DRAW_VALUE tri-state (default on) with Draw selection wiring in
  _gate_notes + drawValueMode on the digest/fixtureDigest; drawValue computed
  once per fixture and reused.
- 2026-10-01: overall_score on ledger rows (audit-6); EV-primary crown behind
  ORACLE_CROWN_OBJECTIVE + band/gain scales + AH title (Phase 1.1-1.4); rho
  stamp + shippable predicate/filter (Phase 1.5/1.7); drawValue shadow +
  draw_regime() generalization (Phase 4.1/4.4); per-league rho plumbing.
- 2026-10-06 (python-evidence-ports: DC12 relax + totals push; `model`,
  `run`(oracle_indep_run), `staking`, `run`(run.py) hashes move).
  Pre-existing tree state recorded: `core.fit_market_lambdas` (Phase 2 market
  lambda base), `estimate_lambdas(markets=)` + `ORACLE_LAMBDA_BASE`, the
  `run.analyze_all` memo-key fix, and the `candidates` lam_dc_h threading all
  landed without manifest updates — this entry refreshes every stale hash at
  once rather than attributing each to its unlanded phase.
  - **DC12 relax (`oracle_indep_run._dc12_case`)**: thresholds parameterized
    (`DC12_DRAW_P_MAX=0.25`, `DC12_GAP_MIN=0.30`, `DC12_FORM_DIFF_MIN=4` +
    `ORACLE_DC12_*` env overrides); `ORACLE_DC12_RELAX=off|shadow|on`
    (default off = byte-identical, proven over a 55k-combo grid; shadow tags
    `[shadow-would-pass]`; on admits under relaxed bars). New
    `test_dc12_relax.py` (13 tests).
  - **Totals push (`staking.is_push_capable_market`)**: whole/quarter totals
    (over20/under20/…/over175/…) now push-capable like AH; half lines never
    push. `ship_ev`/`push_prob_from_ev`/`stake_pct_v3` needed no edits (already
    market-generic). New `test_totals_push.py` (38 tests).
  - **lam_dc_h verified wired** (model→candidates→evidence→doctrine A12);
    new `test_lamdc_verify.py` (4 tests), zero production edits.
  - **Calibration report-only**: new `calibration_report.py`
    (`build_calibration_panel`, min_rows=30, never applied to stakes) + 5
    tests. Owner rule 8 untouched.
- 2026-10-06 (rebase onto `origin/main` past PR #179 market-anchored merge;
  `model`, `oracle_indep_run`, `pivot`, `staking`, `candidates`, `run.py`
  hashes move). Main is the reviewed successor everywhere it overlaps:
  - `model.py`: main's `_apply_market_base` tilt machinery kept; the older
    `resolve_lambda_base`/`apply_lambda_base` (nested) removed with its
    `LAMBDA_BASE_*`/`LAMBDA_TILT_*` constants and `n_tilt` block. `run.py`
    keeps main's `flags_key` memo (covers BASE+CALIBRATION+DIVERGENCE).
  - `oracle_indep_run.py`: main's Phase-4 lambda diagnostics
    (`lambdaBase`/`lamMarket`/`lamStats`/`tiltPct`/`fitResidual`/
    `lambdaFitError`) kept; `lam_dc_h` model entry dropped — main removed
    the `dc_home_lambda` producer, so the import would have been a
    `NameError` at module load. `candidates` still threads
    `model.get("lam_dc_h")` (None-safe; doctrine abstains without it), and
    `test_lamdc_verify.py` still passes (drives `score_candidate` directly).
  - `core.py`/`anchor.py`/`test_fixes_p1_followup.py` and the five add/add
    files (`backtest`, `xg_source`, `test_backtest`, `test_market_lambdas`,
    `test_proxy_xg`): taken from main (reviewed successors; e.g. the TS
    proxy-prefix parity gap is closed there).
  - Surviving own work, verified below: DC12 relax (default off),
    totals push, dualKey shadow wiring, calibration report-only.

- 2026-10-11 (orchestrator): `audit.py` 73bd2f7d28c27f34 — the board audit's label Under check now exempts "Both Halves Under 1.5 - No" (an Over-type claim; it had quarantined 4 STRONG picks on 10-09). `slate_calibration.py` — §16.4 recalibration fit made symmetric (a ≡ 0) so recalibrated complements sum to 1 (Over L + Under L had come to ≈1.031).
- 2026-10-11 (orchestrator): `gates_policy.py` 599be14d1c4aaa0e — Both Halves Under 1.5 No label match accepts the board's dash-less spelling (it quarantined 3 STRONG picks in the 10-11 dry run).
- 2026-10-12 (§17, METHOD_VERSION 2026-10-12.1): `run.py` 55240f18ddfd1d9a — `engineMeta.method` also stamps the §17.2 per-class shrink weights (`shrink`) and the §17.3 `slips_meta` (normative only), and the run log prints the shrink line. Unguarded files changed in the same item: `directive_select.py` (p_vote / p_val split, class A, GOALS/GOALRICH at slips.*.max_legs (39), goal markets exempt from the per-type cap, slips_meta), `directive_audit.py` (p_val re-derivation, veto on p_vote, normative GOALS/GOALRICH limit + goal-market type-cap exemption in the CAP trim), `slate_calibration.py` (`shrink_to_market`).
- 2026-10-12 (§18 + §19, METHOD_VERSION 2026-10-12.2): `run.py` 7b187e77bf7494d3 — passes the slate `date` to `run_method` (seed of the §18 RANDOM slip draw). Unguarded files in the same item: new `directive_slips.py` (eleven slips, DC12 screen, Draw vote, slips_meta, memberships); `directive_select.py` (§18/§19 switches, slip-pool scoring below the single-pick floor, Draw group, DC12 uncapped, identity votes, K_m goal preference + lowest odds, EV gate off for picks, kappa fit, goal-rich Over floor 1.10, K_f fair before edge, `board`); `slate_calibration.py` (identity interim, `widen`/`fit_kappa`); `market_scorer.py` (slip-only Total Over 0.5 row, `odds_floor`); `directive_audit.py` (LEG trace + §18.1 caps for the eleven slips, Draw re-derivation in TIER, EV check honours `ev_gate_applies`).
- 2026-10-12 (owner decisions under 2026-10-12.2): no guarded hash moves. `directive_slips.py`/`directive_select.py`/`directive_audit.py` — §18.1 exempt legs are outside the per-type count (neither blocked nor consuming the 12), the AH slip is exempt (`slips.ah.uncapped`); §19.7 single-pick edge gate and p floor read `p_vote` (`edge` = p_vote − fair, `edge_val` = p_val − fair, `gate_on`), audit EDGE/TIER follow.
- 2026-10-12 (§20, METHOD_VERSION 2026-10-12.3): no guarded hash moves. New `corners_slip.py` (twelfth slip CORNERS "Corners Only": Recent5 / SeasonTable corner groups, Poisson Over for total / home / away corner lines, corners-rich eligibility, one leg per fixture by most green groups then lowest odds, <= 39). `directive_slips.py` (`ELEVEN_KINDS`, CORNERS description, CORNERS uncapped per type); `directive_select.py` (`corners_slip` switch, per-record `corners` block, `slips["CORNERS"]`, `method.corners_slip`); `directive_audit.py` (§20.11 CORNERS LEG trace re-derived from the sidecar). Reference profile unchanged (`reference_profile.corners_slip` = false).
- 2026-10-12 (review F7, drift guard between engine and verifier): no guarded hash moves (`directive_select.py` and `tools/oracle_verify/method.py` are unguarded). `directive_select.is_goal_market` also accepts the `book_as` market name `Goal Bounds*` and `gb_*` ids (spec 17.3 lists Goal Bounds as goal markets; `cap_walk` passes `book_as`), a no-op on current data because a Goal Bounds booking's `market_id` is its O/U row (5.5); the verifier's `GOALRICH_OVER_IDS` is now derived from `gates.goalrich_over_markets` in `contract/method_params.json` (the engine already did). The two sides still share no code (`test_ci_lock_20261009.py`).
- 2026-10-12 (§19.8, METHOD_VERSION 2026-10-12.4): no guarded hash moves. `directive_select.display_stake` takes the pick's `ev_gate` and returns 0 when it is below `gates.ev_min` (the pick stays on the board and in slips; reference profile has `ev_gate` None, unchanged). The verifier re-derives no stake, so only its `VERIFIER_METHOD_VERSION` moves.
- 2026-10-15 (queue sweep): `run.py` e87fde3d741db495 - stamps result["priceIntegrityMode"]/result["nullMapMode"] from ORACLE_PRICE_INTEGRITY/ORACLE_TAIL_XG_GUARD via new _tri_state() (house law: missing/unrecognised -> shadow, same names the TS hosts read). Census-only: nothing on the Python path consumes the modes for selection (audit.py enforces its own stale-price rules). Proof: new test_g_live_flip.py (golden shadow-vs-on replay ships identical boards, modes honest).
- 2026-10-17 (§23.12, METHOD_VERSION 2026-10-17.1, PR C WS7/WS8): `analyst.py` 76ab2c081859a6ff (soft `context` block, analyst-v4). Unguarded files: `source_families.py` (SeasonVenue normalised by mu*hfa, ShotsProxy with opponent defence + hfa, direct league mu, league over/under prior, venue PPG for Table without the home constant, season half-split, npxG pair, new Context signals, `availability_side`, `independent_sources`, `wiring` gate for the reference profile); `market_sop.py` (D3 season rows: tighten-only, window rate bars, beyond-window weighting, flat shape ignored; bad-weather vote recorded only); `market_scorer.py` (Season + SeasonVenue count once for candidate_min_applicable); `corners_slip.py` (E4); `directive_select.py` (`wire`, dq mu/availability parity, `data_reach` + census); `analyst.py` (`soft_context`, analyst-v4). Verifier mirrors in `tools/oracle_verify/{method,sop,slips20}.py`.
- 2026-10-17 (§23.12 WS8 follow-ups, METHOD_VERSION 2026-10-17.1, PR C): `analyst.py` 7085a727f8eb3a04 (header line above moved from 76ab2c081859a6ff) - `soft_context` league block also carries `btts_matches` (the sample behind `btts_rate`), the discipline block reads `yellowred_avg` / `penalties_against_avg` instead of the never-populated `fouls_avg`, `_xg_flagged` docstring names the advanced xg keys that reach the analyst whole. `run.py` b9546bc52a012525 - new `_stamp_odds_open` (D9: a re-run of a date copies the earlier `method_<date>.json` candidate's `odds_open`, else `odds`, never overwriting; a first run stamps nothing). Unguarded files in the same item: `source_families.py` (`COVERAGE_REASONS` / `coverage_reason`: statscoverage flags explicitly False become `; data quality: ...` on not-applicable family reasons, normative only; `drop_stale_recent` also ages `recentMatchDetails_long`); `corners_slip.py` (`Recent10` corner group via `recent10_rows`, `GROUPS`, weight `corners.slip.recent10_weight`); `method_params.py` (REQUIRED_PATHS for the new key). Verifier mirrors: `tools/oracle_verify/{method,slips20}.py` (`aux["na_reasons"]`, `hygiene_event`, `Recent10`). Settlement: `tools/settlement/learning.py` (`odds_open`, `movement` from it).
- 2026-10-17 (PR C final review, METHOD_VERSION 2026-10-17.1): `analyst.py` 85c630d9d1c96752 (header line moved again) - `validate_verdict` coerces a VETO/DOWNGRADE whose evidence is all under `context.` to KEEP (soft context may only support; prompt says so), `_xg_flagged` forwards the scraper xg keys BY NAME (an explicit key tuple instead of a whole-dict spread). `run.py 42baea160ad1d282` - `_stamp_odds_open` now keeps an append-only per-date store `odds_open_<date>.json` (first write wins, atomic_io, seeded once from an existing method file) instead of reading only the previous method file. Unguarded: `scrape_fixtures._parse_recent_match_details_long` skips the newest 5 matches (`matches[5:30]`, Recent10 = matches 6-15, independent of Recent5); `tools/settlement/learning.py` leaves `movement` null without an engine-stamped `odds_open`. Verifier mirror: `slips20.corner_groups` comment only.
- 2026-10-18 (§23.14a automatic EV-gate flip, METHOD_VERSION 2026-10-19.1 unchanged): no guarded hash moves. Unguarded: new `ev_gate_flip.py` (criterion, hysteresis bars, read-time decision); `directive_select.ev_gate_decision` (+ `census/method.ev_gate_source_reasons`, `ev_gate_flip_mode`); `selection_score.calibration_approved` follows the gate. Settlement: new `gate_flip_backtest.py`, `fit_method_state` stamps `ev_gate_flip`, `learning.py` rows carry `p_vote`. Verifier mirror: new `oracle_verify/ev_gate_flip.py`, `method.ev_gate_on_vote` / `data.resolve_profile` / `selection_score.calibration_approved`.
- 2026-10-18 (audit fixes, METHOD_VERSION 2026-10-19.1): `analyst.py` 5844de0ac226e7ca (header line moved again) - `_side_vals` now passes booleans through (`confirmed_xi`, `missing_top_scorer` reached the analyst as nothing before), and the `soft_context` league block also carries `goals_p1_avg` / `goals_p2_avg` (first/second-half league goal averages, previously scraped and read by nothing). Unguarded files in the same item: `source_families.py` (SeasonVenue and ShotsProxy shrink toward the venue mean `mu*hfa`, so the home edge survives small samples), `market_sop.py` (BTTS-No uses the mirrored No rule: failed-to-score and opponent clean-sheet rates >= 0.6), `selection_score.py` (push-aware EV and growth; calibrated `c` used only when the flag AND a Benter fit exist), `market_scorer.py` / `count_slip.py` / `specials.py` / `corners_slip.py` (shadow-market fixes). Verifier mirrors in `tools/oracle_verify/`.
- 2026-10-18 (§23.15, METHOD_VERSION 2026-10-19.2, Under 3.5 / 4.5 low-scoring gate): no guarded hash moves. Unguarded: `market_sop.py` (new `LOW_ENV` screen for `ou_u35`/`ou_u45`: market fair >= `sop.under_env.fair_min` AND Season + Recent5 family totals <= `sop.under_env.family_total_max`, missing family fails; `screen(..., families=)`), `market_scorer.py` (passes the fixture's families to the screen), `directive_select.py` (`rank_R`: Under gap cap `gates.under_gap_max`, no goal-rich priority for Unders; `census.under_env`), `method_params.py` (REQUIRED_PATHS). Verifier mirrors: `oracle_verify/{sop,method,slips7,selection_score}.py`. Renderer: `LOW_ENV` plain text. New `tools/under_env_backtest.py` reproduces the §23.15 evidence table.
- 2026-10-19 (merge of origin/main into feature/under-low-scoring-gate, METHOD_VERSION 2026-10-19.2): `analyst.py` 28c60dd677defa4e (header line moved again) - the audit change (booleans reach the analyst; league half-goal averages in `soft_context`) merged with main's unavailable-reason change (the Opus review now says why it was unavailable). No behaviour change beyond the two.
- 2026-10-18 (auto-gates, no METHOD_VERSION change): no guarded hash moves. Unguarded: `selection_score.py` (`decide()` single rule, strict numeric/`approved is True` checks, `ORACLE_SELECTION_AUTO_FLIP` kill switch), new `market_promotion.py` (machine-written `method_state.market_promotion` overlay: shadow contract families -> live after re-checking the `markets_promotion` bar; `ORACLE_MARKET_AUTO_PROMOTE` kill switch), `market_scorer.py` / `directive_slips.py` (`_market_status` and `_shadow_ids` read the overlay), `directive_select.py` (`MP.configure`). Verifier mirrors: `tools/oracle_verify/{selection_score,market_promotion,slips7,method}.py`. Writer + audit: `tools/settlement/{auto_gates,fit_method_state}.py` -> `.tmp/learning/auto_gates.jsonl`.

- 2026-10-22 (CP-1, WP-1b audit gate + WP-3 downgrade provenance): `audit.py` 7a4a8933dbc1331c — the pre-ship gate now audits EVERY pick, not the subset whose market happened to resolve (2026-10-22 board: checked 3 -> 5, passed 5, failed 0). `analyst.py` 1d38ca5e407370bc — `apply_verdicts` records `stakeFactor: 0.5` on the row and in the `downgraded` census entry, so the half stake the plan applies is traceable to the verdict that caused it; no probability, price, gate or selection weight moved. Unguarded in the same item: `directive_select.py` c04fd41d188b963e — `CONTRACT_TYPE` gains the allowed ids the table was missing (`btts_no`, the Under complements the two-way de-vig needs, the 0.5/1.5 team ladders, `bh_o05`, the `*_or_over25_no` books) and `count_contract_type` DERIVES the §23.13 count/specials contract types from the id in the spelling `grading._count_line` parses, so `sot_ou_o95` and `cor_t_u95` no longer resolve to None (both had been quarantined `unmapped_market` and removed from a five-pick board). `test_audit_gate.py` asserts one representative id per family in `allowed_markets.prefixes`. `test_directive_select.py` was red on main from 2026-10-21: its "retired / banned market" example was `dnb_h`, which the owner activation put inside `allowed_markets.ids`; the example is now Correct Score and the contract is asserted directly.

- 2026-10-22 (owner-audit remediation R1-R10): `report.py` b8a980efe4882cf8 - `_contract_safe_rows` re-checks the rows the report is about to ship against `allowed_markets` (R10), so a market the contract cannot name cannot reach the page even if a selector regression let it into the board; `boardPolicyCensus.contractDropped` records the count (0 on the 2026-10-22 rebuild). `run.py` 5bf90fe5071ef4a1 - the run summary prints the two census numbers the audit asked for (`unmapped_market` R8, `under_leg_banned` R9) beside the existing STRONG/SUPPORTED/NO_BET counts, so the guards are visible in the log and not only in the artifact. Unguarded engine files changed in the same item: new `recommendations.py` (R1 `fit_phi` / `cap_unfitted_edges`, R2 `goal_gap` / `xg_total_from_sidecar`, R5 `why_codes`, R7 `normalise_event_id`), `directive_select.py` (R1 cap in `_settle` + `edge_capped_from`, R8 `unmapped_guard`, R9 `under_leg_guard`), `directive_slips.py` (defect 3: `DS.specials_sample` reads `corners.groups.Recent5`; defect 4: the xG slip drops Under legs, applies the `xg_backed` band from `contract/method_params.json`, ranks by EV), `report.py` also carries defect 3's priced-vs-qualified sentence. No METHOD_VERSION change: no probability, price or selection weight moved. Verifier mirrors in `tools/oracle_verify/`; the page in `packages/runtime/scripts/render_directive.py`.


- 2026-10-23 (review of the rebuilt set, METHOD_VERSION unchanged): `report.py` 6c202be47118d490 - `assemble_slate` takes `analyst_unreviewed` and stamps `engineMeta.analystUnreviewed` (additionalProperties:true, so both validators accept it); `run.py` 0565f18e2726ea3e - the run warns when a shipped slip leg has no analyst verdict, and passes the count to the slate. Unguarded in the same item: `directive_select.py` - §7.6 step 10 rebuilds the slips after the review, so the analyst pass now repeats over the rebuilt set while it keeps naming legs no verdict covers (`REVIEW_PASSES = 2`; prior legs are cache hits), verdicts accumulate across passes, and what is still unanswered is reported as `analyst.unreviewed`/`analyst.passes`; `market_scorer.py` - `fh_o05` joins `HALF_MARKET_IDS` (WP1 §4.8 row 33: its settlement reads the F grid), which is the one id the engine had not taken from the verifier. No METHOD_VERSION change and no threshold moved: the recal-class change is a rule the method document already states.
- 2026-10-24 (market coverage ledger, METHOD_VERSION unchanged): `candidates` a3aac0f01cff80df - `market_fair` routes to the new `market_ladder.py` (`f575032cd4eb1118`) ONLY when a market does not partition (`sum 1/o > 1.15`) and its rungs are monotone, and then prices in ratio-to-cumulative form; two-way, 1X2 (Shin) and dc-trio take the previous path unchanged, so no reference number moves. One nested ladder identifies ratios and not levels, so the returned value is a conditional share and NOT `P(>= N)`; ladder legs therefore carry `margin_source: ratio-only` and card settlement may not read them until an anchor is wired (a two-way `3+`/`not 3+` complement from the same book, or the model). Live census of the 10-23 sidecar: 5,043 cumulative markets, all card ladders (800054, 800060-800065), booksums 2.287-3.278. Unguarded files in the same item: new `market_ladder.py` (`detect_ladder`, `ladder_rungs`, `fair_cumulative`, `ladder_fair`, `PARTITION_BOOKSUM_MAX`); `directive_select.py` `0495272a244b3770` - instrumentation only, `under_leg_banned_by_family` splits the daily 2,162 banned Under legs by family (goals / team_totals / halves / corners / cards / other) deriving each family from the type's own tokens rather than a hand table, and is ADDITIVE: `under_leg_banned` and `under_leg_types` stay byte-identical; pivot counters at the one site that builds `ch["pivot"]` (line 1256). No gate value, probability, price or selection weight moved. Gates that live outside this manifest: `test_market_contract_gates.py` (shippable subset of gradeable and modelled, quantity injectivity over (quantity, scope, line, side), named+unnamed == outcomes, per-group sums == totals; the four union types shippable with no quantity axis are pinned by name so the exemption cannot grow) and `test_build_market_census.py` (16 tests over the frozen schema), plus `test_market_fair_ladder.py` (15) and `test_under_census.py` (16). 166 tests green across the seven files.

- 2026-10-24 (SOT/shots split, coverage line, ladder anchor, dead-type dispositions; METHOD_VERSION unchanged): `market_map.py` 804ca72a62ac990f - SportyBet id 900393 "Shots on TARGET Over/Under" now maps to `sot_*` and id 900394 "Shots" to `shots_*`, where both shared one word. Line sets measured off the pinned 2026-10-23 archive, not remembered: 900393 prices 3.5-13.5 (144 instances / 288 outcomes), 900394 prices 19.5-32.5 (148 / 296) while the contract carries 19.5-30.5, so 31.5 and 32.5 come back as stated `no_contract_type` refusals rather than a widened contract. `run.py` 9005e7d8cd070f07 - `market_coverage()` prints the plan §1b item 7 coverage line on every run and returns it in the result dict; it reads the SCRAPE census, because the candidate census's `uncomputableTotal` is 0 on a slate with 4,743 real refusals, and every failure path (no file, half-written file, shape mismatch) prints `coverage: census unavailable (<reason>)` instead of raising or printing a flattering zero. Neither file moves a probability, a price, a gate or a selection weight: the census over the pinned archive reports shippable types 92 before and after. Unguarded files in the same item: `claims.py` 18c3cb1f157f691d - `shots_*` and `sot_*` are refused with the one reason `shots_on_target`, so neither prefix may borrow the other's settlement meaning (Gismo exposes `shotsontarget` but no claim exists yet: this is a missing claim, not a missing stat); `market_ladder.py` 1f6be87f8af3e4cb - `ladder_levels()` lifts the deepest-rung refusal ONLY when a two-way complement in the same book anchors the ladder's absolute scale, and the algebra (`T_i = T_{i+1} / (1 - q_i)` shallower, `T_{i+1} = T_i * (1 - q_i)` deeper) is proved by a round trip that recovers a known distribution to 1e-9; `ladder_fair` marks the difference with `marginSource: "ladder-anchored"` versus `"ladder-cumulative"`, so a share can never be read as a probability. Measured limit: the card ladders 800054/800063/800064/800065 are one-sided `N+` books with no complement anywhere in the feed, so card settlement stays blocked on a model anchor (Q8-A) and this change does not pretend otherwise. New generated artefacts and gates, all reproducible in a clean checkout: `contract/market_gates.json` (the four gate sets, dead and the violations block folded from the committed census sample by `tools/build_market_census.py --emit-gates`, checked by `--check-gates` in CI, which the +46-type contract change proved by failing before the artefact was re-emitted), `tools/oracle_engine/dead_type_dispositions.json` (75 dead types, 19 with recoverable coverage, generated by `tools/build_dead_type_dispositions.py`), and the channel spec closed at 237 contract types (was 191: +22 `sot_*`, +24 `shots_*` at 19.5-30.5). Evidence: `docs/evidence/{E7_RECONCILIATION,DEAD_TYPES}_2026-10-24.md`.


- 2026-10-24 (corners/team-total coverage recovery + Under-audit artefact + census
  quantity fix; METHOD_VERSION unchanged): `market_map.py` 8ec5a2e0e712e067 - three
  line/id holes closed INSIDE the existing 237-type contract; no type was added,
  renamed or widened in `contract/market_types.json` (that file is generated from
  TypeScript and is not this module's to edit). Ids 900300 / 900301 (Home / Away
  Team Total Corners) had no branch at all and now map to the contract's
  `corners_{home,away}_over_{1_5..6_5}` Over set; `_TEAM_LINES` now admits 2.5 /
  3.5 so ids 19 / 20 can name `team_{home,away}_over{25,35}`; `_CORNER_LINES`
  spans 5.5-12.5 so id 166 can name `corners_over_6_5` and `corners_over_12_5`.
  Every Under leg of those books, and every line the contract carries no word
  for, keeps the exact refusal string it already had (`total=<line>`) rather
  than a new one. Measured recovery and the residual refusal list live in
  `docs/evidence/CORNERS_COVERAGE_2026-10-24.md` and are pinned by
  `test_corners_coverage.py`. `run.py` 001656d11f803595 - plan §2.1's Under
  audit: `--under-audit` writes a per-leg artefact through the new unguarded
  `under_audit.py` 107513d9ee10c5e3, which reads the counters that
  `directive_select.py` 2e83a60586a371db already maintains
  (`under_leg_banned_by_family`, the pivot counters at `ch["pivot"]`) and is OFF
  by default, so a run without the flag is byte-identical and no gate value,
  probability, price or selection weight moved. `tools/build_market_census.py`
  (outside this manifest) gains `QUANTITY_BY_STEM`: `claims.py`
  18c3cb1f157f691d refuses `shots_*` and `sot_*` with ONE reason
  (`shots_on_target`), so the census filed the true total-shots ladder (id
  900394) under `quantity "sot"` -- the ledger restating the alias it exists to
  break. The type's own stem now wins over the shared refusal and `scope` stays
  null; pinned by
  `test_build_market_census.py::test_shots_ladder_is_not_filed_as_shots_on_target`.
  New evidence: `docs/evidence/{CORNERS_COVERAGE,Q8A_ANCHOR_STATUS,
  PHASE0_OBSERVABILITY,PYTEST_TIMING,REVIEW_9423772B}_2026-10-24.md`. 569 tests
  green across fourteen `tools/oracle_engine` files plus this manifest.

- 2026-10-26 (fixture-intelligence intake, METHOD_VERSION unchanged, ALL FLAGS OFF):
  `report.py` fee9a17b2c4f487a — `intel_section` renders the sidecar block's own coverage
  count, sources and support table when a fixture carries one, and returns None (no key)
  when it does not, so a pre-intel slate keeps exactly the keys it had. `analyst.py`
  73c778667c8590bc — `build_stats_packet` adds `intel.*` keys only when a block exists, so
  a verdict citing `intel.support.<id>` resolves against the packet or is dropped by the
  existing unknown-key rule; the analyst stays veto-only. `candidates.py`
  19529cc7ca9fed71 — `_attach_intel` publishes the block and stamps `intelSupport` /
  `intelContradicted` on the REPORT path, only for markets the evidence speaks to, and
  only while `intel.enabled` is true (see the review row below for why that gate is not
  decoration). New guarded modules, registered in `test_manifest.NAMES` in this commit:
  `intel_contract.py` 2cbf538b01d61597 (parse/validate/hash; a malformed block is `None`,
  never a raise) and `intel_alignment.py` 9d76386a8473bec9 (§4.4 driver table → `a/b/c`,
  support, contradicted; neutral scores 0, a partial alignment cannot veto). Unguarded
  files in the same item: `directive_select.py` — `intelSupport` appended LAST in `k_f`,
  the §4.5 rule applied to the pick, `intelVerdict` names the decision;
  `tools/fixture_intel/` — new package (registry, Tier-A matrix, one-call panel,
  confirm-fetch, fill-only atomic merge, orchestrator + CLI). No gate value, probability,
  price or selection weight moved: `intel.enabled=false`, `gate="off"`, `rank="off"`.
  Proof: `test_intel_absent_is_noop` (4) plus the inert selection pins, 206 passed in
  361.7 s.

- 2026-10-26 (fixture-intelligence review pass, second row, ALL FLAGS STILL OFF):
  `candidates.py` c021463dc2b8032e → 19529cc7ca9fed71 → 86b6d87d85a2569f, and
  `directive_select.py` 576b30e52591c988 JOINS the lock (it was outside `NAMES`, so the
  file that owns the whole §4.5 rule was the one file a silent edit could move without a
  manifest failure). Six defects found by review, all of them in the "shipped inert"
  claim itself:
  (a) `_attach_intel` published the block while `intel.enabled` was false, which put
      `intel.support.*` in the analyst packet and let the reviewer cite it — a SELECTION
      change with every switch down. The master flag now gates the whole function, and
      `test_intel_report.py::test_a_block_publishes_nothing_while_the_master_flag_is_down`
      pins it.
  (b) the tier downgrade rode `enabled` alone, so Phase 3 (`rank=tiebreak`) would have
      shipped Phase-4 behaviour and its "≤2 picks change" acceptance could never have been
      met. `intelWeak` is now stamped only when `intel.gate = on`.
  (c) the §4.5 rows were approximated: `contradicted` excluded unconditionally (a looser
      rule than row 4's `support ≥ support(pick) + switch_delta`), and `_intel_verdict`
      named SWITCH for any contradicted market in the pool while row 1 (`INTEL_NA`) was
      unreachable. The rule is now applied to the PICK, rows 1-6 are each pinned by a test
      in `test_intel_verdict.py`, and row 5 vetoes the fixture (`reason
      INTEL_CONTRADICTION`) when nothing clears the delta. `_live_intel` also drops a block
      past its own TTL at the point it enters the run (§5.2), against the run clock, so a
      stale block can never veto.
  (d) the intake stamped ``"enabled": false`` INTO every block it wrote, and
      ``parse_intel`` refuses such a block while the merge was plain fill-only — so those
      dead blocks were un-replaceable. Flipping ``intel.enabled`` and re-running the
      intake would have printed "merged, exit 0" and changed nothing. The key is no longer
      written (a cache must not record a runtime switch), a dead/partial block is now
      refillable, and the audit row carries ``mergeFilled`` / ``mergeReplaced`` /
      ``mergeSkipped`` so a merge that latched nothing cannot look healthy.
  (e) ``_stamp_intel`` wrote ``intelSupport: None`` and ``k_f`` turned it into ``-1.0``,
      i.e. a market the matrix never spoke to ranked BELOW one it scored 0.0 — the
      imputation §4.3 forbids. The key is now written only when support exists, and the
      tie-break component is ``(1, support)`` / ``(0, 0.0)``: it states whether evidence
      exists instead of inventing a number for silence. The bias that creates (absence can
      lose a tie) is named in `docs/evidence/fixture_intel/PHASE_STATUS.md` for Phase 3's
      acceptance to measure.
  (f) the report path never applied the TTL and always published ``stale: false``
      (``intel_summary`` needs ``now`` to measure an age), so the card and the analyst
      packet offered evidence the selection path had already dropped. ``build_fixture``
      now passes the run clock into ``_attach_intel``.
  `directive_select.py` is now IN `NAMES` (see above), and `test_manifest.py` parses the
  canonical ``- <short>: <digest>`` lines instead of substring-matching the document, so a
  hash pasted into prose can no longer satisfy the lock. Still no flag flipped, no cron
  row, no paid call.


