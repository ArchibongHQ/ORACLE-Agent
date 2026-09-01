/** [2026-08-31 OWNER MANDATORY OVERRIDES O1–O4 — pure functions, no I/O]
 *
 *  O1 Handicap Risk (-1.5 AH filter): a favourite's -1.5 AH is downgraded to
 *     -1.0/-1.25 when the opponent is a low-block / concedes <1.5 per game,
 *     or the "control-not-blowout" profile holds (fav de-vig >=65% + opponent
 *     scoring <1.0/gm). Encoded structurally — never by team name.
 *  O2 High-Stress Deflator (Derby filter): rivalries / top-of-table clashes
 *     deflate the goals environment by 20% and pivot away from Over/BTTS
 *     toward Unders-pivots or Moneyline/DNB (tactical conservatism beats H2H).
 *  O3 Lower-League Variance: high-variance leagues (tier >= 3) penalise a
 *     heavy favourite's confidence 15% on short rest; a travelling favourite's
 *     straight -0.5 requires >40% away clean-sheet rate, else pivot to
 *     Over/BTTS/DNB.
 *  O4 Total Conflict Management: enforced at slate selection (see
 *     runOracleBetMarketEngine) — LOW-CEILING / high-stakes fixtures never
 *     ship side+goals combo families; singles ship, or the fixture passes.
 *  O5 Confidence folding: every deflator multiplies methodVerdict.confidence
 *     and is surfaced on the candidate so Kelly stakes move with risk.
 */

import type { OracleEngineFixture } from "./oracleBetMarketEngine.js";

/** Rivalry pairs (owner-sanctioned list, versioned). Normalized name fragments;
 *  a fixture matches when the two fragments land on opposite sides. */
export const RIVALRY_PAIRS: ReadonlyArray<readonly [string, string]> = [
  ["braga", "guimaraes"],
  ["everton", "liverpool"],
  ["arsenal", "tottenham"],
  ["milan", "inter"],
  ["roma", "lazio"],
  ["sevilla", "betis"],
  ["flamengo", "fluminense"],
  ["boca", "river"],
  ["galatasaray", "fenerbahce"],
  ["celtic", "rangers"],
  ["partizan", "zvezda"],
  ["besiktas", "fenerbahce"],
  ["besiktas", "galatasaray"],
  ["schalke", "dortmund"],
  ["sporting", "benfica"],
  ["porto", "benfica"],
];

const norm = (t: string | undefined): string => (t ?? "").toLowerCase().replace(/[^a-z0-9]/g, "");

/** O2 — derby / high-stakes detection (rivalry list + top-of-table clash). */
export function detectHighStakes(
  fx: OracleEngineFixture,
  standings?: {
    home?: { pos?: number; points?: number; played?: number };
    away?: { pos?: number; points?: number; played?: number };
  }
): { highStakes: boolean; reason: string | null } {
  const h = norm(fx.home);
  const a = norm(fx.away);
  for (const [x, y] of RIVALRY_PAIRS) {
    if ((h.includes(x) && a.includes(y)) || (h.includes(y) && a.includes(x))) {
      return { highStakes: true, reason: "rivalry pair" };
    }
  }
  const sh = standings?.home;
  const sa = standings?.away;
  if (
    sh?.pos != null &&
    sa?.pos != null &&
    sh.pos <= 4 &&
    sa.pos <= 4 &&
    sh.points != null &&
    sa.points != null &&
    (sh.played ?? 0) >= 5 &&
    (sa.played ?? 0) >= 5
  ) {
    const ppgH = sh.points / (sh.played as number);
    const ppgA = sa.points / (sa.played as number);
    if (Math.abs(ppgH - ppgA) <= 0.5) {
      return { highStakes: true, reason: "top-4 clash, PPG gap <= 0.5" };
    }
  }
  return { highStakes: false, reason: null };
}

/** O2 — the deflator: 20% cut of the goals environment. */
export const HIGH_STAKES_ENV_DEFLATOR = 0.8;

/** O3 — away clean-sheet rate from venue-keyed recent matches (>=4 sample). */
export function awayCleanSheetRate(fx: OracleEngineFixture): number | null {
  const ms = fx.stats?.recentMatches?.away;
  if (!ms || ms.length < 4) return null;
  const cs = ms.filter((m) => m.venue === "away" && m.ga === 0).length;
  const awayMs = ms.filter((m) => m.venue === "away").length;
  if (awayMs < 4) return null;
  return cs / awayMs;
}

/** O3 — is this league a high-variance tier (youth/lower/regional)? */
export function isHighVarianceLeague(tier: number): boolean {
  return tier >= 3;
}

/** O1 — the -1.5 AH downgrade decision. Returns the veto reason when the
 *  -1.5 must be dropped (the -1.25/-1.0 siblings live in the same ladder and
 *  will compete on their own merits once the -1.5 is out of the family way). */
export function handicapRiskVetoReason(input: {
  marketType: string;
  favProb: number | null; // de-vigged favourite probability for the pick's side
  oppConceded: number | null; // opponent conceding rate (goals/game)
  oppScored: number | null; // opponent scoring rate (goals/game)
}): string | null {
  if (input.marketType !== "ah_home_minus15" && input.marketType !== "ah_away_minus15") return null;
  const reasons: string[] = [];
  if (input.oppConceded != null && input.oppConceded < 1.5)
    reasons.push(`opponent concedes ${input.oppConceded.toFixed(2)}/gm (low-block profile)`);
  if (
    input.favProb != null &&
    input.favProb >= 0.65 &&
    input.oppScored != null &&
    input.oppScored < 1.0
  )
    reasons.push(
      `control-not-blowout profile (fav ${(input.favProb * 100).toFixed(0)}%, opponent scores ${input.oppScored.toFixed(2)}/gm)`
    );
  if (reasons.length === 0) return null;
  return `handicap risk — downgrade -1.5 to -1.25/-1.0: ${reasons.join("; ")}`;
}

/** O5 — confidence folding helper. */
export function foldConfidence(base: number, factors: number[]): number {
  let c = base;
  for (const f of factors) c *= f;
  return Math.max(0, Math.min(1, c));
}
