/** [Audit 2026] Rate-limit backoff + per-model cooldown for provider cascades.
 *
 *  Before this module, a 429/503 from OpenRouter/Gemini moved straight to the next
 *  cascade rung with zero delay — hammering the provider, burning quota, and
 *  re-hitting the same rate-limited model on every fixture in a batch.
 *
 *  - jitteredBackoffMs: exponential backoff with FULL jitter (AWS-recommended
 *    "full jitter" variant — spreads concurrent callers across the window instead
 *    of synchronizing them).
 *  - parseRetryAfterMs: honors the standard Retry-After header (seconds or HTTP-date).
 *  - ProviderCooldown: per-key circuit-breaker-lite. A 429/503 puts the key into a
 *    cooldown; while cooling, callers skip the key immediately (the cascade rolls
 *    to the next rung) instead of wasting a network round-trip. */

/** Full-jitter exponential backoff: random in [0, min(cap, base * 2^attempt)]. */
export function jitteredBackoffMs(attempt: number, baseMs = 500, capMs = 8_000): number {
  const exp = Math.min(capMs, baseMs * 2 ** Math.max(0, attempt));
  return Math.floor(Math.random() * exp);
}

/** Parse a Retry-After header value (delay-seconds or HTTP-date) into ms.
 *  Returns null when absent/unparseable/in the past. */
export function parseRetryAfterMs(
  value: string | null | undefined,
  now = Date.now()
): number | null {
  if (!value) return null;
  const trimmed = value.trim();
  // Delay-seconds form.
  if (/^\d+$/.test(trimmed)) {
    const s = Number(trimmed);
    return Number.isFinite(s) && s >= 0 ? s * 1_000 : null;
  }
  // HTTP-date form.
  const date = Date.parse(trimmed);
  if (Number.isNaN(date)) return null;
  const ms = date - now;
  return ms > 0 ? ms : null;
}

export class ProviderCooldown {
  private readonly until = new Map<string, number>();

  constructor(private readonly defaultCooldownMs = 30_000) {}

  /** True while the key is cooling down — caller should skip without a request. */
  isCooling(key: string, now = Date.now()): boolean {
    const t = this.until.get(key);
    if (t === undefined) return false;
    if (now >= t) {
      this.until.delete(key);
      return false;
    }
    return true;
  }

  /** Record a rate-limit hit; key cools down for cooldownMs (or the provider's
   *  Retry-After hint, whichever is longer, capped at maxCooldownMs). */
  hit(key: string, opts?: { retryAfterMs?: number | null; now?: number }): void {
    const now = opts?.now ?? Date.now();
    const base = this.defaultCooldownMs;
    const hinted = opts?.retryAfterMs ?? 0;
    const ms = Math.min(Math.max(base, hinted), 5 * 60_000);
    const current = this.until.get(key) ?? 0;
    this.until.set(key, Math.max(current, now + ms));
  }

  /** [Audit 2026] Observability snapshot for /health — which keys are cooling
   *  and for how much longer, so operators can see provider state at a glance. */
  snapshot(now = Date.now()): Array<{ key: string; coolingForMs: number }> {
    const out: Array<{ key: string; coolingForMs: number }> = [];
    for (const [key, t] of this.until) {
      if (now >= t) this.until.delete(key);
      else out.push({ key, coolingForMs: t - now });
    }
    return out.sort((a, b) => b.coolingForMs - a.coolingForMs);
  }

  /** Test hook — clear all state. */
  reset(): void {
    this.until.clear();
  }
}

/** Process-level cooldown registry shared by every cascade caller in this
 *  process — this is the instance /health surfaces. */
export const providerCooldown = new ProviderCooldown();

/** Promise-based sleep. */
export function sleep(ms: number): Promise<void> {
  return new Promise((r) => setTimeout(r, ms));
}
