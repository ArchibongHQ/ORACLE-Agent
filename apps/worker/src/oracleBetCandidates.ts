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
import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import type { BatchSummary } from "@oracle/notify";
import { buildNotifiers, notifyAll, sendTelegramDocument } from "@oracle/notify";
import {
  buildFixtureDataAnalysis,
  buildTopBankers,
  formatTopBankers,
  loadSportyBetIndex,
  rankBetCandidates,
  summarizeGreenFlags,
  summarizeTopPicks,
} from "@oracle/runtime";
import { env, PYTHON_BIN as PYTHON } from "./workerContext.js";
import { watDateString, writeHeartbeat } from "./workerUtils.js";

const execFileAsync = promisify(execFile);
const __dir = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dir, "../../..");

/** Output A size — the Top 39 value picks. */
export const OUTPUT_A_MAX = 39;

/** [2026-08-13, holistic-analysis] Invoke the revised fixture-agnostic
 *  analyze_bets.py (the holistic insurance-adjusted +EV analysis layer) as a
 *  post-processing step on top of the deterministic rankBetCandidates path.
 *  The script reads the same sidecar + 07:00 stats gap-fill cache, applies the
 *  full model ensemble + Occam's-razor variable-count penalty + insurance-market
 *  focus + post-mortem gates G1–G7, and writes .tmp/top39_final_{date}.json.
 *  Best-effort: a missing script or a failure degrades to a log line — the
 *  deterministic TS slate still stands. Returns the script's stdout on success,
 *  null on failure. */
export async function runHolisticAnalysis(date: string): Promise<string | null> {
  const script = join(ROOT, "scripts", "analyze_bets.py");
  if (!existsSync(script)) {
    process.stdout.write("[oracle-bet-candidates] analyze_bets.py not present — skipping holistic analysis\n");
    return null;
  }
  try {
    const { stdout, stderr } = await execFileAsync(PYTHON, [script, date], {
      cwd: ROOT,
      timeout: 120_000,
    });
    if (stdout) process.stdout.write(stdout);
    if (stderr) process.stderr.write(stderr);
    return stdout || null;
  } catch (err) {
    process.stderr.write(`[oracle-bet-candidates] holistic analysis error: ${String(err)}\n`);
    return null;
  }
}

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

  // [2026-08-13, holistic-analysis] Run the revised fixture-agnostic
  // analyze_bets.py as the holistic insurance-adjusted +EV analysis layer.
  // Best-effort: a failure degrades to a log line and the deterministic TS
  // slate still delivers. The script writes .tmp/top39_final_{date}.json
  // (consumed by the HTML renderer) and prints the Comprehensive Verdict Table.
  const holisticOut = await runHolisticAnalysis(today);

  // [2026-08-18, report-delivery] Render + send the Top-39 dashboard HTML.
  // The holistic analysis writes .tmp/top39_final_{date}.json; render it to
  // .tmp/reports/oracle-top39-bets-{date}.html and ship it to Telegram so the
  // dashboard actually reaches the chat daily (previously the JSON was written
  // but nothing rendered/sent it). Best-effort: any failure logs and the
  // summary message still delivers.
  try {
    const renderScript = join(ROOT, "packages", "runtime", "scripts", "render_top39_html.py");
    const top39Html = join(ROOT, ".tmp", "reports", `oracle-top39-bets-${today}.html`);
    if (existsSync(renderScript) && !existsSync(top39Html)) {
      const { stdout: renderOut, stderr: renderErr } = await execFileAsync(
        PYTHON,
        [renderScript, today],
        { cwd: ROOT, timeout: 30_000 }
      );
      if (renderOut) process.stdout.write(renderOut);
      if (renderErr) process.stderr.write(renderErr);
    }
    if (env.TELEGRAM_BOT_TOKEN && env.TELEGRAM_CHAT_ID && existsSync(top39Html)) {
      const sent = await sendTelegramDocument(
        env.TELEGRAM_BOT_TOKEN as string,
        env.TELEGRAM_CHAT_ID as string,
        top39Html,
        `ORACLE Top-39 value picks — ${today} (holistic insurance-adjusted +EV dashboard)`
      );
      if (sent) {
        process.stdout.write(`[oracle-bet-candidates] sent Top-39 HTML dashboard (${today})\n`);
      } else {
        process.stderr.write(`[oracle-bet-candidates] WARN Top-39 HTML dashboard send failed (${today})\n`);
      }
    }
  } catch (err) {
    process.stderr.write(`[oracle-bet-candidates] WARN Top-39 HTML render/send failed: ${String(err)}\n`);
  }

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
