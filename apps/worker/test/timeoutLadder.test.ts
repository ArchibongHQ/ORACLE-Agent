import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/** [2026-10-03] The scrape timeouts are nested: scrape_fixtures.py's own
 *  enrichment budget must expire BEFORE the worker kills the process, and the
 *  downstream chain wait must outlast that kill. Inverted (30-min budget under
 *  a 25-min kill) the graceful stop could never fire: the kill destroyed stdout
 *  and skipped the lake write. Read as text so the test needs no Python and no
 *  module side effects. */
const ROOT = join(__dirname, "..", "..", "..");
const read = (p: string) => readFileSync(join(ROOT, p), "utf-8");

function minutesConst(src: string, name: string): number {
  const m = src.match(new RegExp(`export const ${name} = (\\d+) \\* 60 \\* 1000`));
  if (!m) throw new Error(`${name} not found`);
  return Number(m[1]) * 60;
}

describe("scrape timeout ladder", () => {
  const py = read("tools/scrape_fixtures.py");
  const acq = read("apps/worker/src/dailyAcquisition.ts");
  const goals = read("apps/worker/src/goalsAccumulator.ts");

  const budgetMatch = py.match(/ORACLE_ENRICH_BUDGET_SEC", "(\d+)"/);
  const budgetSec = Number(budgetMatch?.[1]);
  const killSec = minutesConst(acq, "ACQUIRE_PY_TIMEOUT_MS");
  const chainSec = minutesConst(acq, "ACQUIRE_CHAIN_TIMEOUT_MS");
  const newsSec = minutesConst(acq, "NEWS_ENRICH_TIMEOUT_MS");
  const topupKillSec = minutesConst(acq, "TOPUP_ENRICH_TIMEOUT_MS");
  const topupBudgetSec = Number(py.match(/ORACLE_TOPUP_BUDGET_SEC", "(\d+)"/)?.[1]);

  it("enrich budget leaves >=10 min under the process kill for listing + lake write", () => {
    expect(budgetSec).toBeGreaterThan(0);
    expect(killSec - budgetSec).toBeGreaterThanOrEqual(600);
  });

  it("downstream chain wait covers the scrape kill plus the top-up kill plus the news kill", () => {
    expect(chainSec).toBeGreaterThanOrEqual(killSec + topupKillSec + newsSec);
  });

  it("unbounded top-up default has a worker-side kill backstop with headroom", () => {
    // 0 = run to completion (only the silence watchdog stops it early).
    expect(topupBudgetSec).toBe(0);
    // Worst observed tail (626 missing ≈ 36 min at 0.29 fix/s) fits under the kill.
    expect(topupKillSec).toBeGreaterThanOrEqual(3600);
  });

  it("goalsAccumulator's scrape uses the same kill timer", () => {
    expect(goals).toContain(`timeoutMs: ${killSec / 60} * 60 * 1000`);
  });
});
