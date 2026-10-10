import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/** [Phase 6 R8] Live re-price: re-check every board row against the LIVE book
 *  between the scrape and the booking step.
 *
 *  WHY THIS EXISTS. Prices move between the morning scrape and the booking
 *  step (Chapelton DNB 1.36 → 1.54 on 2026-10-05, ~13%). A row that was +EV
 *  at the scrape price can be −EV at the live price, and booking it anyway
 *  books a bet the engine would not take if it saw the price. The re-price
 *  measures the move per row and drops rows whose LIVE EV no longer clears
 *  the track's EV floor — before the slip policy builds codes, so a dropped
 *  row never reaches a ticket.
 *
 *  WHAT IT IS NOT. It is not a second selection: it applies no C/X bars, no
 *  margin bar, no corroboration — only the EV floor at the live price, plus
 *  the suspended check. A row that survives keeps its track, its stake and
 *  its evidence; only its price fields are refreshed.
 *
 *  FAILURE SEMANTICS (the important part). A fetch failure keeps the row:
 *  a network blip must not silently delete picks, and it must not make a
 *  replay non-deterministic (no network in a replay ⇒ every row kept with
 *  `repriceFailed`, byte-identical every run). Only a MEASURED bad price —
 *  live EV below the floor, or a suspended market — drops a row. Every drop
 *  lands in `repriceCensus` with its reason.
 *
 *  Pure except for the injected fetcher: same rows + same live answers ⇒
 *  same output. The pipeline injects the real `fetchEventData` (exported
 *  from @oracle/booking, the SAME fetcher the booking step uses — one set
 *  of headers, timeout and retry policy); tests inject a fake.
 */
export interface RepriceRow {
  eventId?: string | null;
  /** Display label, e.g. "Over 2.5 Goals" — bound via mapMarket. */
  market?: string | null;
  marketType?: string | null;
  /** Fixture names. NOT read by the re-price itself — they ride the row so the
   *  CALLER can build a collision-free join key. Two different fixtures can
   *  carry the same market label (the golden board has four rows reading
   *  "Goal Bounds - Away 1-3"), so `eventId|market|marketType` alone is not a
   *  row identity on any board where eventId is absent. */
  home?: string | null;
  away?: string | null;
  /** Scrape price. */
  odds?: number | null;
  /** Shipped probability (engine convention: P(win ∪ push)). */
  pShip?: number | null;
  /** P(push), when the row carries it explicitly. */
  pPush?: number | null;
  /** Shipped EV at the scrape price — the SAME leg's triple (p, ev, odds) the
   *  push share is recovered from when no explicit pPush rides the row. */
  evShip?: number | null;
  ev?: number | null;
  track?: string | null;
}

export interface RepriceDrop {
  eventId: string | null;
  market: string | null;
  marketType: string | null;
  scrapeOdds: number | null;
  liveOdds: number | null;
  evLive: number | null;
  floor: number | null;
  reason: string;
}

export interface RepriceCensus {
  checked: number;
  kept: number;
  dropped: RepriceDrop[];
  /** Rows kept DESPITE a fetch failure — the price is stale, flagged, kept. */
  fetchFailed: Array<{ eventId: string | null; market: string | null; reason: string }>;
  /** Rows with no eventId: unfetchable, kept, counted separately. */
  skipped: number;
}

export interface RepriceDeps {
  fetchEventData: (eventId: string) => Promise<{ data: unknown | null; reason: string | null }>;
  /** Recover P(push) from the shipped (p, ev, odds) triple — the same identity
   *  the slip path uses. Null when the market cannot push or the triple is
   *  inconsistent. Injected (not imported) so tests can pin it. */
  pushProbOf: (r: {
    marketType?: string | null;
    pShip?: number | null;
    modelProb?: number | null;
    evShip?: number | null;
    ev?: number | null;
    odds?: number | null;
    bookOdds?: number | null;
  }) => number | null;
  /** True when this marketType can push (DNB, whole/quarter AH + totals).
   *  GATES the push-share recovery below: without it an outright market whose
   *  shipped EV merely sits below `p·odds − 1` would have a positive π
   *  fabricated out of the EV gap and be judged on a push-aware EV it has no
   *  push on — understating its EV and dropping a row the floor would keep. */
  isPushCapableMarketType: (marketType: string) => boolean;
  resolveLive: (
    liveData: unknown,
    target: {
      mapping: { family?: string; line?: number };
      odds: number;
      modelProb?: number;
      pushProb?: number;
      skipPriceGuard: true;
    }
  ) => { matched: boolean; liveOdds: number | null; suspended: boolean };
  mapMarket: (
    market: string,
    selection: string | null
  ) => { family?: string; line?: number } | null;
  /** Track EV floor at these odds (value band / banker tolerance). */
  evFloorFor: (track: string | null, odds: number) => number;
  pushAwareEv: (p: number, pushProb: number | null, odds: number) => number;
}

export interface RepriceRowOut extends RepriceRow {
  /** Live price when measured, else the scrape price. */
  liveOdds: number | null;
  /** Push-aware EV at the live price, when both were measurable. */
  evLive: number | null;
  repriceFailed?: boolean;
  repriceSkipped?: boolean;
}

export function emptyRepriceCensus(): RepriceCensus {
  return { checked: 0, kept: 0, dropped: [], fetchFailed: [], skipped: 0 };
}

function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/** [Phase 6] Re-price every row with an eventId; keep the rest untouched.
 *  Sequential fetches (not parallel): the census order is then deterministic
 *  and a burst of 39 concurrent scrapes does not look like an attack. */
export async function repriceBoardRows(
  rows: readonly RepriceRow[],
  deps: RepriceDeps
): Promise<{ rows: RepriceRowOut[]; census: RepriceCensus }> {
  const census = emptyRepriceCensus();
  const out: RepriceRowOut[] = [];
  for (const r of rows) {
    census.checked += 1;
    const eventId = r.eventId ?? null;
    const scrape = num(r.odds);
    if (!eventId) {
      census.skipped += 1;
      census.kept += 1;
      out.push({ ...r, liveOdds: scrape, evLive: null, repriceSkipped: true });
      continue;
    }
    let live: unknown = null;
    try {
      const res = await deps.fetchEventData(eventId);
      live = res.data;
      if (!live) {
        census.fetchFailed.push({
          eventId,
          market: r.market ?? null,
          reason: res.reason ?? "no_data",
        });
        census.kept += 1;
        out.push({ ...r, liveOdds: scrape, evLive: null, repriceFailed: true });
        continue;
      }
    } catch (err) {
      census.fetchFailed.push({
        eventId,
        market: r.market ?? null,
        reason: err instanceof Error ? err.message : "fetch_threw",
      });
      census.kept += 1;
      out.push({ ...r, liveOdds: scrape, evLive: null, repriceFailed: true });
      continue;
    }
    const mapping = deps.mapMarket(String(r.market ?? ""), null);
    if (!mapping) {
      // Unmappable label: the booking step would refuse it too. Keep the row
      // (selection already passed it) but say the re-price could not bind it.
      census.fetchFailed.push({ eventId, market: r.market ?? null, reason: "unmappable" });
      census.kept += 1;
      out.push({ ...r, liveOdds: scrape, evLive: null, repriceFailed: true });
      continue;
    }
    const p = num(r.pShip);
    const resolved = deps.resolveLive(live, {
      mapping,
      odds: scrape ?? 0,
      ...(p != null ? { modelProb: p } : {}),
      ...(num(r.pPush) != null ? { pushProb: num(r.pPush) as number } : {}),
      skipPriceGuard: true,
    });
    if (resolved.suspended) {
      census.dropped.push({
        eventId,
        market: r.market ?? null,
        marketType: r.marketType ?? null,
        scrapeOdds: scrape,
        liveOdds: resolved.liveOdds,
        evLive: null,
        floor: null,
        reason: "suspended at re-price — cannot be booked",
      });
      continue;
    }
    if (resolved.liveOdds == null || !Number.isFinite(resolved.liveOdds)) {
      census.fetchFailed.push({ eventId, market: r.market ?? null, reason: "no_live_price" });
      census.kept += 1;
      out.push({ ...r, liveOdds: scrape, evLive: null, repriceFailed: true });
      continue;
    }
    const liveOdds = resolved.liveOdds;
    // Supported/lean rows are review tiers at 0% stake: measure their drift
    // but never drop them here. They have no EV floor by construction
    // (negative EV is what DEFINES the lean tier), and the booking step still
    // applies its own per-leg price rule. Dropping them on a floor they can
    // never clear would empty both codes on any normal day.
    const track = String(r.track ?? "").toLowerCase();
    const floored = track === "value" || track === "banker";
    let evLive: number | null = null;
    if (p != null && scrape != null) {
      // [Review fix] π comes from the row's explicit pPush when present, else
      // recovered from the shipped (p, ev, odds) triple — the same identity
      // the slip path uses. Judging a push-capable leg on outright EV here
      // would overstate it by π·(live−1) and keep legs the floor should drop.
      // RECOVERY IS GATED ON PUSH CAPABILITY (the dep that was declared but
      // unread until now): π recovered on a market that cannot push is a
      // fabrication, not a measurement — the EV gap alone would imply a
      // positive share and quietly depress the outright EV it is judged on.
      const mt = String(r.marketType ?? "");
      const canPush = mt !== "" && deps.isPushCapableMarketType(mt);
      const pi = canPush
        ? (num(r.pPush) ??
          deps.pushProbOf({
            marketType: r.marketType ?? null,
            pShip: p,
            evShip: num(r.evShip),
            ev: num(r.ev),
            odds: scrape,
          }))
        : null;
      evLive = deps.pushAwareEv(p, pi, liveOdds);
    }
    if (floored && scrape != null && evLive != null) {
      const floor = deps.evFloorFor(track, scrape);
      if (evLive < floor) {
        census.dropped.push({
          eventId,
          market: r.market ?? null,
          marketType: r.marketType ?? null,
          scrapeOdds: scrape,
          liveOdds,
          evLive,
          floor,
          reason:
            `live EV ${(evLive * 100).toFixed(2)}% below the ${track} floor ` +
            `${(floor * 100).toFixed(2)}% at scrape ${scrape} → live ${liveOdds}`,
        });
        continue;
      }
    }
    census.kept += 1;
    out.push({ ...r, liveOdds, evLive });
  }
  return { rows: out, census };
}

/** ORACLE_REPRICE: `off` skips the live re-price step (no fetch, no census key).
 *  Default on: every failure mode keeps the row, so `on` without a network
 *  degrades to the same board with flags set. Note the scope: this flag gates
 *  only the R8 re-price — R7 (push-aware booking EV), the concentration cap
 *  and the lean code always apply. */
export function resolveRepriceMode(raw?: string): "on" | "off" {
  const v = (raw ?? process.env.ORACLE_REPRICE ?? "on").trim().toLowerCase();
  return v === "off" ? "off" : "on";
}

// ─────────────────────────────────────────────────────────────────────────────
// [W5a — METHOD §10.7 / §13.4(h)] Per-slip booking safety.
//
// WHAT IT IS (plain English): the board re-price above judges ROWS against the
// EV floor. This section judges each SLIP right before its code is minted:
//   1. re-fetch every leg's live price and DROP legs whose price fell > 4%,
//      sank under 1.25, vanished, or kick off in < 10 minutes;
//   2. REFILL the slip from its ranked pool (dropped fixtures blacklisted for
//      this slip only), so the next-ranked legs fill the gap;
//   3. after booking, VERIFY SportyBet bound the market + outcome we asked for;
//      a mismatch drops that fixture and the slip is refilled and re-booked;
//   4. repeat up to `booking.max_rounds`; a round with no drop is final.
// Every drop is recorded (fixture, reason, stale vs live odds) for the report.
//
// Every number comes from contract/method_params.json (loadBookingSafetyParams)
// — none is duplicated here. Pure except for the injected deps: tests inject
// fakes, so there is no network in the suite.
// ─────────────────────────────────────────────────────────────────────────────

const HERE = dirname(fileURLToPath(import.meta.url));
/** packages/runtime/{src,dist} → repo root (same resolution engineSlate.ts uses). */
const DEFAULT_REPO_ROOT = resolve(HERE, "..", "..", "..");

export interface BookingSafetyParams {
  /** booking.reprice_min_ratio — drop when live < ratio × stale. */
  repriceMinRatio: number;
  /** booking.odds_min — drop when live < this. */
  oddsMin: number;
  /** kickoff.booking_min_minutes — drop when kickoff − now is below this. */
  bookingMinMinutes: number;
  /** booking.max_rounds — refill/re-book rounds before giving up. */
  maxRounds: number;
  /** caps.max_same_market_per_slip — per market-type cap on one slip. */
  maxSameMarketPerSlip: number;
  /** caps.max_picks — slip size limit. */
  maxPicks: number;
}

/** Read the booking-safety constants from `contract/method_params.json`.
 *  Throws on a missing/non-numeric key: a silent default here would let a
 *  contract edit change nothing, which is exactly the drift the file prevents. */
export function loadBookingSafetyParams(repoRoot: string = DEFAULT_REPO_ROOT): BookingSafetyParams {
  const raw = JSON.parse(
    readFileSync(join(repoRoot, "contract", "method_params.json"), "utf8")
  ) as {
    booking?: Record<string, unknown>;
    kickoff?: Record<string, unknown>;
    caps?: Record<string, unknown>;
  };
  const need = (v: unknown, name: string): number => {
    if (typeof v !== "number" || !Number.isFinite(v)) {
      throw new Error(
        `[booking-safety] contract/method_params.json: ${name} missing or not a number`
      );
    }
    return v;
  };
  return {
    repriceMinRatio: need(raw.booking?.reprice_min_ratio, "booking.reprice_min_ratio"),
    oddsMin: need(raw.booking?.odds_min, "booking.odds_min"),
    bookingMinMinutes: need(raw.kickoff?.booking_min_minutes, "kickoff.booking_min_minutes"),
    maxRounds: need(raw.booking?.max_rounds, "booking.max_rounds"),
    maxSameMarketPerSlip: need(raw.caps?.max_same_market_per_slip, "caps.max_same_market_per_slip"),
    maxPicks: need(raw.caps?.max_picks, "caps.max_picks"),
  };
}

/** The "type" a leg counts under for the per-slip cap (§13.4 c): market id +
 *  line, with every Asian-Handicap rung collapsed into ONE type. */
export function marketCapKey(marketTypeOrLabel: string | null | undefined): string {
  const k = String(marketTypeOrLabel ?? "").trim();
  return /^ah_/i.test(k) || /^(asian handicap|ah)\b/i.test(k) ? "ah" : k.toLowerCase();
}

/** Keep items in order, at most `maxPerType` per cap key and `maxTotal` overall.
 *  `groupOf` lets a caller keep separate pools (e.g. money vs supported rows)
 *  from eating each other's allowance. */
export function applyMarketTypeCap<T>(
  items: readonly T[],
  typeOf: (item: T) => string | null | undefined,
  maxPerType: number,
  maxTotal = Number.POSITIVE_INFINITY,
  groupOf: (item: T) => string = () => ""
): T[] {
  const seen = new Map<string, number>();
  const out: T[] = [];
  for (const it of items) {
    if (out.length >= maxTotal) break;
    const key = `${groupOf(it)}|${marketCapKey(typeOf(it))}`;
    const n = seen.get(key) ?? 0;
    if (n >= maxPerType) continue;
    seen.set(key, n + 1);
    out.push(it);
  }
  return out;
}

/** Minimal leg shape the safety loop reads (a `SlipLeg` satisfies it). */
export interface SafetyLeg {
  /** "Home v Away". */
  fixture: string;
  eventId?: string | null;
  market: string;
  marketType?: string | null;
  /** Stale (analysed) odds. */
  odds: number;
  kickoffUtc?: string | null;
}

/** What `mapMarket` returns that the bound-market check needs (a superset of
 *  the {family, line} the board re-price already reads). */
export interface SafetyMapping {
  family?: string;
  line?: number;
  sportyMarket: string;
  sportySelection: string;
  exact?: { market: string; outcome?: string; band?: { lo: number; hi: number } };
  loose?: boolean;
}

export interface SafetyPickRef {
  home: string;
  away: string;
  market: string;
  eventId?: string;
}

/** One leg as SportyBet reports it bound (mirrors booking's `BookedLeg`).
 *  `boundMarket` / `boundOutcomeId` are OPTIONAL: `BookedLeg` does not carry
 *  them today (the booker reports the MAPPING's market name, not the live
 *  header it bound). When the booker starts emitting them the check uses them. */
export interface SafetyBoundLeg {
  pick: SafetyPickRef;
  /** The bound outcome's live description (booking: `selectionLabel`). */
  selectionLabel: string;
  sportyMarket: string;
  boundMarket?: string;
  boundOutcomeId?: string;
}

export interface SafetyBookOutcome<R = unknown> {
  code: string | null;
  error?: string | null;
  bookedLegs: SafetyBoundLeg[];
  unmatched: SafetyPickRef[];
  /** Caller's own payload (the pipeline keeps its raw booking result here). */
  raw: R;
}

export type SafetyDropReason =
  | "ODDS_DRIFT"
  | "ODDS_BELOW_MIN"
  | "KICKOFF_TOO_CLOSE"
  | "NOT_OFFERED"
  | "UNMAPPABLE"
  | "UNBOOKABLE"
  | "WRONG MARKET BOUND";

export interface SafetyDrop {
  round: number;
  stage: "reprice" | "booked";
  fixture: string;
  eventId: string | null;
  market: string;
  marketType: string | null;
  reason: SafetyDropReason;
  staleOdds: number | null;
  liveOdds: number | null;
  detail: string;
}

export interface SlipSafetyDeps<L extends SafetyLeg, R> {
  fetchEventData: (eventId: string) => Promise<{ data: unknown | null; reason: string | null }>;
  resolveLive: (
    liveData: unknown,
    target: {
      mapping: SafetyMapping;
      odds: number;
      homeTeam?: string;
      awayTeam?: string;
      skipPriceGuard: true;
    }
  ) => { matched: boolean; liveOdds: number | null; suspended: boolean };
  mapMarket: (market: string, selection: string | null) => SafetyMapping | null;
  /** Book the legs (the pipeline wraps its banned/contract filters + bookAccumulator). */
  book: (legs: readonly L[]) => Promise<SafetyBookOutcome<R>>;
  /** Rebuild the slip from its ranked pool without the blacklisted fixtures,
   *  re-applying the slip's own caps and limit. `blacklist` holds eventIds and
   *  "Home v Away" strings; a pool row is excluded when either matches. */
  rebuild: (blacklist: ReadonlySet<string>) => L[];
  now?: () => Date;
  log?: (line: string) => void;
}

export interface SlipSafetyResult<L extends SafetyLeg, R> {
  /** Intended legs of the FINAL round. */
  legs: L[];
  /** The final booking, or null when nothing was booked / rounds ran out. */
  outcome: SafetyBookOutcome<R> | null;
  drops: SafetyDrop[];
  rounds: number;
  /** True when max_rounds ended on a round that still had drops: no code ships. */
  exhausted: boolean;
}

const legId = (l: SafetyLeg): string => `${l.eventId ?? l.fixture}|${l.market}`;

const splitFixture = (fixture: string): { home?: string; away?: string } => {
  const i = fixture.indexOf(" v ");
  return i < 0 ? {} : { home: fixture.slice(0, i), away: fixture.slice(i + 3) };
};

function kickoffMsOf(data: unknown, fallbackIso: string | null | undefined): number | null {
  const est = (data as { estimateStartTime?: unknown } | null)?.estimateStartTime;
  if (typeof est === "number" && Number.isFinite(est)) return est > 1e12 ? est : est * 1000;
  if (fallbackIso) {
    const t = Date.parse(fallbackIso);
    if (Number.isFinite(t)) return t;
  }
  return null;
}

/** Normalise an outcome label for the bound check: case, spacing, brackets and
 *  a trailing ".0" on a line ("+1.0" ≡ "+1") are not identity differences. */
function normOutcome(s: string): string {
  return s
    .toLowerCase()
    .replace(/[()\s]+/g, "")
    .replace(/(\d)\.0+(?!\d)/g, "$1");
}

/** Double Chance codes ↔ SportyBet's outcome descriptions (normalised). */
const DC_ALIAS: Record<string, string> = {
  "1x": "homeordraw",
  x2: "draworaway",
  "12": "homeoraway",
};

/** §10.7(3) bound-market verification for ONE booked leg. Returns null when the
 *  binding is right, else a human-readable mismatch.
 *  - market NAME: exact (trimmed, case-insensitive) equality with the expected
 *    market for the leg's own label — "Draw No Bet" is NOT "2nd Half - Draw No
 *    Bet"; no prefix match.
 *  - OUTCOME: exact equality of the bound outcome description with the expected
 *    outcome (`exact.outcome`, else the mapping's selection), so a side-blind
 *    market name ("Win Either Half" / "Yes") cannot hide a wrong side.
 *  - a live bound header, when the booker supplies one, is compared too. */
export function boundMarketMismatch(
  bound: SafetyBoundLeg,
  expected: SafetyMapping | null
): string | null {
  if (!expected) return "no expected binding for the leg's market";
  const eq = (a: string, b: string): boolean => a.trim().toLowerCase() === b.trim().toLowerCase();
  if (!eq(bound.sportyMarket, expected.sportyMarket)) {
    return `market "${bound.sportyMarket}" bound, "${expected.sportyMarket}" intended`;
  }
  if (bound.boundMarket != null) {
    const want = expected.exact?.market ?? expected.sportyMarket;
    if (!eq(bound.boundMarket, want)) {
      return `bound header "${bound.boundMarket}", "${want}" intended`;
    }
  }
  // Goal-bounds bands and loose catalogue matches carry their identity in the
  // header / a fuzzy search, not in an outcome name: market checks only.
  if (expected.exact?.band || expected.loose) return null;
  const wantOutcome = expected.exact?.outcome ?? expected.sportySelection;
  const got = normOutcome(bound.selectionLabel);
  const want = normOutcome(wantOutcome);
  if (got !== want && got !== (DC_ALIAS[want] ?? want)) {
    return `outcome "${bound.selectionLabel}" bound, "${wantOutcome}" intended`;
  }
  return null;
}

type FetchResult = { data: unknown | null; reason: string | null };
type LegCheck =
  | { ok: true; liveOdds: number | null }
  | { ok: false; drop: Omit<SafetyDrop, "round" | "stage"> };

/** Step 1: re-price ONE leg against the live book. A fetch failure KEEPS the
 *  leg (a network blip must not delete picks; the booker re-fetches and reports
 *  it unbookable if it truly cannot be priced). */
async function checkLegLive<L extends SafetyLeg>(
  leg: L,
  deps: Pick<SlipSafetyDeps<L, unknown>, "fetchEventData" | "resolveLive" | "mapMarket">,
  params: BookingSafetyParams,
  nowMs: number,
  eventCache: Map<string, Promise<FetchResult>>
): Promise<LegCheck> {
  const base = {
    fixture: leg.fixture,
    eventId: leg.eventId ?? null,
    market: leg.market,
    marketType: leg.marketType ?? null,
    staleOdds: Number.isFinite(leg.odds) ? leg.odds : null,
  };
  const minMs = params.bookingMinMinutes * 60_000;
  const kickoffDrop = (ko: number): LegCheck => ({
    ok: false,
    drop: {
      ...base,
      reason: "KICKOFF_TOO_CLOSE",
      liveOdds: null,
      detail: `kickoff in ${((ko - nowMs) / 60_000).toFixed(1)} min (< ${params.bookingMinMinutes})`,
    },
  });
  const ko0 = kickoffMsOf(null, leg.kickoffUtc);
  if (ko0 != null && ko0 - nowMs < minMs) return kickoffDrop(ko0);
  const eventId = leg.eventId;
  if (!eventId) return { ok: true, liveOdds: null };

  let fetched = eventCache.get(eventId);
  if (!fetched) {
    fetched = (async (): Promise<FetchResult> => {
      try {
        return await deps.fetchEventData(eventId);
      } catch (err) {
        return { data: null, reason: err instanceof Error ? err.message : "fetch_threw" };
      }
    })();
    eventCache.set(eventId, fetched);
  }
  const { data } = await fetched;
  if (!data) return { ok: true, liveOdds: null };

  const koLive = kickoffMsOf(data, leg.kickoffUtc);
  if (koLive != null && koLive - nowMs < minMs) return kickoffDrop(koLive);

  const mapping = deps.mapMarket(leg.market, null);
  if (!mapping) {
    return {
      ok: false,
      drop: {
        ...base,
        reason: "UNMAPPABLE",
        liveOdds: null,
        detail: "no SportyBet market mapping",
      },
    };
  }
  const { home, away } = splitFixture(leg.fixture);
  const res = deps.resolveLive(data, {
    mapping,
    odds: leg.odds,
    ...(home ? { homeTeam: home } : {}),
    ...(away ? { awayTeam: away } : {}),
    skipPriceGuard: true,
  });
  if (!res.matched || res.liveOdds == null || !Number.isFinite(res.liveOdds)) {
    return {
      ok: false,
      drop: {
        ...base,
        reason: "NOT_OFFERED",
        liveOdds: null,
        detail: res.suspended ? "market suspended" : "market/outcome no longer offered",
      },
    };
  }
  const live = res.liveOdds;
  if (live < params.oddsMin) {
    return {
      ok: false,
      drop: {
        ...base,
        reason: "ODDS_BELOW_MIN",
        liveOdds: live,
        detail: `live ${live} < odds_min ${params.oddsMin}`,
      },
    };
  }
  if (live < params.repriceMinRatio * leg.odds) {
    return {
      ok: false,
      drop: {
        ...base,
        reason: "ODDS_DRIFT",
        liveOdds: live,
        detail:
          `live ${live} < ${params.repriceMinRatio} x stale ${leg.odds} ` +
          `(ratio ${(live / leg.odds).toFixed(3)})`,
      },
    };
  }
  return { ok: true, liveOdds: live };
}

/** §10.7 end to end for ONE slip: re-price → (drop, refill) → book → verify the
 *  bound market → (drop, refill, re-book) … up to `maxRounds`. A round with no
 *  drop is final. With no drops at all this books the initial legs exactly once
 *  — the pre-W5a behaviour. A leg is never re-bound to another market. */
export async function bookSlipWithSafety<L extends SafetyLeg, R>(
  initialLegs: readonly L[],
  deps: SlipSafetyDeps<L, R>,
  params: BookingSafetyParams
): Promise<SlipSafetyResult<L, R>> {
  const now = deps.now ?? (() => new Date());
  const log = deps.log ?? ((line: string) => process.stderr.write(`${line}\n`));
  const capLegs = (ls: readonly L[]): L[] =>
    applyMarketTypeCap(
      ls,
      (l) => l.marketType ?? l.market,
      params.maxSameMarketPerSlip,
      params.maxPicks
    );
  const drops: SafetyDrop[] = [];
  const blacklist = new Set<string>();
  const passed = new Set<string>();
  let legs = capLegs(initialLegs);
  let rounds = 0;

  const dropAndRefill = (found: SafetyDrop[]): void => {
    for (const d of found) {
      drops.push(d);
      log(
        `[booking-safety] DROP ${d.fixture} | ${d.market} | ${d.reason} | ` +
          `stale ${d.staleOdds ?? "n/a"} live ${d.liveOdds ?? "n/a"} | ${d.detail} ` +
          `(round ${d.round}, ${d.stage})`
      );
      if (d.eventId) blacklist.add(d.eventId);
      blacklist.add(d.fixture);
    }
    legs = capLegs(deps.rebuild(blacklist));
  };

  for (let round = 1; round <= params.maxRounds; round++) {
    rounds = round;
    if (legs.length === 0) return { legs, outcome: null, drops, rounds, exhausted: false };

    // 1. live re-price of every leg not already cleared on this slip
    const eventCache = new Map<string, Promise<FetchResult>>();
    const priceDrops: SafetyDrop[] = [];
    for (const leg of legs) {
      if (passed.has(legId(leg))) continue;
      const chk = await checkLegLive(leg, deps, params, now().getTime(), eventCache);
      if (chk.ok) passed.add(legId(leg));
      else priceDrops.push({ ...chk.drop, round, stage: "reprice" });
    }
    if (priceDrops.length > 0) {
      dropAndRefill(priceDrops);
      if (round === params.maxRounds)
        return { legs, outcome: null, drops, rounds, exhausted: true };
      continue;
    }

    // 2. book
    const out = await deps.book(legs);

    // 3. bound-market verification (+ legs the booker could not bind at all)
    const roundLegs = legs;
    const legFor = (p: SafetyPickRef): L | undefined =>
      roundLegs.find((l) => {
        if (l.market !== p.market) return false;
        if (l.eventId && p.eventId) return l.eventId === p.eventId;
        return l.fixture === `${p.home} v ${p.away}`;
      });
    const bookedDrops: SafetyDrop[] = [];
    const flagged = new Set<L>();
    const flag = (leg: L, reason: SafetyDropReason, detail: string): void => {
      flagged.add(leg);
      bookedDrops.push({
        round,
        stage: "booked",
        fixture: leg.fixture,
        eventId: leg.eventId ?? null,
        market: leg.market,
        marketType: leg.marketType ?? null,
        reason,
        staleOdds: Number.isFinite(leg.odds) ? leg.odds : null,
        liveOdds: null,
        detail,
      });
    };
    for (const bl of out.bookedLegs) {
      const leg = legFor(bl.pick);
      if (!leg || flagged.has(leg)) continue;
      const why = boundMarketMismatch(bl, deps.mapMarket(leg.market, null));
      if (why) flag(leg, "WRONG MARKET BOUND", why);
    }
    // Unbookable legs only drive a refill when the booker demonstrably works
    // (at least one leg bound): an outage must not burn every round.
    if (out.bookedLegs.length > 0) {
      for (const u of out.unmatched) {
        const leg = legFor(u);
        if (leg && !flagged.has(leg)) flag(leg, "UNBOOKABLE", "booker could not bind the leg");
      }
    }
    if (bookedDrops.length === 0) return { legs, outcome: out, drops, rounds, exhausted: false };
    dropAndRefill(bookedDrops);
    if (round === params.maxRounds) return { legs, outcome: null, drops, rounds, exhausted: true };
  }
  return { legs, outcome: null, drops, rounds, exhausted: true };
}
