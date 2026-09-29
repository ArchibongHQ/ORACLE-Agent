/** [EP2-6] Selection Policy v2 — goals-preference fill, tier bars, caps, N=39.
 *
 *  S2 STATUS: SHADOW CENSUS ONLY. Nothing here ships, books, or re-ranks the
 *  delivered board: `buildBoardPolicyCensus` reads the deduped pool and
 *  reports what the v2 fill WOULD board (with per-row tier/slot/drop-reason
 *  overlays). The S3 flip wires the board to this fill behind
 *  ORACLE_SELECTION_V2=on. `off` (default) computes nothing (byte-identical).
 *
 *  Fill law (prompt Step 6, pinned by EP2_BOARD_* / EP2_TIER_* laws):
 *    1. Tier bars → policy tier A/B/C (A = prob ≥ .80 ∧ EV > 0 ∧ corr ≥ 3;
 *       B = ≥ .70 ∧ ≥ +.03 ∧ ≥ 2; C = ≥ .45 ∧ ≥ +.15 ∧ ≥ 2). Failing all bars
 *       ⇒ dropped `tier_bar`. (The engine's conviction tier A–E is a
 *       different axis; the overlay names this one `policyTier`.)
 *    2. Outlier-affected fixtures (touched by the MD ≥8/≥12 screen, matched
 *       from mdScreenCensus keys) need ≥ 4 corroborations (`corr_below_cap_outlier`),
 *       and ship at most EP2_OUTLIER_MAX_SHIPPED rows (`outlier_cap`).
 *    3. Within a tier: corroboration desc → goals-family first (at equal
 *       support, keyed to corroboration count — NOT to the ladder's G
 *       indicator count, NOT to EV) → EV desc → single-λ before combos
 *       (combo penalty: occamPenalty > 0 or a combo marketType) → stable id.
 *    4. Caps: ≤1 per fixture (`fixture_cap`) · ≤8 per league family
 *       (`league_family_cap`, via leagueFamily()) · fill A → B → C until N
 *       (`slate_full`). The ceiling is a ceiling, never a quota — never pad.
 *
 *  Pure, synchronous, no I/O. Deterministic: same pool ⇒ same census.
 */

import { leagueFamily } from "./divergenceReport.js";
import {
  EP2_BOARD_MAX_PER_FIXTURE,
  EP2_BOARD_MAX_PER_LEAGUE_FAMILY,
  EP2_BOARD_N_DEFAULT,
  EP2_CORR_FLOOR_SHIPPED,
  EP2_OUTLIER_MAX_SHIPPED,
  EP2_OUTLIER_MIN_CORROBORATIONS,
  EP2_TIER_A_MIN_CORR,
  EP2_TIER_A_MIN_EV,
  EP2_TIER_A_MIN_PROB,
  EP2_TIER_B_MIN_CORR,
  EP2_TIER_B_MIN_EV,
  EP2_TIER_B_MIN_PROB,
  EP2_TIER_C_MIN_CORR,
  EP2_TIER_C_MIN_EV,
  EP2_TIER_C_MIN_PROB,
} from "./episode2Laws.js";
import type { OracleBetCandidate } from "./oracleBetMarketEngine.js";
import { isGoalsFamilyMarket } from "./oracleBetMarketEngine.js";

export type SelectionV2Mode = "off" | "shadow" | "on";

export function parseSelectionV2Mode(raw: string | undefined): SelectionV2Mode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "shadow" || v === "on") return v;
  return "off";
}

export const SELECTION_V2_ENV = "ORACLE_SELECTION_V2";

export function resolveSelectionV2Mode(): SelectionV2Mode {
  return parseSelectionV2Mode(process.env[SELECTION_V2_ENV]);
}

export type PolicyTier = "A" | "B" | "C";
export type WouldDropReason =
  | "tier_bar"
  | "corr_below_cap_outlier"
  | "fixture_cap"
  | "league_family_cap"
  | "outlier_cap"
  | "slate_full";

/** Minimal row shape the fill reads (subset of OracleBetCandidate). */
export interface PolicyRow {
  home: string;
  away: string;
  league: string;
  market: string;
  marketType: string;
  modelProb: number;
  ev: number;
  corroborationCount?: number | null;
  occamPenalty?: number | null;
  eventId?: string;
}

export function policyTierOf(r: {
  modelProb: number;
  ev: number;
  corroborationCount?: number | null;
}): PolicyTier | null {
  const corr = r.corroborationCount ?? 0;
  if (r.modelProb >= EP2_TIER_A_MIN_PROB && r.ev > EP2_TIER_A_MIN_EV && corr >= EP2_TIER_A_MIN_CORR)
    return "A";
  if (
    r.modelProb >= EP2_TIER_B_MIN_PROB &&
    r.ev >= EP2_TIER_B_MIN_EV &&
    corr >= EP2_TIER_B_MIN_CORR
  )
    return "B";
  if (
    r.modelProb >= EP2_TIER_C_MIN_PROB &&
    r.ev >= EP2_TIER_C_MIN_EV &&
    corr >= EP2_TIER_C_MIN_CORR
  )
    return "C";
  return null;
}

/** Combo legs (variable-count penalty): the combo-decoupling set or a stamped
 *  Occam penalty. Single-λ markets outrank these at equal keys. */
export function isComboRow(r: { marketType: string; occamPenalty?: number | null }): boolean {
  if ((r.occamPenalty ?? 0) > 0) return true;
  return /^(dc1x_and_over25|dc12_and_over25|dcx2_and_over25|home_or_over25|away_or_over25)$/.test(
    r.marketType
  );
}

function normKey(s: string): string {
  return s.toLowerCase().replace(/[^a-z0-9]/g, "");
}

/** Stable fixture key shared by the census and the on-path mapper: the
 *  eventId when the feed supplies one, else normalised home|away. Exported so
 *  the S3 on-path maps census rows back onto the SAME pool with the SAME
 *  function — the mapping is total by construction (same pool, same key fn). */
export function policyKeyOf(r: { eventId?: string; home: string; away: string }): string {
  if (r.eventId) return `id:${r.eventId}`;
  return `fx:${normKey(r.home)}|${normKey(r.away)}`;
}

/** Match mdScreenCensus fixture keys (eventId ?? `home-away`) against rows.
 *  Both the id form and the normalised name form are indexed: census keys do
 *  not say which shape they are, so an exact-id hit or a normalised
 *  home|away hit both count (documented over-match: a name colliding with an
 *  unrelated eventId — vanishingly unlikely, and shadow-only). */
export function outlierFixtureIds(screenKeys: readonly string[]): Set<string> {
  const out = new Set<string>();
  for (const k of screenKeys) {
    out.add(`id:${k}`);
    out.add(`fx:${normKey(k)}`);
  }
  return out;
}

export interface BoardPolicyRow {
  key: string;
  market: string;
  policyTier: PolicyTier;
  boardSlot: number;
  goalsFamily: boolean;
  outlierAffected: boolean;
}

export interface BoardPolicyCensus {
  mode: SelectionV2Mode;
  n: number;
  seen: number;
  boarded: number;
  byTier: Record<PolicyTier, number>;
  byLeagueFamily: Record<string, number>;
  droppedByReason: Record<WouldDropReason, number>;
  droppedByCorr: number;
  goalsShare: number;
  rows: BoardPolicyRow[];
  dropped: Array<{
    key: string;
    /** Display fixture name (never reconstructed from the normalised key). */
    fixture: string;
    league: string;
    market: string;
    /** Policy tier at drop time; null when the row failed the tier bars. */
    policyTier: PolicyTier | null;
    wouldDropReason: WouldDropReason;
  }>;
}

const TIERS: readonly PolicyTier[] = ["A", "B", "C"];

export function buildBoardPolicyCensus(
  pool: readonly PolicyRow[],
  opts: { n?: number; outlierScreenKeys?: readonly string[]; mode?: SelectionV2Mode } = {}
): BoardPolicyCensus {
  const n = opts.n ?? EP2_BOARD_N_DEFAULT;
  const mode = opts.mode ?? "shadow";
  const outliers = outlierFixtureIds(opts.outlierScreenKeys ?? []);
  const droppedByReason: Record<WouldDropReason, number> = {
    tier_bar: 0,
    corr_below_cap_outlier: 0,
    fixture_cap: 0,
    league_family_cap: 0,
    outlier_cap: 0,
    slate_full: 0,
  };
  const dropped: BoardPolicyCensus["dropped"] = [];
  const drop = (
    r: PolicyRow,
    key: string,
    wouldDropReason: WouldDropReason,
    policyTier: PolicyTier | null = null
  ): void => {
    droppedByReason[wouldDropReason] += 1;
    dropped.push({
      key,
      fixture: `${r.home} v ${r.away}`,
      league: r.league,
      market: r.market,
      policyTier,
      wouldDropReason,
    });
  };

  // Tier + outlier gate first (order-independent filters).
  const tiered: Array<{ r: PolicyRow; key: string; tier: PolicyTier; outlier: boolean }> = [];
  for (const r of pool) {
    const key = policyKeyOf(r);
    const tier = policyTierOf({
      modelProb: r.modelProb,
      ev: r.ev,
      corroborationCount: r.corroborationCount,
    });
    if (tier == null) {
      drop(r, key, "tier_bar");
      continue;
    }
    const outlier = outliers.has(key);
    const corr = r.corroborationCount ?? 0;
    if (outlier && corr < EP2_OUTLIER_MIN_CORROBORATIONS) {
      drop(r, key, "corr_below_cap_outlier", tier);
      continue;
    }
    // The ≥2-corroboration floor is a law (RC8/Gate-12): a row below it can
    // never board under v2 either — recorded as the tier bar (it fails every
    // bar, which all require corr ≥ 2), never silently.
    if (corr < EP2_CORR_FLOOR_SHIPPED) {
      drop(r, key, "tier_bar", tier);
      continue;
    }
    tiered.push({ r, key, tier, outlier });
  }

  // Within-tier rank: corr desc → goals-family first → EV desc → single-λ
  // first → stable id. Tiers fill A → B → C.
  const rankOf = (t: { r: PolicyRow }): [number, number, number, number, string] => [
    -(t.r.corroborationCount ?? 0),
    isGoalsFamilyMarket(t.r.marketType) ? 0 : 1,
    -(t.r.ev ?? 0),
    isComboRow(t.r) ? 1 : 0,
    `${t.r.home}|${t.r.away}|${t.r.market}`,
  ];
  const cmpRank = (a: { r: PolicyRow }, b: { r: PolicyRow }): number => {
    const ka = rankOf(a);
    const kb = rankOf(b);
    for (let i = 0; i < ka.length; i++) {
      if (ka[i] !== kb[i]) return (ka[i] as number | string) < (kb[i] as number | string) ? -1 : 1;
    }
    return 0;
  };

  const rows: BoardPolicyRow[] = [];
  const byTier: Record<PolicyTier, number> = { A: 0, B: 0, C: 0 };
  const byLeagueFamily: Record<string, number> = {};
  const seenFixture = new Set<string>();
  const familyCount = new Map<string, number>();
  let outlierBoarded = 0;
  let goalsBoarded = 0;
  let slot = 0;

  for (const tier of TIERS) {
    const band = tiered.filter((t) => t.tier === tier).sort(cmpRank);
    for (const t of band) {
      if (rows.length >= n) {
        drop(t.r, t.key, "slate_full", t.tier);
        continue;
      }
      if (seenFixture.has(t.key)) {
        drop(t.r, t.key, "fixture_cap", t.tier);
        continue;
      }
      // ≤1 per fixture is EP2_BOARD_MAX_PER_FIXTURE even when the constant
      // reads 1 — written against the law, not the literal, so the cap
      // survives a future constant change.
      if (EP2_BOARD_MAX_PER_FIXTURE < 1) {
        drop(t.r, t.key, "fixture_cap", t.tier);
        continue;
      }
      const fam = leagueFamily(t.r.league);
      if ((familyCount.get(fam) ?? 0) >= EP2_BOARD_MAX_PER_LEAGUE_FAMILY) {
        drop(t.r, t.key, "league_family_cap", t.tier);
        continue;
      }
      if (t.outlier && outlierBoarded >= EP2_OUTLIER_MAX_SHIPPED) {
        drop(t.r, t.key, "outlier_cap", t.tier);
        continue;
      }
      slot += 1;
      seenFixture.add(t.key);
      familyCount.set(fam, (familyCount.get(fam) ?? 0) + 1);
      if (t.outlier) outlierBoarded += 1;
      const goals = isGoalsFamilyMarket(t.r.marketType);
      if (goals) goalsBoarded += 1;
      byTier[tier] += 1;
      byLeagueFamily[fam] = (byLeagueFamily[fam] ?? 0) + 1;
      rows.push({
        key: t.key,
        market: t.r.market,
        policyTier: tier,
        boardSlot: slot,
        goalsFamily: goals,
        outlierAffected: t.outlier,
      });
    }
  }

  return {
    mode,
    n,
    seen: pool.length,
    boarded: rows.length,
    byTier,
    byLeagueFamily,
    droppedByReason,
    droppedByCorr: droppedByReason.corr_below_cap_outlier,
    goalsShare: rows.length === 0 ? 0 : goalsBoarded / rows.length,
    rows,
    dropped,
  };
}

/** Adapt a shipped candidate to the policy row shape (reads only). */
export function policyRowOf(c: OracleBetCandidate): PolicyRow {
  return {
    home: c.home,
    away: c.away,
    league: c.league,
    market: c.market,
    marketType: c.marketType as string,
    modelProb: c.modelProb ?? 0,
    ev: (c as { ev?: number }).ev ?? 0,
    corroborationCount: c.corroborationCount ?? null,
    occamPenalty: c.occamPenalty ?? null,
    ...(c.eventId ? { eventId: c.eventId } : {}),
  };
}
