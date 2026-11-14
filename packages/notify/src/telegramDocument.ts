/** Telegram document (file attachment) send — separate from TelegramNotifier's
 *  sendMessage path, since this needs a raw file path + caption, not a
 *  BatchSummary. Best-effort: never throws, silently no-ops on any failure
 *  (missing token, missing file, network error) so a report-attachment failure
 *  never blocks the rest of the run.
 *
 *  Tries undici fetch first; on a transport-level throw ("fetch failed" — the same
 *  undici DNS/TLS/IPv6 quirk that breaks TelegramNotifier in the Servy service
 *  context), falls back to node:https.request with a hand-built multipart body.
 *  This is why the daily HTML fixture report stopped arriving — fetch failed in
 *  the service and there was no fallback.
 *
 *  [TODO-15 TLS-EGRESS, 2026-09-15] A single fetch→https pass is still
 *  one-shot: the 2026-09-14 card did not deliver at all (api.telegram.org
 *  ENOTFOUND during an internet outage, logged only as "fetch failed") and
 *  nothing retried it. Every send here now runs through sendWithRetry
 *  (telegramRetryPolicy.ts): bounded attempts, 429/Retry-After-aware
 *  exponential backoff with jitter, real HTTP status + Retry-After captured
 *  from BOTH transports, and an explicit non-silent failure record. An optional
 *  ORACLE_TG_PROXY routes egress through a CONNECT tunnel (undici's global
 *  fetch does not honour proxy env vars, so a proxy forces the node:https
 *  path). */
import { existsSync, readFileSync } from "node:fs";
import { request as httpsRequest } from "node:https";
import { connect as netConnect, type Socket } from "node:net";
import { type TLSSocket, connect as tlsConnect } from "node:tls";
import {
  type DeliveryKind,
  type DeliveryRecord,
  hashContent,
  ledgerPath,
  readLedger,
  recordDelivery,
  redeliveryGate,
} from "./deliveryLedger.js";
import {
  classifyStatusOutcome,
  classifyTransportError,
  type SendOutcome,
  type SleepFn,
  sendWithRetryResult,
  type TelegramSendFailure,
} from "./telegramRetryPolicy.js";

const API = (token: string, method: string) => `https://api.telegram.org/bot${token}/${method}`;

/** [TODO-15] Optional egress proxy. Read once per call (not cached) so a
 *  service restart isn't required to pick up/changed config in tests. */
export function telegramProxyUrl(
  env: Record<string, string | undefined> = process.env as Record<string, string | undefined>
): string | null {
  const raw = env.ORACLE_TG_PROXY?.trim();
  return raw ? raw : null;
}

/** Injectables for tests (deterministic sleep, deterministic proxy). */
export interface TelegramSendOptions {
  /** Replaces the real backoff sleep — tests pass a no-op. */
  sleep?: SleepFn;
  /** Proxy override; defaults to ORACLE_TG_PROXY. Pass "" to force direct egress. */
  proxyUrl?: string | null;
  /** Observes the terminal failure (defaults to a stderr line). */
  onFailure?: (failure: TelegramSendFailure) => void;
  /** Card date for the persistent delivery ledger (YYYY-MM-DD). Defaults to today (UTC). */
  deliveryDate?: string;
  /** Repo root for the ledger file location. Defaults to process.cwd(). */
  ledgerRoot?: string;
  /** [2026-10-21 owner ruling #3] `--force-redeliver`: send a SECOND document for
   *  a date the ledger already holds. Meaningless without `redeliveryReason`. */
  forceRedelivery?: boolean;
  /** [2026-10-21 owner ruling #3] Why this date is being delivered again. Stored
   *  in the ledger, so a later audit can answer "who re-sent this, and why". */
  redeliveryReason?: string | null;
  /** [2026-10-25] Which ledger slot this send occupies. `document` (default) is
   *  the canonical daily board: the date is write-once. `notice` is an advisory
   *  page — the harness-blocked "board withheld" card — and it must NOT consume
   *  that slot, because the day's real board still has to be deliverable if a
   *  later retry produces one. Notices are deduped against other notices. */
  ledgerKind?: DeliveryKind;
}

/** MIME by file extension — Telegram mislabels the attachment if the part's
 *  Content-Type doesn't match (e.g. an .xlsx sent as text/html opens as gibberish).
 *  Defaults to octet-stream for anything unrecognised. Exported for the bot's
 *  own document sender. */
export function mimeForFile(fileName: string): string {
  const ext = fileName.toLowerCase().split(".").pop() ?? "";
  switch (ext) {
    case "xlsx":
      return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
    case "csv":
      return "text/csv";
    case "html":
      return "text/html";
    case "json":
      return "application/json";
    case "pdf":
      return "application/pdf";
    case "gz":
      return "application/gzip";
    default:
      return "application/octet-stream";
  }
}

const TELEGRAM_CAPTION_LIMIT = 1024;
function truncateCaption(text: string): string {
  if (text.length <= TELEGRAM_CAPTION_LIMIT) return text;
  const cut = text.slice(0, TELEGRAM_CAPTION_LIMIT);
  const lastNewline = cut.lastIndexOf("\n");
  const end = lastNewline > TELEGRAM_CAPTION_LIMIT * 0.7 ? lastNewline : TELEGRAM_CAPTION_LIMIT;
  return `${cut.slice(0, end)}\n… (caption truncated)`;
}

export async function sendTelegramDocument(
  botToken: string,
  chatId: string,
  filePath: string,
  caption: string,
  options: TelegramSendOptions = {}
): Promise<boolean> {
  if (!botToken || !chatId || !existsSync(filePath)) return false;
  caption = truncateCaption(caption);
  const fileName = filePath.split(/[\\/]/).pop() ?? "report.bin";
  const fileBuf = readFileSync(filePath);
  // [v2-P2 D1] SINGLE-DELIVERY LAW: the canonical daily document is
  // oracle-top39-bets-*.html (owner decision 2026-09-30). The legacy
  // fixtures-markets report must never reach Telegram — refuse at the
  // transport layer so no caller can re-introduce a second daily document.
  //
  // Returns FALSE — not true. This file was NOT sent, so the caller's
  // `succeeded === total` check MUST see a non-delivery. Returning true here
  // was the 2026-10-01 silent-non-delivery trap: the canonical pipeline threw,
  // the fallback handed over ONLY this legacy file, the transport refused it
  // AND returned true, so `sendDailyFixtureReport` counted 1/1 succeeded,
  // stamped `fixtureReportDelivered` for the day, and every hourly retry then
  // skipped — leaving the day with NO report and no self-heal. In the normal
  // case the fallback never runs (the canonical report shipped via the primary
  // path), so this change is inert there.
  if (fileName.startsWith("oracle-fixtures-markets-")) {
    process.stdout.write(
      `[notify] SINGLE-DELIVERY: refused non-canonical document ${fileName} (canonical is oracle-top39-bets-*.html)\n`
    );
    return false;
  }
  // [v2-P1 F-03] Persistent, date-scoped dedupe. The in-memory
  // TelegramNotifier dedupe covers text only and dies on restart; documents
  // are the actual daily deliverable, so consult the file-backed ledger
  // before any network work. A duplicate returns true (already delivered,
  // not an error) so hourly retries and restarts can never double-send.
  const deliveryDate = options.deliveryDate ?? new Date().toISOString().slice(0, 10);
  const ledgerFile = ledgerPath(options.ledgerRoot ?? process.cwd());
  let contentHash = "";
  // [2026-10-21 owner ruling #3] A date is write-once. The old guard only
  // refused the SAME bytes, so a re-render of the same day shipped a second
  // board silently (the 2026-10-21 double delivery). Now a second document
  // needs BOTH --force-redeliver and a written reason, and the reason is
  // recorded with the delivery.
  let redelivery: { reason: string; replaces: DeliveryRecord } | null = null;
  // [2026-10-25] `notice` = an advisory page (harness-withheld board). It is
  // deduped against other notices for the same date and never occupies the
  // canonical `document` slot, so the day's real board stays deliverable.
  const ledgerKind: DeliveryKind = options.ledgerKind ?? "document";
  try {
    contentHash = hashContent(fileBuf);
    const verdict = redeliveryGate(readLedger(ledgerFile).records, {
      date: deliveryDate,
      kind: ledgerKind,
      contentHash,
      force: options.forceRedelivery,
      reason: options.redeliveryReason,
    });
    if (!verdict.allowed) {
      process.stdout.write(`[notify] document ${fileName} not sent — ${verdict.why}\n`);
      return true;
    }
    if (!verdict.first) redelivery = { reason: verdict.reason, replaces: verdict.replaces };
  } catch {
    /* hashing/ledger must never block delivery */
  }
  const mime = mimeForFile(fileName);
  // Flat 30s was tuned for small payloads and timed out on large attachments
  // (e.g. the 12.3MB HTML fixture report) purely on upload bandwidth, not
  // latency — scale the budget with file size instead.
  const timeoutMs = 30_000 + Math.round((fileBuf.length / (1024 * 1024)) * 10_000);
  const url = API(botToken, "sendDocument");
  const proxyUrl = options.proxyUrl === undefined ? telegramProxyUrl() : options.proxyUrl || null;
  const multipart = buildMultipart(fileName, chatId, caption, fileBuf, mime);

  // [TODO-15] One attempt = fetch (direct only) → node:https fallback, with the
  // HTTP status + Retry-After of whichever transport answered, so the retry
  // loop can honour a 429 instead of discarding the day's report.
  const attempt = async (): Promise<SendOutcome> => {
    if (!proxyUrl) {
      try {
        const form = new FormData();
        const blob = new Blob([fileBuf], { type: mime });
        form.append("chat_id", chatId);
        form.append("caption", caption);
        form.append("document", blob, fileName);
        const res = await fetch(url, {
          method: "POST",
          body: form,
          signal: AbortSignal.timeout(timeoutMs),
        });
        // [2026-11-14] Read the body even on a 2xx: `res.ok` alone let a
        // non-Telegram 200 (portal / interception / empty) pass as delivered.
        const body = await res.text().catch(() => "");
        return classifyStatusOutcome(res.status, body, res.headers.get("retry-after"));
      } catch {
        // fetch threw (transport error) — fall through to node:https below.
      }
    }
    return postOverHttps(
      url,
      { "content-type": `multipart/form-data; boundary=${multipart.boundary}` },
      multipart.body,
      timeoutMs,
      proxyUrl
    );
  };

  const sent = await sendWithRetryResult({
    attempt,
    method: "sendDocument",
    ...(options.sleep ? { sleep: options.sleep } : {}),
    ...(options.onFailure ? { onFailure: options.onFailure } : {}),
  });
  if (!sent.ok) {
    // best-effort — a report-attachment failure must never block the run, but it
    // must be visible in logs instead of vanishing silently. The retry loop has
    // already recorded the structured failure (lastTelegramFailure()).
    process.stderr.write(
      `[telegram-document] send failed for ${fileName} — see telegram-egress record\n`
    );
  } else if (contentHash) {
    // [v2-P1 F-03] Record confirmed deliveries so restarts/cron ticks refuse
    // the same bytes for the same date. Best-effort: a ledger write failure
    // must never fail the delivery that already succeeded.
    try {
      recordDelivery(ledgerFile, {
        date: deliveryDate,
        kind: ledgerKind,
        contentHash,
        subject: fileName,
        byteLength: fileBuf.length,
        at: new Date().toISOString(),
        ...(sent.messageId !== undefined ? { telegramMessageId: sent.messageId } : {}),
        ...(redelivery
          ? { reason: redelivery.reason, redeliveredFrom: redelivery.replaces.contentHash }
          : {}),
      });
    } catch (err) {
      process.stderr.write(`[notify] ledger record failed: ${String(err)}\n`);
    }
  }
  if (sent.ok) {
    // [2026-11-14] Say WHICH message landed. "DELIVERED" on its own is what let
    // a 2xx-that-was-not-Telegram stand as proof of delivery for the 11-12 card;
    // a message id can be checked against the chat, and is now in the ledger too.
    process.stdout.write(
      `[telegram-document] ${fileName} delivered${
        sent.messageId !== undefined ? ` (message ${sent.messageId})` : ""
      }\n`
    );
  }
  return sent.ok;
}

/** [TODO-15] Hand-built multipart/form-data body — two text fields (chat_id,
 *  caption) + one binary file part (document). Extracted from the old
 *  postMultipartViaHttps so the SAME body is reused across retries instead of
 *  being rebuilt (and re-read) per attempt. */
export function buildMultipart(
  fileName: string,
  chatId: string,
  caption: string,
  fileBuf: Buffer,
  mime: string
): { boundary: string; body: Buffer } {
  const boundary = `----oracle${Date.now().toString(16)}`;
  const textPart = (name: string, value: string): Buffer =>
    Buffer.from(
      `--${boundary}\r\nContent-Disposition: form-data; name="${name}"\r\n\r\n${value}\r\n`
    );
  const fileHeader = Buffer.from(
    `--${boundary}\r\nContent-Disposition: form-data; name="document"; filename="${fileName}"\r\n` +
      `Content-Type: ${mime}\r\n\r\n`
  );
  const body = Buffer.concat([
    textPart("chat_id", chatId),
    textPart("caption", caption),
    fileHeader,
    fileBuf,
    Buffer.from(`\r\n--${boundary}--\r\n`),
  ]);
  return { boundary, body };
}

/** [TODO-15] node:https.request POST — bypasses undici. When `proxyUrl` is set
 *  the connection is a TLS socket tunneled through the proxy's HTTP CONNECT
 *  (undici's global fetch ignores proxy env vars, which is why a configured
 *  proxy skips the fetch path entirely).
 *
 *  Resolves with a classified SendOutcome for EVERY failure mode (transport
 *  throw, timeout, non-2xx status, proxy refusal) — it never rejects, so the
 *  retry loop always sees a reason it can act on. */
async function postOverHttps(
  url: string,
  headers: Record<string, string>,
  body: Buffer,
  timeoutMs: number,
  proxyUrl: string | null
): Promise<SendOutcome> {
  let tunneled: TLSSocket | undefined;
  if (proxyUrl) {
    const target = new URL(url);
    try {
      tunneled = await openProxyTunnel(
        proxyUrl,
        target.hostname,
        Number(target.port) || 443,
        timeoutMs
      );
    } catch (err) {
      return classifyTransportError(err);
    }
  }
  return new Promise<SendOutcome>((resolve) => {
    const req = httpsRequest(
      url,
      {
        method: "POST",
        headers: { ...headers, "content-length": body.length },
        timeout: timeoutMs,
        ...(tunneled ? { createConnection: () => tunneled as unknown as Socket } : {}),
      },
      (res) => {
        const chunks: Buffer[] = [];
        res.on("data", (chunk: Buffer) => chunks.push(chunk));
        res.on("end", () => {
          // Retry-After is surfaced by both transports so a 429 is honoured
          // rather than treated as a generic non-2xx (and dropped).
          const rawRetryAfter = res.headers["retry-after"];
          const retryAfter = Array.isArray(rawRetryAfter)
            ? (rawRetryAfter[0] ?? null)
            : (rawRetryAfter ?? null);
          resolve(
            classifyStatusOutcome(
              res.statusCode ?? 0,
              Buffer.concat(chunks).toString("utf8"),
              retryAfter
            )
          );
        });
      }
    );
    req.on("error", (err) => resolve(classifyTransportError(err)));
    req.on("timeout", () => req.destroy(new Error("https.request timed out")));
    req.write(body);
    req.end();
  });
}

/** [TODO-15] Open a TLS socket to host:port through an HTTP(S) proxy CONNECT
 *  tunnel. Supports userinfo (Proxy-Authorization: Basic) and both http:// and
 *  https:// proxies — the latter wraps the tunnel in a second TLS layer. */
export function openProxyTunnel(
  proxyUrl: string,
  host: string,
  port: number,
  timeoutMs: number
): Promise<TLSSocket> {
  return new Promise<TLSSocket>((resolve, reject) => {
    let proxy: URL;
    try {
      proxy = new URL(proxyUrl);
    } catch {
      reject(new Error(`invalid proxy URL: ${proxyUrl}`));
      return;
    }
    if (proxy.protocol !== "http:" && proxy.protocol !== "https:") {
      reject(new Error(`unsupported proxy protocol: ${proxy.protocol}`));
      return;
    }
    const proxyPort = Number(proxy.port) || (proxy.protocol === "https:" ? 443 : 80);
    const auth =
      proxy.username || proxy.password
        ? `Proxy-Authorization: Basic ${Buffer.from(
            `${decodeURIComponent(proxy.username)}:${decodeURIComponent(proxy.password)}`
          ).toString("base64")}\r\n`
        : "";
    const connectRequest = `CONNECT ${host}:${port} HTTP/1.1\r\nHost: ${host}:${port}\r\n${auth}Connection: keep-alive\r\n\r\n`;

    const onSocketError = (err: Error) => reject(err);
    const raw = netConnect({ host: proxy.hostname, port: proxyPort });
    raw.setTimeout(timeoutMs);
    raw.once("error", onSocketError);
    raw.once("timeout", () => raw.destroy(new Error("proxy connect timed out")));

    let handshake = "";
    const onData = (chunk: Buffer) => {
      handshake += chunk.toString("latin1");
      const end = handshake.indexOf("\r\n\r\n");
      if (end === -1) return;
      raw.removeListener("data", onData);
      const statusLine = handshake.split("\r\n")[0] ?? "";
      const status = Number(statusLine.split(" ")[1] ?? 0);
      if (status !== 200) {
        raw.destroy();
        reject(new Error(`proxy CONNECT refused: ${statusLine.trim() || "no status line"}`));
        return;
      }
      const tlsSocket = tlsConnect({ socket: raw, servername: host });
      tlsSocket.once("error", onSocketError);
      tlsSocket.once("secureConnect", () => {
        tlsSocket.removeListener("error", onSocketError);
        tlsSocket.setTimeout(timeoutMs);
        resolve(tlsSocket);
      });
    };

    raw.once("connect", () => {
      if (proxy.protocol === "https:") {
        // TLS to the proxy first, then CONNECT over it (the handshake reader
        // only starts after the proxy TLS layer is up).
        const proxyTls = tlsConnect({ socket: raw, servername: proxy.hostname });
        proxyTls.once("error", onSocketError);
        proxyTls.once("secureConnect", () => proxyTls.write(connectRequest));
        proxyTls.on("data", onData);
        return;
      }
      raw.on("data", onData);
      raw.write(connectRequest);
    });
  });
}

/** Send a plain text message to a chat — for short operational pings (e.g. "no
 *  fixtures today", "report on disk but delivery failed") that don't warrant a
 *  full BatchSummary through TelegramNotifier. Same fetch → node:https fallback
 *  and [TODO-15] same bounded retry/backoff policy as sendTelegramDocument.
 *  Best-effort: never throws, records the failure on hard failure. Returns
 *  Telegram's `result.message_id` when the send was blessed (undefined
 *  otherwise) so the caller can log proof of delivery. */
export async function sendTelegramText(
  botToken: string,
  chatId: string,
  text: string,
  options: TelegramSendOptions = {}
): Promise<number | undefined> {
  if (!botToken || !chatId || !text) return;
  const url = API(botToken, "sendMessage");
  const jsonBody = JSON.stringify({ chat_id: chatId, text, disable_web_page_preview: true });
  const proxyUrl = options.proxyUrl === undefined ? telegramProxyUrl() : options.proxyUrl || null;
  const timeoutMs = 15_000;

  const attempt = async (): Promise<SendOutcome> => {
    if (!proxyUrl) {
      try {
        const res = await fetch(url, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: jsonBody,
          signal: AbortSignal.timeout(timeoutMs),
        });
        // [2026-11-14] Read the body even on a 2xx — a non-Telegram 200 must
        // not be recorded as a delivered alert.
        const body = await res.text().catch(() => "");
        return classifyStatusOutcome(res.status, body, res.headers.get("retry-after"));
      } catch {
        // transport throw — fall through to node:https.
      }
    }
    return postOverHttps(
      url,
      { "content-type": "application/json" },
      Buffer.from(jsonBody),
      timeoutMs,
      proxyUrl
    );
  };

  const sent = await sendWithRetryResult({
    attempt,
    method: "sendMessage",
    ...(options.sleep ? { sleep: options.sleep } : {}),
    ...(options.onFailure ? { onFailure: options.onFailure } : {}),
  });
  return sent.ok ? sent.messageId : undefined;
}
