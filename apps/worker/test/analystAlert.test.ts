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
const { alertAnalystOutage, alertEngineFallback, analystOutage, engineFallbackNote } = await import(
  "../src/analystAlert.js"
);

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

  it("blames the engine refill step, not the CLI, for a refilled-leg partial", async () => {
    write({
      analystStatus: "partial",
      warnings: ["analyst partial: 7 refilled leg(s) shipped without a Sonnet review"],
    });
    const send = vi.fn(async () => undefined);
    await alertAnalystOutage({ jsonPath: board, date: "2026-11-06", ...creds, send });
    const text = (send.mock.calls[0] as unknown as string[])[2] as string;
    expect(text).toContain("not the claude CLI");
    expect(text).not.toContain("Check the worker's claude CLI version");
  });

  it("sends the reason once, then dedupes the hourly retry", async () => {
    write({ analystStatus: "unavailable", warnings: [WHY] });
    const send = vi.fn(async () => undefined);
    expect(await alertAnalystOutage({ jsonPath: board, date: "2026-10-18", ...creds, send })).toBe(
      "sent"
    );
    expect(send).toHaveBeenCalledTimes(1);
    const text = (send.mock.calls[0] as unknown as string[])[2] as string;
    expect(text).toContain("Sonnet verifier review unavailable for 2026-10-18");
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

describe("alertEngineFallback — hfpts failed, the old engine decided (D7)", () => {
  const board = join(tmpdir(), `engine-fallback-alert-${process.pid}`, "board.json");
  const write = (engineMeta: unknown): void => {
    mkdirSync(dirname(board), { recursive: true });
    writeFileSync(board, JSON.stringify({ engineMeta }), "utf8");
  };
  const creds = { botToken: "t", chatId: "c" };
  const NOTE = "engine-fallback: hfpts timeout: no exit after 1500000ms — process tree killed";

  beforeEach(() => {
    mkdirSync(dirname(HEARTBEAT_FILE), { recursive: true });
    writeFileSync(HEARTBEAT_FILE, "{}", "utf8");
    vi.spyOn(process.stderr, "write").mockImplementation(() => true);
  });
  afterEach(() => {
    vi.restoreAllMocks();
    rmSync(dirname(board), { recursive: true, force: true });
  });

  it("reads the engine-fallback warning and ignores the analyst warnings (and vice versa)", () => {
    expect(engineFallbackNote({ warnings: ["x", NOTE] })).toBe(NOTE);
    expect(engineFallbackNote({ warnings: [WHY] })).toBeNull();
    expect(engineFallbackNote(null)).toBeNull();
    expect(analystOutage({ analystStatus: "on", warnings: [NOTE] })).toBeNull();
  });

  it("sends once per date, dedupes the hourly retry, alerts again the next day", async () => {
    write({ analystStatus: "on", warnings: [NOTE] });
    const send = vi.fn(async () => undefined);
    expect(await alertEngineFallback({ jsonPath: board, date: "2026-10-28", ...creds, send })).toBe(
      "sent"
    );
    const text = (send.mock.calls[0] as unknown as string[])[2] as string;
    expect(text).toContain("HFPTS engine failed for 2026-10-28");
    expect(text).toContain("hfpts timeout");
    expect(await alertEngineFallback({ jsonPath: board, date: "2026-10-28", ...creds, send })).toBe(
      "deduped"
    );
    expect(await alertEngineFallback({ jsonPath: board, date: "2026-10-29", ...creds, send })).toBe(
      "sent"
    );
    expect(send).toHaveBeenCalledTimes(2);
  });

  it("does not share the analyst alert's dedupe slot", async () => {
    write({ analystStatus: "unavailable", warnings: [WHY, NOTE] });
    const send = vi.fn(async () => undefined);
    expect(await alertAnalystOutage({ jsonPath: board, date: "2026-10-28", ...creds, send })).toBe(
      "sent"
    );
    expect(await alertEngineFallback({ jsonPath: board, date: "2026-10-28", ...creds, send })).toBe(
      "sent"
    );
  });

  it("sends nothing when hfpts decided, skips without credentials, never throws", async () => {
    const send = vi.fn(async () => {
      throw new Error("telegram down");
    });
    write({ analystStatus: "on", warnings: [] });
    expect(await alertEngineFallback({ jsonPath: board, date: "d", ...creds, send })).toBe("none");
    write({ analystStatus: "on", warnings: [NOTE] });
    expect(
      await alertEngineFallback({
        jsonPath: board,
        date: "d",
        botToken: undefined,
        chatId: undefined,
        send,
      })
    ).toBe("no-credentials");
    expect(send).not.toHaveBeenCalled();
    await expect(alertEngineFallback({ jsonPath: board, date: "d", ...creds, send })).resolves.toBe(
      "none"
    );
    expect(await alertEngineFallback({ jsonPath: undefined, date: "d", ...creds, send })).toBe(
      "none"
    );
  });
});

describe("verifier complete note", () => {
  const board = join(tmpdir(), `analyst-complete-${process.pid}`, "board.json");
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

  it("sends one note when a resumed run covered every leg, nothing otherwise", async () => {
    const send = vi.fn(async () => undefined);
    write({ analystStatus: "on", analystResumed: false, warnings: [] });
    expect(await alertAnalystOutage({ jsonPath: board, date: "2026-11-02", ...creds, send })).toBe(
      "none"
    );
    write({ analystStatus: "on", analystResumed: true, warnings: [] });
    expect(await alertAnalystOutage({ jsonPath: board, date: "2026-11-02", ...creds, send })).toBe(
      "sent"
    );
    expect((send.mock.calls[0] as unknown as string[])[2]).toContain("verifier complete");
    expect(await alertAnalystOutage({ jsonPath: board, date: "2026-11-02", ...creds, send })).toBe(
      "deduped"
    );
  });
});
