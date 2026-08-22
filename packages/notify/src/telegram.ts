/** Telegram push notifier — zero-dep (fetch to the Bot API, https.request fallback). */
import { createHash } from "node:crypto";
import { request as httpsRequest } from "node:https";
import { isRetriableNetworkError, withRetry } from "@oracle/engine";
import type { BatchSummary, Notifier } from "./types.js";
import { formatSummaryText } from "./types.js";

/** Minimal { ok, status, text() } shape so the notify() logic is transport-agnostic. */
interface SendResponse {
  ok: boolean;
  status: number;
  text(): Promise<string>;
}

/** Telegram's sendMessage hard limit is 4096 characters. The oracle-bet-candidates
 *  summary (Top-39 + Top-5 Bankers) can exceed it — observed 2026-08-16:
 *  "Bad Request: message is too long". Truncate to the hard limit, cutting at a
 *  newline boundary when possible so the visible text stays clean. */
const TELEGRAM_MESSAGE_LIMIT = 4096;
function truncateMessage(text: string): string {
  if (text.length <= TELEGRAM_MESSAGE_LIMIT) return text;
  const cut = text.slice(0, TELEGRAM_MESSAGE_LIMIT);
  const lastNewline = cut.lastIndexOf("\n");
  const end = lastNewline > TELEGRAM_MESSAGE_LIMIT * 0.7 ? lastNewline : TELEGRAM_MESSAGE_LIMIT;
  return `${cut.slice(0, end)}\n… (message truncated)`;
}

export class TelegramNotifier implements Notifier {
  name = "telegram";
  constructor(
    private botToken: string,
    private chatId: string
  ) {}

  /** [Audit 2026] Idempotency guard: withRetry re-POSTs after transport timeouts,
   *  but the first attempt may have actually been delivered ("timeout but sent").
   *  Dedupe by content hash + chatId so a retried send never double-posts.
   *  - recentSends: key -> last successful send time; identical content inside
   *    the TTL window is skipped entirely.
   *  - inflight: concurrent identical sends share one promise instead of racing. */
  private static readonly DEDUPE_TTL_MS = 10 * 60_000;
  private readonly recentSends = new Map<string, number>();
  private readonly inflight = new Map<string, Promise<void>>();

  private dedupeKey(text: string): string {
    return createHash("sha256")
      .update(`${this.chatId}
${text}`)
      .digest("hex");
  }

  private pruneRecent(now: number): void {
    for (const [k, t] of this.recentSends) {
      if (now - t > TelegramNotifier.DEDUPE_TTL_MS) this.recentSends.delete(k);
    }
  }

  /** POST a JSON body to the Bot API. Tries undici `fetch` first; on a transport-level
   *  failure ("fetch failed" — thrown by fetch before any HTTP response, typically an
   *  undici DNS/TLS/IPv6 quirk that doesn't affect Node's OpenSSL https stack — seen in
   *  the Servy service context), falls back to node:https.request which uses a different
   *  network path. HTTP status errors (4xx/5xx) are NOT retried here — they return a
   *  response so the caller's Markdown-fallback logic still runs.
   *
   *  [PR-10] The fetch->https fallback alone doesn't help a host-wide intermittent-DNS
   *  blip (both transports resolve the same hostname) — wrap the whole attempt in the
   *  generalized withRetry so a transient ENOTFOUND gets a couple of delayed retries
   *  before giving up, instead of failing on the first blip. */
  private post(url: string, body: string): Promise<SendResponse> {
    return withRetry(
      () => this.attemptPost(url, body),
      2,
      (attempt) => 1_000 * 2 ** attempt,
      isRetriableNetworkError
    );
  }

  private async attemptPost(url: string, body: string): Promise<SendResponse> {
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body,
        signal: AbortSignal.timeout(20_000),
      });
      return { ok: res.ok, status: res.status, text: () => res.text() };
    } catch {
      // fetch threw (transport error, not an HTTP status) — retry via node:https.
      return this.postViaHttps(url, body);
    }
  }

  /** node:https.request fallback — bypasses undici entirely. */
  private postViaHttps(url: string, body: string): Promise<SendResponse> {
    return new Promise<SendResponse>((resolve, reject) => {
      const req = httpsRequest(
        url,
        {
          method: "POST",
          headers: {
            "content-type": "application/json",
            "content-length": Buffer.byteLength(body),
          },
          timeout: 20_000,
        },
        (res) => {
          let data = "";
          res.on("data", (c) => {
            data += c;
          });
          res.on("end", () => {
            const status = res.statusCode ?? 0;
            resolve({
              ok: status >= 200 && status < 300,
              status,
              text: () => Promise.resolve(data),
            });
          });
        }
      );
      req.on("error", reject);
      req.on("timeout", () => req.destroy(new Error("https.request timed out")));
      req.write(body);
      req.end();
    });
  }

  async notify(summary: BatchSummary): Promise<void> {
    const url = `https://api.telegram.org/bot${this.botToken}/sendMessage`;
    const text = truncateMessage(formatSummaryText(summary));

    // [Audit 2026] dedupe: skip if this exact message already went out recently,
    // and coalesce concurrent duplicates onto one in-flight send.
    const now = Date.now();
    this.pruneRecent(now);
    const key = this.dedupeKey(text);
    const lastSent = this.recentSends.get(key);
    if (lastSent !== undefined) return;
    const pending = this.inflight.get(key);
    if (pending) return pending;

    const run = this.sendNotify(url, text).then(() => {
      this.recentSends.set(key, Date.now());
    });
    this.inflight.set(key, run);
    try {
      await run;
    } finally {
      this.inflight.delete(key);
    }
  }

  private async sendNotify(url: string, text: string): Promise<void> {
    const send = (useMarkdown: boolean): Promise<SendResponse> =>
      this.post(
        url,
        JSON.stringify({
          chat_id: this.chatId,
          text,
          ...(useMarkdown ? { parse_mode: "Markdown" } : {}),
          disable_web_page_preview: true,
        })
      );
    for (let attempt = 0; attempt < 2; attempt++) {
      const res = await send(true);
      if (res.ok) return;
      const errBody = await res.text().catch(() => "");
      // Telegram rejects malformed Markdown (an unbalanced _ * [ ` from dynamic
      // content like team names, error strings, or file paths) with HTTP 400
      // "can't parse entities". Resend once as plain text so the message — often
      // an operational alert we can't afford to drop — still gets through.
      if (res.status === 400 && /can't parse entities/i.test(errBody)) {
        const plain = await send(false);
        if (plain.ok) return;
        const pBody = await plain.text().catch(() => "");
        throw new Error(
          `Telegram sendMessage failed (plain-text retry): HTTP ${plain.status}${pBody ? ` — ${pBody.slice(0, 200)}` : ""}`
        );
      }
      if (attempt === 1) {
        throw new Error(
          `Telegram sendMessage failed: HTTP ${res.status}${errBody ? ` — ${errBody.slice(0, 200)}` : ""}`
        );
      }
      await new Promise((r) => setTimeout(r, 3_000));
    }
  }
}
