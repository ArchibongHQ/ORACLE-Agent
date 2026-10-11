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

/** The engine's exact SportyBet outcome for a leg (directive `book_as`). */
export interface BookAsIntent {
  market_name: string;
  specifier: string;
  selection_desc: string;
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
  /** [2026-10-11] Directive legs: the exact outcome to book. When present the
   *  live re-price resolves THIS outcome (no label mapping) and the bound-market
   *  check compares it with what the booker reports it bound. */
  bookAs?: BookAsIntent | null;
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
  /** Why the booker could not bind it (booking's `UnmatchedPick`). */
  unmatchedReason?: string;
}

/** One leg as SportyBet reports it bound (mirrors booking's `BookedLeg`).
 *  [2026-10-11] The `bound*` fields are what the live book ACTUALLY bound (the
 *  booker reads them off the live market); the check below compares them with
 *  the leg's intent. Optional in the type so a legacy caller still compiles. */
export interface SafetyBoundLeg {
  pick: SafetyPickRef;
  /** The bound outcome's live description (booking: `selectionLabel`). */
  selectionLabel: string;
  sportyMarket: string;
  boundMarketId?: string;
  /** Live market `name`. */
  boundMarket?: string;
  /** Live market `desc` (some markets carry the real label here). */
  boundMarketDesc?: string | null;
  boundSpecifier?: string;
  boundOutcomeId?: string;
  /** Live outcome `desc`. */
  boundOutcome?: string;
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
  /** The leg's exact `book_as` outcome is not on the live book. */
  | "BOOK_AS_NOT_OFFERED"
  | "UNMAPPABLE"
  | "UNBOOKABLE"
  /** The leg never reached the booker's answer at all (filtered before booking:
   *  banned event, non-contract AH, no eventId, ...) — was silently lost. */
  | "NOT_SUBMITTED"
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
      /** Present for a directive leg: resolve this exact outcome, nothing else. */
      bookAs?: BookAsIntent;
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
    .replace(/−/g, "-")
    .replace(/[()\s]+/g, "")
    .replace(/(\d)\.0+(?!\d)/g, "$1");
}

/** Legacy label codes ↔ SportyBet's outcome descriptions (normalised):
 *  Double Chance codes, and the 1X2 codes "1"/"X"/"2" (e.g. the first-half
 *  mapping's "X" binds the live "Draw"). */
const OUTCOME_ALIAS: Record<string, string> = {
  "1x": "homeordraw",
  x2: "draworaway",
  "12": "homeoraway",
  "1": "home",
  x: "draw",
  "2": "away",
};

/** Exact-equality normaliser (same rule as the booker's exact bind): unicode
 *  minus → "-", whitespace runs → one space, trimmed, lowercased. */
function exactNorm(s: string | null | undefined): string {
  return String(s ?? "")
    .replace(/−/g, "-")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
}

/** `total=2.50|hcp=−1` → `hcp=-1|total=2.5`: key order and number spelling are
 *  not identity differences; a different value is. */
function canonSpec(spec: string | null | undefined): string {
  return exactNorm(spec)
    .split("|")
    .map((kv) => kv.trim())
    .filter(Boolean)
    .map((kv) => {
      const eq = kv.indexOf("=");
      const k = (eq < 0 ? kv : kv.slice(0, eq)).trim();
      const v = eq < 0 ? "" : kv.slice(eq + 1).trim();
      const n = Number(v);
      return `${k}=${v !== "" && /^[+-]?\d+(?:\.\d+)?$/.test(v) && Number.isFinite(n) ? String(n) : v}`;
    })
    .sort()
    .join("|");
}

interface AhSideLine {
  side: "home" | "away";
  line: number;
}

/** Parse a SportyBet Asian-handicap outcome "Away (+0.5)" / "Home (-1.0)" /
 *  "Home (0)" into side + SIGNED side-relative line. Strict: the line must be in
 *  brackets and a non-zero line must carry its sign — "Away 0.5" (a label, sign
 *  lost) is NOT a valid AH intent and never compares equal. */
export function parseAhOutcome(raw: string | null | undefined): AhSideLine | null {
  const m = /^(home|away) ?\( ?([+-]?)(\d+(?:\.\d+)?) ?\)$/.exec(exactNorm(raw));
  if (!m) return null;
  const mag = Number(m[3]);
  if (!Number.isFinite(mag)) return null;
  if (mag !== 0 && m[2] === "") return null;
  return { side: m[1] === "away" ? "away" : "home", line: m[2] === "-" ? -mag : mag };
}

const isAhIntent = (b: BookAsIntent): boolean =>
  exactNorm(b.market_name) === "handicap" || /^(home|away)\s*\(/i.test(b.selection_desc.trim());

/** [2026-10-11 — review findings 1+3] §10.7(3) for a DIRECTIVE leg: does what
 *  the booker reports it ACTUALLY bound (live market name/desc, specifier,
 *  outcome desc) equal the engine's `book_as`? Null when it does, else why.
 *  Missing bound fields are a mismatch: an unverifiable bind is not booked.
 *  AH outcomes compare by parsed side + signed line ("Away (+0.5)" ≡ away,
 *  +0.5), everything else by exact equality (whitespace/case/unicode minus). */
export function bookAsBindMismatch(bound: SafetyBoundLeg, want: BookAsIntent): string | null {
  if (bound.boundMarket == null || bound.boundSpecifier == null || bound.boundOutcome == null) {
    return "booker did not report the live market/outcome it bound";
  }
  const wm = exactNorm(want.market_name);
  if (exactNorm(bound.boundMarket) !== wm && exactNorm(bound.boundMarketDesc) !== wm) {
    return `market "${bound.boundMarket}" bound, "${want.market_name}" intended`;
  }
  if (canonSpec(bound.boundSpecifier) !== canonSpec(want.specifier)) {
    return `specifier "${bound.boundSpecifier}" bound, "${want.specifier}" intended`;
  }
  if (isAhIntent(want)) {
    const w = parseAhOutcome(want.selection_desc);
    if (!w) return `book_as outcome "${want.selection_desc}" is not a signed AH side (line)`;
    const g = parseAhOutcome(bound.boundOutcome);
    if (!g || g.side !== w.side || Math.abs(g.line - w.line) > 1e-9) {
      return `outcome "${bound.boundOutcome}" bound, "${want.selection_desc}" intended`;
    }
    return null;
  }
  if (exactNorm(bound.boundOutcome) !== exactNorm(want.selection_desc)) {
    return `outcome "${bound.boundOutcome}" bound, "${want.selection_desc}" intended`;
  }
  return null;
}

/** Header normaliser for the LEGACY label check (punctuation → space, as the
 *  resolver's own header matcher does): "Corners - Over/Under" ≡ "Corners Over/Under". */
const headerNorm = (s: string | null | undefined): string =>
  String(s ?? "")
    .toLowerCase()
    .replace(/[^a-z0-9.\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();

/** Live headers the legacy label names are published under (mirrors the
 *  resolver's HEADER_ALIASES + its team-relative "Home O/U"/"Away O/U" gate). */
const LEGACY_HEADER_ALIASES: Readonly<Record<string, readonly string[]>> = Object.fromEntries(
  (
    [
      ["Both Teams to Score", ["GG/NG"]],
      ["Asian Handicap", ["Handicap"]],
      ["2nd Half - Over/Under", ["2nd Half - Total"]],
      ["Home Team Total", ["Home O/U"]],
      ["Away Team Total", ["Away O/U"]],
    ] as const
  ).map(([k, v]) => [headerNorm(k), v.map(headerNorm)])
);

const legacyHeaderOk = (got: string | null | undefined, want: string): boolean => {
  const g = headerNorm(got);
  const w = headerNorm(want);
  return g !== "" && (g === w || (LEGACY_HEADER_ALIASES[w]?.includes(g) ?? false));
};

/** §10.7(3) bound-market verification for ONE legacy (label-mapped) booked leg.
 *  Returns null when the binding is right, else a human-readable mismatch.
 *  - market NAME: exact (trimmed, case-insensitive) equality with the expected
 *    market for the leg's own label — "Draw No Bet" is NOT "2nd Half - Draw No
 *    Bet"; no prefix match.
 *  - the LIVE bound header (when the booker reports it) must be the expected
 *    market or one of its documented live aliases — a prefix variant such as
 *    "Over/Under - Early Goals" is a different bet;
 *  - OUTCOME: the live bound outcome must equal the expected outcome
 *    (`exact.outcome`, else the mapping's selection), with DC / 1X2 code
 *    aliases, AH by side + signed line, Goal-Bounds bands by (lo, hi). */
export function boundMarketMismatch(
  bound: SafetyBoundLeg,
  expected: SafetyMapping | null
): string | null {
  if (!expected) return "no expected binding for the leg's market";
  const eq = (a: string, b: string): boolean => a.trim().toLowerCase() === b.trim().toLowerCase();
  if (!eq(bound.sportyMarket, expected.sportyMarket)) {
    return `market "${bound.sportyMarket}" bound, "${expected.sportyMarket}" intended`;
  }
  if (expected.loose) return null; // loose catalogue match: identity is the fuzzy search itself
  if (bound.boundMarket != null) {
    const want = expected.exact?.market ?? expected.sportyMarket;
    if (!legacyHeaderOk(bound.boundMarket, want) && !legacyHeaderOk(bound.boundMarketDesc, want)) {
      return `bound header "${bound.boundMarket}", "${want}" intended`;
    }
  }
  const gotLabel = bound.boundOutcome ?? bound.selectionLabel;
  const band = expected.exact?.band;
  if (band) {
    const bm = /^\s*(\d+)\s*-\s*(\d+)\s*\+?\s*$/.exec(gotLabel);
    return bm && Number(bm[1]) === band.lo && Number(bm[2]) === band.hi
      ? null
      : `outcome "${gotLabel}" bound, band ${band.lo}-${band.hi} intended`;
  }
  if (expected.family === "asian_handicap" && expected.line != null) {
    const side = /^\s*(home|away)\b/i.exec(expected.sportySelection)?.[1]?.toLowerCase();
    const got = parseAhOutcome(gotLabel);
    return side && got && got.side === side && Math.abs(got.line - expected.line) < 1e-9
      ? null
      : `outcome "${gotLabel}" bound, "${expected.sportySelection}" intended`;
  }
  const wantOutcome = expected.exact?.outcome ?? expected.sportySelection;
  const got = normOutcome(gotLabel);
  const want = normOutcome(wantOutcome);
  if (got !== want && got !== (OUTCOME_ALIAS[want] ?? want)) {
    return `outcome "${gotLabel}" bound, "${wantOutcome}" intended`;
  }
  return null;
}

type FetchResult = { data: unknown | null; reason: string | null };
type LegCheck =
  | { ok: true; liveOdds: number | null }
  | { ok: false; drop: Omit<SafetyDrop, "round" | "stage"> };

/** Step 1: re-price ONE leg against the live book. A fetch failure KEEPS the
 *  leg (a network blip must not delete picks; the booker re-fetches and reports
 *  it unbookable if it truly cannot be priced). The kickoff buffer is checked
 *  FIRST and without a fetch, from the scrape kickoff and the last LIVE kickoff
 *  seen for the event (`liveKickoff`, carried across rounds). */
async function checkLegLive<L extends SafetyLeg>(
  leg: L,
  deps: Pick<SlipSafetyDeps<L, unknown>, "fetchEventData" | "resolveLive" | "mapMarket">,
  params: BookingSafetyParams,
  nowMs: number,
  eventCache: Map<string, Promise<FetchResult>>,
  liveKickoff: Map<string, number>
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
  const eventId = leg.eventId;
  const ko0 = (eventId ? liveKickoff.get(eventId) : undefined) ?? kickoffMsOf(null, leg.kickoffUtc);
  if (ko0 != null && ko0 - nowMs < minMs) return kickoffDrop(ko0);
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
  if (koLive != null) liveKickoff.set(eventId, koLive);
  if (koLive != null && koLive - nowMs < minMs) return kickoffDrop(koLive);

  const bookAs = leg.bookAs ?? null;
  const mapping: SafetyMapping | null = bookAs
    ? { sportyMarket: bookAs.market_name, sportySelection: bookAs.selection_desc }
    : deps.mapMarket(leg.market, null);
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
    ...(bookAs ? { bookAs } : {}),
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
        reason: bookAs && !res.suspended ? "BOOK_AS_NOT_OFFERED" : "NOT_OFFERED",
        liveOdds: null,
        detail: res.suspended
          ? "market suspended"
          : bookAs
            ? `book_as ${bookAs.market_name} | ${bookAs.specifier} | ${bookAs.selection_desc} not on the live book`
            : "market/outcome no longer offered",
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
 *  — the pre-W5a behaviour. A leg is never re-bound to another market.
 *
 *  [2026-10-11 — review finding 4] EVERY round re-checks the kickoff buffer and
 *  re-prices EVERY leg (not only refills), so the round that books has priced
 *  all of its legs in that round and a leg that crossed the 10-minute buffer
 *  while earlier rounds ran is dropped.
 *  [2026-10-11 — review finding 9] No leg is lost silently: every intended leg
 *  must come back booked or unmatched; one that is in neither list (filtered
 *  out before booking) is a NOT_SUBMITTED drop. When NO leg bound (an outage or
 *  nothing bindable) every unmatched/lost leg is still recorded as a drop, but
 *  the slip is not refilled (an outage must not burn every round). */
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
  const liveKickoff = new Map<string, number>();
  let legs = capLegs(initialLegs);
  let rounds = 0;

  const record = (d: SafetyDrop): void => {
    drops.push(d);
    log(
      `[booking-safety] DROP ${d.fixture} | ${d.market} | ${d.reason} | ` +
        `stale ${d.staleOdds ?? "n/a"} live ${d.liveOdds ?? "n/a"} | ${d.detail} ` +
        `(round ${d.round}, ${d.stage})`
    );
  };
  const dropAndRefill = (found: SafetyDrop[]): void => {
    for (const d of found) {
      record(d);
      if (d.eventId) blacklist.add(d.eventId);
      blacklist.add(d.fixture);
    }
    legs = capLegs(deps.rebuild(blacklist));
  };

  for (let round = 1; round <= params.maxRounds; round++) {
    rounds = round;
    if (legs.length === 0) return { legs, outcome: null, drops, rounds, exhausted: false };

    // 1. kickoff buffer + live re-price of EVERY leg on the slip, this round
    const eventCache = new Map<string, Promise<FetchResult>>();
    const priceDrops: SafetyDrop[] = [];
    for (const leg of legs) {
      const chk = await checkLegLive(leg, deps, params, now().getTime(), eventCache, liveKickoff);
      if (!chk.ok) priceDrops.push({ ...chk.drop, round, stage: "reprice" });
    }
    if (priceDrops.length > 0) {
      dropAndRefill(priceDrops);
      if (round === params.maxRounds)
        return { legs, outcome: null, drops, rounds, exhausted: true };
      continue;
    }

    // 2. book
    const out = await deps.book(legs);

    // 3. bound-market verification (+ legs the booker could not bind at all,
    //    + legs that silently vanished between the slip and the booker's answer)
    const roundLegs = legs;
    const legFor = (p: SafetyPickRef): L | undefined =>
      roundLegs.find((l) => {
        if (l.market !== p.market) return false;
        if (l.eventId && p.eventId) return l.eventId === p.eventId;
        return l.fixture === `${p.home} v ${p.away}`;
      });
    const bookedDrops: SafetyDrop[] = [];
    const flagged = new Set<L>();
    const answered = new Set<L>();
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
      if (!leg) continue;
      answered.add(leg);
      if (flagged.has(leg)) continue;
      const why = leg.bookAs
        ? bookAsBindMismatch(bl, leg.bookAs)
        : boundMarketMismatch(bl, deps.mapMarket(leg.market, null));
      if (why) flag(leg, "WRONG MARKET BOUND", why);
    }
    for (const u of out.unmatched) {
      const leg = legFor(u);
      if (!leg) continue;
      answered.add(leg);
      if (flagged.has(leg)) continue;
      flag(
        leg,
        u.unmatchedReason === "BOOK_AS_NOT_OFFERED" ? "BOOK_AS_NOT_OFFERED" : "UNBOOKABLE",
        `booker could not bind the leg${u.unmatchedReason ? ` (${u.unmatchedReason})` : ""}`
      );
    }
    for (const leg of roundLegs) {
      if (!answered.has(leg) && !flagged.has(leg)) {
        flag(
          leg,
          "NOT_SUBMITTED",
          "leg in neither the booked nor the unmatched list (filtered out before booking)"
        );
      }
    }
    if (out.bookedLegs.length === 0) {
      // Nothing bound: record every leg's reason, but do not refill/re-book.
      for (const d of bookedDrops) record(d);
      return { legs, outcome: out, drops, rounds, exhausted: false };
    }
    if (bookedDrops.length === 0) return { legs, outcome: out, drops, rounds, exhausted: false };
    dropAndRefill(bookedDrops);
    if (round === params.maxRounds) return { legs, outcome: null, drops, rounds, exhausted: true };
  }
  return { legs, outcome: null, drops, rounds, exhausted: true };
}
