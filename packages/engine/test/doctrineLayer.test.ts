/** BTB-doctrine layer tests — §5 residual, §7 regime classifier,
 *  §8 forecastability, §10 de-vig research, §11 dispersion, §12 model
 *  disagreement, §13 Brier/ECE, §15 leakage, §16 freeze-diff. */
import { describe, expect, it } from "vitest";
import {
  calibrationMetrics,
  classifyCompetition,
  computeResidual,
  deVigResearch,
  forecastabilityScore,
  leakAdmissible,
  marketDispersion,
  modelDisagreement,
  predictionFreezeDiff,
} from "../src/index.js";

describe("doctrine §7 — competition classifier + reliability", () => {
  it("classifies league as high reliability", () => {
    const c = classifyCompetition("Premier League");
    expect(c.type).toBe("LEAGUE");
    expect(c.reliability).toBe("high");
    expect(c.reliabilityCoeff).toBe(1);
  });
  it("classifies reserve/youth as very-low reliability", () => {
    const c = classifyCompetition("Regionalliga North II Reserve");
    expect(["RESERVE", "YOUTH"]).toContain(c.type);
    expect(c.reliabilityCoeff).toBe(0.4);
  });
  it("classifies knockout cups as moderate with strategic-variance note", () => {
    const c = classifyCompetition("UEFA Champions League");
    expect(c.type).toBe("CONTINENTAL_CUP");
    expect(c.reliability).toBe("moderate");
    expect(c.strategicVarianceNote).toBeDefined();
  });
  it("does NOT treat knockout as auto-low-scoring (that is the key doctrine)", () => {
    // No low-scoring flag is emitted by the classifier — incentives are data.
    const c = classifyCompetition("UEFA Champions League");
    expect(c.type).toBe("CONTINENTAL_CUP");
    expect((c.strategicVarianceNote ?? "").toLowerCase()).not.toContain("low-scor");
  });
});

describe("doctrine §5 — result-vs-performance residual", () => {
  it("flags persistent residuals >0.6 goals", () => {
    const fx = {
      league: "L",
      stats: {
        form: {
          home: { last5: "W3-1 W2-0 W4-2 W3-1 W2-1" }, // ~3.0 gp vs lH=1.5
          away: { last5: "L0-2 L0-1 L1-3 L0-2 L1-2" }, // ~0.7 gp vs lA=1.5
        },
      },
    };
    const r = computeResidual(fx as never, 1.5, 1.5);
    expect(r.persistent).toBe(true);
  });
  it("returns no residual when form is absent", () => {
    const r = computeResidual({ league: "L" } as never, 1.5, 1.5);
    expect(r.residualHome).toBeNull();
    expect(r.residualAway).toBeNull();
  });
});

describe("doctrine §8 — forecastability score", () => {
  it("scores rich-data fixtures higher than data-poor ones", () => {
    const rich = forecastabilityScore({
      league: "Premier League",
      nHome: 12,
      nAway: 12,
      stats: { xg: { home: { xgf: 1.8 }, away: { xgf: 1.2 } }, lineups: { home: {}, away: {} } },
      odds: { allMarkets: new Array(600) },
    });
    const poor = forecastabilityScore({
      league: "Reserve League",
      nHome: 1,
      nAway: 1,
      odds: { allMarkets: [] },
    });
    expect(rich.score).toBeGreaterThan(poor.score);
  });
  it("never hard-codes league labels — a data-rich weaker league wins", () => {
    const weakRich = forecastabilityScore({
      league: "1st Division",
      nHome: 12,
      nAway: 12,
      stats: { xg: { home: { xgf: 1.6 }, away: { xgf: 1.4 } }, lineups: { home: {}, away: {} } },
      odds: { allMarkets: new Array(800) },
    });
    const elitePoor = forecastabilityScore({
      league: "Premier League",
      nHome: 1,
      nAway: 1,
      odds: { allMarkets: [] },
    });
    expect(weakRich.score).toBeGreaterThan(elitePoor.score);
  });
});

describe("doctrine §11/§12 — dispersion & model disagreement", () => {
  it("low disagreement returns low SD across members", () => {
    const d = modelDisagreement([0.5, 0.5, 0.5]);
    expect(d.sd).toBe(0);
    expect(d.memberCount).toBe(3);
  });
  it("high disagreement is detected", () => {
    const d = modelDisagreement([0.2, 0.6, 0.7]);
    expect(d.sd).toBeGreaterThan(0.1);
  });
  it("dispersion is 0 with <2 independent probabilities", () => {
    const d = marketDispersion([0.5]);
    expect(d.n).toBe(1);
    expect(d.sd).toBe(0);
  });
});

describe("doctrine §10 — de-vig research", () => {
  it("normalizes implied probabilities and reports method delta", () => {
    const r = deVigResearch([1.9, 3.6, 4.5]); // vigged book: Σ implied ≈ 1.026
    expect(r.normalized.reduce((a, b) => a + b, 0)).toBeCloseTo(1, 5);
    expect(r.methodDiff).toBeGreaterThan(0);
  });
  it("a vig-free book yields zero method difference", () => {
    const r = deVigResearch([2.0, 4.0, 4.0]); // Σ implied = 1.00 exactly
    expect(r.methodDiff).toBeCloseTo(0, 6);
  });
});

describe("doctrine §13 — calibration metrics", () => {
  it("perfectly calibrated set has low Brier and low ECE", () => {
    const r = calibrationMetrics([
      { prob: 0.2, outcome: 0 },
      { prob: 0.8, outcome: 1 },
      { prob: 0.3, outcome: 0 },
      { prob: 0.7, outcome: 1 },
    ]);
    expect(r.brier).toBeLessThan(0.1);
    expect(r.ece).toBeLessThan(0.3);
  });
  it("empty set is safe", () => {
    expect(calibrationMetrics([])).toEqual({ brier: 0, ece: 0, n: 0 });
  });
});

describe("doctrine §15/§16 — leakage & freeze-diff", () => {
  it("rejects features dated after the prediction moment", () => {
    expect(leakAdmissible(100, 90)).toBe(false);
    expect(leakAdmissible(80, 90)).toBe(true);
    expect(leakAdmissible(null, 90)).toBe(true);
  });
  it("measures prediction-freeze information arrival", () => {
    const d = predictionFreezeDiff(0.4, 0.55);
    expect(d.delta).toBeCloseTo(0.15);
    expect(d.magnitude).toBeCloseTo(0.15);
  });
});
