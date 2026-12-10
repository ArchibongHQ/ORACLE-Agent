import { describe, expect, it, vi } from "vitest";
import {
  deliverResultsBoard,
  type ResultsBoardDeps,
  resultsBoardCaption,
  resultsBoardPaths,
  resultsBoardPython,
} from "../src/resultsBoard.js";

const OPTS = { date: "2026-12-05", root: "C:/repo", token: "t", chatId: "c" };

const COUNTS = {
  slips: 18,
  slips_won: 3,
  slips_lost: 12,
  slips_pending: 3,
  fixtures: 214,
  legs: 348,
  won: 291,
  lost: 51,
  push: 4,
  pending: 2,
  decided: 342,
  hit_pct: 85.1,
  roi_pct: -3.4,
};

function deps(over: Partial<ResultsBoardDeps> = {}): ResultsBoardDeps {
  const existing = new Set<string>();
  return {
    build: vi.fn(async () => 0),
    render: vi.fn(async (_j: string, out: string) => {
      existing.add(out);
      return 0;
    }),
    send: vi.fn(async () => true),
    exists: (p: string) => existing.has(p) || p.endsWith("results_board_2026-12-05.json"),
    readJson: () => ({ counts: COUNTS }),
    ...over,
  };
}

describe("deliverResultsBoard (evening settlement board)", () => {
  it("grades, renders and sends in its own ledger slot", async () => {
    const d = deps();
    const r = await deliverResultsBoard(OPTS, d);
    expect(r.status).toBe("delivered");
    expect(d.build).toHaveBeenCalledWith(
      "2026-12-05",
      expect.stringContaining("results_board_"),
      "C:/repo"
    );
    const { html } = resultsBoardPaths(OPTS.root, OPTS.date);
    expect(d.send).toHaveBeenCalledWith(
      "t",
      "c",
      html,
      expect.stringContaining("3 won, 12 lost, 3 still open"),
      expect.objectContaining({
        deliveryDate: "2026-12-05",
        ledgerRoot: "C:/repo",
        ledgerKind: "board3",
        forceRedelivery: false,
      })
    );
  });

  it("grades before it sends — a builder failure never posts a stale board", async () => {
    const d = deps({ build: vi.fn(async () => 1) });
    const r = await deliverResultsBoard(OPTS, d);
    expect(r.status).toBe("failed");
    expect(d.render).not.toHaveBeenCalled();
    expect(d.send).not.toHaveBeenCalled();
  });

  it("can grade what is already on disk without refetching", async () => {
    const d = deps();
    await deliverResultsBoard({ ...OPTS, noFetch: true }, d);
    expect(d.build).not.toHaveBeenCalled();
    expect(d.send).toHaveBeenCalled();
  });

  it("skips a day with nothing to settle and never renders or sends it", async () => {
    const d = deps({ readJson: () => ({ counts: { legs: 0 } }) });
    expect((await deliverResultsBoard(OPTS, d)).status).toBe("skipped");
    expect(d.render).not.toHaveBeenCalled();
    expect(d.send).not.toHaveBeenCalled();
  });

  it("treats renderer exit 2 as 'nothing to settle', not as a failure", async () => {
    const d = deps({ render: vi.fn(async () => 2) });
    expect((await deliverResultsBoard(OPTS, d)).status).toBe("skipped");
    expect(d.send).not.toHaveBeenCalled();
  });

  it("reports a failed render, a Telegram refusal and a thrown error as failed", async () => {
    expect((await deliverResultsBoard(OPTS, deps({ render: vi.fn(async () => 1) }))).status).toBe(
      "failed"
    );
    expect((await deliverResultsBoard(OPTS, deps({ send: vi.fn(async () => false) }))).status).toBe(
      "failed"
    );
    const boom = deps({
      build: vi.fn(async () => {
        throw new Error("boom");
      }),
    });
    expect(await deliverResultsBoard(OPTS, boom)).toEqual({ status: "failed", detail: "boom" });
  });

  it("passes a forced re-delivery and its reason through to the ledger", async () => {
    const d = deps();
    await deliverResultsBoard(
      { ...OPTS, forceRedelivery: true, redeliveryReason: "late scores" },
      d
    );
    expect((d.send as ReturnType<typeof vi.fn>).mock.calls[0][4]).toMatchObject({
      forceRedelivery: true,
      redeliveryReason: "late scores",
      ledgerKind: "board3",
    });
  });

  it("caption names the pending legs and stays inside Telegram's 1024-character limit", () => {
    const caption = resultsBoardCaption("2026-12-05", COUNTS);
    expect(caption).toContain("85.1% hit");
    expect(caption).toContain("2 leg(s) had no final score");
    expect(resultsBoardCaption("2026-12-05", { ...COUNTS, pending: 0 })).not.toContain(
      "no final score"
    );
    expect(
      resultsBoardCaption("2026-12-05", { legs: 999_999, pending: 999_999 }).length
    ).toBeLessThan(1024);
  });
});

describe("resultsBoardPython", () => {
  it("honours ORACLE_PYTHON, else uses the resolved absolute interpreter", () => {
    expect(resultsBoardPython({ ORACLE_PYTHON: "C:/py/python.exe" })).toBe("C:/py/python.exe");
    expect(resultsBoardPython({})).toBeTruthy();
  });
});
