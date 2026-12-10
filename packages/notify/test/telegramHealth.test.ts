/** [2026-12-03..05 outage] The preflight that separates "the token was revoked"
 *  from "the network blinked".
 *
 *  2026-12-02 was the last board that reached the chat: the token in .env was
 *  revoked the next day and every send after it answered HTTP 401. Nothing asked
 *  getMe, so three days went by as a quiet stderr line. These pin the verdicts
 *  the alarm depends on — including the ones that must NOT page anyone.
 */
import { describe, expect, it, vi } from "vitest";
import { checkTelegramToken } from "../src/telegramHealth.js";

const jsonResponse = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });

describe("checkTelegramToken", () => {
  it("passes a live token", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, { ok: true, result: { id: 1 } }));
    await expect(checkTelegramToken("live", { fetchImpl })).resolves.toEqual({
      ok: true,
      status: 200,
      description: JSON.stringify({ ok: true, result: { id: 1 } }),
      credentialDead: false,
    });
  });

  it("flags a 401 as a dead credential and keeps Telegram's own wording", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(401, { ok: false, error_code: 401, description: "Unauthorized" })
    );
    const health = await checkTelegramToken("revoked", { fetchImpl });
    expect(health.ok).toBe(false);
    expect(health.status).toBe(401);
    expect(health.description).toBe("Unauthorized");
    expect(health.credentialDead).toBe(true);
  });

  it("treats 403 and 404 as dead too", async () => {
    for (const status of [403, 404]) {
      const fetchImpl = vi.fn(async () => jsonResponse(status, { ok: false }));
      expect((await checkTelegramToken("t", { fetchImpl })).credentialDead).toBe(true);
    }
  });

  it("does NOT blame the credential for a transport failure", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new Error("getaddrinfo ENOTFOUND api.telegram.org");
    });
    const health = await checkTelegramToken("t", { fetchImpl });
    expect(health).toEqual({
      ok: false,
      status: 0,
      description: "getaddrinfo ENOTFOUND api.telegram.org",
      credentialDead: false,
    });
  });

  it("does NOT blame the credential for a 200 that is not Telegram (portal/proxy page)", async () => {
    const fetchImpl = vi.fn(async () => new Response("<html>login</html>", { status: 200 }));
    const health = await checkTelegramToken("t", { fetchImpl });
    expect(health.ok).toBe(false);
    expect(health.credentialDead).toBe(false);
  });

  it("never calls the API without a token", async () => {
    const fetchImpl = vi.fn();
    const health = await checkTelegramToken("", { fetchImpl });
    expect(fetchImpl).not.toHaveBeenCalled();
    expect(health.credentialDead).toBe(false);
  });
});
