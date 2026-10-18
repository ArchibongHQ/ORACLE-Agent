/** [2026-10-18] Telegram alert when the Opus review ships short.
 *
 *  Opus was silently "unavailable" 2026-10-16..18 (claude CLI too old for Opus 5.5);
 *  the only trace was a banner inside the report. These pin: what counts as an
 *  outage, that the owner is told once per (date, status), and that an alert
 *  problem can never throw into report delivery.
 *
 *  ./workerContext.js is mocked (same reasoning as workerUtils.test.ts): the real
 *  module runs loadEnv()/buildConfig() at import time. Heartbeat writes land in
 *  the vitest-only file set by vitest.config.ts, never the production heartbeat. */
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/workerContext.js", () => ({ ROOT: "." }));

const { HEARTBEAT_FILE } = await import("../src/workerUtils.js");
const { alertAnalystOutage, analystOutage } = await import("../src/analystAlert.js");

const WHY =
  "analyst unavailable: reviewed 0 of 36 legs (API Error: 400 version 2.1.280 or newer is required)";

describe("analystOutage — what counts as a short Opus review", () => {
  it("reads the engine's own warning line", () => {
    expect(
      analystOutage({ analystStatus: "unavailable", warnings: ["webGateBlocked: x", WHY] })
    ).toEqual({
      status: "unavailable",
      note: WHY,
    });
    const part = "analyst partial: reviewed 8 of 9 legs (claude CLI timed out after 90s)";
    expect(analystOutage({ analystStatus: "partial", warnings: [part] })).toEqual({
      status: "partial",
      note: part,
    });
  });

  it("falls back to the bare status for an engine build without the warning line", () => {
    expect(analystOutage({ analystStatus: "unavailable", warnings: [] })?.status).toBe(
      "unavailable"
    );
  });

  it("is silent for a complete, off or replayed review and for junk", () => {
    for (const s of ["on", "off", "replay"])
      expect(analystOutage({ analystStatus: s, warnings: [] })).toBeNull();
    for (const bad of [null, undefined, 3, "x", {}, { warnings: "analyst unavailable: x" }]) {
      expect(analystOutage(bad)).toBeNull();
    }
  });
});

describe("alertAnalystOutage — once per (date, status), never throws", () => {
  const board = join(tmpdir(), `analyst-alert-${process.pid}`, "board.json");
  const write = (engineMeta: unknown): void => {
    mkdirSync(dirname(board), { recursive: true });
    writeFileSync(board, JSON.stringify({ engineMeta }), "utf8");
  };
  const creds = { botToken: "t", chatId: "c" };

  beforeEach(() => {
    mkdirSync(dirname(HEARTBEAT_FILE), { recursive: true });
    writeFileSync(HEARTBEAT_FILE, "{}", "utf8");
    vi.spyOn(process.stderr, "write").mockImplementation(() => true);
  });
  afterEach(() => {
    vi.restoreAllMocks();
    rmSync(dirname(board), { recursive: true, force: true });
  });

  it("sends the reason once, then dedupes the hourly retry", async () => {
    write({ analystStatus: "unavailable", warnings: [WHY] });
    const send = vi.fn(async () => undefined);
    expect(await alertAnalystOutage({ jsonPath: board, date: "2026-10-18", ...creds, send })).toBe(
      "sent"
    );
    expect(send).toHaveBeenCalledTimes(1);
    const text = (send.mock.calls[0] as unknown as string[])[2] as string;
    expect(text).toContain("Opus review unavailable for 2026-10-18");
    expect(text).toContain("version 2.1.280 or newer is required");

    expect(await alertAnalystOutage({ jsonPath: board, date: "2026-10-18", ...creds, send })).toBe(
      "deduped"
    );
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("alerts again for a new day or a changed status", async () => {
    write({ analystStatus: "unavailable", warnings: [WHY] });
    const send = vi.fn(async () => undefined);
    await alertAnalystOutage({ jsonPath: board, date: "2026-10-18", ...creds, send });
    expect(await alertAnalystOutage({ jsonPath: board, date: "2026-10-19", ...creds, send })).toBe(
      "sent"
    );
    write({ analystStatus: "partial", warnings: ["analyst partial: reviewed 8 of 9 legs"] });
    expect(await alertAnalystOutage({ jsonPath: board, date: "2026-10-19", ...creds, send })).toBe(
      "sent"
    );
    expect(send).toHaveBeenCalledTimes(3);
  });

  it("sends nothing for a complete review, and does not call out without credentials", async () => {
    const send = vi.fn(async () => undefined);
    write({ analystStatus: "on", warnings: [] });
    expect(await alertAnalystOutage({ jsonPath: board, date: "2026-10-18", ...creds, send })).toBe(
      "none"
    );
    write({ analystStatus: "unavailable", warnings: [WHY] });
    expect(
      await alertAnalystOutage({
        jsonPath: board,
        date: "2026-10-18",
        botToken: undefined,
        chatId: undefined,
        send,
      })
    ).toBe("no-credentials");
    expect(send).not.toHaveBeenCalled();
  });

  it("swallows a missing board, bad JSON and a throwing sender", async () => {
    const send = vi.fn(async () => {
      throw new Error("telegram down");
    });
    expect(await alertAnalystOutage({ jsonPath: undefined, date: "d", ...creds, send })).toBe(
      "none"
    );
    expect(
      await alertAnalystOutage({
        jsonPath: join(tmpdir(), "no-such-board.json"),
        date: "d",
        ...creds,
        send,
      })
    ).toBe("none");
    mkdirSync(dirname(board), { recursive: true });
    writeFileSync(board, "{not json", "utf8");
    expect(await alertAnalystOutage({ jsonPath: board, date: "d", ...creds, send })).toBe("none");
    write({ analystStatus: "unavailable", warnings: [WHY] });
    await expect(alertAnalystOutage({ jsonPath: board, date: "d", ...creds, send })).resolves.toBe(
      "none"
    );
  });
});
