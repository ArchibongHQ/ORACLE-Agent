/** The daily chain's PRE-SCRAPE steps, made reachable outside the 06:00 cron.
 *
 *  WHY THIS FILE EXISTS (2026-10-23, measured defect — not a hypothesis)
 *  `runStatsGapFill()` (tools/gapfill_daily.py: xG, injuries, squad
 *  availability, referee, weather, corners) and `runLiveXgRefresh()`
 *  (tools/acquire_daily.py --live-xg-refresh) had exactly ONE caller each:
 *  `runDailyChain`, scheduled `0 6 * * *` WAT. Every recovery path in the worker
 *  — the startup tick, the hourly `checkHeartbeatFreshness` back-online
 *  triggers, the 09:00/11:00 heartbeats — went straight to acquire -> analyse ->
 *  report and SKIPPED both steps. Consequence on 2026-10-23, all confirmed on
 *  disk:
 *    - `.tmp/stats_gapfill_heartbeat.json` held no record for the day at all;
 *    - `2026-10-23_gapfill_summary.json` was absent;
 *    - `.tmp/live_xg_heartbeat.json` was still stamped 2026-10-22;
 *    - the shipped card's injuries/referee coverage was 14/347 fixtures, and
 *      that 14 came only from the emergency AI-Mode top-up inside
 *      `acquire_daily.py` (AIMODE_HOOK_MAX_QUERIES = 15, not the gap-fill's 40);
 *    - yet the 09:00 heartbeat said `xg=MISSING` and CONFIRMED the night,
 *      because a delivered report short-circuits `dailyHeartbeatVerdict`.
 *  A chain that only ever runs on its own clock is not a chain, it is a hope:
 *  any process restart after 06:00 silently downgrades the day's data quality
 *  with no output saying so.
 *
 *  WHAT THIS DOES
 *  Turns "the two preamble steps are missing for today" into a decision the
 *  hourly freshness tick can act on — AFTER the chain slot (the same
 *  `ACQUIRE_SLOT_MINUTES` floor the acquire/batch triggers use, because before
 *  06:00 "missing" is simply "not due yet"), and BEFORE the scrape, so the
 *  engine still sees complete data instead of the scrape racing ahead of its
 *  own enrichment.
 *
 *  WHAT IT DELIBERATELY DOES NOT DO
 *  - It never runs once today's card has SHIPPED (`reportDeliveredToday`):
 *    the board is already priced and delivered, so back-filling now cannot
 *    change what the owner saw; live-xG exists to enrich the NEXT scrape, and a
 *    gap-fill after delivery is pure cost. The verdict line still reports the
 *    residue (see dailyHeartbeat.ts) so the miss stays visible instead of
 *    being silently repaired after the fact.
 *  - It never runs on a legitimately EMPTY day (`noFixturesToday`): there is
 *    nothing to enrich.
 *  - It never runs while `runDailyChain` is in flight: the chain runs both
 *    steps itself, and two concurrent gap-fills would fight over the same
 *    artifacts.
 *  - It never throws and never blocks the chain forever: the work is bounded by
 *    `budgetMs`, and a timeout is a log line, not a held scrape slot.
 *
 *  The decision is a pure function so the gating rules are testable without
 *  spawning Python; the runner is thin and dependency-injected. */

/** How long the freshness tick will wait for the preamble before letting the
 *  scrape proceed. gap-fill measured 208-813s on live runs (the 2026-10-23
 *  stats enrich spent 812.8s on 347 fixtures) and live-xG ~135s, so 10 minutes
 *  covers the honest case while still bounding a hung browser. Past it, the
 *  preamble keeps running in the background and the scrape is not delayed
 *  further — a late prior is a data-health line, a lost scrape is a lost day. */
export const DEFAULT_PREAMBLE_BUDGET_MS = 10 * 60 * 1000;

export interface PreambleState {
  /** `isStatsGapFillFreshForToday()` — ran today AND completed (not partial). */
  gapFillFresh: boolean;
  /** `isLiveXgFreshForToday()` — refreshed AND succeeded today. */
  xgFresh: boolean;
  /** WAT minutes since midnight at the moment of the check. */
  minutesSinceMidnight: number;
  /** Slot floor: the hour the chain itself is due (06:00 WAT = 360). */
  slotMinutes: number;
  /** Today's card is already delivered — nothing left to enrich. */
  reportDeliveredToday: boolean;
  /** Today's card was deliberately withheld as "no-fixtures". */
  noFixturesToday: boolean;
  /** `runDailyChain` is running right now (it runs both steps itself). */
  chainInFlight: boolean;
}

export interface PreamblePlan {
  runGapFill: boolean;
  runXg: boolean;
  /** One line naming the decision — logged when the plan does any work. */
  reason: string;
}

/** Decide which preamble steps still need to run today. Pure. */
export function planChainPreamble(s: PreambleState): PreamblePlan {
  const skip = (why: string): PreamblePlan => ({ runGapFill: false, runXg: false, reason: why });
  if (s.gapFillFresh && s.xgFresh) return skip("both preamble steps already fresh for today");
  if (s.chainInFlight) return skip("daily chain in flight — it runs the preamble itself");
  if (s.minutesSinceMidnight < s.slotMinutes) {
    return skip(
      `pre-slot (${s.minutesSinceMidnight}m < ${s.slotMinutes}m) — the chain is not due yet`
    );
  }
  if (s.noFixturesToday) return skip("no-fixtures day — nothing to enrich");
  if (s.reportDeliveredToday) {
    return skip("today's card already delivered — enrichment cannot change it");
  }
  const missing = [!s.gapFillFresh ? "stats gap-fill" : "", !s.xgFresh ? "live-xG" : ""]
    .filter(Boolean)
    .join(" + ");
  return {
    runGapFill: !s.gapFillFresh,
    runXg: !s.xgFresh,
    reason: `missing for today: ${missing} — running ${missing} before the scrape`,
  };
}

export interface PreambleDeps {
  runGapFill: () => Promise<void>;
  runXg: () => Promise<void>;
  /** Injected for tests; default 10 minutes. */
  budgetMs?: number;
  /** Injected for tests; defaults to process.stdout/stderr. */
  log?: (line: string) => void;
  err?: (line: string) => void;
}

export interface PreambleOutcome {
  plan: PreamblePlan;
  /** True when the work exceeded budgetMs and is now running detached. */
  timedOut: boolean;
  /** True when at least one step was actually attempted. */
  ran: boolean;
}

/** Run the missing preamble steps, bounded. Never throws. */
export async function runChainPreambleCatchUp(
  state: PreambleState,
  deps: PreambleDeps
): Promise<PreambleOutcome> {
  const plan = planChainPreamble(state);
  const log = deps.log ?? ((l: string) => process.stdout.write(l));
  const err = deps.err ?? ((l: string) => process.stderr.write(l));
  if (!plan.runGapFill && !plan.runXg) {
    // Silent on the happy path: this ticks hourly and a "nothing to do" line
    // every hour is noise that hides the day it says something real.
    return { plan, timedOut: false, ran: false };
  }

  log(`[chain-preamble] ${plan.reason}\n`);
  const startedAt = Date.now();
  const work = (async () => {
    if (plan.runGapFill) await deps.runGapFill();
    if (plan.runXg) await deps.runXg();
  })()
    .then(() => {
      log(`[chain-preamble] done in ${((Date.now() - startedAt) / 1000).toFixed(1)}s\n`);
    })
    .catch((e: unknown) => {
      // Both production steps are internally best-effort; this catch exists so a
      // future step that is not cannot become an unhandled rejection (Node
      // terminates the process on those — see index.ts onScrapeComplete).
      err(`[chain-preamble] threw: ${String(e)}\n`);
    });

  const budget = deps.budgetMs ?? DEFAULT_PREAMBLE_BUDGET_MS;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<"timeout">((resolve) => {
    timer = setTimeout(() => resolve("timeout"), budget);
  });
  const outcome = await Promise.race([work.then(() => "done" as const), timeout]);
  if (timer) clearTimeout(timer);
  if (outcome === "timeout") {
    err(
      `[chain-preamble] still running after ${Math.round(budget / 1000)}s — letting the scrape ` +
        "proceed; the preamble continues in the background\n"
    );
    return { plan, timedOut: true, ran: true };
  }
  return { plan, timedOut: false, ran: true };
}
