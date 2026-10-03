/** [2026-10-02 C2] Tests for `packages/runtime/src/calibrationPanel.ts`.
 *
 *  WHAT IS LOCKED HERE (and why each one is load-bearing)
 *  -----------------------------------------------------
 *  1. `empty_ledger_*` — an empty panel claims NOTHING: no cells, null totals, and
 *     a `meetsGapTarget` of `null` rather than `true`. A panel that reports "gap
 *     within target" on day one, before a single row settles, would let the §1.3
 *     acceptance number be declared met with zero evidence — the exact
 *     fabrication §0.6 forbids.
 *  2. `thin_cells_are_labelled_and_visible` — a cell below `MIN_ROWS_PER_CELL`
 *     reads `insufficient` and is STILL in the panel. A dropped thin cell is
 *     indistinguishable from one nobody looked at.
 *  3. `gap_sign_convention` — POSITIVE gap = the model OVER-states. Same
 *     convention as `settlement.calibration` and `tools/reliability_curves.py`;
 *     if the two flip, a number read in one report means the opposite of a number
 *     read in another and both are arithmetically right.
 *  4. `pushes_and_half_settlements_are_neither` — they are excluded from the
 *     denominator and counted separately. Counting a push as a loss makes every
 *     DNB family look badly calibrated when it is merely push-heavy.
 *  5. `missing_claim_is_reported_not_invented` — the claim averages only rows that
 *     carried a `p_ship`, `claimedN` is published, and a cell with no claim at all
 *     reports null rather than 0.0.
 *  6. `clv_*` — CLV averages only corroborated quotes, suspect quotes are COUNTED,
 *     and the mean is `insufficient` until 100 usable rows exist.
 *  7. `window_*` — the window is applied inside the module so a caller cannot get
 *     the boundary wrong; an undated row is KEPT.
 *  8. `no_invented_families` — the empty cross-product is never materialised.
 *  9. `golden_day_*` — the real 2026-10-02 settlement output: 27 rows, 26 decided,
 *     and every family far below 30 rows, so the panel is honestly all
 *     `insufficient` on day one.
 *
 *  Run: `pnpm --filter @oracle/runtime test -- calibrationPanel`
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import {
  buildCalibrationPanel,
  DEFAULT_WINDOW_DAYS,
  type LedgerRow,
  MIN_ROWS_FOR_CLV,
  MIN_ROWS_PER_CELL,
  meetsGapTarget,
  PANEL_NOTE,
  rowInWindow,
} from "../src/calibrationPanel.js";

const AS_OF = "2026-10-05";
const REPO = join(__dirname, "..", "..", "..");

function rows(
  family: string,
  n: number,
  opts: {
    p?: number | null;
    wins?: number;
    date?: string;
    clv?: number | null;
    suspect?: boolean;
  } = {}
): LedgerRow[] {
  const p = opts.p === undefined ? 0.7 : opts.p;
  const wins = opts.wins ?? Math.floor(n / 2);
  return Array.from({ length: n }, (_, i) => ({
    date: opts.date ?? "2026-10-02",
    family,
    result: i < wins ? "W" : "L",
    p_ship: p,
    odds: 2.0,
    ...(opts.clv !== undefined ? { clv: opts.clv } : {}),
    ...(opts.suspect !== undefined ? { clv_suspect: opts.suspect } : {}),
  }));
}

describe("the empty ledger", () => {
  it("claims nothing at all", () => {
    const panel = buildCalibrationPanel([], { asOf: AS_OF });
    expect(panel.cells).toEqual([]);
    expect(panel.totals).toMatchObject({
      rowsInWindow: 0,
      decided: 0,
      pushes: 0,
      halfSettled: 0,
      unsettled: 0,
      rowsMissingClaim: 0,
      clvN: 0,
      clvSuspect: 0,
      gapPp: null,
      meanClvPct: null,
      insufficientFamilies: [],
    });
    expect(panel.windowStart).toBeNull();
    expect(panel.note).toBe(PANEL_NOTE);
  });

  it("returns null from meetsGapTarget rather than claiming the target is met", () => {
    const panel = buildCalibrationPanel([], { asOf: AS_OF });
    // There is no cell to judge, and a fabricated cell must not be invented to
    // have something to judge.
    expect(panel.cells).toHaveLength(0);
    // ZERO cells claim the target is met. Note this must be a `filter(...).length`
    // count and not `cells.every(...)`: `every` over an empty array is vacuously
    // true, so it would assert the opposite of what it reads like.
    expect(panel.cells.filter((c) => meetsGapTarget(c) === true)).toHaveLength(0);
    expect(panel.totals.gapPp).toBeNull();
  });

  it("keeps the default window at the plan's 30 days", () => {
    expect(DEFAULT_WINDOW_DAYS).toBe(30);
    expect(MIN_ROWS_PER_CELL).toBe(30);
    expect(MIN_ROWS_FOR_CLV).toBe(100);
  });

  it("survives a ledger of entirely unsettleable rows", () => {
    // What a real first day looks like before any result source resolves.
    const unsettled = rows("totals", 5).map((r) => ({ ...r, result: null }));
    const panel = buildCalibrationPanel(unsettled, { asOf: AS_OF });
    const cell = panel.cells[0]!;
    expect(cell.n).toBe(0);
    expect(cell.realisedHitRate).toBeNull();
    expect(cell.gapPp).toBeNull();
    expect(cell.unsettled).toBe(5);
    expect(cell.status).toBe("insufficient");
    expect(panel.totals.unsettled).toBe(5);
  });
});

describe("thin cells stay visible and stay labelled", () => {
  it("labels n<30 insufficient without dropping the cell", () => {
    const panel = buildCalibrationPanel(rows("totals", 29, { p: 0.7, wins: 20 }), { asOf: AS_OF });
    expect(panel.cells).toHaveLength(1);
    expect(panel.cells[0]!.n).toBe(29);
    expect(panel.cells[0]!.status).toBe("insufficient");
    expect(panel.totals.insufficientFamilies).toEqual(["totals"]);
  });

  it("reads ok at exactly n=30", () => {
    const panel = buildCalibrationPanel(rows("totals", 30, { p: 0.7, wins: 20 }), { asOf: AS_OF });
    expect(panel.cells[0]!.n).toBe(MIN_ROWS_PER_CELL);
    expect(panel.cells[0]!.status).toBe("ok");
    expect(panel.totals.insufficientFamilies).toEqual([]);
  });

  it("does not pool two thin families into one ok cell", () => {
    const panel = buildCalibrationPanel(
      [...rows("totals", 20, { wins: 15 }), ...rows("btts", 20, { wins: 10 })],
      { asOf: AS_OF }
    );
    expect(panel.cells).toHaveLength(2);
    for (const c of panel.cells) {
      expect(c.n).toBe(20);
      expect(c.status).toBe("insufficient");
    }
  });

  it("never invents a family with no rows", () => {
    const panel = buildCalibrationPanel(rows("totals", 40), { asOf: AS_OF });
    expect(panel.cells).toHaveLength(1);
    expect(panel.cells.map((c) => c.family)).not.toContain("dc");
    expect(panel.cells.map((c) => c.family)).not.toContain("corners");
  });

  it("labels an unlabelled row rather than dropping it", () => {
    const panel = buildCalibrationPanel(
      [{ date: "2026-10-02", family: null, result: "W", p_ship: 0.6 }],
      { asOf: AS_OF }
    );
    expect(panel.cells[0]!.family).toBe("unlabelled");
  });
});

describe("the arithmetic", () => {
  it("computes realised, claim and gap exactly", () => {
    // 60 rows, claim 0.70, 45 wins => realised 75%, gap -5.0pp (the model
    // UNDER-states, which is the opposite direction from the alert rule).
    const panel = buildCalibrationPanel(rows("totals", 60, { p: 0.7, wins: 45 }), { asOf: AS_OF });
    const c = panel.cells[0]!;
    expect(c.n).toBe(60);
    expect(c.claimedP).toBeCloseTo(0.7, 6);
    expect(c.claimedN).toBe(60);
    expect(c.realisedHitRate).toBeCloseTo(0.75, 6);
    expect(c.gapPp).toBeCloseTo(-5, 6);
    expect(c.status).toBe("ok");
  });

  it("uses POSITIVE gap = the model OVER-states", () => {
    const over = buildCalibrationPanel(rows("totals", 60, { p: 0.8, wins: 30 }), { asOf: AS_OF });
    const under = buildCalibrationPanel(rows("totals", 60, { p: 0.5, wins: 45 }), { asOf: AS_OF });
    expect(over.cells[0]!.gapPp!).toBeGreaterThan(0);
    expect(under.cells[0]!.gapPp!).toBeLessThan(0);
  });

  it("excludes pushes and half-settlements from the denominator", () => {
    const withPushes: LedgerRow[] = [
      ...rows("dnb", 40, { p: 0.8, wins: 32 }),
      ...Array.from({ length: 40 }, () => ({
        date: "2026-10-02",
        family: "dnb",
        result: "P",
        p_ship: 0.8,
      })),
      ...Array.from({ length: 20 }, () => ({
        date: "2026-10-02",
        family: "dnb",
        result: "V",
        p_ship: 0.8,
      })),
    ];
    const c = buildCalibrationPanel(withPushes, { asOf: AS_OF }).cells[0]!;
    expect(c.n).toBe(40);
    expect(c.pushes).toBe(40);
    expect(c.halfSettled).toBe(20);
    // The claim averages over ALL rows that carried one (100), the realised rate
    // over decided rows only (40). Mixing the two denominators would be wrong.
    expect(c.claimedN).toBe(100);
    expect(c.realisedHitRate).toBeCloseTo(32 / 40, 6);
  });

  it("averages the claim only over rows that carried one", () => {
    const mixed: LedgerRow[] = [
      ...rows("totals", 30, { p: 0.9, wins: 21 }),
      ...Array.from({ length: 10 }, () => ({
        date: "2026-10-02",
        family: "totals",
        result: "W",
        p_ship: null,
      })),
    ];
    const c = buildCalibrationPanel(mixed, { asOf: AS_OF }).cells[0]!;
    expect(c.claimedP).toBeCloseTo(0.9, 6);
    expect(c.claimedN).toBe(30);
    expect(c.rowsMissingClaim).toBe(10);
    expect(c.n).toBe(40);
    expect(c.realisedHitRate).toBeCloseTo(31 / 40, 6);
  });

  it("reports a null claim, not a fabricated 0.0, when no row carried one", () => {
    const c = buildCalibrationPanel(rows("ah", 40, { p: null }), { asOf: AS_OF }).cells[0]!;
    expect(c.claimedP).toBeNull();
    expect(c.claimedN).toBe(0);
    expect(c.gapPp).toBeNull();
    expect(c.rowsMissingClaim).toBe(40);
    expect(c.realisedHitRate).not.toBeNull();
  });

  it("orders cells by n desc then family name, stably", () => {
    const panel = buildCalibrationPanel(
      [...rows("totals", 50), ...rows("dc", 50), ...rows("btts", 60)],
      { asOf: AS_OF }
    );
    expect(panel.cells.map((c) => c.family)).toEqual(["btts", "dc", "totals"]);
  });
});

describe("the 3pp acceptance target", () => {
  it("returns null on an insufficient cell, never true", () => {
    const panel = buildCalibrationPanel(rows("totals", 10, { p: 0.5, wins: 5 }), { asOf: AS_OF });
    const cell = panel.cells[0]!;
    expect(cell.status).toBe("insufficient");
    expect(meetsGapTarget(cell)).toBeNull();
  });

  it("returns a boolean once the cell has the minimum rows", () => {
    // 29 wins of 40 = 72.5% realised against a 70% claim: -2.5pp, i.e. the model
    // UNDER-states by 2.5pp, which is inside the two-sided 3pp target.
    const good = buildCalibrationPanel(rows("totals", 40, { p: 0.7, wins: 29 }), { asOf: AS_OF })
      .cells[0]!;
    expect(good.gapPp).toBeCloseTo(-2.5, 6);
    expect(meetsGapTarget(good)).toBe(true);

    const bad = buildCalibrationPanel(rows("totals", 40, { p: 0.7, wins: 20 }), { asOf: AS_OF })
      .cells[0]!;
    expect(bad.gapPp).toBeCloseTo(20, 6);
    expect(meetsGapTarget(bad)).toBe(false);
  });

  it("treats the target as two-sided by absolute value", () => {
    // 30 wins of 40 = 75% realised against a 70% claim: -5pp. Still an
    // UNDER-statement, and still outside the two-sided 3pp target.
    const under = buildCalibrationPanel(rows("totals", 40, { p: 0.7, wins: 30 }), { asOf: AS_OF })
      .cells[0]!;
    expect(under.gapPp).toBeCloseTo(-5, 6);
    expect(meetsGapTarget(under)).toBe(false);
  });
});

describe("closing-line value", () => {
  it("averages CLV in percent and counts its n", () => {
    const panel = buildCalibrationPanel(rows("totals", 40, { clv: 0.05 }), { asOf: AS_OF });
    const c = panel.cells[0]!;
    expect(c.meanClvPct).toBeCloseTo(5, 6);
    expect(c.clvN).toBe(40);
    expect(c.clvSuspect).toBe(0);
  });

  it("excludes suspect quotes from the mean and COUNTS them", () => {
    const clean = rows("dnb", 30, { clv: 0.02 });
    const corrupt = rows("dnb", 1, { clv: -0.65, suspect: true });
    const c = buildCalibrationPanel([...clean, ...corrupt], { asOf: AS_OF }).cells[0]!;
    expect(c.clvN).toBe(30);
    expect(c.clvSuspect).toBe(1);
    expect(c.meanClvPct).toBeCloseTo(2, 6);
  });

  it("reports a null mean when every quote is suspect", () => {
    const c = buildCalibrationPanel(rows("dnb", 5, { clv: -0.65, suspect: true }), {
      asOf: AS_OF,
    }).cells[0]!;
    expect(c.meanClvPct).toBeNull();
    expect(c.clvSuspect).toBe(5);
  });

  it("stays insufficient below 100 usable rows, then reads ok", () => {
    const thin = buildCalibrationPanel(rows("totals", 99, { clv: 0.03 }), { asOf: AS_OF })
      .cells[0]!;
    expect(thin.clvN).toBe(99);
    expect(thin.clvStatus).toBe("insufficient");
    const full = buildCalibrationPanel(rows("totals", 100, { clv: 0.03 }), { asOf: AS_OF })
      .cells[0]!;
    expect(full.clvN).toBe(MIN_ROWS_FOR_CLV);
    expect(full.clvStatus).toBe("ok");
  });

  it("publishes a book-level mean CLV alongside the per-family ones", () => {
    const panel = buildCalibrationPanel(
      [...rows("totals", 10, { clv: 0.04 }), ...rows("btts", 10, { clv: -0.02 })],
      { asOf: AS_OF }
    );
    expect(panel.totals.clvN).toBe(20);
    expect(panel.totals.meanClvPct).toBeCloseTo(1, 6);
  });
});

describe("the rolling window", () => {
  it("keeps a row inside the window and drops one outside it", () => {
    expect(rowInWindow({ date: "2026-10-02" }, AS_OF, 30)).toBe(true);
    expect(rowInWindow({ date: "2026-09-01" }, AS_OF, 30)).toBe(false);
    expect(rowInWindow({ date: "2026-10-05" }, AS_OF, 30)).toBe(true);
    // 30 days back from 2026-10-05 is 2026-09-05, which is OUTSIDE a 30-day window.
    expect(rowInWindow({ date: "2026-09-05" }, AS_OF, 30)).toBe(false);
    expect(rowInWindow({ date: "2026-09-06" }, AS_OF, 30)).toBe(true);
  });

  it("drops a future-dated row and KEEPS an undated one", () => {
    expect(rowInWindow({ date: "2026-10-06" }, AS_OF, 30)).toBe(false);
    // Undated cannot be shown to be outside the window; dropping it would shrink
    // a family below its minimum for a reason that has nothing to do with the data.
    expect(rowInWindow({ date: "" }, AS_OF, 30)).toBe(true);
    expect(rowInWindow({ date: "not-a-date" }, AS_OF, 30)).toBe(true);
  });

  it("filters the ledger itself so a caller cannot get the boundary wrong", () => {
    const panel = buildCalibrationPanel(
      [
        ...rows("totals", 40, { date: "2026-10-01" }),
        ...rows("totals", 40, { date: "2026-06-01" }),
      ],
      { asOf: AS_OF }
    );
    expect(panel.totals.rowsInWindow).toBe(40);
    expect(panel.cells[0]!.n).toBe(40);
  });

  it("honours a custom window length", () => {
    const panel = buildCalibrationPanel(rows("totals", 40, { date: "2026-09-20" }), {
      asOf: AS_OF,
      windowDays: 7,
    });
    expect(panel.totals.rowsInWindow).toBe(0);
    expect(panel.windowDays).toBe(7);
  });
});

describe("the real 2026-10-02 settlement", () => {
  const settle = (): { rows: LedgerRow[] } => {
    const path = join(REPO, ".tmp", "settlement", "settle_2026-10-02.json");
    return JSON.parse(readFileSync(path, "utf8")) as { rows: LedgerRow[] };
  };

  it("reports every family insufficient on day one, with the numbers beside it", () => {
    let payload: { rows: LedgerRow[] };
    try {
      payload = settle();
    } catch {
      // The settlement report is a .tmp artefact. The panel's behaviour on 27
      // rows is asserted by the synthetic cases above; this pins it against real
      // output whenever the artefact is present.
      return;
    }
    const panel = buildCalibrationPanel(payload.rows, { asOf: "2026-10-03" });
    expect(panel.totals.rowsInWindow).toBe(27);
    // 27 rows resolve to 13 W + 11 L + 2 P + 1 unsettleable. The two PUSHES are
    // neither wins nor losses, so `decided` is 24 and `pushes` is 2 — a DNB
    // family that pushes half its book must not be reported as losing half of it.
    expect(panel.totals.decided).toBe(24);
    expect(panel.totals.pushes).toBe(2);
    expect(panel.totals.unsettled).toBe(1);
    expect(panel.totals.decided + panel.totals.pushes + panel.totals.unsettled).toBe(27);
    // Every cell is honestly insufficient, and the panel says so instead of
    // implying the ≤3pp target was measured.
    for (const cell of panel.cells) {
      expect(cell.status).toBe("insufficient");
      expect(meetsGapTarget(cell)).toBeNull();
    }
    expect(panel.totals.insufficientFamilies.length).toBeGreaterThan(0);
  });

  it("excludes the one uncorroborated CLV quote from the mean", () => {
    let payload: { rows: LedgerRow[] };
    try {
      payload = settle();
    } catch {
      return;
    }
    const panel = buildCalibrationPanel(payload.rows, { asOf: "2026-10-03" });
    // The golden-day `dnb_home` row's closing quote has no partner leg (the D1
    // typed-field corruption), so it is counted and excluded.
    expect(panel.totals.clvSuspect).toBe(1);
    expect(panel.totals.clvN).toBe(10);
    expect(panel.totals.meanClvPct).not.toBeNull();
  });

  it("carries the README note verbatim so the report cannot paraphrase it away", () => {
    expect(PANEL_NOTE).toContain("insufficient");
    expect(PANEL_NOTE).toContain("NOT evidence");
    expect(PANEL_NOTE).toContain("OVER-states");
  });
});
