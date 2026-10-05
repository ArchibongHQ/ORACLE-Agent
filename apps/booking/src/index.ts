/** @oracle/booking — anonymous SportyBet accumulator booking agent.
 *  No login, no stake, no real money. Generates a shareable booking code only.
 *
 *  API-first approach: calls SportyBet's internal REST API directly to resolve
 *  market/outcome IDs and POST to /orders/share. No Playwright DOM clicking
 *  needed for the booking step — Playwright is only used by loadCode.ts. */

import type { ActionablePick } from "@oracle/notify";
import { mapMarket } from "./marketMap.js";
import { type PriceDrift, resolveSelection, type SportyBetEventData } from "./resolveSelection.js";

export type { LoadedSlip, RawLeg } from "./loadCode.js";
export { loadBookingCode } from "./loadCode.js";
/** [Phase 6 R8] Re-exported for the runtime's live re-price, which binds the
 *  exact (marketId, specifier, outcome) through the SAME matcher the booking
 *  step uses — one matcher, never two. */
export { mapMarket, type MarketMapping } from "./marketMap.js";
export {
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
export type BookablePick = ActionablePick & { modelProb?: number; pushProb?: number };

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
}

export interface BookingResult {
  code: string | null;
  loadUrl: string | null;
  totalOdds: number;
  bookedLegs: BookedLeg[];
  unmatched: ActionablePick[];
  bookedAt: string;
  error?: string;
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
 *  (transport/resolver failure) from "retrying cannot help" (HTTP 4xx or a
 *  SportyBet business-code rejection). */
async function fetchEventDataOnce(
  eventId: string
): Promise<{ ok: true; data: SportyBetEventData } | { ok: false; reason: string }> {
  try {
    const res = await fetchWithTimeout(EVENT_URL(eventId), { headers: HEADERS });
    if (!res.ok) return { ok: false, reason: `http_${res.status}` };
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

/** Fetch the SportyBet event data for one pick's eventId, with ONE bounded
 *  retry for transport-level failures. A resolver/network hiccup clears in
 *  well under a second, so a single retry converts a would-be lost slip into
 *  a booked one at negligible cost; a 4xx or a business-code rejection is
 *  deterministic and is returned immediately without retrying. Never throws —
 *  the caller logs the reason and drops the leg, so booking can still fail
 *  without blocking report delivery. */
const EVENT_FETCH_RETRY_DELAY_MS = 1_200;

/** [Phase 6] EXPORTED (was module-private) so the runtime's live re-price reads
 *  the live book through the SAME fetcher the booking step uses — its exact
 *  `HEADERS`, `EVENT_URL`, `FETCH_TIMEOUT_MS` (15s) and one-retry-at-1200ms
 *  transport retry. A second fetcher here would be a second set of headers,
 *  timeout and retry policy against an endpoint that blocks plain curl, and the
 *  two would drift on the first incident. Returns in-band, never throws. */
export async function fetchEventData(
  eventId: string
): Promise<{ data: SportyBetEventData | null; reason: string | null }> {
  const first = await fetchEventDataOnce(eventId);
  if (first.ok) return { data: first.data, reason: null };

  const deterministic = /^http_4\d\d$/.test(first.reason) || first.reason.startsWith("bizCode_");
  if (deterministic) return { data: null, reason: first.reason };

  await new Promise((r) => setTimeout(r, EVENT_FETCH_RETRY_DELAY_MS));
  const second = await fetchEventDataOnce(eventId);
  return second.ok ? { data: second.data, reason: null } : { data: null, reason: second.reason };
}

/** Book all picks as a single accumulator on SportyBet (anonymous, no-stake).
 *  Uses the SportyBet REST API directly — no Playwright needed.
 *  Never throws — returns error in-band so it never blocks report delivery. */
export async function bookAccumulator(picks: BookablePick[]): Promise<BookingResult> {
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
  const unmatched: ActionablePick[] = [];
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
      unmatched.push(pick);
      continue;
    }

    // [2026-09-19 — resilience] `fetchEventData` now retries a transport-level
    // failure once and reports the TRUE cause, so a network blip no longer
    // silently costs the whole booking code (see its doc comment).
    const fetched = await fetchEventData(pick.eventId);
    if (!fetched.data) {
      process.stderr.write(
        `[booking] could not fetch event data for ${pick.home} vs ${pick.away} (${pick.eventId}) [${fetched.reason ?? "unknown"}]\n`
      );
      unmatched.push(pick);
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
        unmatched.push(pick);
        continue;
      }
    }

    const mapping = mapMarket(pick.market, pick.side);
    if (!mapping) {
      process.stderr.write(
        `[booking] no market mapping for ${pick.home} vs ${pick.away}: ${pick.market} / ${pick.side ?? ""}\n`
      );
      unmatched.push(pick);
      continue;
    }

    // Never book a leg whose market/outcome/line/odds don't ALL check out —
    // resolveSelection collects every surviving candidate and only returns a
    // match when exactly one distinct (market, outcome) survives every gate
    // (see apps/booking/src/resolveSelection.ts). More unmatched legs is the
    // accepted trade-off for eliminating wrong-market binds.
    // [2026-09-20 — team-relative desc fix] Team-total ladders are published
    // under generic internal names ("Home O/U") with the per-fixture label in
    // the desc ("Man City Over/Under"), so the resolver needs the picked
    // fixture's team names to pin the right side. Feed them from the pick.
    const resolution = resolveSelection(eventData, {
      mapping,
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
      if (um.drift)
        priceDrift.push({ ...um.drift, home: pick.home, away: pick.away, market: pick.market });
      process.stderr.write(
        `[booking] no market match for ${pick.home} vs ${pick.away}: ${pick.market} / ${pick.side ?? ""} (${um.reason}${um.message ? `: ${um.message}` : ""})\n`
      );
      unmatched.push(pick);
      continue;
    }

    const sel = resolution.selection;
    if (sel.drift)
      priceDrift.push({ ...sel.drift, home: pick.home, away: pick.away, market: pick.market });
    bookedLegs.push({
      pick,
      selectionLabel: sel.label,
      odds: String(sel.odds),
      sportyMarket: mapping.sportyMarket,
      sportySelection: mapping.sportySelection,
      ...(mapping.line != null ? { line: mapping.line } : {}),
    });
    selections.push({
      eventId: pick.eventId,
      gameId: String(eventData.gameId),
      marketId: sel.marketId,
      specifier: sel.specifier,
      outcomeId: sel.outcomeId,
      odds: sel.odds,
    });
  }

  if (!bookedLegs.length) {
    return {
      ...empty,
      unmatched,
      ...(priceDrift.length ? { priceDrift } : {}),
      error: "no picks could be mapped to SportyBet selections",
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
    return {
      ...empty,
      bookedLegs,
      unmatched,
      error: err instanceof Error ? err.message : String(err),
    };
  }
}
