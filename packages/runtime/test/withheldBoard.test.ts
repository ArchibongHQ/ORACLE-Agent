import { describe, expect, it } from "vitest";
import { withheldBoardView } from "../src/top39Pipeline.js";

/** [2026-10-25] A board-scope harness failure must still produce a document.
 *  `withheldBoardView` is what that document is rendered from: no picks, an
 *  explicit cause naming the failing checks, and every evidential field kept. */
describe("withheldBoardView", () => {
  const payload = {
    date: "2026-10-25",
    selectedTop39: [{ home: "A", away: "B" }],
    top39: [{ home: "A", away: "B" }],
    strengthIndex: [{ home: "A", away: "B" }],
    reserves: [{ home: "C", away: "D" }],
    rawFixtures: [{ home: "A", away: "B", detail: { odds: [1.9] } }],
    fixtureReports: [{ status: "SKIPPED" }],
    validationHarness: { verdict: "FAIL" },
    noBet: false,
  };

  it("drops every row, ranking and raw fixture (the gate's verdict wins)", () => {
    const view = withheldBoardView(payload, [
      { code: "V2-STATUS", detail: "fixtureReports (0) ≠ scraped fixtures (819)" },
    ]);
    expect(view.selectedTop39).toEqual([]);
    expect(view.top39).toEqual([]);
    expect(view.strengthIndex).toEqual([]);
    expect(view.reserves).toEqual([]);
    expect(view.rawFixtures).toEqual([]);
  });

  it("states the failure as the no-bet cause", () => {
    const view = withheldBoardView(payload, [
      { code: "V2-STATUS", detail: "fixtureReports (0) ≠ scraped fixtures (819)" },
      { code: "V1-TALLY" },
    ]);
    expect(view.noBet).toBe(true);
    expect(view.noBetCause).toContain("board withheld by the validation harness");
    expect(view.noBetCause).toContain("V2-STATUS, V1-TALLY");
    expect(view.noBetCause).toContain("fixtureReports (0) ≠ scraped fixtures (819)");
  });

  it("keeps the evidence a reader needs to diagnose it", () => {
    const view = withheldBoardView(payload, [{ code: "V2-STATUS" }]);
    expect(view.validationHarness).toEqual({ verdict: "FAIL" });
    expect(view.fixtureReports).toEqual([{ status: "SKIPPED" }]);
    expect(view.date).toBe("2026-10-25");
  });

  it("[2026-11-22] never carries the booked slips or their codes", () => {
    const withSlips = {
      ...payload,
      slipPolicy: { mode: "on", codes: [{ kind: "STATS_BEST", code: "Y780P4", legs: [] }] },
    };
    const view = withheldBoardView(withSlips, [{ code: "V-1-HFPTS" }]);
    expect(view).not.toHaveProperty("slipPolicy");
    expect(JSON.stringify(view)).not.toContain("Y780P4");
  });

  it("names the harness generically when a failure carries no code", () => {
    const view = withheldBoardView(payload, []);
    expect(view.noBetCause).toBe("board withheld by the validation harness");
  });
});
