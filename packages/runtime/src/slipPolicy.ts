/** [2026-10-02 — ORACLE overhaul B1] Booking slips: the SIX codes the owner
 *  acts on, and the leg join that feeds them.
 *
 *  WHAT CHANGED AND WHY. By 2026-10-02 the daily delivery carried EIGHT
 *  tickets — three singles, two 4-leg builders, a 39-leg "Full board", a Goals
 *  ticket and a DC ticket — while the Telegram caption carried no codes at all.
 *  Eight tickets is not a decision aid, and a code that lives only inside a
 *  document is a code nobody uses. Owner rulings R2/R3 fixed the set at four
 *  codes (Full Board, Goals Only, DC Only, ACCA Builder) and required all of
 *  them in the caption; §4.3a (2026-10-04) added the 5th (`supported`) and
 *  Phase 6 (2026-10-05) added the 6th (`lean`). `buildShadowSlip` (the singles
 *  + two 4-leg builders) and the `SINGLES_TYPES` set were deleted with the
 *  first change.
 *
 *  THE SET, IN ORDER (see `BookingCodeKind` and top39Pipeline's SLIP_ORDER):
 *      1. full-board    — every bookable Value/Banker row (≤ 39).
 *      2. goals-only    — the goals bucket.
 *      3. dc-only       — full-time 1X / 12 / X2.
 *      4. acca-builder  — top 5 by EV then edge, with its own floors.
 *      5. supported     — the Green-flag tier's own slip, 0% stake.
 *      6. lean          — [Phase 6] the near-zero-EV tier, 0% stake, booked for
 *                         REVIEW, never to bet.
 *
 *  LAWS ENFORCED IN CODE, NOT BY CONVENTION:
 *   - no Under leg ever (the shared `isUnderDesc` primitive);
 *   - tail-guarded rows, kicked-off rows and `lateSingleOnly` rows never slip
 *     (a leg the book rejects at kickoff is not a leg);
 *   - ≤ 39 legs on the Full Board (R1: a ceiling, never a quota);
 *   - the ACCA Builder takes at most 5 legs, one per fixture, ≤ 2 per league
 *     family, each ≥ +2% EV at ≥ 1.20 — because an accumulator COMPOUNDS every
 *     leg's margin, so a negative leg makes the whole ticket worse
 *     multiplicatively rather than adding a constant to it;
 *   - fewer than 3 qualifying ACCA legs ⇒ the code is omitted with a stated
 *     reason, never padded to five;
 *   - [Phase 6] no code may hold more than `MAX_DIRECTION_SHARE` of its legs on
 *     ONE direction (`directionOf` below) — the concentration cap;
 *   - [Phase 6] `lean` legs are stamped 0% stake: on a calibrated engine an
 *     EV < 0 row is a losing bet by construction, so the code exists to be
 *     REVIEWED, never played.
 *
 *  Pure, synchronous, no I/O. Deterministic: same rows ⇒ same six codes.
 */

import { isUnderDesc } from "@oracle/engine";

export type SlipPolicyMode = "off" | "shadow" | "on";

/** [2026-10-02 — overhaul R2/R3] `on` is now the DEFAULT.
 *  The six booking codes and the caption that carries them are owner RULINGS,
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
  /** League family, carried so the ACCA 2-per-family cap is auditable from
   *  the artifact rather than only inside the builder that enforced it. */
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
}

/** [2026-10-02 B1] The published slip block: the SIX codes plus the leg table
 *  the booking agent and the HTML both read. */
export interface SlipPolicy {
  mode: Exclude<SlipPolicyMode, "off">;
  codes: BookingCode[];
  /** Every leg across every code, in code order — the booking union. */
  legs: SlipLeg[];
  /** Stated when a code was omitted rather than padded (e.g. ACCA < 3 legs). */
  omissions?: string[];
}

function oddsOf(r: Pick<SlipRow, "bookOdds" | "odds">): number {
  const o = r.bookOdds ?? r.odds ?? 0;
  return typeof o === "number" && Number.isFinite(o) ? o : 0;
}

/** Bookable legs: priced, unplayed, unguarded, never an Under.
 *  [2026-10-02 B1] Also never a `lateSingleOnly` row (S5): a leg the book
 *  rejects at kickoff is not a leg. */
function bookable(rows: readonly SlipRow[]): SlipRow[] {
  return rows.filter((r) => {
    if (oddsOf(r) <= 1) return false;
    if (r.stillToPlay === false) return false;
    if (r.tailGuarded === true) return false;
    if (r.lateSingleOnly === true) return false;
    const label = `${r.market ?? ""} ${r.marketType ?? ""}`;
    if (isUnderDesc(label)) return false;
    return true;
  });
}

function toLeg(r: SlipRow): SlipLeg {
  const pushProb = pushProbOf(r);
  return {
    fixture: `${r.home} v ${r.away}`,
    league: r.league ?? "",
    leagueFamily: r.leagueFamily ?? r.league ?? "",
    kickoffUtc: r.kickoffUtc ?? null,
    market: r.market,
    marketType: r.marketType ?? null,
    modelProb: r.pShip ?? r.modelProb ?? null,
    marketFair: r.marketFair ?? null,
    odds: oddsOf(r),
    corroborationCount: r.corroborationCount ?? 0,
    varianceBand: r.varianceBand ?? null,
    stakePct: r.stakePct ?? null,
    track: r.track ?? null,
    pivotedFrom: r.pivotedFrom ?? null,
    ...(r.eventId ? { eventId: r.eventId } : {}),
    ...(pushProb != null ? { pushProb } : {}),
  };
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
      ...(l.modelProb != null && l.modelProb > 0 ? { modelProb: l.modelProb } : {}),
      ...(l.pushProb != null && l.pushProb > 0 ? { pushProb: l.pushProb } : {}),
      tier: "qualified",
      ...(eventId ? { eventId } : {}),
    });
  }
  return { picks, unmatchedLegs };
}

/** [2026-10-02 — ORACLE overhaul B1] The SIX delivered booking codes.
 *
 *  Supersedes the open-ended ticket list, which by 2026-10-02 had grown to eight
 *  tickets: 3 singles + Builder 1 + Builder 2 + Full board (39 legs) + Goals
 *  only + DC/1-2 only. Owner ruling R2 fixed the set at four and R3 required all
 *  of them in the Telegram caption; the owner has since amended it twice —
 *  §4.3a (2026-10-04) added `supported`, Phase 6 (2026-10-05) added `lean`.
 *
 *    1. Full Board   — every bookable board row (<= 39), in board order.
 *    2. Goals Only   — the goals bucket (bucketOf below).
 *    3. DC Only      — full-time 1X / 12 / X2 (OD-2 controls the 2H-DC legs).
 *    4. ACCA Builder — top 5 by EV then edge, with its own floors.
 *    5. Supported    — [2026-10-04, owner amendment, plan §4.3a] the Green-flag
 *                      supported tier's OWN slip. Codes 1-4 are built from Value +
 *                      Banker rows ONLY; a Supported row (0% stake, no price edge)
 *                      is never a leg of those. Combined Value + Banker + Supported
 *                      <= 39, Value/Banker first; X' > 0 rows never qualify.
 *    6. Lean         — [Phase 6] the near-zero-EV tier's OWN slip, at 0% stake.
 *                      Codes 1-4 still carry these rows (they are real board rows
 *                      with a real, negative price edge); what `lean` adds is the
 *                      REVIEW surface — the same rows, isolated, labelled and
 *                      explicitly not-to-be-bet. Booked, never staked.
 *
 *  Deleted in the first change: buildShadowSlip + SINGLES_TYPES, the singles and
 *  the two 4-leg builders. A 39-leg Full Board at ~12,400 has a model hit
 *  probability around 0.05% even on the engine's own inflated numbers, so it is a
 *  reporting artifact, not a bet; the three narrower codes are the actionable
 *  tickets.
 *
 *  [Phase 6] EVERY code additionally passes the concentration cap
 *  (`MAX_DIRECTION_SHARE`), which can drop legs from any of the six.
 */
export type BookingCodeKind =
  | "full-board"
  | "goals-only"
  | "dc-only"
  | "acca-builder"
  | "supported"
  | "lean";

export interface BookingCode {
  kind: BookingCodeKind;
  label: string;
  legs: SlipLeg[];
  combinedOdds: number;
  /** Model hit probability Π p_ship over the legs (B1/B3 report it). */
  hitProbModel: number;
  /** Π q — the de-vigged fair hit probability, so model vs market is visible. */
  hitProbFair: number | null;
  /** Π (p_ship · odds) − 1 — the multiplicative EV, NOT the sum of leg EVs. */
  evModel: number;
  /** [Phase 6] Legs this code DROPPED, each with its reason. Present only when
   *  the concentration cap (or a per-code ceiling) removed at least one leg, so
   *  a trimmed ticket can never shrink silently. */
  dropped?: TrimmedLeg[];
}

/** Max legs on any delivered booking code. R1: 39 is a ceiling for the BOARD,
 *  and the delivered full-board code carries the same set, so it is the same 39. */
export const BOOKING_CODE_MAX_LEGS = 39;

/** ACCA Builder (R2 #4): top N board rows by EV then edge. */
export const ACCA_BUILDER_LEGS = 5;
/** Own floors, deliberately stricter than the board's: an accumulator compounds
 *  every leg's margin, so a leg at -1% EV makes the whole ticket worse
 *  multiplicatively (Whelan, "Why bookmakers love multi-leg bets"). */
export const ACCA_MIN_EV = 0.02;
export const ACCA_MIN_ODDS = 1.2;
/** <= 2 legs per league family, and never two legs from the same fixture. */
export const ACCA_MAX_PER_LEAGUE_FAMILY = 2;
/** Fewer than 3 qualifying legs ⇒ omit the code and say so; never pad. */
export const ACCA_MIN_LEGS = 3;
/** OD-2 (default): 2nd-half DC legs ride the Full Board, never the DC-Only code.
 *  Set the flag to include them — full-time 1X/12/X2 is the stated default. */
export const DC_ONLY_INCLUDES_SECOND_HALF = false;

const GOALS_MARKET_TYPES = new Set([
  "over15",
  "over25",
  "over35",
  // NOTE: no under* entries — Unders never ship (bookable() filters them),
  // so listing them here would imply a goals bucket that can never fill.
  "fh_over05",
  "fh_over15",
  "fh_over25",
  "sh_over05",
  "sh_over15",
  "sh_over25",
  "team_home_over05",
  "team_home_over15",
  "team_away_over05",
  "team_away_over15",
  "btts",
  "btts_yes",
  "btts_no",
  "shots_over_6_5",
]);

const DC12_MARKET_TYPES = new Set([
  "dc",
  "double_chance",
  "dc_1x",
  "dc_12",
  "dc_x2",
  "dc12",
  "dc1x",
  "dcx2",
  // [2026-10-02 B1/OD-2] 2H-DC legs are FULL-TIME Double Chance's half-time
  // sibling. They bucket here (so they still ride Full Board and are never
  // mis-bucketed) but are EXCLUDED from the DC-Only code by default — the
  // stated owner decision is "DC Only (1X/12/X2)", full time.
  "sh_dc_1x",
  "sh_dc_12",
  "sh_dc_x2",
  "dnb",
]);

/** Full-board-only by design (not goals, not DC12 — but shippable). */
const FULL_BOARD_ONLY_MARKET_TYPES = new Set([
  "1",
  "x",
  "2",
  "1x2",
  "home",
  "draw",
  "away",
  "ah_home_minus05",
  "ah_away_minus05",
  "ah_home_plus05",
  "ah_away_plus05",
]);

/** Family-aware classifier for the three booking buckets.
 *
 *  Exact membership in the three sets is consulted FIRST (those encode
 *  deliberate per-line decisions and must never be overridden), then the
 *  ENGINE'S OWN market families are mapped by prefix. A marketType matching
 *  neither still returns `null` and the caller STILL throws — so a genuinely
 *  new MARKET FAMILY is surfaced for a human, while a new LINE inside an
 *  already-known family (`corners_over_9_5`, `gb_home_0_1`, `shots_over_4_5`,
 *  `ah_away_minus15`, `dnb_home`, …) can never block the daily delivery again.
 *
 *  Regression this prevents (2026-10-01): the canonical HTML never rendered
 *  because `corners_over_7_5`, `gb_home_1_3` and `gb_away_1_3` tripped the hard
 *  error, the pipeline fell back to the (non-canonical) workbook flow, and the
 *  transport then refused that document — so NO report reached Telegram. The
 *  earlier enumeration only listed the 2026-09-29 slate's exact types, while
 *  the engine's MarketType union carries ~150 (the whole AH ladder, every
 *  corners/shots line, all goal-bounds bands). */
function bucketOf(marketType: string): "goals" | "dc12" | "full" | null {
  const s = marketType;
  if (GOALS_MARKET_TYPES.has(s)) return "goals";
  if (DC12_MARKET_TYPES.has(s)) return "dc12";
  if (FULL_BOARD_ONLY_MARKET_TYPES.has(s)) return "full";
  // ── Family prefixes (mirrors the engine's engineFamilyOf) ────────────────
  if (s === "dc1x_and_over25" || s === "dc12_and_over25" || s === "dcx2_and_over25") return "full"; // DC ∧ goals combos — neither a pure goals nor a pure DC leg
  if (s.startsWith("ah_")) return "full"; // entire Asian-handicap ladder
  if (s.startsWith("gb_")) return "goals"; // Goal Bounds (team goals band)
  if (s.startsWith("bh_")) return "goals"; // Both Halves Under 1.5
  if (s.startsWith("corners_")) return "full"; // corner totals (not goals / DC)
  if (s.startsWith("shots_")) return "goals"; // shots-on-target totals
  if (s.startsWith("team_")) return "goals"; // team totals
  if (s.startsWith("btts")) return "goals";
  if (s.startsWith("fh_")) return "goals"; // first-half totals
  if (s.startsWith("sh_")) return "goals"; // second-half totals (sh_dc_* caught above)
  if (s.startsWith("dc") || s.startsWith("dnb")) return "dc12";
  if (s.startsWith("over") || s.startsWith("under")) return "goals";
  if (
    s === "home_or_over25" ||
    s === "away_or_over25" ||
    s === "home_or_under25" ||
    s === "away_or_under25" ||
    s === "home_either_half" ||
    s === "away_either_half"
  )
    return "goals";
  if (
    s === "1" ||
    s === "x" ||
    s === "2" ||
    s === "1x2" ||
    s === "home" ||
    s === "draw" ||
    s === "away" ||
    s === "match_result" ||
    s === "match_result_draw" ||
    s === "home_to_qualify" ||
    s === "away_to_qualify" ||
    s.startsWith("htft_")
  )
    return "full"; // outright / qualification / half-time-full-time — full-board only
  return null;
}

const _prod = (xs: readonly number[]): number => xs.reduce((a, b) => a * b, 1);

/** Model / fair hit probability and MULTIPLICATIVE EV for a set of legs.
 *  `evModel` is Π(p·odds) − 1, never the sum of the leg EVs: an accumulator's
 *  legs compound, so a negative leg multiplies the ticket down rather than
 *  adding a constant to it (Whelan, "Why bookmakers love multi-leg bets"). */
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

/** [R2 #4] ACCA Builder legs: top 5 board rows by EV then edge (OD-3), with the
 *  builder's own floors. One leg per fixture, <= 2 per league family, and a
 *  kickoff lead time of at least +60 min (S5 — a leg the book will not accept
 *  by kickoff is not a leg).
 *
 *  Fewer than ACCA_MIN_LEGS qualifying ⇒ the caller omits the code and the
 *  caption states why. Never pad to five. */
export function selectAccaLegs(
  boardRows: readonly SlipRow[],
  opts: { nowUtc?: Date; minLegs?: number } = {}
): SlipLeg[] {
  const minLegs = opts.minLegs ?? ACCA_MIN_LEGS;
  const now = opts.nowUtc;
  const norm = (s: string): string =>
    s
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
  const fxKey = (r: SlipRow): string => `${norm(r.home)}|${norm(r.away)}`;

  const eligible = bookable(boardRows)
    .filter((r) => oddsOf(r) >= ACCA_MIN_ODDS)
    .filter((r) => (r.evShip ?? r.ev ?? null) != null && (r.evShip ?? r.ev ?? 0) >= ACCA_MIN_EV)
    .filter((r) => {
      if (!now || !r.kickoffUtc) return true;
      const ko = Date.parse(r.kickoffUtc);
      return Number.isFinite(ko) && ko >= now.getTime() + 60 * 60_000;
    })
    // OD-3: EV desc, edge desc. A stable tiebreak so the same board always
    // produces the same five.
    .sort(
      (a, b) =>
        (b.evShip ?? b.ev ?? 0) - (a.evShip ?? a.ev ?? 0) ||
        (b.edge ?? 0) - (a.edge ?? 0) ||
        fxKey(a).localeCompare(fxKey(b))
    );

  const legs: SlipRow[] = [];
  const seenFx = new Set<string>();
  const perFamily = new Map<string, number>();
  for (const r of eligible) {
    if (legs.length >= ACCA_BUILDER_LEGS) break;
    const k = fxKey(r);
    if (seenFx.has(k)) continue; // never two legs from the same fixture
    const fam = r.leagueFamily ?? r.league ?? "";
    if ((perFamily.get(fam) ?? 0) >= ACCA_MAX_PER_LEAGUE_FAMILY) continue;
    seenFx.add(k);
    perFamily.set(fam, (perFamily.get(fam) ?? 0) + 1);
    legs.push(r);
  }
  return legs.length >= minLegs ? legs.map(toLeg) : [];
}

/** [2026-10-04 §4.3a] A Green-flag-supported row (0% stake, no price edge). */
function isSupportedRow(r: SlipRow): boolean {
  return r.track === "supported" || r.tier === "supported";
}

/** [2026-10-04 §4.3a] Supported slip rows: bookable, X' = 0 (any X' > 0 is
 *  excluded), one per fixture, in board order, at most `cap` rows — `cap` is the
 *  room left under the combined 39 once Value + Banker rows are seated, so
 *  Value/Banker always take precedence and nothing is padded. */
function selectSupportedRows(boardRows: readonly SlipRow[], cap: number): SlipRow[] {
  if (cap <= 0) return [];
  const norm = (s: string): string =>
    s
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
  const seen = new Set<string>();
  const out: SlipRow[] = [];
  for (const r of bookable(boardRows.filter(isSupportedRow))) {
    if (out.length >= cap) break;
    if ((r.x ?? 0) > 0) continue;
    const k = `${norm(r.home)}|${norm(r.away)}`;
    if (seen.has(k)) continue;
    seen.add(k);
    out.push(r);
  }
  return out;
}

/* ══ Phase 6 — the LEAN tier (the 6th code) ══════════════════════════════════ */

/** [Phase 6] The lean band: `LEAN_MIN_EV <= EV < 0`. Today's "Tier B" — a row
 *  the engine priced, found no edge at, but could not exclude either. Outside
 *  the band on either side the row belongs elsewhere: at or above 0 it is a
 *  money row on codes 1-4; below `LEAN_MIN_EV` the engine's disagreement with
 *  the book is large enough that it is a bug or a data fault, not a near miss. */
export const LEAN_MIN_EV = -0.015;
/** [Phase 6] C ≥ `LEAN_MIN_CORROBORATION` — the engine's own VALUE_MIN_CORROBORATION.
 *  A near miss backed by one source is not a near miss, it is a guess. */
export const LEAN_MIN_CORROBORATION = 2;
/** [Phase 6] Ceiling on the lean slip. The code exists for REVIEW, so it is a
 *  sample, not a board: 10 rows is enough to see whether the tier is systematic
 *  and small enough that nobody mistakes it for a ticket. Never a quota — below
 *  `LEAN_MIN_LEGS` the code is omitted with a reason instead. */
export const LEAN_MAX_LEGS = 10;
/** [Phase 6] Fewer than this many qualifying rows ⇒ omit the code and say why.
 *  One row is not a "pattern", so a single −EV row never manufactures a code. */
export const LEAN_MIN_LEGS = 3;

/** [Phase 6] A lean row: bookable, C ≥ 2, in the band `LEAN_MIN_EV ≤ EV < 0`.
 *  Deliberately NOT gated on `track`/`tier`: the tier is derived from the
 *  row's own shipped EV + corroboration, so it cannot be switched on by a label
 *  and cannot drift away from the numbers that define it. */
export function isLeanRow(r: SlipRow): boolean {
  if (isSupportedRow(r)) return false; // the Supported tier owns the 5th code
  const ev = r.evShip ?? r.ev ?? null;
  if (ev == null || !Number.isFinite(ev)) return false;
  if (!(ev >= LEAN_MIN_EV && ev < 0)) return false;
  return (r.corroborationCount ?? 0) >= LEAN_MIN_CORROBORATION;
}

/** [Phase 6] Lean slip rows: bookable, C ≥ 2, in the band, one per fixture,
 *  best (least negative) EV first, at most `LEAN_MAX_LEGS`. Stamped 0% stake at
 *  the leg level by `toLeanLeg` — the code is BOOKED (so it can be reviewed
 *  against the real book, exactly like `supported`) but it is never staked. */
function selectLeanRows(boardRows: readonly SlipRow[]): SlipRow[] {
  const norm = (s: string): string =>
    s
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
  const seen = new Set<string>();
  const out: SlipRow[] = [];
  const eligible = bookable(boardRows.filter(isLeanRow)).sort(
    (a, b) =>
      ((b.evShip ?? b.ev ?? 0) as number) - ((a.evShip ?? a.ev ?? 0) as number) ||
      norm(a.home).localeCompare(norm(b.home))
  );
  for (const r of eligible) {
    if (out.length >= LEAN_MAX_LEGS) break;
    const k = `${norm(r.home)}|${norm(r.away)}`;
    if (seen.has(k)) continue;
    seen.add(k);
    out.push(r);
  }
  return out;
}

/** [Phase 6] A lean leg, forced to 0% stake. Same convention as the Supported
 *  slip: the leg is delivered and booked so a human (or the learning loop) can
 *  see what the engine considered and why, and the stake is 0 so no sizing rule
 *  anywhere can turn a losing-by-construction row into a bet. */
function toLeanLeg(r: SlipRow): SlipLeg {
  return { ...toLeg(r), stakePct: 0 };
}

/* ══ Phase 6 — the concentration cap ═════════════════════════════════════════ */

/** [Phase 6] No code may hold more than this share of its legs on ONE
 *  direction. Owner-approved 2026-10-05. */
export const MAX_DIRECTION_SHARE = 0.6;

/** The direction a leg claims — the axis the concentration cap counts along.
 *
 *  DEFINED FROM `marketType` FIRST, and from the label only as a fallback for a
 *  row with no marketType, because the two disagree in the fixtures: the engine
 *  emits a DC row whose display label still reads "Over 2.5 Goals" (the label
 *  carries the market family, the marketType carries the actual selection).
 *  Classifying from the label there would count a 1X leg as an Over leg.
 *
 *  The four directions, and WHY each one is what it is:
 *   - `over`  — a claim that MORE of something happens: goals/team goals/
 *               shots/corners totals Over, BTTS Yes, the `x or Over` combos.
 *               Its mirror (`under`) can never occur: `bookable()` filters every
 *               Under via the shared `isUnderDesc` primitive. It is still
 *               returned so the classifier reads honestly rather than by luck.
 *   - `home` / `away` — a claim that ONE side wins: the AH ladder, DNB, the
 *               outright result, goal-bounds bands, `to qualify`, either-half.
 *               A leg that backs only one side is the definition of a
 *               directional bet, so this is the axis that actually matters for a
 *               home/away pile-up.
 *   - `side`  — a leg that backs a SIDE but not exclusively: Double Chance
 *               (1X backs home+draw, 12 backs home+away, X2 backs draw+away).
 *               DC is counted as a direction of its own rather than folded into
 *               home or away: forcing 1X into "home" would make a legitimate
 *               "1X + X2 + 12" DC ticket look like a home pile-up, and folding
 *               it into `neutral` would let a DC-only slip be exempt from a cap
 *               that exists precisely to stop one claim dominating a ticket. So
 *               DC legs are capped among THEMSELVES: a DC-only code may not be
 *               all 1X.
 *   - `none`  — no direction at all (a market with no side and no total). Such a
 *               leg is uncapped AND never counts towards another direction's
 *               share, because it is not part of the concentration the cap is
 *               about. */
export type SlipDirection = "over" | "under" | "home" | "away" | "side" | "none";

export function directionOf(leg: {
  marketType?: string | null;
  market?: string | null;
}): SlipDirection {
  const mt = String(leg.marketType ?? "").toLowerCase();
  const label = `${leg.market ?? ""}`.toLowerCase();
  if (mt !== "") return directionOfMarketType(mt, label);
  // No marketType: fall back to the label, and only for the two claims it can
  // actually settle — a totals direction or a single side. Anything else stays
  // `none` rather than being guessed into a bucket.
  if (isUnderDesc(label)) return "under";
  if (/\bover\b/.test(label)) return "over";
  if (/\bhome\b/.test(label)) return "home";
  if (/\baway\b/.test(label)) return "away";
  return "none";
}

function directionOfMarketType(mt: string, label: string): SlipDirection {
  // FIRST MATCH WINS, and the DC rule is first, so a DC∧Over combo
  // (`dc1x_and_over25` = "Home/Draw & Over 2.5") counts as `side`, not `over`.
  //
  // [Review fix] An `mt.includes("and_over25") -> "over"` branch used to sit
  // near the bottom of this function with the comment "the Over leg dominates".
  // It was UNREACHABLE: every such marketType starts with `dc`, which the line
  // above already returns on. So the function stated two contradictory intents
  // and shipped the first one silently. The reading kept here is the DC policy
  // documented on `SlipDirection` — such a leg backs a DC side, so it is capped
  // among DC legs — and it is what the golden board already behaved as.
  //
  // FLAGGED, NOT DECIDED: counting these as `over` instead would put them in the
  // Over pile, which changes which legs the 60% cap drops on a board carrying
  // them. That is an owner-visible call on an approved rule, so it is recorded
  // here rather than made silently. Pinned by
  // `test/slipPolicy.test.ts > Phase 6 — directionOf`.
  //
  // TODO(OWNER): settle the DC∧Over direction. Until then `side` stands and the
  // test above pins it, so changing the reading means editing that test
  // deliberately rather than tripping a guard by accident.
  if (mt.startsWith("dc") || mt.startsWith("sh_dc")) return "side"; // 1X / 12 / X2
  if (mt.startsWith("dnb")) return mt.endsWith("away") ? "away" : "home";
  if (mt.startsWith("ah_")) return mt.includes("_away_") ? "away" : "home";
  if (mt.startsWith("gb_")) return mt.includes("_away_") ? "away" : "home"; // goal band
  if (mt === "home_or_over25" || mt === "away_or_over25") return "over"; // the Over leg wins
  if (mt === "home_or_under25" || mt === "away_or_under25") return "under";
  if (mt === "home_either_half" || mt === "away_either_half") {
    return mt.startsWith("home") ? "home" : "away";
  }
  if (mt === "home_to_qualify" || mt === "away_to_qualify")
    return mt.startsWith("home") ? "home" : "away";
  if (mt.startsWith("home")) return "home";
  if (mt.startsWith("away")) return "away";
  if (mt === "home" || mt === "1") return "home";
  if (mt === "away" || mt === "2") return "away";
  if (mt === "draw" || mt === "x") return "none"; // a lone draw backs neither side
  if (mt.startsWith("btts")) return mt === "btts_no" ? "under" : "over";
  if (mt.startsWith("under")) return "under";
  if (
    mt.startsWith("over") ||
    mt.startsWith("fh_") ||
    mt.startsWith("sh_") ||
    mt.startsWith("team_")
  )
    return "over";
  if (mt.startsWith("corners_") || mt.startsWith("shots_"))
    return mt.includes("under") ? "under" : "over";
  if (mt.startsWith("htft_")) return "side"; // HT/FT covers several outcomes
  // Unrecognised: use the label as a last resort, else `none` (never a guess).
  if (isUnderDesc(label)) return "under";
  if (/\bover\b/.test(label)) return "over";
  return "none";
}

/** A leg's shipped EV — the concentration cap drops the WEAKEST legs, so it
 *  needs the same number the tier tests use. Null when the row carries none, in
 *  which case the leg sorts last (it is the least evidenced). */
function legEvOf(l: SlipLeg): number | null {
  return typeof l.modelProb === "number" && l.odds > 1
    ? pushAwareEvOf(l.modelProb, l.pushProb ?? null, l.odds)
    : null;
}

/** The maximum number of legs one direction may hold inside a code of `total`
 *  legs: `floor(60% × total)`, floored at 1.
 *
 *  The floor of 1 is the one softening, and it is deliberate: without it a
 *  ONE-leg code would trim its only leg to nothing, so a valid narrow ticket
 *  (DC Only with a single 1X leg) would silently vanish instead of shipping.
 *  `floor` rather than `ceil` because a cap that rounds up does not cap — at
 *  three legs `ceil(1.8) = 2` lets 2/3 through, which is the pile-up the rule
 *  exists to stop. */
export function directionCapFor(total: number): number {
  if (total <= 0) return 0;
  return Math.max(1, Math.floor(total * MAX_DIRECTION_SHARE));
}

export interface TrimmedLeg {
  fixture: string;
  market: string;
  /** Which direction over-held, and the cap it breached. */
  reason: string;
}

/** [Phase 6] Apply the concentration cap to ONE code's legs. Pure: the returned
 *  array keeps the original order, and every dropped leg is returned with a
 *  stated reason so the code's `dropped` list is the audit trail.
 *
 *  Dropping is LOWEST-EV FIRST: the point of the cap is to reduce directional
 *  exposure, and it is the cheapest legs that should pay for it — a −1% Over and
 *  a +12% Over are not the same bet, and the cap exists precisely because the
 *  ticket's edge was concentrated along with its direction. */
function applyConcentrationCap(legs: readonly SlipLeg[]): {
  legs: SlipLeg[];
  dropped: TrimmedLeg[];
} {
  const dropped: TrimmedLeg[] = [];
  const byDirection = new Map<SlipDirection, SlipLeg[]>();
  for (const l of legs) {
    const d = directionOf(l);
    if (d === "none") continue; // uncapped, and not part of any direction's share
    const bucket = byDirection.get(d);
    if (bucket) bucket.push(l);
    else byDirection.set(d, [l]);
  }
  const cap = directionCapFor(legs.length);
  const keep = new Set<SlipLeg>();
  for (const l of legs) keep.add(l);
  for (const [direction, bucket] of byDirection) {
    if (bucket.length <= cap) continue;
    const excess = [...bucket]
      .sort(
        (a, b) =>
          (legEvOf(a) ?? Number.NEGATIVE_INFINITY) - (legEvOf(b) ?? Number.NEGATIVE_INFINITY)
      )
      .slice(0, bucket.length - cap);
    for (const l of excess) {
      keep.delete(l);
      const ev = legEvOf(l);
      dropped.push({
        fixture: l.fixture,
        market: l.market,
        reason:
          `concentration cap: ${direction} held ${bucket.length} of ${legs.length} legs ` +
          `(> ${(MAX_DIRECTION_SHARE * 100).toFixed(0)}%), ${cap} allowed; dropped lowest-EV first` +
          (ev == null ? " (no EV on the leg)" : ` (EV ${(ev * 100).toFixed(2)}%)`),
      });
    }
  }
  return { legs: legs.filter((l) => keep.has(l)), dropped };
}

export function buildBookingCodes(
  boardRows: readonly SlipRow[],
  maxLegs = BOOKING_CODE_MAX_LEGS,
  opts: { nowUtc?: Date } = {}
): BookingCode[] {
  // [2026-10-04 §4.3a] Split the board FIRST: codes 1-4 read Value + Banker rows
  // only, so a Supported row can never reach them by any path below.
  const moneyBoard = boardRows.filter((r) => !isSupportedRow(r));
  const bookableRows = bookable(moneyBoard);
  const supportedRows = selectSupportedRows(
    boardRows,
    Math.max(0, maxLegs - Math.min(moneyBoard.length, maxLegs))
  );
  // [Phase 6] Lean rows are a SUBSET of the money board (a −EV row is still a
  //  real board row), so they need no separate scan — but the code is only built
  //  when there are enough of them to be a pattern, never padded to LEAN_MAX.
  const leanRows = selectLeanRows(moneyBoard);
  const leanEligible = leanRows.length >= LEAN_MIN_LEGS;
  if (bookableRows.length === 0 && supportedRows.length === 0) return [];
  const unmapped = [...bookableRows, ...supportedRows].filter(
    (r) => bucketOf(String(r.marketType ?? "")) === null
  );

  if (unmapped.length > 0) {
    throw new Error(
      `[slipPolicy] ${unmapped.length} bookable leg(s) match no booking-code bucket — ` +
        `marketType(s): ${[...new Set(unmapped.map((r) => String(r.marketType)))].join(", ")}. ` +
        `Add them to GOALS_MARKET_TYPES, DC12_MARKET_TYPES or FULL_BOARD_ONLY_MARKET_TYPES; never skip silently.`
    );
  }
  /** Build a code and run the concentration cap over its legs. `label` is a
   *  function of the FINAL leg count so a trimmed code cannot advertise a size
   *  it no longer has. */
  const toCode = (
    kind: BookingCodeKind,
    label: (n: number) => string,
    rows: readonly SlipRow[],
    legs?: readonly SlipLeg[]
  ): BookingCode | null => {
    const raw: SlipLeg[] = legs ? [...legs] : rows.slice(0, maxLegs).map(toLeg);
    if (raw.length === 0) return null;
    const { legs: built, dropped } = applyConcentrationCap(raw);
    if (built.length === 0) return null; // a cap can never empty a code
    return {
      kind,
      label: label(built.length),
      legs: built,
      combinedOdds: _prod(built.map((l) => (l.odds > 1 ? l.odds : 1))),
      ..._score(built),
      ...(dropped.length > 0 ? { dropped } : {}),
    };
  };
  const out: BookingCode[] = [];
  // 1. Full Board — the whole money board, in board order. A reporting artifact,
  //    not a bet: its model hit probability is stated in the caption and the HTML
  //    so nobody mistakes it for an accumulator they should play.
  const full = toCode("full-board", (n) => `Full Board (${n})`, bookableRows);
  if (full) out.push(full);
  // 2. Goals Only.
  const goals = toCode(
    "goals-only",
    (n) => `Goals Only (${n})`,
    bookableRows.filter((r) => bucketOf(String(r.marketType ?? "")) === "goals")
  );
  // NOTE: every label states the leg count AFTER the concentration cap, so a
  // trimmed ticket never advertises a size it no longer has.
  if (goals) out.push(goals);
  // 3. DC Only — full-time 1X/12/X2 (OD-2: 2H-DC excluded by default).
  const dc = toCode(
    "dc-only",
    (n) => `DC Only (1X/12/X2) (${n})`,
    bookableRows.filter(
      (r) =>
        bucketOf(String(r.marketType ?? "")) === "dc12" &&
        (DC_ONLY_INCLUDES_SECOND_HALF || !String(r.marketType).startsWith("sh_dc"))
    )
  );
  if (dc) out.push(dc);
  // 4. ACCA Builder — the only genuinely actionable multi-leg ticket.
  const accaRows = selectAccaLegs(bookableRows, { nowUtc: opts.nowUtc });
  const acca =
    accaRows.length > 0 ? toCode("acca-builder", (n) => `ACCA Builder (${n})`, [], accaRows) : null;
  if (acca) out.push(acca);
  // 5. Supported — its own slip, built only from Supported rows (§4.3a).
  const supported = toCode("supported", (n) => `Supported (${n})`, supportedRows);
  if (supported) out.push(supported);
  // 6. Lean [Phase 6] — the near-zero-EV tier, at 0% stake. Below LEAN_MIN_LEGS
  //    it is omitted with a stated reason: one −EV row is a data point, not a
  //    pattern, and a code built to hold one row would read as a recommendation.
  if (leanEligible) {
    const lean = toCode("lean", (n) => `Lean (0% stake) (${n})`, [], leanRows.map(toLeanLeg));
    if (lean) out.push(lean);
  }
  return out;
}

/** The published slip block: the SIX codes, the union of their legs, and a
 *  stated omission for any code that did not qualify. The caption (B3) and the
 *  booking step (B2) read exactly this, so a code cannot be built for one and
 *  reported for the other. */
export function buildSlipPolicy(
  boardRows: readonly SlipRow[],
  mode: Exclude<SlipPolicyMode, "off">,
  opts: { nowUtc?: Date } = {}
): SlipPolicy {
  const codes = buildBookingCodes(boardRows, BOOKING_CODE_MAX_LEGS, opts);
  const omissions: string[] = [];
  const present = new Set(codes.map((c) => c.kind));
  const why = (kind: string, whyText: string): void => {
    if (!present.has(kind as BookingCodeKind)) omissions.push(`${kind}: ${whyText}`);
  };
  if (!present.has("full-board")) omissions.push("full-board: no bookable rows");
  if (!present.has("goals-only")) omissions.push("goals-only: no goals-bucket rows today");
  if (!present.has("dc-only")) omissions.push("dc-only: no full-time 1X/12/X2 rows today");
  why(
    "acca-builder",
    `fewer than ${ACCA_MIN_LEGS} legs at EV >= ${(ACCA_MIN_EV * 100).toFixed(1)}% and odds >= ${ACCA_MIN_ODDS} — omitted, not padded`
  );
  why(
    "supported",
    "no bookable Supported legs (X'=0) within the 39-leg ceiling — omitted, not padded"
  );
  // [Phase 6] The lean code is omitted, never padded. Stating the band means the
  // reader can tell "no near misses today" from "the tier is broken".
  why(
    "lean",
    `fewer than ${LEAN_MIN_LEGS} bookable rows with C >= ${LEAN_MIN_CORROBORATION} and EV in [${(LEAN_MIN_EV * 100).toFixed(1)}%, 0) — omitted, not padded`
  );
  return {
    mode,
    codes,
    legs: codes.flatMap((c) => c.legs),
    ...(omissions.length > 0 ? { omissions } : {}),
  };
}
