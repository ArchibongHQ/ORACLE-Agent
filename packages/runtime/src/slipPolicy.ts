/** [2026-10-12 §18] METHOD_VERSION 2026-10-12.2 replaces the five daily slips by
 *  ELEVEN (ELITE, GOALS_RICH, OVER15, AH, INSURANCE, MORNING, EVENING, LONGSHOTS,
 *  RANDOM, GOALS_FAV, DC12), all booked by default, each at most 39 legs. A TWELFTH,
 *  CORNERS ("Corners Only": Over sides of home / away / total corners), joins them;
 *  [WP1] a THIRTEENTH, BHU15_NO (Both Halves Under 1.5 - No, its own slip), joins
 *  them; the constant names keep "ELEVEN" so no import changes. The five
 *  of the older text below (BANKERS, GOALS, GOALRICH, ACCA39, FULL) stay supported
 *  for the reference/legacy profile: a method file is read as eleven-slip when it
 *  carries any of the eleven keys (`slips` or `slips_meta`), else as legacy.
 *
 *  [2026-10-11 W5b — ORACLE method §10 / D19] Booking slips: the FIVE codes the
 *  owner acts on, built from the Python method output and nothing else.
 *
 *  Plain English: the Python engine decides which fixtures belong on which slip
 *  (it writes `method_<date>.json` with a top-level `slips` object, each slip an
 *  ordered list of `{eventId, type_key, ...}`). This file does NOT choose slip
 *  members any more — the old TS rules (goals/DC buckets, ACCA floors, the
 *  direction-concentration cap, supported/lean codes) are retired because a
 *  second membership opinion is exactly the "two engines disagree silently"
 *  failure the owner ruled out. What this file still does is turn the method's
 *  entries into bookable legs (`SlipLeg`) and run DEFENSIVE checks on them.
 *
 *  THE FIVE SLIPS (spec §10 + §17.3, order is the delivery order; BANKERS, GOALS
 *  and GOALRICH are booked by default, ACCA39 and FULL are "optional long shots"
 *  booked only on ORACLE_BOOK_LONG_SHOTS=on):
 *      BANKERS   — at most 6 legs (p >= 0.70, every family agrees, odds <= 1.65).
 *      GOALS     — best class-G (goals) candidate per fixture, <= 39 (§17.3: NOT
 *                  capped below the booking-code limit).
 *      GOALRICH  — STRONG picks in goal-rich fixtures, <= 39 (same).
 *      ACCA39    — STRONG then SUPPORTED, <= 39.
 *      FULL      — every STRONG pick. NO count limit (spec §10.6: the 10-09 Full
 *                  slip had 65 legs; verifier §11.2(6) checks "within §10"). The
 *                  task brief said "<= 39 legs"; that is applied to the other
 *                  three, and FULL's ceiling is the single constant
 *                  `SLIP_MAX_LEGS.FULL` (null = none) if the owner wants it.
 *
 *  DEFENSIVE CHECKS (never a membership decision, always stated in `dropped`):
 *   - a leg the verifier DROPped, or whose fixture was removed from the board
 *     (live re-price / booking-safety blacklist) is skipped, the next entry in
 *     the method's own order stays;
 *   - at most `MAX_SAME_CAP_TYPE_PER_SLIP` (12) legs of one `cap_type` per slip
 *     (contract/method_params.json caps.max_same_market_per_slip), EXCEPT goal
 *     markets, which are uncapped (caps.goal_markets_uncapped, §17.3);
 *   - per-slip leg ceilings above; one leg per fixture; no Under leg;
 *   - an entry with no matching candidate record in the method file is dropped
 *     with that reason rather than invented.
 *
 *  Refill note (spec §10.7(4)): the method file carries each slip AFTER its own
 *  cap/limit walk, so a dropped leg is refilled only from entries already in
 *  that slip's list (FULL has no limit, so it refills fully). Re-deriving the
 *  ranked pool would be recomputing membership, which this layer must not do.
 *
 *  Pure, synchronous, no I/O (the one module-level `activeMethod` slot is set by
 *  the engine facade after a run; see `setActiveMethod`).
 */

import { isUnderDesc } from "@oracle/engine";

export type SlipPolicyMode = "off" | "shadow" | "on";

/** [2026-10-02 — overhaul R2/R3] `on` is now the DEFAULT.
 *  The booking codes and the caption that carries them are owner RULINGS,
 *  not a policy experiment: the 2026-10-02 caption shipped with no codes at
 *  all because this flag defaulted to `off`. Unrecognised values still fall back
 *  to the safe default, and `off` remains an instant rollback. */
export function parseSlipPolicyMode(raw: string | undefined): SlipPolicyMode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "off" || v === "shadow" || v === "on") return v;
  return "on";
}

export const SLIP_POLICY_ENV = "ORACLE_SLIP_POLICY";

export function resolveSlipPolicyMode(): SlipPolicyMode {
  return parseSlipPolicyMode(process.env[SLIP_POLICY_ENV]);
}

/** Minimal row shape the slip reads (subset of the board row). */
export interface SlipRow {
  home: string;
  away: string;
  league?: string | null;
  kickoffUtc?: string | null;
  eventId?: string | null;
  market: string;
  marketType?: string | null;
  odds?: number | null;
  bookOdds?: number | null;
  modelProb?: number | null;
  /** [2026-10-02 B1] The de-vigged fair probability — the slip's hitProbFair
   *  needs it, and it is the number the report column now shows instead of the
   *  raw implied (defect 8). */
  marketFair?: number | null;
  /** [2026-10-02 S1/E5] The probability the board actually bets on: calibrated,
   *  then haircut by the winner's curse (0.25·σ_p). */
  pShip?: number | null;
  /** [Phase 6 R7] P(push) on a push-capable leg (DNB, whole/quarter-line AH,
   *  whole/quarter-line goals and team totals), recovered from the shipped
   *  push-aware EV by `pushProbOf` below. Threaded onto the leg so the booking
   *  step can judge the live price on a PUSH-AWARE EV instead of `p·odds − 1`.
   *  Absent ⇒ the booking step keeps its "price not worse" fallback. */
  pushProb?: number | null;
  /** [2026-10-02 B1] EV of the SHIPPED probability. Preferred over `ev` for
   *  the ACCA ranking; `ev` remains the fallback for pre-v3 payloads. */
  evShip?: number | null;
  ev?: number | null;
  edge?: number | null;
  /** [2026-10-02 S1] Which track the row qualified on. */
  track?: string | null;
  /** [2026-10-04 §4.3a] Selection tier. `"supported"` (or `track: "supported"`)
   *  marks a Green-flag-supported row: 0% stake, booked ONLY on the 5th
   *  `supported` code, never on the four money codes. */
  tier?: string | null;
  /** [2026-10-04 §4.3a] X' — the count of contradicting evidence blocks. A
   *  Supported row needs X' = 0; X' > 0 keeps it off every slip. */
  x?: number | null;
  /** [2026-10-02 S3] Set when the row is an Under signal pivoted to an AH cover. */
  pivotedFrom?: string | null;
  /** [2026-10-02 S5] KO inside the +60-minute ship window: table-only, never a
   *  slip leg. */
  lateSingleOnly?: boolean | null;
  /** [2026-10-02 B1] League family key, used by the ACCA 2-per-family cap. */
  leagueFamily?: string | null;
  /** [Phase 6] C — the corroborating-source count. `lean` needs C ≥ 2 (the
   *  engine's own VALUE_MIN_CORROBORATION), so a thin row can never be dressed
   *  up as a "near miss worth reviewing". */
  corroborationCount?: number | null;
  varianceBand?: string | null;
  stakePct?: number | null;
  stillToPlay?: boolean | null;
  tailGuarded?: boolean | null;
}

export interface SlipLeg {
  fixture: string;
  league: string;
  /** League family, carried so the artifact names the league grouping. */
  leagueFamily: string;
  kickoffUtc: string | null;
  market: string;
  marketType: string | null;
  modelProb: number | null;
  marketFair: number | null;
  odds: number;
  corroborationCount: number;
  varianceBand: string | null;
  stakePct: number | null;
  track: string | null;
  pivotedFrom: string | null;
  eventId?: string;
  /** [Phase 6 R7] P(push) — carried onto the leg so the booking join can hand
   *  it to resolveSelection. See `pushProbOf`. */
  pushProb?: number;
  /** [W5b] The method's `cap_type` (the per-slip 12-leg cap key). */
  capType?: string;
  /** [W5b] The method's `type_key` (rank-order identity with eventId). */
  typeKey?: string;
  /** [W5b] STRONG | SUPPORTED, from the method pick. */
  tier?: string;
  /** [§18] The engine's market id (`dc_12`, `ou_o15`, ...). */
  marketId?: string;
  /** [§18.3] The vote probability `p_vote` (the live per-slip gate re-check reads
   *  it; `modelProb` stays the value probability `p_val`). */
  pVote?: number | null;
  /** [§18.1] True when the leg's fixture is goal-rich (§9.5). */
  goalRich?: boolean;
  /** [§18.5] DC12 draw-risk screen of the candidate, as the engine wrote it. */
  dc12Screen?: Dc12ScreenLike | null;
  /** [§23] Skip the binder's price guard: directive legs book at whatever live
   *  price SportyBet shows (no price gates live). */
  skipPriceGuard?: boolean;
  /** [sharp plan step 2] Engine fair odds, set on Core-slip legs only (see reprice.ts `priceGuard`). */
  fairOdds?: number | null;
}

/** `dc12_screen` of a method candidate (§18.5). */
export interface Dc12ScreenLike {
  checks?: Partial<Record<"C1" | "C2" | "C3" | "C4" | "C5", "pass" | "fail" | "na">>;
  score?: number;
  evaluable?: number;
  passed?: boolean;
  fair_draw?: number | null;
}

/** [W5b] The published slip block: the FIVE codes plus the leg table the
 *  booking agent and the HTML both read. */
export interface SlipPolicy {
  mode: Exclude<SlipPolicyMode, "off">;
  codes: BookingCode[];
  /** Every leg across every code, in code order — the booking union. */
  legs: SlipLeg[];
  /** Stated when a code was omitted (e.g. no qualifying legs today). */
  omissions?: string[];
}

function oddsOf(r: Pick<SlipRow, "bookOdds" | "odds">): number {
  const o = r.bookOdds ?? r.odds ?? 0;
  return typeof o === "number" && Number.isFinite(o) ? o : 0;
}

/* ══ Phase 6 R7 — the push share ═════════════════════════════════════════════ */

const EPS = 1e-9;

/** [Phase 6 R7] True when a market's settlement can REFUND the stake: DNB, and
 *  any COUNT line (goal totals, team totals, AH) on a WHOLE or QUARTER rung.
 *
 *  RECONCILED TOWARD THE ENGINE, which is the authority here — see the long
 *  note on `isPushCapableMapping` in apps/booking/src/resolveSelection.ts. The
 *  engine's `isPushCapableMarket` (selectionV3.ts:506) reads the AH digit table
 *  `AH_ABS_LINE_BY_DIGITS` and treats whole AND quarter rungs as push-capable;
 *  only half rungs (…05/…15/…35) are outright. It names only `dnb_*`/`ah_*`,
 *  and its shipped EV for totals legs is OUTRIGHT today (`pushStakeSplitOf`
 *  handles DNB + AH only). So on a totals leg the recovered π is 0 and the
 *  leg routes to the conservative fallback — the totals branch selects the
 *  fallback, it does not match a push-aware EV the engine did not compute.
 *  If the engine ever ships push-aware totals EV, π recovery will silently
 *  activate here, which is then the correct behavior.
 *
 *  WHY THIS LIVES HERE RATHER THAN BEING IMPORTED: the engine's helper is not
 *  exported from the `@oracle/engine` barrel, and `packages/engine/src/index.ts`
 *  is outside this change's ownership. The rule is stated ONCE, here and in
 *  resolveSelection, each pointing at the engine's authority. The honest fix is
 *  to export `isPushCapableMarket` + `pushProbFromEv` from the barrel and delete
 *  both copies; that is the one follow-up this change could not make itself. */
export function isPushCapableMarketType(marketType: string): boolean {
  const mt = String(marketType ?? "").toLowerCase();
  if (mt === "dnb_home" || mt === "dnb_away") return true;
  // The AH ladder carries its line in DIGITS (`ah_home_minus025` = 0.25), so it
  // is decoded through the engine's own table rather than by parsing a decimal
  // — the arithmetic decode is the bug the engine fixed on 2026-10-05.
  const ah = /^ah_(home|away)_(plus|minus)(\d+)$/.exec(mt);
  if (ah !== null) {
    const line = AH_ABS_LINE_BY_DIGITS[ah[3] as string];
    return line != null && isWholeOrQuarter(line);
  }
  // Totals ladders: `over20`/`over225`, `fh_over15`, `sh_over25`,
  // `team_home_over15`, `corners_over_9_5`. The engine writes the line as
  // `line × 10` for whole/half lines and `line × 100` for quarter lines, so the
  // DECODE IS BY DIGIT COUNT — `over05`→0.5, `over25`→2.5, `over20`→2.0,
  // `over225`→2.25 (nullMap.ts `goalLineOf` documents the same grammar; a
  // "first digit + the rest" split would read `over05` as 5).
  const m =
    /^(?:fh_|sh_)?(?:team_(?:home|away)_)?(?:corners_)?(?:over|under)[_]?(\d+(?:_\d+)?)$/.exec(mt);
  if (m !== null) {
    const line = totalLineOf(m[1] as string);
    return line != null && isWholeOrQuarter(line);
  }
  return false;
}

/** The engine's totals digit grammar → a line. `null` for anything this has
 *  not seen, because a push test must never be fed a guessed line. */
function totalLineOf(digits: string): number | null {
  const d = digits.replace(/_/g, ""); // `corners_over9_5` → "95"
  if (!/^\d{1,3}$/.test(d)) return null;
  if (d.length === 1) return Number(d); // a bare "1"/"2"/"3" is the whole line
  const n = Number(d);
  if (!Number.isFinite(n)) return null;
  const line = d.length === 2 ? n / 10 : n / 100;
  return line > 0 ? line : null;
}

/** Whole or quarter rung: an exact hit refunds, and a quarter rung is half the
 *  stake on a whole line. Half rungs are settled outright by the half-goal. */
function isWholeOrQuarter(line: number): boolean {
  if (!Number.isFinite(line)) return false;
  const a = Math.abs(line);
  const frac = a - Math.floor(a);
  return frac < EPS || Math.abs(frac - 0.25) < EPS || Math.abs(frac - 0.75) < EPS;
}

/** The engine's own AH digit → absolute-line table (selectionV3.ts:486). Kept
 *  byte-identical to the engine's; a new rung must be added in BOTH places or
 *  the push test silently disagrees with the EV. */
const AH_ABS_LINE_BY_DIGITS: Readonly<Record<string, number>> = {
  "025": 0.25,
  "05": 0.5,
  "075": 0.75,
  "1": 1,
  "15": 1.5,
  "2": 2,
  "25": 2.25,
  "3": 3,
  "35": 3.5,
};

/** [Phase 6 R7] P(push) recovered from the shipped push-aware EV, or null when
 *  the market cannot push or the row carries no EV to recover it from.
 *
 *  This is the engine's own identity (`pushProbFromEv`, selectionV3.ts:982),
 *  applied to the same four inputs the engine used when it sized the stake
 *  (oracleBetMarketEngine.ts:9098): from `ev = p·odds − 1 − π·(odds − 1)`,
 *      π = (p·odds − 1 − ev) / (odds − 1),
 *  clamped to [0, p]. Recovering π rather than re-deriving it from the grid is
 *  deliberate: every π source the engine folds into that EV (the grid split, a
 *  pivot leg's damped share, an explicit `row.pPush`) is already inside the
 *  number, so this recovers the SAME π the engine bet on, whatever path
 *  produced the row. A market that cannot push returns null — never 0-as-a-
 *  claim, so "no push share available" stays distinguishable from "no push".
 *
 *  Consequence to be explicit about: `modelProb` and `evShip` must be the SAME
 *  leg's shipped pair. A stale `ev` against a fresh `p` yields a nonsense π, so
 *  the sign is sanity-checked — a negative π (ev above the outright figure) is
 *  refused rather than clamped. */
export function pushProbOf(
  r: Pick<SlipRow, "marketType" | "pShip" | "modelProb" | "evShip" | "ev" | "odds" | "bookOdds">
): number | null {
  const marketType = String(r.marketType ?? "");
  if (marketType && !isPushCapableMarketType(marketType)) return null;
  if (!marketType) return null; // no market ⇒ no push semantics ⇒ never guess
  const p = r.pShip ?? r.modelProb ?? null;
  const ev = r.evShip ?? r.ev ?? null;
  const odds = oddsOf(r);
  if (p == null || ev == null || !(p > 0) || !(odds > 1)) return null;
  const pi = (p * odds - 1 - ev) / (odds - 1);
  if (!(pi > 0)) return null; // 0 ⇒ nothing to thread; < 0 ⇒ inconsistent p/ev pair
  return Math.min(pi, p);
}

/** Push-aware EV at `odds`: win pays `odds`, push refunds 1, lose pays 0.
 *  Algebraically the plan's `(1 − π)·(p_ship·odds − 1)` when `p_ship` is
 *  P(win | no push); stated here against the engine's P(win ∪ push) convention
 *  for `p`. With π unknown it falls back to the outright figure — the caller
 *  decides whether that is acceptable (see `pushCapableNote`). */
export function pushAwareEvOf(p: number, pushProb: number | null, odds: number): number {
  if (pushProb == null || !(pushProb > 0)) return p * odds - 1;
  return (p - pushProb) * odds + pushProb - 1;
}

/** Join slip legs into bookable ticket picks. Pure: no I/O, no booking.
 *  Singles ride the arbitrated flat fraction; builders ride the leg's engine
 *  stakePct. A leg with a banned event resolves to unmatched — stated by the
 *  caller, never padded. */
export interface SlipTicketPick {
  home: string;
  away: string;
  league: string;
  kickoff: string;
  market: string;
  side: null;
  odds: number;
  stakePct: number;
  confidence: number;
  /** [2026-10-03 review F2] Explicit ship p for the booker's live-price EV rule. */
  modelProb?: number;
  /** [Phase 6 R7] P(push) for a push-capable leg, so the booker's live-price EV
   *  is the PUSH-AWARE one. Absent ⇒ the booker's "price not worse" fallback. */
  pushProb?: number;
  tier: "qualified";
  eventId?: string;
}

/** Join slip legs into bookable ticket picks. Pure: no I/O, no booking.
 *  [2026-10-02 B1] The per-leg `stakePct` from S6 is used for every ticket —
 *  the old `single` flag existed only to let singles ride a flat arbitrated
 *  fraction, and singles are deleted. A leg with a banned event resolves to
 *  unmatched — stated by the caller, never padded. */
export function buildSlipTicketPicks(
  legs: readonly SlipLeg[],
  eventIdByKey: Map<string, string>,
  isBannedEventId: (id: string) => boolean
): { picks: SlipTicketPick[]; unmatchedLegs: number } {
  const norm = (s: string): string =>
    s
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
  const picks: SlipTicketPick[] = [];
  let unmatchedLegs = 0;
  for (const l of legs) {
    const [home, away] = l.fixture.split(" v ");
    const eventId = l.eventId ?? eventIdByKey.get(`${norm(home ?? "")}|${norm(away ?? "")}`);
    if (eventId && isBannedEventId(eventId)) {
      unmatchedLegs += 1;
      continue;
    }
    picks.push({
      home: home ?? l.fixture,
      away: away ?? "",
      league: l.league,
      kickoff: l.kickoffUtc ?? "",
      market: l.market,
      side: null,
      odds: l.odds,
      stakePct: l.stakePct ?? 0,
      confidence: l.modelProb ?? 0,
      // [§23] a seven-slip leg (skipPriceGuard) forwards no modelProb: without it the
      // binder's live-price EV rule (applyPriceRule) is off and the leg books at the live price.
      ...(l.modelProb != null && l.modelProb > 0 && l.skipPriceGuard !== true
        ? { modelProb: l.modelProb }
        : {}),
      ...(l.pushProb != null && l.pushProb > 0 ? { pushProb: l.pushProb } : {}),
      tier: "qualified",
      ...(eventId ? { eventId } : {}),
    });
  }
  return { picks, unmatchedLegs };
}

/* ══ W5b — the five method slips ═════════════════════════════════════════════ */

/** [§23.5] The seven booking codes of METHOD_VERSION 2026-10-15.1, in owner
 *  delivery order. Keys are the exact strings of `method_<date>.json` `slips`. */
export const SLIP_KINDS_SEVEN = [
  "ELITE_BANKERS",
  "TOP39",
  "BTTS_GG",
  "GOALS_ONLY",
  "CORNERS_OVER",
  "MORNING_KO",
  "EVENING_KO",
] as const;
/** [§23.13 / 2026-11-01] The themed slips, in owner delivery order. RESULTS = "Defence & Results"
 *  (the old DEFENCE + RESULTS merged); RANDOM_25 is drawn from Top best 40.
 *  [2026-11-04 owner decision Q5] LOWCONF = "Lower confidence": the HFPTS coverage-floor tier, booked as its own code.
 *  Every leg failed one or more selection rules; one leg per analysed fixture that no other slip took; no Core. */
export const SLIP_KINDS_THEMED = ["HALVES", "RESULTS", "RANDOM_25", "LOWCONF"] as const;
/** [§18.2] The delivered booking codes of METHOD_VERSION 2026-10-12.2 (the eleven
 *  of §18 plus CORNERS), in delivery order. Keys are the exact strings of
 *  `method_<date>.json` `slips`. An older slate without CORNERS reads as empty.
 *  [WP1] BHU15_NO (Both Halves Under 1.5 - No) is the thirteenth code: its own
 *  slip, booked by default, at most 39 legs. */
export const SLIP_KINDS_ELEVEN = [
  "ELITE",
  "GOALS_RICH",
  "OVER15",
  "AH",
  "INSURANCE",
  "MORNING",
  "EVENING",
  "LONGSHOTS",
  "RANDOM",
  "GOALS_FAV",
  "DC12",
  "CORNERS",
  "BHU15_NO",
] as const;
/** The FIVE codes of the reference/legacy profile (spec §10, D19). */
export const SLIP_KINDS_LEGACY = ["BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL"] as const;
/** The current (normative) delivery set: the seven §23.5 slips + the four §23.13 themed slips. */
export const SLIP_KINDS = [...SLIP_KINDS_SEVEN, ...SLIP_KINDS_THEMED] as const;
/** Every kind the CONTRACT lists (`slips.kinds`): the booking set above plus the
 *  display-only slips. Use this to validate the contract; keep SLIP_KINDS for
 *  anything that issues a code or counts delivered slips. */
export const CONTRACT_SLIP_KINDS = [...SLIP_KINDS_SEVEN, ...SLIP_KINDS_THEMED] as const;
export const ALL_SLIP_KINDS = [
  ...SLIP_KINDS_SEVEN,
  ...SLIP_KINDS_THEMED,
  ...SLIP_KINDS_ELEVEN,
  ...SLIP_KINDS_LEGACY,
] as const;
export type SevenSlipKind = (typeof SLIP_KINDS_SEVEN)[number];
export type ThemedSlipKind = (typeof SLIP_KINDS_THEMED)[number];
export type ElevenSlipKind = (typeof SLIP_KINDS_ELEVEN)[number];
export type LegacySlipKind = (typeof SLIP_KINDS_LEGACY)[number];
/** [v6 phase 2] The kinds only a ladder-v1 method file writes (`slip_policy.extra_kinds`); PATTERN40 is
 *  owner decision 43. Not in ALL_SLIP_KINDS (that list is the core-v1 caption order, pinned at 29). */
export const SLIP_KINDS_V6 = ["PATTERN40", "MULTISCORE", "LOTTERY", "ODDS3", "NONSENIOR"] as const;
/** [v7 phase 4] The kind only an evidence-v1 method file writes ("Evidence Top 40", ceiling 40). Kept apart
 *  from SLIP_KINDS_V6 (the ladder-v1 list, pinned by its own tests) but treated as a v6 kind everywhere. */
export const SLIP_KINDS_EVIDENCE = ["EVIDENCE40"] as const;
export const EVIDENCE40_MAX_LEGS = 40;
/** [stats-v1] The kinds only a stats-v1 method file writes: Stats Best and one slip per statistical story
 *  (tools/hfpts_slips_stats.py), each up to 40 legs. Treated as v6 kinds everywhere (meta maths, band). */
export const SLIP_KINDS_STATS = [
  "STATS_BEST",
  "STATS_GOALS",
  "STATS_BTTS",
  "STATS_TEAM_GOALS",
  "STATS_RESULT_HANDICAP",
  "STATS_HALVES",
  "STATS_CORRECT_SCORE",
  "STATS_CORNERS",
  "STATS_CARDS",
  "STATS_SHOTS",
  "STATS_FOULS",
  "STATS_OFFSIDES",
  "STATS_PLAYER_SHOTS",
  // fix plan issue 13: goals-ladder slips (one exact market each, up to slips.stats.ladder_max = 20)
  "LADDER_OVER15",
  "LADDER_OVER25",
  "LADDER_UNDER25",
  "LADDER_BTTS_YES",
  // fix plan issue 7: standing slips from the agreement pool (stats and market both >= 70%, odds 1.25-3.00)
  "STATS_TOP20",
  "STATS_ODDS100",
  "STATS_ODDS1000",
] as const;
export const STATS_MAX_LEGS = 40;
export type V6SlipKind =
  | (typeof SLIP_KINDS_V6)[number]
  | (typeof SLIP_KINDS_EVIDENCE)[number]
  | (typeof SLIP_KINDS_STATS)[number];
export const isV6Kind = (kind: string): kind is V6SlipKind =>
  (SLIP_KINDS_V6 as readonly string[]).includes(kind) ||
  (SLIP_KINDS_EVIDENCE as readonly string[]).includes(kind) ||
  (SLIP_KINDS_STATS as readonly string[]).includes(kind);
export type BookingCodeKind =
  | SevenSlipKind
  | ThemedSlipKind
  | ElevenSlipKind
  | LegacySlipKind
  | V6SlipKind;

/** [2026-10-28 HFPTS D6] The new engine writes, next to each `slips[KIND]` (Full), a
 *  `slips[KIND + "_CORE"]` list: a PREFIX of the ranked Full legs. Plain English: the
 *  Core code is the Full code's strongest first N legs, booked as its own ticket.
 *  Core keys exist only for the seven + themed (booked) slips. */
export const CORE_SUFFIX = "_CORE";
export type CoreSlipKind = `${SevenSlipKind | ThemedSlipKind}_CORE`;
/** Any key of a method file's `slips` / `slips_meta`: a base kind, its Core, or (v6) a
 *  derived ladder key such as `TOP39_TOP3` / a method-declared kind such as `MULTISCORE`. */
export type SlipKey = BookingCodeKind | CoreSlipKind | (string & {});
const CORE_ELIGIBLE: readonly string[] = [...SLIP_KINDS_SEVEN, ...SLIP_KINDS_THEMED];
export const coreKeyOf = (kind: BookingCodeKind): CoreSlipKind =>
  `${kind}${CORE_SUFFIX}` as CoreSlipKind;
/** [v6 phase 1] Suffix grammar of a derived key: `<BASE>_CORE` or `<BASE>_TOP<N>`. */
const DERIVED_KEY_RE = /^(.+)_(CORE|TOP\d+)$/;
type SlipMetaLookup = Readonly<Record<string, MethodSlipMeta | undefined>>;
/** [v6 phase 1] The base kind a derived slip key books under, else null. Plain English:
 *  `TOP39_TOP3` and `TOP39_CORE` are cut-downs of TOP39 and follow TOP39's rules. The
 *  method's `slips_meta[key].derived_of` wins when it names a base present in the meta (or
 *  a current kind); without it, the suffix grammar applies to the current (Core-eligible) kinds. */
export function derivedBaseOf(key: string, meta?: SlipMetaLookup): string | null {
  const d = meta?.[key]?.derived_of;
  if (
    typeof d === "string" &&
    d !== key &&
    (Object.hasOwn(meta ?? {}, d) || CORE_ELIGIBLE.includes(d) || isV6Kind(d))
  )
    return d;
  const m = DERIVED_KEY_RE.exec(key);
  return m?.[1] && (CORE_ELIGIBLE.includes(m[1]) || m[1] === "EVIDENCE40" || m[1] === "STATS_BEST")
    ? m[1]
    : null;
}
export const isDerivedKind = (key: string, meta?: SlipMetaLookup): boolean =>
  derivedBaseOf(key, meta) !== null;
export const isCoreKind = (key: string): key is CoreSlipKind =>
  key.endsWith(CORE_SUFFIX) && derivedBaseOf(key) !== null;
/** `TOP39_CORE` / `TOP39_TOP3` -> `TOP39`; a base kind comes back unchanged. */
export const baseKindOf = (key: SlipKey, meta?: SlipMetaLookup): BookingCodeKind =>
  (derivedBaseOf(key, meta) ?? key) as BookingCodeKind;
/** [v6 phase 1] The display name of a slip kind: the fixed name, else the method's
 *  `slips_meta[kind].label`, else the key itself - never "undefined". */
export const slipNameOf = (kind: string, meta?: SlipMetaLookup): string =>
  (Object.hasOwn(SLIP_NAMES, kind) ? SLIP_NAMES[kind as BookingCodeKind] : undefined) ??
  meta?.[kind]?.label ??
  kind;
/** [v6 phase 1] A derived (non-Core) key's name: the method's meta label, else
 *  "<base name> (Top N)" from the suffix, e.g. "Top best 40 (Top 3)". */
export function derivedNameOf(key: string, meta?: SlipMetaLookup): string {
  const label = meta?.[key]?.label;
  if (label) return label;
  const base = derivedBaseOf(key, meta) ?? key;
  const suffix = key.startsWith(`${base}_`) ? key.slice(base.length + 1) : "";
  const top = /^TOP(\d+)$/.exec(suffix);
  return `${slipNameOf(base, meta)} (${top ? `Top ${top[1]}` : "Core"})`;
}
/** [v6 phase 1] Method file layout marker (`slip_layout`); a file without it is core-v1
 *  or older. Engine slip maths (`slips_meta`) are used only from ladder-v1 (and evidence-v1) on. */
export const usesMetaSlipMaths = (file: {
  slip_layout?: unknown;
  method?: { slip_layout?: unknown } | undefined;
}): boolean =>
  /^(?:ladder|evidence|stats)-v\d+$/.test(
    String(file.slip_layout ?? file.method?.slip_layout ?? "")
  );
/** [v7 phase 4] True for an evidence-v1 (or later evidence) method file: the ladder-style walk and
 *  maths of `usesMetaSlipMaths`, with Evidence Top 40 first and Top best 40 as the price-only reference. */
export const isEvidenceLayout = (file: {
  slip_layout?: unknown;
  method?: { slip_layout?: unknown } | undefined;
}): boolean => /^evidence-v\d+$/.test(String(file.slip_layout ?? file.method?.slip_layout ?? ""));
/** [stats-v1] True for a stats-v1 (or later stats) method file: the ladder-style walk and maths, Stats Best
 *  first, one slip per statistical story, Top best 40 built as the price-only benchmark (not booked). */
export const isStatsLayout = (file: {
  slip_layout?: unknown;
  method?: { slip_layout?: unknown } | undefined;
}): boolean => /^stats-v\d+$/.test(String(file.slip_layout ?? file.method?.slip_layout ?? ""));
/** [v6 phase 1] Rollback switch: `ORACLE_SLIP_ORDER=off` ignores the file's `slip_order`. */
export const SLIP_ORDER_ENV = "ORACLE_SLIP_ORDER";

export const isSevenKind = (kind: string): kind is SevenSlipKind =>
  (SLIP_KINDS_SEVEN as readonly string[]).includes(kind);
export const isThemedKind = (kind: string): kind is ThemedSlipKind =>
  (SLIP_KINDS_THEMED as readonly string[]).includes(kind);
export const isElevenKind = (kind: string): kind is ElevenSlipKind =>
  (SLIP_KINDS_ELEVEN as readonly string[]).includes(kind);

/** Which delivery set a method file uses: the current eleven when any of the
 *  seven §23.5 keys is present in `slips` or `slips_meta` (or `method.seven`),
 *  else the retired eleven, else the legacy five. */
export function slipKindsOf(file: {
  slips?: object | undefined;
  slips_meta?: object | undefined;
  method?: { seven?: unknown } | undefined;
}): readonly BookingCodeKind[] {
  const hasSeven = (o: object | undefined): boolean =>
    !!o && typeof o === "object" && SLIP_KINDS_SEVEN.some((k) => k in o);
  if (hasSeven(file.slips) || hasSeven(file.slips_meta) || file.method?.seven === true)
    return SLIP_KINDS;
  const has = (o: object | undefined): boolean =>
    !!o && typeof o === "object" && SLIP_KINDS_ELEVEN.some((k) => k in o);
  return has(file.slips) || has(file.slips_meta) ? SLIP_KINDS_ELEVEN : SLIP_KINDS_LEGACY;
}

/** Human (plain-English) names for captions / labels. */
export const SLIP_NAMES: Readonly<Record<BookingCodeKind, string>> = {
  ELITE_BANKERS: "Elite / Bankers",
  TOP39: "Top best 40", // [2026-10-28 D11] the key stays TOP39; only the label changed
  BTTS_GG: "BTTS/GG",
  GOALS_ONLY: "Goals",
  CORNERS_OVER: "Corners",
  MORNING_KO: "Morning kickoffs",
  EVENING_KO: "Evening kickoffs",
  HALVES: "Halves",
  RESULTS: "Defence & Results",
  RANDOM_25: "Random 25",
  LOWCONF: "Lower confidence",
  ELITE: "Elite Gate",
  GOALS_RICH: "Goals rich",
  OVER15: "Over 1.5",
  AH: "Asian Handicap",
  INSURANCE: "Insurance",
  MORNING: "Morning kickoffs 10:00-14:00 UTC",
  EVENING: "Evening kickoffs 14:00+ UTC",
  LONGSHOTS: "Long shots, odds 1.60+",
  RANDOM: "Random draw",
  GOALS_FAV: "Goals favourites, odds under 1.20",
  DC12: "Double Chance Home or Away",
  CORNERS: "Corners Only",
  BHU15_NO: "Both Halves Under 1.5 No",
  BANKERS: "Shortest-priced, all sources agree",
  GOALS: "Goals",
  GOALRICH: "Goal-rich",
  ACCA39: "ACCA 39",
  FULL: "Full board",
  // [v6 phase 2] fallback names; a ladder-v1 file's own `slips_meta[kind].label` is shown first
  PATTERN40: "Pattern 40",
  MULTISCORE: "Multiscore",
  LOTTERY: "Lottery — 40 legs",
  ODDS3: "3-odds",
  NONSENIOR: "Women's, youth & reserve",
  EVIDENCE40: "Evidence Top 40", // [v7 phase 4] evidence-v1 layout
  // [stats-v1] fallback names; the method's own `slips_meta[kind].label` is shown first
  STATS_BEST: "Stats Best 40",
  STATS_GOALS: "Stats: Goals",
  STATS_BTTS: "Stats: BTTS",
  STATS_TEAM_GOALS: "Stats: Team goals",
  STATS_RESULT_HANDICAP: "Stats: Result & handicap",
  STATS_HALVES: "Stats: Halves",
  STATS_CORRECT_SCORE: "Stats: Correct score",
  STATS_CORNERS: "Stats: Corners",
  STATS_CARDS: "Stats: Cards",
  STATS_SHOTS: "Stats: Shots",
  STATS_FOULS: "Stats: Fouls",
  STATS_OFFSIDES: "Stats: Offsides",
  STATS_PLAYER_SHOTS: "Stats: Player shots",
  LADDER_OVER15: "Ladder: Over 1.5 goals",
  LADDER_OVER25: "Ladder: Over 2.5 goals",
  LADDER_UNDER25: "Ladder: Under 2.5 goals",
  LADDER_BTTS_YES: "Ladder: Both teams to score",
  STATS_TOP20: "Top 20 (stats and market agree)",
  STATS_ODDS100: "100 odds (stats and market agree)",
  STATS_ODDS1000: "1000 odds (stats and market agree)",
};

/** [2026-11-01] The 50-leg ceiling (SportyBet accepts up to 50) — a MAXIMUM, never a quota. */
export const BOOKING_CODE_MAX_LEGS = 50;
/** [2026-10-28 D11] "Top best 40": TOP39 ALONE may carry 40 legs; the others keep their own ceilings (see SLIP_MAX_LEGS). */
export const TOP_BEST_MAX_LEGS = 40;

/** [2026-11-01] The booking pick limit for ONE slip: the larger of the contract's `caps.max_picks` and the
 *  kind's own SLIP_MAX_LEGS ceiling (Goals 50, Top best 40 = 40 ...). Without it the booking cap trims the extra legs. */
export function bookingMaxPicks(
  kind: string,
  contractMax: number,
  metaMax?: number | null
): number {
  const fixed = Object.hasOwn(SLIP_MAX_LEGS, kind)
    ? (SLIP_MAX_LEGS[kind as keyof typeof SLIP_MAX_LEGS] ?? 0)
    : kind === "EVIDENCE40"
      ? EVIDENCE40_MAX_LEGS // [v7 phase 4] a v6 kind with a fixed 40 (not in SLIP_MAX_LEGS: see SLIP_KINDS_EVIDENCE)
      : (SLIP_KINDS_STATS as readonly string[]).includes(kind)
        ? STATS_MAX_LEGS // [stats-v1] Stats Best and every story slip: up to 40
        : 0;
  // [v6 phase 2] ladder-v1 passes the BASE kind and the key's meta max_legs; the result never
  // passes the 50-leg booking limit. The two-argument (core-v1) call is unchanged.
  if (metaMax === undefined) return Math.max(contractMax, fixed);
  return Math.min(
    BOOKING_CODE_MAX_LEGS,
    Math.max(
      contractMax,
      fixed,
      typeof metaMax === "number" && Number.isFinite(metaMax) ? metaMax : 0
    )
  );
}

/** [v6 phase 2] Booking time budget (ms): `ORACLE_BOOKING_BUDGET_S`, a positive finite number of
 *  seconds, default 600. Used only for ladder-v1 files. */
export const BOOKING_BUDGET_ENV = "ORACLE_BOOKING_BUDGET_S";
export function bookingBudgetMs(env: NodeJS.ProcessEnv = process.env): number {
  const v = Number(env[BOOKING_BUDGET_ENV]);
  return (Number.isFinite(v) && v > 0 ? v : 600) * 1000;
}

/** [v6 phase 2] Booking priority of ladder-v1 keys (given in `slip_order` order): every full slip,
 *  then all `_TOP20`, `_TOP10`, `_TOP5`, `_TOP3` rungs, then the MULTISCORE rungs, then anything
 *  else. Plain English: when time runs out, the cut-downs are the ones left unbooked. */
export function bookingPriorityOf(keys: readonly string[], meta?: SlipMetaLookup): string[] {
  const out: string[] = [];
  const add = (k: string): void => {
    if (!out.includes(k)) out.push(k);
  };
  for (const k of keys) if (derivedBaseOf(k, meta) === null) add(k);
  for (const n of [20, 10, 5, 3])
    for (const k of keys) {
      const b = derivedBaseOf(k, meta);
      if (b !== null && b !== "MULTISCORE" && k === `${b}_TOP${n}`) add(k);
    }
  for (const k of keys) if (derivedBaseOf(k, meta) === "MULTISCORE") add(k);
  for (const k of keys) add(k);
  return out;
}

/** [v6 phase 2] Sort rank of a key in a ladder-v1 `slip_order`; an unknown key sorts last. */
export const slipOrderRank = (order: readonly string[], key: string): number => {
  const i = order.indexOf(key);
  return i < 0 ? Number.POSITIVE_INFINITY : i;
};

/** [§17.3 / METHOD_VERSION 2026-10-12.1] The two slips the report still shows but
 *  the runtime does NOT book by default: ACCA39 and FULL need every leg to win, so
 *  they are "optional long shots". Booked only when the run is started with
 *  `ORACLE_BOOK_LONG_SHOTS=on|true|1|yes` (contract/method_params.json
 *  `slips.long_shots.env`). */
export const LONG_SHOT_KINDS = ["ACCA39", "FULL"] as const;
export const BOOK_LONG_SHOTS_ENV = "ORACLE_BOOK_LONG_SHOTS";
export const isLongShotKind = (kind: string): boolean =>
  (LONG_SHOT_KINDS as readonly string[]).includes(kind);

/** `on|true|1|yes` (any case) turns long-shot booking on; anything else is off. */
export function parseBookLongShots(raw: string | undefined): boolean {
  return ["on", "true", "1", "yes"].includes((raw ?? "").trim().toLowerCase());
}
export function bookLongShotsEnabled(env: NodeJS.ProcessEnv = process.env): boolean {
  return parseBookLongShots(env[BOOK_LONG_SHOTS_ENV]);
}
/** caps.max_same_market_per_slip — legs of one `cap_type` per money slip. */
export const MAX_SAME_CAP_TYPE_PER_SLIP = 12;
/** Per-slip leg ceilings. FULL = null: spec §10.6 sets no count limit.
 *  [v6 phase 2] The v6 kinds have no fixed ceiling: their ceiling is the method's own
 *  `slips_meta[kind].max_legs` (contract 40/40/5/40), never above the 50-leg limit (slipCeiling). */
export const SLIP_MAX_LEGS: Readonly<Record<Exclude<BookingCodeKind, V6SlipKind>, number | null>> =
  {
    ELITE_BANKERS: 15, // §23.5: slips7.max_legs
    TOP39: TOP_BEST_MAX_LEGS,
    BTTS_GG: 40,
    GOALS_ONLY: BOOKING_CODE_MAX_LEGS,
    CORNERS_OVER: 40,
    MORNING_KO: 40,
    EVENING_KO: 40,
    HALVES: 40,
    RESULTS: 40,
    RANDOM_25: 25,
    LOWCONF: 40,
    ELITE: BOOKING_CODE_MAX_LEGS, // §18: slips.max_legs = 39 for every one of the eleven
    GOALS_RICH: BOOKING_CODE_MAX_LEGS,
    OVER15: BOOKING_CODE_MAX_LEGS,
    AH: BOOKING_CODE_MAX_LEGS,
    INSURANCE: BOOKING_CODE_MAX_LEGS,
    MORNING: BOOKING_CODE_MAX_LEGS,
    EVENING: BOOKING_CODE_MAX_LEGS,
    LONGSHOTS: BOOKING_CODE_MAX_LEGS,
    RANDOM: BOOKING_CODE_MAX_LEGS,
    GOALS_FAV: BOOKING_CODE_MAX_LEGS,
    DC12: BOOKING_CODE_MAX_LEGS,
    CORNERS: BOOKING_CODE_MAX_LEGS,
    BHU15_NO: BOOKING_CODE_MAX_LEGS, // [WP1] thirteenth code: the same 39-leg ceiling
    BANKERS: 6, // slips.bankers.max_legs
    GOALS: BOOKING_CODE_MAX_LEGS, // slips.goals.max_legs = 39 (§17.3, owner 2026-10-12)
    GOALRICH: BOOKING_CODE_MAX_LEGS, // slips.goalrich.max_legs = 39
    ACCA39: BOOKING_CODE_MAX_LEGS,
    FULL: null,
  };

/* ── [§18.1 / §18.3 / §19.5] per-slip booking rules ──────────────────────────── */

/** The slips whose odds floor is `slips.low_odds_floor` (1.01) instead of
 *  `booking.odds_min` (1.25) and that skip the per-market-type cap. */
export const LOW_FLOOR_KINDS: readonly string[] = ["OVER15", "GOALS_FAV"];

/** The numbers the per-leg rules need, loaded from `contract/method_params.json`
 *  by `loadBookingSafetyParams` (reprice.ts) - never hard-coded here. */
export interface SlipRuleConstants {
  /** slips.low_odds_floor (1.01). */
  lowOddsFloor: number;
  /** gates.odds_min_goalrich_over (1.10). */
  goalrichOverFloor: number;
  /** Gate % per slip: the minimum LIVE `p_vote - fair_live` that keeps a leg. */
  gateByKind: Readonly<Record<string, number>>;
  /** slips.longshots.odds_min (1.60): LONGSHOTS legs need live odds >= this. */
  longshotsOddsMin: number;
  /** slips.goals_fav.odds_max_exclusive (1.20): GOALS_FAV legs need live odds < this. */
  goalsFavOddsMaxExclusive: number;
  /** dc12.odds_min_exclusive (1.01): DC12 legs need live odds > this (strictly). */
  dc12OddsMinExclusive: number;
  /** gates.odds_max (3.20): LONGSHOTS and DC12 legs need live odds <= this. */
  oddsMax: number;
}

/** Contract market types / engine market ids of the §19.5 goal-rich Over 1.5 and
 *  Over 0.5 legs (FT total, total, home, away). `gates.goalrich_over_markets`
 *  spells the same four markets with display ids. */
const GOALRICH_OVER_TYPES = new Set([
  "over15",
  "over05",
  "team_home_over05",
  "team_away_over05",
  "ou_o15",
  "ou_o05",
  "tth_o05",
  "tta_o05",
]);

/** [§18.1] Legs that skip `caps.max_same_market_per_slip`: every goal market
 *  (`caps.goal_markets_uncapped`), every leg of OVER15 / GOALS_FAV (single-market
 *  families by definition), every leg of AH (`slips.ah.uncapped`) and CORNERS (a
 *  single-family slip too), and the full-time Double Chance "Home or Away" (DC12)
 *  in every slip. Only the 39-leg limit applies to them.
 *  [WP1] The BHU15_NO slip always counts the cap (same rule as the engine's
 *  `type_cap_exempt`): its legs count toward the 12-per-type cap whatever market
 *  they are. */
export function isTypeCapExempt(
  kind: BookingCodeKind,
  leg: Pick<SlipLeg, "marketType" | "marketId">
): boolean {
  // §23 (2026-10-15.1): no per-market-type cap in the seven slips.
  if (isSevenKind(kind)) return true;
  // [v6 phase 2] the ladder-v1 kinds (Multiscore is one market by design) are never type-capped.
  if (isV6Kind(kind)) return true;
  // [2026-11-02] the themed slips (Halves, Defence & Results, Random 25) hold up to 40 legs of one family by design;
  // the engine enforces its own 40% same-line cap, so the 12-per-cap_type rule would only trim the booked code away from the method slip.
  if (isThemedKind(kind)) return true;
  if (kind === "BHU15_NO") return false;
  return (
    isGoalMarketType(leg.marketType) ||
    (isElevenKind(kind) &&
      (LOW_FLOOR_KINDS.includes(kind) ||
        kind === "AH" || // slips.ah.uncapped (owner 2026-10-12): fills to 39 legs
        kind === "DC12" ||
        kind === "CORNERS" || // single-family Over-corners slip: fills to 39 legs like AH
        leg.marketType === "dc_12" ||
        leg.marketId === "dc_12"))
  );
}

export interface LegBookingRules {
  /** Booking odds floor for THIS leg (replaces `booking.odds_min`); absent = default. */
  oddsFloor?: number;
  /** True when the floor is strict (live odds must be ABOVE it: DC12 > 1.01). */
  oddsFloorExclusive?: boolean;
  /** Strict upper bound on the live odds (GOALS_FAV < 1.20); absent = none. */
  oddsCeilExclusive?: number;
  /** Inclusive upper bound on the live odds (LONGSHOTS / DC12 <= gates.odds_max); absent = none. */
  oddsCeil?: number;
  /** The slip's own live gate on `p_vote - fair_live`; absent = legacy EV-gate recheck. */
  gateMin?: number;
  /** True when the leg does not count against `caps.max_same_market_per_slip`. */
  typeCapExempt: boolean;
}

/** §18.1 / §18.3 / §19.5 for one leg of an eleven-slip method file (legacy kinds
 *  get only the goal-market cap exemption, as before). §23 (2026-10-15.1):
 *  seven-slip legs carry no odds floor/ceiling and no live gate (B11) — they
 *  book at whatever live price exists. */
export function legBookingRules(
  kind: BookingCodeKind,
  leg: Pick<SlipLeg, "marketType" | "marketId" | "goalRich">,
  k?: SlipRuleConstants
): LegBookingRules {
  const typeCapExempt = isTypeCapExempt(kind, leg);
  // `k` is optional so a seven-slip leg still gets its cap exemption when the
  // retired eleven-slip constants are gone from the contract.
  if (isSevenKind(kind) || !k) return { typeCapExempt };
  if (!isElevenKind(kind)) return { typeCapExempt };
  const gate = k.gateByKind[kind];
  // [§18.2] the slip's own odds window, re-applied at the live price.
  const oddsFloor = LOW_FLOOR_KINDS.includes(kind)
    ? k.lowOddsFloor
    : kind === "LONGSHOTS"
      ? k.longshotsOddsMin
      : kind === "DC12"
        ? k.dc12OddsMinExclusive
        : goalRichOverFloorOf(leg, k);
  return {
    typeCapExempt,
    ...(oddsFloor !== undefined ? { oddsFloor } : {}),
    ...(kind === "DC12" ? { oddsFloorExclusive: true } : {}),
    ...(kind === "GOALS_FAV" ? { oddsCeilExclusive: k.goalsFavOddsMaxExclusive } : {}),
    // [§18.2] LONGSHOTS / DC12 windows close at gates.odds_max (3.20) at the live price too.
    ...(kind === "LONGSHOTS" || kind === "DC12" ? { oddsCeil: k.oddsMax } : {}),
    ...(typeof gate === "number" ? { gateMin: gate } : {}),
  };
}

/** [§19.5] `gates.odds_min_goalrich_over` (1.10) for a goal-rich Over 1.5 / Over 0.5
 *  leg (FT total, home, away), else undefined (the default `booking.odds_min`). */
export function goalRichOverFloorOf(
  leg: Pick<SlipLeg, "marketType" | "marketId" | "goalRich">,
  k: Pick<SlipRuleConstants, "goalrichOverFloor">
): number | undefined {
  const grOver =
    leg.goalRich === true &&
    (GOALRICH_OVER_TYPES.has(String(leg.marketType ?? "")) ||
      GOALRICH_OVER_TYPES.has(String(leg.marketId ?? "")));
  return grOver ? k.goalrichOverFloor : undefined;
}

export interface TrimmedLeg {
  fixture: string;
  market: string;
  /** Why the leg is not on the slip. */
  reason: string;
}

export interface BookingCode {
  kind: SlipKey;
  label: string;
  legs: SlipLeg[];
  combinedOdds: number;
  /** Model hit probability Π p over the legs. */
  hitProbModel: number;
  /** Π q — the de-vigged fair hit probability, so model vs market is visible. */
  hitProbFair: number | null;
  /** Π (p · odds) − 1 — the multiplicative EV, NOT the sum of leg EVs. */
  evModel: number;
  /** Legs the method listed that this code did NOT carry, each with its reason,
   *  so a trimmed ticket can never shrink silently. */
  dropped?: TrimmedLeg[];
  /** [§17.3] True for ACCA39 / FULL: reported, but booked only on
   *  `ORACLE_BOOK_LONG_SHOTS=on`. */
  optionalLongShot?: boolean;
}

/** [§17.3] `method_<date>.json` -> `slips_meta[KIND]`, written by the engine. Every
 *  field may be absent (older engine output); readers fall back to the defaults. */
export interface MethodSlipMeta {
  max_legs?: number | null;
  optional_long_shot?: boolean;
  book_by_default?: boolean;
  /** Π fair over the slip's legs (market chance of winning). */
  fair_joint?: number | null;
  /** Π p over the slip's legs (model chance, p = value probability). */
  p_joint?: number | null;
  /** [§18.4] Π odds over the slip's legs as the engine planned it. */
  total_odds?: number | null;
  /** [§18.4] Planned leg count and the slip's plain-English rule. */
  legs?: number | null;
  description?: string;
  /** [2026-10-28 D6] On a `<KIND>_CORE` meta: the Full kind this Core is a prefix of. */
  core_of?: string;
  /** [v6 phase 1] On a derived meta: its base kind and rule ("core_of" or {first: N}). */
  derived_of?: string;
  derived_rule?: "core_of" | { first: number };
  /** [v6 phase 1] Display label and engine slip maths (avg_return = p_joint x total_odds). */
  label?: string;
  avg_return?: number | null;
  maths_source?: string;
  /** [v6 phase 2, ladder-v1] plain-English slip line, why a slip is empty, and the SportyBet
   *  multi-bet bonus (rate 0-1, payout multiplier, average return with the bonus). */
  honest_note?: string;
  reason?: string | null;
  n_legs?: number | null;
  bonus_rate?: number | null;
  bonus_multiplier?: number | null;
  avg_return_with_bonus?: number | null;
}
export type MethodSlipMetas = Partial<Record<SlipKey, MethodSlipMeta>>;

/** One entry of `method_<date>.json` → `slips.<KIND>[]`. */
export interface MethodSlipEntry {
  eventId: string;
  type_key?: string;
  tier?: string;
  odds?: number;
  /** [sharp plan step 2] The engine's fair odds for the leg; forwarded to Core legs for the price guard. */
  fair_odds?: number | null;
}
export type MethodSlips = Partial<Record<SlipKey, MethodSlipEntry[]>>;

/** The slice of a method candidate / pick this layer reads (spec §12). */
export interface MethodCandidateLike {
  type_key: string;
  cat?: string;
  side?: string;
  cap_type?: string;
  contract_market_type?: string | null;
  odds: number;
  fair?: number | null;
  p?: number | null;
  push?: number | null;
  green?: readonly string[];
  tier?: string;
  pivot?: { from_type_key?: string } | null;
  market_id?: string;
  p_vote?: number | null;
  edge_vote?: number | null;
  dc12_screen?: Dc12ScreenLike | null;
}
export interface MethodRecordLike {
  eventId: string;
  home: string;
  away: string;
  league?: string | null;
  kickoff_utc?: string | null;
  labels?: { goal_rich?: boolean } | null;
  pick?: MethodCandidateLike | null;
  candidates?: readonly MethodCandidateLike[];
  /** [§20.10] Corner candidates live ONLY here (never in `candidates`). */
  corners?: { candidates?: readonly MethodCandidateLike[] | null } | null;
}

/** [§20.10] The non-pick candidates of a record a slip can reference: the main
 *  candidates, then the corner candidates (`corners.candidates`). */
export function recordCandidatesOf(rec: MethodRecordLike): MethodCandidateLike[] {
  const corners = rec.corners?.candidates;
  return [...(rec.candidates ?? []), ...(Array.isArray(corners) ? corners : [])];
}
/** `method_<date>.json` as far as the slips need it. */
export interface MethodFileLike {
  METHOD_VERSION?: string;
  slips?: Record<string, readonly MethodSlipEntry[] | undefined>;
  slips_meta?: Record<string, MethodSlipMeta | undefined>;
  records?: readonly MethodRecordLike[];
  seven?: boolean;
  method?: { seven?: unknown; slip_layout?: unknown; selection?: unknown } | undefined;
  /** [v6 phase 1] "core-v1" today; "ladder-v1" later. */
  slip_layout?: string;
  /** [v6 phase 1] Every slip key in booking / caption order. */
  slip_order?: readonly string[];
  slip_policy?: { extra_kinds?: unknown } | undefined;
}

export const methodLegKey = (eventId: string, typeKey: string): string => `${eventId}|${typeKey}`;

/** The market label the booking step parses — the same rule the engine uses
 *  for a board row (`directive_select._contract_row`): a full-time total is its
 *  side alone ("Over 2.5"), everything else is `<cat> <side>`. */
function methodLabel(c: MethodCandidateLike): string {
  const side = c.side ?? "";
  return c.cat === "Over/Under" ? side : `${c.cat ?? ""} ${side}`.trim();
}

function legOfCandidate(
  rec: MethodRecordLike,
  c: MethodCandidateLike,
  tier: string | undefined,
  pivotedFrom: string | null,
  sevenFile = false
): SlipLeg {
  const push = typeof c.push === "number" && c.push > 0 ? c.push : undefined;
  return {
    fixture: `${rec.home} v ${rec.away}`,
    league: rec.league ?? "",
    leagueFamily: rec.league ?? "",
    kickoffUtc: rec.kickoff_utc ?? null,
    market: methodLabel(c),
    marketType: c.contract_market_type ?? null,
    // [§23] seven-file (directive) legs book at whatever live price exists:
    // `modelProb` stays for the slip's displayed chance, but `skipPriceGuard`
    // keeps every price check off the leg and `buildSlipTicketPicks` withholds
    // `modelProb` from the binder, so its price rule cannot refuse.
    modelProb: c.p ?? null,
    ...(sevenFile ? { skipPriceGuard: true } : {}),
    marketFair: c.fair ?? null,
    odds: c.odds,
    corroborationCount: c.green?.length ?? 0,
    varianceBand: null,
    stakePct: null,
    track: tier === "SUPPORTED" ? "supported" : "value",
    pivotedFrom,
    eventId: rec.eventId,
    ...(push !== undefined ? { pushProb: push } : {}),
    ...(c.cap_type ? { capType: c.cap_type } : {}),
    typeKey: c.type_key,
    ...(tier ? { tier } : {}),
    ...(c.market_id ? { marketId: c.market_id } : {}),
    ...(typeof c.p_vote === "number" ? { pVote: c.p_vote } : {}),
    ...(rec.labels?.goal_rich === true ? { goalRich: true } : {}),
    ...(c.dc12_screen ? { dc12Screen: c.dc12_screen } : {}),
  };
}

/** Index every candidate of every record as a bookable leg, keyed by
 *  `eventId|type_key`. The record's pick is indexed first so its tier / pivot
 *  survive; the other candidates (e.g. a GOALS slip's alternative market for the
 *  fixture) fill the rest. */
export function methodLegIndex(file: MethodFileLike): Map<string, SlipLeg> {
  const out = new Map<string, SlipLeg>();
  const sevenFile =
    file.seven === true ||
    file.method?.seven === true ||
    slipKindsOf(file).some((k) => isSevenKind(k));
  for (const rec of file.records ?? []) {
    if (rec.pick) {
      out.set(
        methodLegKey(rec.eventId, rec.pick.type_key),
        legOfCandidate(
          rec,
          rec.pick,
          rec.pick.tier,
          rec.pick.pivot?.from_type_key ?? null,
          sevenFile
        )
      );
    }
    for (const c of recordCandidatesOf(rec)) {
      const k = methodLegKey(rec.eventId, c.type_key);
      if (!out.has(k)) out.set(k, legOfCandidate(rec, c, c.tier, null, sevenFile));
    }
  }
  return out;
}

/** The slips object of a parsed method file, restricted to the known kinds (the
 *  eleven, or the legacy five when the file is a legacy one) and to well-formed
 *  entries (anything else is ignored, never repaired). */
type SlipWalkFile = {
  slips?: object | undefined;
  slips_meta?: object | undefined;
  method?: { seven?: unknown; slip_layout?: unknown } | undefined;
  slip_layout?: unknown;
  slip_order?: unknown;
  slip_policy?: { extra_kinds?: unknown } | undefined;
};

/** [v6 phase 1] The keys of the file's `slip_order` this layer accepts, in that order, then
 *  any base kind of the delivery set the order left out (so it still states an omission).
 *  An order missing a key today's walk would build (e.g. a present `_CORE`) is ignored.
 *  A key is accepted when its base kind (itself, or `derivedBaseOf`) is a delivery-set kind
 *  or one of the file's extra kinds: `slip_policy.extra_kinds`, or a base named by a meta
 *  `derived_of` and present in the file. Null = no usable `slip_order` (or
 *  `ORACLE_SLIP_ORDER=off`): the caller keeps today's walk. */
function slipOrderKeysOf(file: SlipWalkFile): string[] | null {
  const order = file.slip_order;
  if (!Array.isArray(order) || (process.env[SLIP_ORDER_ENV] ?? "").trim().toLowerCase() === "off")
    return null;
  const meta = (file.slips_meta ?? {}) as SlipMetaLookup;
  const present = (k: string): boolean =>
    Object.hasOwn(meta, k) || (!!file.slips && Object.hasOwn(file.slips, k));
  const extra = new Set<string>(
    Array.isArray(file.slip_policy?.extra_kinds)
      ? file.slip_policy.extra_kinds.filter((k): k is string => typeof k === "string")
      : []
  );
  for (const m of Object.values(meta)) {
    const d = m?.derived_of;
    if (typeof d === "string" && present(d)) extra.add(d);
  }
  const kinds: readonly string[] = slipKindsOf(file);
  const out: string[] = [];
  for (const key of order) {
    if (typeof key !== "string" || out.includes(key)) continue;
    const base = derivedBaseOf(key, meta) ?? key;
    if (kinds.includes(base) || extra.has(base)) out.push(key);
  }
  // [v6 phase 2, F2] ladder-v1: the order IS the delivery set; the dropped kinds (Elite, Random 25,
  // Lower confidence) are not appended back as "not booked" slips.
  if (usesMetaSlipMaths(file)) {
    // ladder-v1 never falls back to today's walk (that walk would report Elite / Random 25 /
    // Lower confidence as omitted slips): a present slip the order leaves out is warned about,
    // and the given order is kept. A slip shown only (book_by_default false) is expected to be absent.
    const left = Object.keys(file.slips ?? {}).filter(
      (k) => !out.includes(k) && meta[k]?.book_by_default !== false
    );
    if (left.length > 0)
      _warnOnce(`[slips] ladder-v1 slip_order leaves out present slips: ${left.join(", ")}`);
    return out;
  }
  for (const k of kinds) if (!out.includes(k)) out.push(k);
  // An order that leaves out a key today's walk would build is not trusted (it would drop
  // that slip silently): today's walk runs instead.
  if (
    _todayKeysOf(file).some((k) => !!file.slips && Object.hasOwn(file.slips, k) && !out.includes(k))
  )
    return null;
  return out;
}

/** [v6 phase 2] One stderr warning per distinct message (the walks run several times per file). */
const _warned = new Set<string>();
function _warnOnce(msg: string): void {
  if (_warned.has(msg)) return;
  _warned.add(msg);
  process.stderr.write(`${msg}\n`);
}

/** Today's walk: each delivery-set kind, then its Core where the kind can carry one. */
const _todayKeysOf = (file: SlipWalkFile): string[] =>
  slipKindsOf(file).flatMap((k) => (CORE_ELIGIBLE.includes(k) ? [k, coreKeyOf(k)] : [k]));

export function methodSlipsOf(file: MethodFileLike): MethodSlips {
  const out: MethodSlips = {};
  const ordered = slipOrderKeysOf(file);
  if (ordered) {
    for (const key of ordered) {
      const arr = file.slips?.[key];
      if (!Array.isArray(arr)) continue;
      out[key] = arr.filter(
        (e): e is MethodSlipEntry => !!e && typeof e === "object" && typeof e.eventId === "string"
      );
    }
    return out;
  }
  for (const k of slipKindsOf(file)) {
    for (const key of CORE_ELIGIBLE.includes(k) ? [k, coreKeyOf(k)] : [k]) {
      const arr = file.slips?.[key];
      if (!Array.isArray(arr)) continue;
      out[key] = arr.filter(
        (e): e is MethodSlipEntry => !!e && typeof e === "object" && typeof e.eventId === "string"
      );
    }
  }
  return out;
}

const _legSig = (es: readonly MethodSlipEntry[]): string =>
  es
    .map((e) => methodLegKey(e.eventId, e.type_key ?? ""))
    .sort()
    .join("|");

/** [D6] The slip keys to build, in delivery order: every base kind, then its Core
 *  when the method wrote a NON-EMPTY Core whose leg set differs from the Full's.
 *  A Core identical to its Full is the same ticket twice, so it is booked once. */
export function slipKeysOf(file: SlipWalkFile): SlipKey[] {
  const slips = file.slips as Record<string, readonly MethodSlipEntry[] | undefined> | undefined;
  const keys: SlipKey[] = [];
  const ordered = slipOrderKeysOf(file);
  if (ordered) {
    // [v6 phase 1] A derived key is skipped when empty, or when its leg set equals its
    // base's (Full) or an earlier kept derived key's of the same base: the same ticket twice.
    const meta = (file.slips_meta ?? {}) as SlipMetaLookup;
    const seen = new Map<string, Set<string>>();
    for (const key of ordered) {
      const base = derivedBaseOf(key, meta);
      if (base === null) {
        keys.push(key);
        continue;
      }
      const arr = slips?.[key];
      if (!Array.isArray(arr) || arr.length === 0) continue;
      const sigs = seen.get(base) ?? new Set([_legSig(slips?.[base] ?? [])]);
      seen.set(base, sigs);
      const sig = _legSig(arr);
      if (sigs.has(sig)) continue;
      sigs.add(sig);
      keys.push(key);
    }
    return keys;
  }
  for (const k of slipKindsOf(file)) {
    keys.push(k);
    if (!CORE_ELIGIBLE.includes(k)) continue;
    const core = slips?.[coreKeyOf(k)];
    if (!Array.isArray(core) || core.length === 0) continue;
    if (_legSig(core) !== _legSig(slips?.[k] ?? [])) keys.push(coreKeyOf(k));
  }
  return keys;
}

/** The well-formed `slips_meta` entries of a method file (anything else ignored). */
export function methodSlipMetaOf(file: MethodFileLike): MethodSlipMetas {
  const out: MethodSlipMetas = {};
  const raw = file.slips_meta;
  if (!raw || typeof raw !== "object") return out;
  for (const key of slipOrderKeysOf(file) ?? _todayKeysOf(file)) {
    const m = raw[key];
    if (m && typeof m === "object") out[key] = m;
  }
  return out;
}

const _finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** [§17.3 / §18] Should this slip be booked? ACCA39/FULL (legacy profile only)
 *  need the long-shot env; every other slip - all eleven of §18 included - is
 *  booked by default and follows the method's `book_by_default` only when the
 *  engine explicitly wrote `false`. */
export function shouldBookSlip(
  kind: BookingCodeKind,
  meta: MethodSlipMeta | undefined,
  bookLongShots: boolean
): boolean {
  if (isLongShotKind(kind)) return bookLongShots;
  return meta?.book_by_default !== false;
}

/** [§17.3] Market-fair chance (Π fair) of a built slip: from its own legs when
 *  every leg carries a fair price, else the method's `fair_joint`. */
export function slipFairJoint(
  code: Pick<BookingCode, "hitProbFair">,
  meta: MethodSlipMeta | undefined
): number | null {
  if (code.hitProbFair != null && code.hitProbFair > 0) return code.hitProbFair;
  return _finite(meta?.fair_joint) && meta.fair_joint > 0 ? meta.fair_joint : null;
}

/** [§17.3, owner 2026-10-12] Goal markets are NOT capped per market type in any slip
 *  (`caps.goal_markets_uncapped`): Over/Under Over lines, team-total Overs, Goal
 *  Bounds and Both Halves Under 1.5 - No. Decided on the method's contract market
 *  type; only the 39-leg booking limit applies to them. */
export function isGoalMarketType(marketType: string | null | undefined): boolean {
  const mt = String(marketType ?? "").toLowerCase();
  return (
    /^(?:fh_|sh_)?(?:team_(?:home|away)_)?over_?\d+(?:_\d+)?$/.test(mt) ||
    /^gb_/.test(mt) ||
    mt === "bh_under15_no"
  );
}

/** The leg ceiling for a slip: the tighter of the fixed `SLIP_MAX_LEGS` and the
 *  method's own `slips_meta.max_legs` (never looser than the fixed one), except
 *  the seven kinds, which prefer the method's own value (capped at 39). */
export function slipCeiling(
  kind: BookingCodeKind,
  meta: MethodSlipMeta | undefined
): number | null {
  const m = _finite(meta?.max_legs) && meta.max_legs > 0 ? Math.floor(meta.max_legs) : null;
  // [v6 phase 1] A kind with no fixed ceiling (method-declared, e.g. MULTISCORE): the
  // method's own max_legs, never above the booking-code limit.
  if (!Object.hasOwn(SLIP_MAX_LEGS, kind))
    return Math.min(m ?? BOOKING_CODE_MAX_LEGS, BOOKING_CODE_MAX_LEGS);
  const fixed = SLIP_MAX_LEGS[kind as keyof typeof SLIP_MAX_LEGS];
  // [§23] seven kinds: the method's own `slips_meta[kind].max_legs` wins; the
  // fixed value (15 Elite / 39 others) is only the fallback when it is absent.
  // Never above the 39-leg booking-code limit.
  // [2026-10-28 D11] TOP39 alone may reach 40; the others stay at 39.
  if (isSevenKind(kind)) {
    return m === null
      ? fixed
      : Math.min(
          m,
          kind === "ELITE_BANKERS" ? BOOKING_CODE_MAX_LEGS : (fixed ?? BOOKING_CODE_MAX_LEGS)
        );
  }
  if (fixed === null) return m;
  return m === null ? fixed : Math.min(fixed, m);
}

const _prod = (xs: readonly number[]): number => xs.reduce((a, b) => a * b, 1);

/** Model / fair hit probability and MULTIPLICATIVE EV for a set of legs.
 *  `evModel` is Π(p·odds) − 1, never the sum of the leg EVs: an accumulator's
 *  legs compound (Whelan, "Why bookmakers love multi-leg bets"). */
function _score(
  legs: readonly SlipLeg[]
): Pick<BookingCode, "hitProbModel" | "hitProbFair" | "evModel"> {
  const hitProbModel = _prod(legs.map((l) => (l.modelProb != null ? l.modelProb : 0)));
  const fairKnown = legs.every((l) => l.marketFair != null);
  const hitProbFair = fairKnown ? _prod(legs.map((l) => l.marketFair as number)) : null;
  const evModel =
    _prod(legs.map((l) => (l.modelProb != null ? l.modelProb : 0) * Math.max(1, l.odds))) - 1;
  return { hitProbModel, hitProbFair, evModel };
}

export interface BuildMethodSlipsInput {
  slips: MethodSlips;
  /** [§17.3] The method's `slips_meta` (per-slip `max_legs` tightens the ceiling). */
  slipMeta?: MethodSlipMetas;
  legs: ReadonlyMap<string, SlipLeg>;
  /** eventId → why it is out (verifier DROP, removed from the board, ...). */
  exclude?: ReadonlyMap<string, string>;
  /** Restrict the walk to these kinds (default: the eleven, or the legacy five
   *  when `slips` carries none of the eleven keys; plus a distinct `_CORE` per
   *  kind when the method wrote one). */
  kinds?: readonly SlipKey[];
  /** [2026-10-28 D5] True for an hfpts method: the "no Under leg" defensive drop is
   *  off (the owner relaxed the rule). Default false = every other engine unchanged. */
  allowUnder?: boolean;
}

/** Turn the method's slip lists into the five codes, in method order, applying
 *  only the defensive checks in the file header. */
export function buildMethodSlipCodes(input: BuildMethodSlipsInput): {
  codes: BookingCode[];
  omissions: string[];
} {
  const codes: BookingCode[] = [];
  const omissions: string[] = [];
  const kinds = input.kinds ?? slipKeysOf({ slips: input.slips, slips_meta: input.slipMeta });
  for (const key of kinds) {
    // [D6] A `<KIND>_CORE` key books under its base kind's rules; only its label and
    // ticket kind differ.
    // [v6 phase 1] Any derived key (`_TOP<N>` too) books under its base kind's rules.
    const kind = baseKindOf(key, input.slipMeta);
    const isCore = isCoreKind(key);
    const isDerived = isDerivedKind(key, input.slipMeta);
    const entries = input.slips[key] ?? [];
    const legs: SlipLeg[] = [];
    const dropped: TrimmedLeg[] = [];
    const seenEvents = new Set<string>();
    const perType = new Map<string, number>();
    const ceiling = slipCeiling(kind, input.slipMeta?.[kind]);
    for (const e of entries) {
      const typeKey = e.type_key ?? "";
      const leg = input.legs.get(methodLegKey(e.eventId, typeKey));
      const why = (reason: string): void => {
        dropped.push({
          fixture: leg?.fixture ?? e.eventId,
          market: leg?.market ?? typeKey,
          reason,
        });
      };
      const out = input.exclude?.get(e.eventId);
      if (out !== undefined) {
        why(out);
      } else if (!leg) {
        why("no candidate record for this entry in the method file");
      } else if (!(leg.odds > 1)) {
        why(`unpriced leg (odds ${String(leg.odds)})`);
      } else if (
        input.allowUnder !== true &&
        leg.marketId !== "ou_u35" &&
        leg.marketId !== "ou_u45" &&
        leg.marketType !== "under35" &&
        leg.marketType !== "under45" &&
        (isUnderDesc(leg.market) || isUnderDesc(leg.marketType))
      ) {
        // [2026-10-11] each field on its own: `isUnderDesc` exempts "Both Halves Under 1.5 No" only when the
        // WHOLE string is that label, so the old `${market} ${marketType}` concatenation
        // ("Both Halves Under 1.5 No bh_under15_no") defeated the exemption and dropped that Over-type pick
        // from every booked slip as an "Under leg" (13 drops across the five codes on 2026-10-11).
        // [§23 / B12] Under 3.5 (ou_u35) and Under 4.5 (ou_u45) are allowed markets and ship.
        why("Under leg (owner rule 2 - never ships)");
      } else if (seenEvents.has(e.eventId)) {
        why("second leg on one fixture in the same slip");
      } else if (ceiling !== null && legs.length >= ceiling) {
        why(`over the ${ceiling}-leg ceiling for ${kind}`);
      } else if (
        leg.capType &&
        !isTypeCapExempt(kind, leg) &&
        (perType.get(leg.capType) ?? 0) >= MAX_SAME_CAP_TYPE_PER_SLIP
      ) {
        why(`cap_type ${leg.capType} already holds ${MAX_SAME_CAP_TYPE_PER_SLIP} legs`);
      } else {
        seenEvents.add(e.eventId);
        if (leg.capType && !isTypeCapExempt(kind, leg)) {
          perType.set(leg.capType, (perType.get(leg.capType) ?? 0) + 1);
        }
        // [sharp plan step 2, owner override: Core slips only] a Core leg is a copy that carries the engine's fair odds
        legs.push(
          isCore && typeof e.fair_odds === "number" && e.fair_odds > 1
            ? { ...leg, fairOdds: e.fair_odds }
            : leg
        );
      }
    }
    if (legs.length === 0) {
      omissions.push(
        `${key}: ${
          entries.length === 0
            ? "the method listed no qualifying legs today"
            : `all ${entries.length} method legs were dropped (${dropped[0]?.reason ?? "unknown"})`
        }`
      );
      continue;
    }
    // [D6] Core / Full tags appear only when the method wrote a distinct Core.
    const coreEntries = input.slips[coreKeyOf(kind)];
    const variant = isCore
      ? " (Core)"
      : CORE_ELIGIBLE.includes(kind) &&
          Array.isArray(coreEntries) &&
          coreEntries.length > 0 &&
          _legSig(coreEntries) !== _legSig(entries)
        ? " (Full)"
        : "";
    codes.push({
      kind: key,
      label: `${
        isDerived && !isCore
          ? derivedNameOf(key, input.slipMeta)
          : `${slipNameOf(kind, input.slipMeta)}${variant}`
      } (${legs.length})`,
      legs,
      combinedOdds: _prod(legs.map((l) => (l.odds > 1 ? l.odds : 1))),
      ..._score(legs),
      ...(dropped.length > 0 ? { dropped } : {}),
      ...(isLongShotKind(kind) ? { optionalLongShot: true } : {}),
    });
  }
  return { codes, omissions };
}

/* ── The active method slot (set by the engine facade after each run) ───────── */

export interface ActiveMethod {
  date: string;
  slips: MethodSlips;
  /** [§17.3] The method's `slips_meta`, when the facade carries it. */
  slipMeta?: MethodSlipMetas;
  legs: ReadonlyMap<string, SlipLeg>;
  /** Fixtures on the board when it was handed to the pipeline. A fixture here
   *  that is MISSING from the rows later passed to `buildSlipPolicy` /
   *  `buildBookingCodes` was removed after the fact (re-price, safety blacklist)
   *  and is excluded from every slip. */
  boardEventIds: ReadonlySet<string>;
  /** eventId → reason, applied unconditionally (verifier DROP verdicts). */
  excluded: ReadonlyMap<string, string>;
  /** [2026-10-28 D5] The method came from the hfpts engine: no Under-leg drop. */
  allowUnder?: boolean;
}

let activeMethod: ActiveMethod | null = null;

export function setActiveMethod(m: ActiveMethod | null): void {
  activeMethod = m;
}
export function getActiveMethod(): ActiveMethod | null {
  return activeMethod;
}

export interface MethodBuildOpts {
  nowUtc?: Date;
  /** Explicit method input; default = the active slot. */
  method?: ActiveMethod | null;
  /** Fixtures to leave out (eventIds), on top of the method's own exclusions. */
  exclude?: ReadonlySet<string>;
}

function codesFromRows(
  boardRows: readonly SlipRow[],
  opts: MethodBuildOpts
): { codes: BookingCode[]; omissions: string[] } {
  const m = opts.method === undefined ? activeMethod : opts.method;
  if (!m) {
    return {
      codes: [],
      omissions: SLIP_KINDS.map((k) => `${k}: method output unavailable - no slips built`),
    };
  }
  const exclude = new Map(m.excluded);
  const rowIds = new Set(boardRows.map((r) => r.eventId).filter((x): x is string => !!x));
  for (const id of m.boardEventIds) {
    if (!rowIds.has(id) && !exclude.has(id)) {
      exclude.set(id, "removed from the board before booking (live re-price / safety blacklist)");
    }
  }
  for (const id of opts.exclude ?? []) {
    if (!exclude.has(id)) exclude.set(id, "excluded by the caller (booking-safety blacklist)");
  }
  return buildMethodSlipCodes({
    slips: m.slips,
    legs: m.legs,
    exclude,
    ...(m.slipMeta ? { slipMeta: m.slipMeta } : {}),
    ...(m.allowUnder ? { allowUnder: true } : {}),
  });
}

/** The five codes for the CURRENT board. `boardRows` is only used to learn which
 *  board fixtures were removed since the engine handed the board over; membership
 *  and order come from the method output. `_maxLegs` is accepted for call
 *  compatibility — the per-slip ceilings are `SLIP_MAX_LEGS`. */
export function buildBookingCodes(
  boardRows: readonly SlipRow[],
  _maxLegs = BOOKING_CODE_MAX_LEGS,
  opts: MethodBuildOpts = {}
): BookingCode[] {
  return codesFromRows(boardRows, opts).codes;
}

/** The published slip block: the five codes, the union of their legs, and a
 *  stated omission for any code that did not qualify. The caption and the
 *  booking step read exactly this. */
export function buildSlipPolicy(
  boardRows: readonly SlipRow[],
  mode: Exclude<SlipPolicyMode, "off">,
  opts: MethodBuildOpts = {}
): SlipPolicy {
  const { codes, omissions } = codesFromRows(boardRows, opts);
  return {
    mode,
    codes,
    legs: codes.flatMap((c) => c.legs),
    ...(omissions.length > 0 ? { omissions } : {}),
  };
}
