/** [2026-10-03 audit] S1 must gate push-capable legs on PUSH-AWARE EV.
 *
 *  Evidence: the 2026-10-03 board's #1 row (Selection Policy v3 on) was
 *  `HNK Capljina v Tomislav Tomislavgrad | DNB Away @ 2.20 | model 50.9% |
 *  EV -10.0% | track value`. The engine priced that leg correctly (its `ev`
 *  field is push-aware: −10%), but S1 recomputed EV as `p·odds − 1` on the
 *  win-OR-push probability: 0.509 × 2.20 − 1 = +12.0%, which clears the +3.5%
 *  floor AND became the row's rank key — so the board's worst bet ranked first.
 */
import { describe, expect, it } from "vitest";
import {
  evaluateS1,
  type OracleBetCandidate,
  passesS1,
  runSelectionV3,
  type SelectionRow,
} from "../src/index.js";

const NOW = new Date("2026-10-03T08:00:00Z");

const candidate = (over: Partial<OracleBetCandidate> = {}): OracleBetCandidate =>
  ({
    home: "HNK Capljina",
    away: "Tomislav Tomislavgrad",
    league: "Croatia Druga HNL",
    kickoffUtc: "2026-10-03T14:00:00Z",
    market: "DNB Away",
    marketType: "dnb_away",
    bookOdds: 2.2,
    modelProb: 0.509,
    pAdj: 0.509,
    bookProb: 1 / 2.2,
    marketFair: 0.47,
    marketMargin: 0.06,
    ev: -0.1,
    edge: 0.039,
    corroborationCount: 3,
    corroborationReasons: ["xG edge", "venue scoring rates", "recency goals"],
    flags: [],
    gateReasons: [],
    gatePass: true,
    dqs: 93,
    lambdaBasis: "fixture-xg",
    lambda: { lH: 1.1, lA: 1.2, rho: -0.05, hfaApplied: false, hasRealXg: true },
    ...over,
  }) as unknown as OracleBetCandidate;

describe("S1 — push-capable legs gate on push-aware EV (2026-10-03)", () => {
  it("the Capljina DNB Away row (ev −10%) does NOT board", () => {
    const run = runSelectionV3([candidate()], NOW);
    expect(run.rows).toHaveLength(0);
    expect(run.census.s1Passed).toBe(0);
    expect(run.census.nearMisses[0]?.detail).toMatch(/EV -10\.00%/);
  });

  it("positive control: a genuinely +EV DNB still boards, ranked on its push-aware EV", () => {
    // p(win+push) 0.60, p(push) 0.15 ⇒ pWin 0.45 ⇒ EV 0.45·2.2 + 0.15 − 1 = +14%.
    const run = runSelectionV3([candidate({ pAdj: 0.6, modelProb: 0.6, ev: 0.14 })], NOW);
    expect(run.rows).toHaveLength(1);
    expect(run.rows[0]?.track).toBe("value");
  });

  it("an explicit pPush on the S1 row is honoured (no payload needed)", () => {
    const row: SelectionRow = {
      fixtureKey: "a|b",
      home: "A",
      away: "B",
      league: "L",
      kickoffUtc: "2026-10-03T14:00:00Z",
      market: "AH Away +1",
      marketType: "ah_away_plus1",
      odds: 2.2,
      p: 0.509,
      pPush: 0.183,
      fair: 0.47,
      margin: 0.06,
      corroborationCount: 3,
      contradictingCount: 0,
      dataWeightPositive: true,
      dataSources: 3,
      row: null,
    };
    const v = evaluateS1(row);
    expect(v.track).toBeNull();
    expect(v.ev).toBeCloseTo((0.509 - 0.183) * 2.2 + 0.183 - 1, 10);
    // Same row without the push: the outright EV is unchanged behaviour.
    const { pPush: _drop, ...outright } = row;
    expect(passesS1({ ...outright, marketType: "over25" }, "value").ok).toBe(true);
  });

  it("a half-line AH (no push possible) keeps the outright EV", () => {
    const v = evaluateS1({
      fixtureKey: "a|b",
      home: "A",
      away: "B",
      league: "L",
      kickoffUtc: "2026-10-03T14:00:00Z",
      market: "AH Away +0.5",
      marketType: "ah_away_plus05",
      odds: 2.2,
      p: 0.509,
      fair: 0.47,
      margin: 0.06,
      corroborationCount: 3,
      contradictingCount: 0,
      dataWeightPositive: true,
      dataSources: 3,
      row: { ev: -0.1 },
    });
    expect(v.ev).toBeCloseTo(0.509 * 2.2 - 1, 10);
    expect(v.track).toBe("value");
  });
});
