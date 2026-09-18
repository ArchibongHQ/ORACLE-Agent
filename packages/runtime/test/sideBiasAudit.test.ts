import type { BetRecord } from "@oracle/engine";
import { describe, expect, it } from "vitest";
import { formatSideBiasAudit, sideBiasAudit } from "../src/calibrationFeed.js";

/** [2026-09-07 — A4 side-bias audit] Locks the class-specific reliability
 *  audit: per-class predicted-vs-observed rows, honest skip of bets lacking
 *  probabilities/scores, explicit over/under statement direction, and the
 *  small-sample tag that keeps tiny ledgers from reading as findings. */
function mkBet(over: Partial<BetRecord> = {}): BetRecord {
  return {
    id: "b",
    status: "resolved",
    home: "H",
    away: "A",
    league: "Premier League",
    mp: 0.5,
    odds: 2.0,
    outcome: "win",
    homeGoals: 1,
    awayGoals: 0,
    fp: { home: 0.5, draw: 0.3, away: 0.2 },
    marketType: "1X2",
    family: "match_result",
    resolvedAt: "2026-09-07T10:00:00Z",
    loggedAt: "2026-09-06T10:00:00Z",
    ...over,
  } as BetRecord;
}

describe("[2026-09-07 — A4 side-bias audit]", () => {
  it("computes per-class predicted-vs-observed reliability rows", () => {
    // 10 identical matches: model says home 50%, and home always wins 1-0.
    const bets = Array.from({ length: 10 }, (_, i) => mkBet({ id: `b${i}` }));
    const a = sideBiasAudit(bets);
    expect(a.totalN).toBe(10);
    expect(a.classes.home).toEqual({ n: 10, meanProb: 0.5, observed: 1.0, bias: 0.5 });
    expect(a.classes.draw!.observed).toBe(0);
    expect(a.classes.away!.observed).toBe(0);
  });

  it("skips bets without probabilities or final scores (never fabricates)", () => {
    const bets = [
      mkBet({ id: "ok" }),
      mkBet({ id: "nofp", fp: undefined }),
      mkBet({ id: "noscore", homeGoals: undefined }),
      mkBet({ id: "half-fp", fp: { home: 0.5, draw: undefined, away: 0.2 } }),
    ];
    const a = sideBiasAudit(bets);
    expect(a.totalN).toBe(1);
  });

  it("labels overstatement vs understatement with the right direction", () => {
    // Model heavily favours home (0.8) but away wins every time 0-1.
    const bets = Array.from({ length: 5 }, (_, i) =>
      mkBet({ id: `b${i}`, homeGoals: 0, awayGoals: 1, fp: { home: 0.8, draw: 0.1, away: 0.1 } })
    );
    const line = formatSideBiasAudit(sideBiasAudit(bets));
    // Home cell: predicted 80%, observed 0% → overstated, bias −80%.
    expect(line).toContain("home: pred 80.0% vs obs 0.0% (bias -80.0%, overstated");
    expect(line).toContain("(small n)"); // n=5 < 30 — labelled, never hidden
  });

  it("returns null for an empty ledger", () => {
    expect(formatSideBiasAudit(sideBiasAudit([]))).toBeNull();
  });
});
