/** Low-variance market selector — the canonical market suite for bet-candidate
 *  generation (issue #6). Owns the complete list of markets ORACLE will
 *  consider, plus the hard rule that UNDER GOALS is never proposed: when the
 *  stats/trends indicate a low-scoring fixture, the selector substitutes a
 *  positive Asian Handicap (+0.5 / +1.0) on the stronger side instead.
 *
 *  Pure logic: no I/O. The model-probability values come from
 *  FixtureAnalysisPanel / the engine; this module only curates WHICH markets
 *  are eligible and how a low-scoring signal is re-routed. */
import type { FixtureAnalysisPanel } from "@oracle/engine";

/** The full low-variance market catalog. Order encodes the ranker's preferred
 *  evaluation order (most-structurally-safe first); the ranker may still pick
 *  any of them. */
export const LOW_VARIANCE_MARKETS = [
  "Double Chance",
  "Draw No Bet",
  "Asian Handicap",
  "Over 1.5",
  "Over 2.5",
  "Over 2 Asian",
  "Over 0.5 HT",
  "BTTS Yes",
  "BTTS No",
  "Both Halves Under 1.5 - No",
  "Team Totals Over 1.5",
  "Over 6.5 Corners",
  "Over 7.5 Corners",
  "Under 5.5 Cards",
] as const;

export type LowVarianceMarket = (typeof LOW_VARIANCE_MARKETS)[number];

/** Markets that are NEVER proposed as value candidates. Under Goals is a hard
 *  exclusion per the owner's instruction — see LOW_SCORING_INSTEAD_MARKETS. */
export const EXCLUDED_MARKETS = [
  "Under 0.5",
  "Under 1.5",
  "Under 2.5",
  "Under 3.5",
  "Under 2",
  "Under 1",
  "Under 0",
] as const;

/** Under markets — when a low-scoring signal fires, the candidate market is
 *  re-routed to one of these positive Asian Handicaps instead (issue #6:
 *  "do not ever include Under Goals — propose best Asian Handicap +0.5, +1.0
 *  instead"). Indexed by the strength of the low-scoring signal. */
export const LOW_SCORING_SUBSTITUTE_AH = [0.5, 1.0] as const;

/** A low-scoring signal: both teams' O2.5 rate is low AND the model's
 *  expected total goals is below the league baseline. The ranker passes this
 *  into `selectLowScoringSubstitute` to decide which positive AH line to
 *  propose instead of an Under market. */
export function detectLowScoringSignal(params: {
  homeOver25Pct: number | null; // 0..1
  awayOver25Pct: number | null; // 0..1
  expectedTotalGoals: number | null;
  leagueAvgGoals: number | null;
}): boolean {
  const { homeOver25Pct, awayOver25Pct, expectedTotalGoals, leagueAvgGoals } = params;
  if (homeOver25Pct == null || awayOver25Pct == null) return false;
  const bothLowOver = homeOver25Pct < 0.35 && awayOver25Pct < 0.35;
  const lowExpected =
    expectedTotalGoals != null &&
    leagueAvgGoals != null &&
    expectedTotalGoals < leagueAvgGoals - 0.4;
  return bothLowOver || lowExpected;
}

/** Pick the positive Asian Handicap line (+0.5 or +1.0) on the stronger side
 *  as the low-scoring substitute. `homePct` / `awayPct` are the model's 1X2
 *  win probabilities (0-1) used to decide which side is stronger. Returns the
 *  line AND the side label. */
export function selectLowScoringSubstitute(params: {
  homePct: number; // 0..1
  awayPct: number; // 0..1
}): { line: 0.5 | 1.0; side: "Home" | "Away" } {
  const { homePct, awayPct } = params;
  const side = homePct >= awayPct ? "Home" : "Away";
  // The +1.0 line is the safer of the two (buffers a one-goal defeat too);
  // choose it unless the underdog is extremely weak (win prob < 0.25), where
  // even +1.0 may not cover and +0.5 (the win-or-draw) is the honest hedge.
  const line =
    homePct >= awayPct && awayPct < 0.25 ? 0.5 : homePct < awayPct && homePct < 0.25 ? 0.5 : 1.0;
  return { line, side };
}

/** Whether a market name is an Under-goals market that must never be proposed.
 *  Case-insensitive, matches the catalog labels the ranker and report use. */
export function isExcludedMarket(market: string): boolean {
  const normalized = market.trim().toLowerCase();
  return EXCLUDED_MARKETS.some((m) => normalized === m.toLowerCase());
}

/** Pull the model probability for an eligible low-variance market from a
 *  FixtureAnalysisPanel. Returns null when the fixture's panel cannot price
 *  the market (missing inputs — never fabricated). */
export function modelProbForMarket(
  market: string,
  panel: FixtureAnalysisPanel | null
): number | null {
  if (!panel) return null;
  switch (market) {
    case "Double Chance":
      // Ranker decides which DC leg; here we report the max leg probability.
      return (
        Math.max(
          panel.doubleChance.homeDraw,
          panel.doubleChance.drawAway,
          panel.doubleChance.homeAway
        ) / 100
      );
    case "Draw No Bet":
      return Math.max(panel.dnb.home, panel.dnb.away) / 100;
    case "Over 1.5": {
      const line = panel.goalsOU.find((l) => l.line === 1.5);
      return line ? line.overPct / 100 : null;
    }
    case "Over 2.5": {
      const line = panel.goalsOU.find((l) => l.line === 2.5);
      return line ? line.overPct / 100 : null;
    }
    case "BTTS Yes": {
      const row = panel.btts.find((r) => r.label === "Yes");
      return row ? row.modelPct / 100 : null;
    }
    case "BTTS No": {
      const row = panel.btts.find((r) => r.label === "No");
      return row ? row.modelPct / 100 : null;
    }
    case "Both Halves Under 1.5 - No":
      return panel.bothHalves.under15No / 100;
    default:
      return null; // markets without a direct panel field (corners/cards/HT/AH) resolved by caller
  }
}
