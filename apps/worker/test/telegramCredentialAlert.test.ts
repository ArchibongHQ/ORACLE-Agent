/** [2026-12-03..05 outage] A revoked Telegram token must PAGE, not whisper.
 *
 *  Three days of boards were lost while every send answered HTTP 401 and the only
 *  trace was a stderr line. These pin the recovery contract: a dead credential
 *  raises one loud, deduped alarm per board date; a healthy token and a network
 *  blip raise nothing (the retry lane owns the network); and the alarm itself can
 *  never throw into report delivery.
 *
 *  ./workerContext.js is mocked (it runs loadEnv()/buildConfig() at import time) and
 *  heartbeat writes land in the vitest-only file from vitest.config.ts, never the
 *  production heartbeat. */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/workerContext.js", () => ({ ROOT: "." }));

const { HEARTBEAT_FILE } = await import("../src/workerUtils.js");
const { alertTelegramCredentialFailure } = await import("../src/telegramCredentialAlert.js");

const DEAD = {
  ok: false,
  status: 401,
  description: "Unauthorized",
  credentialDead: true,
} as const;
const HEALTHY = { ok: true, status: 200, description: "", credentialDead: false } as const;
const DNS = {
  ok: false,
  status: 0,
  description: "getaddrinfo ENOTFOUND api.telegram.org",
  credentialDead: false,
} as const;

const heartbeat = (): Record<string, { date?: string; status?: number }> =>
  JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as Record<
    string,
    { date?: string; status?: number }
  >;

describe("alertTelegramCredentialFailure", () => {
  beforeEach(() => {
    mkdirSync(dirname(HEARTBEAT_FILE), { recursive: true });
    writeFileSync(HEARTBEAT_FILE, "{}", "utf8");
    vi.spyOn(process.stderr, "write").mockImplementation(() => true);
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("alarms once for a rejected token, records it, and says what to do", async () => {
    const fanOut = vi.fn(async () => undefined);
    const result = await alertTelegramCredentialFailure({
      date: "2026-12-03",
      botToken: "revoked",
      deps: { check: async () => DEAD, fanOut },
    });

    expect(result).toBe("alarm");
    const lines = (process.stderr.write as unknown as { mock: { calls: [string][] } }).mock.calls
      .map((c) => c[0])
      .join("");
    expect(lines).toContain("[DELIVERY BLOCKED]");
    expect(lines).toContain("HTTP 401 Unauthorized");
    expect(lines).toContain("TELEGRAM_BOT_TOKEN");
    expect(fanOut).toHaveBeenCalledTimes(1);
    expect(heartbeat().telegramCredentialAlarm).toMatchObject({ date: "2026-12-03", status: 401 });
  });

  it("never repeats the alarm for the same date", async () => {
    const fanOut = vi.fn(async () => undefined);
    const deps = { check: async () => DEAD, fanOut };
    await alertTelegramCredentialFailure({ date: "2026-12-03", botToken: "t", deps });
    await expect(
      alertTelegramCredentialFailure({ date: "2026-12-03", botToken: "t", deps })
    ).resolves.toBe("deduped");
    expect(fanOut).toHaveBeenCalledTimes(1);

    // the next morning is a new date again — a dead token cannot go quiet for long
    await expect(
      alertTelegramCredentialFailure({ date: "2026-12-04", botToken: "t", deps })
    ).resolves.toBe("alarm");
    expect(fanOut).toHaveBeenCalledTimes(2);
  });

  it("stays silent when the token is fine (the send failed for another reason)", async () => {
    const fanOut = vi.fn(async () => undefined);
    await expect(
      alertTelegramCredentialFailure({
        date: "2026-12-05",
        botToken: "t",
        deps: { check: async () => HEALTHY, fanOut },
      })
    ).resolves.toBe("healthy");
    expect(fanOut).not.toHaveBeenCalled();
    expect(heartbeat().telegramCredentialAlarm).toBeUndefined();
  });

  it("stays silent on a network failure — that is the retry lane's job, not a page", async () => {
    const fanOut = vi.fn(async () => undefined);
    await expect(
      alertTelegramCredentialFailure({
        date: "2026-12-05",
        botToken: "t",
        deps: { check: async () => DNS, fanOut },
      })
    ).resolves.toBe("inconclusive");
    expect(fanOut).not.toHaveBeenCalled();
  });

  it("is inconclusive without a token and never throws into delivery", async () => {
    await expect(
      alertTelegramCredentialFailure({ date: "2026-12-05", botToken: undefined })
    ).resolves.toBe("inconclusive");

    await expect(
      alertTelegramCredentialFailure({
        date: "2026-12-05",
        botToken: "t",
        deps: {
          check: async () => {
            throw new Error("boom");
          },
        },
      })
    ).resolves.toBe("inconclusive");

    // a failing fallback channel must not escape either
    await expect(
      alertTelegramCredentialFailure({
        date: "2026-12-06",
        botToken: "t",
        deps: {
          check: async () => DEAD,
          fanOut: async () => {
            throw new Error("slack down");
          },
        },
      })
    ).resolves.toBe("alarm");
  });
});
