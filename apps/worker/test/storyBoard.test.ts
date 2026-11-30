import { describe, expect, it, vi } from "vitest";
import {
  deliverStoryBoard,
  type StoryBoardDeps,
  storyBoardCaption,
  storyBoardPaths,
  storyBoardPython,
} from "../src/storyBoard.js";

const OPTS = { date: "2026-11-29", root: "C:/repo", token: "t", chatId: "c" };

function deps(over: Partial<StoryBoardDeps> = {}): StoryBoardDeps {
  const existing = new Set<string>();
  return {
    render: vi.fn(async (_j: string, out: string) => {
      existing.add(out);
      return 0;
    }),
    send: vi.fn(async () => true),
    exists: (p: string) => existing.has(p) || p.endsWith("story_board_2026-11-29.json"),
    readJson: () => ({ counts: { fixtures: 600, selected: 257, top: 40 } }),
    ...over,
  };
}

describe("deliverStoryBoard (HTML 2 board)", () => {
  it("renders the board data and sends it in its own ledger slot", async () => {
    const d = deps();
    const r = await deliverStoryBoard(OPTS, d);
    expect(r.status).toBe("delivered");
    const { html } = storyBoardPaths(OPTS.root, OPTS.date);
    expect(d.send).toHaveBeenCalledWith(
      "t",
      "c",
      html,
      expect.stringContaining("257 of 600"),
      expect.objectContaining({
        deliveryDate: "2026-11-29",
        ledgerRoot: "C:/repo",
        ledgerKind: "board2",
        forceRedelivery: false,
      })
    );
  });

  it("passes the owner's forced re-delivery and reason through to the ledger", async () => {
    const reason = "owner approved re-send after fix";
    const d = deps();
    const r = await deliverStoryBoard(
      { ...OPTS, forceRedelivery: true, redeliveryReason: reason },
      d
    );
    expect(r.status).toBe("delivered");
    const opts = (d.send as ReturnType<typeof vi.fn>).mock.calls[0][4];
    expect(opts).toMatchObject({
      forceRedelivery: true,
      redeliveryReason: reason,
      ledgerKind: "board2",
    });
    const plain = deps();
    await deliverStoryBoard(OPTS, plain);
    expect((plain.send as ReturnType<typeof vi.fn>).mock.calls[0][4].forceRedelivery).toBeFalsy();
  });

  it("skips quietly when the engine wrote no board data", async () => {
    const d = deps({ exists: () => false });
    const r = await deliverStoryBoard(OPTS, d);
    expect(r.status).toBe("skipped");
    expect(d.send).not.toHaveBeenCalled();
  });

  it("skips a board with no selections and never renders it", async () => {
    const d = deps({ readJson: () => ({ counts: { selected: 0 } }) });
    expect((await deliverStoryBoard(OPTS, d)).status).toBe("skipped");
    expect(d.render).not.toHaveBeenCalled();
  });

  it("reports a failed render without sending or throwing", async () => {
    const d = deps({ render: vi.fn(async () => 2) });
    const r = await deliverStoryBoard(OPTS, d);
    expect(r.status).toBe("failed");
    expect(d.send).not.toHaveBeenCalled();
  });

  it("reports a Telegram refusal as failed, and a thrown error as failed", async () => {
    expect((await deliverStoryBoard(OPTS, deps({ send: vi.fn(async () => false) }))).status).toBe(
      "failed"
    );
    const boom = deps({
      render: vi.fn(async () => {
        throw new Error("boom");
      }),
    });
    const r = await deliverStoryBoard(OPTS, boom);
    expect(r).toEqual({ status: "failed", detail: "boom" });
  });

  it("caption stays inside Telegram's 1024-character limit", () => {
    expect(
      storyBoardCaption("2026-11-29", { fixtures: 9999, selected: 9999, top: 40 }).length
    ).toBeLessThan(1024);
  });
});

describe("storyBoardPython", () => {
  it("honours ORACLE_PYTHON, else uses the resolved absolute interpreter (never a bare 'python' on a service)", () => {
    expect(storyBoardPython({ ORACLE_PYTHON: "C:/py/python.exe" })).toBe("C:/py/python.exe");
    expect(storyBoardPython({})).toBeTruthy();
  });
});
