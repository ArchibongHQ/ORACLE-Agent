/** Poll-loop resilience helpers for the Telegram bot: retry backoff, error
 *  classification and hourly log aggregation.
 *
 *  Extracted from index.ts so it is PURE and unit-testable: index.ts calls
 *  loadEnv() at module load, so a test importing it would touch the real .env.
 *
 *  WHY THIS EXISTS ([2026-10-21] evidence: 9.5 MB `.tmp/servy_bot_stderr.log`,
 *  never rotated)
 *  -----------------------------------------------------------------------------
 *  The poll loop retried every failure on a fixed 3s timer and wrote one line per
 *  failure. One DNS outage therefore produced 3,068
 *  `poll error (retrying): getaddrinfo ENOTFOUND api.telegram.org` lines (plus
 *  750 `request timeout`, 95 empty, 53 ECONNRESET, 21 EAI_AGAIN, 3
 *  ECONNABORTED) — the loop spun at full rate the whole time the resolver was
 *  down, and the one fact that mattered ("Telegram unreachable for hours,
 *  overwhelmingly DNS") was buried in thousands of identical lines.
 *  `pollBackoffWithJitter` bounds the retry rate; `PollFailureTracker` collapses
 *  a whole hour into ONE counted line while keeping the single WARN on the first
 *  failure after a recovery (that line is what operators grep for, so its
 *  wording is unchanged).
 */

/** Fixed retry pace this replaces — the pre-2026-10-21 loop slept exactly 3s
 *  before every retry, so the first backoff step is not a behaviour change. */
export const POLL_BACKOFF_BASE_MS = 3_000;

/** Ceiling for the retry pace. At 60s a resolver outage costs ~60 wakeups/hour
 *  instead of ~1,200, while Telegram is still probed often enough to notice the
 *  network recovering within a minute. */
export const POLL_BACKOFF_CAP_MS = 60_000;

/** 3s → 6s → 12s → 24s → 48s → 60s (capped). */
export const POLL_BACKOFF_FACTOR = 2;

/** ±25% spread, so a reconnect storm (or several bots behind one resolver) does
 *  not retry in lockstep. */
export const POLL_BACKOFF_JITTER_RATIO = 0.25;

export interface PollBackoffOptions {
  baseMs?: number;
  capMs?: number;
  factor?: number;
  jitterRatio?: number;
}

interface ResolvedBackoff {
  baseMs: number;
  capMs: number;
  factor: number;
  jitterRatio: number;
}

function resolveBackoff(opts: PollBackoffOptions = {}): ResolvedBackoff {
  const factor = opts.factor ?? POLL_BACKOFF_FACTOR;
  const jitterRatio = opts.jitterRatio ?? POLL_BACKOFF_JITTER_RATIO;
  return {
    baseMs: Math.max(0, opts.baseMs ?? POLL_BACKOFF_BASE_MS),
    capMs: Math.max(0, opts.capMs ?? POLL_BACKOFF_CAP_MS),
    // A factor of 1 or less is not exponential growth — fall back to the default.
    factor: Number.isFinite(factor) && factor > 1 ? factor : POLL_BACKOFF_FACTOR,
    jitterRatio: Math.min(1, Math.max(0, jitterRatio)),
  };
}

/** Deterministic backoff schedule, in ms, for a 1-based attempt number
 *  (`1` = the first failure after a success). No jitter — this is the curve the
 *  jittered value is drawn around, and the thing the tests pin. */
export function pollBackoffMs(attempt: number, opts: PollBackoffOptions = {}): number {
  const { baseMs, capMs, factor } = resolveBackoff(opts);
  // Non-finite/0/negative attempts all mean "first attempt" — never undefined
  // behaviour from a counter that drifted. `factor ** huge` overflows to
  // Infinity, which the cap then clamps.
  const n = Number.isFinite(attempt) ? Math.max(1, Math.floor(attempt)) : 1;
  return Math.min(capMs, baseMs * factor ** (n - 1));
}

/** The schedule above with ±jitterRatio spread applied, never exceeding capMs.
 *
 *  `rng` is injected (defaults to Math.random) so tests can pin the bounds
 *  instead of hoping. A mocked rng returning NaN/±Infinity is treated as 0.5
 *  (the unjittered schedule) rather than producing a NaN sleep. */
export function pollBackoffWithJitter(
  attempt: number,
  rng: () => number = Math.random,
  opts: PollBackoffOptions = {}
): number {
  const { capMs, jitterRatio } = resolveBackoff(opts);
  const base = pollBackoffMs(attempt, opts);
  const spread = base * jitterRatio;
  const r = clamp01(rng());
  const delay = base - spread + 2 * spread * r;
  return Math.max(0, Math.min(capMs, Math.round(delay)));
}

function clamp01(x: number): number {
  return Number.isFinite(x) ? Math.min(1, Math.max(0, x)) : 0.5;
}

// ── Error classification ─────────────────────────────────────────────────────

/** Coarse buckets, in the order the aggregate line prints them. `empty` is a
 *  real class on purpose: the evidence log had 95 failures whose message was
 *  blank (a bare `new Error("")`), and folding those into `other` would hide how
 *  often the transport failed without saying why. */
export const POLL_ERROR_CLASSES = ["dns", "timeout", "reset", "empty", "other"] as const;

export type PollErrorClass = (typeof POLL_ERROR_CLASSES)[number];

const DNS_RE = /getaddrinfo|enotfound|eai_again|eai_fail|dns lookup|name resolution/i;
// ECONNRESET/ECONNABORTED/ECONNREFUSED and friends: the socket died under us.
// ETIMEDOUT is deliberately NOT here — it is a timeout, and is matched below.
const RESET_RE =
  /econnreset|econnaborted|econnrefused|enetunreach|ehostunreach|epipe|socket hang up|connection (?:reset|closed|aborted)|request aborted|\baborted\b/i;
const TIMEOUT_RE = /timeout|timed out|etimedout|deadline exceeded/i;

/** Bucket a poll failure's message. Strings are matched, never error objects, so
 *  a `cause` chain that lost its message still lands in `empty` rather than
 *  throwing inside the retry path. */
export function classifyPollError(message: string | null | undefined): PollErrorClass {
  const m = (message ?? "").trim();
  if (!m) return "empty";
  if (DNS_RE.test(m)) return "dns";
  if (RESET_RE.test(m)) return "reset";
  if (TIMEOUT_RE.test(m)) return "timeout";
  return "other";
}

// ── Hourly aggregation ───────────────────────────────────────────────────────

export const POLL_LOG_HOUR_MS = 60 * 60 * 1000;

/** Wording of the per-failure line is UNCHANGED from before this module existed
 *  ([2026-10-21]) — operator greps key off it. It is now written once per outage
 *  (first failure after a recovery), not once per failed poll. */
const FIRST_FAILURE_PREFIX = "[oracle-bot] poll error (retrying): ";

const AGGREGATE_PREFIX = "[oracle-bot] poll errors ";

const MAX_LAST_MESSAGE_CHARS = 160;

/** Collects poll failures and turns a whole hour of them into ONE line.
 *
 *  Contract:
 *    - `record(msg)` returns 0..2 lines to write. The first failure after a
 *      recovery returns the existing single-line WARN (attempt 1 of the new
 *      outage); every later failure in the same hour returns nothing.
 *    - When the hour bucket rolls, the failures accumulated in the closed bucket
 *      come back as one counted line naming that hour — never one line each.
 *    - `recovery()` resets the streak (so the next failure WARNs and the backoff
 *      restarts at base) and summarises the incident, so an outage that starts
 *      and ends inside a single hour is still reported rather than dropped.
 *  `now` is injected so tests drive the clock; production leaves it at Date.now.
 */
export class PollFailureTracker {
  private readonly now: () => number;
  private streakCount = 0;
  private bucket: number | null = null;
  private counts = new Map<PollErrorClass, number>();
  private total = 0;
  private lastMessage = "";

  constructor(opts: { now?: () => number } = {}) {
    this.now = opts.now ?? (() => Date.now());
  }

  /** Consecutive failures since the last success — also the 1-based attempt
   *  number to hand `pollBackoffWithJitter`. */
  get streak(): number {
    return this.streakCount;
  }

  /** Record one failed poll; returns the lines (if any) the loop should write. */
  record(message: string): string[] {
    const lines: string[] = [];
    // Roll the window BEFORE counting, so each aggregate line covers exactly the
    // hour it names and this failure is attributed to the new hour.
    this.rollWindow(this.now(), lines);

    const firstAfterRecovery = this.streakCount === 0;
    this.streakCount += 1;
    const cls = classifyPollError(message);
    this.counts.set(cls, (this.counts.get(cls) ?? 0) + 1);
    this.total += 1;
    this.lastMessage = message;

    if (firstAfterRecovery) lines.push(`${FIRST_FAILURE_PREFIX}${message}`);
    return lines;
  }

  /** Record a successful poll: break the streak and close out the incident.
   *  Returns the aggregate line for the failures just observed, or [] when there
   *  was nothing to summarise. */
  recovery(): string[] {
    if (this.streakCount === 0) return [];
    const lines: string[] = [];
    this.rollWindow(this.now(), lines);
    const summary = this.flush();
    if (summary) lines.push(summary);
    this.streakCount = 0;
    return lines;
  }

  private rollWindow(now: number, lines: string[]): void {
    const bucket = Math.floor(now / POLL_LOG_HOUR_MS);
    if (this.bucket === null) {
      this.bucket = bucket;
      return;
    }
    if (bucket <= this.bucket) return;
    const summary = this.flush();
    if (summary) lines.push(summary);
    this.bucket = bucket;
  }

  private flush(): string | null {
    if (this.total === 0) return null;
    const parts = POLL_ERROR_CLASSES.map((cls) => [cls, this.counts.get(cls) ?? 0] as const)
      .filter(([, n]) => n > 0)
      .map(([cls, n]) => `${cls}=${n}`);
    const hour = this.bucket === null ? "" : `${hourLabel(this.bucket)}: `;
    const plural = this.total === 1 ? "failed poll" : "failed polls";
    const last = this.lastMessage ? `; last: ${clip(this.lastMessage)}` : "";
    const line =
      `${AGGREGATE_PREFIX}${hour}${this.total} ${plural}; ${parts.join(" ")}` +
      `; streak ${this.streakCount}${last}`;
    this.counts = new Map();
    this.total = 0;
    this.lastMessage = "";
    return line;
  }
}

/** `2026-10-21T18:00Z` for the hour bucket `Math.floor(ms / POLL_LOG_HOUR_MS)`. */
function hourLabel(bucket: number): string {
  return `${new Date(bucket * POLL_LOG_HOUR_MS).toISOString().slice(0, 13)}:00Z`;
}

function clip(message: string): string {
  const oneLine = message.replace(/\s+/g, " ").trim();
  return oneLine.length > MAX_LAST_MESSAGE_CHARS
    ? `${oneLine.slice(0, MAX_LAST_MESSAGE_CHARS - 1)}…`
    : oneLine;
}

// ── Servy stderr log size (the bot does NOT own that writer) ─────────────────

/** Advisory cap for `.tmp/servy_bot_stderr.log` (~8 MB — that file reached
 *  9.5 MB in the 2026-10-21 evidence). */
export const BOT_STDERR_LOG_CAP_BYTES = 8 * 1024 * 1024;

/** The bot's stderr goes to whatever fd Servy handed it, so rotation is NOT the
 *  bot's to perform: it cannot rename a file it only holds as fd 2 without being
 *  restarted, and inventing a rotation framework here would be a lie. Instead
 *  this returns a one-line operator note once the file is over the cap — what it
 *  is, how big, and the exact command to clear it — or null while it is still
 *  small. Pure: the caller does the stat, so the test never touches disk. */
export function stderrLogSizeNote(
  logPath: string,
  sizeBytes: number,
  capBytes: number = BOT_STDERR_LOG_CAP_BYTES
): string | null {
  if (!Number.isFinite(sizeBytes) || sizeBytes <= capBytes) return null;
  return (
    `[oracle-bot] stderr log ${logPath} is ${formatMb(sizeBytes)} MB (cap ${formatMb(capBytes)} MB). ` +
    "Servy owns this writer — the bot cannot rotate it. Clear it with: " +
    `Stop-Service OracleBot; Move-Item -Force '${logPath}' '${logPath}.bak'; Start-Service OracleBot`
  );
}

function formatMb(bytes: number): string {
  return (bytes / (1024 * 1024)).toFixed(1);
}
