/** [Episode-1 G1/G2/G3 — 2026-09-27] Regression tests for the three report-only
 *  products and, above all, for the SEPARATION that makes them safe:
 *
 *    G1 priceIntegrity.ts   — fixed-key odds vs the allMarkets catalogue.
 *    G2 divergenceReport.ts — the Mispricing Report (model − de-vigged market).
 *    G3 nullMap.ts          — granular-coverage census + the tail guard.
 *
 *  What is locked here:
 *    1. the three modes are tri-state, and an unrecognised value falls back to
 *       the caller's default rather than silently enabling;
 *    2. "off" is INERT — each builder returns undefined, so the artifact carries
 *       no key and the release is byte-identical to the pre-Episode-1 engine;
 *    3. G2's grouping keys and its exploitability rank are what the docs claim,
 *       and a "blind spot" needs BOTH a large mean and a repeated pattern;
 *    4. G2 NEVER touches tally supremacy — the module source carries no tally
 *       reference, and neither do G1/G3 (the drift the tally law exists to
 *       prevent);
 *    5. the tail guard fires exactly on the two documented conditions and stays
 *       silent on everything else (never fabricate a reason);
 *    6. a real engine run stamps the three panels, and all of them disappear
 *       under the "off" env — the rollback path.
 *
 *  Every odds shape and market label below is a real 2026-09-27 sidecar shape.
 */

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  BLIND_SPOT_PP,
  buildDivergenceReport,
  buildNullMapRow,
  buildPriceIntegrityReport,
  compareLegs,
  DIVERGENCE_ENV,
  type DivergenceCandidate,
  fixedKeyLegs,
  goalLineOf,
  hasGranularGoalsSource,
  leagueFamily,
  marketClass,
  NULL_MAP_ENV,
  PRICE_INTEGRITY_ENV,
  type PriceIntegrityConfig,
  type PriceIntegrityFixture,
  parseDivergenceMode,
  parseNullMapMode,
  parsePriceIntegrityMode,
  resolveDivergenceConfig,
  resolveNullMapConfig,
  resolvePriceIntegrityConfig,
  summariseNullMapRows,
  tailGuardVerdict,
} from "../src/index.js";

afterEach(() => {
  vi.unstubAllEnvs();
});

/** Read a module's CODE with comments removed.
 *
 *  The separation pins below must be about what a module DOES, not about what it
 *  SAYS: each of these headers deliberately names `TALLY_SLOTS`/`marketTally` to
 *  explain the guard it obeys. Matching prose would either fail constantly or
 *  force the explanation out of the file — so the prose is stripped and the
 *  remaining code is checked. */
function codeOf(...segments: string[]): string {
  const here = dirname(fileURLToPath(import.meta.url));
  return readFileSync(join(here, ...segments), "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}

const PI_ON: PriceIntegrityConfig = { mode: "on", tolPp: 5 };
const PI_SHADOW: PriceIntegrityConfig = { ...PI_ON, mode: "shadow" };
const PI_OFF: PriceIntegrityConfig = { ...PI_ON, mode: "off" };

describe("[G1/G2/G3] tri-state modes", () => {
  it("accepts on/shadow/off (any case, trimmed) and rejects everything else", () => {
    expect(parsePriceIntegrityMode("on", "shadow")).toBe("on");
    expect(parsePriceIntegrityMode(" SHADOW ", "on")).toBe("shadow");
    expect(parsePriceIntegrityMode("off", "on")).toBe("off");
    expect(parseDivergenceMode("on", "shadow")).toBe("on");
    expect(parseNullMapMode("off", "shadow")).toBe("off");
  });

  it("falls back to the caller's default on garbage — never silently enabling", () => {
    for (const bad of ["live", "true", "1", "yes", ""]) {
      expect(parsePriceIntegrityMode(bad, "shadow")).toBe("shadow");
      expect(parseDivergenceMode(bad, "shadow")).toBe("shadow");
      expect(parseNullMapMode(bad, "shadow")).toBe("shadow");
    }
    expect(parsePriceIntegrityMode(undefined, "off")).toBe("off");
  });

  it("ships SHADOW by default with the prompt's 5pp bar", () => {
    expect(resolvePriceIntegrityConfig()).toEqual({ mode: "shadow", tolPp: 5 });
    expect(resolveDivergenceConfig()).toEqual({ mode: "shadow" });
    expect(resolveNullMapConfig()).toEqual({ mode: "shadow" });
  });

  it("reads the env override, and clamps an out-of-range tolerance back", () => {
    vi.stubEnv(PRICE_INTEGRITY_ENV, "on");
    vi.stubEnv("ORACLE_PRICE_INTEGRITY_TOL", "2.5");
    expect(resolvePriceIntegrityConfig()).toEqual({ mode: "on", tolPp: 2.5 });
    // A nonsensical tolerance must not widen the bar silently.
    vi.stubEnv("ORACLE_PRICE_INTEGRITY_TOL", "900");
    expect(resolvePriceIntegrityConfig().tolPp).toBe(5);
    vi.stubEnv(DIVERGENCE_ENV, "on");
    expect(resolveDivergenceConfig().mode).toBe("on");
    vi.stubEnv(NULL_MAP_ENV, "on");
    expect(resolveNullMapConfig().mode).toBe("on");
  });
});

const SIDECAR_ODDS = {
  dc: { "1x": 1.25, "12": 1.6, x2: 3.4 },
  ou15: { over: 1.22, under: 4.2 },
  ou25: { over: 1.55, under: 2.4 },
  btts: { yes: 1.72, no: 2.05 },
  dnb: { home: 1.5, away: 2.5 },
  ah: { home: 1.9, away: 1.95, line: -0.5 },
};

describe("[G1] price integrity: fixed keys vs the catalogue", () => {
  it("mirrors every two-way fixed key plus the AH pair with the engine's sign convention", () => {
    const legs = fixedKeyLegs(SIDECAR_ODDS);
    const byKey = Object.fromEntries(legs.map((l) => [l.key, l.marketType]));
    expect(byKey["ou25.over"]).toBe("over25");
    expect(byKey["ou25.under"]).toBe("under25");
    expect(byKey["btts.no"]).toBe("btts_no");
    expect(byKey["dc.x2"]).toBe("dc_x2");
    expect(byKey["dnb.away"]).toBe("dnb_away");
    // AH -0.5 => HOME gives: home rides ah_home_minus05, away ah_away_plus05.
    expect(byKey["ah.home"]).toBe("ah_home_minus05");
    expect(byKey["ah.away"]).toBe("ah_away_plus05");
    // Implied probability is 1/odds, carried as a fraction.
    expect(legs.find((l) => l.key === "ou25.over")?.implied).toBeCloseTo(1 / 1.55, 10);
  });

  it("skips an AH line the ladder does not mirror instead of guessing one", () => {
    const legs = fixedKeyLegs({ ...SIDECAR_ODDS, ah: { home: 1.9, away: 1.95, line: -0.15 } });
    expect(legs.some((l) => l.key.startsWith("ah."))).toBe(false);
    expect(legs.some((l) => l.key === "ou25.over")).toBe(true);
  });

  it("is tolerant: strings, missing blocks and junk never throw or fabricate a leg", () => {
    expect(fixedKeyLegs(undefined)).toEqual([]);
    expect(fixedKeyLegs({})).toEqual([]);
    expect(fixedKeyLegs({ ou25: { over: "1.55" } })[0]?.marketType).toBe("over25");
    // A price at or below 1.0 is not a price.
    expect(fixedKeyLegs({ ou25: { over: 1 } })).toEqual([]);
    expect(fixedKeyLegs({ ou25: { over: null, under: undefined } })).toEqual([]);
  });

  it("verdicts: match inside tolerance, mismatch outside, unmirrored when no twin", () => {
    const legs = fixedKeyLegs({ ou25: { over: 1.55 }, btts: { yes: 1.72 }, dnb: { home: 1.5 } });
    // 1.55 vs 1.56 => ~0.4pp (match) · 1.72 vs 2.60 => ~19.7pp (mismatch) ·
    // the DNB leg has no catalogue twin => unmirrored.
    const f = compareLegs(legs, { over25: 1.56, btts_yes: 2.6 }, 5);
    const byKey = Object.fromEntries(f.map((x) => [x.key, x]));
    expect(byKey["ou25.over"]?.verdict).toBe("match");
    expect(byKey["btts.yes"]?.verdict).toBe("mismatch");
    expect(byKey["btts.yes"]?.deltaPp).toBeGreaterThan(19);
    expect(byKey["dnb.home"]?.verdict).toBe("unmirrored");
    expect(byKey["dnb.home"]?.deltaPp).toBeNull();
  });

  it("expresses the bar in probability points, so a short and a long price are judged alike", () => {
    // 1.05 vs 1.09 is ~3.5pp — inside the 5pp bar despite an 8-point odds gap.
    expect(
      compareLegs(fixedKeyLegs({ ou25: { over: 1.05 } }), { over25: 1.09 }, 5)[0]?.verdict
    ).toBe("match");
    // 9.0 vs 9.6 is ~0.7pp — also inside, though the odds differ by 0.6.
    expect(compareLegs(fixedKeyLegs({ ou25: { over: 9 } }), { over25: 9.6 }, 5)[0]?.verdict).toBe(
      "match"
    );
  });

  const fixture = (over: Partial<PriceIntegrityFixture> = {}): PriceIntegrityFixture => ({
    key: "ev1",
    fixture: "A v B",
    league: "Eliteserien",
    odds: SIDECAR_ODDS,
    catalogue: { over25: 1.55, under25: 2.4, btts_yes: 1.72, btts_no: 2.05 },
    ...over,
  });

  it("census: counts legs, names the offending market types, and ranks worst first", () => {
    const clean = fixture({ key: "clean", fixture: "C v D" });
    const dirty = fixture({
      key: "dirty",
      fixture: "E v F",
      catalogue: { over25: 2.2, btts_yes: 1.72 }, // ou25.over + btts_no mismatch
    });
    const rep = buildPriceIntegrityReport([clean, dirty], PI_SHADOW);
    expect(rep).toBeDefined();
    expect(rep?.mode).toBe("shadow");
    expect(rep?.fixturesChecked).toBe(2);
    expect(rep?.legsChecked).toBe(13 + 13); // ou15(2) ou25(2) btts(2) dnb(2) dc(3) ah(2)
    expect(rep?.mismatched).toBeGreaterThan(0);
    expect(Object.keys(rep?.mismatchByMarketType ?? {})).toContain("over25");
    expect(rep?.fixtures[0]?.fixture).toBe("E v F");
    expect(rep?.unmirroredMarketTypes).toContain("dnb_home");
    // Shadow QUARANTINES NOTHING — that is the whole point of the default.
    expect(rep?.quarantined).toEqual([]);
    expect(rep?.fixtures.every((r) => r.quarantined === false)).toBe(true);
  });

  it("mode on quarantines the offending fixture; mode off computes nothing", () => {
    // A catalogue quoting 2.20 where the fixed key says 1.55 is ~19pp of implied
    // probability apart — one of the two scrape passes is wrong, so the fixture
    // cannot be priced off either.
    const dirty = fixture({ catalogue: { over25: 2.2, under25: 2.4 } });
    const on = buildPriceIntegrityReport([dirty], PI_ON);
    expect(on?.quarantined).toContain("ev1");
    expect(on?.fixtures[0]?.quarantined).toBe(true);
    // The SAME fixture is clean under shadow, which is the default.
    expect(buildPriceIntegrityReport([dirty], PI_SHADOW)?.quarantined).toEqual([]);
    expect(buildPriceIntegrityReport([dirty], PI_OFF)).toBeUndefined();
  });

  it("a fixture with no mirrorable fixed key is not counted as checked", () => {
    const rep = buildPriceIntegrityReport([fixture({ odds: {} })], PI_SHADOW);
    expect(rep?.fixturesChecked).toBe(0);
    expect(rep?.legsChecked).toBe(0);
  });
});

describe("[G1] price integrity: the SHIPPED rows vs the catalogue", () => {
  /** The delivered-feed shape helper: typed blocks EMPTY (the real 2026-09-27
   *  sidecar arrived with `{}` typed blocks and every price in allMarkets). */
  const fixture = (over: Partial<PriceIntegrityFixture> = {}): PriceIntegrityFixture => ({
    key: "ev1",
    fixture: "A v B",
    league: "Eliteserien",
    odds: {},
    catalogue: { over25: 1.56, under25: 2.4, btts_yes: 1.72, btts_no: 2.05 },
    ...over,
  });

  it("compares the price a row SHIPPED at against the catalogue twin", () => {
    // Same prices in both passes ⇒ clean; the candidate namespace can never
    // collide with a fixed-key receipt in the same findings list.
    const rep = buildPriceIntegrityReport(
      [fixture({ catalogue: { over25: 1.56, btts_yes: 1.72, dc_1x: 1.4 }, odds: {} })],
      PI_SHADOW
    );
    expect(rep?.candidateLegsChecked).toBe(0); // no candidates passed ⇒ nothing examined
    expect(rep?.fixedKeyLegsChecked).toBe(0);

    const withCands = buildPriceIntegrityReport(
      [
        fixture({
          catalogue: { over25: 1.56, btts_yes: 2.6 },
          candidates: [
            { market: "Over/Under 2.5 Over", marketType: "over25", bookOdds: 1.55 },
            { market: "GG/NG Yes", marketType: "btts_yes", bookOdds: 1.72 },
          ],
        }),
      ],
      PI_SHADOW
    );
    expect(withCands).toBeDefined();
    expect(withCands?.candidateLegsChecked).toBe(2);
    expect(withCands?.matched).toBe(1);
    expect(withCands?.mismatched).toBe(1);
    expect(withCands?.mismatchByMarketType).toHaveProperty("btts_yes");
    // The receipt carries BOTH numbers, quoted, so the reader can adjudicate.
    const f = withCands?.fixtures[0]?.findings.find((x) => x.marketType === "over25");
    expect(f?.fixedOdds).toBe(1.55);
    expect(f?.catalogueOdds).toBe(1.56);
    expect(f?.verdict).toBe("match"); // 1.55 vs 1.56 ≈ 0.4pp — inside the bar
  });

  it("phantom edge: a shipped price that is NOT in the book is a mismatch, named", () => {
    // The candidate shipped at 1.55 where the book quotes 2.20 — ~19pp apart.
    // That is a price off a number the owner cannot bet into.
    const rep = buildPriceIntegrityReport(
      [
        fixture({
          catalogue: { over25: 2.2 },
          candidates: [{ market: "Over/Under 2.5 Over", marketType: "over25", bookOdds: 1.55 }],
        }),
      ],
      PI_ON
    );
    expect(rep?.quarantined).toContain("ev1");
    expect(rep?.mismatchByMarketType).toHaveProperty("over25");
  });

  it("an empty typed block with shipped candidates IS checked — the real path", () => {
    const rep = buildPriceIntegrityReport(
      [
        fixture({
          catalogue: { over25: 1.56 },
          candidates: [{ market: "Over/Under 2.5 Over", marketType: "over25", bookOdds: 1.55 }],
        }),
      ],
      PI_SHADOW
    );
    expect(rep?.fixedKeyLegsChecked).toBe(0);
    expect(rep?.candidateLegsChecked).toBe(1);
    expect(rep?.legsChecked).toBe(1);
    expect(rep?.fixturesChecked).toBe(1);
    expect(rep?.candidateCoverageAbsent).toBe(false);
  });

  it("coverage absence is reported as a fact, never inferred from a zero count", () => {
    const rep = buildPriceIntegrityReport(
      [
        fixture({
          catalogue: {}, // no twin anywhere
          candidates: [{ market: "Double Chance 1X", marketType: "dc_1x", bookOdds: 1.4 }],
        }),
      ],
      PI_SHADOW
    );
    expect(rep?.candidateLegsChecked).toBe(1);
    expect(rep?.unmirrored).toBe(1);
    expect(rep?.candidateCoverageAbsent).toBe(true);
    // Unmirrored is a GAP, never a mismatch — quarantine must not fire on it.
    expect(buildPriceIntegrityReport([fixture({})], PI_ON)?.quarantined ?? []).toEqual([]);
  });
});

describe("[G2] divergence: the Mispricing Report", () => {
  it("league families merge sub-groups but never merge a pricing regime", () => {
    expect(leagueFamily("Tercera Federacion, Group 7")).toBe("Tercera Federacion");
    expect(leagueFamily("2. Liga, Division B, Group 2")).toBe("2. Liga");
    expect(leagueFamily("Regionalliga Women")).toBe("Regionalliga Women");
    // DELIBERATE DIVERGENCE from the retired audit fork's classify.py, which collapsed
    // this form to "Regionalliga" despite its own docstring. A women's league is
    // a different pricing regime and must not be folded into its parent family.
    expect(leagueFamily("Regionalliga, Women")).toBe("Regionalliga, Women");
    // Youth marker too — and the conservative answer keeps the whole label
    // rather than inventing a tidier one.
    expect(leagueFamily("Tercera Federacion, Group 7 Youth")).toBe(
      "Tercera Federacion, Group 7 Youth"
    );
    expect(leagueFamily("")).toBe("Unknown");
    expect(leagueFamily(null)).toBe("Unknown");
    expect(leagueFamily("  ")).toBe("Unknown");
  });

  it("market classes are label+token driven, half-prefixed, and never guessed", () => {
    expect(marketClass("sh_dc_1x", "2nd Half - Double Chance")).toBe("2H DC");
    expect(marketClass("fh_over05", "1st Half - Over/Under")).toBe("1H Total O/U");
    expect(marketClass("dc1x_and_over25", "Home/Draw & Over 2.5")).toBe("Combo");
    expect(marketClass("corners_over85", "Corners - Over/Under")).toBe("Corners");
    expect(marketClass("team_home_over05", "Home Team Over/Under")).toBe("Team Total");
    expect(marketClass("ah_away_plus05", "Asian Handicap Away (+0.5)")).toBe("AH");
    expect(marketClass("away_or_over25", "Away or Over 2.5")).toBe("Side-or-Over");
    expect(marketClass("over25", "Over 2.5")).toBe("Total O/U");
    expect(marketClass("gb_home_1_3", "Goal Bounds")).toBe("Goal Bounds");
    // Unknown token + unknown label => "Other", never folded into a real class.
    expect(marketClass("something_new", "Mystery Market")).toBe("Other");
  });

  const cand = (over: Partial<DivergenceCandidate> = {}): DivergenceCandidate => ({
    home: "H",
    away: "A",
    league: "Eliteserien",
    market: "2nd Half - Double Chance",
    marketType: "sh_dc_1x",
    modelProb: 0.95,
    marketFair: 0.6,
    bookOdds: 1.5,
    ...over,
  });

  it("groups by class × family × market and ranks by exploitability (n × mean|edge|)", () => {
    const rows = [
      // One deep group: 3 fixtures, ~35pp each => mean|edge| 35, exploitability 105.
      cand({ home: "A1" }),
      cand({ home: "A2" }),
      cand({ home: "A3" }),
      // A single huge outlier in its OWN group: 1 row at 57pp => exploitability 57
      // — ranked BELOW the repeated 35pp finding, which is the whole point: a
      // repeated mispricing beats a one-off.
      cand({
        home: "B1",
        modelProb: 0.99,
        marketFair: 0.42,
        market: "Corners - Over/Under",
        marketType: "corners_over85",
      }),
    ];
    const rep = buildDivergenceReport(rows, {
      generatedAt: "2026-09-27T00:00:00Z",
      mode: "shadow",
    });
    expect(rep).toBeDefined();
    expect(rep?.candidatesExamined).toBe(4);
    expect(rep?.marketGroups).toBe(2);
    expect(rep?.marketGroupsRanked[0]?.n).toBe(3);
    expect(rep?.marketGroupsRanked[0]?.exploitability).toBeGreaterThan(
      rep?.marketGroupsRanked[1]?.exploitability ?? 0
    );
    expect(rep?.marketGroupsRanked[0]?.meanEdgePp).toBeCloseTo(35, 0);
    expect(rep?.marketGroupsRanked[0]?.fixtures).toBe(3);
  });

  it("a blind spot needs BOTH magnitude and repetition — thin groups are reported, never tagged", () => {
    const rows = [
      // 3 rows at 35pp: a pattern.
      cand({ home: "A1" }),
      cand({ home: "A2" }),
      cand({ home: "A3" }),
      // 2 rows at 57pp in their own group: bigger, but n < MIN_N_FOR_PATTERN.
      cand({
        home: "B1",
        modelProb: 0.99,
        marketFair: 0.42,
        market: "Corners - Over/Under",
        marketType: "corners_over85",
      }),
      cand({
        home: "B2",
        modelProb: 0.99,
        marketFair: 0.42,
        market: "Corners - Over/Under",
        marketType: "corners_over85",
      }),
    ];
    const rep = buildDivergenceReport(rows, { generatedAt: "t", mode: "shadow" });
    expect(rep?.blindSpotCount).toBe(1);
    expect(rep?.strongBlindSpotCount).toBe(1);
    expect(rep?.strongBlindSpots[0]?.n).toBe(3);
    expect(rep?.blindSpots[0]?.meanAbsEdgePp).toBeGreaterThan(15);
    expect(rep?.blindSpots[0]?.shareOver10pp).toBe(1);
    // The thin-but-huge group is still VISIBLE in the ranked table...
    const thin = rep?.marketGroupsRanked.find((g) => g.marketClass === "Corners");
    expect(thin?.n).toBe(2);
    expect(thin?.maxAbsEdgePp).toBeCloseTo(57, 0);
    // ...and it is not called a blind spot.
    expect(rep?.blindSpots.some((g) => g.marketClass === "Corners")).toBe(false);
  });

  it("skips rows with no de-vigged fair probability, and SAYS how many it skipped", () => {
    const rows = [cand(), { ...cand(), marketFair: undefined }, { ...cand(), modelProb: NaN }];
    const rep = buildDivergenceReport(rows, { generatedAt: "t", mode: "shadow" });
    expect(rep?.candidatesExamined).toBe(1);
    expect(rep?.candidatesSkippedNoMarketFair).toBe(2);
  });

  it("off computes nothing; empty input never divides by zero", () => {
    expect(buildDivergenceReport([cand()], { generatedAt: "t", mode: "off" })).toBeUndefined();
    const empty = buildDivergenceReport([], { generatedAt: "t", mode: "shadow" });
    expect(empty?.candidatesExamined).toBe(0);
    expect(empty?.summary.meanAbsEdgePp).toBeNull();
    expect(empty?.blindSpotCount).toBe(0);
  });

  it("EP2-10 family×class matrix rolls up the same rows, ranked by exploitability", () => {
    const rows = [
      cand({ home: "A1" }),
      cand({ home: "A2" }),
      cand({ home: "A3" }),
      cand({
        home: "B1",
        modelProb: 0.99,
        marketFair: 0.42,
        market: "Corners - Over/Under",
        marketType: "corners_over85",
      }),
    ];
    const rep = buildDivergenceReport(rows, { generatedAt: "t", mode: "shadow" });
    expect(rep?.byFamilyMatrix).toBeDefined();
    // 2H DC × Eliteserien: 3 rows at ~35pp ⇒ exploitability ~105, top rank.
    const top = rep?.byFamilyMatrix[0];
    expect(top?.leagueFamily).toBe("Eliteserien");
    expect(top?.marketClass).toBe("2H DC");
    expect(top?.n).toBe(3);
    expect(top?.exploitability).toBeCloseTo(105, 0);
    // Corners row lands in its own cell, ranked below.
    expect(rep?.byFamilyMatrix).toHaveLength(2);
    expect(rep?.byFamilyMatrix[1]?.marketClass).toBe("Corners");
    // Empty input ⇒ empty matrix, never a divide-by-zero.
    const empty = buildDivergenceReport([], { generatedAt: "t", mode: "shadow" });
    expect(empty?.byFamilyMatrix).toEqual([]);
  });

  it("SEPARATION: the module never touches the tally — divergence cannot re-seat", () => {
    const src = codeOf("..", "src", "marketsV3", "divergenceReport.ts");
    expect(src).not.toMatch(
      /TALLY_SLOTS|marketTally|selectLumpedSlate|tallyForCandidate|tallyScore/
    );
    expect(BLIND_SPOT_PP).toBe(10);
  });
});

describe("[G3] null map: the granular-coverage census", () => {
  it("an empty or blank group is ABSENT, not present — the scraper's own null", () => {
    const row = buildNullMapRow({
      key: "ev1",
      fixture: "A v B",
      league: "Eliteserien",
      stats: {
        xg: { home: { xgf: 1.4, xga: 1.1 }, away: { xgf: 1.2, xga: 1.3 } },
        goals: { home: { avg_scored: 1.7 }, away: { avg_scored: 1.1 } },
        h2h: {}, // acquired nothing => counts as missing
        availability: { home: [], away: [] }, // empty arrays => missing
      },
      hasGoalsSource: true,
    });
    expect(row.presentCount).toBe(2);
    expect(row.missing).toContain("h2h");
    expect(row.missing).toContain("availability");
    expect(row.missing).toContain("lineup");
    expect(row.coverageShare).toBeCloseTo(2 / row.fieldCount, 10);
    expect(row.noGoalsSource).toBe(false);
  });

  it("flags a fixture with NO granular goals source — priced off a prior", () => {
    const row = buildNullMapRow({
      key: "ev2",
      fixture: "C v D",
      league: "Botola Pro",
      stats: {},
      hasGoalsSource: false,
    });
    expect(row.noGoalsSource).toBe(true);
    expect(row.coverageShare).toBe(0);
  });

  it("the goals-source test counts only granular goals evidence, never a baseline", () => {
    expect(hasGranularGoalsSource({ goals: { home: { avg_scored: 1 } } })).toBe(true);
    expect(hasGranularGoalsSource({ recentGoals: { home: [] } })).toBe(false); // empty list
    expect(hasGranularGoalsSource({ xg: { home: { xgf: 1.1 } } })).toBe(true);
    expect(hasGranularGoalsSource({ form: { home: { last5: "WWDLW" } } })).toBe(false);
    expect(hasGranularGoalsSource(undefined)).toBe(false);
  });

  it("aggregates the slate: per-field absence describes the FEED, and thin fixtures come first", () => {
    const rich = buildNullMapRow({
      key: "rich",
      fixture: "A v B",
      league: "Eliteserien",
      stats: { xg: { home: { xgf: 1.2 } }, goals: { home: { avg_scored: 1.5 } } },
      hasGoalsSource: true,
    });
    const poor = buildNullMapRow({
      key: "poor",
      fixture: "C v D",
      league: "Botola Pro",
      stats: {},
      hasGoalsSource: false,
    });
    const rep = summariseNullMapRows([rich, poor], { mode: "shadow" });
    expect(rep?.fixturesAudited).toBe(2);
    expect(rep?.missingByField.lineup).toBe(2); // neither fixture has a lineup
    expect(rep?.noGoalsSourceCount).toBe(1);
    expect(rep?.noGoalsSource).toEqual(["poor"]);
    expect(rep?.fixtures[0]?.key).toBe("poor");
    expect(summariseNullMapRows([rich], { mode: "off" })).toBeUndefined();
  });
});

describe("[G3] tail guard: the self-support verdict", () => {
  it("decodes the engine's line encoding exactly (÷10 half-lines, ÷100 quarters)", () => {
    expect(goalLineOf("over05")).toBe(0.5);
    expect(goalLineOf("over25")).toBe(2.5);
    expect(goalLineOf("under35")).toBe(3.5);
    expect(goalLineOf("over45")).toBe(4.5);
    expect(goalLineOf("over325")).toBe(3.25);
    expect(goalLineOf("over375")).toBe(3.75);
    // Non-goal tokens must never be read as a line.
    expect(goalLineOf("btts_yes")).toBeNull();
    expect(goalLineOf("sh_over05")).toBeNull();
    expect(goalLineOf("team_home_over05")).toBeNull();
    expect(goalLineOf("")).toBeNull();
    expect(goalLineOf(undefined)).toBeNull();
  });

  it("stays silent on a NON-tail line, even with no xG and a thin sample", () => {
    const v = tailGuardVerdict(
      {
        marketType: "over25",
        modelProb: 0.55,
        lambdaBasis: "league-baseline",
        hasRealXg: false,
        scoringN: { home: 1, away: 1 },
      },
      { mode: "on" }
    );
    expect(v.isTail).toBe(false);
    expect(v.reasons).toEqual([]);
    expect(v.displayOnly).toBe(false);
    expect(v.detail).toBeNull();
  });

  it("fires on a CIRCULAR λ at any probability — EV priced off its own source odds", () => {
    const v = tailGuardVerdict(
      {
        marketType: "over35",
        modelProb: 0.72,
        lambdaBasis: "market-implied-1x2",
        hasRealXg: false,
        scoringN: { home: 6, away: 6 },
      },
      { mode: "on" }
    );
    expect(v.reasons.join(" ")).toMatch(/circular/i);
    expect(v.displayOnly).toBe(true);
  });

  it("fires on a low-probability tail with no xG and a sub-A sample", () => {
    const v = tailGuardVerdict(
      {
        marketType: "over45",
        modelProb: 0.55, // < the 0.60 self-support bar
        lambdaBasis: "league-baseline",
        hasRealXg: false,
        scoringN: { home: 2, away: 2 }, // < 3 = not a rate
      },
      { mode: "on" }
    );
    expect(v.reasons.length).toBe(1);
    expect(v.reasons[0]).toMatch(/no real xG/);
    expect(v.displayOnly).toBe(true);
  });

  it("stays silent when ANY of the three conditions is absent (xG, depth, probability)", () => {
    const base = {
      marketType: "over35",
      modelProb: 0.55,
      lambdaBasis: "league-baseline",
      hasRealXg: false,
      scoringN: { home: 2, away: 2 },
    };
    // Real xG priced the λ => evidence-backed even at a thin sample.
    expect(tailGuardVerdict({ ...base, hasRealXg: true }, { mode: "on" }).reasons).toEqual([]);
    // Adequate sample depth => the rate is a rate.
    expect(
      tailGuardVerdict({ ...base, scoringN: { home: 5, away: 5 } }, { mode: "on" }).reasons
    ).toEqual([]);
    // A high-probability tail is self-supporting.
    expect(tailGuardVerdict({ ...base, modelProb: 0.71 }, { mode: "on" }).reasons).toEqual([]);
    // Unknown provenance is NOT a defect — never fabricate a reason.
    expect(
      tailGuardVerdict({ ...base, lambdaBasis: undefined, scoringN: null }, { mode: "on" }).reasons
    ).toEqual([]);
  });

  it("shadow RECORDS but does not act; off does not even look", () => {
    const input = {
      marketType: "over35",
      modelProb: 0.55,
      lambdaBasis: "league-baseline",
      hasRealXg: false,
      scoringN: { home: 2, away: 2 },
    };
    const shadow = tailGuardVerdict(input, { mode: "shadow" });
    expect(shadow.reasons.length).toBe(1);
    expect(shadow.displayOnly).toBe(false); // recorded, never enforced
    expect(shadow.detail).toMatch(/shadow/);
    const off = tailGuardVerdict(input, { mode: "off" });
    expect(off.reasons).toEqual([]);
    expect(off.detail).toBeNull();
  });
});

describe("[G1/G2/G3] separation — none of the three can re-seat the slate", () => {
  it("no report module imports the tally, its slots or the seat selector", () => {
    for (const f of ["divergenceReport.ts", "nullMap.ts", "priceIntegrity.ts"]) {
      const src = codeOf("..", "src", "marketsV3", f);
      expect(src).not.toMatch(/TALLY_SLOTS|marketTally|selectLumpedSlate|tallyForCandidate/);
    }
  });

  it("the tally module does not import any of the three (the other direction)", () => {
    const src = codeOf("..", "src", "marketsV3", "marketTally.ts");
    expect(src).not.toMatch(/divergenceReport|nullMap\.js|priceIntegrity/);
  });

  it("the engine attaches all three panels, and they ALL vanish under the off flags", async () => {
    const engine = await import("../src/marketsV3/oracleBetMarketEngine.js");
    const fixture = {
      eventId: "ev-1",
      home: "Bodo Glimt",
      away: "Rosenborg",
      league: "Eliteserien",
      kickoffUtc: "2026-09-27T18:00:00Z",
      odds: {
        "1x2": { home: 1.7, draw: 3.9, away: 4.4 },
        dc: { "1x": 1.25, "12": 1.6, x2: 2.4 },
        ou25: { over: 1.55, under: 2.4 },
        btts: { yes: 1.72, no: 2.05 },
        allMarkets: [
          {
            desc: "Over/Under",
            specifier: "total=2.5",
            outcomes: [
              { desc: "Over", odds: 1.55 },
              { desc: "Under", odds: 2.4 },
            ],
          },
        ],
      },
      stats: {
        goals: {
          home: { avg_scored: 2.1, avg_conceded: 0.9 },
          away: { avg_scored: 1.5, avg_conceded: 1.3 },
        },
        xg: { home: { xgf: 2.0, xga: 1.0 }, away: { xgf: 1.4, xga: 1.4 } },
      },
    };
    const nowUtc = new Date("2026-09-27T09:00:00Z");

    const onSlate = engine.runOracleBetMarketEngine([fixture as never], {
      date: "2026-09-27",
      nowUtc,
    });
    expect(onSlate.priceIntegrityCensus?.mode).toBe("shadow");
    expect(onSlate.divergenceReport?.mode).toBe("shadow");
    expect(onSlate.nullMapCensus?.mode).toBe("shadow");
    expect(onSlate.nullMapCensus?.fixturesAudited).toBe(1);
    expect(typeof onSlate.tailGuardedRows).toBe("number");

    vi.stubEnv(PRICE_INTEGRITY_ENV, "off");
    vi.stubEnv(DIVERGENCE_ENV, "off");
    vi.stubEnv(NULL_MAP_ENV, "off");
    const offSlate = engine.runOracleBetMarketEngine([fixture as never], {
      date: "2026-09-27",
      nowUtc,
    });
    expect(offSlate.priceIntegrityCensus).toBeUndefined();
    expect(offSlate.divergenceReport).toBeUndefined();
    expect(offSlate.nullMapCensus).toBeUndefined();
    // The delivered rows are IDENTICAL — "off" is a report switch, never a
    // behaviour switch. Nothing about the board may move with it.
    expect(offSlate.selectedTop39.map((r) => r.market)).toEqual(
      onSlate.selectedTop39.map((r) => r.market)
    );
    expect(offSlate.tailGuardedRows).toBe(0);
  });
});
