/** [TODO-15 TLS-EGRESS] Telegram send resilience policy — pure, transport-agnostic
 *  helpers shared by every Telegram send in this package (sendDocument,
 *  sendMessage via sendTelegramText, and TelegramNotifier's notify path).
 *
 *  Why this exists: the 2026-09-14 daily card failed to deliver entirely
 *  (api.telegram.org ENOTFOUND during an internet outage, surfaced as
 *  "fetch failed") and the 09-15 09:30-WAT run only survived because a later
 *  chain retried. Before this module each send was essentially one-shot: a
 *  single fetch attempt with a single node:https fallback, no delay between
 *  attempts, and no handling of Telegram's 429 + Retry-After throttle response
 *  (core.telegram.org/bots/faq: ~1 message/second per chat, ~20/minute per
 *  group) — so a throttle discarded the day's only delivery.
 *
 *  Policy: bounded attempts, Retry-After-aware exponential backoff with
 *  jitter, per-attempt timeout handled by the caller's transport, and an
 *  explicit failure record (stderr + retrievable lastTelegramFailure()) so a
 *  non-delivery is never silent.
 */

/** Injected sleep — real timers in production, instant in tests. */
export interface SleepFn {
  (ms: number): Promise<void>;
}

export const defaultSleep: SleepFn = (ms) =>
  new Promise<void>((resolve) => setTimeout(resolve, ms));

/** Total attempts per send (1 original + 2 retries). Deliberately small: each
 *  document attempt can hold a multi-MB upload for tens of seconds, so an
 *  unbounded retry loop would stack bandwidth against a throttled endpoint. */
export const TG_MAX_ATTEMPTS = 3;
/** Base exponential backoff: attempt 0 → 1s, attempt 1 → 2s (before jitter). */
export const TG_BACKOFF_BASE_MS = 1_000;
/** Backoff ceiling — a hard outage must not turn into a multi-minute stall. */
export const TG_BACKOFF_CAP_MS = 30_000;
/** Retry-After ceiling — honour Telegram's own number, but never sleep longer
 *  than this in a single backoff (a bogus header must not hang the run). */
export const TG_RETRY_AFTER_CAP_MS = 60_000;
/** ±20% jitter on the exponential path so parallel senders don't re-collide. */
export const TG_JITTER_FRACTION = 0.2;

/** Outcome of ONE transport attempt (fetch, or the node:https fallback). */
export interface SendOutcome {
  ok: boolean;
  /** Whether the retry loop may try again. */
  retriable: boolean;
  /** HTTP status when a response was received (undefined for transport errors). */
  status?: number;
  /** Telegram's 429 Retry-After, converted to ms. */
  retryAfterMs?: number;
  error: string;
}

/** Explicit, inspectable record of the last failed send. */
export interface TelegramSendFailure {
  at: string;
  method: string;
  attempts: number;
  error: string;
  status?: number;
  retryAfterMs?: number;
}

let lastFailure: TelegramSendFailure | null = null;

/** The most recent send failure (null after any successful send). */
export function lastTelegramFailure(): TelegramSendFailure | null {
  return lastFailure;
}

export function recordTelegramFailure(failure: TelegramSendFailure): void {
  lastFailure = failure;
}

export function clearTelegramFailure(): void {
  lastFailure = null;
}

/** Parse a Retry-After header value (Telegram sends whole seconds; the HTTP
 *  spec also allows a date) into milliseconds. Returns null when absent or
 *  unusable. */
export function parseRetryAfter(raw: string | null | undefined, now = Date.now()): number | null {
  if (raw === null || raw === undefined) return null;
  const value = raw.trim();
  if (!value) return null;
  if (/^\d+(\.\d+)?$/.test(value)) {
    return Math.max(0, Math.round(Number(value) * 1000));
  }
  const dateMs = Date.parse(value);
  if (Number.isNaN(dateMs)) return null;
  return Math.max(0, dateMs - now);
}

/** Backoff for a retry after `attempt` (0-based) failed, honouring a
 *  Retry-After when Telegram supplied one. `rand` is injectable for tests. */
export function retryDelayMs(
  attempt: number,
  retryAfterMs?: number,
  rand: () => number = Math.random
): number {
  if (retryAfterMs !== undefined && retryAfterMs > 0) {
    // Retry-After wins (the endpoint told us exactly when to come back), but
    // cap it and add a small positive-only jitter so two senders that were
    // throttled together don't return in lockstep.
    const base = Math.min(retryAfterMs, TG_RETRY_AFTER_CAP_MS);
    return Math.round(base * (1 + rand() * 0.1));
  }
  const base = Math.min(TG_BACKOFF_BASE_MS * 2 ** attempt, TG_BACKOFF_CAP_MS);
  return Math.round(base * (1 + rand() * TG_JITTER_FRACTION * 2 - TG_JITTER_FRACTION));
}

/** Throttle (429), request timeout (408) and server-side (5xx) statuses are
 *  transient; everything else (400 bad request, 401/403 auth, 404) is a hard
 *  failure that retrying only delays. */
export function isRetriableStatus(status: number): boolean {
  return status === 429 || status === 408 || (status >= 500 && status <= 599);
}

/** Classify an HTTP response into a SendOutcome. `retryAfterRaw` is the raw
 *  Retry-After header value when the transport exposed one. */
export function classifyStatusOutcome(
  status: number,
  body: string,
  retryAfterRaw?: string | null
): SendOutcome {
  if (status >= 200 && status < 300) return { ok: true, retriable: false, status, error: "" };
  const retryAfterMs =
    status === 429 ? (parseRetryAfter(retryAfterRaw ?? null) ?? undefined) : undefined;
  return {
    ok: false,
    retriable: isRetriableStatus(status),
    status,
    ...(retryAfterMs !== undefined ? { retryAfterMs } : {}),
    error: `HTTP ${status}${body ? ` — ${body.slice(0, 200)}` : ""}`,
  };
}

/** Classify a transport-level throw (DNS/TLS/socket). Everything the Node
 *  transports raise here is transient by nature (the 09-14 ENOTFOUND case),
 *  so it is always retriable. */
export function classifyTransportError(err: unknown): SendOutcome {
  const msg = err instanceof Error ? err.message : String(err);
  return { ok: false, retriable: true, error: msg };
}

export interface SendWithRetryDeps {
  /** One transport attempt. */
  attempt: () => Promise<SendOutcome>;
  /** Label for logs + the failure record ("sendDocument" | "sendMessage"). */
  method: string;
  sleep?: SleepFn;
  /** Defaults to a stderr line; injectable so tests/callers can observe. */
  onFailure?: (failure: TelegramSendFailure) => void;
}

/** The one retry loop used by every Telegram send. Never throws: returns false
 *  on final failure and records the failure explicitly. */
export async function sendWithRetry(deps: SendWithRetryDeps): Promise<boolean> {
  const sleep = deps.sleep ?? defaultSleep;
  let attempts = 0;
  let lastOutcome: SendOutcome = { ok: false, retriable: false, error: "no attempt made" };
  for (let attempt = 0; attempt < TG_MAX_ATTEMPTS; attempt++) {
    attempts++;
    const outcome = await deps.attempt();
    if (outcome.ok) {
      clearTelegramFailure();
      return true;
    }
    lastOutcome = outcome;
    if (!outcome.retriable || attempt === TG_MAX_ATTEMPTS - 1) break;
    await sleep(retryDelayMs(attempt, outcome.retryAfterMs));
  }
  const failure: TelegramSendFailure = {
    at: new Date().toISOString(),
    method: deps.method,
    attempts,
    error: lastOutcome.error,
    ...(lastOutcome.status !== undefined ? { status: lastOutcome.status } : {}),
    ...(lastOutcome.retryAfterMs !== undefined ? { retryAfterMs: lastOutcome.retryAfterMs } : {}),
  };
  recordTelegramFailure(failure);
  if (deps.onFailure) {
    deps.onFailure(failure);
  } else {
    process.stderr.write(
      `[telegram-egress] ${failure.method} failed after ${failure.attempts} attempt(s) — ${failure.error}\n`
    );
  }
  return false;
}
