/**
 * [2026-10-03 — overhaul X5] Pre-Final Validation is a GATE, not a decoration.
 *
 * The audit finding: the card rendered "Pre-Final Validation ❌ Side picks
 * data-backed (no single-side flood)" and shipped every offending row anyway.
 * A validation gate that cannot prevent anything is a report card. These tests
 * pin the fix at both seams:
 *
 *   1. `runValidationHarness` — the checklist is a gate INPUT. A failing check
 *      produces quarantined rows (row scope) or blocks the board (board
 *      scope), each with a stated reason.
 *   2. `resolveNoBet` — a quarantine that empties the board reaches the NO-BET
 *      path with a stated cause instead of an unexplained empty card.
 *
 * The scope classification under test:
 *   row-scoped   "Side picks data-backed (no single-side flood)" — the engine's
 *                own side census names the flooding side, so the offending rows
 *                are DERIVED from that evidence, not guessed.
 *   board-scoped every other pre-final claim — each is a slate-level statement
 *                (fixture identity, source honesty, the λ/EV maths, the
 *                under-ban) whose result is a bare boolean with no row identity.
 *                A failure cannot be attributed to a row, so the board is
 *                withheld WHOLE and the gap is stated, never papered over with
 *                a blanket row quarantine.
 */

import { sideOfMarket } from "@oracle/engine";
import { describe, expect, it } from "vitest";
import { resolveNoBet } from "../src/top39Pipeline.js";
import {
  type HarnessCheck,
  type HarnessInput,
  type HarnessRow,
  runPreFinalGate,
  runValidationHarness,
  sideFloodOffenders,
} from "../src/validationHarness.js";

const SIDE_FLOOD_CHECK = "Side picks data-backed (no single-side flood)";

/** The engine's real checklist shape: eleven constant-true slate claims plus the
 *  one computed side-skew tripwire. Verbatim names so a rename cannot silently
 *  reclassify a check's blast radius. */
const PRE_FINAL_ALL_PASS: Record<string, boolean> = {
  "Fixture, date, time, status confirmed": true,
  "All sources genuine (no hallucinations)": true,
  "Duplicates removed, counted by evidence events": true,
  "Numerical conflicts reconciled with precedence rule": true,
  "Goal distribution reproducible & mathematically consistent": true,
  "All markets derived from same underlying λ": true,
  "No post-hoc cherry-picking": true,
  "Model-market differential & EV calculated correctly": true,
  "Recommendation classification follows normalized scoring rule": true,
  "No fabricated information or unsupported precision": true,
  "Under-goals ban enforced (no Under recommended)": true,
  [SIDE_FLOOD_CHECK]: true,
};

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
    // AFTER the harness cutoff below, so the V-2 invariants stay clean and the
    // pre-final check is the ONLY failure under test.
    kickoffUtc: "2026-10-03T15:00:00.000Z",
    inIndex: true,
    catalogue: ["1.85", "2.1"],
    side: "neutral" as const,
    ...overrides,
  };
  return { ...base, rowId: overrides?.rowId ?? `${base.key}::${base.market}` } as HarnessRow;
}

function harnessInput(overrides?: Partial<HarnessInput>): HarnessInput {
  return {
    date: "2026-10-03",
    cutoffUtc: "2026-10-03T08:00:00.000Z",
    samples: [],
    rows: [],
    fixtureReports: [{ status: "ANALYZED" }],
    fixturesScraped: 1,
    checklist: null,
    v3Blocking: false,
    ...overrides,
  };
}

/** A board flooded to the away side: 3 home-side rows, 7 away-side rows, all
 *  clean on every other invariant so the pre-final check is the ONLY failure. */
function floodedBoard(): HarnessRow[] {
  const rows: HarnessRow[] = [];
  for (let i = 0; i < 3; i++) {
    rows.push(
      harnessRow({
        key: `Home${i}|Opp${i}`,
        market: "home_to_qualify",
        rowId: `Home${i}|Opp${i}::home_to_qualify`,
        side: "home",
      })
    );
  }
  for (let i = 0; i < 7; i++) {
    rows.push(
      harnessRow({
        key: `H${i}|Away${i}`,
        market: "away_to_qualify",
        rowId: `H${i}|Away${i}::away_to_qualify`,
        side: "away",
      })
    );
  }
  return rows;
}

const FLOOD_CENSUS = {
  sideSkew: 0.7,
  sideSkewTripped: true,
  sideAwayCount: 7,
  sideHomeCount: 3,
};

const failingChecks = (res: { checks: HarnessCheck[] }): HarnessCheck[] =>
  res.checks.filter((c) => !c.ok);

describe("X5 — pre-final validation gate: scope classification", () => {
  it("a passing checklist produces no failures and no quarantine", () => {
    const failures = runPreFinalGate({ checks: PRE_FINAL_ALL_PASS, rows: floodedBoard() });
    expect(failures).toEqual([]);

    const res = runValidationHarness(
      harnessInput({
        rows: floodedBoard(),
        preFinalValidation: PRE_FINAL_ALL_PASS,
        preFinalSideCensus: { ...FLOOD_CENSUS, sideSkewTripped: false, sideSkew: 0.7 },
      })
    );
    expect(res.preFinal.failures).toEqual([]);
    expect(res.quarantine).toEqual([]);
    expect(res.verdict).toBe("PASS");
    expect(res.boardBlocked).toBe(false);
  });

  it("the side-flood claim is ROW-scoped and implicates exactly the flooding side", () => {
    const rows = floodedBoard();
    const failures = runPreFinalGate({
      checks: { ...PRE_FINAL_ALL_PASS, [SIDE_FLOOD_CHECK]: false },
      sideCensus: FLOOD_CENSUS,
      rows,
    });
    expect(failures).toHaveLength(1);
    const f = failures[0]!;
    expect(f.scope).toBe("row");
    expect(f.attribution).toBe("row");
    expect(f.check).toBe(SIDE_FLOOD_CHECK);
    // Exactly the seven AWAY-side rows — the three home rows keep shipping.
    expect(f.rowIds).toHaveLength(7);
    expect(f.rowIds.every((id) => id.includes("Away"))).toBe(true);
    expect(f.rowIds).not.toContain("Home0|Opp0::home_to_qualify");
    // The reason states the evidence, not just the verdict.
    expect(f.detail).toContain("7 away");
    expect(f.detail).toContain("3 home");
  });

  it("every OTHER pre-final claim is BOARD-scoped — a slate-level statement with no row identity", () => {
    const rows = floodedBoard();
    for (const name of Object.keys(PRE_FINAL_ALL_PASS)) {
      if (name === SIDE_FLOOD_CHECK) continue;
      const failures = runPreFinalGate({
        checks: { ...PRE_FINAL_ALL_PASS, [name]: false },
        sideCensus: FLOOD_CENSUS,
        rows,
      });
      expect(failures).toHaveLength(1);
      const f = failures[0]!;
      expect(f.scope).toBe("board");
      expect(f.attribution).toBe("none");
      expect(f.rowIds).toEqual([]);
      expect(f.check).toBe(name);
    }
  });

  it("an unknown/renamed check is BOARD-scoped by default — never silently row-scoped", () => {
    const failures = runPreFinalGate({
      checks: { "Some future engine claim with no classification": false },
      sideCensus: FLOOD_CENSUS,
      rows: floodedBoard(),
    });
    expect(failures[0]!.scope).toBe("board");
  });
});

describe("X5 — the offending rows are DERIVED, never guessed", () => {
  it("sideFloodOffenders names the flooding side's rows from the census", () => {
    const rows = floodedBoard();
    const { rowIds, side } = sideFloodOffenders({
      checks: undefined,
      sideCensus: FLOOD_CENSUS,
      rows,
    });
    expect(side).toBe("away");
    expect(rowIds).toEqual([
      "H0|Away0::away_to_qualify",
      "H1|Away1::away_to_qualify",
      "H2|Away2::away_to_qualify",
      "H3|Away3::away_to_qualify",
      "H4|Away4::away_to_qualify",
      "H5|Away5::away_to_qualify",
      "H6|Away6::away_to_qualify",
    ]);
  });

  it("no census ⇒ NO rows named (an absent evidence source is not an empty set)", () => {
    const { rowIds, side } = sideFloodOffenders({ checks: undefined, rows: floodedBoard() });
    expect(rowIds).toEqual([]);
    expect(side).toBeNull();
  });

  it("a census that cannot flood (equal sides) names no rows", () => {
    const { rowIds, side } = sideFloodOffenders({
      checks: undefined,
      sideCensus: { sideSkew: 0.5, sideSkewTripped: true, sideAwayCount: 2, sideHomeCount: 2 },
      rows: [],
    });
    expect(rowIds).toEqual([]);
    expect(side).toBeNull();
  });

  it("negative/NaN census counts name no rows rather than filtering on junk", () => {
    const { rowIds } = sideFloodOffenders({
      checks: undefined,
      sideCensus: {
        sideSkew: 1,
        sideSkewTripped: true,
        sideAwayCount: Number.NaN,
        sideHomeCount: 3,
      },
      rows: floodedBoard(),
    });
    expect(rowIds).toEqual([]);
  });

  it("a flood check that fails WITHOUT its census degrades to board scope (stated GAP)", () => {
    const rows = floodedBoard();
    const failures = runPreFinalGate({
      checks: { ...PRE_FINAL_ALL_PASS, [SIDE_FLOOD_CHECK]: false },
      // census deliberately absent
      rows,
    });
    expect(failures).toHaveLength(1);
    expect(failures[0]!.scope).toBe("board");
    expect(failures[0]!.attribution).toBe("none");
    expect(failures[0]!.detail).toContain("census is absent");
  });

  it("rows with no side stamp are never attributed to a flood", () => {
    const unstamped = [harnessRow({ rowId: "X|Y::z", side: undefined })];
    const { rowIds } = sideFloodOffenders({
      checks: undefined,
      sideCensus: { sideSkew: 1, sideSkewTripped: true, sideAwayCount: 1, sideHomeCount: 0 },
      rows: unstamped,
    });
    expect(rowIds).toEqual([]);
  });

  it("the side stamp uses the ENGINE's sideOfMarket, so the counts cannot drift", () => {
    // The pipeline stamps `side` from sideOfMarket; a row the engine calls
    // "home" must be the row the flood attribution quarantines.
    expect(sideOfMarket("home_to_qualify")).toBe("home");
    expect(sideOfMarket("away_to_qualify")).toBe("away");
    expect(sideOfMarket("over_2_5")).toBe("neutral");
  });
});

describe("X5 — a failing check quarantines exactly the offending rows", () => {
  const res = runValidationHarness(
    harnessInput({
      rows: floodedBoard(),
      enforce: true,
      preFinalValidation: { ...PRE_FINAL_ALL_PASS, [SIDE_FLOOD_CHECK]: false },
      preFinalSideCensus: FLOOD_CENSUS,
    })
  );

  it("removes the flooding-side rows and keeps every clean row", () => {
    expect(res.verdict).toBe("PARTIAL");
    expect(res.boardBlocked).toBe(false);
    expect(res.quarantinedRowIds).toHaveLength(7);
    expect(res.quarantinedRowIds).toEqual([
      "H0|Away0::away_to_qualify",
      "H1|Away1::away_to_qualify",
      "H2|Away2::away_to_qualify",
      "H3|Away3::away_to_qualify",
      "H4|Away4::away_to_qualify",
      "H5|Away5::away_to_qualify",
      "H6|Away6::away_to_qualify",
    ]);
    // The three home-side rows are untouched — exactly 3 of the 10 board rows
    // survive the gate.
    const withheldIds = new Set(res.quarantinedRowIds);
    const shipped = floodedBoard().filter((r) => !withheldIds.has(r.rowId));
    expect(shipped.map((r) => r.rowId)).toEqual([
      "Home0|Opp0::home_to_qualify",
      "Home1|Opp1::home_to_qualify",
      "Home2|Opp2::home_to_qualify",
    ]);
  });

  it("every quarantined row carries a reason naming the failing check", () => {
    expect(res.quarantine).toHaveLength(7);
    for (const q of res.quarantine) {
      expect(q.reasons.length).toBeGreaterThan(0);
      expect(q.reasons.join(" ")).toContain(SIDE_FLOOD_CHECK);
      expect(q.codes).toContain("PF-PRE-FINAL");
      // No fabricated identity: the entry names the real row.
      expect(q.key).toMatch(/^H\d\|Away\d$/);
      expect(q.market).toBe("away_to_qualify");
    }
  });

  it("the failure is published on the result so the artifact can name it", () => {
    expect(res.preFinal.failures).toHaveLength(1);
    expect(res.preFinal.failures[0]!.check).toBe(SIDE_FLOOD_CHECK);
    expect(res.preFinal.failures[0]!.scope).toBe("row");
  });

  it("shadow mode reports the SAME rows without withholding — the gate stays flag-gated", () => {
    const shadow = runValidationHarness(
      harnessInput({
        rows: floodedBoard(),
        enforce: false,
        preFinalValidation: { ...PRE_FINAL_ALL_PASS, [SIDE_FLOOD_CHECK]: false },
        preFinalSideCensus: FLOOD_CENSUS,
      })
    );
    expect(shadow.quarantineEnforced).toBe(false);
    expect(shadow.quarantinedRowIds).toHaveLength(7);
    expect(shadow.boardBlocked).toBe(false);
  });
});

describe("X5 — a board-level failure withholds the whole board, loudly", () => {
  const res = runValidationHarness(
    harnessInput({
      rows: floodedBoard(),
      enforce: true,
      preFinalValidation: {
        ...PRE_FINAL_ALL_PASS,
        "All sources genuine (no hallucinations)": false,
      },
      preFinalSideCensus: FLOOD_CENSUS,
    })
  );

  it("FAILs the board rather than quarantining a guessed row subset", () => {
    expect(res.verdict).toBe("FAIL");
    expect(res.boardBlocked).toBe(true);
    // No partial quarantine: the claim named no row, so none is invented.
    expect(res.quarantine).toEqual([]);
  });

  it("states the gap — the check carries no row identity, and that is why the board is withheld", () => {
    const f = res.preFinal.failures[0]!;
    expect(f.scope).toBe("board");
    expect(f.detail).toContain("no row identity");
    const failing = failingChecks(res).find((c) => c.code === "PF-PRE-FINAL");
    expect(failing?.scope).toBe("board");
    expect(failing?.detail).toContain("no row identity");
  });
});

describe("X5 — an emptied board reaches the NO-BET path with a stated cause", () => {
  it("quarantine-emptied board is a no-bet day naming the gate as the cause", () => {
    const state = resolveNoBet({
      shippedRows: 0,
      selectedRows: 10,
      withheldRows: 10,
      engineNoBet: false, // the engine DID select — the gate removed them
      codes: ["PF-PRE-FINAL"],
    });
    expect(state.noBet).toBe(true);
    expect(state.cause).toContain("all 10 selected row(s) withheld");
    expect(state.cause).toContain("PF-PRE-FINAL");
  });

  it("rows shipped ⇒ not a no-bet day and no cause", () => {
    expect(
      resolveNoBet({ shippedRows: 3, selectedRows: 10, withheldRows: 7, engineNoBet: false })
    ).toEqual({ noBet: false, cause: null });
  });

  it("an engine no-bet day keeps its own stated cause", () => {
    const state = resolveNoBet({
      shippedRows: 0,
      selectedRows: 0,
      withheldRows: 0,
      engineNoBet: true,
    });
    expect(state.noBet).toBe(true);
    expect(state.cause).toContain("no qualifying candidates");
  });

  it("an empty board with no stated engine no-bet is still explained", () => {
    const state = resolveNoBet({
      shippedRows: 0,
      selectedRows: 0,
      withheldRows: 0,
      engineNoBet: false,
    });
    expect(state.noBet).toBe(true);
    expect(state.cause).toContain("no rows survived");
  });

  it("end to end: a flood that removes EVERY row yields noBet with the gate named", () => {
    const allAway = Array.from({ length: 9 }, (_, i) =>
      harnessRow({
        key: `H${i}|A${i}`,
        market: "away_to_qualify",
        rowId: `H${i}|A${i}::away_to_qualify`,
        side: "away",
      })
    );
    const harness = runValidationHarness(
      harnessInput({
        rows: allAway,
        enforce: true,
        preFinalValidation: { ...PRE_FINAL_ALL_PASS, [SIDE_FLOOD_CHECK]: false },
        preFinalSideCensus: {
          sideSkew: 1,
          sideSkewTripped: true,
          sideAwayCount: 9,
          sideHomeCount: 0,
        },
      })
    );
    // The pipeline's partition: every row is withheld, so none ship.
    const withheldIds = new Set(harness.quarantinedRowIds);
    const shipped = allAway.filter((r) => !withheldIds.has(r.rowId));
    expect(shipped).toEqual([]);
    const state = resolveNoBet({
      shippedRows: shipped.length,
      selectedRows: allAway.length,
      withheldRows: allAway.length - shipped.length,
      engineNoBet: false,
      codes: harness.quarantine.flatMap((q) => q.codes),
    });
    expect(state.noBet).toBe(true);
    expect(state.cause).toContain("withheld by the validation harness quarantine");
  });
});
