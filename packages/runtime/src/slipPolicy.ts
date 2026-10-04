/** [2026-10-02 — ORACLE overhaul B1] Booking slips: the four codes the owner
 *  acts on, and the leg join that feeds them.
 *
 *  WHAT CHANGED AND WHY. By 2026-10-02 the daily delivery carried EIGHT
 *  tickets — three singles, two 4-leg builders, a 39-leg "Full board", a Goals
 *  ticket and a DC ticket — while the Telegram caption carried no codes at all.
 *  Eight tickets is not a decision aid, and a code that lives only inside a
 *  document is a code nobody uses. Owner rulings R2/R3 fix the set at exactly
 *  four codes (Full Board, Goals Only, DC Only, ACCA Builder) and require all
 *  four in the caption. `buildShadowSlip` (the singles + two 4-leg builders)
 *  and the `SINGLES_TYPES` set are deleted in the same change.
 *
 *  LAWS ENFORCED IN CODE, NOT BY CONVENTION:
 *   - no Under leg ever (the shared `isUnderDesc` primitive);
 *   - tail-guarded rows, kicked-off rows and `lateSingleOnly` rows never slip
 *     (a leg the book rejects at kickoff is not a leg);
 *   - ≤ 39 legs on the Full Board (R1: a ceiling, never a quota);
 *   - the ACCA Builder takes at most 5 legs, one per fixture, ≤ 2 per league
 *     family, each ≥ +2% EV at ≥ 1.20 — because an accumulator COMPUNDS every
 *     leg's margin, so a negative leg makes the whole ticket worse
 *     multiplicatively rather than adding a constant to it;
 *   - fewer than 3 qualifying ACCA legs ⇒ the code is omitted with a stated
 *     reason, never padded to five.
 *
 *  Pure, synchronous, no I/O. Deterministic: same rows ⇒ same four codes.
 */

import { isUnderDesc } from "@oracle/engine";

export type SlipPolicyMode = "off" | "shadow" | "on";

/** [2026-10-02 — overhaul R2/R3] `on` is now the DEFAULT.
 *  The four booking codes and the caption that carries them are owner RULINGS,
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
}

/** [2026-10-02 B1] The published slip block: the four codes plus the leg table
 *  the booking agent and the HTML both read. */
export interface SlipPolicy {
  mode: Exclude<SlipPolicyMode, "off">;
  codes: BookingCode[];
  /** Every leg across every code, in code order — the booking union. */
  legs: SlipLeg[];
  /** Stated when a code was omitted rather than padded (e.g. ACCA < 3 legs). */
  omissions?: string[];
}

function oddsOf(r: SlipRow): number {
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
  };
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
      tier: "qualified",
      ...(eventId ? { eventId } : {}),
    });
  }
  return { picks, unmatchedLegs };
}

/** [2026-10-02 — ORACLE overhaul B1] The four delivered booking codes.
 *
 *  Supersedes the open-ended ticket list, which by 2026-10-02 had grown to eight
 *  tickets: 3 singles + Builder 1 + Builder 2 + Full board (39 legs) + Goals
 *  only + DC/1-2 only. Owner ruling R2 fixes the set at exactly four, and R3
 *  requires all four to appear in the Telegram caption beside the HTML.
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
 *
 *  Deleted in the same change: buildShadowSlip + SINGLES_TYPES, the singles and
 *  the two 4-leg builders. A 39-leg Full Board at ~12,400 has a model hit
 *  probability around 0.05% even on the engine's own inflated numbers, so it is a
 *  reporting artifact, not a bet; the three narrower codes are the actionable
 *  tickets.
 */
export type BookingCodeKind =
  | "full-board"
  | "goals-only"
  | "dc-only"
  | "acca-builder"
  | "supported";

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
    _prod(legs.map((l, i) => (l.modelProb != null ? l.modelProb : 0) * Math.max(1, l.odds))) - 1;
  void i_unused(hitProbFair);
  return { hitProbModel, hitProbFair, evModel };
}

// Tiny helper so the unused-variable intent stays explicit rather than a
// `void` dance at each site.
function i_unused<T>(_v: T): null {
  return null;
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
  const toCode = (
    kind: BookingCodeKind,
    label: string,
    rows: readonly SlipRow[],
    legs?: readonly SlipLeg[]
  ): BookingCode | null => {
    const built: SlipLeg[] = legs ? [...legs] : rows.slice(0, maxLegs).map(toLeg);
    if (built.length === 0) return null;
    return {
      kind,
      label,
      legs: built,
      combinedOdds: _prod(built.map((l) => (l.odds > 1 ? l.odds : 1))),
      ..._score(built),
    };
  };
  const out: BookingCode[] = [];
  // 1. Full Board — the whole money board, in board order. A reporting artifact,
  //    not a bet: its model hit probability is stated in the caption and the HTML
  //    so nobody mistakes it for an accumulator they should play.
  const full = toCode(
    "full-board",
    `Full Board (${Math.min(bookableRows.length, maxLegs)})`,
    bookableRows
  );
  if (full) out.push(full);
  // 2. Goals Only.
  const goals = toCode(
    "goals-only",
    "Goals Only",
    bookableRows.filter((r) => bucketOf(String(r.marketType ?? "")) === "goals")
  );
  if (goals) out.push(goals);
  // 3. DC Only — full-time 1X/12/X2 (OD-2: 2H-DC excluded by default).
  const dc = toCode(
    "dc-only",
    "DC Only (1X/12/X2)",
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
    accaRows.length > 0
      ? toCode("acca-builder", `ACCA Builder (${accaRows.length})`, [], accaRows)
      : null;
  if (acca) out.push(acca);
  // 5. Supported — its own slip, built only from Supported rows (§4.3a).
  const supported = toCode("supported", `Supported (${supportedRows.length})`, supportedRows);
  if (supported) out.push(supported);
  return out;
}

/** The published slip block: the four codes, the union of their legs, and a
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
  return {
    mode,
    codes,
    legs: codes.flatMap((c) => c.legs),
    ...(omissions.length > 0 ? { omissions } : {}),
  };
}
