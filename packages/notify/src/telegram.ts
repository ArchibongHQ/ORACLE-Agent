/** Telegram push notifier — zero-dep (fetch to the Bot API, https.request fallback). */
import { createHash } from "node:crypto";
import { request as httpsRequest } from "node:https";
import { isRetriableNetworkError, withRetry } from "@oracle/engine";
import {
  alreadyDelivered,
  type DeliveryRecord,
  hashContent,
  ledgerPath,
  recordDelivery,
} from "./deliveryLedger.js";
import {
  classifyStatusOutcome,
  defaultSleep,
  retryDelayMs,
  TG_MAX_ATTEMPTS,
} from "./telegramRetryPolicy.js";
import type { BatchSummary, Notifier } from "./types.js";
import { formatSummaryText } from "./types.js";

/** Minimal { ok, status, text() } shape so the notify() logic is transport-agnostic. */
interface SendResponse {
  ok: boolean;
  status: number;
  text(): Promise<string>;
  /** [TODO-15] Present when the transport exposes response headers (both fetch
   *  and the node:https fallback do) so a 429's Retry-After can be honoured. */
  headers?: { get(name: string): string | null };
}

/** [TODO-15] Thrown when Telegram answers 429 — carries the server's own
 *  Retry-After so the caller waits exactly as long as it was told to
 *  (core.telegram.org/bots/faq: ~1 msg/s per chat, ~20/min per group). */
class TelegramThrottleError extends Error {
  constructor(
    message: string,
    readonly retryAfterMs: number | undefined
  ) {
    super(message);
    this.name = "TelegramThrottleError";
  }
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
      return {
        ok: res.ok,
        status: res.status,
        text: () => res.text(),
        // [TODO-15] surface Retry-After so a 429 throttle is honoured. Read
        // defensively: a mocked/partial transport may omit headers entirely.
        headers: { get: (name: string) => res.headers?.get(name) ?? null },
      };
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
              // [TODO-15] node:https headers arrive as string | string[].
              headers: {
                get: (name: string) => {
                  const raw = res.headers[name.toLowerCase()];
                  if (raw === undefined) return null;
                  return Array.isArray(raw) ? (raw[0] ?? null) : raw;
                },
              },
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

    // [audit F-G] The booking-code text is a report delivery, not a reply:
    // consult the persistent ledger (date + content hash) so a restarted
    // worker cannot re-send today's codes. Summaries without codes
    // (alerts, prompts, replies) always send.
    let textRecord: Pick<DeliveryRecord, "date" | "kind" | "contentHash"> | null = null;
    let textLedger = "";
    if (summary.bookingCode || summary.bookingCodes?.length) {
      textLedger = ledgerPath(process.cwd());
      textRecord = { date: summary.date, kind: "text", contentHash: hashContent(text) };
      if (alreadyDelivered(textLedger, textRecord)) {
        process.stdout.write(
          `[notify] text with booking code(s) already delivered for ${summary.date} — skipped\n`
        );
        return;
      }
    }

    const run = this.sendNotify(url, text).then((messageId) => {
      this.recentSends.set(key, Date.now());
      // [2026-11-14] Quote the message Telegram actually created. A bare
      // "delivered" log was what let a non-Telegram 2xx pass as proof.
      process.stdout.write(
        `[notify] telegram text delivered${messageId !== undefined ? ` (message ${messageId})` : ""}\n`
      );
      // [audit F-G] Persistent date-scoped guard for the report deliverable
      // (booking-code text). Replies/alerts carry no codes and always send;
      // the code-carrying text is refused across restarts like documents.
      if (textRecord) {
        try {
          recordDelivery(textLedger, {
            ...textRecord,
            subject: "text",
            byteLength: Buffer.byteLength(text, "utf8"),
            at: new Date().toISOString(),
            ...(messageId !== undefined ? { telegramMessageId: messageId } : {}),
          } satisfies DeliveryRecord);
        } catch {
          /* ledger must never fail a delivered message */
        }
      }
    });
    this.inflight.set(key, run);
    try {
      await run;
    } finally {
      this.inflight.delete(key);
    }
  }

  private async sendNotify(url: string, text: string): Promise<number | undefined> {
    // [TODO-15] A 429 is a throttle, not a failure: honour Telegram's Retry-After
    // and re-send, bounded by TG_MAX_ATTEMPTS. Before this a throttled summary
    // (several picks in one run, or a poller sharing the chat) was simply lost.
    for (let throttle = 0; ; throttle++) {
      try {
        return await this.sendOnce(url, text);
      } catch (err) {
        if (!(err instanceof TelegramThrottleError)) throw err;
        if (throttle === TG_MAX_ATTEMPTS - 1) {
          throw new Error(
            `${err.message} (throttled: gave up after ${TG_MAX_ATTEMPTS} attempts honouring Retry-After)`
          );
        }
        await defaultSleep(retryDelayMs(throttle, err.retryAfterMs));
      }
    }
  }

  /** One send: Markdown attempt, plain-text 400 "can't parse entities" fallback.
   *  Returns Telegram's `result.message_id` (undefined when the API did not name
   *  one). Throws TelegramThrottleError on 429 so sendNotify can wait and retry.
   *
   *  [2026-11-14] A 2xx is no longer accepted on `res.ok`: the body is read and
   *  must carry Telegram's `{"ok":true,…}` verdict, the same rule sendDocument
   *  now follows. An interception page or an empty 200 used to count as a
   *  delivered alert. */
  private async sendOnce(url: string, text: string): Promise<number | undefined> {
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
      const body = await res.text().catch(() => "");
      const outcome = classifyStatusOutcome(
        res.status,
        body,
        res.headers?.get("retry-after") ?? null
      );
      if (outcome.ok) return outcome.messageId;
      if (res.status === 429) {
        throw new TelegramThrottleError(
          `Telegram sendMessage failed: HTTP 429${body ? ` — ${body.slice(0, 200)}` : ""}`,
          outcome.retryAfterMs
        );
      }
      // Telegram rejects malformed Markdown (an unbalanced _ * [ ` from dynamic
      // content like team names, error strings, or file paths) with HTTP 400
      // "can't parse entities". Resend once as plain text so the message — often
      // an operational alert we can't afford to drop — still gets through.
      if (res.status === 400 && /can't parse entities/i.test(body)) {
        const plain = await send(false);
        const plainBody = await plain.text().catch(() => "");
        const plainOutcome = classifyStatusOutcome(
          plain.status,
          plainBody,
          plain.headers?.get("retry-after") ?? null
        );
        if (plainOutcome.ok) return plainOutcome.messageId;
        throw new Error(
          `Telegram sendMessage failed (plain-text retry): HTTP ${plain.status}${plainBody ? ` — ${plainBody.slice(0, 200)}` : ""}`
        );
      }
      // Telegram's own refusal (ok:false) does not heal in three seconds;
      // transport-ish failures (5xx, non-Telegram 2xx) get the one retry.
      if (attempt === 1 || !outcome.retriable) {
        throw new Error(`Telegram sendMessage failed: ${outcome.error}`);
      }
      await new Promise((r) => setTimeout(r, 3_000));
    }
    throw new Error(`Telegram sendMessage failed: no attempt completed`);
  }
}
