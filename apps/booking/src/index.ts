/** @oracle/booking — anonymous SportyBet accumulator booking agent.
 *  No login, no stake, no real money. Generates a shareable booking code only.
 *
 *  API-first approach: calls SportyBet's internal REST API directly to resolve
 *  market/outcome IDs and POST to /orders/share. No Playwright DOM clicking
 *  needed for the booking step — Playwright is only used by loadCode.ts. */

import type { ActionablePick } from "@oracle/notify";
import { mapMarket } from "./marketMap.js";
import {
  type BookAs,
  type PriceDrift,
  type ResolvedSelection,
  resolveSelection,
  type SportyBetEventData,
} from "./resolveSelection.js";

export type { LoadedSlip, RawLeg } from "./loadCode.js";
export { loadBookingCode } from "./loadCode.js";
/** [Phase 6 R8] Re-exported for the runtime's live re-price, which binds the
 *  exact (marketId, specifier, outcome) through the SAME matcher the booking
 *  step uses — one matcher, never two. */
export { type MarketMapping, mapMarket } from "./marketMap.js";
export {
  type BookAs,
  exactNorm,
  type MappedPickTarget,
  resolveSelection,
  type SelectionResolution,
  type SportyBetEventData,
} from "./resolveSelection.js";

const API_BASE = "https://www.sportybet.com/api/ng";
const SHARE_URL = `${API_BASE}/orders/share`;
const EVENT_URL = (eventId: string) =>
  `${API_BASE}/factsCenter/event?eventId=${encodeURIComponent(eventId)}&productId=3&_t=${Date.now()}`;

const HEADERS = {
  "User-Agent":
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
  Accept: "application/json",
  "Content-Type": "application/json",
  Origin: "https://www.sportybet.com",
  Referer: "https://www.sportybet.com/ng/",
};

const FETCH_TIMEOUT_MS = 15_000;

/** [2026-10-03] A leg whose kickoff is closer than this is untradable. Was 45
 *  min, which dropped legs that SportyBet still sells; 10 min still keeps the
 *  share code from landing on a market about to suspend. */
export const KICKOFF_BUFFER_MS = 10 * 60 * 1000;

/** Probe URL for sportybet reachability — [2026-09-06 fix] swapped from the
 *  cutbet endpoint (which answers HTTP 400 in this environment even when the
 *  site is fully reachable — a real 400 IS reachability, so `res.ok` was a
 *  false negative that fail-closed every evening re-booking). getOddsKey is
 *  a cheap product-config endpoint that returns 200 on the live site
 *  (verified live: 200 in ~150ms). Any HTTP response (even 4xx) proves the
 *  site is reachable — a genuine down condition is a fetch-level failure. */
const PROBE_URL =
  "https://www.sportybet.com/api/ng/factsCenter/flexiblebet/v2/getOddsKey?product=3";

/** Fast probe whether SportyBet is reachable (site up, not a local-resolver
 *  outage). Returns {up, statusMs}. Fail-closed to up=false on any error —
 *  a distinct cause from "lake stale/batch missing". */
export async function isSiteUp(timeoutMs = 6_000): Promise<{ up: boolean; statusMs: number }> {
  const t0 = Date.now();
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    const res = await fetch(PROBE_URL, { signal: ctrl.signal });
    clearTimeout(timer);
    return { up: res.ok, statusMs: Date.now() - t0 };
  } catch {
    return { up: false, statusMs: Date.now() - t0 };
  }
}

function fetchWithTimeout(url: string, opts: RequestInit = {}): Promise<Response> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), FETCH_TIMEOUT_MS);
  return fetch(url, { ...opts, signal: ctrl.signal }).finally(() => clearTimeout(timer));
}

/** [2026-10-03 review F2] ActionablePick plus an optional explicit model
 *  probability, set ONLY by slipPolicy.buildSlipTicketPicks. `confidence` is
 *  NOT a reliable p (punt legs carry 0/grade values).
 *
 *  [Phase 6 R7] `pushProb` = P(push) on a push-capable leg, threaded from the
 *  same slip join. See resolveSelection.MappedPickTarget for the conventions. */
export type BookablePick = ActionablePick & {
  modelProb?: number;
  pushProb?: number;
  /** [2026-10-11 — exact bind] The engine's exact SportyBet outcome. When set,
   *  the leg is bound ONLY by exact equality to it (never via mapMarket). */
  bookAs?: BookAs;
};

/** An unbooked pick plus WHY (e.g. "BOOK_AS_NOT_OFFERED", "no_outcome",
 *  "kickoff_too_close", "fetch_failed:http_500"). */
export type UnmatchedPick = BookablePick & { unmatchedReason?: string };

export interface BookedLeg {
  pick: BookablePick;
  selectionLabel: string;
  odds: string;
  /** [2026-09-10 Phase E — booking-slip rendering] SportyBet-facing market
   *  name + selection from the mapMarket mapping (e.g. "Asian Handicap -1" /
   *  "Away (+1.0)", "Corners - Over/Under" / "Over 7.5", "GG/NG" / "Yes") —
   *  the HTML booking-slip section renders the owner's 4-line block format
   *  (selection / fixture / market / odds) straight from these. */
  sportyMarket: string;
  sportySelection: string;
  line?: number;
  /** [2026-10-11] What the live book ACTUALLY bound — read off the live
   *  factsCenter market, not the mapping — so the caller can verify the bind
   *  against what it intended: market id, its `name` and `desc`, specifier,
   *  outcome id, outcome `desc` and the live odds booked. */
  boundMarketId: string;
  boundMarket: string;
  boundMarketDesc: string | null;
  boundSpecifier: string;
  boundOutcomeId: string;
  boundOutcome: string;
  boundOdds: number;
}

export interface BookingResult {
  code: string | null;
  loadUrl: string | null;
  totalOdds: number;
  bookedLegs: BookedLeg[];
  unmatched: UnmatchedPick[];
  bookedAt: string;
  error?: string;
  /** [2026-11-11] True when the failure was the NETWORK, not the market map: every
   *  leg that failed did so on a transport/DNS/resolver error (ENOTFOUND,
   *  ECONNRESET, UND_ERR_*, 5xx/429), so the slip was never actually compared to
   *  the live book. The caption and the report say "network outage" instead of
   *  "no picks could be mapped", and the caller may retry once the wire is back.
   *  This is the 2026-11-11 defect: a 4.5-min DNS outage at booking time was
   *  reported as a mapping failure on 13 slips that had nothing wrong with them. */
  networkDown?: boolean;
  /** [2026-10-03] Every leg whose live price differed from the analysed price:
   *  analysed/live odds, EV at the live price, and whether it was booked. */
  priceDrift?: Array<PriceDrift & { home: string; away: string; market: string }>;
}

/** One attempt at the event fetch, returning either the data or the TRUE
 *  failure reason. [2026-09-19 — booking-code resilience] The old version
 *  swallowed every cause into a bare `null`, so a transient outage and a
 *  settled fixture were indistinguishable in the logs: today's 12:00 report
 *  run lost the ENTIRE slip to a seconds-long network/DNS blip and every one
 *  of the 37 legs reported only "could not fetch event data" — the cause took
 *  hours to identify by hand. The reason string makes the next occurrence
 *  self-diagnosing, and lets the retry below distinguish "worth retrying"
 *  (transport/resolver failure, 408/425/429/5xx) from "retrying cannot help"
 *  (any other HTTP 4xx or a SportyBet business-code rejection).
 *  `retryAfterMs` is the server's `Retry-After` (429/503), when it sent one. */
type EventFetchOnce =
  | { ok: true; data: SportyBetEventData }
  | { ok: false; reason: string; retryAfterMs?: number };

/** Parse a `Retry-After` header: delta-seconds or an HTTP date; null if absent/garbage. */
function retryAfterMsOf(raw: string | null | undefined): number | undefined {
  if (!raw) return undefined;
  const secs = Number(raw);
  if (Number.isFinite(secs) && secs >= 0) return secs * 1000;
  const at = Date.parse(raw);
  return Number.isFinite(at) ? Math.max(0, at - Date.now()) : undefined;
}

async function fetchEventDataOnce(
  eventId: string,
  fetchImpl: (url: string, opts?: RequestInit) => Promise<Response> = fetchWithTimeout
): Promise<EventFetchOnce> {
  try {
    const res = await fetchImpl(EVENT_URL(eventId), { headers: HEADERS });
    if (!res.ok) {
      const ra = retryAfterMsOf(res.headers?.get?.("retry-after"));
      return {
        ok: false,
        reason: `http_${res.status}`,
        ...(ra !== undefined ? { retryAfterMs: ra } : {}),
      };
    }
    const json = (await res.json()) as { bizCode?: number; data?: SportyBetEventData };
    if (json.bizCode !== 10000) return { ok: false, reason: `bizCode_${String(json.bizCode)}` };
    if (!json.data) return { ok: false, reason: "no_data" };
    return { ok: true, data: json.data };
  } catch (err) {
    const e = err as {
      name?: string;
      message?: string;
      cause?: { code?: string; message?: string };
    };
    const detail = e.cause?.code ?? e.cause?.message ?? e.message ?? "unknown";
    return { ok: false, reason: `${e.name ?? "Error"}:${detail}` };
  }
}

/** True when another attempt can plausibly succeed: transport/resolver failures
 *  (reason "<Name>:<detail>"), request timeout / too-early / rate-limit (408, 425,
 *  429) and any 5xx. Every other HTTP 4xx and every `bizCode_*` / `no_data`
 *  answer is the server's deterministic verdict on THIS event, so it is not retried. */
export function isRetryableFetchReason(reason: string): boolean {
  const http = /^http_(\d{3})$/.exec(reason);
  if (http) {
    const code = Number(http[1]);
    return code === 408 || code === 425 || code === 429 || code >= 500;
  }
  return !(reason.startsWith("bizCode_") || reason === "no_data");
}

/** [2026-11-11] True when the reason is the WIRE, not the book: DNS/resolver
 *  (`TypeError:ENOTFOUND`, `EAI_AGAIN`), a dropped/timed-out socket
 *  (`ECONNRESET`, `UND_ERR_CONNECT_TIMEOUT`, `fetch failed`), or a server-side
 *  5xx/429 window. A slip that failed ONLY for these reasons was never compared
 *  to the live market — calling that "no picks could be mapped" is a lie, and on
 *  2026-11-11 it cost 13 bookable slips their codes.
 *
 *  Mirrored by `isTransportFetchReason` in `packages/runtime/src/reprice.ts`
 *  (which cannot import this module without pulling Playwright into every
 *  runtime consumer); `bookingResilience.test.ts` pins both to one list. */
export function isTransportFailure(reason: string | null | undefined): boolean {
  const r = String(reason ?? "").trim();
  if (!r) return false;
  // Deterministic server verdicts on THIS event — not the wire.
  if (r.startsWith("bizCode_") || r === "no_data") return false;
  const http = /^http_(\d{3})$/.exec(r);
  if (http) {
    const code = Number(http[1]);
    return code === 408 || code === 425 || code === 429 || code >= 500;
  }
  if (r === "network_down" || r === "fetch_threw") return true;
  return /ENOTFOUND|EAI_AGAIN|ECONNRESET|ECONNREFUSED|ETIMEDOUT|UND_ERR_|fetch failed|socket hang up|TypeError:/i.test(
    r
  );
}

/** [2026-11-11] True when the failure is the RESOLVER/SOCKET itself rather than an
 *  HTTP status the server chose: those get the longer retry ladder (the wire comes
 *  back, a 503 window does not linger for the same reason and keeps the 4-attempt
 *  policy). `isTransportFailure` is wider on purpose — the outage breaker counts a
 *  5xx window too — so the distinction is made here, once. */
function isNetworkLevelFailure(reason: string): boolean {
  return isTransportFailure(reason) && !/^http_\d{3}$/.test(reason);
}

/** The transport cause shared by EVERY failed leg, or null when at least one leg
 *  failed for a market reason (in which case the book was reachable and the
 *  mapping/selection is the story, not the wire). */
export function transportCauseOf(
  unmatched: ReadonlyArray<{ unmatchedReason?: string }>
): string | null {
  if (!unmatched.length) return null;
  let first: string | null = null;
  for (const u of unmatched) {
    const raw = String(u.unmatchedReason ?? "");
    const inner = raw.startsWith("fetch_failed:") ? raw.slice("fetch_failed:".length) : raw;
    if (!isTransportFailure(inner)) return null;
    first ??= inner;
  }
  return first;
}

/** Retry policy of `fetchEventData`. Defaults: 4 attempts, exponential backoff
 *  from 1.2s (1.2 / 2.4 / 4.8s) with +-25% jitter, capped at 10s, a server
 *  `Retry-After` honoured up to 30s. Injectable so tests need no real waiting. */
export interface EventFetchPolicy {
  maxAttempts?: number;
  baseDelayMs?: number;
  maxDelayMs?: number;
  /** Sleep seam (tests). */
  sleep?: (ms: number) => Promise<void>;
  /** Jitter source in [0, 1) (tests). */
  random?: () => number;
  /** Single-request seam (tests): replaces the real HTTP call. */
  fetchImpl?: (url: string, opts?: RequestInit) => Promise<Response>;
}

const EVENT_FETCH_MAX_ATTEMPTS = 4;
const EVENT_FETCH_RETRY_DELAY_MS = 1_200;
const EVENT_FETCH_MAX_DELAY_MS = 10_000;
const EVENT_FETCH_MAX_RETRY_AFTER_MS = 30_000;
/** [2026-11-11] A DNS/resolver/transport failure gets a longer ladder than an
 *  HTTP one: the wire comes back, a 404 does not. Six spaced attempts ride out a
 *  ~25 s blip per event, and the run-wide cache's outage breaker
 *  (`createLiveFetchCache`) stops the run paying that cost 32 times over. */
const EVENT_FETCH_TRANSPORT_ATTEMPTS = 6;

/** Backoff before attempt `attempt + 1` (attempt is 1-based, the one that just failed). */
export function eventFetchDelayMs(
  attempt: number,
  base: number,
  max: number,
  random: () => number,
  retryAfterMs?: number
): number {
  if (retryAfterMs !== undefined) return Math.min(retryAfterMs, EVENT_FETCH_MAX_RETRY_AFTER_MS);
  const exp = Math.min(max, base * 2 ** (attempt - 1));
  return Math.round(exp * (0.75 + 0.5 * random()));
}

/** Fetch the SportyBet event data for one pick's eventId, retrying transient
 *  failures (transport, 408/425/429/5xx) with exponential backoff + jitter.
 *  A resolver/network hiccup or a rate-limit window clears in seconds, so a few
 *  spaced retries convert a would-be unverified leg into a priced one at
 *  negligible cost; a 4xx or a business-code rejection is deterministic and is
 *  returned immediately. Never throws — the caller logs the reason and decides
 *  (the booking step drops the leg; the live re-price marks it LIVE_UNVERIFIED).
 *
 *  [Phase 6] EXPORTED so the runtime's live re-price reads the live book
 *  through the SAME fetcher the booking step uses — one set of headers,
 *  timeout and retry policy against an endpoint that blocks plain curl. */
export async function fetchEventData(
  eventId: string,
  policy: EventFetchPolicy = {}
): Promise<{ data: SportyBetEventData | null; reason: string | null }> {
  const attempts = Math.max(1, policy.maxAttempts ?? EVENT_FETCH_MAX_ATTEMPTS);
  const base = policy.baseDelayMs ?? EVENT_FETCH_RETRY_DELAY_MS;
  const max = policy.maxDelayMs ?? EVENT_FETCH_MAX_DELAY_MS;
  const sleep = policy.sleep ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  const random = policy.random ?? Math.random;
  let last: Extract<EventFetchOnce, { ok: false }> = { ok: false, reason: "unknown" };
  let limit = attempts;
  for (let attempt = 1; attempt <= limit; attempt++) {
    const r = await fetchEventDataOnce(eventId, policy.fetchImpl);
    if (r.ok) return { data: r.data, reason: null };
    last = r;
    // [2026-11-11] A resolver/socket failure is retried on the longer ladder (the
    // wire comes back); an HTTP 4xx/5xx keeps the 4-attempt policy.
    if (policy.maxAttempts === undefined && isNetworkLevelFailure(r.reason)) {
      limit = Math.max(limit, EVENT_FETCH_TRANSPORT_ATTEMPTS);
    }
    if (!isRetryableFetchReason(r.reason) || attempt >= limit) break;
    await sleep(eventFetchDelayMs(attempt, base, max, random, r.retryAfterMs));
  }
  return { data: null, reason: last.reason };
}

/** Outcome of binding ONE pick against one event's live market list. */
export type BindResult =
  | { ok: true; leg: BookedLeg; selection: ResolvedSelection; drift?: PriceDrift }
  | { ok: false; reason: string; message?: string; drift?: PriceDrift };

/** [2026-10-11] Bind ONE pick to a live (market, specifier, outcome) — pure, no
 *  network. Exported so tests (and the runtime's fakes) drive the REAL booking
 *  bind on mocked event data.
 *
 *  - `pick.bookAs` present ⇒ exact-bind path ONLY: resolveSelection matches the
 *    engine's exact outcome by equality; `mapMarket` is never called, so a leg
 *    whose outcome is not on the book is BOOK_AS_NOT_OFFERED, never re-mapped.
 *  - absent ⇒ the legacy label path (mapMarket → resolveSelection), unchanged.
 *  Either way the returned leg carries what the live book ACTUALLY bound. */
export function bindPick(eventData: SportyBetEventData, pick: BookablePick): BindResult {
  const bookAs = pick.bookAs;
  const mapping = bookAs
    ? { sportyMarket: bookAs.market_name, sportySelection: bookAs.selection_desc }
    : mapMarket(pick.market, pick.side);
  if (!mapping) return { ok: false, reason: "no_mapping" };

  // Never book a leg whose market/outcome/line/odds don't ALL check out —
  // resolveSelection collects every surviving candidate and only returns a
  // match when exactly one distinct (market, outcome) survives every gate.
  // [2026-09-20 — team-relative desc fix] Team-total ladders are published
  // under generic internal names ("Home O/U") with the per-fixture label in
  // the desc ("Man City Over/Under"), so the resolver needs the picked
  // fixture's team names to pin the right side. Feed them from the pick.
  const resolution = resolveSelection(eventData, {
    mapping,
    ...(bookAs ? { bookAs } : {}),
    odds: pick.odds,
    homeTeam: pick.home,
    awayTeam: pick.away,
    // [2026-10-03 review F2] only the explicit slip-path ship p enables the EV rule
    ...(pick.modelProb !== undefined ? { modelProb: pick.modelProb } : {}),
    // [Phase 6 R7] …and only an explicit push share makes that rule push-aware.
    ...(pick.pushProb !== undefined ? { pushProb: pick.pushProb } : {}),
  });
  if (!resolution.matched) {
    const um = resolution.unmatched;
    return {
      ok: false,
      reason: um.reason,
      ...(um.message ? { message: um.message } : {}),
      ...(um.drift ? { drift: um.drift } : {}),
    };
  }
  const sel = resolution.selection;
  const leg: BookedLeg = {
    pick,
    selectionLabel: sel.label,
    odds: String(sel.odds),
    sportyMarket: mapping.sportyMarket,
    sportySelection: mapping.sportySelection,
    ...("line" in mapping && mapping.line != null ? { line: mapping.line } : {}),
    boundMarketId: sel.marketId,
    boundMarket: sel.marketName,
    boundMarketDesc: sel.marketDesc,
    boundSpecifier: sel.specifier,
    boundOutcomeId: sel.outcomeId,
    boundOutcome: sel.outcomeDesc,
    boundOdds: sel.odds,
  };
  return { ok: true, leg, selection: sel, ...(sel.drift ? { drift: sel.drift } : {}) };
}
/** Book all picks as a single accumulator on SportyBet (anonymous, no-stake).
 *  Uses the SportyBet REST API directly — no Playwright needed.
 *  Never throws — returns error in-band so it never blocks report delivery. */
export async function bookAccumulator(
  picks: BookablePick[],
  opts: {
    /** [2026-10-12 review F5] The event fetcher to use (default `fetchEventData`).
     *  The runtime passes its run-wide live-book cache, so an event whose fetch
     *  already failed is not retried (and backed off) again for every slip. */
    fetchEventData?: (
      eventId: string
    ) => Promise<{ data: SportyBetEventData | null; reason: string | null }>;
  } = {}
): Promise<BookingResult> {
  const fetchEvent = opts.fetchEventData ?? ((id: string) => fetchEventData(id));
  const bookedAt = new Date().toISOString();
  const empty: BookingResult = {
    code: null,
    loadUrl: null,
    totalOdds: 0,
    bookedLegs: [],
    unmatched: [...picks],
    bookedAt,
  };

  if (!picks.length) return { ...empty, unmatched: [], error: "no actionable picks to book" };

  const bookedLegs: BookedLeg[] = [];
  const unmatched: UnmatchedPick[] = [];
  const priceDrift: NonNullable<BookingResult["priceDrift"]> = [];
  const selections: Array<{
    eventId: string;
    gameId: string;
    marketId: string;
    specifier: string;
    outcomeId: string;
    odds: number;
  }> = [];

  for (const pick of picks) {
    if (!pick.eventId) {
      process.stderr.write(`[booking] no eventId for ${pick.home} vs ${pick.away} — skipping\n`);
      unmatched.push({ ...pick, unmatchedReason: "no_event_id" });
      continue;
    }

    // [2026-09-19 — resilience] `fetchEventData` now retries a transport-level
    // failure once and reports the TRUE cause, so a network blip no longer
    // silently costs the whole booking code (see its doc comment).
    const fetched = await fetchEvent(pick.eventId);
    if (!fetched.data) {
      process.stderr.write(
        `[booking] could not fetch event data for ${pick.home} vs ${pick.away} (${pick.eventId}) [${fetched.reason ?? "unknown"}]\n`
      );
      unmatched.push({ ...pick, unmatchedReason: `fetch_failed:${fetched.reason ?? "unknown"}` });
      continue;
    }
    const eventData = fetched.data;

    // [2026-09-05 Phase 5] Kickoff-in-future pre-gate: the SportyBet event
    // carries estimateStartTime (epoch ms). A kickoff that already passed (or
    // is inside the 10-min tradability buffer) is untradable — skip the leg
    // rather than bind at a stale price. Absent/undecodable time ⇒ proceed
    // (the sidecar is pre-match by construction).
    const estStart = eventData.estimateStartTime;
    if (typeof estStart === "number" && Number.isFinite(estStart)) {
      const kickoffMs = estStart > 1e12 ? estStart : estStart * 1000; // epoch-ms vs epoch-s
      if (Number.isFinite(kickoffMs) && kickoffMs - Date.now() < KICKOFF_BUFFER_MS) {
        process.stderr.write(
          `[booking] ${pick.home} vs ${pick.away}: kickoff passed or inside ${KICKOFF_BUFFER_MS / 60_000}-min buffer — skipping leg\n`
        );
        unmatched.push({ ...pick, unmatchedReason: "kickoff_too_close" });
        continue;
      }
    }

    const bound = bindPick(eventData, pick);
    if (bound.drift)
      priceDrift.push({ ...bound.drift, home: pick.home, away: pick.away, market: pick.market });
    if (!bound.ok) {
      process.stderr.write(
        `[booking] no market match for ${pick.home} vs ${pick.away}: ${pick.market} / ${pick.side ?? ""} (${bound.reason}${bound.message ? `: ${bound.message}` : ""})\n`
      );
      unmatched.push({ ...pick, unmatchedReason: bound.reason });
      continue;
    }
    bookedLegs.push(bound.leg);
    selections.push({
      eventId: pick.eventId,
      gameId: String(eventData.gameId),
      marketId: bound.selection.marketId,
      specifier: bound.selection.specifier,
      outcomeId: bound.selection.outcomeId,
      odds: bound.selection.odds,
    });
  }
  if (!bookedLegs.length) {
    // [2026-11-11] Say what actually happened. When every failed leg failed on
    // the WIRE, the slip was never compared to the live book: reporting that as
    // "no picks could be mapped to SportyBet selections" sent the owner hunting
    // a mapping bug through 13 slips that were fine (`.tmp/booking_2026-11-11.json`).
    const wire = transportCauseOf(unmatched);
    return {
      ...empty,
      unmatched,
      ...(priceDrift.length ? { priceDrift } : {}),
      ...(wire ? { networkDown: true } : {}),
      error: wire
        ? `booking unavailable - SportyBet unreachable (${wire})`
        : "no picks could be mapped to SportyBet selections",
    };
  }

  try {
    const res = await fetchWithTimeout(SHARE_URL, {
      method: "POST",
      headers: HEADERS,
      body: JSON.stringify({ selections }),
    });
    const json = (await res.json()) as {
      bizCode?: number;
      message?: string;
      data?: { shareCode?: string; shareURL?: string };
    };

    if (json.bizCode !== 10000 || !json.data?.shareCode) {
      return {
        ...empty,
        bookedLegs,
        unmatched,
        ...(priceDrift.length ? { priceDrift } : {}),
        error: json.message ?? "share API returned no code",
      };
    }

    const code = json.data.shareCode;
    const loadUrl = json.data.shareURL ?? `https://www.sportybet.com/ng/?shareCode=${code}`;
    const totalOdds = selections.reduce((acc, s) => acc * s.odds, 1);

    process.stdout.write(
      `[booking] code=${code} legs=${bookedLegs.length} odds=${totalOdds.toFixed(2)}\n`
    );
    return {
      code,
      loadUrl,
      totalOdds,
      bookedLegs,
      unmatched,
      bookedAt,
      ...(priceDrift.length ? { priceDrift } : {}),
    };
  } catch (err) {
    // [2026-11-11] A transport failure on the share POST is the same story as a
    // transport failure on the event reads: the wire, not the slip.
    const msg = err instanceof Error ? err.message : String(err);
    return {
      ...empty,
      bookedLegs,
      unmatched,
      ...(isTransportFailure(msg) ? { networkDown: true } : {}),
      error: isTransportFailure(msg) ? `booking unavailable - SportyBet unreachable (${msg})` : msg,
    };
  }
}
