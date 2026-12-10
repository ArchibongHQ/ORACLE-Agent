/** Telegram credential preflight — "is this bot token still valid?" in one call.
 *
 *  [2026-12-03..05 outage] The token in `.env` was revoked (BotFather issued a new
 *  one) and every send after 2026-12-02 returned `HTTP 401 Unauthorized`. The
 *  transport reported each failure correctly, but a failed board send only ever
 *  wrote a stderr line, so three days of boards were lost in silence — the alert
 *  channel WAS the broken channel.
 *
 *  This answers the one question that failure cannot: is the credential dead (the
 *  owner must rotate it) or is the network down (the retry lane will heal it)?
 *  Callers pair it with a once-per-day alarm so a dead token can never again be a
 *  log line nobody reads.
 *
 *  Never throws: a transport error comes back as `ok: false, status: 0`, which is
 *  deliberately NOT `credentialDead` — a DNS/TLS blip must not page the owner. */

export interface TelegramTokenHealth {
  /** getMe answered `{"ok":true}` — the token is live. */
  ok: boolean;
  /** HTTP status, or 0 when the request never got an answer. */
  status: number;
  /** Telegram's own description ("Unauthorized"), or the transport error text. */
  description: string;
  /** True ONLY for a definite credential rejection (401/403/404). */
  credentialDead: boolean;
}

const CREDENTIAL_DEAD_STATUSES: ReadonlySet<number> = new Set([401, 403, 404]);

export async function checkTelegramToken(
  botToken: string,
  opts: { timeoutMs?: number; fetchImpl?: typeof fetch } = {}
): Promise<TelegramTokenHealth> {
  if (!botToken) {
    return {
      ok: false,
      status: 0,
      description: "no bot token configured",
      credentialDead: false,
    };
  }
  const doFetch = opts.fetchImpl ?? fetch;
  try {
    const res = await doFetch(`https://api.telegram.org/bot${botToken}/getMe`, {
      method: "GET",
      signal: AbortSignal.timeout(opts.timeoutMs ?? 10_000),
    });
    const body = await res.text().catch(() => "");
    let ok = false;
    let description = body.slice(0, 200);
    try {
      const parsed = JSON.parse(body) as { ok?: unknown; description?: unknown };
      ok = parsed.ok === true;
      if (typeof parsed.description === "string") description = parsed.description;
    } catch {
      /* non-JSON body (proxy/portal page) — keep the raw slice */
    }
    return {
      ok,
      status: res.status,
      description,
      credentialDead: !ok && CREDENTIAL_DEAD_STATUSES.has(res.status),
    };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      description: err instanceof Error ? err.message : String(err),
      credentialDead: false,
    };
  }
}
