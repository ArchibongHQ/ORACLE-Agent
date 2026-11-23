/** [2026-10-03 P0 — engine-merge contract] THE market vocabulary, as ONE array.
 *
 *  WHY THIS FILE EXISTS. Until now `MarketType` was a hand-written union of
 *  150 string literals buried at line ~1849 of the 11.9k-line
 *  `oracleBetMarketEngine.ts`, and the ONLY runtime enumeration of it was
 *  `Object.keys(MARKET_LABELS)` — a `Record<MarketType, string>` that proved
 *  exhaustiveness at COMPILE time but gave the Python engine (the future
 *  decider, plan §2 "One Python engine") nothing it could read. The merge needs
 *  a machine-readable market list on BOTH sides: the Python `contract.py`
 *  maps a SportyBet market id + specifier onto one of these types, and a
 *  mismatch has to be a test failure, not a silent typo.
 *
 *  Plain English: this is the single list of every market the system knows how
 *  to price. One list, read by TypeScript AND by Python, so the two can never
 *  disagree about what a market is called.
 *
 *  LAW ENFORCED HERE, NOT BY CONVENTION: `MARKET_TYPE_CLASS` is a
 *  `Record<MarketType, MarketTypeClass>`, so TypeScript FAILS THE BUILD when a
 *  member is added to `MARKET_TYPES` without being classified. That is the
 *  difference between "we remembered to add the label" and "the compiler
 *  refused to let us forget".
 *
 *  ORDER IS LOAD-BEARING FOR NOTHING but must stay stable:
 *  `test/marketTypesContract.test.ts` regenerates `contract/market_types.json`
 *  from this array and fails when the committed file differs, so reordering the
 *  array is a visible contract change, not a no-op diff.
 *
 *  The per-member comments inside the array are the ORIGINAL union's comments,
 *  moved verbatim — the doctrine history (which owner ruling created a type,
 *  which bug forced a ladder rung) lives here now, not in a union that can no
 *  longer be enumerated.
 */
export const MARKET_TYPES = [
  "over05",
  "over15",
  "over175",
  "over25",
  "over225",
  "over275",
  "over325",
  "over35",
  "over45",
  "under15",
  "under175",
  "under225",
  "under25",
  "under275",
  "under325",
  "under35",
  "team_home_over05",
  "team_home_over15",
  "team_away_over05",
  "team_away_over15",
  "team_home_over25",
  "team_home_over35",
  "team_away_over25",
  "team_away_over35",
  "home_either_half",
  "away_either_half",
  "home_or_over25",
  "away_or_over25",
  "home_or_under25",
  "away_or_under25",
  "home_to_qualify",
  "away_to_qualify",
  "htft_home_home",
  "htft_draw_home",
  "htft_draw_draw",
  "htft_away_away",
  "htft_draw_away",
  "fh_over05",
  "fh_under05",
  "fh_over15",
  "fh_under15",
  "fh_over25",
  "fh_under25",
  "sh_over05",
  "sh_under05",
  "sh_over15",
  "sh_under15",
  "sh_over25",
  "sh_under25",
  "ah_home_minus025",
  "ah_home_minus05",
  "ah_home_minus075",
  "ah_home_minus1",
  "ah_home_minus15",
  "ah_away_plus025",
  "ah_away_plus05",
  "ah_away_plus075",
  "ah_away_plus1",
  "ah_away_plus15",
  "over10",
  "under10",
  "under05",
  "over20",
  "under20",
  "over30",
  "under30",
  "over40",
  "under40",
  "under45",
  "ah_home_minus2",
  "ah_home_minus25",
  "ah_home_minus3",
  "ah_home_minus35",
  "ah_away_plus2",
  "ah_away_plus25",
  "ah_away_plus3",
  "ah_away_plus35",
  "ah_away_minus025",
  "ah_away_minus05",
  "ah_away_minus075",
  "ah_away_minus1",
  "ah_away_minus15",
  "ah_away_minus2",
  "ah_away_minus25",
  "ah_away_minus3",
  "ah_away_minus35",
  "ah_home_plus025",
  "ah_home_plus05",
  "ah_home_plus075",
  "ah_home_plus1",
  "ah_home_plus15",
  "ah_home_plus2",
  // [2026-09-26 FIX — AH ladder asymmetry] The home-plus ladder stopped at +2.0
  // while every other AH ladder reached ±3.5, so `ahType` had to map Home
  // (+2.25/+3.0/+3.5) onto `ah_home_plus2` — storing THREE different real book
  // lines under ONE market type (last-scanned wins) and de-vigging the
  // away-minus tails against a price for a different event. Measured: those
  // pairs summed to 0.8656–0.9916 instead of 1.0. Found by the complement
  // invariant in test/engineInvariants.test.ts.
  "ah_home_plus25",
  "ah_home_plus3",
  "ah_home_plus35",
  // [2026-10-07 — AH ±2.5 admitted] The digit code is "250" (x100), because
  // "25" is already the 2.25 QUARTER line. Evidence: the 2026-10-06 run
  // shipped AH Home (+2.5) and the settlement ledger could not grade it.
  "ah_home_minus250",
  "ah_home_plus250",
  "ah_away_minus250",
  "ah_away_plus250",
  "sh_dc_1x",
  "sh_dc_12",
  "sh_dc_x2",
  "dc1x_and_over25",
  "dc12_and_over25",
  "dcx2_and_over25",
  "team_home_under05",
  "team_home_under15",
  "team_away_under05",
  "team_away_under15",
  "btts_yes",
  "btts_no",
  "dc_1x",
  "dc_12",
  "dc_x2",
  "dnb_home",
  "dnb_away",
  // [2026-09-06 — P1.3 corners wiring, owner confluence directive] Match-total
  // corner lines (SportyBet "Corners - Over/Under", specifier total=X.5, live
  // catalogue 7.5-12.5). Over legs only enter the DELIVERY pool (owner-locked
  // rule ② — no Under ever ships); the under types exist for the
  // CATALOGUE_COMPLEMENT de-vig pair (the vig-free reference the EV pipeline
  // needs), never as candidates.
  "corners_over_5_5",
  "corners_over_6_5",
  "corners_over_7_5",
  "corners_over_8_5",
  "corners_over_9_5",
  "corners_over_10_5",
  "corners_over_11_5",
  "corners_over_12_5",
  "corners_home_over_1_5",
  "corners_home_over_2_5",
  "corners_home_over_3_5",
  "corners_home_over_4_5",
  "corners_home_over_5_5",
  "corners_home_over_6_5",
  "corners_away_over_1_5",
  "corners_away_over_2_5",
  "corners_away_over_3_5",
  "corners_away_over_4_5",
  "corners_away_over_5_5",
  "corners_away_over_6_5",
  "corners_under_7_5",
  "corners_under_8_5",
  "corners_under_9_5",
  "corners_under_10_5",
  "corners_under_11_5",
  // [2026-10-24 D3 — the twenty `shots_*` 4.5-13.5 types DELETED] This block
  // used to carry both legs of all ten shots-on-target lines from 4.5 to 13.5,
  // under a prefix that reads as total shots — the naming defect that made
  // SportyBet id 900393 (shots on target) and id 900394 (shots) one word. After
  // the SOT / shots split NOTHING produced them: their `label`s were byte for
  // byte the `sot_*` labels below, so the contract carried two words for one
  // quantity, and `tools/oracle_engine/dead_type_dispositions.json` already
  // classified all twenty `cause: superseded, disposition: delete`. (The exact
  // twenty are the deleted names in this file's git history; they are
  // deliberately not reprinted here, so that "no source reference survives"
  // stays a grep anyone can run.)
  //
  // REPLAY CONSEQUENCE, stated rather than hidden: a stored historical
  // shots-over-7.5 row no longer resolves to a MarketType. Nothing true is
  // lost — those rows were priced off the SOT mean while wearing a total-shots
  // name, so their stored history was already wrong — but a replay over old
  // slates must now read those names as UNKNOWN TYPE, not as an accidental
  // deletion. Anyone rebuilding that history must re-derive it from the
  // `sot_*` ladder.
  //
  // The real TOTAL-SHOTS ladder keeps the prefix — `shots_*` at 19.5-32.5
  // (id 900394), a different quantity on a different ladder, further below.
  // [2026-10-23 SOT / shots separation] `sot_*` is SHOTS ON TARGET — SportyBet
  // id 900393 "Shots on Target Over/Under". The lines below are what that id
  // actually prices, MEASURED off the pinned 2026-10-23 scrape — 347 events,
  // 144 market instances / 288 outcome instances, every line 3.5-13.5 — NOT a
  // remembered ladder. MARKET instances per line, and because each listing
  // quotes both legs the outcome instances are exactly double:
  //   market  3.5:2 4.5:7 5.5:12 6.5:12 7.5:20 8.5:22 9.5:20 10.5:16 11.5:16
  //           12.5:12 13.5:5            → 144 market instances
  //   outcome 3.5:4 4.5:14 5.5:24 6.5:24 7.5:40 8.5:44 9.5:40 10.5:32 11.5:32
  //           12.5:24 13.5:10           → 288 outcome instances
  // [D14 fix] The first of those two lists used to be labelled "outcome
  // instances" while summing to 144, i.e. it counted markets; both lists were
  // then RECOMPUTED from the file rather than the label being swapped onto
  // stale numbers. The 3.5 rung is real — 2 markets / 4 outcomes — which is why
  // the engine's SOT line table starts at 3.5 and not 4.5.
  //
  // Why this prefix and not a new invention: the rest of the Python engine
  // already names the shots-on-target count `sot`
  // (`directive_select._COUNT_FAMILY["sot_ou"]`, `count_slip._OU_STATS`), and
  // `count_contract_type("sot_ou_o95")` already derives `sot_over_9_5` — a
  // string that resolved to no contract type until this block existed.
  "sot_over_3_5",
  "sot_over_4_5",
  "sot_over_5_5",
  "sot_over_6_5",
  "sot_over_7_5",
  "sot_over_8_5",
  "sot_over_9_5",
  "sot_over_10_5",
  "sot_over_11_5",
  "sot_over_12_5",
  "sot_over_13_5",
  "sot_under_3_5",
  "sot_under_4_5",
  "sot_under_5_5",
  "sot_under_6_5",
  "sot_under_7_5",
  "sot_under_8_5",
  "sot_under_9_5",
  "sot_under_10_5",
  "sot_under_11_5",
  "sot_under_12_5",
  "sot_under_13_5",
  // [2026-10-23 SOT / shots separation] `shots_*` at the lines id 900394
  // "Shots Over/Under" actually prices: a DIFFERENT quantity (total shots, not
  // shots on target), on a DIFFERENT ladder. Measured on the same pinned
  // archive: 148 market instances / 296 outcome instances, lines 19.5-32.5,
  // instances per line 19.5:1 20.5:2 21.5:5 22.5:9 23.5:11 24.5:14 25.5:17
  // 26.5:18 27.5:20 28.5:16 29.5:13 30.5:11 31.5:8 32.5:3.
  //
  // [2026-10-24 — the 31.5/32.5 rungs CLOSED] The contract used to stop at
  // 30.5 while the feed quoted fourteen lines, so the two rungs above it were
  // refused BY NAME: 11 market instances and 22 outcome instances per slate,
  // about a thirteenth of what id 900394 prices, with no vocabulary to hold
  // them. The ladder now covers the whole measured set, 19.5-32.5. WHY THAT IS
  // NOT A SILENT WIDENING: the card ladder's `2+`/`8+` refusal exists because
  // those descs are a DIFFERENT event shape (an `N+` on an integer count) and
  // because the plan fixes that family's admitted range, whereas 31.5 and 32.5
  // are ordinary half-lines of the same measured ladder whose only reason for
  // exclusion was that the ladder's ceiling had been copied from the plan rather
  // than read off the feed. The numbers above were re-measured from
  // `.tmp/fixtures/sportybet_2026-10-23.json` (347 events) before widening, and
  // that file is the one this block quotes.
  "shots_over_19_5",
  "shots_over_20_5",
  "shots_over_21_5",
  "shots_over_22_5",
  "shots_over_23_5",
  "shots_over_24_5",
  "shots_over_25_5",
  "shots_over_26_5",
  "shots_over_27_5",
  "shots_over_28_5",
  "shots_over_29_5",
  "shots_over_30_5",
  "shots_over_31_5",
  "shots_over_32_5",
  "shots_under_19_5",
  "shots_under_20_5",
  "shots_under_21_5",
  "shots_under_22_5",
  "shots_under_23_5",
  "shots_under_24_5",
  "shots_under_25_5",
  "shots_under_26_5",
  "shots_under_27_5",
  "shots_under_28_5",
  "shots_under_29_5",
  "shots_under_30_5",
  "shots_under_31_5",
  "shots_under_32_5",
  // [2026-10-07 — WS3 §3c cards contract] Match-total card lines (SportyBet
  // id 800063 "Match Cards", outcome descs `3+` … `9+`, i.e. "N or more cards",
  // which on an integer count is the half line N-0.5 — `4+` IS Over 3.5). The
  // pricer already existed (`oracle_indep_markets.price_card_market`) but the
  // types were not in the contract, so a priced card leg could never become a
  // candidate (audit A10).
  //
  // WHY BOTH DIRECTIONS EXIST WHEN THE FEED ONLY QUOTES `N+`: same reason as the
  // corners block above — the Over types are the candidates, and the Under types
  // are the vig-free complement the de-vig pair needs. Owner rule ② (Under never
  // ships) is enforced off `underLeg` below.
  //
  // WHY THEY STILL NEVER SHIP: no result source in this repo carries a card
  // count (`tools/settle_daily.py::FixtureResult` has `corners` and
  // `shots_on_target` but no `cards`; the gismo match-result document carries
  // `corners` on 28/30 captured matches and no card key at all). The Python
  // side therefore stamps `UNSETTLEABLE_MARKET` on every card leg — a mapped,
  // priced, claimable market that the tally cannot grade, which is exactly the
  // state "do not ship what the tally cannot grade" is meant to catch.
  "cards_over_2_5",
  "cards_over_3_5",
  "cards_over_4_5",
  "cards_over_5_5",
  "cards_over_6_5",
  "cards_under_2_5",
  "cards_under_3_5",
  "cards_under_4_5",
  "cards_under_5_5",
  "cards_under_6_5",
  // [2026-09-08 — owner allowed-markets] "Both Halves Under 1.5" (SportyBet
  // id 59, Yes/No outcomes). The NO leg (≥1 half with 2+ goals) is the
  // admissible goals-side form; Yes exists for the de-vig complement.
  "bh_under15_yes",
  "bh_under15_no",
  // [2026-09-08 — owner allowed-markets] "Goal Bounds" team-goals bands
  // ("Goal Bounds - Away", outcome "1-3+"). Side-markets — governed by the
  // side-data gate like DNB/AH.
  "gb_home_0_1",
  "gb_home_1_3",
  "gb_home_2_4",
  "gb_home_3_5",
  "gb_away_0_1",
  "gb_away_1_3",
  "gb_away_2_4",
  "gb_away_3_5",
  // [2026-10-09 W8 / D9] MATCH-level Goal Bounds (SportyBet id 450001, feed bands
  // "3-5+" and "2-5+" -- both open-ended: 3 or more / 2 or more total goals). They
  // settle on the full-time total exactly like Over 2.5 / Over 1.5, but are a
  // separate book with its own price, so they are their own types rather than
  // aliases of over25/over15.
  "gb_match_3_5",
  "gb_match_2_5",
  "gb_match_1_5",
  "gb_home_2_3",
  "gb_away_2_3",
  "gb_home_3",
  "gb_away_3",
  // [2026-10-09 W8 / D9] Second-half Draw (SportyBet id 83 "2nd Half - 1X2",
  // Draw outcome): the 2nd-half goals (FT minus HT) are level.
  "sh_draw",
  "match_result",
  "match_result_draw",
  // [2026-11-23 PR 5] Family-level tokens the Python HFPTS engine emits when no exact
  // type exists (tools/hfpts_selection_engine.py `_fam_token`); registered so the
  // contract warning goes away. Neutral side: one token spans home and away legs.
  "sfpt_goal_bounds",
  "sfpt_team_goals",
  "sfpt_clean_sheet_win_to_nil",
  "sfpt_win_either_half",
  "sfpt_excluded_goals",
  "sfpt_halves_specials",
  "sfpt_fh_sh_result_btts",
  "sfpt_1x2",
  "sfpt_double_chance",
  "sfpt_dnb_no_bet",
  "sfpt_asian_handicap",
  "sfpt_btts",
  "sfpt_first_goal",
  "sfpt_fh_sh_goals",
  "sfpt_fh_sh_team_goals",
  "sfpt_goals_o_u",
  "sfpt_multigoals",
  "sfpt_result_goals_combos",
  "sfpt_1up",
  "sfpt_corners_total",
  "sfpt_team_corners",
  "sfpt_corner_handicap",
] as const;

/** The market-type union, DERIVED from the array — one source of truth.
 *  Adding a market is now "add a string above", and every classification below
 *  is forced to follow by the compiler. */
export type MarketType = (typeof MARKET_TYPES)[number];

/** The same vocabulary as a runtime Set, for O(1) membership checks on the
 *  scanner hot path (a scanned catalogue leg is either a known type or it is
 *  unmapped — the two are very different facts to a report). */
export const MARKET_TYPE_SET: ReadonlySet<string> = new Set<string>(MARKET_TYPES);

/** [2026-10-03 P0] Which side a market backs, per the §4.3 tally's
 *  direction-aware design. `neutral` = the market makes no side claim (totals,
 *  BTTS, corners), so it can never be contradicted by a side signal.
 *
 *  Plain English: does this bet say "the home team will do well", "the away
 *  team will do well", or "it doesn't matter who wins"? The tally needs that
 *  answer per market before it can vote. */
export type MarketSide = "home" | "away" | "neutral";

/** [2026-10-03 P0] The coarse delivery family. This is the grouping the slips,
 *  the ACCA per-family cap and the Python `contract.py` mapping all read, so it
 *  is part of the contract rather than a private detail. */
export type MarketBucket =
  | "totals"
  | "team-totals"
  | "fh-totals"
  | "sh-totals"
  | "btts"
  | "side"
  | "asian-handicap"
  | "insurance"
  | "or-side"
  | "dc-combo"
  | "sh-double-chance"
  | "goal-bounds"
  | "both-halves"
  | "result"
  | "physical";

/** [2026-10-03 P0] The per-type classification both engines read. `label` is
 *  the human string; `side` and `bucket` drive the tally and the slips;
 *  `underLeg` is the Under ban's machine-readable form (owner rule ②: no Under
 *  goals row ever ships — the Under types exist as the de-vig complement
 *  partner, and an Under signal is PIVOTED to the handicap ladder, never
 *  discarded).
 *
 *  `varianceBand` is the DISPLAY band family: "low" = a Low-Variance Matrix
 *  member (`LOW_VARIANCE_TYPES`, the structural high-probability family African
 *  books price tightly), "med" otherwise. The live per-ROW band is still
 *  computed by `varianceBandFor` from odds + sample depth; this field is the
 *  market-type-level prior, so Python can label a row before it has priced
 *  anything. */
export interface MarketTypeClass {
  label: string;
  side: MarketSide;
  bucket: MarketBucket;
  varianceBand: "low" | "med";
  /** The market carries an Under leg. Such a row may never SHIP as itself. */
  underLeg: boolean;
}

/** [2026-10-03 P0] The classification table both engines read, and the source
 *  `MARKET_LABELS` is now derived from. Its `Record<MarketType, …>`
 *  annotation is the EXHAUSTIVENESS LAW: adding a member to `MARKET_TYPES`
 *  without classifying it here is a BUILD ERROR, not a review comment. That is
 *  the difference between "we remembered to add the label" and "the compiler
 *  refused to let us forget" — the failure mode this replaces was a type that
 *  existed, priced, and shipped with no label and no family (the
 *  `home_or_under25` 0.8180-event-at-0.99 incident, 2026-09-26).
 *
 *  `label` is the HUMAN string and is byte-identical to the labels that shipped
 *  on every board to date (extracted mechanically from the old
 *  `MARKET_LABELS` literal, not retyped).
 *
 *  `underLeg` is derived from `isUnderDesc` — the SAME family-agnostic regex
 *  the Under ban enforces at every choke point — so a label the ban would
 *  strip is exactly a label flagged here. It is deliberately not a
 *  `startsWith("under")` prefix test, which would miss "Home or Under 2.5",
 *  "Both Halves Under 1.5 - Yes" and "SH Under 1.5". */
export const MARKET_TYPE_CLASS: Record<MarketType, MarketTypeClass> = {
  over05: {
    label: "Over 0.5 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: false,
  },
  over15: {
    label: "Over 1.5 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "low",
    underLeg: false,
  },
  over175: {
    label: "Over 1.75 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: false,
  },
  over25: {
    label: "Over 2.5 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: false,
  },
  over225: {
    label: "Over 2.25 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: false,
  },
  over275: {
    label: "Over 2.75 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: false,
  },
  over325: {
    label: "Over 3.25 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: false,
  },
  over35: {
    label: "Over 3.5 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: false,
  },
  over45: {
    label: "Over 4.5 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: false,
  },
  under15: {
    label: "Under 1.5 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: true,
  },
  under175: {
    label: "Under 1.75 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: true,
  },
  under225: {
    label: "Under 2.25 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: true,
  },
  under25: {
    label: "Under 2.5 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: true,
  },
  under275: {
    label: "Under 2.75 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: true,
  },
  under325: {
    label: "Under 3.25 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: true,
  },
  under35: {
    label: "Under 3.5 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: true,
  },
  team_home_over05: {
    label: "Home Over 0.5",
    side: "home",
    bucket: "team-totals",
    varianceBand: "low",
    underLeg: false,
  },
  team_home_over15: {
    label: "Home Over 1.5",
    side: "home",
    bucket: "team-totals",
    varianceBand: "med",
    underLeg: false,
  },
  team_away_over05: {
    label: "Away Over 0.5",
    side: "away",
    bucket: "team-totals",
    varianceBand: "low",
    underLeg: false,
  },
  team_away_over15: {
    label: "Away Over 1.5",
    side: "away",
    bucket: "team-totals",
    varianceBand: "med",
    underLeg: false,
  },
  team_home_over25: {
    label: "Home Over 2.5",
    side: "home",
    bucket: "team-totals",
    varianceBand: "med",
    underLeg: false,
  },
  team_home_over35: {
    label: "Home Over 3.5",
    side: "home",
    bucket: "team-totals",
    varianceBand: "med",
    underLeg: false,
  },
  team_away_over25: {
    label: "Away Over 2.5",
    side: "away",
    bucket: "team-totals",
    varianceBand: "med",
    underLeg: false,
  },
  team_away_over35: {
    label: "Away Over 3.5",
    side: "away",
    bucket: "team-totals",
    varianceBand: "med",
    underLeg: false,
  },
  home_either_half: {
    label: "Home Win Either Half",
    side: "home",
    bucket: "side",
    varianceBand: "low",
    underLeg: false,
  },
  away_either_half: {
    label: "Away Win Either Half",
    side: "away",
    bucket: "side",
    varianceBand: "low",
    underLeg: false,
  },
  home_or_over25: {
    label: "Home or Over 2.5",
    side: "home",
    bucket: "or-side",
    varianceBand: "med",
    underLeg: false,
  },
  away_or_over25: {
    label: "Away or Over 2.5",
    side: "away",
    bucket: "or-side",
    varianceBand: "med",
    underLeg: false,
  },
  home_or_under25: {
    label: "Home or Under 2.5",
    side: "home",
    bucket: "or-side",
    varianceBand: "med",
    underLeg: true,
  },
  away_or_under25: {
    label: "Away or Under 2.5",
    side: "away",
    bucket: "or-side",
    varianceBand: "med",
    underLeg: true,
  },
  home_to_qualify: {
    label: "Home To Qualify",
    side: "home",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  away_to_qualify: {
    label: "Away To Qualify",
    side: "away",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  htft_home_home: {
    label: "HT/FT Home/Home",
    side: "home",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  htft_draw_home: {
    label: "HT/FT Draw/Home",
    side: "home",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  htft_draw_draw: {
    label: "HT/FT Draw/Draw",
    side: "neutral",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  htft_away_away: {
    label: "HT/FT Away/Away",
    side: "away",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  htft_draw_away: {
    label: "HT/FT Draw/Away",
    side: "away",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  fh_over05: {
    label: "FH Over 0.5",
    side: "neutral",
    bucket: "fh-totals",
    varianceBand: "med",
    underLeg: false,
  },
  fh_under05: {
    label: "FH Under 0.5",
    side: "neutral",
    bucket: "fh-totals",
    varianceBand: "med",
    underLeg: true,
  },
  fh_over15: {
    label: "FH Over 1.5",
    side: "neutral",
    bucket: "fh-totals",
    varianceBand: "med",
    underLeg: false,
  },
  fh_under15: {
    label: "FH Under 1.5",
    side: "neutral",
    bucket: "fh-totals",
    varianceBand: "med",
    underLeg: true,
  },
  fh_over25: {
    label: "FH Over 2.5",
    side: "neutral",
    bucket: "fh-totals",
    varianceBand: "med",
    underLeg: false,
  },
  fh_under25: {
    label: "FH Under 2.5",
    side: "neutral",
    bucket: "fh-totals",
    varianceBand: "med",
    underLeg: true,
  },
  sh_over05: {
    label: "SH Over 0.5",
    side: "neutral",
    bucket: "sh-totals",
    varianceBand: "med",
    underLeg: false,
  },
  sh_under05: {
    label: "SH Under 0.5",
    side: "neutral",
    bucket: "sh-totals",
    varianceBand: "med",
    underLeg: true,
  },
  sh_over15: {
    label: "SH Over 1.5",
    side: "neutral",
    bucket: "sh-totals",
    varianceBand: "med",
    underLeg: false,
  },
  sh_under15: {
    label: "SH Under 1.5",
    side: "neutral",
    bucket: "sh-totals",
    varianceBand: "med",
    underLeg: true,
  },
  sh_over25: {
    label: "SH Over 2.5",
    side: "neutral",
    bucket: "sh-totals",
    varianceBand: "med",
    underLeg: false,
  },
  sh_under25: {
    label: "SH Under 2.5",
    side: "neutral",
    bucket: "sh-totals",
    varianceBand: "med",
    underLeg: true,
  },
  ah_home_minus025: {
    label: "AH Home -0.25",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_minus05: {
    label: "AH Home -0.5",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_minus075: {
    label: "AH Home -0.75",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_minus1: {
    label: "AH Home -1.0",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_minus15: {
    label: "AH Home -1.5",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_plus025: {
    label: "AH Away +0.25",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_plus05: {
    label: "AH Away +0.5",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_plus075: {
    label: "AH Away +0.75",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_plus1: {
    label: "AH Away +1.0",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_plus15: {
    label: "AH Away +1.5",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  over10: {
    label: "Over 1 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: false,
  },
  under10: {
    label: "Under 1 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: true,
  },
  under05: {
    label: "Under 0.5 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: true,
  },
  over20: {
    label: "Over 2.0 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: false,
  },
  under20: {
    label: "Under 2.0 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: true,
  },
  over30: {
    label: "Over 3.0 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: false,
  },
  under30: {
    label: "Under 3.0 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: true,
  },
  over40: {
    label: "Over 4.0 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: false,
  },
  under40: {
    label: "Under 4.0 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: true,
  },
  under45: {
    label: "Under 4.5 Goals",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: true,
  },
  ah_home_minus2: {
    label: "AH Home -2.0",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_minus25: {
    label: "AH Home -2.25",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_minus3: {
    label: "AH Home -3.0",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_minus35: {
    label: "AH Home -3.5",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_plus2: {
    label: "AH Away +2.0",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_plus25: {
    label: "AH Away +2.25",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_plus3: {
    label: "AH Away +3.0",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_plus35: {
    label: "AH Away +3.5",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_minus025: {
    label: "AH Away -0.25",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_minus05: {
    label: "AH Away -0.5",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_minus075: {
    label: "AH Away -0.75",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_minus1: {
    label: "AH Away -1.0",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_minus15: {
    label: "AH Away -1.5",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_minus2: {
    label: "AH Away -2.0",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_minus25: {
    label: "AH Away -2.25",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_minus3: {
    label: "AH Away -3.0",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_minus35: {
    label: "AH Away -3.5",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_plus025: {
    label: "AH Home +0.25",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_plus05: {
    label: "AH Home +0.5",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_plus075: {
    label: "AH Home +0.75",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_plus1: {
    label: "AH Home +1.0",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_plus15: {
    label: "AH Home +1.5",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_plus2: {
    label: "AH Home +2.0",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_plus25: {
    label: "AH Home +2.25",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_plus3: {
    label: "AH Home +3.0",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_plus35: {
    label: "AH Home +3.5",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_minus250: {
    label: "AH Home -2.5",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_home_plus250: {
    label: "AH Home +2.5",
    side: "home",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_minus250: {
    label: "AH Away -2.5",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  ah_away_plus250: {
    label: "AH Away +2.5",
    side: "away",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  sh_dc_1x: {
    label: "2nd Half DC Home or Draw",
    side: "home",
    bucket: "sh-double-chance",
    varianceBand: "low",
    underLeg: false,
  },
  sh_dc_12: {
    label: "2nd Half DC Home or Away",
    side: "neutral",
    bucket: "sh-double-chance",
    varianceBand: "low",
    underLeg: false,
  },
  sh_dc_x2: {
    label: "2nd Half DC Draw or Away",
    side: "away",
    bucket: "sh-double-chance",
    varianceBand: "low",
    underLeg: false,
  },
  dc1x_and_over25: {
    label: "Home/Draw & Over 2.5",
    side: "home",
    bucket: "dc-combo",
    varianceBand: "med",
    underLeg: false,
  },
  dc12_and_over25: {
    label: "Home/Away & Over 2.5",
    side: "neutral",
    bucket: "dc-combo",
    varianceBand: "med",
    underLeg: false,
  },
  dcx2_and_over25: {
    label: "Draw/Away & Over 2.5",
    side: "away",
    bucket: "dc-combo",
    varianceBand: "med",
    underLeg: false,
  },
  team_home_under05: {
    label: "Home Under 0.5 Goals",
    side: "home",
    bucket: "team-totals",
    varianceBand: "med",
    underLeg: true,
  },
  team_home_under15: {
    label: "Home Under 1.5 Goals",
    side: "home",
    bucket: "team-totals",
    varianceBand: "med",
    underLeg: true,
  },
  team_away_under05: {
    label: "Away Under 0.5 Goals",
    side: "away",
    bucket: "team-totals",
    varianceBand: "med",
    underLeg: true,
  },
  team_away_under15: {
    label: "Away Under 1.5 Goals",
    side: "away",
    bucket: "team-totals",
    varianceBand: "med",
    underLeg: true,
  },
  btts_yes: {
    label: "BTTS Yes",
    side: "neutral",
    bucket: "btts",
    varianceBand: "med",
    underLeg: false,
  },
  btts_no: {
    label: "BTTS No",
    side: "neutral",
    bucket: "btts",
    varianceBand: "low",
    underLeg: false,
  },
  dc_1x: {
    label: "Double Chance 1X",
    side: "home",
    bucket: "insurance",
    varianceBand: "low",
    underLeg: false,
  },
  dc_12: {
    label: "Double Chance 12",
    side: "neutral",
    bucket: "insurance",
    varianceBand: "low",
    underLeg: false,
  },
  dc_x2: {
    label: "Double Chance X2",
    side: "away",
    bucket: "insurance",
    varianceBand: "low",
    underLeg: false,
  },
  dnb_home: {
    label: "DNB Home",
    side: "home",
    bucket: "insurance",
    varianceBand: "low",
    underLeg: false,
  },
  dnb_away: {
    label: "DNB Away",
    side: "away",
    bucket: "insurance",
    varianceBand: "low",
    underLeg: false,
  },
  corners_over_5_5: {
    label: "Total Corners Over 5.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_over_6_5: {
    label: "Total Corners Over 6.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_over_7_5: {
    label: "Total Corners Over 7.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_over_8_5: {
    label: "Total Corners Over 8.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_over_9_5: {
    label: "Total Corners Over 9.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_over_10_5: {
    label: "Total Corners Over 10.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_over_11_5: {
    label: "Total Corners Over 11.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_over_12_5: {
    label: "Total Corners Over 12.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_home_over_1_5: {
    label: "Home Corners Over 1.5",
    side: "home",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_home_over_2_5: {
    label: "Home Corners Over 2.5",
    side: "home",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_home_over_3_5: {
    label: "Home Corners Over 3.5",
    side: "home",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_home_over_4_5: {
    label: "Home Corners Over 4.5",
    side: "home",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_home_over_5_5: {
    label: "Home Corners Over 5.5",
    side: "home",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_home_over_6_5: {
    label: "Home Corners Over 6.5",
    side: "home",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_away_over_1_5: {
    label: "Away Corners Over 1.5",
    side: "away",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_away_over_2_5: {
    label: "Away Corners Over 2.5",
    side: "away",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_away_over_3_5: {
    label: "Away Corners Over 3.5",
    side: "away",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_away_over_4_5: {
    label: "Away Corners Over 4.5",
    side: "away",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_away_over_5_5: {
    label: "Away Corners Over 5.5",
    side: "away",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_away_over_6_5: {
    label: "Away Corners Over 6.5",
    side: "away",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  corners_under_7_5: {
    label: "Total Corners Under 7.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  corners_under_8_5: {
    label: "Total Corners Under 8.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  corners_under_9_5: {
    label: "Total Corners Under 9.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  corners_under_10_5: {
    label: "Total Corners Under 10.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  corners_under_11_5: {
    label: "Total Corners Under 11.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  // [2026-10-07 — WS3 §3c] Match-total cards. Shape copied from the corners
  // block above on purpose: same `physical` bucket, same `neutral` side (a card
  // total belongs to neither team), same `med` variance band, and `underLeg`
  // derived from the label by the same `isUnderDesc` predicate the corners
  // entries obey — see the union-array comment for why the Under legs exist when
  // the feed only quotes `N+`, and why none of these can ship today.
  cards_over_2_5: {
    label: "Total Cards Over 2.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  cards_over_3_5: {
    label: "Total Cards Over 3.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  cards_over_4_5: {
    label: "Total Cards Over 4.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  cards_over_5_5: {
    label: "Total Cards Over 5.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  cards_over_6_5: {
    label: "Total Cards Over 6.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  cards_under_2_5: {
    label: "Total Cards Under 2.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  cards_under_3_5: {
    label: "Total Cards Under 3.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  cards_under_4_5: {
    label: "Total Cards Under 4.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  cards_under_5_5: {
    label: "Total Cards Under 5.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  cards_under_6_5: {
    label: "Total Cards Under 6.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  // [2026-10-23 SOT / shots separation] Shots on target, at the lines id 900393
  // prices. `bucket: "physical"` matches the rest of the count ladders (they are
  // priced by the corners/shots engines, never off the goals grid), and the
  // `underLeg` flags follow `isUnderDesc(label)` exactly as the contract test
  // requires — Under never ships, but the pair is what the de-vig needs.
  sot_over_3_5: {
    label: "Shots on Target Over 3.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  sot_over_4_5: {
    label: "Shots on Target Over 4.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  sot_over_5_5: {
    label: "Shots on Target Over 5.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  sot_over_6_5: {
    label: "Shots on Target Over 6.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  sot_over_7_5: {
    label: "Shots on Target Over 7.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  sot_over_8_5: {
    label: "Shots on Target Over 8.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  sot_over_9_5: {
    label: "Shots on Target Over 9.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  sot_over_10_5: {
    label: "Shots on Target Over 10.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  sot_over_11_5: {
    label: "Shots on Target Over 11.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  sot_over_12_5: {
    label: "Shots on Target Over 12.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  sot_over_13_5: {
    label: "Shots on Target Over 13.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  sot_under_3_5: {
    label: "Shots on Target Under 3.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  sot_under_4_5: {
    label: "Shots on Target Under 4.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  sot_under_5_5: {
    label: "Shots on Target Under 5.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  sot_under_6_5: {
    label: "Shots on Target Under 6.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  sot_under_7_5: {
    label: "Shots on Target Under 7.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  sot_under_8_5: {
    label: "Shots on Target Under 8.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  sot_under_9_5: {
    label: "Shots on Target Under 9.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  sot_under_10_5: {
    label: "Shots on Target Under 10.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  sot_under_11_5: {
    label: "Shots on Target Under 11.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  sot_under_12_5: {
    label: "Shots on Target Under 12.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  sot_under_13_5: {
    label: "Shots on Target Under 13.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  // [2026-10-23 SOT / shots separation] TOTAL SHOTS — the quantity id 900394
  // prices. The label says "Shots", never "Shots on Target": a label is what a
  // reader is shown, and naming a total-shots leg after the on-target count is
  // the confusion this block exists to end. Same bucket/under rules as the rest
  // of the count ladders.
  shots_over_19_5: {
    label: "Shots Over 19.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  shots_over_20_5: {
    label: "Shots Over 20.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  shots_over_21_5: {
    label: "Shots Over 21.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  shots_over_22_5: {
    label: "Shots Over 22.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  shots_over_23_5: {
    label: "Shots Over 23.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  shots_over_24_5: {
    label: "Shots Over 24.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  shots_over_25_5: {
    label: "Shots Over 25.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  shots_over_26_5: {
    label: "Shots Over 26.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  shots_over_27_5: {
    label: "Shots Over 27.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  shots_over_28_5: {
    label: "Shots Over 28.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  shots_over_29_5: {
    label: "Shots Over 29.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  shots_over_30_5: {
    label: "Shots Over 30.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  shots_over_31_5: {
    label: "Shots Over 31.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  shots_over_32_5: {
    label: "Shots Over 32.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  shots_under_19_5: {
    label: "Shots Under 19.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  shots_under_20_5: {
    label: "Shots Under 20.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  shots_under_21_5: {
    label: "Shots Under 21.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  shots_under_22_5: {
    label: "Shots Under 22.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  shots_under_23_5: {
    label: "Shots Under 23.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  shots_under_24_5: {
    label: "Shots Under 24.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  shots_under_25_5: {
    label: "Shots Under 25.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  shots_under_26_5: {
    label: "Shots Under 26.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  shots_under_27_5: {
    label: "Shots Under 27.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  shots_under_28_5: {
    label: "Shots Under 28.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  shots_under_29_5: {
    label: "Shots Under 29.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  shots_under_30_5: {
    label: "Shots Under 30.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  shots_under_31_5: {
    label: "Shots Under 31.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  shots_under_32_5: {
    label: "Shots Under 32.5",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: true,
  },
  bh_under15_yes: {
    label: "Both Halves Under 1.5 - Yes",
    side: "neutral",
    bucket: "both-halves",
    varianceBand: "med",
    underLeg: true,
  },
  bh_under15_no: {
    label: "Both Halves Under 1.5 - No",
    side: "neutral",
    bucket: "both-halves",
    varianceBand: "med",
    // "No" = at least one half has 2+ goals: an Over-type claim (owner market list).
    underLeg: false,
  },
  gb_home_0_1: {
    label: "Goal Bounds - Home 0-1",
    side: "home",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  gb_home_1_3: {
    label: "Goal Bounds - Home 1-3",
    side: "home",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  gb_home_2_4: {
    label: "Goal Bounds - Home 2-4",
    side: "home",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  gb_home_3_5: {
    label: "Goal Bounds - Home 3-5",
    side: "home",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  gb_away_0_1: {
    label: "Goal Bounds - Away 0-1",
    side: "away",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  gb_away_1_3: {
    label: "Goal Bounds - Away 1-3",
    side: "away",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  gb_away_2_4: {
    label: "Goal Bounds - Away 2-4",
    side: "away",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  gb_away_3_5: {
    label: "Goal Bounds - Away 3-5",
    side: "away",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  gb_match_3_5: {
    label: "Goal Bounds - Match 3-5",
    side: "neutral",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  gb_match_2_5: {
    label: "Goal Bounds - Match 2-5",
    side: "neutral",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  gb_match_1_5: {
    label: "Goal Bounds - Match 1-5",
    side: "neutral",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_goal_bounds: {
    label: "Goal Bounds (SFPT family)",
    side: "neutral",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_team_goals: {
    label: "Team Goals (SFPT family)",
    side: "neutral",
    bucket: "team-totals",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_clean_sheet_win_to_nil: {
    label: "Clean Sheet / Win to Nil (SFPT family)",
    side: "neutral",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_win_either_half: {
    label: "Win Either Half (SFPT family)",
    side: "neutral",
    bucket: "both-halves",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_excluded_goals: {
    label: "Excluded Goals (SFPT family)",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_halves_specials: {
    label: "Halves Specials (SFPT family)",
    side: "neutral",
    bucket: "both-halves",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_fh_sh_result_btts: {
    label: "FH/SH Result & BTTS (SFPT family)",
    side: "neutral",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_1x2: {
    label: "1X2 (SFPT family)",
    side: "neutral",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_double_chance: {
    label: "Double Chance (SFPT family)",
    side: "neutral",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_dnb_no_bet: {
    label: "DNB / No Bet (SFPT family)",
    side: "neutral",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_asian_handicap: {
    label: "Asian Handicap (SFPT family)",
    side: "neutral",
    bucket: "asian-handicap",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_btts: {
    label: "BTTS (SFPT family)",
    side: "neutral",
    bucket: "btts",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_first_goal: {
    label: "First Goal (SFPT family)",
    side: "neutral",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_fh_sh_goals: {
    label: "FH/SH Goals (SFPT family)",
    side: "neutral",
    bucket: "both-halves",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_fh_sh_team_goals: {
    label: "FH/SH Team Goals (SFPT family)",
    side: "neutral",
    bucket: "team-totals",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_goals_o_u: {
    label: "Goals O/U (SFPT family)",
    side: "neutral",
    bucket: "totals",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_multigoals: {
    label: "Multigoals (SFPT family)",
    side: "neutral",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_result_goals_combos: {
    label: "Result/Goals Combos (SFPT family)",
    side: "neutral",
    bucket: "dc-combo",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_1up: {
    label: "1UP (SFPT family)",
    side: "neutral",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_corners_total: {
    label: "Corners Total (SFPT family)",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_team_corners: {
    label: "Team Corners (SFPT family)",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  sfpt_corner_handicap: {
    label: "Corner Handicap (SFPT family)",
    side: "neutral",
    bucket: "physical",
    varianceBand: "med",
    underLeg: false,
  },
  gb_home_2_3: {
    label: "Goal Bounds - Home 2-3",
    side: "home",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  gb_away_2_3: {
    label: "Goal Bounds - Away 2-3",
    side: "away",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  gb_home_3: {
    label: "Goal Bounds - Home 3+",
    side: "home",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  gb_away_3: {
    label: "Goal Bounds - Away 3+",
    side: "away",
    bucket: "goal-bounds",
    varianceBand: "med",
    underLeg: false,
  },
  sh_draw: {
    label: "2nd Half Draw",
    side: "neutral",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  // [owner rule 4] 1X2 is the LAST RESORT seat: DQS ≥ 70, model ≥ 50%, no veto.
  // `match_result` backs the FAVOURITE side, so its side is stated as neutral
  // here — the 1X2 leg's direction is resolved by the row's `home`/`away`
  // price, not by the market type, and a hard-coded side would let the §4.3
  // tally vote a market whose direction it does not actually know.
  match_result: {
    label: "Match Result",
    side: "neutral",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
  // [ORACLE_DRAW_VALUE] Label carries "Draw" so the de-vigged-draw reference
  // (qFair idx + consensus idx) selects the draw leg, not home/away.
  match_result_draw: {
    label: "Match Result — Draw",
    side: "neutral",
    bucket: "result",
    varianceBand: "med",
    underLeg: false,
  },
};

/** [2026-10-03 P0] One row per market type, in `MARKET_TYPES` order — the exact
 *  shape of the committed `contract/market_types.json`.
 *
 *  Plain English: this builds the answer key. Python asks "what is `over25`?"
 *  and gets back "Over 2.5 Goals, no side, a totals market, medium variance, no
 *  Under leg" — from the SAME source TypeScript uses, so the two engines can
 *  never name the same market differently. */
export interface MarketTypeContractRow {
  type: MarketType;
  label: string;
  side: MarketSide;
  varianceBand: "low" | "med";
  bucket: MarketBucket;
  underLeg: boolean;
}

export function marketTypeContractRows(): MarketTypeContractRow[] {
  return MARKET_TYPES.map((type) => {
    const c = MARKET_TYPE_CLASS[type];
    return {
      type,
      label: c.label,
      side: c.side,
      varianceBand: c.varianceBand,
      bucket: c.bucket,
      underLeg: c.underLeg,
    };
  });
}

/** [2026-10-03 P0] Contract artifact version. Bump on ANY change to
 *  `contract/market_types.json` or `contract/slate.schema.json`; the Python
 *  loader refuses a version it does not know rather than guessing (project rule
 *  6 — data is never a blocker, but a SILENT misread is worse than a stated
 *  refusal). */
export const CONTRACT_VERSION = "1.0.0";
