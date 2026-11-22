/**
 * [2026-09-17 E10 — v3 G-10] Validation-harness tests. The V-1 parity case is
 * the load-bearing one: the independent re-derivation must EXACTLY match the
 * engine's deriveDataConsumption counters on a stats blob that exercises
 * every indicator (10 GOALS · 3 FH · 5 CORNERS · 4 SUPPRESSION + HT-INEL).
 * The mutation cases then prove each V-2 rule catches its corruption.
 */

import { deriveDataConsumption } from "@oracle/engine";
import { describe, expect, it } from "vitest";
import {
  deterministicSample,
  extractPriceCatalogue,
  type HarnessInput,
  type HarnessRow,
  parseHarnessMode,
  pythonTallySample,
  rederiveConfluence,
  runValidationHarness,
} from "../src/validationHarness.js";

// A stats blob exercising every indicator. HOME is counts-shaped (A-10: 10>5),
// AWAY is rate-shaped, away's scoring_1h_rate is "—" (HT-INEL marker).
const richStats: Record<string, unknown> = {
  stats: {
    xg: { home: { xgf: 2.1 }, away: { xgf: 0.9 } },
    goals: { home: { avg_scored: 2.0 }, away: { avg_scored: 1.4 } },
    scoringConceding: {
      home: {
        scored_avg: 10,
        conceded_avg: 4,
        matches: 5,
        btts_rate: 3, // ÷5 ⇒ 0.6
        failed_to_score_rate: 0.5, // ÷5 ⇒ 0.1
        clean_sheet_rate: 5, // ÷5 ⇒ 1.0
        scoring_1h_rate: 3.1, // ÷5 ⇒ 0.62
      },
      away: {
        scored_avg: 1.6,
        conceded_avg: 1.1,
        matches: 5,
        btts_rate: 0.5,
        failed_to_score_rate: 0.2,
        clean_sheet_rate: 0.3,
        scoring_1h_rate: "—", // present-but-invalid ⇒ H-INEL
      },
    },
    possessionValue: {
      home: { shots_on_target_avg: 4.0, shots_off_target_avg: 4.0, shots_blocked_avg: 2.0 },
      away: { shots_on_target_avg: 4.0, shots_off_target_avg: 3.0, shots_blocked_avg: 1.0 },
    },
    recentGoals: { home: { scored_avg: 3.0 }, away: { scored_avg: 1.0 } },
    overunder: {
      home: { over_2_5: 0.7, over_3_5: 0.2 },
      away: { over_2_5: 0.55, over_3_5: 0.1 },
    },
    recentCorners: { home: 7, away: 6 },
    recentCornersAgainst: { home: 4, away: 5 },
    h2h: {
      total: 5,
      matches: [
        { home_goals: 2, away_goals: 2, home_corners: 9 },
        { home_goals: 1, away_goals: 3, home_corners: 7 },
        { home_goals: 3, away_goals: 1, home_corners: 11 },
        { home_goals: 0, away_goals: 1, home_corners: 5 },
        { home_goals: 1, away_goals: 1, home_corners: 8 },
      ],
    },
    recentMatchDetails: {
      home: [
        { gf: 3, htGf: 1 },
        { gf: 2, htGf: 1 },
        { gf: 4, htGf: 2 },
      ],
      away: [{ gf: 1, htGf: 1 }],
    },
  },
};

function harnessInput(overrides?: Partial<HarnessInput>): HarnessInput {
  return {
    date: "2026-09-17",
    cutoffUtc: "2026-09-17T08:00:00.000Z",
    samples: [],
    rows: [],
    fixtureReports: [{ status: "ANALYZED" }],
    fixturesScraped: 1,
    checklist: null,
    v3Blocking: false,
    ...overrides,
  };
}

function harnessRow(overrides?: Partial<HarnessRow>): HarnessRow {
  const base = {
    key: "Alpha|Beta",
    market: "over_2_5",
    odds: 1.85,
    modelProb: 0.55,
    nHome: 5,
    nAway: 5,
    goalsCount: 4,
    fhCount: 0,
    cornersCount: 0,
    suppCount: 0,
    eventId: "72477404",
    kickoffUtc: "2026-09-17T15:00:00.000Z",
    inIndex: true,
    catalogue: ["1.85", "2.1"],
    ...overrides,
  };
  // [2026-09-17 E10b] rowId is the quarantine unit — derive it from key+market
  // unless a case overrides it explicitly.
  return {
    ...base,
    rowId: overrides?.rowId ?? `${base.key}::${base.market}`,
  } as HarnessRow;
}

describe("validationHarness — E10 v3 G-10", () => {
  it("V-1 parity: the independent re-derivation EXACTLY matches the engine counters", () => {
    const fx = {
      eventId: "1",
      home: "Alpha",
      away: "Beta",
      rawScraped: richStats,
    } as unknown as Parameters<typeof deriveDataConsumption>[0];
    const engine = deriveDataConsumption(fx);
    const mine = rederiveConfluence(richStats);
    expect(mine).not.toBeNull();
    expect(mine?.goals).toBe(engine.goalConfluence?.count ?? 0);
    expect(mine?.fh).toBe(engine.fhConfluence?.count ?? 0);
    expect(mine?.corners).toBe(engine.cornerConfluence?.count ?? 0);
    expect(mine?.suppression).toBe(engine.suppressionConfluence?.count ?? 0);
    expect(mine?.htIneligible).toBe(true);
  });

  it("V-1: a mutated engine count trips V1-MISMATCH and FAILs the harness", () => {
    const res = runValidationHarness(
      harnessInput({
        samples: [
          {
            key: "Alpha|Beta",
            engine: { goals: 9, fh: 3, corners: 4, suppression: 1 }, // corners mutated
            rawStats: richStats,
          },
        ],
      })
    );
    // BOARD-scope: a two-path tally divergence makes every row suspect.
    expect(res.verdict).toBe("FAIL");
    expect(res.boardBlocked).toBe(true);
    expect(res.quarantine).toEqual([]);
    expect(res.checks.some((c) => c.code === "V1-MISMATCH" && !c.ok)).toBe(true);
    expect(res.v1.mismatches[0]).toContain("Alpha|Beta");
  });

  it("V-1: a clean board PASSes; absent raw stats SKIPS without failing", () => {
    const res = runValidationHarness(
      harnessInput({
        samples: [
          {
            key: "Alpha|Beta",
            engine: { goals: 9, fh: 2, corners: 5, suppression: 1 },
            rawStats: richStats,
          },
          {
            key: "Gamma|Delta",
            engine: { goals: 0, fh: 0, corners: 0, suppression: 0 },
            rawStats: null,
          },
        ],
      })
    );
    expect(res.v1).toEqual({ sampled: 2, matched: 1, skipped: 1, mismatches: [] });
    expect(res.checks.find((c) => c.code === "V1-TALLY")?.ok).toBe(true);
    expect(res.verdict).toBe("PASS");
  });

  // [2026-10-04 G — harness Python-aware] A Python row carries NO family
  // confluence counters; its counting path is the per-row C'/X' tally. V-1
  // re-derives C'/X' from the row's own block votes and compares the claim.
  const pyBlocks = (votes: number[]) =>
    ["ou", "h2h", "standings", "form", "xg", "venue", "recent", "news", "doctrine"].map(
      (block, i) => ({ block, vote: votes[i] ?? 0, observed: null })
    );
  const pyRow = (c: number, x: number, votes: number[]): Record<string, unknown> => ({
    home: "Alpha",
    away: "Beta",
    cPrime: c,
    xPrime: x,
    corroborationCount: c,
    tally: { claim: { kind: "goals", side: "over", line: 1.5 }, c, x, blocks: pyBlocks(votes) },
  });

  it("V-1 python: an untampered python row (claimed C'/X' = its block votes) PASSes", () => {
    const res = runValidationHarness(
      harnessInput({
        samples: [
          {
            ...pythonTallySample(pyRow(2, 1, [1, 0, 1, -1])),
            // raw stats present: the TS confluence re-derivation must NOT run on a
            // python row (it has no confluence counters ⇒ that was the false FAIL)
            rawStats: richStats,
          },
        ],
      })
    );
    expect(res.v1).toEqual({ sampled: 1, matched: 1, skipped: 0, mismatches: [] });
    expect(res.checks.find((c) => c.code === "V1-TALLY")?.ok).toBe(true);
    expect(res.verdict).toBe("PASS");
  });

  it("V-1 python: a tampered row (blocks say C'=2, claimed 5) FAILs board-scope", () => {
    const res = runValidationHarness(
      harnessInput({ samples: [pythonTallySample(pyRow(5, 0, [1, 1]))] })
    );
    expect(res.verdict).toBe("FAIL");
    expect(res.boardBlocked).toBe(true);
    expect(res.checks.some((c) => c.code === "V1-MISMATCH" && !c.ok)).toBe(true);
    expect(res.v1.mismatches[0]).toBe("Alpha|Beta engine=C'5/X'0 rederived=C'2/X'0");
  });

  it("V-1 python: a tampered X', a disagreeing tally.c, or a double-voting block FAILs", () => {
    const xTampered = { ...pyRow(2, 0, [1, 1, -1]) }; // blocks X'=1, claimed 0
    const cDisagree = { ...pyRow(2, 0, [1, 1]), corroborationCount: 3 };
    const dup = pyRow(3, 0, [1, 1]);
    (dup.tally as { blocks: unknown[] }).blocks.push({ block: "ou", vote: 1, observed: null });
    for (const row of [xTampered, cDisagree, dup]) {
      const res = runValidationHarness(harnessInput({ samples: [pythonTallySample(row)] }));
      expect(res.verdict).toBe("FAIL");
      expect(res.v1.mismatches).toHaveLength(1);
    }
  });

  it("V-1 python: a row CLAIMING counts but carrying no tally blocks FAILs closed", () => {
    // run.py::_enrich always stamps tally.blocks, so their absence on a row that
    // claims C'/X' is a malformed or tampered row, not an unverifiable one.
    const row = { home: "Alpha", away: "Beta", cPrime: 3, xPrime: 0 };
    const res = runValidationHarness(harnessInput({ samples: [pythonTallySample(row)] }));
    expect(res.verdict).toBe("FAIL");
    expect(res.boardBlocked).toBe(true);
    expect(res.v1.mismatches).toHaveLength(1);
    expect(res.v1.mismatches[0]).toContain("no tally blocks");
    expect(res.checks.some((c) => c.code === "V1-MISMATCH" && c.scope === "board")).toBe(true);
  });

  // [2026-10-28 D8] HFPTS rows: no vote tally; V-1 recomputes p_comb from `sfpt`.
  const sfpt = (over: Record<string, unknown> = {}): Record<string, unknown> => ({
    p_mkt: 0.5,
    p_stats: 0.6,
    W: 3,
    p_comb: 0.55, // (3*0.5 + 3*0.6)/6
    sd: 0.04,
    n_src: 2,
    srcs: [],
    ...over,
  });
  const hfptsRow = (f: Record<string, unknown>, extra: Record<string, unknown> = {}) => ({
    ...pyRow(2, 0, [1, 1, 1, 1]),
    cPrime: 99, // a tally the OLD V-1 would reject: it must not run on an hfpts row
    sfpt: f,
    ...extra,
  });
  const hfptsRun = (row: Record<string, unknown>) =>
    runValidationHarness(
      harnessInput({ samples: [pythonTallySample(row, null, { hfpts: true })] })
    );

  it("V-1-HFPTS: a consistent sfpt blend PASSes, and the old tally re-derivation does not run", () => {
    const res = hfptsRun(hfptsRow(sfpt()));
    expect(res.v1).toEqual({ sampled: 1, matched: 1, skipped: 0, mismatches: [] });
    expect(res.checks.some((c) => c.code === "V1-MISMATCH")).toBe(false);
    expect(res.verdict).toBe("PASS");
    // V-PI / V-DIV / V-NULL are SKIP (ok) when the hfpts slate carries no census
    expect(res.vPi.status).toBe("SKIP");
    expect(res.vDiv.status).toBe("SKIP");
    expect(res.vNull.status).toBe("SKIP");
  });

  it("V-1-HFPTS: p_comb off by more than 0.005 FAILs board-scope; 0.004 off passes", () => {
    const bad = hfptsRun(hfptsRow(sfpt({ p_comb: 0.57 })));
    expect(bad.verdict).toBe("FAIL");
    expect(bad.checks.some((c) => c.code === "V-1-HFPTS" && !c.ok && c.scope === "board")).toBe(
      true
    );
    expect(hfptsRun(hfptsRow(sfpt({ p_comb: 0.554 }))).verdict).toBe("PASS");
  });

  it("V-1-HFPTS [v6]: a v6 row's p_comb is its corrected chance (p_cal), not the legacy blend", () => {
    // v6 sets p_comb = the nightly-corrected price chance and p_stats = p_mkt with W = 0, so the legacy
    // (3*p_mkt + W*p_stats)/(3 + W) recompute (= p_mkt) does not apply; p_comb must equal p_cal instead
    const v6 = (over: Record<string, unknown> = {}) =>
      sfpt({
        v6: true,
        p_mkt: 0.8027,
        p_stats: 0.8027,
        W: 0,
        p_comb: 0.8444,
        p_cal: 0.8444,
        ...over,
      });
    expect(hfptsRun(hfptsRow(v6())).verdict).toBe("PASS");
    // the same numbers without the v6 marker are the legacy defect the live harness withheld on 2026-11-15
    expect(hfptsRun(hfptsRow(v6({ v6: undefined }))).verdict).toBe("FAIL");
    // a v6 row whose p_comb is NOT its corrected chance still fails board-scope
    const bad = hfptsRun(hfptsRow(v6({ p_comb: 0.9 })));
    expect(bad.verdict).toBe("FAIL");
    expect(bad.checks.some((c) => c.code === "V-1-HFPTS" && !c.ok && c.scope === "board")).toBe(
      true
    );
    // a v6 row with no p_cal fails closed
    expect(hfptsRun(hfptsRow(v6({ p_cal: undefined }))).verdict).toBe("FAIL");
  });

  it("V-1-HFPTS [stats-v1]: a stats-slip leg's p_cal is its stats chance, not p_comb (live 2026-11-22 withhold)", () => {
    const st = (over: Record<string, unknown> = {}) =>
      sfpt({
        v6: true,
        stats_v1: true,
        p_mkt: 0.74,
        p_stats: 0.986,
        W: 0,
        p_comb: 0.778,
        p_cal: 0.986,
        ...over,
      });
    expect(hfptsRun(hfptsRow(st())).verdict).toBe("PASS");
    // without the stats-v1 marker the same row is the defect the live harness withheld the board on
    expect(hfptsRun(hfptsRow(st({ stats_v1: undefined }))).verdict).toBe("FAIL");
    // a stats-v1 row whose p_cal is not its stats chance still fails closed
    const bad = hfptsRun(hfptsRow(st({ p_cal: 0.9 })));
    expect(bad.verdict).toBe("FAIL");
    expect(bad.checks.some((c) => c.code === "V-1-HFPTS" && !c.ok && c.scope === "board")).toBe(
      true
    );
  });

  it("V-1-HFPTS [v6]: an identity/devig-sourced row must have p_comb == p_mkt even when p_cal agrees with it", () => {
    const row = (over: Record<string, unknown>) =>
      sfpt({
        v6: true,
        p_mkt: 0.5,
        p_stats: 0.5,
        W: 0,
        p_comb: 0.5,
        p_cal: 0.5,
        p_hat_source: "identity_family",
        ...over,
      });
    expect(hfptsRun(hfptsRow(row({}))).verdict).toBe("PASS");
    // corrupted p_comb that still equals p_cal: the old p_comb-vs-p_cal check passed this
    const bad = hfptsRun(hfptsRow(row({ p_comb: 0.6, p_cal: 0.6 })));
    expect(bad.verdict).toBe("FAIL");
    expect(bad.checks.some((c) => c.code === "V-1-HFPTS" && !c.ok && c.scope === "board")).toBe(
      true
    );
    // a map-sourced row legitimately differs from p_mkt
    expect(hfptsRun(hfptsRow(row({ p_hat_source: "map", p_comb: 0.6, p_cal: 0.6 }))).verdict).toBe(
      "PASS"
    );
  });

  it("V-1-HFPTS: a Corners Total row skips the 2-point gap but not stats-below-price", () => {
    const corner = (over: Record<string, unknown>) => sfpt({ fam: "Corners Total", ...over });
    // gap 0.0198 (the 2026-11-06 Gaziantep leg): waived for corner totals, still fails for goals
    const near = { p_mkt: 0.686, p_stats: 0.7058, p_comb: (3 * 0.686 + 3 * 0.7058) / 6, W: 3 };
    expect(hfptsRun(hfptsRow(corner(near), { gated: true })).verdict).toBe("PASS");
    expect(hfptsRun(hfptsRow(sfpt(near), { gated: true })).verdict).toBe("FAIL");
    const below = { p_mkt: 0.686, p_stats: 0.67, p_comb: (3 * 0.686 + 3 * 0.67) / 6, W: 3 };
    expect(hfptsRun(hfptsRow(corner(below), { gated: true })).verdict).toBe("FAIL");
  });

  it("V-1-HFPTS: a gated row needs p_stats >= p_mkt + 0.02", () => {
    const thin = sfpt({ p_stats: 0.51, p_comb: 0.505 });
    expect(hfptsRun(hfptsRow(thin)).verdict).toBe("PASS"); // not gated
    const gated = hfptsRun(hfptsRow(thin, { gated: true }));
    expect(gated.verdict).toBe("FAIL");
    expect(gated.checks.some((c) => c.code === "V-1-HFPTS" && !c.ok)).toBe(true);
    expect(hfptsRun(hfptsRow(sfpt(), { gated: true })).verdict).toBe("PASS");
    // the margin is exact (1e-9 slack)
    expect(hfptsRun(hfptsRow(sfpt({ p_stats: 0.52, p_comb: 0.51 }), { gated: true })).verdict).toBe(
      "PASS"
    );
  });

  it("V-1-HFPTS: a favourite-gate row skips the 2-point gap (owner 2026-11-09 waiver)", () => {
    // The 2026-11-10 JS Djidjel leg verbatim: stats sit 9.5 points BELOW the price
    // and the favourite gate is what admitted it. The harness had no waiver, so this
    // row (plus 4 siblings) failed V-1-HFPTS board-scope and withheld the whole card.
    const pMkt = 0.7649344281493038;
    const pStats = 0.6703376626131686;
    const W = 2.8243589743589745;
    const blend = (3 * pMkt + W * pStats) / (3 + W);
    const fav = {
      p_mm: 0.792,
      src_median: 0.7113,
      ev_mm: -0.0496,
      passed: true,
      reason: "FAV_GATE",
    };
    const row = (over: Record<string, unknown> = {}) =>
      sfpt({ p_mkt: pMkt, p_stats: pStats, p_comb: blend, W, ...over });
    // Without the gate the 2-point rule bites (this is the FAIL the card died on).
    expect(hfptsRun(hfptsRow(row(), { gated: true })).verdict).toBe("FAIL");
    // With it, the row is admitted on the market model and passes.
    const res = hfptsRun(hfptsRow(row({ fav_gate: fav }), { gated: true }));
    expect(res.verdict).toBe("PASS");
    expect(res.v1).toEqual({ sampled: 1, matched: 1, skipped: 0, mismatches: [] });
    // The blend is still checked on a favourite-gate row.
    expect(hfptsRun(hfptsRow(row({ fav_gate: fav, p_comb: 0.9 }), { gated: true })).verdict).toBe(
      "FAIL"
    );
    // A non-gated row is unaffected either way.
    expect(hfptsRun(hfptsRow(row({ fav_gate: fav }))).verdict).toBe("PASS");
  });

  it("V-1-HFPTS: a claimed favourite gate with failing numbers still FAILs closed", () => {
    const gatedFav = (gate: Record<string, unknown>) =>
      hfptsRun(
        hfptsRow(
          sfpt({ p_mkt: 0.7, p_stats: 0.6, W: 3, p_comb: (3 * 0.7 + 3 * 0.6) / 6, fav_gate: gate }),
          { gated: true }
        )
      );
    const ok = { p_mm: 0.79, src_median: 0.71, ev_mm: -0.05, passed: true, reason: "FAV_GATE" };
    expect(gatedFav(ok).verdict).toBe("PASS");
    // Each threshold is the engine's own (fav_mm_min / fav_src_min / fav_ev_min).
    for (const bad of [
      { ...ok, p_mm: 0.5 },
      { ...ok, src_median: 0.5 },
      { ...ok, ev_mm: -0.2 },
      { ...ok, p_mm: undefined },
      { ...ok, passed: false },
    ]) {
      const res = gatedFav(bad as Record<string, unknown>);
      expect(res.verdict).toBe("FAIL");
      expect(res.v1.mismatches[0]).toContain("favourite gate claimed");
    }
    // A gate that did NOT admit the row (no FAV_GATE reason) buys no waiver.
    const notAdmitted = gatedFav({ p_mm: 0.79, src_median: 0.71, ev_mm: -0.05, passed: true });
    expect(notAdmitted.verdict).toBe("FAIL");
    expect(notAdmitted.v1.mismatches[0]).toContain("gated row");
  });

  it("V-1-HFPTS: a malformed sfpt FAILs; a row with no sfpt SKIPs", () => {
    expect(hfptsRun(hfptsRow(sfpt({ W: "x" }))).verdict).toBe("FAIL");
    const none = hfptsRun({ home: "Alpha", away: "Beta" });
    expect(none.v1).toEqual({ sampled: 1, matched: 0, skipped: 1, mismatches: [] });
    expect(none.verdict).toBe("PASS");
  });

  it("V-1 python: a genuinely count-less row (no claims, no blocks) SKIPS", () => {
    const row = { home: "Alpha", away: "Beta" };
    const res = runValidationHarness(harnessInput({ samples: [pythonTallySample(row)] }));
    expect(res.v1).toEqual({ sampled: 1, matched: 0, skipped: 1, mismatches: [] });
    expect(res.verdict).toBe("PASS");
  });

  it("V-1 python: a vote from a block outside the engine's BLOCKS list FAILs", () => {
    const row = pyRow(3, 0, [1, 1]);
    (row.tally as { blocks: unknown[] }).blocks.push({ block: "vibes", vote: 1, observed: null });
    const res = runValidationHarness(harnessInput({ samples: [pythonTallySample(row)] }));
    expect(res.verdict).toBe("FAIL");
    expect(res.v1.mismatches[0]).toContain("unknown block vibes");
  });

  // [2026-10-09 — the 09:23 card] WS4 emits F1-F10 in directive mode. The
  // harness knew only the legacy nine, so every row failed `unknown block F1`
  // WITH MATCHING COUNTS and the board was withheld on a vocabulary drift.
  const familyRow = (c: number, x: number, votes: number[]): Record<string, unknown> => ({
    home: "Alpha",
    away: "Beta",
    cPrime: c,
    xPrime: x,
    corroborationCount: c,
    tally: {
      claim: { kind: "half_goals", half: "fh", side: "over", line: 0.5, cover: "win" },
      c,
      x,
      blocks: ["F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10"].map((block, i) => ({
        block,
        vote: votes[i] ?? 0,
        observed: "p_f 0.68",
      })),
    },
  });

  it("V-1 python: an untampered F1-F10 (directive) row PASSes", () => {
    // votes: F1 +1, F2 +1, F5 +1, F6 +1, F8 +1, F9 +1 ⇒ C'=6, X'=0 — the
    // exact shape of every row on the blocked 2026-10-09 board.
    const row = familyRow(6, 0, [1, 1, 0, 0, 1, 1, 0, 1, 1, 0]);
    const res = runValidationHarness(harnessInput({ samples: [pythonTallySample(row)] }));
    expect(res.v1).toEqual({ sampled: 1, matched: 1, skipped: 0, mismatches: [] });
    expect(res.checks.find((c) => c.code === "V1-TALLY")?.ok).toBe(true);
    expect(res.verdict).toBe("PASS");
    expect(res.boardBlocked).toBe(false);
  });

  it("V-1 python: a row mixing the legacy blocks with F1-F10 FAILs closed", () => {
    const row = pyRow(3, 0, [1, 1]);
    (row.tally as { blocks: unknown[] }).blocks.push({ block: "F10", vote: 1, observed: null });
    const res = runValidationHarness(harnessInput({ samples: [pythonTallySample(row)] }));
    expect(res.verdict).toBe("FAIL");
    expect(res.boardBlocked).toBe(true);
    expect(res.v1.mismatches[0]).toContain("mixed tally vocabularies");
  });

  it("V-1 python: a vocabulary drift whose counts AGREE still FAILs, and the detail says so", () => {
    // 3 legacy votes + 1 F11 vote ⇒ C'=4, and the row CLAIMS 4 — every count
    // agrees, only the name F11 is outside the harness's vocabulary.
    const row = pyRow(4, 0, [1, 1, 1]);
    (row.tally as { blocks: unknown[] }).blocks.push({ block: "F11", vote: 1, observed: null });
    const res = runValidationHarness(harnessInput({ samples: [pythonTallySample(row)] }));
    expect(res.verdict).toBe("FAIL");
    expect(res.boardBlocked).toBe(true);
    const check = res.checks.find((c) => c.code === "V1-MISMATCH" && !c.ok);
    // the old detail read "block votes disagree with the claimed C'/X' tally",
    // which is FALSE when only the name is unknown — that misdirection cost
    // the owner the card with no usable cause in the alert.
    expect(check?.detail).toContain("unknown block F11");
    expect(check?.detail).toContain("counts agree");
    expect(check?.scope).toBe("board");
  });

  it("V-NULL python: the independent recount runs over python samples' raw stats", () => {
    const census = (missing: number) => ({
      fixturesAudited: 1,
      fieldCount: 14,
      missingByField: Object.fromEntries(
        [
          "xg",
          "goals",
          "overunder",
          "scoringConceding",
          "recentMatchDetails",
          "recentGoals",
          "h2h",
          "standings",
          "form",
          "availability",
          "lineup",
          "possessionValue",
          "recentCorners",
          "disciplinary",
        ].map((f) => [f, missing])
      ),
      noGoalsSourceCount: missing,
      noGoalsSource: missing ? ["Alpha|Beta"] : [],
    });
    const sample = pythonTallySample(pyRow(2, 0, [1, 1]), { stats: {} });
    // census claims nothing missing, but the python sample's stats are empty ⇒ undercount
    const bad = runValidationHarness(harnessInput({ samples: [sample], nullMap: census(0) }));
    expect(bad.checks.some((c) => c.code === "V-NULL-COVERAGE" && !c.ok)).toBe(true);
    // the V-1 python branch still owns V-1 (raw stats never route it to the TS re-derivation)
    expect(bad.v1).toMatchObject({ sampled: 1, matched: 1, mismatches: [] });
    const ok = runValidationHarness(harnessInput({ samples: [sample], nullMap: census(1) }));
    expect(ok.checks.find((c) => c.code === "V-NULL")?.detail).toContain("recount over 1 sampled");
    expect(ok.verdict).toBe("PASS");
  });

  it("V-2 mutations each fire their rule: phantom, price, rate, n, caps, id, KO", () => {
    const res = runValidationHarness(
      harnessInput({
        rows: [
          harnessRow({ key: "Ghost|Row", inIndex: false, catalogue: [] }), // V2-PHANTOM
          harnessRow({ key: "Bad|Price", odds: 9.99, catalogue: ["1.85", "2.1"] }), // V2-PRICE
          harnessRow({ key: "Bad|Rate", modelProb: 1.4 }), // V2-RATE
          harnessRow({ key: "Bad|N", nHome: 0 }), // V2-N
          harnessRow({ key: "Bad|Cap", goalsCount: 11, fhCount: 4, cornersCount: 6, suppCount: 5 }), // V2-CAP-*
          harnessRow({ key: "Bad|Id", eventId: "abc" }), // V2-ID
          harnessRow({ key: "Bad|KO", kickoffUtc: "2026-09-17T07:00:00.000Z" }), // V2-KO
        ],
      })
    );
    const codes = res.checks.filter((c) => !c.ok).map((c) => c.code);
    expect(codes).toContain("V2-PHANTOM");
    expect(codes).toContain("V2-PRICE");
    expect(codes).toContain("V2-RATE");
    expect(codes).toContain("V2-N");
    expect(codes).toContain("V2-CAP-GOALS");
    expect(codes).toContain("V2-CAP-FH");
    expect(codes).toContain("V2-CAP-CORNERS");
    expect(codes).toContain("V2-CAP-SUPPRESSION");
    expect(codes).toContain("V2-ID");
    expect(codes).toContain("V2-KO");
    // [2026-09-17 E10b] ROW-scope failures QUARANTINE instead of blocking the
    // board: the clean rows still ship, the bad rows are withheld.
    expect(res.verdict).toBe("PARTIAL");
    expect(res.boardBlocked).toBe(false);
    expect(res.quarantinedRowIds).toHaveLength(7);
    expect(res.quarantinedRowIds).toContain("Ghost|Row::over_2_5");
  });

  it("E10b quarantine: codes group per row; the clean row is never listed", () => {
    const res = runValidationHarness(
      harnessInput({
        rows: [
          harnessRow({ key: "Clean|Row" }),
          harnessRow({
            key: "Bad|Row",
            odds: 9.99,
            catalogue: ["1.85"],
            modelProb: 1.4,
            nHome: 0,
          }),
        ],
      })
    );
    expect(res.verdict).toBe("PARTIAL");
    expect(res.quarantinedRowIds).toEqual(["Bad|Row::over_2_5"]);
    const entry = res.quarantine[0]!;
    expect(entry.codes).toContain("V2-PRICE");
    expect(entry.codes).toContain("V2-RATE");
    expect(entry.codes).toContain("V2-N");
    expect(entry.odds).toBe(9.99);
    expect(entry.reasons.length).toBe(entry.codes.length);
  });

  it("E10b quarantine is MARKET-level: a bad market never removes a clean sibling market row", () => {
    const res = runValidationHarness(
      harnessInput({
        rows: [
          harnessRow({ key: "Same|Fixture", market: "over_2_5" }),
          harnessRow({ key: "Same|Fixture", market: "btts", odds: 7.77, catalogue: ["1.85"] }),
        ],
      })
    );
    expect(res.quarantinedRowIds).toEqual(["Same|Fixture::btts"]);
    expect(res.quarantine[0]!.market).toBe("btts");
    expect(res.verdict).toBe("PARTIAL");
  });

  it("E10b enforce law: shadow discovers without withholding; live enforces but still ships a row-scope board", () => {
    const rows = [harnessRow({ key: "Bad|Row", odds: 9.99, catalogue: ["1.85"] })];
    const shadow = runValidationHarness(harnessInput({ rows, enforce: false }));
    expect(shadow.mode).toBe("shadow");
    expect(shadow.verdict).toBe("PARTIAL");
    expect(shadow.quarantineEnforced).toBe(false);
    expect(shadow.quarantine).toHaveLength(1);
    expect(shadow.boardBlocked).toBe(false);

    const live = runValidationHarness(harnessInput({ rows, enforce: true }));
    expect(live.mode).toBe("live");
    expect(live.quarantineEnforced).toBe(true);
    expect(live.verdict).toBe("PARTIAL");
    expect(live.boardBlocked).toBe(false);
    expect(live.quarantinedRowIds).toEqual(["Bad|Row::over_2_5"]);
  });

  it("E10b V-3 is its OWN gate: a missing checklist never blocks unless required", () => {
    const live = runValidationHarness(
      harnessInput({ enforce: true, v3Blocking: false, checklist: null })
    );
    expect(live.mode).toBe("live");
    expect(live.v3).toBe("PENDING");
    expect(live.verdict).toBe("PASS");
    expect(live.boardBlocked).toBe(false);
    const required = runValidationHarness(
      harnessInput({ enforce: true, v3Blocking: true, checklist: null })
    );
    expect(required.verdict).toBe("FAIL");
    expect(required.boardBlocked).toBe(true);
  });

  it("V-2: a clean row PASSes and the status mix reconciles", () => {
    const res = runValidationHarness(
      harnessInput({
        rows: [harnessRow(), harnessRow({ key: "Sr|Id", eventId: "sr:match:72478570" })],
        fixtureReports: [
          { status: "ANALYZED" },
          { status: "SKIPPED_STARTED" },
          { status: "GATE_VETOED" },
          { status: "INSUFFICIENT_DATA" },
        ],
        fixturesScraped: 4,
      })
    );
    expect(res.verdict).toBe("PASS");
    expect(res.checks.find((c) => c.code === "V2-STATUS")?.detail).toContain("ANALYZED 1");
  });

  it("V-2: the Python engine's NO_GRANULAR / BAD_KICKOFF are known; ENGINE_ERROR is not", () => {
    const py = runValidationHarness(
      harnessInput({
        fixtureReports: [{ status: "NO_GRANULAR" }, { status: "BAD_KICKOFF" }],
        fixturesScraped: 2,
      })
    );
    expect(py.checks.find((c) => c.code === "V2-STATUS")?.ok).not.toBe(false);
    const err = runValidationHarness(
      harnessInput({ fixtureReports: [{ status: "ENGINE_ERROR" }], fixturesScraped: 1 })
    );
    expect(err.checks.some((c) => c.code === "V2-STATUS" && !c.ok)).toBe(true);
  });

  it("V-2: an unknown status and a report-count mismatch each fail V2-STATUS", () => {
    const unknown = runValidationHarness(
      harnessInput({ fixtureReports: [{ status: "WEIRD" }], fixturesScraped: 1 })
    );
    expect(unknown.checks.some((c) => c.code === "V2-STATUS" && !c.ok)).toBe(true);
    const mismatch = runValidationHarness(
      harnessInput({ fixtureReports: [{ status: "ANALYZED" }], fixturesScraped: 5 })
    );
    expect(mismatch.checks.some((c) => c.code === "V2-STATUS" && !c.ok)).toBe(true);
    expect(mismatch.verdict).toBe("FAIL");
  });

  it("V-3: advisory mode records PENDING without failing; blocking mode FAILs", () => {
    const advisory = runValidationHarness(harnessInput({ checklist: null, v3Blocking: false }));
    expect(advisory.v3).toBe("PENDING");
    expect(advisory.verdict).toBe("PASS");
    const blocking = runValidationHarness(harnessInput({ checklist: null, v3Blocking: true }));
    expect(blocking.v3).toBe("FAIL");
    expect(blocking.verdict).toBe("FAIL");
    expect(blocking.mode).toBe("live");
    const valid = runValidationHarness(
      harnessInput({
        checklist: { analyst: "owner", fixtureIds: ["1", "2", "3"], outcome: "ok" },
        v3Blocking: true,
      })
    );
    expect(valid.v3).toBe("PASS");
    expect(valid.verdict).toBe("PASS");
  });

  it("mode parse: unset/garbage fall back to safe shadow; live/off honored", () => {
    expect(parseHarnessMode(undefined)).toBe("shadow");
    expect(parseHarnessMode("")).toBe("shadow");
    expect(parseHarnessMode("LIVE ")).toBe("live");
    expect(parseHarnessMode("off")).toBe("off");
    expect(parseHarnessMode("liv")).toBe("shadow");
  });

  it("deterministicSample is deterministic and bounded; catalogue extraction normalises", () => {
    const items = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];
    const a = deterministicSample(items, 5);
    const b = deterministicSample(items, 5);
    expect(a).toEqual(b);
    expect(a).toHaveLength(5);
    expect(deterministicSample([1, 2], 5)).toEqual([1, 2]);
    expect(extractPriceCatalogue('{"odds":{"home":1.85,"away":"2.40"},"n":7}')).toEqual([
      "1.85",
      "2.4",
      "7",
    ]);
  });

  // ── EP2-3: V-PI / V-DIV / V-NULL ──────────────────────────────────────────
  it("V-PI: a census-covered board PASSes; verdict carries the vPi summary", () => {
    const res = runValidationHarness(
      harnessInput({
        rows: [harnessRow()],
        priceIntegrity: { tolPp: 5, matched: 1, mismatched: 0, candidateLegsChecked: 1 },
      })
    );
    expect(res.checks.some((c) => c.code === "V-PI" && c.ok)).toBe(true);
    expect(res.vPi).toEqual({ status: "PASS", matched: 1, mismatched: 0, skipped: 0 });
    expect(res.verdict).toBe("PASS");
  });

  it("V-PI: matches from BOTH census populations are bounded by legsChecked, not candidateLegsChecked", () => {
    // [2026-10-03] Once typed odds reached the engine (overhaul D1) the census
    // counted 10,228 fixed-key matches on top of the 174 candidate legs.
    // `matched + mismatched` spans both populations; bounding it by the
    // candidate-only count blocked every live board as "census arithmetic corrupt".
    const res = runValidationHarness(
      harnessInput({
        rows: [harnessRow()],
        priceIntegrity: {
          tolPp: 5,
          matched: 10228,
          mismatched: 0,
          candidateLegsChecked: 174,
          legsChecked: 10402,
        },
      })
    );
    expect(res.checks.some((c) => c.code === "V-PI-CENSUS" && !c.ok)).toBe(false);
    // A census that claims MORE matches than legs it checked is still corrupt.
    const bad = runValidationHarness(
      harnessInput({
        rows: [harnessRow()],
        priceIntegrity: {
          tolPp: 5,
          matched: 10500,
          mismatched: 0,
          candidateLegsChecked: 174,
          legsChecked: 10402,
        },
      })
    );
    expect(bad.checks.some((c) => c.code === "V-PI-CENSUS" && !c.ok)).toBe(true);
  });

  it("V-PI: a shipped price with no twin inside tolerance FAILs the board", () => {
    const res = runValidationHarness(
      harnessInput({
        rows: [harnessRow({ odds: 9.0 })],
        priceIntegrity: { tolPp: 5, matched: 1, mismatched: 0, candidateLegsChecked: 1 },
      })
    );
    expect(res.checks.some((c) => c.code === "V-PI-MISMATCH" && !c.ok)).toBe(true);
    // The census claims zero mismatches but the sample found one — undercount.
    expect(res.checks.some((c) => c.code === "V-PI-CENSUS" && !c.ok)).toBe(true);
    expect(res.verdict).toBe("FAIL");
  });

  it("V-DIV: a consistent report PASSes; verdict carries the vDiv summary", () => {
    const res = runValidationHarness(
      harnessInput({
        divergence: {
          marketGroups: 2,
          blindSpotCount: 0,
          strongBlindSpotCount: 0,
          bars: { blindSpotPp: 10, minN: 3, minBlindShare: 0.5 },
          ranked: [
            { n: 3, meanAbsEdgePp: 4, shareOver10pp: 0, exploitability: 12 },
            { n: 2, meanAbsEdgePp: 2, shareOver10pp: 0, exploitability: 4 },
          ],
          blindSpots: [],
          strongBlindSpots: [],
        },
      })
    );
    expect(res.checks.some((c) => c.code === "V-DIV" && c.ok)).toBe(true);
    expect(res.vDiv).toEqual({ status: "PASS", groupsChecked: 2 });
    expect(res.verdict).toBe("PASS");
  });

  it("V-DIV: a tampered exploitability and a divergence seat each FAIL the board", () => {
    const tampered = runValidationHarness(
      harnessInput({
        divergence: {
          marketGroups: 1,
          blindSpotCount: 0,
          strongBlindSpotCount: 0,
          bars: { blindSpotPp: 10, minN: 3, minBlindShare: 0.5 },
          ranked: [{ n: 3, meanAbsEdgePp: 4, shareOver10pp: 0, exploitability: 999 }],
          blindSpots: [],
          strongBlindSpots: [],
        },
      })
    );
    expect(tampered.checks.some((c) => c.code === "V-DIV-ARITH" && !c.ok)).toBe(true);
    expect(tampered.verdict).toBe("FAIL");
    const seated = runValidationHarness(
      harnessInput({
        rows: [harnessRow({ divergenceSeated: true })],
        divergence: {
          marketGroups: 0,
          blindSpotCount: 0,
          strongBlindSpotCount: 0,
          bars: { blindSpotPp: 10, minN: 3, minBlindShare: 0.5 },
          ranked: [],
          blindSpots: [],
          strongBlindSpots: [],
        },
      })
    );
    expect(seated.checks.some((c) => c.code === "V-DIV-SEAT" && !c.ok)).toBe(true);
    expect(seated.verdict).toBe("FAIL");
  });

  it("V-NULL: a consistent census PASSes; verdict carries the vNull summary", () => {
    const missingByField: Record<string, number> = {
      xg: 0,
      goals: 0,
      overunder: 0,
      scoringConceding: 0,
      recentMatchDetails: 0,
      recentGoals: 0,
      h2h: 0,
      standings: 2,
      form: 2,
      availability: 2,
      lineup: 2,
      possessionValue: 0,
      recentCorners: 0,
      disciplinary: 2,
    };
    // V-1 must also pass for an overall PASS — stamp the sample with the
    // rederived counters (V-1 itself is pinned by the parity case above).
    const re = rederiveConfluence(richStats);
    expect(re).not.toBeNull();
    const res = runValidationHarness(
      harnessInput({
        samples: [
          {
            key: "Alpha|Beta",
            engine: {
              goals: re?.goals ?? -1,
              fh: re?.fh ?? -1,
              corners: re?.corners ?? -1,
              suppression: re?.suppression ?? -1,
            },
            rawStats: richStats,
          },
        ],
        nullMap: {
          fixturesAudited: 2,
          fieldCount: 14,
          missingByField,
          noGoalsSourceCount: 0,
          noGoalsSource: [],
        },
      })
    );
    expect(res.checks.some((c) => c.code === "V-NULL" && c.ok)).toBe(true);
    expect(res.vNull).toEqual({ status: "PASS", tailGuardedOnBoard: 0 });
    expect(res.verdict).toBe("PASS");
  });

  it("V-NULL: a tail-guarded row shipped with the guard ON FAILs the board", () => {
    const res = runValidationHarness(
      harnessInput({
        rows: [harnessRow({ tailGuarded: true })],
        nullMap: {
          fixturesAudited: 1,
          fieldCount: 1,
          missingByField: { xg: 0 },
          noGoalsSourceCount: 0,
          noGoalsSource: [],
        },
        tailGuardOn: true,
      })
    );
    expect(res.checks.some((c) => c.code === "V-NULL-TAIL" && !c.ok)).toBe(true);
    expect(res.vNull.tailGuardedOnBoard).toBe(1);
    expect(res.verdict).toBe("FAIL");
  });
});
