/** [2026-09-26] DETERMINISTIC-ENGINE INVARIANT SUITE — property-style, in-repo.
 *
 *  Why this file exists: three defects reached the shipped artifact that NO
 *  example-based test caught, because each one produced a plausible-looking
 *  number rather than an error:
 *    1. `shinDevig3` ran an inverted bisection bracket on a pre-normalised prior,
 *       parked z at its cap and rescaled the result — a 1X2 distribution
 *       belonging to no de-vig family (1.20/6.00/12.00 → 90.35/7.60/2.05,
 *       raw Σπ = 0.799), silently mis-pricing every side candidate's EV.
 *    2. `home_or_under25` omitted its inclusion–exclusion term, so at
 *       λ=1.6/1.0 it priced a 0.8180 event at 1.0164 — clipped by cap99 to
 *       0.99, where the clamp *looked* legitimate (+17.2pp of phantom edge).
 *    3. `marketProbFromLambda` returned a hard-coded `0.5` for any unrecognised
 *       market type — a fabricated probability in an engine whose doctrine is
 *       "never fabricate".
 *
 *  Every assertion below is an INVARIANT (a property that must hold for all
 *  inputs), not a snapshot, so the class of failure is closed rather than the
 *  instance. `fast-check` is deliberately NOT used: it is not a dependency of
 *  this workspace, and the engine's contract is deterministic, so the sweep
 *  uses a seeded LCG — reproducer in hand, no new dependency, offline-safe.
 *  Reference for the approach: property-based testing guidance for financial
 *  systems, which recommends exactly this (generate valid domain objects, then
 *  assert invariants such as conservation and bounds — the edge cases "are
 *  where the money is lost"). */

import { describe, expect, it } from "vitest";
import { MARKET_TYPE_SET } from "../src/marketsV3/marketTypes.js";
import {
  buildMatrix,
  CATALOGUE_COMPLEMENT,
  devig1x2,
  devig3,
  gate5FamilyOf,
  isPhysicalFamilyType,
  MARKET_LABELS,
  type MarketType,
  marketProbFromLambda,
  ORACLE_SHIN_DEVIG,
  resultProbs,
  SHIN_Z_MAX,
  shinDevig3,
  sumWhere,
} from "../src/marketsV3/oracleBetMarketEngine.js";

// ── Deterministic sweep inputs (seeded LCG — no Math.random) ────────────────

function lcg(seed: number): () => number {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 0x100000000;
  };
}

/** Reference λ profiles: tiny (defensive) → large (goal-rich), incl. extremes. */
const LAMBDAS: Array<[number, number, number]> = [
  [0.2, 0.2, -0.13],
  [0.35, 0.8, -0.13],
  [0.6, 0.6, 0],
  [1.0, 1.6, -0.13],
  [1.6, 1.0, -0.13],
  [1.4, 1.4, 0.1],
  [2.2, 0.9, -0.13],
  [2.1, 2.1, -0.13],
  [2.8, 2.4, -0.13],
  [3.5, 3.5, 0],
];

/** Plus a seeded random sweep for the shapes nobody hand-picks. */
const RANDOM_TUPLES: Array<[number, number, number]> = (() => {
  const r = lcg(20260926);
  const out: Array<[number, number, number]> = [];
  for (let i = 0; i < 240; i++) {
    out.push([0.2 + r() * 3.3, 0.2 + r() * 3.3, r() < 0.5 ? -0.13 : r() * 0.2]);
  }
  return out;
})();

const ALL_TUPLES = [...LAMBDAS, ...RANDOM_TUPLES];

/** Every market the goals grid prices. Physical families (corners/shots/cards)
 *  are priced by their own engines in the caller, so the grid
 *  MUST report them as unpriceable rather than inventing a goals-based number. */
// [2026-10-09 W8 / D9] `gb_match_*` and `sh_draw` are contract types priced by the
// PYTHON engine only (match Goal Bounds / 2nd-half 1X2 draw). The TS goals grid
// deliberately does not price them, so they must report null rather than a guess.
// [2026-10-13.1] `gb_home_3` / `gb_away_3` (team Goal Bounds "3+" alts) are likewise
// Python-priced alts with no TS grid branch.
// [2026-10-24 SOT / shots separation] `sot_` (shots on target, SportyBet id
// 900393) joins corners/shots/cards: a physical count the goals grid cannot
// price, so it must report null rather than a goals-based guess.
// [2026-10-24 D9 FIX] The corners/shots/sot/cards prefix set is NOT respelled
// here any more. It used to be a third hand-maintained copy of a literal that
// also lived in `gate5FamilyOf` and in the physical-family assertion below, so
// adding a prefix to one and not the others failed nothing. It is now
// `isPhysicalFamilyType`, exported by the engine, and every use in this file
// goes through it.
const OFF_GRID = (mt: string): boolean =>
  isPhysicalFamilyType(mt) ||
  /^(gb_match_|gb_(home|away)_3$|sh_draw$|sfpt_|team_(home|away)_over(25|35)$)/.test(mt);
const MARKET_KEYS = Object.keys(MARKET_LABELS) as MarketType[];

// ── 1. Market vocabulary is exhaustively classified ─────────────────────────

describe("invariant: market vocabulary is exhaustively classified", () => {
  it("MARKET_LABELS enumerates the full MarketType union (Record = type-enforced)", () => {
    expect(MARKET_KEYS.length).toBeGreaterThan(140);
    expect(new Set(MARKET_KEYS).size).toBe(MARKET_KEYS.length); // no dupes
  });

  it("every member is EITHER priced by the goals grid OR an off-grid physical family", () => {
    // Together the two arms partition the union, so a newly-added market that
    // nobody wired up fails here instead of shipping a placeholder number.
    const unpriceable: string[] = [];
    for (const mt of MARKET_KEYS) {
      const p = marketProbFromLambda(1.6, 1.0, mt);
      if (p == null) unpriceable.push(mt);
    }
    const unexpected = unpriceable.filter((mt) => !OFF_GRID(mt));
    expect(unexpected, `unpriceable but not an off-grid family: ${unexpected.join(", ")}`).toEqual(
      []
    );
    // And the off-grid families must ALL be unpriceable (no goals-grid guesses).
    const offGridPriced = MARKET_KEYS.filter((mt) => OFF_GRID(mt)).filter(
      (mt) => marketProbFromLambda(1.6, 1.0, mt) != null
    );
    expect(
      offGridPriced,
      `physical markets priced off the goals grid: ${offGridPriced.join(", ")}`
    ).toEqual([]);
  });

  it("[FIX PROBE] an unknown market type is null — never a fabricated 0.5", () => {
    // The exact shipped regression: this returned 0.5, so a typo'd or unmapped
    // catalogue row entered EV/ranking/delivery as a coin-flip.
    expect(marketProbFromLambda(1.6, 1.0, "totally_unknown_type" as MarketType)).toBeNull();
    expect(marketProbFromLambda(1.6, 1.0, "hash_placeholder" as MarketType)).toBeNull();
  });

  it("a malformed Goal Bounds type is null — never a fabricated 0.01", () => {
    expect(marketProbFromLambda(1.6, 1.0, "gb_home_x_9" as MarketType)).toBeNull();
  });

  it("every priced market returns a finite probability inside [0, 0.99]", () => {
    for (const [lH, lA, rho] of ALL_TUPLES) {
      for (const mt of MARKET_KEYS) {
        const p = marketProbFromLambda(lH, lA, mt, rho);
        if (p == null) continue;
        expect(Number.isFinite(p), `${mt} @ λ=${lH}/${lA} → ${p}`).toBe(true);
        expect(p, `${mt} @ λ=${lH}/${lA}`).toBeGreaterThanOrEqual(0);
        expect(p, `${mt} @ λ=${lH}/${lA}`).toBeLessThanOrEqual(0.99);
      }
    }
  });
});

// ── 2. De-vig: normalised distribution or null. Never a rescaled guess. ─────

/** Real-shaped 1X2 books with the CORRECT Shin solution (solved independently,
 *  raw-inverse prior, z interior). Pinned so the defect cannot return silently.
 *  [2026-10-05] Re-solved WITH Shin's 1/booksum term (see
 *  test/fixtures/shin_reference.json, 50-digit Decimal bisection). */
const BOOKS: Array<{ odds: [number, number, number]; z: number; pct: [number, number, number] }> = [
  { odds: [1.2, 6.0, 12.0], z: 0.04469, pct: [79.61, 14.21, 6.18] },
  { odds: [2.1, 3.3, 3.4], z: 0.03675, pct: [44.96, 27.96, 27.08] },
  { odds: [1.6, 4.0, 6.0], z: 0.02101, pct: [60.83, 23.71, 15.47] },
  { odds: [1.9, 3.4, 4.2], z: 0.02938, pct: [50.43, 27.54, 22.02] },
];

describe("invariant: de-vig yields a normalised distribution or null", () => {
  it("[FIX PROBE] Shin solves an INTERIOR z and Σπ = 1 exactly", () => {
    for (const b of BOOKS) {
      const s = shinDevig3(...b.odds);
      expect(s, `null for book ${b.odds.join("/")}`).not.toBeNull();
      const p = s as [number, number, number];
      const sum = p[0] + p[1] + p[2];
      // The shipped bug left the sum at 0.68-0.80 and hid it behind a rescale.
      expect(sum, `Σπ for ${b.odds.join("/")}`).toBeCloseTo(1, 9);
      for (let i = 0; i < 3; i++) {
        expect(p[i], `${b.odds.join("/")} leg ${i}`).toBeGreaterThan(0);
        expect(p[i] * 100).toBeCloseTo(b.pct[i] as number, 1);
      }
    }
  });

  it("[FIX PROBE] the shipped-bug distributions are never produced", () => {
    const s = shinDevig3(1.2, 6.0, 12.0) as [number, number, number];
    expect(s[0]).not.toBeCloseTo(0.9035, 4); // inverted-bracket + rescale result
    const b = shinDevig3(1.6, 4.0, 6.0) as [number, number, number];
    expect(b[0]).not.toBeCloseTo(0.7257, 4);
  });

  it("random book sweep: Σπ = 1 or null — never a rescaled approximation", () => {
    const r = lcg(777);
    let solved = 0;
    let total = 0;
    for (let i = 0; i < 300; i++) {
      // Build a REAL book: pick outcome probabilities, then apply an overround
      // so Σ(1/o) = 1 + margin > 1 (the precondition Shin needs). The first
      // version of this generator produced degenerate books and was itself
      // caught by the "solver went inert" guard below — which is the point.
      const w = [0.15 + r() * 0.65, 0.15 + r() * 0.65, 0.15 + r() * 0.65];
      const wSum = w[0] + w[1] + w[2];
      const p = w.map((v) => v / wSum) as [number, number, number];
      const margin = 0.01 + r() * 0.11; // 1%-12% overround
      const odds = [
        1 / (p[0] * (1 + margin)),
        1 / (p[1] * (1 + margin)),
        1 / (p[2] * (1 + margin)),
      ] as [number, number, number];
      total += 1;
      const s = shinDevig3(...odds);
      if (s == null) continue;
      solved += 1;
      const sum = s[0] + s[1] + s[2];
      expect(Number.isFinite(sum), `Σπ non-finite for ${odds.join("/")}`).toBe(true);
      expect(sum, `Σπ for ${odds.join("/")}`).toBeCloseTo(1, 9);
      for (const pr of s) expect(pr, `negative prob for ${odds.join("/")}`).toBeGreaterThan(0);
    }
    // Guards the ORIGINAL defect's signature: a solver that has gone inert.
    expect(solved / total, "Shin went inert again (no interior root found)").toBeGreaterThan(0.95);
  });

  it("probability ordering follows the odds ordering", () => {
    for (const b of BOOKS) {
      const s = shinDevig3(...b.odds) as [number, number, number];
      const idx = [0, 1, 2].sort((x, y) => (b.odds[x] as number) - (b.odds[y] as number));
      expect(s[idx[0] as number]).toBeGreaterThan(s[idx[1] as number]);
      expect(s[idx[1] as number]).toBeGreaterThan(s[idx[2] as number]);
    }
  });

  it("degenerate books are null, not a fabricated distribution", () => {
    expect(shinDevig3(10, 10, 10)).toBeNull(); // under-round: no vig to remove
    expect(shinDevig3(1.5, 1.0, 3.0)).toBeNull(); // odds <= 1
    expect(SHIN_Z_MAX).toBeGreaterThan(0);
  });

  it("devig1x2 follows the configured method, always normalised", () => {
    for (const b of BOOKS) {
      const p = devig1x2(...b.odds) as [number, number, number];
      const expected = ORACLE_SHIN_DEVIG ? shinDevig3(...b.odds) : devig3(...b.odds);
      expect(p).toEqual(expected);
      expect(p[0] + p[1] + p[2]).toBeCloseTo(1, 9);
    }
    const naive = devig1x2(2.0, 3.5, 4.0) as [number, number, number];
    expect(naive[0] + naive[1] + naive[2]).toBeCloseTo(1, 9);
  });
});

// ── 3. Complement identities: declared two-way pairs must sum to 1 ──────────

/** True two-way complements must sum to 1 (subject to the documented 0.99 cap).
 *  Corners/shots are absent on purpose — the goals grid must not price them. */
const COMPLEMENT_PAIRS: Array<[MarketType, MarketType]> = [
  ["over05", "under05"],
  ["over10", "under10"],
  ["over15", "under15"],
  ["over175", "under175"],
  ["over20", "under20"],
  ["over225", "under225"],
  ["over25", "under25"],
  ["over275", "under275"],
  ["over30", "under30"],
  ["over325", "under325"],
  ["over35", "under35"],
  ["over40", "under40"],
  ["over45", "under45"],
  ["btts_yes", "btts_no"],
  ["bh_under15_yes", "bh_under15_no"],
  ["fh_over05", "fh_under05"],
  ["fh_over15", "fh_under15"],
  ["fh_over25", "fh_under25"],
  ["sh_over05", "sh_under05"],
  ["sh_over15", "sh_under15"],
  ["sh_over25", "sh_under25"],
  ["team_home_over05", "team_home_under05"],
  ["team_home_over15", "team_home_under15"],
  ["team_away_over05", "team_away_under05"],
  ["team_away_over15", "team_away_under15"],
];

describe("invariant: complement pairs sum to 1", () => {
  it("every declared complement pair sums to 1 across the sweep", () => {
    for (const [lH, lA, rho] of ALL_TUPLES) {
      for (const [a, b] of COMPLEMENT_PAIRS) {
        const pa = marketProbFromLambda(lH, lA, a, rho);
        const pb = marketProbFromLambda(lH, lA, b, rho);
        if (pa == null || pb == null) continue;
        // cap99 legitimately clips a near-certain leg; the clip is not a defect.
        if (pa >= 0.99 || pb >= 0.99) continue;
        expect(pa + pb, `${a} + ${b} @ λ=${lH}/${lA} ρ=${rho}`).toBeCloseTo(1, 6);
      }
    }
  });

  it("every pair declared in CATALOGUE_COMPLEMENT also sums to 1", () => {
    // [2026-09-26 FIXED] This allowlist existed for exactly 3 wrong pairs, all on
    // the away-minus side, all pointing at `ah_home_plus2` because the true
    // partners did not exist in the MarketType union:
    //   ah_away_minus25 → ah_home_plus2   0.9607 – 0.9916
    //   ah_away_minus3  → ah_home_plus2   0.8842 – 0.9822
    //   ah_away_minus35 → ah_home_plus2   0.8656 – 0.9822
    // Root cause was a vocabulary ASYMMETRY (home-plus stopped at +2.0 while
    // every other ladder reached ±3.5), so three real book lines collided onto
    // one market type AND the away-minus tails de-vigged against a price for a
    // different event. Fixed by adding `ah_home_plus25/3/35` to the union with
    // pricing arms, labels and the corrected ahType table + complement entries.
    // The allowlist is now EMPTY and the invariant is strict: any new mismatch
    // fails the suite with no exemptions available.
    const KNOWN_WRONG_COMPLEMENTS = new Set<string>([]);
    expect(KNOWN_WRONG_COMPLEMENTS.size).toBe(0);

    // [2026-10-24 D9-adjacent FIX — the skip that hid the dead pairs] The loop
    // below used `if (pa == null || pb == null) continue;`, so a declared
    // complement was verified ONLY when the goals grid could price both legs. A
    // pair with a leg outside the contract, a pair pointing at the wrong partner,
    // and a pair the grid refuses all fell through in SILENCE — which is exactly
    // how the twenty off-grid shots-on-target pairings survived review, and how
    // their `sot_*` replacements were heading for the same free pass (the goals
    // grid prices neither SOT leg). Three strict checks replace that quiet.
    const declared = Object.entries(CATALOGUE_COMPLEMENT) as Array<[MarketType, MarketType]>;

    // (1) MEMBERSHIP. Both legs must name a real contract member. Absent ⇒ FAIL.
    const notInContract = declared.filter(
      ([a, b]) => !MARKET_TYPE_SET.has(a) || !MARKET_TYPE_SET.has(b)
    );
    expect(
      notInContract,
      `complement leg absent from the contract: ${notInContract
        .map(([a, b]) => `${a}->${b}`)
        .join(", ")}`
    ).toEqual([]);

    // (2) MUTUALITY. The table is its own inverse; a one-way pairing means the
    // de-vig path resolves one leg and not the other (the ah_away_minus25 →
    // ah_home_plus2 collision at the head of this test's history).
    const notMutual = declared.filter(([a, b]) => CATALOGUE_COMPLEMENT[b] !== a);
    expect(
      notMutual,
      `complement not mutual: ${notMutual.map(([a, b]) => `${a}->${b}`).join(", ")}`
    ).toEqual([]);

    // (3) COMPLETENESS for the SOT ladder the 2026-10-24 split created: every
    // `sot_*` type is paired. This is the "do the sot_* pairs actually pass?"
    // answer — they pass membership, mutuality and completeness above, and the
    // grid arm below records that their sum check is the physical engine's job.
    const sotTypes = MARKET_KEYS.filter((m) => m.startsWith("sot_"));
    expect(sotTypes.length, "the SOT ladder changed size — re-pin deliberately").toBe(22);
    expect(sotTypes.filter((m) => CATALOGUE_COMPLEMENT[m] == null)).toEqual([]);

    const mismatches: string[] = [];
    const gridUnchecked: Array<[string, string]> = [];
    let gridChecked = 0;
    for (const [lH, lA, rho] of LAMBDAS) {
      for (const [a, b] of declared) {
        const pa = marketProbFromLambda(lH, lA, a, rho);
        const pb = marketProbFromLambda(lH, lA, b, rho);
        // A complement is the statement that both legs describe ONE event, so a
        // half-priced pair is a failure, never a skip.
        expect(
          pa == null,
          `${a}->${b} priced asymmetrically @ λ=${lH}/${lA}: ${String(pa)} vs ${String(pb)}`
        ).toBe(pb == null);
        if (pa == null || pb == null) {
          gridUnchecked.push([a, b]);
          continue;
        }
        if (pa >= 0.99 || pb >= 0.99) continue;
        gridChecked++;
        if (Math.abs(pa + pb - 1) > 1e-6) {
          const key = `${a}+${b}`;
          const rec = `${key} @ λ=${lH}/${lA} → ${(pa + pb).toFixed(4)}`;
          if (!KNOWN_WRONG_COMPLEMENTS.has(key) && !mismatches.includes(rec)) mismatches.push(rec);
        }
      }
    }
    expect(mismatches, `new complement mismatches: ${mismatches.join(", ")}`).toEqual([]);

    // The pairs the grid could not price are now NAMED, not swallowed: they must
    // all be physical-count pairs (priced by the corners/SOT/cards engines, never
    // by this grid). A goals-grid pair appearing here would be a pricing hole.
    const unpricedPairs = [...new Set(gridUnchecked.map(([a, b]) => `${a}->${b}`))];
    const unpricedNonPhysical = unpricedPairs.filter(
      (p) => !p.split("->").every((leg) => isPhysicalFamilyType(leg))
    );
    expect(
      unpricedNonPhysical,
      `complement pairs the goals grid cannot price and no physical engine owns: ${unpricedNonPhysical.join(", ")}`
    ).toEqual([]);
    // Both counters must be non-trivial, so a future edit that makes the arm
    // vacuous (every pair skipped, or none checked) fails here.
    expect(gridChecked, "no complement pair was actually grid-verified").toBeGreaterThan(0);
    // MEASURED, not guessed: 32 distinct pairs are outside the goals grid — the
    // 10 corner pairs and the 22 SOT pairs. They are verified by the physical
    // engines (`nbTailOver` on the corners/SOT means), not by this grid, and the
    // assertion above is what keeps that list from being a hiding place.
    expect(unpricedPairs.length, "the off-grid complement set moved — re-pin").toBe(32);
  });
});

// ── 4. Union identities for the *_or_* combos (the B2 defect class) ─────────

/** The four `X or Y` combos are unions, so they MUST satisfy inclusion–exclusion
 *  against the grid, recomputed here INDEPENDENTLY of the function's internals.
 *  The shipped bug omitted the intersection for the two `*_under25` legs, so an
 *  0.8180 event priced at 1.0164 and was clipped to 0.99 — and, because the
 *  Gate-5 family test keyed on dc_/dnb_/ah_ prefixes and the stale-quote
 *  detector on over/under/team_/fh_/sh_, the row escaped every guard. */
const UNION_COMBOS: Array<{
  mt: MarketType;
  side: (h: number, a: number) => boolean;
  dir: (h: number, a: number) => boolean;
}> = [
  { mt: "home_or_over25", side: (h, a) => h > a, dir: (h, a) => h + a >= 3 },
  { mt: "away_or_over25", side: (h, a) => a > h, dir: (h, a) => h + a >= 3 },
  { mt: "home_or_under25", side: (h, a) => h > a, dir: (h, a) => h + a <= 2.5 },
  { mt: "away_or_under25", side: (h, a) => a > h, dir: (h, a) => h + a <= 2.5 },
];

describe("invariant: *_or_* combos obey inclusion–exclusion", () => {
  it("engine union == independently recomputed union (P(A)+P(B)−P(A∩B))", () => {
    for (const [lH, lA, rho] of ALL_TUPLES) {
      const mat = buildMatrix(lH, lA, rho);
      for (const { mt, side, dir } of UNION_COMBOS) {
        const pA = sumWhere(mat, side);
        const pB = sumWhere(mat, dir);
        const pBoth = sumWhere(mat, (h, a) => side(h, a) && dir(h, a));
        const expected = Math.min(0.99, pA + pB - pBoth);
        const actual = marketProbFromLambda(lH, lA, mt, rho);
        expect(actual, `${mt} @ λ=${lH}/${lA} ρ=${rho}`).toBeCloseTo(expected, 9);
      }
    }
  });

  it("[FIX PROBE] the union legs are no longer inflated to the 0.99 clamp", () => {
    const mat = buildMatrix(1.6, 1.0, -0.13);
    const pH = resultProbs(mat).pHome;
    const pU = 1 - sumWhere(mat, (h, a) => h + a > 2.5);
    const both = sumWhere(mat, (h, a) => h > a && h + a <= 2.5);
    const trueUnion = pH + pU - both;
    const engine = marketProbFromLambda(1.6, 1.0, "home_or_under25") as number;
    expect(trueUnion).toBeCloseTo(0.818, 2);
    expect(engine).toBeCloseTo(trueUnion, 6);
    expect(engine).toBeLessThan(0.99); // was clipped at the cap
    expect(pH + pU).toBeGreaterThan(1); // the double-count that caused it
  });

  it("a union is never smaller than either leg", () => {
    for (const [lH, lA, rho] of ALL_TUPLES) {
      const mat = buildMatrix(lH, lA, rho);
      const rp = resultProbs(mat);
      for (const { mt, side } of UNION_COMBOS) {
        const legSide = sumWhere(mat, side);
        const legDir = mt.includes("over")
          ? sumWhere(mat, (h, a) => h + a >= 3)
          : 1 - sumWhere(mat, (h, a) => h + a > 2.5);
        const u = marketProbFromLambda(lH, lA, mt, rho) as number;
        expect(u, `${mt} @ λ=${lH}/${lA}`).toBeGreaterThanOrEqual(
          Math.min(0.99, Math.max(legSide, legDir)) - 1e-9
        );
        expect(u, `${mt} @ λ=${lH}/${lA}`).toBeLessThanOrEqual(
          Math.min(0.99, legSide + legDir) + 1e-9
        );
        expect(rp.pHome + rp.pAway + rp.pDraw).toBeCloseTo(1, 9);
      }
    }
  });
});

// ── 5. Monotonicity + structural identities of the score grid ───────────────

describe("invariant: monotonicity and grid structure", () => {
  it("P(Over L) is non-decreasing in either λ; P(Under L) non-increasing", () => {
    const lines: Array<[MarketType, MarketType]> = [
      ["over15", "under15"],
      ["over25", "under25"],
      ["over35", "under35"],
    ];
    for (const [over, under] of lines) {
      let prevOver = -1;
      let prevUnder = 2;
      for (let step = 0; step <= 30; step++) {
        const lh = 0.3 + step * 0.1;
        const po = marketProbFromLambda(lh, 1.0, over) as number;
        const pu = marketProbFromLambda(lh, 1.0, under) as number;
        expect(po, `${over} fell as λH rose to ${lh.toFixed(1)}`).toBeGreaterThanOrEqual(
          prevOver - 1e-12
        );
        expect(pu, `${under} rose as λH rose to ${lh.toFixed(1)}`).toBeLessThanOrEqual(
          prevUnder + 1e-12
        );
        prevOver = po;
        prevUnder = pu;
      }
    }
    // BTTS-Yes is monotone in the total, not in one side's λ alone.
    let prev = -1;
    for (let mu = 1.0; mu <= 4.2; mu += 0.2) {
      const p = marketProbFromLambda(mu / 2, mu / 2, "btts_yes") as number;
      expect(p, `btts_yes fell as μ rose to ${mu.toFixed(1)}`).toBeGreaterThanOrEqual(prev - 1e-12);
      prev = p;
    }
  });

  it("Double Chance legs partition the space exactly twice", () => {
    for (const [lH, lA, rho] of ALL_TUPLES) {
      const mat = buildMatrix(lH, lA, rho);
      const rp = resultProbs(mat);
      const p1x = marketProbFromLambda(lH, lA, "dc_1x", rho) as number;
      const px2 = marketProbFromLambda(lH, lA, "dc_x2", rho) as number;
      const p12 = marketProbFromLambda(lH, lA, "dc_12", rho) as number;
      if (p1x >= 0.99 || px2 >= 0.99 || p12 >= 0.99) continue; // cap99 clip
      expect(p1x + px2 + p12, `DC trio @ λ=${lH}/${lA}`).toBeCloseTo(2, 6);
      expect(p1x, "dc_1x < pHome").toBeGreaterThanOrEqual(rp.pHome - 1e-9);
      expect(p1x, "dc_1x < pDraw").toBeGreaterThanOrEqual(rp.pDraw - 1e-9);
      expect(px2, "dc_x2 < pAway").toBeGreaterThanOrEqual(rp.pAway - 1e-9);
    }
  });

  it("Draw No Bet legs are a conditional partition (sum to 1)", () => {
    for (const [lH, lA, rho] of ALL_TUPLES) {
      const ph = marketProbFromLambda(lH, lA, "dnb_home", rho) as number;
      const pa = marketProbFromLambda(lH, lA, "dnb_away", rho) as number;
      if (ph >= 0.99 || pa >= 0.99) continue;
      expect(ph + pa, `DNB @ λ=${lH}/${lA}`).toBeCloseTo(1, 6);
    }
  });

  it("Match Result is the favourite's probability, never a fabricated 1/3", () => {
    for (const [lH, lA, rho] of ALL_TUPLES) {
      const rp = resultProbs(buildMatrix(lH, lA, rho));
      const mr = marketProbFromLambda(lH, lA, "match_result", rho) as number;
      expect(mr).toBeCloseTo(Math.max(rp.pHome, rp.pDraw, rp.pAway), 9);
      expect(mr).toBeGreaterThanOrEqual(1 / 3 - 1e-9);
    }
  });
});

// ── 6. Determinism: identical inputs ⇒ identical outputs ───────────────────

describe("invariant: determinism", () => {
  it("repeated calls produce byte-identical results", () => {
    for (const [lH, lA, rho] of LAMBDAS) {
      for (const mt of MARKET_KEYS) {
        expect(marketProbFromLambda(lH, lA, mt, rho)).toBe(marketProbFromLambda(lH, lA, mt, rho));
      }
    }
    expect(shinDevig3(1.6, 4.0, 6.0)).toEqual(shinDevig3(1.6, 4.0, 6.0));
    expect(devig1x2(1.6, 4.0, 6.0)).toEqual(devig1x2(1.6, 4.0, 6.0));
  });

  it("the de-vig method flag is a frozen process-level boolean", () => {
    expect(typeof ORACLE_SHIN_DEVIG).toBe("boolean");
  });

  it("the score grid renormalises to 1 for every swept profile", () => {
    for (const [lH, lA, rho] of ALL_TUPLES) {
      const rp = resultProbs(buildMatrix(lH, lA, rho));
      expect(rp.pHome + rp.pDraw + rp.pAway, `grid @ λ=${lH}/${lA}`).toBeCloseTo(1, 9);
    }
  });
});

// ── 7. [B3] Gate-5 family classification is total and total-only ───────────

/** The exact set that receives NO Gate-5 consistency check, by design. Every
 *  one of these was ALSO unchecked before the B3 fix, so this test both proves
 *  the fix added no new veto and forces a conscious decision when someone adds
 *  a market type. */
const EXPECTED_UNCHECKED = [
  "bh_under15_no",
  "bh_under15_yes",
  // [2026-10-03 B6] away_either_half / home_either_half LEFT this set: they are
  // win-required side bets and now classify "side" (favourite-consistency
  // check in the gate body — the feed has no Yes/No pair for the grid check).
  "away_to_qualify",
  // NOTE: btts_yes/btts_no and dnb/dc/ou15/ou25/ou35/AH types get their vig-free
  // reference from HARDCODED qFair branches above the generic
  // CATALOGUE_COMPLEMENT path, so gate5FamilyOf deliberately returns "other"
  // for them (their book-internal check runs regardless). They are unchecked
  // by the *family classifier* but NOT unchecked by the gate.
  "btts_no",
  "btts_yes",
  "gb_away_0_1",
  "gb_away_1_3",
  "gb_away_2_4",
  "gb_away_3_5",
  "gb_home_0_1",
  "gb_home_1_3",
  "gb_home_2_4",
  "gb_home_3_5",
  // [2026-10-09 W8 / D9] match-level Goal Bounds: Python-priced, no Gate-5 grid check.
  "gb_match_2_5",
  "gb_match_3_5",
  // [2026-10-13.1] Goal Bounds alt prices (match 1-5+, team 2-3+/3+): Python-priced
  // alts like gb_match_2_5/3_5 above — same "other" treatment, no Gate-5 grid check.
  "gb_match_1_5",
  "gb_home_2_3",
  "gb_home_3",
  "gb_away_2_3",
  "gb_away_3",
  "home_to_qualify",
  "htft_away_away",
  "htft_draw_away",
  "htft_draw_draw",
  "htft_draw_home",
  "htft_home_home",
  "match_result",
  // [2026-10-01 flip-on] match_result_draw gets the same treatment as
  // match_result: "other" from the family classifier (no Gate-5 grid check —
  // a goals-grid supremacy test is meaningless for the draw leg), but its
  // book-internal check runs regardless via the hardcoded devigged-draw
  // qFair branch + the consensus gate, both extended to the draw leg.
  "match_result_draw",
  // [2026-11-23 PR 5] sfpt_* family tokens come from the Python engine and are never
  // priced here: "other", no Gate-5 grid check.
  "sfpt_clean_sheet_win_to_nil",
  "sfpt_excluded_goals",
  "sfpt_fh_sh_result_btts",
  "sfpt_goal_bounds",
  "sfpt_halves_specials",
  "sfpt_team_goals",
  "sfpt_1up",
  "sfpt_1x2",
  "sfpt_asian_handicap",
  "sfpt_btts",
  "sfpt_corner_handicap",
  "sfpt_corners_total",
  "sfpt_dnb_no_bet",
  "sfpt_double_chance",
  "sfpt_fh_sh_goals",
  "sfpt_fh_sh_team_goals",
  "sfpt_first_goal",
  "sfpt_goals_o_u",
  "sfpt_multigoals",
  "sfpt_result_goals_combos",
  "sfpt_team_corners",
  "sfpt_win_either_half",
].sort();

describe("invariant: [B3] Gate-5 family classification", () => {
  it("the 7 COMBO markets are classified totals — the hole B2 escaped through", () => {
    // Before the fix these matched NEITHER the side chain NOR the totals chain,
    // so `home_or_under25` received no consistency check at all.
    for (const mt of [
      "home_or_over25",
      "away_or_over25",
      "home_or_under25",
      "away_or_under25",
      "dc1x_and_over25",
      "dc12_and_over25",
      "dcx2_and_over25",
    ]) {
      expect(gate5FamilyOf(mt), `${mt} must be totals`).toBe("totals");
    }
  });

  it("corners/shots/sot/cards are PHYSICAL — never subjected to a goals-grid check", () => {
    // [2026-10-24 D9 FIX] The filter and the classifier now derive from ONE
    // exported predicate, so this loop can no longer agree with a stale copy.
    const physical = MARKET_KEYS.filter((m) => isPhysicalFamilyType(m));
    for (const mt of physical) {
      expect(gate5FamilyOf(mt), `${mt} must be physical`).toBe("physical");
    }
    // [2026-10-24 D9 FIX] This guard used to be `toBeGreaterThan(10)` against a
    // set of ~101 types: gut the filter and it still passed. Pin the per-prefix
    // population instead, so dropping a prefix from `isPhysicalFamilyType` (the
    // exact D9 failure mode) takes this test red, and adding a ladder to the
    // contract forces a deliberate update here rather than a silent drift.
    const countOf = (prefix: string) => physical.filter((m) => m.startsWith(`${prefix}_`)).length;
    // [2026-10-24 upper rungs] `shots` moved 24 -> 28 and `total` 81 -> 85 when
    // id 900394's 31.5 and 32.5 rungs were added to the contract. The change is
    // deliberate and measured: the pinned 2026-10-23 scrape quotes fourteen
    // lines on that id, 19.5-32.5, and the vocabulary had stopped at 30.5.
    expect({
      corners: countOf("corners"),
      shots: countOf("shots"),
      sot: countOf("sot"),
      cards: countOf("cards"),
      total: physical.length,
    }).toEqual({ corners: 25, shots: 28, sot: 22, cards: 10, total: 85 });
    // And nothing outside the four prefixes may be dragged in by the predicate.
    expect(physical.filter((m) => !/^(corners|shots|sot|cards)_/.test(m))).toEqual([]);
    // The strict direction: the classifier may not widen the family either. A
    // type the predicate rejects must not come back classified "physical".
    for (const mt of MARKET_KEYS.filter((m) => !isPhysicalFamilyType(m))) {
      expect(gate5FamilyOf(mt), `${mt} must not be physical`).not.toBe("physical");
    }
  });

  it("1X2-derivable markets are SIDE", () => {
    for (const mt of [
      "dc_1x",
      "dc_12",
      "dc_x2",
      "dnb_home",
      "dnb_away",
      "home_either_half",
      "away_either_half",
    ]) {
      expect(gate5FamilyOf(mt), `${mt} must be side`).toBe("side");
    }
    for (const mt of MARKET_KEYS.filter((m) => m.startsWith("ah_"))) {
      expect(gate5FamilyOf(mt), `${mt} must be side`).toBe("side");
    }
  });

  it("the UNCHECKED set is exactly the documented allowlist (no silent gaps)", () => {
    const unchecked = MARKET_KEYS.filter((mt) => gate5FamilyOf(mt) === "other").sort();
    expect(unchecked).toEqual(EXPECTED_UNCHECKED);
  });

  it("pre-fix totals classification is preserved byte-for-byte", () => {
    // The original chain was startsWith(over|under|team_|fh_|sh_) — nothing that
    // used to be treated as a totals market may stop receiving the stale-quote
    // detector, or this change would silently LOOSEN a guard.
    for (const mt of MARKET_KEYS.filter((m) => /^(over|under|team_|fh_|sh_)/.test(m))) {
      expect(gate5FamilyOf(mt), `${mt} regressed away from totals`).toBe("totals");
    }
  });

  it("every market type gets a family (classification is total)", () => {
    for (const mt of MARKET_KEYS) {
      const fam = gate5FamilyOf(mt);
      expect(["side", "totals", "physical", "other"]).toContain(fam);
    }
  });
});

// ── 8. [AH ladder] the home-plus ladder now reaches ±3.5 like every other ──

describe("invariant: AH home-plus ladder symmetry", () => {
  const LADDER: MarketType[] = [
    "ah_home_plus2",
    "ah_home_plus25",
    "ah_home_plus3",
    "ah_home_plus35",
  ];

  it("all four ladder members are priced (no union member left unpriceable)", () => {
    for (const mt of LADDER) {
      expect(marketProbFromLambda(1.6, 1.0, mt), `${mt} unpriceable`).not.toBeNull();
    }
  });

  it("a bigger handicap is never easier to cover", () => {
    // Genuine PLUS ladder, easiest → hardest: +3.5 ≥ +3 ≥ +2.25 ≥ +2.0.
    // (Plus lines move the win cut-off from h>a−line, so a LARGER plus line
    // is EASIER to cover — the reverse direction of the minus ladder.)
    const plusLadder: MarketType[] = [
      "ah_home_plus35",
      "ah_home_plus3",
      "ah_home_plus25",
      "ah_home_plus2",
    ];
    for (const [lH, lA, rho] of LAMBDAS) {
      let prev = 1.1;
      for (const mt of plusLadder) {
        const p = marketProbFromLambda(lH, lA, mt, rho) as number;
        expect(p, `${mt} @ λ=${lH}/${lA} broke monotonicity`).toBeLessThanOrEqual(prev + 1e-9);
        prev = p;
      }
    }
    // The joint 7-deep home ladder is monotone from minus (hardest) → plus
    // (easiest), pinned by order rather than by name.
    const fullLadder: MarketType[] = [
      "ah_home_minus35",
      "ah_home_minus3",
      "ah_home_minus25",
      "ah_home_minus2",
      "ah_home_minus15",
      "ah_home_minus1",
      "ah_home_minus075",
      "ah_home_minus05",
      "ah_home_minus025",
      "ah_home_plus025",
      "ah_home_plus05",
      "ah_home_plus075",
      "ah_home_plus1",
      "ah_home_plus15",
      "ah_home_plus2",
      "ah_home_plus25",
      "ah_home_plus3",
      "ah_home_plus35",
    ];
    for (const [lH, lA, rho] of LAMBDAS) {
      let prev = -0.1;
      for (const mt of fullLadder) {
        const p = marketProbFromLambda(lH, lA, mt, rho) as number;
        expect(p, `${mt} @ λ=${lH}/${lA} broke the full-ladder order`).toBeGreaterThanOrEqual(
          prev - 1e-9
        );
        prev = p;
      }
    }
  });

  it("the away-minus↔home-plus pairs now sum to 1 (the 3 former collisions)", () => {
    const pairs: Array<[MarketType, MarketType]> = [
      ["ah_away_minus25", "ah_home_plus25"],
      ["ah_away_minus3", "ah_home_plus3"],
      ["ah_away_minus35", "ah_home_plus35"],
    ];
    for (const [lH, lA, rho] of LAMBDAS) {
      for (const [a, b] of pairs) {
        const pa = marketProbFromLambda(lH, lA, a, rho) as number;
        const pb = marketProbFromLambda(lH, lA, b, rho) as number;
        expect(CATALOGUE_COMPLEMENT[a], `${a} points at the wrong partner`).toBe(b);
        expect(pa + pb, `${a}+${b} @ λ=${lH}/${lA}`).toBeCloseTo(1, 6);
      }
    }
  });

  it("the complement table is involutive across the AH ladder", () => {
    // The AH block is a COMPLETE involution: every forward row has its reverse
    // (home-minus ↔ away-plus, home-plus ↔ away-minus, both directions). The
    // [2026-09-27] fix added the 8 missing away-plus reverses the suite itself
    // discovered — without them those legs failed CLOSED (no devig pair).
    for (const mt of MARKET_KEYS.filter((m) => m.startsWith("ah_"))) {
      const partner = CATALOGUE_COMPLEMENT[mt];
      if (partner == null) continue;
      expect(CATALOGUE_COMPLEMENT[partner], `${mt} → ${partner} is missing its reverse`).toBe(mt);
      // Same LINE, opposite side. The valid pairings are (home-minus ↔
      // away-plus) and (home-plus ↔ away-minus): strip the SIDE prefix and
      // one suffix must read "minus*", the other "plus*".
      const stripSide = (m: string): string => m.replace(/^ah_(home|away)_/, "");
      const a = stripSide(mt);
      const b = stripSide(partner);
      // Same numeric line: minus05 ↔ plus05 share the "05" suffix.
      expect(a.replace(/^(minus|plus)/, ""), `${mt} ↔ ${partner}: line mismatch`).toBe(
        b.replace(/^(minus|plus)/, "")
      );
      expect(
        (a.startsWith("minus") && b.startsWith("plus")) ||
          (a.startsWith("plus") && b.startsWith("minus")),
        `${mt} ↔ ${partner}: same-side pairing`
      ).toBe(true);
    }
  });
});
