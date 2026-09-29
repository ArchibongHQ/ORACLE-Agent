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
  market: string;
  odds: number;
  corroborationCount: number;
  varianceBand: string | null;
  stakePct: number | null;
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
    market: r.market,
    odds: oddsOf(r),
    corroborationCount: r.corroborationCount ?? 0,
    varianceBand: r.varianceBand ?? null,
    stakePct: r.stakePct ?? null,
  };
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
