/** [issue #2/#4] The oracle-bet-candidates delivery flow — replaces the legacy
 *  unified-batch body (runDailyBatch + runGoalsBatch) at the 09:35 WAT slot.
 *
 *  Per the owner's decisions:
 *  - Output A: Top 39 ALL-MARKETS (S/M/L/X odds-based gates, status quo).
 *  - Output B: Top 5 Bankers (L = 3-4% / X = 5% stake classes) — the only
 *    other output; Outputs C & D are dropped.
 *  - The Top 5 Bankers are sent to Telegram alongside the report content.
 *  - The same flow re-routes the punt prompts (issue #4): analyze EVERY
 *    fixture in the slip, keep all fixtures, adjust the bet market only.
 *
 *  This module is the deterministic engine path: it loads the SportyBet
 *  sidecar, runs the consensus ranker (rankBetCandidates) across the full
 *  low-variance market suite, builds Output A + Output B, and delivers via
 *  the existing notify pipeline. It does NOT invoke Claude/Cline — the
 *  ranking math is deterministic (the skill's consensus methodology). */
import type { BatchSummary } from "@oracle/notify";
import { buildNotifiers, notifyAll } from "@oracle/notify";
import {
  buildFixtureDataAnalysis,
  buildTopBankers,
  formatTopBankers,
  loadSportyBetIndex,
  rankBetCandidates,
  summarizeGreenFlags,
  summarizeTopPicks,
} from "@oracle/runtime";
import { env } from "./workerContext.js";
import { watDateString, writeHeartbeat } from "./workerUtils.js";

/** Output A size — the Top 39 value picks. */
export const OUTPUT_A_MAX = 39;

/** Build the oracle-bet-candidates slate (Output A + Output B) from today's
 *  SportyBet sidecar. Returns null when there are no fixtures to rank. */
export async function buildOracleBetCandidates(): Promise<{
  outputA: ReturnType<typeof rankBetCandidates>;
  outputB: ReturnType<typeof buildTopBankers>;
  topPicksSummary: string;
  topBankersSummary: string;
  fixtureCount: number;
} | null> {
  const today = watDateString();
  const index = await loadSportyBetIndex(today);
  if (!index?.events.length) {
    process.stdout.write("[oracle-bet-candidates] no SportyBet fixtures — skipping\n");
    return null;
  }

  const gfMap = new Map(
    index.events.map((e) => [e.eventId ?? `${e.home}-${e.away}`, summarizeGreenFlags(e)])
  );
  const panelMap = new Map(
    index.events.map((e) => [e.eventId ?? `${e.home}-${e.away}`, buildFixtureDataAnalysis(e)])
  );

  const candidates = rankBetCandidates(index.events, gfMap, panelMap);
  const outputA = candidates.slice(0, OUTPUT_A_MAX);
  const outputB = buildTopBankers(candidates);

  return {
    outputA,
    outputB,
    topPicksSummary: summarizeTopPicks(candidates),
    topBankersSummary: formatTopBankers(outputB),
    fixtureCount: index.events.length,
  };
}

/** Deliver the oracle-bet-candidates slate via the notify pipeline (Telegram
 *  + any configured channels). The Top 5 Bankers ride the summary's
 *  sanityNote (the existing free-text field, rendered verbatim by
 *  formatSummaryText/Html) so they appear alongside the report content. */
export async function deliverOracleBetCandidates(): Promise<void> {
  const slate = await buildOracleBetCandidates();
  if (!slate) return;

  const today = watDateString();
  const summary: BatchSummary = {
    date: today,
    analysed: slate.fixtureCount,
    actionableCount: slate.outputA.length,
    errors: 0,
    actionable: slate.outputA.map((c) => ({
      home: c.home,
      away: c.away,
      league: c.league,
      kickoff: c.kickoffUtc,
      market: c.market,
      side: c.market,
      odds: c.bookOdds,
      stakePct: 0,
      confidence: c.modelProb,
      tier: "qualified" as const,
    })),
    sanityNote: [slate.topPicksSummary, slate.topBankersSummary].filter(Boolean).join("\n\n"),
  };

  const notifiers = buildNotifiers(env);
  if (notifiers.length) {
    await notifyAll(notifiers, summary);
  }

  writeHeartbeat("lastOracleBetCandidates", {
    date: today,
    fixtures: slate.fixtureCount,
    outputA: slate.outputA.length,
    outputB: slate.outputB.length,
  });
  process.stdout.write(
    `[oracle-bet-candidates] delivered — Output A:${slate.outputA.length} Output B:${slate.outputB.length} (${slate.fixtureCount} fixtures)\n`
  );
}

/** The 09:35 WAT unified-batch replacement. Runs the oracle-bet-candidates
 *  flow (Output A + Output B) instead of the legacy runDailyBatch +
 *  runGoalsBatch sequence. */
export async function runOracleBetCandidatesBatch(): Promise<void> {
  await deliverOracleBetCandidates();
}
