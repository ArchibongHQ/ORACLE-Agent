/** [2026-10-02 F1 + F3] The pivot/de-vig PARTNER is the whole edge reference.
 *
 *  A de-vigged fair is only as good as the leg it is de-vigged against. Pair a
 *  leg with the wrong partner and the engine does not error — it invents a
 *  margin, prices its "edge" against it, and ships the arithmetic. Two such
 *  defects were live:
 *
 *  F1 (CRITICAL) `ahPivotRungs` paired each Asian-handicap leg with the other
 *      side of the "who receives the gift" pair (`ah_home_plus05` against
 *      `ah_away_plus05`) on the catalogue path, and with the SAME side of the
 *      OPPOSITE line (`ladder[-line][side]`) on the ladder path. Neither is a
 *      complement: 1X and X2 both settle on a draw. Eldense's
 *      `ah_home_plus05` @1.38 was priced against a 38.3% margin when the book
 *      charges 6.9% — and `ahLadder` never even reached the engine, so the
 *      ladder branch was unreachable in production.
 *
 *  F3 `marginOfMarket` halved the DC trio's OVERROUND instead of its BOOKSUM
 *      (56.8% reported where 6.8% is real) and measured `sh_dc_*` against the
 *      FULL-TIME trio. So the 12% / 10% margin bar was discarding the whole
 *      low-variance complex on numbers that are not margins.
 *
 *  Every price below is read from the committed golden capture
 *  `docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.reparsed.json.gz`
 *  (the re-derived D1 sidecar the acceptance oracle replays), fixture
 *  "Club Deportivo Eldense v Real Oviedo", eventId `sr:match:72477460`. Nothing
 *  here is invented; the hand calculations are written out next to each
 *  assertion so a reader can check them with a pencil.
 */

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { gunzipSync } from "node:zlib";
import { describe, expect, it } from "vitest";
// Cross-package on purpose: the F1 half of the dead-ladder fix is a MAPPING in
// the runtime adapter, and the only honest way to prove the mapping carries
// numbers (not the raw JSON strings the sidecar stores) is to run it.
// `@oracle/engine` is aliased by this package's vitest config, so the runtime
// module resolves to source without a build step.
import { toOracleEngineFixture } from "../../runtime/src/oracleBetMarketSlate.js";
import { parseSidecarEvent, type SportyBetEvent } from "../../runtime/src/selectFixtures.js";
import {
  type AhRung,
  ahPivotRungs,
  CATALOGUE_COMPLEMENT,
  dcTrioFair,
  dcTrioMargin,
  devig2,
  marginOfMarket,
  type OracleEngineFixture,
  readDcTrio,
  scanCataloguePrices,
} from "../src/marketsV3/oracleBetMarketEngine.js";
import {
  MARGIN_UNKNOWN_FAILS_CLOSED,
  passesS1,
  type SelectionRow,
  VALUE_MAX_MARKET_MARGIN,
} from "../src/marketsV3/selectionV3.js";

const GOLDEN_SIDECAR = join(
  dirname(fileURLToPath(import.meta.url)),
  "../../../docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.reparsed.json.gz"
);

/* ══ Golden fixture loader ════════════════════════════════════════════════════ */

function rawEldenseEvent(): Record<string, unknown> {
  const parsed = JSON.parse(gunzipSync(readFileSync(GOLDEN_SIDECAR)).toString("utf8")) as {
    events: Array<Record<string, unknown>>;
  };
  const ev = parsed.events.find((e) => String(e.home) === "Club Deportivo Eldense");
  if (ev == null) throw new Error("Eldense v Oviedo is not in the golden sidecar");
  return ev;
}

function canonicalEldense(): SportyBetEvent {
  const parsed = parseSidecarEvent(rawEldenseEvent());
  if (parsed == null) throw new Error("parseSidecarEvent rejected the Eldense record");
  return parsed.event;
}

/** The engine's own normalisation of the golden fixture — the exact shape
 *  `runOracleBetMarketSlate` hands the engine in production. */
function eldenseFixture(): OracleEngineFixture {
  return toOracleEngineFixture(canonicalEldense());
}

/** The same fixture with one odds source removed, so a test can prove WHICH
 *  source a price came from. Never invents a price. */
function eldenseWithout(drop: "allMarkets" | "ahLadder"): OracleEngineFixture {
  const fx = eldenseFixture();
  const odds = { ...(fx.odds ?? {}) };
  if (drop === "allMarkets") delete odds.allMarkets;
  else delete odds.ahLadder;
  return { ...fx, odds };
}

const byType = (rungs: AhRung[], mt: string): AhRung => {
  const r = rungs.find((x) => x.marketType === mt);
  if (r == null) throw new Error(`no rung priced for ${mt}`);
  return r;
};

/** Σ(1/oᵢ) − 1, the overround of a two-way market, from two real prices. */
const overround = (a: number, b: number): number => 1 / a + 1 / b - 1;

/* ══ The real prices, pinned ═════════════════════════════════════════════════ */

/* From `odds.ahLadder` and the matching `hcp=…` catalogue entries of the
 * capture (the ladder key is the HOME handicap):
 *
 *   "0.5" → Home (+0.5) 1.38   Away (−0.5) 2.90     ← the hcp=0.5 market
 *   "1"   → Home (+1.0) 1.13   Away (−1.0) 5.50     ← the hcp=1 market
 *   "0"   → Home ( 0  ) 1.71   Away ( 0  ) 2.05     ← the hcp=0 market (= DNB)
 *   "-0.5"→ Home (−0.5) 2.40   Away (+0.5) 1.52     ← the hcp=-0.5 market
 */
const AH_HOME_PLUS05 = 1.38;
const AH_AWAY_MINUS05 = 2.9;
const AH_AWAY_PLUS05 = 1.52;
const AH_HOME_MINUS05 = 2.4;
const AH_HOME_PLUS1 = 1.13;
const AH_AWAY_MINUS1 = 5.5;
const AH_AWAY_PLUS1 = 1.21;
const AH_HOME_MINUS1 = 4.2;
const DNB_HOME = 1.71;
const DNB_AWAY = 2.05;
/** Double Chance, full time: 1x 1.36 / 12 1.37 / x2 1.49. */
const DC_1X = 1.36;
const DC_12 = 1.37;
const DC_X2 = 1.49;
/** Second-half Double Chance (catalogue market id 85): 1x 1.30 / 12 1.56 / x2 1.37. */
const SH_DC_1X = 1.3;
const SH_DC_12 = 1.56;
const SH_DC_X2 = 1.37;

/* Hand calculations. The engine's `devig2` is the SUBTRACTIVE de-vig —
 * `fair_i = 1/o_i − (Σinv − 1)/2`, the vig spread evenly across the legs:
 *
 *   AH Home +0.5 @1.38 vs Away −0.5 @2.90
 *     inv  = 0.7246377 + 0.3448276 = 1.0694653
 *     half = (1.0694653 − 1)/2    = 0.0347326
 *     fair = 0.7246377 − 0.0347326 = 0.6899050
 *     margin = 1.0694653 − 1      = 0.0694653      (6.9%)
 *
 *   AH Home +0.5 @1.38 vs Away +0.5 @1.52   ← the OLD, WRONG partner
 *     inv  = 0.7246377 + 0.6578947 = 1.3825324
 *     half = 0.1912662
 *     fair = 0.7246377 − 0.1912662 = 0.5333715
 *     margin = 1.3825324 − 1      = 0.3825324      (38.3%)
 */
const FAIR_AH_HOME_PLUS05 = 0.689905;
const MARGIN_AH_HOME_PLUS05 = 0.0694653;
const FAIR_AH_HOME_PLUS05_WRONG_PARTNER = 0.5333715;
const MARGIN_AH_HOME_PLUS05_WRONG_PARTNER = 0.3825324;

/* The independent cross-check. "AH Home +0.5" settles on exactly the DC 1X
 * claim (home wins or draws), so a DIFFERENT market states the same proposition
 * and the two must agree once both are de-vigged:
 *
 *   DC inv = 0.7352941 + 0.7299270 + 0.6711409 = 2.1363621
 *   fair(DC 1X) = 2·(1/1.36) / 2.1363621 = 1.4705882 / 2.1363621 = 0.6883610
 *
 * …which the AH pair's own de-vig (0.6899050) matches to 0.0015.
 */
const FAIR_DC_1X = 0.688361;

/** The three Eldense DC legs, as [1X, 12, X2] with their real prices. */
const REAL_Eldense_RUNG_PAIRS: Array<[string, number, number]> = [
  ["ah_home_plus05", AH_HOME_PLUS05, AH_AWAY_MINUS05],
  ["ah_away_plus05", AH_AWAY_PLUS05, AH_HOME_MINUS05],
  ["ah_home_plus1", AH_HOME_PLUS1, AH_AWAY_MINUS1],
  ["ah_away_plus1", AH_AWAY_PLUS1, AH_HOME_MINUS1],
  ["dnb_home", DNB_HOME, DNB_AWAY],
  ["dnb_away", DNB_AWAY, DNB_HOME],
];

const pairTuple = (rungs: AhRung[]): Array<[string, number, number]> =>
  rungs.map((r) => [r.marketType as string, r.odds, r.partnerOdds]);

describe("F1 — the AH pivot de-vigs each leg against the OTHER SIDE OF THE SAME LINE", () => {
  it("CATALOGUE_COMPLEMENT is the one partner table, and it is complete", () => {
    // The pivot reads CATALOGUE_COMPLEMENT — the same table the main pricer uses.
    // If it ever grew a private twin, the pairing assertions below would still
    // pass while the two tables drifted, so pin the table itself.
    expect(CATALOGUE_COMPLEMENT.ah_home_plus05).toBe("ah_away_minus05");
    expect(CATALOGUE_COMPLEMENT.ah_away_plus05).toBe("ah_home_minus05");
    expect(CATALOGUE_COMPLEMENT.ah_home_plus1).toBe("ah_away_minus1");
    expect(CATALOGUE_COMPLEMENT.ah_away_plus1).toBe("ah_home_minus1");
    // [F1] The line-0 rung is DNB, whose pair was missing from the table
    // entirely — which is why the pivot had to reach sideways for a partner.
    expect(CATALOGUE_COMPLEMENT.dnb_home).toBe("dnb_away");
    expect(CATALOGUE_COMPLEMENT.dnb_away).toBe("dnb_home");
    // Involution: a partner's partner is the original leg, for every pair.
    for (const [a, b] of Object.entries(CATALOGUE_COMPLEMENT)) {
      expect(CATALOGUE_COMPLEMENT[b], `${a} → ${b} has no reverse`).toBe(a);
    }
  });

  it("pairs every Eldense rung with its same-line complement (catalogue path)", () => {
    // `allMarkets` present, `ahLadder` REMOVED — so every price below can only
    // have come from the catalogue scan plus CATALOGUE_COMPLEMENT.
    expect(pairTuple(ahPivotRungs(eldenseWithout("ahLadder")))).toEqual(REAL_Eldense_RUNG_PAIRS);
  });

  it("never pairs a rung with the OVERLAPPING leg of the same handicap line", () => {
    // The specific F1 defect: `ah_home_plus05` (the claim 1X) against
    // `ah_away_plus05` (the claim X2). Both settle on a draw, so they are not
    // complementary — the engine used them anyway and called the gap a margin.
    const rungs = ahPivotRungs(eldenseFixture());
    const home = byType(rungs, "ah_home_plus05");
    expect(home.partnerOdds).not.toBe(AH_AWAY_PLUS05);
    expect(home.partnerOdds).not.toBe(AH_HOME_MINUS05);
    expect(home.partnerOdds).toBe(AH_AWAY_MINUS05);
    // …and symmetrically, the away +0.5 leg must not be paired with the home
    // +0.5 leg either.
    expect(byType(rungs, "ah_away_plus05").partnerOdds).not.toBe(AH_HOME_PLUS05);
    expect(byType(rungs, "ah_away_plus05").partnerOdds).toBe(AH_HOME_MINUS05);
  });

  it("de-vigs ah_home_plus05 @1.38 to a fair of 0.6899 on a 6.9% margin", () => {
    const home = byType(ahPivotRungs(eldenseFixture()), "ah_home_plus05");
    expect(home.odds).toBe(AH_HOME_PLUS05);
    expect(home.partnerOdds).toBe(AH_AWAY_MINUS05);

    const margin = overround(home.odds, home.partnerOdds);
    expect(margin).toBeCloseTo(MARGIN_AH_HOME_PLUS05, 6);
    // Under the 10% Banker bar — the whole reason the pairing matters.
    expect(margin).toBeLessThan(0.1);

    const fair = devig2(home.odds, home.partnerOdds)?.[0];
    expect(fair).toBeCloseTo(FAIR_AH_HOME_PLUS05, 5);
    expect(fair!).toBeCloseTo(0.6899, 3);
  });

  it("REGRESSION: the margin is not the 38% phantom the old partner invented", () => {
    const home = byType(ahPivotRungs(eldenseFixture()), "ah_home_plus05");
    const margin = overround(home.odds, home.partnerOdds);
    // The wrong partner's number, for the record.
    expect(overround(AH_HOME_PLUS05, AH_AWAY_PLUS05)).toBeCloseTo(
      MARGIN_AH_HOME_PLUS05_WRONG_PARTNER,
      5
    );
    // 38.3% is a real number this engine used to report. It must be gone.
    expect(Math.abs(margin - 0.383)).toBeGreaterThan(0.2);
    // …and the fair it produced (0.5334) must not survive either.
    expect(
      Math.abs(devig2(home.odds, home.partnerOdds)![0] - FAIR_AH_HOME_PLUS05_WRONG_PARTNER)
    ).toBeGreaterThan(0.1);
    // Every rung on the fixture is inside the banker bar too — the defect was
    // systematic, not one fixture's book.
    for (const r of ahPivotRungs(eldenseFixture())) {
      expect(overround(r.odds, r.partnerOdds), `${r.marketType} margin`).toBeLessThan(0.1);
    }
  });

  it("cross-checks the fair against DC 1X — a DIFFERENT market, same claim", () => {
    // The strongest assertion in this file: "AH Home +0.5" IS the claim
    // P[home wins or draws], which the book also quotes as Double Chance 1X.
    // Two markets, two price sets, one proposition — after de-vigging they must
    // land on the same number. No arithmetic is shared between them.
    const home = byType(ahPivotRungs(eldenseFixture()), "ah_home_plus05");
    const ahFair = devig2(home.odds, home.partnerOdds)![0];
    const dcFair = dcTrioFair(readDcTrio([DC_1X, DC_12, DC_X2]), 0)!;
    expect(dcFair).toBeCloseTo(FAIR_DC_1X, 6);
    expect(Math.abs(ahFair - dcFair)).toBeLessThan(0.005);

    // The old pairing is not merely different, it is 15pp away — which is how we
    // know the agreement above is evidence and not a tautology.
    expect(
      Math.abs(FAIR_AH_HOME_PLUS05_WRONG_PARTNER - dcFair),
      "the wrong partner must FAIL the DC 1X cross-check"
    ).toBeGreaterThan(0.1);
  });
});

describe("F1 — the ladder path pairs ladder[key][otherSide]", () => {
  it("prices the same legs correctly from ahLadder ALONE (catalogue removed)", () => {
    // `allMarkets` REMOVED, `ahLadder` kept. scanCataloguePrices then returns
    // nothing, so if the ladder branch were dead every rung would be skipped
    // and this array would be empty — the assertion below is therefore also a
    // liveness proof for the branch.
    const rungs = ahPivotRungs(eldenseWithout("allMarkets"));
    expect(rungs.length).toBeGreaterThan(0);
    expect(pairTuple(rungs)).toEqual(REAL_Eldense_RUNG_PAIRS);
  });

  it("uses the OTHER SIDE OF THE SAME ROW, never the same side of the −line row", () => {
    // The old ladder read was `ladder[String(-line)][side]`:
    //   home +0.5 @1.38  ←  ladder["-0.5"]["home"] = 2.40  (Home −0.5 — a
    //                                                  different claim)
    // The correct read is `ladder[key][otherSide]`:
    //   home +0.5 @1.38  ←  ladder["0.5"]["away"]  = 2.90  (Away −0.5, the pair)
    const ladder = eldenseFixture().odds?.ahLadder ?? {};
    expect(ladder["0.5"]).toEqual({ home: AH_HOME_PLUS05, away: AH_AWAY_MINUS05 });
    expect(ladder["-0.5"]).toEqual({ home: AH_HOME_MINUS05, away: AH_AWAY_PLUS05 });

    const home = byType(ahPivotRungs(eldenseWithout("allMarkets")), "ah_home_plus05");
    expect(home.odds).toBe(ladder["0.5"]!.home);
    expect(home.partnerOdds).toBe(ladder["0.5"]!.away);
    // The two candidates are genuinely different prices (2.90 vs 2.40), so this
    // assertion could not pass under the old implementation.
    expect(home.partnerOdds).not.toBe(ladder["-0.5"]!.home);
    expect(home.partnerOdds).toBe(AH_AWAY_MINUS05);
  });

  it("agrees with the catalogue path — two sources, one answer", () => {
    expect(pairTuple(ahPivotRungs(eldenseFixture()))).toEqual(
      pairTuple(ahPivotRungs(eldenseWithout("ahLadder")))
    );
  });
});

describe("F1 — ahLadder actually reaches the engine", () => {
  it("survives the runtime adapter as NUMBERS, with the scraper's key convention", () => {
    // Regression for the dead-code bug: `oracleBetMarketSlate.ts` carried a
    // comment saying `ahLadder` was "threaded onto OracleEngineOdds" while the
    // `odds:` literal never contained the key, so the whole ladder branch of
    // `ahPivotRungs` was unreachable in production.
    const ladder = eldenseFixture().odds?.ahLadder;
    expect(ladder, "ahLadder never reached OracleEngineOdds").toBeDefined();
    // The sidecar stores prices as JSON strings; `num()` must have coerced them
    // or the engine's numeric reads would silently miss the ladder.
    expect(typeof ladder!["0.5"]!.home).toBe("number");
    expect(typeof ladder!["0.5"]!.away).toBe("number");
    // Key convention: the key is the HOME handicap from `specifier: "hcp=…"`,
    // so home RECEIVING 0.5 is "0.5" and away receiving 0.5 is "-0.5".
    expect(Object.keys(ladder!).sort()).toEqual(["-0.5", "-1", "-1.5", "0", "0.5", "1", "1.5"]);
    expect(ladder!["0.5"]).toEqual({ home: AH_HOME_PLUS05, away: AH_AWAY_MINUS05 });
    expect(ladder!["-0.5"]).toEqual({ home: AH_HOME_MINUS05, away: AH_AWAY_PLUS05 });
    expect(ladder!["0"]).toEqual({ home: DNB_HOME, away: DNB_AWAY });
    expect(ladder!["1"]).toEqual({ home: AH_HOME_PLUS1, away: AH_AWAY_MINUS1 });
  });

  it("is priced off, not merely present", () => {
    // Dropping the catalogue leaves the ladder as the only price source; the
    // rung survives with the ladder's own numbers. If the adapter had threaded
    // the block but left the prices as strings, the ladder read would miss and
    // the rung would vanish.
    const onlyLadder = ahPivotRungs(eldenseWithout("allMarkets"));
    const both = ahPivotRungs(eldenseFixture());
    expect(onlyLadder).toHaveLength(both.length);
    expect(byType(onlyLadder, "ah_home_plus05").odds).toBe(1.38);
    expect(byType(onlyLadder, "ah_home_plus05").partnerOdds).toBe(2.9);
  });
});

describe("F3 — the margin bar bites on a REAL margin for DC / DNB / 2H-DC", () => {
  it("reads the DC trio's own booksum: Σinv/2 − 1, not (Σinv − 1)/2", () => {
    const fx = eldenseFixture();
    // Hand calculation: Σinv = 0.7352941 + 0.7299270 + 0.6711409 = 2.1363620.
    // The fair booksum of a DC trio is 2 (it covers the outcome space twice),
    // so the margin is 2.1363620/2 − 1 = 0.0681810.
    expect(marginOfMarket(fx, "dc_1x")).toBeCloseTo(0.068181, 6);
    expect(marginOfMarket(fx, "dc_12")).toBeCloseTo(0.068181, 6);
    expect(marginOfMarket(fx, "dc_x2")).toBeCloseTo(0.068181, 6);
    // The defect: halving the OVERROUND gave 0.568181, which the 12% Value bar
    // read as an unplayable market — all 202 golden DC candidates were being
    // discarded on that number.
    expect(marginOfMarket(fx, "dc_1x")).not.toBeCloseTo(0.568181, 3);
    // …and the bar now clears it, because the real margin is 6.8%.
    expect(marginOfMarket(fx, "dc_1x")!).toBeLessThan(VALUE_MAX_MARKET_MARGIN);
  });

  it("reads the DNB pair's overround: 1/1.71 + 1/2.05 − 1", () => {
    const fx = eldenseFixture();
    expect(marginOfMarket(fx, "dnb_home")).toBeCloseTo(overround(DNB_HOME, DNB_AWAY), 6);
    expect(marginOfMarket(fx, "dnb_away")).toBeCloseTo(overround(DNB_HOME, DNB_AWAY), 6);
    expect(marginOfMarket(fx, "dnb_home")).toBeCloseTo(0.0726002, 6);
  });

  it("measures 2H-DC against the SECOND-HALF trio, not the full-time one", () => {
    const fx = eldenseFixture();
    // The 2H trio lives only in the catalogue (market id 85).
    const cat = scanCataloguePrices(fx);
    expect(cat.sh_dc_1x).toBe(SH_DC_1X);
    expect(cat.sh_dc_12).toBe(SH_DC_12);
    expect(cat.sh_dc_x2).toBe(SH_DC_X2);
    // Σinv = 0.7692308 + 0.6410256 + 0.7299270 = 2.1401834 → margin 0.0700917.
    expect(marginOfMarket(fx, "sh_dc_1x")).toBeCloseTo(0.0700917, 6);
    expect(marginOfMarket(fx, "sh_dc_12")).toBeCloseTo(0.0700917, 6);
    expect(marginOfMarket(fx, "sh_dc_x2")).toBeCloseTo(0.0700917, 6);
    // The old code handed sh_dc the FULL-TIME trio's margin (0.0681810). Two
    // different markets, two different booksums — the numbers differ, which is
    // what proves the trio is no longer borrowed.
    expect(marginOfMarket(fx, "sh_dc_1x")).not.toBeCloseTo(0.068181, 4);
  });

  it("reports a margin (never `unknown`) for all three low-variance families", () => {
    const fx = eldenseFixture();
    for (const mt of [
      "dc_1x",
      "dc_12",
      "dc_x2",
      "dnb_home",
      "dnb_away",
      "sh_dc_1x",
      "sh_dc_12",
      "sh_dc_x2",
    ]) {
      const m = marginOfMarket(fx, mt);
      expect(m, `${mt} has no measurable margin`).not.toBeNull();
      expect(Number.isFinite(m!), `${mt} margin is not finite`).toBe(true);
      expect(m!).toBeGreaterThan(0);
      expect(m!, `${mt} margin`).toBeLessThanOrEqual(VALUE_MAX_MARKET_MARGIN);
    }
  });

  it("keeps the fail-open behaviour for markets that genuinely have NO partner", () => {
    const fx = eldenseFixture();
    // A combo union and a goal-bounds band quote one side of a product the book
    // never prices as a pair. There is no honest margin for them, and inventing
    // one is the defect class this whole change is about.
    expect(marginOfMarket(fx, "home_or_over25")).toBeNull();
    expect(marginOfMarket(fx, "gb_home_1_3")).toBeNull();
    // The flag itself was NOT flipped.
    expect(MARGIN_UNKNOWN_FAILS_CLOSED).toBe(false);
  });

  it("S1 REJECTS a row on a real over-12% margin and still flags an unknown one", () => {
    const base = (over: Partial<SelectionRow>): SelectionRow => ({
      fixtureKey: "a|b",
      home: "A",
      away: "B",
      league: "L",
      kickoffUtc: "2026-10-02T00:00:00Z",
      market: "Under 2.5 Goals",
      marketType: "under25",
      odds: 1.5,
      p: 0.8,
      fair: 0.7,
      margin: 0.05,
      corroborationCount: 5,
      contradictingCount: 0,
      dataWeightPositive: true,
      dataSources: 3,
      row: null,
      ...over,
    });
    // Inside the bar: passes.
    expect(passesS1(base({ margin: 0.05 }), "value").ok).toBe(true);
    // Outside the bar on a MEASURABLE margin: refused, and the reason says so.
    const fat = passesS1(base({ margin: 0.3 }), "value");
    expect(fat.ok).toBe(false);
    expect(fat.why).toMatch(/margin 30\.0% above 12%/);
    // Unmeasurable: still flagged, not vetoed (ruling R5 — the gate must not
    // become the filter). F3 did not touch this arm.
    expect(passesS1(base({ margin: Number.NaN }), "value").ok).toBe(true);
  });

  it("the banker track's 10% bar bites on a real margin too", () => {
    const row: SelectionRow = {
      fixtureKey: "a|b",
      home: "A",
      away: "B",
      league: "L",
      kickoffUtc: "2026-10-02T00:00:00Z",
      market: "Under 2.5 Goals",
      marketType: "under25",
      // Inside the Banker odds band (≤ 1.45), above BANKER_MIN_PROB, and with
      // |p − fair| = 8pp (under the 10pp divergence bar), so the ONLY thing these
      // two rows differ on is the margin.
      odds: 1.4,
      p: 0.8,
      fair: 0.72,
      margin: 0.05,
      corroborationCount: 5,
      contradictingCount: 0,
      sampleN: { home: 8, away: 8 },
      dataWeightPositive: true,
      dataSources: 3,
      row: null,
    };
    expect(passesS1(row, "banker").ok).toBe(true);
    const fat = passesS1({ ...row, margin: 0.15 }, "banker");
    expect(fat.ok).toBe(false);
    expect(fat.why).toMatch(/margin 15\.0% above 10%/);
    // An unknown margin is still not a banker veto.
    expect(passesS1({ ...row, margin: Number.NaN }, "banker").ok).toBe(true);
  });
});

describe("F3 — one DC arithmetic, shared by the fair and the margin", () => {
  it("readDcTrio / dcTrioFair / dcTrioMargin agree with the hand calculation", () => {
    const trio = readDcTrio([DC_1X, DC_12, DC_X2]);
    expect(trio.complete).toBe(true);
    expect(trio.sum).toBeCloseTo(2.136362, 6);
    const fairs = [0, 1, 2].map((i) => dcTrioFair(trio, i as 0)!);
    expect(fairs[0]).toBeCloseTo(FAIR_DC_1X, 6);
    // The ×2 factor exists so the trio's fairs sum to 2, not 1.
    expect(fairs[0]! + fairs[1]! + fairs[2]!).toBeCloseTo(2, 6);
    // The margin is the SAME booksum read against a fair booksum of 2.
    expect(dcTrioMargin(trio)).toBeCloseTo(trio.sum / 2 - 1, 12);
    expect(dcTrioMargin(trio)).toBeCloseTo(0.068181, 6);
  });

  it("refuses a margin off a partial trio rather than guessing one", () => {
    // Two of three legs: no honest booksum, so no honest margin.
    expect(dcTrioMargin(readDcTrio([DC_1X, DC_12, null]))).toBeNull();
    expect(dcTrioMargin(readDcTrio([null, null, null]))).toBeNull();
    // The de-vigged reference still degrades honestly (null on an unusable sum).
    expect(dcTrioFair(readDcTrio([null, null, null]), 0)).toBeNull();
  });

  it("coerces numeric-string prices, because the raw sidecar stores them that way", () => {
    const trio = readDcTrio(["1.36", "1.37", "1.49"]);
    expect(trio.complete).toBe(true);
    expect(trio.sum).toBeCloseTo(2.136362, 6);
    expect(dcTrioMargin(trio)).toBeCloseTo(0.068181, 6);
  });
});
