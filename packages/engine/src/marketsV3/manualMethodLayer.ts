/** [2026-08-31 H3 — Manual-Method Layer (GLM independent audit, owner-approved)]
 *
 *  Encodes the owner-directed independent analysis methodology that correctly
 *  picked Arsenal @ Aston Villa (H2H 6-1-3), the unders at Djurgardens
 *  (H2H 8/10 unders) and the goals environments (Sirius/Malmö 8/10 overs) —
 *  the full-card audit the engine failed. Pure functions, no I/O.
 *
 *  Doctrine: the market de-vig is the SANITY anchor — a side tag only becomes
 *  STRONG-NONGOALS when the market favourite agrees. AVOID is first-class
 *  (probability ≠ value). H2H dominance weight scales with sample size
 *  (stale-H2H guard).
 */

export type MethodTag = "GOALS-RICH" | "STRONG-NONGOALS" | "LOW-CEILING" | "LEAN" | "AVOID";

export interface ManualMethodInput {
  goalsHome: { avg_scored?: number; avg_conceded?: number } | undefined;
  goalsAway: { avg_scored?: number; avg_conceded?: number } | undefined;
  formHome?: string;
  formAway?: string;
  standingsHome?: { points?: number; played?: number };
  standingsAway?: { points?: number; played?: number };
  /** Per-team H2H record (resolved sides) — see h2hSideRecord. */
  h2h: { homeWins: number; draws: number; awayWins: number; overs: number; sample: number };
  /** De-vigged 1X2 home/draw/away — market sanity anchor. */
  market: [number, number, number];
  /** [O2 derby deflator] multiplies the goals environment (0.8 = -20%). */
  envDeflator?: number;
}

export interface ManualMethodVerdict {
  tag: MethodTag;
  pick: string;
  confidence: number;
  strengthEdge: number;
  environment: number;
  h2hOversRate: number | null;
}

const DEFAULT_SCORED = 1.3;
const DEFAULT_CONCEDED = 1.3;

export function formPPG(last5: string | undefined): number {
  if (!last5) return 1.5;
  let pts = 0;
  let games = 0;
  for (const c of last5.toUpperCase()) {
    if (c === "W") {
      pts += 3;
      games += 1;
    } else if (c === "D") {
      pts += 1;
      games += 1;
    } else if (c === "L") games += 1;
  }
  return games > 0 ? pts / games : 1.5;
}

export function seasonPPG(
  standings: { points?: number; played?: number } | undefined
): number | null {
  if (!standings || standings.points == null || !standings.played || standings.played < 5)
    return null;
  return standings.points / standings.played;
}

export function strengthEdge(input: ManualMethodInput): number {
  const sh = input.goalsHome?.avg_scored ?? DEFAULT_SCORED;
  const ch = input.goalsHome?.avg_conceded ?? DEFAULT_CONCEDED;
  const sa = input.goalsAway?.avg_scored ?? DEFAULT_SCORED;
  const ca = input.goalsAway?.avg_conceded ?? DEFAULT_CONCEDED;
  const sH = seasonPPG(input.standingsHome);
  const sA = seasonPPG(input.standingsAway);
  const fH = formPPG(input.formHome);
  const fA = formPPG(input.formAway);
  const h2hWeight = input.h2h.sample >= 6 ? 0.2 : input.h2h.sample >= 3 ? 0.08 : 0.02;
  return (
    (fH - fA) * 0.35 +
    (sH != null && sA != null ? sH - sA : 0) * 0.25 +
    (sh - ca) * 0.1 -
    (sa - ch) * 0.1 +
    (input.h2h.homeWins - input.h2h.awayWins) * h2hWeight
  );
}

export function goalsEnvironment(input: ManualMethodInput): number {
  const sh = input.goalsHome?.avg_scored ?? DEFAULT_SCORED;
  const ch = input.goalsHome?.avg_conceded ?? DEFAULT_CONCEDED;
  const sa = input.goalsAway?.avg_scored ?? DEFAULT_SCORED;
  const ca = input.goalsAway?.avg_conceded ?? DEFAULT_CONCEDED;
  return (sh + ca) / 2 + (sa + ch) / 2;
}

export function classifyFixture(input: ManualMethodInput): ManualMethodVerdict {
  // [O2 derby deflator] high-stakes fixtures get the environment cut at source.
  const env = goalsEnvironment(input) * (input.envDeflator ?? 1);
  const edge = strengthEdge(input);
  const h2h = input.h2h;
  const oversRate = h2h.sample >= 4 ? h2h.overs / h2h.sample : null;
  const mH = input.market[0];
  const mA = input.market[2];

  // Goals-rich: high environment with H2H agreement (not contradicted).
  const goalsRich =
    (env >= 2.7 && (oversRate == null || oversRate >= 0.4)) ||
    (oversRate != null && oversRate >= 0.7 && env >= 2.4);
  // [2026-08-31 H5] Strong H2H unders trend overrides a high environment:
  // Djurgardens-class fixtures (env 3.1 but H2H 8/10 unders) are low-ceiling
  // — the head-to-head scoring pattern beats the season-average blend.
  const h2hUndersDominant = oversRate != null && h2h.sample >= 8 && oversRate <= 0.3;
  // Low-ceiling: low environment, or middling env with strong H2H unders.
  const lowCeiling =
    env <= 2.1 ||
    (env <= 2.4 && oversRate != null && oversRate <= 0.35) ||
    (h2hUndersDominant && env < 3.4);
  const bothScore =
    (input.goalsHome?.avg_scored ?? 0) > 0.8 && (input.goalsAway?.avg_scored ?? 0) > 0.8;
  const bothConcede =
    (input.goalsHome?.avg_conceded ?? 0) > 0.8 && (input.goalsAway?.avg_conceded ?? 0) > 0.8;

  const sampleBonus =
    (h2h.sample >= 6 ? 0.15 : 0) +
    ((input.standingsHome?.played ?? 0) >= 6 && (input.standingsAway?.played ?? 0) >= 6 ? 0.15 : 0);
  const confidence = Math.min(1, 0.3 + Math.abs(edge) * 0.4 + sampleBonus);

  if (goalsRich) {
    const pick = bothScore && bothConcede ? "BTTS Yes / Over 2.5" : "Over 2.5";
    return {
      tag: "GOALS-RICH",
      pick,
      confidence,
      strengthEdge: edge,
      environment: env,
      h2hOversRate: oversRate,
    };
  }
  if (lowCeiling) {
    return {
      tag: "LOW-CEILING",
      pick: "Under 2.5 / BTTS No",
      confidence,
      strengthEdge: edge,
      environment: env,
      h2hOversRate: oversRate,
    };
  }
  if (edge > 0.5 && mH > 0.35) {
    return {
      tag: "STRONG-NONGOALS",
      pick: "Home win / -0.5 AH",
      confidence,
      strengthEdge: edge,
      environment: env,
      h2hOversRate: oversRate,
    };
  }
  if (edge < -0.5 && mA > 0.3) {
    return {
      tag: "STRONG-NONGOALS",
      pick: "Away win / +0.5 AH",
      confidence,
      strengthEdge: edge,
      environment: env,
      h2hOversRate: oversRate,
    };
  }
  if (edge > 0.25) {
    return {
      tag: "LEAN",
      pick: "Home DNB / DC 1X",
      confidence,
      strengthEdge: edge,
      environment: env,
      h2hOversRate: oversRate,
    };
  }
  if (edge < -0.25) {
    return {
      tag: "LEAN",
      pick: "Away DNB / DC X2",
      confidence,
      strengthEdge: edge,
      environment: env,
      h2hOversRate: oversRate,
    };
  }
  return {
    tag: "AVOID",
    pick: "NO BET",
    confidence,
    strengthEdge: edge,
    environment: env,
    h2hOversRate: oversRate,
  };
}
