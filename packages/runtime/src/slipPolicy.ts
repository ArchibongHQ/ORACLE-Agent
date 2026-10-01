/** [EP2-8] Step-7 slip & stake policy — SHADOW ONLY in S2.
 *
 *  The prompt's own stake rule (Step 7): a singles volume layer (flat-stake
 *  the top-corroboration Over 1.5-type singles in the 1.15–1.30 band) plus at
 *  most two 2–4-leg builders from independent fixtures — never > 4 legs, no
 *  Unders ever, stake by variance band. This module COMPUTES and PUBLISHES
 *  that slip; the legacy booking path (`bookAccumulator` over every shipped
 *  row) keeps running untouched until the S3 flip. `off` (default) computes
 *  nothing (byte-identical artifact).
 *
 *  Laws enforced in code (not convention): legs ≤ 4 per builder (asserted),
 *  distinct fixtures across the whole slip, no Under legs ever (the shared
 *  `isUnderDesc` primitive), tail-guarded rows never slip legs (display-only
 *  under G3-on), kicked-off rows never slip legs. Fewer than 2 qualifying
 *  singles ⇒ refuse with a stated reason instead of padding.
 *
 *  Stake: the flat fraction is arbitrated by scripts/bankroll_montecarlo.mjs
 *  at flip time (owner decision D4). The shadow slip carries each leg's
 *  engine stakePct + its variance band so the arbitration has the full
 *  structure; `flatFractionPct` stays null until arbitrated — never invented.
 *
 *  Pure, synchronous, no I/O. Deterministic: same rows ⇒ same slip.
 */

import {
  EP2_SLIP_FLAT_PCT,
  EP2_SLIP_MAX_LEGS,
  EP2_SLIP_SINGLE_MAX_ODDS,
  EP2_SLIP_SINGLE_MIN_ODDS,
  isUnderDesc,
} from "@oracle/engine";

export type SlipPolicyMode = "off" | "shadow" | "on";

export function parseSlipPolicyMode(raw: string | undefined): SlipPolicyMode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "shadow" || v === "on") return v;
  return "off";
}

export const SLIP_POLICY_ENV = "ORACLE_SLIP_POLICY";

export function resolveSlipPolicyMode(): SlipPolicyMode {
  return parseSlipPolicyMode(process.env[SLIP_POLICY_ENV]);
}

/** Over 1.5-type singles: match Over 1.5 + team Over 1.5s (the volume layer). */
const SINGLES_TYPES = new Set(["over15", "team_home_over15", "team_away_over15"]);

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
  corroborationCount?: number | null;
  varianceBand?: string | null;
  stakePct?: number | null;
  stillToPlay?: boolean | null;
  tailGuarded?: boolean | null;
}

export interface SlipLeg {
  fixture: string;
  league: string;
  kickoffUtc: string | null;
  market: string;
  marketType: string | null;
  modelProb: number | null;
  odds: number;
  corroborationCount: number;
  varianceBand: string | null;
  stakePct: number | null;
  eventId?: string;
}

export interface SlipPolicy {
  mode: Exclude<SlipPolicyMode, "off">;
  singles: SlipLeg[];
  builders: SlipLeg[][];
  /** Combined odds per builder (product of leg odds). */
  builderOdds: number[];
  /** Singles flat fraction, arbitrated 2026-09-29 by bankroll_montecarlo.mjs
   *  (EP2_SLIP_FLAT_PCT law — never invented per slip). */
  flatFractionPct: number;
  refused?: string;
}

function oddsOf(r: SlipRow): number {
  const o = r.bookOdds ?? r.odds ?? 0;
  return typeof o === "number" && Number.isFinite(o) ? o : 0;
}

/** Bookable legs: priced, unplayed, unguarded, never an Under. */
function bookable(rows: readonly SlipRow[]): SlipRow[] {
  return rows.filter((r) => {
    if (oddsOf(r) <= 1) return false;
    if (r.stillToPlay === false) return false;
    if (r.tailGuarded === true) return false;
    const label = `${r.market ?? ""} ${r.marketType ?? ""}`;
    if (isUnderDesc(label)) return false;
    return true;
  });
}

function toLeg(r: SlipRow): SlipLeg {
  return {
    fixture: `${r.home} v ${r.away}`,
    league: r.league ?? "",
    kickoffUtc: r.kickoffUtc ?? null,
    market: r.market,
    marketType: r.marketType ?? null,
    modelProb: r.modelProb ?? null,
    odds: oddsOf(r),
    corroborationCount: r.corroborationCount ?? 0,
    varianceBand: r.varianceBand ?? null,
    stakePct: r.stakePct ?? null,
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
  tier: "qualified";
  eventId?: string;
}

export function buildSlipTicketPicks(
  legs: readonly SlipLeg[],
  eventIdByKey: Map<string, string>,
  isBannedEventId: (id: string) => boolean,
  flatPct: number,
  single: boolean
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
      stakePct: single ? flatPct : (l.stakePct ?? 0),
      confidence: l.modelProb ?? 0,
      tier: "qualified",
      ...(eventId ? { eventId } : {}),
    });
  }
  return { picks, unmatchedLegs };
}

const byCorrDesc = (a: SlipRow, b: SlipRow): number =>
  (b.corroborationCount ?? 0) - (a.corroborationCount ?? 0) ||
  `${a.home}|${a.away}|${a.market}`.localeCompare(`${b.home}|${b.away}|${b.market}`);

export function buildShadowSlip(
  boardRows: readonly SlipRow[],
  mode: Exclude<SlipPolicyMode, "off"> = "shadow"
): SlipPolicy {
  const pool = bookable(boardRows);
  const fxKey = (r: SlipRow): string => `${r.home}|${r.away}`;

  // Singles volume layer: top-corroboration Over 1.5-type singles in band.
  const singlesPool = pool
    .filter(
      (r) =>
        r.marketType != null &&
        SINGLES_TYPES.has(r.marketType) &&
        oddsOf(r) >= EP2_SLIP_SINGLE_MIN_ODDS &&
        oddsOf(r) <= EP2_SLIP_SINGLE_MAX_ODDS
    )
    .sort(byCorrDesc);
  if (singlesPool.length < 2) {
    return {
      mode,
      singles: [],
      builders: [],
      builderOdds: [],
      flatFractionPct: EP2_SLIP_FLAT_PCT,
      refused: `only ${singlesPool.length} qualifying Over 1.5-type single(s) in the 1.15–1.30 band (need ≥ 2) — stated instead of padded`,
    };
  }
  const usedFx = new Set(singlesPool.map(fxKey));
  const singles = singlesPool.map(toLeg);

  // Builders: up to two ≤4-leg combinators from top-corr picks on fixtures
  // not already used by the singles layer (independent fixtures throughout).
  const builderPool = pool.filter((r) => !usedFx.has(fxKey(r))).sort(byCorrDesc);
  const builders: SlipLeg[][] = [];
  const builderOdds: number[] = [];
  for (let b = 0; b < 2; b += 1) {
    const legs: SlipRow[] = [];
    const seen = new Set<string>();
    for (const r of builderPool) {
      if (legs.length >= EP2_SLIP_MAX_LEGS) break;
      const k = fxKey(r);
      if (seen.has(k) || usedFx.has(k)) continue;
      seen.add(k);
      legs.push(r);
    }
    if (legs.length < 2) break;
    for (const r of legs) usedFx.add(fxKey(r));
    builders.push(legs.map(toLeg));
    builderOdds.push(legs.reduce((p, r) => p * oddsOf(r), 1));
  }

  // Hard leg-cap assertion (in code, not convention): no builder over 4 legs.
  for (const bl of builders) {
    if (bl.length > EP2_SLIP_MAX_LEGS) {
      throw new Error(`[slipPolicy] builder has ${bl.length} legs — cap is ${EP2_SLIP_MAX_LEGS}`);
    }
  }

  return { mode, singles, builders, builderOdds, flatFractionPct: EP2_SLIP_FLAT_PCT };
}

/** The three delivered booking codes (owner 2026-09-30, v2 Phase 3).
 *  Replaces the open-ended ticket list (which grew to include a "full board"
 *  and a "mega-combo" informational ticket) with exactly three named,
 *  deterministic builders. Board ceiling is 50 in the pipeline, but the
 *  delivered full-board code caps at 39 legs max (owner: "everything
 *  qualified, count in label, 39 max").
 *
 *  Bucket assignment was validated against the real 2026-09-29 slate
 *  (.tmp/top39_final_2026-09-29.json: dc_12×18, over15×6, sh_dc_1x×4,
 *  fh_over05×3, sh_over05×3, sh_dc_12, team_away_over05, ah_home_minus05,
 *  team_home_over05, shots_over_6_5). Half/segment markets (fh_/sh_) ride
 *  with their full-time family. AH/1X2 legs are full-board-only by design.
 *  Anything outside ALL THREE sets is a HARD ERROR — never skip silently. */
export type BookingCodeKind = "full-board" | "goals-only" | "dc12-only";

export interface BookingCode {
  kind: BookingCodeKind;
  label: string;
  legs: SlipLeg[];
  combinedOdds: number;
}

/** Max legs on any delivered booking code (owner ruling in chat 2026-09-30:
 *  "everything qualified, count in label, 39 Max"). Deliberate asymmetry:
 *  the board ceiling stays 50 (`boardCounts.ceiling`) while a delivered code
 *  caps at 39 — do NOT "fix" this back to 50 without a new owner ruling. */
export const BOOKING_CODE_MAX_LEGS = 39;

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

export function buildBookingCodes(
  boardRows: readonly SlipRow[],
  maxLegs = BOOKING_CODE_MAX_LEGS
): BookingCode[] {
  const bookableRows = bookable(boardRows);
  if (bookableRows.length === 0) return [];
  const unmapped = bookableRows.filter((r) => bucketOf(String(r.marketType ?? "")) === null);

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
    rows: readonly SlipRow[]
  ): BookingCode | null => {
    const legs = rows.slice(0, maxLegs).map(toLeg);
    if (legs.length === 0) return null;
    return {
      kind,
      label,
      legs,
      combinedOdds: legs.reduce((p, l) => p * (l.odds > 1 ? l.odds : 1), 1),
    };
  };
  const out: BookingCode[] = [];
  const full = toCode(
    "full-board",
    `Full board (${Math.min(bookableRows.length, maxLegs)} legs)`,
    bookableRows
  );
  if (full) out.push(full);
  const goals = toCode(
    "goals-only",
    "Goals only",
    bookableRows.filter((r) => bucketOf(String(r.marketType ?? "")) === "goals")
  );
  if (goals) out.push(goals);
  const dc = toCode(
    "dc12-only",
    "DC / 1-2 only",
    bookableRows.filter((r) => bucketOf(String(r.marketType ?? "")) === "dc12")
  );
  if (dc) out.push(dc);
  return out;
}
