/** Shared Telegram fetch-response stubs.
 *
 *  [2026-11-14] A 2xx is only a delivery when the body is Telegram's
 *  `{"ok":true,…}` — the senders now read the body and require the verdict, so
 *  test mocks have to answer like the Bot API instead of a bare `{ ok: true }`.
 */

export interface MockTelegramResponse {
  ok: boolean;
  status: number;
  text(): Promise<string>;
  headers: { get(name: string): string | null };
}

/** A blessed Bot API response: HTTP 200 + `{"ok":true,"result":{"message_id":N}}`. */
export function telegramOk(messageId = 1): MockTelegramResponse {
  return {
    ok: true,
    status: 200,
    text: async () => JSON.stringify({ ok: true, result: { message_id: messageId } }),
    headers: { get: () => null },
  };
}

/** A 200 that is NOT Telegram — a captive portal / interception page. */
export function telegramIntercept(body = "<html>Sign in to continue</html>"): MockTelegramResponse {
  return {
    ok: true,
    status: 200,
    text: async () => body,
    headers: { get: () => null },
  };
}

/** Telegram's own refusal carried on a 2xx (e.g. chat not found). */
export function telegramRefusal(
  description = "Bad Request: chat not found",
  errorCode = 400
): MockTelegramResponse {
  return {
    ok: false,
    status: 200,
    text: async () => JSON.stringify({ ok: false, error_code: errorCode, description }),
    headers: { get: () => null },
  };
}
