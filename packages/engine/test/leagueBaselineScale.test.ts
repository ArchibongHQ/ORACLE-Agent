/** [2026-09-23 review R3 — league-baseline honesty]
 *
 *  The 09-23 external review surfaced two defects in how league goal
 *  environments reach the engine:
 *
 *  1. SAMPLE SIZE: the lake baselines artifact (`byName`, recency-weighted
 *     goals/game) carried no denominator into the engine, so a league whose gpg
 *     rested on a handful of matches was trusted at full weight. Fixed by
 *     empirical-Bayes shrinkage toward the doctrine prior (k = 10 matches:
 *     `value = (n·gpg + k·prior) / (n + k)`).
 *  2. SCALE: two consumers treat the map as an Over-2.5 base RATE (0-1) —
 *     Gate-12's `leagueBaseO25` anchoring and the archetype bands — while the
 *     artifact (and the static table) stores GOALS/GAME (2.25-3.2). Fixed by
 *     deriving the rate with the engine's own Poisson tail,
 *     P(total ≥ 3) = 1 - e^-λ(1 + λ + λ²/2), and by dropping any value that is
 *     not a probability.
 *
 *  The slice also repaired dead plumbing: `runOracleBetMarketEngine` accepted
 *  `opts.leagueBaseO25` but never passed it to `analyzeFixture`, so on the only
 *  production path the gate (and the `baseRateChain` that feeds the tally's
 *  `dataSignalCountOf`) was inert.
 *
 *  Every test here asserts HONESTY: no fabricated prior entry, no invented
 *  denominator, and an absent league stays absent (gate inert) rather than
 *  assumed. */
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it, vi } from "vitest";
import {
  deriveO25BaseRates,
  isValidO25Rate,
  poissonTailO25,
  sanitizeO25BaseRates,
  V3_LEAGUE_SHRINK_K,
} from "../src/index.js";
import {
  analyzeFixture,
  classifyLeagueArchetype,
  type OracleEngineFixture,
  runOracleBetMarketEngine,
  shrinkLakeBaselines,
  shrinkLeagueGpg,
} from "../src/marketsV3/oracleBetMarketEngine.js";

const NOW = new Date("2026-09-23T12:00:00Z");

/** A fixture the full gate stack actually ANALYZES (real xG + corroborated
 *  goals evidence + generous O/U prices ⇒ a BTTS-Yes pick survives to the end).
 *  Gate-12 sits deep in the candidate loop, so only a suriving pick carries the
 *  `baseRateChain` that proves the rate map reached the gate. */
function richXgFixture(): OracleEngineFixture {
  return {
    home: "Home",
    away: "Away",
    league: "Premier League",
    kickoffUtc: "2026-09-23T20:00:00Z",
    odds: {
      "1x2": { home: 1.5, draw: 4.2, away: 6.5 },
      ou25: { over: 2.35, under: 1.62 },
      ou15: { over: 1.6, under: 2.4 },
      ou35: { over: 5.0, under: 1.18 },
      btts: { yes: 2.4, no: 1.6 },
      allMarkets: [],
    },
    stats: {
      goals: {
        home: { avg_scored: 2.2, avg_conceded: 0.9 },
        away: { avg_scored: 1.9, avg_conceded: 1.1 },
      },
      recentGoals: { home: { scored_avg: 3.1 }, away: { scored_avg: 2.6 } },
      scoringConceding: {
        home: {
          btts_rate: 0.6,
          failed_to_score_rate: 0.1,
          clean_sheet_rate: 0.3,
          scoring_1h_rate: 0.4,
        },
        away: {
          btts_rate: 0.55,
          failed_to_score_rate: 0.15,
          clean_sheet_rate: 0.2,
          scoring_1h_rate: 0.35,
        },
      },
      possessionValue: { home: { shots_on_target_avg: 4.1 }, away: { shots_on_target_avg: 2.1 } },
      xg: {
        home: { xgf: 1.9, xga: 1.0, xg_confidence: "high" },
        away: { xgf: 1.6, xga: 1.2, xg_confidence: "high" },
      },
      overunder: { home: { over_2_5: 0.62 }, away: { over_2_5: 0.58 } },
    } as OracleEngineFixture["stats"],
    nHome: 10,
    nAway: 10,
  };
}

describe("poissonTailO25 — goals/game → Over-2.5 rate", () => {
  it("is the Poisson tail P(total >= 3) for the doctrine prior", () => {
    // 1 - e^-2.6 (1 + 2.6 + 3.38) = 1 - 0.0742736 * 6.98 = 0.4816
    expect(poissonTailO25(2.6)).toBeCloseTo(0.4816, 3);
    // 1 - e^-1 (1 + 1 + 0.5) = 1 - 0.3678794 * 2.5 = 0.0803
    expect(poissonTailO25(1)).toBeCloseTo(0.0803, 4);
  });

  it("is monotone in lambda and always lands inside (0,1)", () => {
    const lambdas = [0.5, 1, 2, 2.6, 3.2, 4];
    const rates = lambdas.map((l) => poissonTailO25(l));
    for (let i = 0; i < rates.length; i++) {
      expect(rates[i]).toBeGreaterThan(0);
      expect(rates[i]).toBeLessThan(1);
      if (i > 0) expect(rates[i]).toBeGreaterThan(rates[i - 1] as number);
    }
  });

  describe("league-baseline sample shrinkage (review R3)", () => {
    it("pins the shrinkage constant at 10 matches of full weight", () => {
      expect(V3_LEAGUE_SHRINK_K).toBe(10);
    });

    it("shrinks a thin sample toward the prior", () => {
      // n = 2, k = 10 ⇒ w = 1/6: 2.0 * 1/6 + 2.6 * 5/6 = 2.5
      expect(shrinkLeagueGpg("L", { L: 2.0 }, { L: 2 })).toBeCloseTo(2.5, 10);
      // 3.2 * 1/6 + 2.6 * 5/6 = 2.7
      expect(shrinkLeagueGpg("L", { L: 3.2 }, { L: 2 })).toBeCloseTo(2.7, 10);
    });

    it("leaves full-weight samples and unknown samples untouched", () => {
      expect(shrinkLeagueGpg("L", { L: 2.0 }, { L: 10 })).toBe(2.0);
      expect(shrinkLeagueGpg("L", { L: 2.0 }, { L: 400 })).toBe(2.0);
      expect(shrinkLeagueGpg("L", { L: 2.0 }, { L: 0 })).toBe(2.0);
      // No sample size known ⇒ no shrinkage (never a fabricated denominator).
      expect(shrinkLeagueGpg("L", { L: 2.0 })).toBe(2.0);
      expect(shrinkLeagueGpg("L", { L: 2.0 }, {})).toBe(2.0);
    });

    it("never invents a baseline for a league the artifact does not carry", () => {
      expect(shrinkLeagueGpg("Absent", {}, { Absent: 5 })).toBeUndefined();
      expect(Number.isNaN(shrinkLeagueGpg("Bad", { Bad: Number.NaN }, { Bad: 5 }))).toBe(true);
      expect(shrinkLeagueGpg("Neg", { Neg: -1 }, { Neg: 5 })).toBe(-1);
    });

    it("shrinkLakeBaselines is pure and key-preserving", () => {
      const input = { Thin: 3.0, Thick: 2.4 };
      const out = shrinkLakeBaselines(input, { Thin: 2, Thick: 500 });
      expect(Object.keys(out).sort()).toEqual(["Thick", "Thin"]);
      expect(out.Thin).toBeLessThan(3.0); // pulled toward the 2.6 prior
      expect(out.Thick).toBe(2.4); // full weight ⇒ byte-identical
      expect(input).toEqual({ Thin: 3.0, Thick: 2.4 }); // not mutated
    });
  });

  describe("deriveO25BaseRates — the Gate-12 rate map", () => {
    it("converts goals/game to an Over-2.5 rate", () => {
      const rates = deriveO25BaseRates({ "Serie A": 2.6 });
      expect(rates["Serie A"]).toBeCloseTo(0.4816, 3);
    });

    it("shrinks thin samples BEFORE converting (raw → prior direction)", () => {
      const priorRate = poissonTailO25(2.6);
      const rawRate = poissonTailO25(3.0);
      const shrunkRate = deriveO25BaseRates({ L: 3.0 }, { L: 2 }).L as number;
      expect(shrunkRate).toBeLessThan(rawRate);
      expect(Math.abs(shrunkRate - priorRate)).toBeLessThan(Math.abs(rawRate - priorRate));
    });

    it("never emits a non-rate: unusable baselines drop the league entirely", () => {
      expect(deriveO25BaseRates({ A: -1, B: 0, C: Number.NaN })).toEqual({});
    });

    it("keeps leagues the artifact does not carry out of the map (never assumed)", () => {
      expect(Object.keys(deriveO25BaseRates({ "Serie A": 2.6 }))).toEqual(["Serie A"]);
    });
  });

  describe("sanitizeO25BaseRates — a mis-scaled caller stays visible, never trusted", () => {
    it("keeps probabilities and reports every rejected entry", () => {
      const { rates, rejected } = sanitizeO25BaseRates({
        A: 0.48,
        B: 2.6,
        C: 0,
        D: Number.NaN,
        E: 1,
      });
      expect(rates).toEqual({ A: 0.48 });
      expect(rejected).toEqual(["B", "C", "D", "E"]);
    });

    it("is inert for an absent map", () => {
      expect(sanitizeO25BaseRates(undefined)).toEqual({ rates: {}, rejected: [] });
    });

    it("isValidO25Rate rejects everything outside (0,1)", () => {
      expect(isValidO25Rate(0.48)).toBe(true);
      expect(isValidO25Rate(0.0001)).toBe(true);
      for (const bad of [0, 1, -0.1, 2.6, Number.NaN, Number.POSITIVE_INFINITY, "0.48", null]) {
        expect(isValidO25Rate(bad)).toBe(false);
      }
    });
  });

  describe("classifyLeagueArchetype — rate bands, not goals/game", () => {
    it("classifies the STATIC gpg table correctly (no longer 'everything chaotic')", () => {
      // 3.2 ⇒ 0.620 (chaotic) · 2.85 ⇒ 0.542 (balanced) · 2.6 ⇒ 0.482 (balanced)
      expect(classifyLeagueArchetype("Eredivisie", undefined, null)).toBe("chaotic");
      expect(classifyLeagueArchetype("Premier League", undefined, null)).toBe("balanced");
      expect(classifyLeagueArchetype("Serie A", undefined, null)).toBe("balanced");
    });

    it("does not trust a goals/game map handed in as rates (inert, not wrong)", () => {
      // 2.6 is not a probability ⇒ the band test is skipped, not mis-scaled into a
      // false "chaotic" verdict.
      expect(classifyLeagueArchetype("Mystery League", { "Mystery League": 2.6 }, null)).toBe(
        "balanced"
      );
    });

    it("still honours a genuine rate map over the static table, and the card escalation", () => {
      expect(classifyLeagueArchetype("Serie A", { "Serie A": 0.4 }, null)).toBe("defensive");
      expect(classifyLeagueArchetype("Serie A", { "Serie A": 0.6 }, null)).toBe("chaotic");
      expect(classifyLeagueArchetype("Serie A", undefined, 4.8)).toBe("chaotic");
    });
  });

  describe("Gate-12 plumbing — leagueBaseO25 actually reaches analyzeFixture (review R3)", () => {
    it("anchors the totals/BTTS pick to the rate map and stamps the chain", () => {
      const a = analyzeFixture(richXgFixture(), NOW, undefined, undefined, {
        "Premier League": 0.48,
      });
      expect(a.status).toBe("ANALYZED");
      const chained = a.candidates.filter((c) => c.baseRateChain != null);
      expect(chained.length).toBeGreaterThan(0);
      for (const c of chained) {
        expect(c.baseRateChain).toContain("League O2.5 base 48.0%");
      }
    });

    it("omitting the map leaves the gate inert (never assumed)", () => {
      const a = analyzeFixture(richXgFixture(), NOW);
      expect(a.status).toBe("ANALYZED");
      expect(a.candidates.some((c) => c.baseRateChain != null)).toBe(false);
    });

    it("runOracleBetMarketEngine reads and sanitizes opts.leagueBaseO25 (never trusts a gpg map)", () => {
      const writes: string[] = [];
      const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: unknown) => {
        writes.push(String(chunk));
        return true;
      });
      try {
        const slate = runOracleBetMarketEngine([richXgFixture()], {
          date: "2026-09-23",
          leagueBaseO25: { "Premier League": 2.6 },
        });
        expect(slate.candidates.some((c) => c.baseRateChain != null)).toBe(false);
      } finally {
        spy.mockRestore();
      }
      expect(writes.join("")).toContain("Gate-12 leagueBaseO25: dropped 1 non-rate entry");
    });

    it("forwards the sanitized map as analyzeFixture's 5th argument (dead-plumbing guard)", () => {
      // The 2026-09-23 bug: `opts.leagueBaseO25` was ACCEPTED and silently never
      // forwarded, so the gate was inert on the only production path. A synthetic
      // fixture cannot observe this end-to-end (the pick survives to the chain but
      // fails G1/class floors, so no viable candidate remains on the slate), so the
      // call-site wiring is pinned at source level — the same conformance pattern
      // ste100Conformance.test.ts uses for engine invariants.
      const src = readFileSync(
        resolve(
          dirname(fileURLToPath(import.meta.url)),
          "..",
          "src",
          "marketsV3",
          "oracleBetMarketEngine.ts"
        ),
        "utf8"
      );
      expect(src).toMatch(
        /analyzeFixture\(\s*fx,\s*nowUtc,\s*opts\.lakeBaselines,\s*opts\.calibrationFactor,\s*Object\.keys\(leagueO25Rates\)\.length > 0 \? leagueO25Rates : undefined\s*\)/
      );
    });
  });

  it("passes non-positive / non-finite values through (never fabricates)", () => {
    expect(poissonTailO25(0)).toBe(0);
    expect(Number.isNaN(poissonTailO25(Number.NaN))).toBe(true);
    expect(poissonTailO25(Number.POSITIVE_INFINITY)).toBe(Number.POSITIVE_INFINITY);
  });
});
