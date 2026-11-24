import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { LOW_FLOOR_SURVIVAL_MIN } from "./directiveGuard.js";
import {
  MAX_SAME_CAP_TYPE_PER_SLIP,
  SLIP_KINDS_SEVEN,
  type SlipRuleConstants,
} from "./slipPolicy.js";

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
  /** [2026-10-11] The engine's exact SportyBet outcome for this row (directive
   *  `book_as`), when the caller has it. The re-price then resolves THAT outcome
   *  and never consults the legacy label mapper — which cannot map team totals,
   *  Goal Bounds, 2nd-half 1X2/DC or "Home Team Or Over X.5" labels (the 15
   *  "fetch-failed" rows of 2026-10-11 were all label-mapper misses, not network). */
  bookAs?: BookAsIntent | null;
  /** [review F1 — §19.3 / §19.7] Directive rows: the method's VOTE probability
   *  `p_vote`. With `bookAs` it switches the row's live value test from the EV
   *  floor to the pick edge gate `p_vote - fair_live >= gates.edge_min`. */
  pVote?: number | null;
  /** Kickoff (ISO) - directive rows are dropped inside the booking buffer. */
  kickoffUtc?: string | null;
  /** The row's live odds floor (§19.5: 1.10 for a goal-rich Over 1.5 / 0.5);
   *  absent = `booking.odds_min`. */
  oddsFloor?: number;
  /** True when the row carries a stake: §19.3 keeps the EV test for staked
   *  singles only. */
  staked?: boolean;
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
  /** [review F1] Live vote edge `p_vote - fair_live` and its fair, when measured. */
  gLive?: number | null;
  fairLive?: number | null;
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
      mapping: { family?: string; line?: number; sportyMarket?: string; sportySelection?: string };
      /** Present for a directive row: resolve this exact outcome, nothing else. */
      bookAs?: BookAsIntent;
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
  /** [review F1] Contract constants for directive rows (rows with `bookAs`): the
   *  kickoff buffer, the odds floor + drift rule and the pick edge gate. Absent =
   *  directive rows only skip the EV floor (unless staked).
   *  [§23] `seven` = the method file uses the seven slips: no price checks at
   *  all — every leg books at whatever live price exists. */
  directive?: Pick<
    BookingSafetyParams,
    "repriceMinRatio" | "oddsMin" | "bookingMinMinutes" | "liveValue" | "goalrichLowFloor"
  > & { seven?: boolean };
  now?: () => Date;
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

/** [audit 2026-10-12] A directive (Python method) row ships `p` = P(win | no push)
 *  (ORACLE_METHOD §4.7) and `pPush` = Q, but `RepriceRow.pShip` is P(win ∪ push).
 *  Passing the conditional `p` straight through made the push-aware live EV
 *  `p·o − 1 − Q·(o − 1)` instead of the method's `p·(1 − Q)·o + Q − 1`, and the
 *  2026-10-11 re-price dropped 6 push-capable board rows (AH ±1, Over 3, DNB) at
 *  "live EV −2% … −16%" whose method EV at the live price was +8% … +19%.
 *  Returns `p·(1 − Q) + Q`; `p` unchanged when Q is absent or 0. */
export function directiveWinOrPushProb(pCond: number | null, pPush: number | null): number | null {
  if (pCond == null) return null;
  if (pPush == null || !(pPush > 0)) return pCond;
  return pCond * (1 - pPush) + pPush;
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
    const dirParams = r.bookAs ? deps.directive : undefined;
    const nowMs = (deps.now ?? (() => new Date()))().getTime();
    const drop = (
      reason: string,
      liveOdds: number | null,
      extra: Partial<RepriceDrop> = {}
    ): void => {
      census.dropped.push({
        eventId,
        market: r.market ?? null,
        marketType: r.marketType ?? null,
        scrapeOdds: scrape,
        liveOdds,
        evLive: null,
        floor: null,
        reason,
        ...extra,
      });
    };
    const tooClose = (ko: number | null): boolean =>
      !!dirParams && ko != null && ko - nowMs < dirParams.bookingMinMinutes * 60_000;
    const koMsg = (ko: number): string =>
      `kickoff in ${((ko - nowMs) / 60_000).toFixed(1)} min (< ${dirParams?.bookingMinMinutes}) at re-price`;
    const ko0 = kickoffMsOf(null, r.kickoffUtc);
    if (tooClose(ko0)) {
      drop(koMsg(ko0 as number), null);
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
    const koLive = kickoffMsOf(live, r.kickoffUtc);
    if (tooClose(koLive)) {
      drop(koMsg(koLive as number), null);
      continue;
    }
    const bookAs = r.bookAs ?? null;
    const mapping = bookAs
      ? { sportyMarket: bookAs.market_name, sportySelection: bookAs.selection_desc }
      : deps.mapMarket(String(r.market ?? ""), null);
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
      ...(bookAs ? { bookAs } : {}),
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
    // [review F1] Directive rows: the §10.7 price window (odds floor + drift).
    // [§23] Seven-slip rows book at whatever live price exists: no window.
    if (dirParams && !dirParams.seven && scrape != null) {
      const w = priceWindowDrop(
        { odds: scrape, ...(r.oddsFloor !== undefined ? { oddsFloor: r.oddsFloor } : {}) },
        liveOdds,
        dirParams
      );
      if (w) {
        drop(`${w.reason}: ${w.detail} at re-price`, liveOdds);
        continue;
      }
    }
    // Supported/lean rows are review tiers at 0% stake: measure their drift
    // but never drop them here. They have no EV floor by construction
    // (negative EV is what DEFINES the lean tier), and the booking step still
    // applies its own per-leg price rule. Dropping them on a floor they can
    // never clear would empty both codes on any normal day.
    const track = String(r.track ?? "").toLowerCase();
    // [review F1 — §19.3] A directive row (it carries its exact `book_as`) is NOT
    // judged on the EV floor: its p is the value probability shrunk toward the
    // market, so ~every row fails the floor at an unchanged price. The EV test
    // stays only for a STAKED directive row; legacy rows are unchanged.
    // [§23] Seven-slip rows never take the EV floor (no price gates live).
    const floored =
      (track === "value" || track === "banker") &&
      !dirParams?.seven &&
      (!bookAs || r.staked === true);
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
    // [review F1 — §19.7] Directive rows: the pick edge gate on the VOTE
    // probability at the live fair: p_vote - fair_live >= gates.edge_min. No live
    // fair (book shape unknown / partial) or no p_vote ⇒ kept (no evidence).
    // [§23] Seven-slip rows skip the live value re-check (no price gates live).
    const lv = dirParams?.seven ? undefined : dirParams?.liveValue;
    if (bookAs && lv) {
      const v = slipGateVerdict({ pVote: num(r.pVote), gateMin: lv.edgeMin }, live, bookAs, lv);
      if (v.kind === "gone") {
        drop(`LIVE_VALUE_GONE: ${v.detail} at re-price`, liveOdds, {
          evLive,
          gLive: v.value.edgeLive,
          fairLive: v.value.fairLive,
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
  /** [WP1] gates.goalrich_low_floor — a low-floor leg (booked under
   *  `slips.low_odds_floor` or the goal-rich Over floor) whose stale odds sit in
   *  [`goalrichLowFloor`, `oddsMin`) survives only while live >= this. */
  goalrichLowFloor: number;
  /** [§16.11] Live value re-check constants. Absent ⇒ the check is skipped. */
  liveValue?: LiveValueParams;
  /** [§18] Per-slip odds floors and gates of the twelve slips (absent for a
   *  legacy contract: every leg then keeps `oddsMin` and the EV-gate re-check). */
  slipRules?: SlipRuleConstants;
  /** [sharp plan step 2] ORACLE_PRICE_GUARD: "off" ignores fair odds, "log" (default) logs a Core leg whose live price is under
   *  its fair odds, "on" drops it (PRICE_BELOW_FAIR). Core legs only. */
  priceGuard?: "off" | "log" | "on";
  /** Owner directive 2026-11-21 (`slips.band`): v6/v7/seven legs (skipPriceGuard / driftGuard) must book at a live
   *  price inside [min, max]; Correct Score / Multiscore legs inside [min, csMax]. Absent = no band. */
  priceBand?: PriceBand;
}

/** `slips.band` of the contract. */
export interface PriceBand {
  min: number;
  max: number;
  /** Upper bound for Correct Score / Multiscore legs (default `max`). */
  csMax: number;
  /** Fix plan issue 14 (owner 2026-11-23): `slips.band.market_floors`, e.g. goals_over_1_5 / team_over_0_5 = 1.20. */
  marketFloors?: Readonly<Record<string, number>>;
}

const CS_MARKET_RX = /multiscore|correct score/i;

/** The `market_floors` key of a leg, from its book-as market name + specifier + side (the same markets as
 *  tools/hfpts_stats_story.floor_key: match Over 1.5 and Home / Away team Over 0.5), else null. */
export function marketFloorKey(bookAs: BookAsIntent | null | undefined): string | null {
  if (!bookAs || !/^over\b/i.test(String(bookAs.selection_desc ?? "").trim())) return null;
  if (bookAs.market_name === "Over/Under" && bookAs.specifier === "total=1.5")
    return "goals_over_1_5";
  if (
    (bookAs.market_name === "Home O/U" || bookAs.market_name === "Away O/U") &&
    bookAs.specifier === "total=0.5"
  )
    return "team_over_0_5";
  return null;
}

/** The band's verdict on a live (or bound) price: null = inside. Correct Score / Multiscore legs (by market text or
 *  book-as market name) take `csMax` as their upper bound; a leg with a `marketFloors` entry takes that floor. Pure. */
export function priceBandDrop(
  leg: Pick<SafetyLeg, "market" | "bookAs">,
  live: number,
  band: PriceBand | undefined
): { reason: "ODDS_BELOW_MIN" | "ODDS_ABOVE_MAX"; detail: string } | null {
  if (!band) return null;
  const cs =
    CS_MARKET_RX.test(leg.market ?? "") || CS_MARKET_RX.test(leg.bookAs?.market_name ?? "");
  const hi = cs ? band.csMax : band.max;
  const fk = marketFloorKey(leg.bookAs);
  const min = fk !== null ? (band.marketFloors?.[fk] ?? band.min) : band.min;
  if (live < min)
    return { reason: "ODDS_BELOW_MIN", detail: `live ${live} < price band floor ${min}` };
  if (live > hi) return { reason: "ODDS_ABOVE_MAX", detail: `live ${live} > price band cap ${hi}` };
  return null;
}

/** `slips.band` -> PriceBand, or undefined when absent / malformed. */
function loadPriceBand(slips: Record<string, unknown> | undefined): PriceBand | undefined {
  const b = slips?.band as Record<string, unknown> | undefined;
  const fin = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
  if (!b || !fin(b.leg_odds_min) || !fin(b.leg_odds_max)) return undefined;
  const mf = b.market_floors as Record<string, unknown> | undefined;
  const floors = Object.fromEntries(
    Object.entries(mf && typeof mf === "object" ? mf : {}).filter(([, v]) => fin(v))
  ) as Record<string, number>;
  return {
    min: b.leg_odds_min,
    max: b.leg_odds_max,
    csMax: fin(b.cs_leg_odds_max) ? b.cs_leg_odds_max : b.leg_odds_max,
    ...(Object.keys(floors).length ? { marketFloors: floors } : {}),
  };
}

/** [§16.11] Constants of the live value re-check, all from the contract. */
export interface LiveValueParams {
  /** gates.edge_min — drop when edge_live is below this. */
  edgeMin: number;
  /** gates.ev_min — drop when EV_gate_live is below this. */
  evMin: number;
  /** Benter alpha / beta: fitted (contract/method_state.json, n >= benter.outcomes_min_n) else defaults. */
  alpha: number;
  beta: number;
  /** "fitted" when the state file supplied (alpha, beta), else "default". */
  benterSource: "fitted" | "default";
  /** devig.z_tol / devig.max_iter — Shin bisection controls. */
  zTol: number;
  maxIter: number;
}

/** Read the booking-safety constants from `contract/method_params.json`.
 *  Throws on a missing/non-numeric key: a silent default here would let a
 *  contract edit change nothing, which is exactly the drift the file prevents. */
/** ORACLE_PRICE_GUARD -> off | log | on; anything else (and unset) is "log". */
export function priceGuardMode(v: string | undefined): "off" | "log" | "on" {
  const s = (v ?? "").trim().toLowerCase();
  return s === "off" || s === "on" ? s : "log";
}

export function loadBookingSafetyParams(repoRoot: string = DEFAULT_REPO_ROOT): BookingSafetyParams {
  const raw = JSON.parse(
    readFileSync(join(repoRoot, "contract", "method_params.json"), "utf8")
  ) as {
    booking?: Record<string, unknown>;
    kickoff?: Record<string, unknown>;
    caps?: Record<string, unknown>;
    gates?: Record<string, unknown>;
    devig?: Record<string, unknown>;
    benter?: Record<string, unknown>;
    slips?: Record<string, unknown>;
    dc12?: Record<string, unknown>;
    corners?: Record<string, unknown>;
  };
  const need = (v: unknown, name: string): number => {
    if (typeof v !== "number" || !Number.isFinite(v)) {
      throw new Error(
        `[booking-safety] contract/method_params.json: ${name} missing or not a number`
      );
    }
    return v;
  };
  // [§23] Tolerant: the 2026-10-15.1 contract retires the price gates
  // (booking.odds_min / reprice_min_ratio, caps.max_same_market_per_slip, the
  // old `slips.*` block and the banker/goal-rich gates); seven-slip legs never
  // read them. "Seven" = `seven: true`, a `slips7` block, or `slips.kinds`
  // naming the seven keys (after the Wave 2 rename). Legacy eleven files keep the
  // pinned values when present; a non-seven contract still throws on a missing key.
  const maybe = (v: unknown, fallback: number): number =>
    typeof v === "number" && Number.isFinite(v) ? v : fallback;
  const slipKinds = (raw.slips as { kinds?: unknown } | undefined)?.kinds;
  const seven =
    (raw as { seven?: unknown }).seven === true ||
    !!(raw as { slips7?: unknown }).slips7 ||
    (Array.isArray(slipKinds) && SLIP_KINDS_SEVEN.some((k) => slipKinds.includes(k)));
  const num = (v: unknown, name: string, fallback: number): number =>
    seven ? maybe(v, fallback) : need(v, name);
  let slipRules: SlipRuleConstants | undefined;
  if (raw.slips?.eleven === true) {
    try {
      slipRules = loadSlipRuleConstants(raw);
    } catch (e) {
      // seven contract with some retired keys already deleted: eleven rules are moot.
      if (!seven) throw e;
    }
  }
  return {
    repriceMinRatio: num(raw.booking?.reprice_min_ratio, "booking.reprice_min_ratio", 0.96),
    oddsMin: num(raw.booking?.odds_min, "booking.odds_min", 1.25),
    bookingMinMinutes: need(raw.kickoff?.booking_min_minutes, "kickoff.booking_min_minutes"),
    maxRounds: need(raw.booking?.max_rounds, "booking.max_rounds"),
    maxSameMarketPerSlip: num(
      raw.caps?.max_same_market_per_slip,
      "caps.max_same_market_per_slip",
      MAX_SAME_CAP_TYPE_PER_SLIP
    ),
    maxPicks: need(raw.caps?.max_picks, "caps.max_picks"),
    // [WP1] Tolerant: a contract from before the low floor still loads (the
    // fallback is the guard's pin, so behaviour is identical either way).
    goalrichLowFloor:
      typeof raw.gates?.goalrich_low_floor === "number" &&
      Number.isFinite(raw.gates.goalrich_low_floor)
        ? raw.gates.goalrich_low_floor
        : LOW_FLOOR_SURVIVAL_MIN,
    liveValue: loadLiveValueParams(repoRoot, raw),
    ...(slipRules ? { slipRules } : {}),
    ...(loadPriceBand(raw.slips) ? { priceBand: loadPriceBand(raw.slips) } : {}),
    // absent = "log" (the default); only an explicit off / on is carried
    ...(priceGuardMode(process.env.ORACLE_PRICE_GUARD) !== "log"
      ? { priceGuard: priceGuardMode(process.env.ORACLE_PRICE_GUARD) }
      : {}),
  };
}

/** [§18] low-odds floor, §19.5 goal-rich Over floor and the gate % of each of the
 *  eleven slips, all from `contract/method_params.json`. */
function loadSlipRuleConstants(raw: {
  gates?: Record<string, unknown>;
  slips?: Record<string, unknown>;
  dc12?: Record<string, unknown>;
  corners?: Record<string, unknown>;
}): SlipRuleConstants {
  const need = (v: unknown, name: string): number => {
    if (typeof v !== "number" || !Number.isFinite(v)) {
      throw new Error(
        `[booking-safety] contract/method_params.json: ${name} missing or not a number`
      );
    }
    return v;
  };
  const sl = raw.slips ?? {};
  const sub = (k: string): Record<string, unknown> => (sl[k] as Record<string, unknown>) ?? {};
  const g = need(sl.gate_g_min, "slips.gate_g_min");
  const cornersG = (raw.corners?.slip as Record<string, unknown> | undefined)?.g_min;
  // [WP1] BHU15_NO: `slips.bhu15_no.g_min` when the contract names one, else the
  // generic vote-edge gate (a contract from before the thirteenth slip still loads).
  const bhuG = sub("bhu15_no").g_min;
  return {
    lowOddsFloor: need(sl.low_odds_floor, "slips.low_odds_floor"),
    goalrichOverFloor: need(raw.gates?.odds_min_goalrich_over, "gates.odds_min_goalrich_over"),
    gateByKind: {
      ELITE: need(sub("elite").g_min, "slips.elite.g_min"),
      GOALS_RICH: g,
      OVER15: need(sub("over15").g_min, "slips.over15.g_min"),
      AH: g,
      INSURANCE: g,
      MORNING: g,
      EVENING: g,
      LONGSHOTS: g,
      RANDOM: need(sub("random").g_min, "slips.random.g_min"),
      GOALS_FAV: need(sub("goals_fav").g_min, "slips.goals_fav.g_min"),
      DC12: need(raw.dc12?.g_min, "dc12.g_min"),
      // CORNERS: `corners.slip.g_min` when the contract names one, else the generic
      // vote-edge gate (a contract from before CORNERS still loads).
      CORNERS: typeof cornersG === "number" ? cornersG : g,
      BHU15_NO: typeof bhuG === "number" ? bhuG : g,
    },
    longshotsOddsMin: need(sub("longshots").odds_min, "slips.longshots.odds_min"),
    goalsFavOddsMaxExclusive: need(
      sub("goals_fav").odds_max_exclusive,
      "slips.goals_fav.odds_max_exclusive"
    ),
    dc12OddsMinExclusive: need(raw.dc12?.odds_min_exclusive, "dc12.odds_min_exclusive"),
    oddsMax: need(raw.gates?.odds_max, "gates.odds_max"),
  };
}

/** [§16.11] gates / devig / benter constants + the learned Benter (alpha, beta).
 *  `contract/method_state.json` is optional: missing, unreadable or under-sampled
 *  (n below benter.outcomes_min_n) ⇒ the contract defaults. */
function loadLiveValueParams(
  repoRoot: string,
  raw: {
    gates?: Record<string, unknown>;
    devig?: Record<string, unknown>;
    benter?: Record<string, unknown>;
  }
): LiveValueParams {
  const need = (v: unknown, name: string): number => {
    if (typeof v !== "number" || !Number.isFinite(v)) {
      throw new Error(
        `[booking-safety] contract/method_params.json: ${name} missing or not a number`
      );
    }
    return v;
  };
  const out: LiveValueParams = {
    edgeMin: need(raw.gates?.edge_min, "gates.edge_min"),
    evMin: need(raw.gates?.ev_min, "gates.ev_min"),
    alpha: need(raw.benter?.alpha_default, "benter.alpha_default"),
    beta: need(raw.benter?.beta_default, "benter.beta_default"),
    benterSource: "default",
    zTol: need(raw.devig?.z_tol, "devig.z_tol"),
    maxIter: need(raw.devig?.max_iter, "devig.max_iter"),
  };
  const minN = need(raw.benter?.outcomes_min_n, "benter.outcomes_min_n");
  try {
    const st = JSON.parse(
      readFileSync(join(repoRoot, "contract", "method_state.json"), "utf8")
    ) as { benter?: { alpha?: unknown; beta?: unknown; n?: unknown } };
    const b = st.benter;
    if (
      b &&
      typeof b.alpha === "number" &&
      Number.isFinite(b.alpha) &&
      typeof b.beta === "number" &&
      Number.isFinite(b.beta) &&
      typeof b.n === "number" &&
      b.n >= minN
    ) {
      out.alpha = b.alpha;
      out.beta = b.beta;
      out.benterSource = "fitted";
    }
  } catch {
    // no learned state yet: interim defaults
  }
  return out;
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
  /** [§16.11] The method's conditional (no-push) combined probability `p`.
   *  A `SlipLeg` carries it as `modelProb`. Absent ⇒ no live value re-check. */
  modelProb?: number | null;
  /** [§16.11] P(push) `Q` of the leg (absent ⇒ 0). */
  pushProb?: number | null;
  /** The de-vigged market fair probability at the stale (analysed) price. With
   *  `modelProb` it gives the leg's stale edge / EV gate, which the
   *  LIVE_UNVERIFIED policy needs when the live book cannot be fetched. */
  marketFair?: number | null;
  /** [§18.3] The vote probability `p_vote`. Read only when `gateMin` is set. */
  pVote?: number | null;
  /** [§18.3] The slip's OWN gate on `p_vote - fair_live`. When set, the live value
   *  re-check is `p_vote - fair_live >= gateMin` and nothing else (no Benter `c`,
   *  no EV gate); when absent the legacy §16.11 edge + EV-gate re-check runs. */
  gateMin?: number;
  /** [§18.1/§19.5] Booking odds floor of THIS leg, replacing `booking.odds_min`
   *  (1.01 on OVER15 / GOALS_FAV, 1.10 on goal-rich Over 1.5 / 0.5 legs). */
  oddsFloor?: number;
  /** [§18.2] The floor is strict: live odds must be ABOVE `oddsFloor` (DC12 > 1.01). */
  oddsFloorExclusive?: boolean;
  /** [§18.2] Strict upper bound on the live odds (GOALS_FAV < 1.20). */
  oddsCeilExclusive?: number;
  /** [§18.2] Inclusive upper bound on the live odds (LONGSHOTS / DC12 <= gates.odds_max). */
  oddsCeil?: number;
  /** [§18.1] The leg skips the per-market-type cap (goal markets, OVER15, GOALS_FAV,
   *  DC12); the slip's total limit still applies. */
  typeCapExempt?: boolean;
  /** [§23] The leg books at whatever live price exists: skip the price-window
   *  drop, the live value re-check, the unverified-thin drop and the post-bind
   *  price check (the market/selection comparison still runs). */
  skipPriceGuard?: boolean;
  /** [v7 phase 1] v6 legs: drop only when the live/bound price fell below
   *  `repriceMinRatio` x the analysed price (no window, no fair-odds guard). */
  driftGuard?: boolean;
  /** [sharp plan step 2, 2026-11-04] The engine's fair odds for the leg (`(1-push)/p_win`): the lowest price at which its own
   *  maths still likes the bet. Set on Core-slip legs ONLY (owner override); see `BookingSafetyParams.priceGuard`. */
  fairOdds?: number | null;
  /** The method's `cap_type` (the engine's per-slip cap key). When present the
   *  safety loop caps on it, exactly as the engine and the slip policy do. */
  capType?: string;
}

/** [§10.7 / §18.2] The leg's live-price window: odds floor (the slip's own, else
 *  `booking.odds_min`; strict for DC12), the slip's upper bound (GOALS_FAV < 1.20;
 *  LONGSHOTS / DC12 <= gates.odds_max), and
 *  the drift rule `live >= booking.reprice_min_ratio x stale`. Null = inside.
 *  [WP1] A leg with NO own floor — including every BHU15_NO leg — is held to
 *  `booking.odds_min` (1.25). A leg booked under a sub-default floor (the 1.01
 *  low-odds floor, the 1.10 goal-rich Over floor) whose STALE odds sit inside the
 *  tradable band below the default floor ([`goalrichLowFloor`, 1.25)) survives
 *  only while live >= `goalrichLowFloor` (`gates.goalrich_low_floor`, 1.15):
 *  under it the price is outside the shippable band even when the slip's own
 *  floor is lower. */
export function priceWindowDrop(
  leg: Pick<
    SafetyLeg,
    "odds" | "oddsFloor" | "oddsFloorExclusive" | "oddsCeilExclusive" | "oddsCeil"
  >,
  live: number,
  params: Pick<BookingSafetyParams, "oddsMin" | "repriceMinRatio" | "goalrichLowFloor">
): { reason: "ODDS_BELOW_MIN" | "ODDS_ABOVE_MAX" | "ODDS_DRIFT"; detail: string } | null {
  const survivalMin = params.goalrichLowFloor;
  if (
    leg.oddsFloor != null &&
    leg.oddsFloor < params.oddsMin &&
    leg.odds >= survivalMin &&
    leg.odds < params.oddsMin &&
    live < survivalMin
  ) {
    return {
      reason: "ODDS_BELOW_MIN",
      detail:
        `live ${live} < ${survivalMin} survival floor for a low-floor leg ` +
        `(stale ${leg.odds}, slip floor ${leg.oddsFloor})`,
    };
  }
  const floor = leg.oddsFloor ?? params.oddsMin;
  if (leg.oddsFloorExclusive ? !(live > floor) : live < floor) {
    return {
      reason: "ODDS_BELOW_MIN",
      detail: `live ${live} ${leg.oddsFloorExclusive ? "<=" : "<"} odds_min ${floor}`,
    };
  }
  if (typeof leg.oddsCeilExclusive === "number" && !(live < leg.oddsCeilExclusive)) {
    return {
      reason: "ODDS_ABOVE_MAX",
      detail: `live ${live} >= the slip's odds limit ${leg.oddsCeilExclusive} (must be below it)`,
    };
  }
  if (typeof leg.oddsCeil === "number" && live > leg.oddsCeil) {
    return {
      reason: "ODDS_ABOVE_MAX",
      detail: `live ${live} > odds_max ${leg.oddsCeil}`,
    };
  }
  if (live < params.repriceMinRatio * leg.odds) {
    return {
      reason: "ODDS_DRIFT",
      detail:
        `live ${live} < ${params.repriceMinRatio} x stale ${leg.odds} ` +
        `(ratio ${(live / leg.odds).toFixed(3)})`,
    };
  }
  return null;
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
  /** The live price the booker bound (booking: `boundOdds`). */
  boundOdds?: number;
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
  /** [§18.2] Live odds at or above the slip's upper bound (GOALS_FAV < 1.20). */
  | "ODDS_ABOVE_MAX"
  /** The safety loop's per-type cap / slip limit trimmed the leg (not blacklisted). */
  | "SLIP_CAP"
  | "KICKOFF_TOO_CLOSE"
  | "NOT_OFFERED"
  /** The leg's exact `book_as` outcome is not on the live book. */
  | "BOOK_AS_NOT_OFFERED"
  | "UNMAPPABLE"
  /** [§16.11] At the live price the edge or the Benter EV gate no longer clears. */
  | "LIVE_VALUE_GONE"
  /** [sharp plan step 2] A Core leg's live price is below the engine's fair odds for it (ORACLE_PRICE_GUARD=on). */
  | "PRICE_BELOW_FAIR"
  /** The live book could not be fetched (after retries) AND the leg's margin at
   *  the stale price is thin, or unknown for a directive leg: not booked blind. */
  | "LIVE_UNVERIFIED_THIN"
  | "UNBOOKABLE"
  /** The leg never reached the booker's answer at all (filtered before booking:
   *  banned event, non-contract AH, no eventId, ...) — was silently lost. */
  | "NOT_SUBMITTED"
  | "WRONG MARKET BOUND";

export interface SafetyDrop {
  round: number;
  /** "cap" = trimmed by the per-type cap / slip limit (the leg is not bad, only
   *  outside the slip: it is not blacklisted). */
  stage: "reprice" | "booked" | "cap";
  fixture: string;
  eventId: string | null;
  market: string;
  marketType: string | null;
  reason: SafetyDropReason;
  staleOdds: number | null;
  liveOdds: number | null;
  detail: string;
  /** [§16.11] The numbers behind a LIVE_VALUE_GONE drop. */
  liveValue?: LiveValueResult;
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

/** A leg that is in the slip although its live price could NOT be fetched (after
 *  retries): booked at the stale price with NO live value re-check. Kept only
 *  with a comfortable margin at the stale price; always listed, never silent. */
export interface LiveUnverified {
  fixture: string;
  eventId: string | null;
  market: string;
  marketType: string | null;
  staleOdds: number | null;
  /** The fetch failure reason (e.g. "http_429", "TypeError:ENOTFOUND"). */
  reason: string;
  /** p - fair at the stale price (null when the leg carries no p / fair). */
  edgeStale: number | null;
  /** EV gate at the stale odds (null when not computable). */
  evGateStale: number | null;
  /** Why the policy kept the leg. */
  note: string;
}

export interface SlipSafetyResult<L extends SafetyLeg, R> {
  /** Intended legs of the FINAL round. */
  legs: L[];
  /** Legs of the FINAL round kept with no live price (LIVE_UNVERIFIED). */
  unverified: LiveUnverified[];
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

/** [2026-11-23 issue 3] 3-way (European) handicap: specifier `hcp=<h>:<a>`
 *  (a goal head start, Draw is an outcome, no refund), e.g. "Home (1:0)". It is
 *  NOT an Asian line, so it gets its own strict check instead of the AH parse. */
const EURO_HCP_SPEC_RX = /^hcp=(\d+):(\d+)$/;

export interface EuroHandicapOutcome {
  side: "home" | "draw" | "away";
  h: number;
  a: number;
}

/** Parse "Home (1:0)" / "Draw (0:2)" / "Away (1:0)" → side + head start. */
export function parseEuroHandicapOutcome(
  raw: string | null | undefined
): EuroHandicapOutcome | null {
  const m = /^(home|draw|away) ?\( ?(\d+) ?: ?(\d+) ?\)$/.exec(exactNorm(raw));
  if (!m) return null;
  return { side: m[1] as EuroHandicapOutcome["side"], h: Number(m[2]), a: Number(m[3]) };
}

const isEuroHandicapIntent = (b: BookAsIntent): boolean =>
  EURO_HCP_SPEC_RX.test(canonSpec(b.specifier));

const isAhIntent = (b: BookAsIntent): boolean =>
  !isEuroHandicapIntent(b) &&
  (exactNorm(b.market_name) === "handicap" || /^(home|away)\s*\(/i.test(b.selection_desc.trim()));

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
  if (isEuroHandicapIntent(want)) {
    // exact side + exact (h:a), and the (h:a) must be the specifier's own
    const spec = EURO_HCP_SPEC_RX.exec(canonSpec(want.specifier));
    const w = parseEuroHandicapOutcome(want.selection_desc);
    if (!spec || !w || w.h !== Number(spec[1]) || w.a !== Number(spec[2])) {
      return `book_as outcome "${want.selection_desc}" is not a 3-way handicap side (h:a) matching "${want.specifier}"`;
    }
    const g = parseEuroHandicapOutcome(bound.boundOutcome);
    if (!g || g.side !== w.side || g.h !== w.h || g.a !== w.a) {
      return `outcome "${bound.boundOutcome}" bound, "${want.selection_desc}" intended`;
    }
    return null;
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

// ─────────────────────────────────────────────────────────────────────────────
// [§16.11 / proposal #6] Live value re-check.
//
// WHAT IT IS (plain English): the price can move AGAINST us without falling
// more than 4%, and the bookmaker's margin on the leg's market can widen. So at
// booking time we redo the value test on the live book: de-vig the live market
// with Shin (§16.5), compare our probability `p` with the live fair price
// (edge = p − fair_live), and recompute the EV gate with the Benter gate
// probability `c` (§16.6) at the live odds. A leg whose edge or gate EV no
// longer clears the same thresholds the engine used is dropped as
// LIVE_VALUE_GONE and the slip refills. Missing book, unknown shape, or a leg
// without `p` ⇒ the leg is KEPT with a log line (never delete on no evidence).
// ─────────────────────────────────────────────────────────────────────────────

/** Shin's de-vig (§16.5). `odds` are the decimal prices of ONE book whose
 *  outcomes are mutually exclusive and exhaustive. Solves z ∈ [0, 1) by
 *  bisection so that Σ fair_i = 1 with
 *    fair_i = (sqrt(z² + 4(1−z)·π_i²/B) − z) / (2(1−z)),  π_i = 1/o_i, B = Σπ.
 *  A book with no overround (B ≤ 1) is de-vigged proportionally (z = 0).
 *  Null when fewer than 2 outcomes or any price is not > 1. */
export function shinFair(
  odds: readonly number[],
  zTol = 1e-12,
  maxIter = 200
): { fair: number[]; z: number; overround: number } | null {
  if (odds.length < 2 || odds.some((o) => !Number.isFinite(o) || o <= 1)) return null;
  const pi = odds.map((o) => 1 / o);
  const B = pi.reduce((a, b) => a + b, 0);
  if (B <= 1) return { fair: pi.map((x) => x / B), z: 0, overround: B };
  const fairAt = (z: number): number[] =>
    pi.map((x) => (Math.sqrt(z * z + (4 * (1 - z) * x * x) / B) - z) / (2 * (1 - z)));
  const gap = (z: number): number => fairAt(z).reduce((a, b) => a + b, 0) - 1;
  // gap(0) = √B − 1 > 0 and gap is decreasing, reaching Σπ²/B − 1 < 0 as z → 1.
  let lo = 0;
  let hi = 1 - 1e-12;
  for (let i = 0; i < maxIter && hi - lo > zTol; i++) {
    const mid = (lo + hi) / 2;
    if (gap(mid) > 0) lo = mid;
    else hi = mid;
  }
  const z = (lo + hi) / 2;
  return { fair: fairAt(z), z, overround: B };
}

/** Benter gate probability (§16.6): c = p^α f^β / (p^α f^β + (1−p)^α (1−f)^β). */
export function benterC(p: number, f: number, alpha: number, beta: number): number | null {
  if (!(p > 0 && p < 1 && f > 0 && f < 1)) return null;
  const a = p ** alpha * f ** beta;
  const b = (1 - p) ** alpha * (1 - f) ** beta;
  return a / (a + b);
}

/** EV gate (§16.6): c·(1−Q)·o + Q − 1. */
export function evGateOf(c: number, q: number, odds: number): number {
  return c * (1 - q) * odds + q - 1;
}

interface LiveOutcome {
  desc: string;
  odds: number | null;
}
interface LiveMarket {
  name: string;
  desc: string;
  specifier: string;
  outcomes: LiveOutcome[];
}

function liveMarketsOf(data: unknown): LiveMarket[] {
  const ms = (data as { markets?: unknown } | null)?.markets;
  if (!Array.isArray(ms)) return [];
  const out: LiveMarket[] = [];
  for (const m of ms as Array<Record<string, unknown>>) {
    if (!m || typeof m !== "object" || !Array.isArray(m.outcomes)) continue;
    out.push({
      name: typeof m.name === "string" ? m.name : "",
      desc: typeof m.desc === "string" ? m.desc : "",
      specifier: typeof m.specifier === "string" ? m.specifier : "",
      outcomes: (m.outcomes as Array<Record<string, unknown>>).map((o) => {
        const n = typeof o.odds === "number" ? o.odds : Number.parseFloat(String(o.odds ?? ""));
        return {
          desc: typeof o.desc === "string" ? o.desc : "",
          odds: Number.isFinite(n) && n > 1 ? n : null,
        };
      }),
    });
  }
  return out;
}

const findLiveMarket = (
  markets: readonly LiveMarket[],
  name: string,
  specifier: string
): LiveMarket | null => {
  const wn = exactNorm(name);
  const ws = canonSpec(specifier);
  return (
    markets.find(
      (m) => (exactNorm(m.name) === wn || exactNorm(m.desc) === wn) && canonSpec(m.specifier) === ws
    ) ?? null
  );
};

const priceOf = (m: LiveMarket | null, desc: string): number | null =>
  m?.outcomes.find((o) => exactNorm(o.desc) === exactNorm(desc))?.odds ?? null;

const capFirst = (w: string): string => w.charAt(0).toUpperCase() + w.slice(1);

export interface LiveFair {
  fair: number | null;
  /** How the fair price was built (for the log). */
  method: string;
  /** Why no fair price could be built (fair === null). */
  why?: string;
}

/** Shin fair of ONE outcome of a priced, exhaustive book; null if any outcome
 *  of the book is unpriced (a partial book is not a book). */
function shinOfBook(
  m: LiveMarket,
  selDesc: string,
  p: LiveValueParams
): { fair: number; z: number } | null {
  const priced = m.outcomes.map((o) => o.odds);
  if (priced.length < 2 || priced.some((o) => o == null)) return null;
  const i = m.outcomes.findIndex((o) => exactNorm(o.desc) === exactNorm(selDesc));
  if (i < 0) return null;
  const r = shinFair(priced as number[], p.zTol, p.maxIter);
  const f = r?.fair[i];
  return r && f != null ? { fair: f, z: r.z } : null;
}

const DC_RE = /^((?:1st|2nd) half - )?double chance$/;
const GB_RE = /^goal bounds( - (home|away))?$/;

/** Fair price (live book, Shin) of the leg's `book_as` outcome, following the
 *  engine's §5/§16.5 rules: two-way / n-way Shin; Double Chance = sum of the two
 *  Shin 1X2 outcomes (else the §5.3 sum-2 rule); Goal Bounds bands use their
 *  Over/Under equivalent (§5.5, else the band's complement pair). */
export function liveFairOf(data: unknown, bookAs: BookAsIntent, p: LiveValueParams): LiveFair {
  const markets = liveMarketsOf(data);
  const book = findLiveMarket(markets, bookAs.market_name, bookAs.specifier);
  if (!book) return { fair: null, method: "none", why: "market not on the live book" };
  const nameLc = exactNorm(bookAs.market_name);
  const sel = bookAs.selection_desc;

  const dc = DC_RE.exec(nameLc);
  if (dc) {
    const parts = /^(home|draw|away) or (home|draw|away)$/.exec(exactNorm(sel));
    if (!parts) return { fair: null, method: "dc", why: `unrecognised DC outcome "${sel}"` };
    const oneX2 = findLiveMarket(markets, `${dc[1] ?? ""}1X2`, bookAs.specifier);
    if (oneX2) {
      const a = shinOfBook(oneX2, capFirst(parts[1] as string), p);
      const b = shinOfBook(oneX2, capFirst(parts[2] as string), p);
      if (a && b) return { fair: a.fair + b.fair, method: "dc_from_1x2" };
    }
    const prices = book.outcomes.map((o) => o.odds);
    if (prices.length === 3 && prices.every((o) => o != null)) {
      const inv = (prices as number[]).map((o) => 1 / o);
      const tot = inv.reduce((a, b) => a + b, 0);
      const i = book.outcomes.findIndex((o) => exactNorm(o.desc) === exactNorm(sel));
      if (i >= 0) return { fair: (2 * (inv[i] as number)) / tot, method: "dc_sum2" };
    }
    return { fair: null, method: "dc", why: "1X2 and the full DC book are not both priced" };
  }

  const gb = GB_RE.exec(nameLc);
  if (gb) {
    const side = gb[2];
    const band = exactNorm(sel);
    const ou = side
      ? band === "1-3+"
        ? { market: `${capFirst(side)} O/U`, spec: "total=0.5", over: "Over 0.5" }
        : null
      : band === "3-5+"
        ? { market: "Over/Under", spec: "total=2.5", over: "Over 2.5" }
        : band === "2-5+"
          ? { market: "Over/Under", spec: "total=1.5", over: "Over 1.5" }
          : null;
    const comp = side
      ? band === "1-3+"
        ? "0"
        : null
      : band === "3-5+"
        ? "0-2"
        : band === "2-5+"
          ? "0-1"
          : null;
    if (!ou || !comp) {
      return {
        fair: null,
        method: "goal_bounds",
        why: `no Over/Under equivalent for band "${sel}"`,
      };
    }
    const ouBook = findLiveMarket(markets, ou.market, ou.spec);
    const viaOu = ouBook ? shinOfBook(ouBook, ou.over, p) : null;
    if (viaOu) return { fair: viaOu.fair, method: "goal_bounds_via_ou" };
    const bo = priceOf(book, sel);
    const co = priceOf(book, comp);
    const pair = bo != null && co != null ? shinFair([bo, co], p.zTol, p.maxIter) : null;
    if (pair?.fair[0] != null) return { fair: pair.fair[0], method: "goal_bounds_complement" };
    return {
      fair: null,
      method: "goal_bounds",
      why: "neither the Over/Under pair nor the complement pair is priced",
    };
  }

  // Generic: this market's own book. It must be a single-winner partition
  // (Σ 1/o well under 2); an overlapping market is not de-vigged here.
  const inv = book.outcomes.map((o) => (o.odds ? 1 / o.odds : Number.NaN));
  const tot = inv.reduce((a, b) => a + b, 0);
  if (!(tot < 1.5)) {
    return {
      fair: null,
      method: "generic",
      why: `book does not look like a single-winner partition (Σ1/o=${Number.isFinite(tot) ? tot.toFixed(3) : "n/a"})`,
    };
  }
  const r = shinOfBook(book, sel, p);
  if (!r) return { fair: null, method: "generic", why: "outcome or part of the book is unpriced" };
  return { fair: r.fair, method: book.outcomes.length === 2 ? "two_way_shin" : "n_way_shin" };
}

export interface LiveValueResult {
  fairLive: number;
  edgeLive: number;
  cLive: number;
  evGateLive: number;
  method: string;
}

export type LiveValueVerdict =
  | { kind: "skip"; why: string }
  | { kind: "ok"; value: LiveValueResult }
  | { kind: "gone"; value: LiveValueResult; detail: string };

/** §16.11 for ONE directive leg at its live price. */
export function liveValueVerdict(
  leg: Pick<SafetyLeg, "modelProb" | "pushProb">,
  data: unknown,
  bookAs: BookAsIntent,
  liveOdds: number,
  p: LiveValueParams
): LiveValueVerdict {
  const prob = leg.modelProb;
  if (typeof prob !== "number" || !(prob > 0 && prob < 1)) {
    return { kind: "skip", why: "leg carries no model probability p" };
  }
  const lf = liveFairOf(data, bookAs, p);
  if (lf.fair == null) {
    return { kind: "skip", why: `no live fair (${lf.method}): ${lf.why ?? "unknown"}` };
  }
  const q =
    typeof leg.pushProb === "number" && Number.isFinite(leg.pushProb) && leg.pushProb > 0
      ? leg.pushProb
      : 0;
  const c = benterC(prob, lf.fair, p.alpha, p.beta);
  if (c == null) return { kind: "skip", why: `live fair ${lf.fair} outside (0,1)` };
  const value: LiveValueResult = {
    fairLive: lf.fair,
    edgeLive: prob - lf.fair,
    cLive: c,
    evGateLive: evGateOf(c, q, liveOdds),
    method: lf.method,
  };
  const why: string[] = [];
  if (value.edgeLive < p.edgeMin) {
    why.push(`edge_live ${value.edgeLive.toFixed(4)} < edge_min ${p.edgeMin}`);
  }
  if (value.evGateLive < p.evMin) {
    why.push(`EV_gate_live ${value.evGateLive.toFixed(4)} < ev_min ${p.evMin}`);
  }
  if (why.length === 0) return { kind: "ok", value };
  return {
    kind: "gone",
    value,
    detail:
      `${why.join("; ")} [p ${prob.toFixed(4)}, fair_live ${lf.fair.toFixed(4)} (${lf.method}), ` +
      `c_live ${c.toFixed(4)}, Q ${q}, live odds ${liveOdds}]`,
  };
}

/** [§18.3] The live value re-check of an eleven-slip leg: `p_vote - fair_live`
 *  against the slip's own gate. No Benter `c`, no EV gate. */
export function slipGateVerdict(
  leg: Pick<SafetyLeg, "pVote" | "gateMin">,
  data: unknown,
  bookAs: BookAsIntent,
  p: LiveValueParams
): LiveValueVerdict {
  const pv = leg.pVote;
  const gate = leg.gateMin;
  if (typeof gate !== "number") return { kind: "skip", why: "leg has no slip gate" };
  if (typeof pv !== "number" || !(pv > 0 && pv < 1)) {
    return { kind: "skip", why: "leg carries no vote probability p_vote" };
  }
  const lf = liveFairOf(data, bookAs, p);
  if (lf.fair == null) {
    return { kind: "skip", why: `no live fair (${lf.method}): ${lf.why ?? "unknown"}` };
  }
  const value: LiveValueResult = {
    fairLive: lf.fair,
    edgeLive: pv - lf.fair,
    cLive: Number.NaN,
    evGateLive: Number.NaN,
    method: lf.method,
  };
  // 1e-12 absorbs float noise on a leg sitting exactly on the gate.
  if (value.edgeLive >= gate - 1e-12) return { kind: "ok", value };
  return {
    kind: "gone",
    value,
    detail:
      `g_live ${value.edgeLive.toFixed(4)} < slip gate ${gate} ` +
      `[p_vote ${pv.toFixed(4)}, fair_live ${lf.fair.toFixed(4)} (${lf.method})]`,
  };
}

type FetchResult = { data: unknown | null; reason: string | null };

/** [review F5] ONE live-book cache shared by the board re-price and every slip's
 *  booking safety (and the booker), so an outage costs each event's retries ONCE
 *  per run instead of once per slip, plus a wall-clock budget on the time spent
 *  fetching.
 *   - A failed fetch (after the fetcher's own retries) is remembered for
 *     `failureTtlMs` (90 s), NOT forever: a resolver blip must not poison a step
 *     that runs minutes later. [2026-11-11] On 2026-11-11 a 4.5-min DNS outage
 *     during the re-price memoised all 32 board events for the whole run; the
 *     booking step then served those failures from memory and 13 slips that draw
 *     from those 32 events booked nothing, while the one slip made of non-board
 *     events booked 18 legs fine. Failures now expire.
 *   - A successful fetch is reused for `LIVE_CACHE_SUCCESS_TTL_MS` (2 min).
 *   - An outage breaker: after `LIVE_OUTAGE_STRIKES` consecutive transport
 *     failures every further event answers `network_down` immediately (no dead
 *     backoff) until `LIVE_OUTAGE_COOLDOWN_MS` passes, then one real attempt
 *     decides whether the wire is back. `clearFailures()` is called at the
 *     re-price → booking boundary so booking always gets an honest attempt.
 *   - Once the time spent inside fetches reaches the budget
 *     (`ORACLE_REPRICE_BUDGET_MS`, default 600000 = 10 min) no new fetch starts:
 *     the caller gets `reprice_budget_exhausted` and applies its own fetch-failure
 *     policy (booking safety: LIVE_UNVERIFIED - kept only with a comfortable
 *     stale margin; board re-price: row kept and flagged). */
export interface LiveFetchCache {
  fetch: (eventId: string) => Promise<FetchResult>;
  /** Milliseconds spent inside real fetches so far. */
  spentMs: () => number;
  budgetMs: number;
  /** [2026-11-11] Forget every remembered failure (and close the breaker), so the
   *  next caller re-attempts the wire. Called between run phases: a failure
   *  recorded by the re-price must never be the answer the booking step gets. */
  clearFailures: () => void;
  /** [2026-11-11] True while the breaker believes the live book is unreachable. */
  isDown: () => boolean;
}

export const LIVE_CACHE_SUCCESS_TTL_MS = 120_000;
/** [2026-11-11] How long a fetch FAILURE stays memoised. Long enough to stop a
 *  slip re-spending the backoff, short enough that a recovered resolver is felt
 *  by the next phase. */
export const LIVE_CACHE_FAILURE_TTL_MS = 90_000;
/** [2026-11-11] Consecutive transport failures before the breaker opens. */
export const LIVE_OUTAGE_STRIKES = 3;
/** [2026-11-11] How long the breaker stays open before one probe attempt. */
export const LIVE_OUTAGE_COOLDOWN_MS = 30_000;
/** [2026-11-11] The breaker's answer to every event while the wire is down. */
export const NETWORK_DOWN = "network_down";
export const REPRICE_BUDGET_DEFAULT_MS = 600_000;
export const REPRICE_BUDGET_EXHAUSTED = "reprice_budget_exhausted";

/** [2026-11-11] True when the reason is the WIRE, not the book (DNS/resolver,
 *  dropped socket, timeout, or a 5xx/429 window). Mirrors
 *  `isTransportFailure` in `apps/booking/src/index.ts`; kept local because a
 *  static import of `@oracle/booking` here would pull Playwright into every
 *  runtime consumer (booking's index re-exports `loadCode`). Both lists are
 *  pinned by `packages/runtime/test/liveCacheOutage.test.ts`. */
export function isTransportFetchReason(reason: string | null | undefined): boolean {
  const r = String(reason ?? "").trim();
  if (!r) return false;
  if (r.startsWith("bizCode_") || r === "no_data") return false;
  const http = /^http_(\d{3})$/.exec(r);
  if (http) {
    const code = Number(http[1]);
    return code === 408 || code === 425 || code === 429 || code >= 500;
  }
  if (r === NETWORK_DOWN || r === "fetch_threw") return true;
  return /ENOTFOUND|EAI_AGAIN|ECONNRESET|ECONNREFUSED|ETIMEDOUT|UND_ERR_|fetch failed|socket hang up|TypeError:/i.test(
    r
  );
}

/** `ORACLE_REPRICE_BUDGET_MS` (a positive number of ms), else the 10-min default. */
export function resolveRepriceBudgetMs(raw?: string): number {
  const v = Number((raw ?? process.env.ORACLE_REPRICE_BUDGET_MS ?? "").trim());
  return Number.isFinite(v) && v > 0 ? v : REPRICE_BUDGET_DEFAULT_MS;
}

/** `ORACLE_BOOKING_OUTAGE_WAIT_MS` (a positive number of ms), else 5 minutes. How
 *  long one booking call may wait for the live book to come back before it gives
 *  up on a slip and says so. */
export const BOOKING_OUTAGE_WAIT_DEFAULT_MS = 300_000;
export function resolveOutageWaitMs(raw?: string): number {
  const v = Number((raw ?? process.env.ORACLE_BOOKING_OUTAGE_WAIT_MS ?? "").trim());
  return Number.isFinite(v) && v > 0 ? v : BOOKING_OUTAGE_WAIT_DEFAULT_MS;
}

export function createLiveFetchCache(
  fetchEventData: (eventId: string) => Promise<FetchResult>,
  opts: {
    budgetMs?: number;
    clock?: () => number;
    successTtlMs?: number;
    /** [2026-11-11] Failure memo TTL (default 90 s). */
    failureTtlMs?: number;
    /** [2026-11-11] Consecutive transport failures before the breaker opens. */
    outageStrikes?: number;
    /** [2026-11-11] Breaker cooldown before one probe attempt (default 30 s). */
    outageCooldownMs?: number;
  } = {}
): LiveFetchCache {
  const clock = opts.clock ?? (() => Date.now());
  const budgetMs = opts.budgetMs ?? resolveRepriceBudgetMs();
  const ttl = opts.successTtlMs ?? LIVE_CACHE_SUCCESS_TTL_MS;
  const failureTtl = opts.failureTtlMs ?? LIVE_CACHE_FAILURE_TTL_MS;
  const strikesToOpen = Math.max(1, opts.outageStrikes ?? LIVE_OUTAGE_STRIKES);
  const cooldown = opts.outageCooldownMs ?? LIVE_OUTAGE_COOLDOWN_MS;
  const failed = new Map<string, { at: number; res: FetchResult }>();
  const ok = new Map<string, { at: number; res: FetchResult }>();
  const inflight = new Map<string, Promise<FetchResult>>();
  let spent = 0;
  let strikes = 0;
  let outageUntil = 0;
  const isDown = (): boolean => outageUntil > clock();
  const clearFailures = (): void => {
    failed.clear();
    strikes = 0;
    outageUntil = 0;
  };
  const fetch = (eventId: string): Promise<FetchResult> => {
    const f = failed.get(eventId);
    if (f && clock() - f.at < failureTtl) return Promise.resolve(f.res);
    if (f) failed.delete(eventId);
    const hit = ok.get(eventId);
    if (hit && clock() - hit.at < ttl) return Promise.resolve(hit.res);
    const pending = inflight.get(eventId);
    if (pending) return pending;
    if (spent >= budgetMs) {
      return Promise.resolve({ data: null, reason: REPRICE_BUDGET_EXHAUSTED });
    }
    // [2026-11-11] The wire is known to be down: answer immediately instead of
    // spending another backoff ladder per event. Nothing is memoised, so the
    // event is retried for real once the cooldown lapses.
    if (isDown()) return Promise.resolve({ data: null, reason: NETWORK_DOWN });
    const p = (async (): Promise<FetchResult> => {
      const t0 = clock();
      let res: FetchResult;
      try {
        res = await fetchEventData(eventId);
      } catch (err) {
        res = { data: null, reason: err instanceof Error ? err.message : "fetch_threw" };
      }
      spent += Math.max(0, clock() - t0);
      if (res.data) {
        ok.set(eventId, { at: clock(), res });
        strikes = 0;
        outageUntil = 0;
      } else {
        failed.set(eventId, { at: clock(), res });
        if (isTransportFetchReason(res.reason)) {
          strikes += 1;
          if (strikes >= strikesToOpen) outageUntil = clock() + cooldown;
        } else {
          // A deterministic verdict on this event says nothing about the wire.
          strikes = 0;
        }
      }
      inflight.delete(eventId);
      return res;
    })();
    inflight.set(eventId, p);
    return p;
  };
  return { fetch, spentMs: () => spent, budgetMs, clearFailures, isDown };
}

type LegCheck =
  | { ok: true; liveOdds: number | null; unverified?: LiveUnverified }
  | { ok: false; drop: Omit<SafetyDrop, "round" | "stage"> };

/** LIVE_UNVERIFIED margin policy. A leg whose live book could not be fetched
 *  (after the fetcher's retries) is kept ONLY when it clears the gates at its
 *  stale price by a comfortable margin: edge >= gates.edge_min + 0.02 AND
 *  EV_gate >= gates.ev_min + 0.02. A thinner leg could already be negative at
 *  the (unknown) live price, so it is dropped and the slip refills. */
export const UNVERIFIED_EDGE_MARGIN = 0.02;
export const UNVERIFIED_EV_MARGIN = 0.02;

/** Decide a leg whose live book is unavailable. Pure. */
function unverifiedVerdict(
  leg: SafetyLeg,
  params: BookingSafetyParams,
  base: Omit<SafetyDrop, "round" | "stage" | "reason" | "liveOdds" | "detail">,
  reason: string,
  log: (line: string) => void
): LegCheck {
  const lv = params.liveValue;
  // [§18.3] An eleven-slip leg is judged on its vote probability and its slip gate.
  const slipGated = typeof leg.gateMin === "number";
  const p = slipGated ? leg.pVote : leg.modelProb;
  const fair = leg.marketFair;
  let edgeStale: number | null = null;
  let evGateStale: number | null = null;
  if (typeof p === "number" && typeof fair === "number" && p > 0 && p < 1 && fair > 0 && fair < 1) {
    edgeStale = p - fair;
    if (lv && !slipGated) {
      const c = benterC(p, fair, lv.alpha, lv.beta);
      const q =
        typeof leg.pushProb === "number" && Number.isFinite(leg.pushProb) && leg.pushProb > 0
          ? leg.pushProb
          : 0;
      evGateStale = c == null ? null : evGateOf(c, q, leg.odds);
    }
  }
  const fmt = (v: number | null): string => (v == null ? "n/a" : v.toFixed(4));
  const numbers = slipGated
    ? `g_stale ${fmt(edgeStale)}`
    : `edge_stale ${fmt(edgeStale)}, EV_gate_stale ${fmt(evGateStale)}`;
  const dropThin = (detail: string): LegCheck => ({
    ok: false,
    drop: { ...base, reason: "LIVE_UNVERIFIED_THIN", liveOdds: null, detail },
  });
  const keep = (note: string): LegCheck => {
    log(
      `[booking-safety] LIVE_UNVERIFIED (leg kept, stale price) ${leg.fixture} | ${leg.market} | ` +
        `fetch ${reason} | ${note}`
    );
    return {
      ok: true,
      liveOdds: null,
      unverified: {
        fixture: base.fixture,
        eventId: base.eventId,
        market: base.market,
        marketType: base.marketType,
        staleOdds: base.staleOdds,
        reason,
        edgeStale,
        evGateStale,
        note,
      },
    };
  };
  if (!lv) return keep("no contract thresholds loaded: nothing to judge the margin against");
  // [§23 / B11] A seven-slip leg whose live price cannot be fetched is kept
  // (booked at the live price SportyBet binds): no price checks live.
  if (leg.skipPriceGuard === true)
    return keep("seven-slip leg: no price checks live (kept at the live price)");
  if (slipGated) {
    // No EV test for a slip leg: keep it only when g clears ITS gate by the margin.
    const bar = (leg.gateMin as number) + UNVERIFIED_EDGE_MARGIN;
    if (edgeStale == null) {
      return dropThin(`live book unavailable (${reason}); no stale margin evidence (${numbers})`);
    }
    if (edgeStale < bar) {
      return dropThin(
        `live book unavailable (${reason}); thin margin at the stale price: ${numbers} ` +
          `(need g >= ${bar.toFixed(2)})`
      );
    }
    return keep(`margin clears at the stale price: ${numbers}`);
  }
  if (edgeStale == null || evGateStale == null) {
    // A directive leg always carries p and fair; a missing one is a data hole,
    // and a leg that can be judged on neither the live nor the stale price is
    // not booked blind. A legacy (label-mapped) leg keeps the old behaviour.
    return leg.bookAs
      ? dropThin(`live book unavailable (${reason}); no stale margin evidence (${numbers})`)
      : keep(`no stale margin evidence (${numbers})`);
  }
  const edgeBar = lv.edgeMin + UNVERIFIED_EDGE_MARGIN;
  const evBar = lv.evMin + UNVERIFIED_EV_MARGIN;
  if (edgeStale < edgeBar || evGateStale < evBar) {
    return dropThin(
      `live book unavailable (${reason}); thin margin at the stale price: ${numbers} ` +
        `(need edge >= ${edgeBar.toFixed(2)} and EV_gate >= ${evBar.toFixed(2)})`
    );
  }
  return keep(`margin clears at the stale price: ${numbers}`);
}

/** Step 1: re-price ONE leg against the live book. A fetch failure (after the
 *  fetcher's retries) makes the leg LIVE_UNVERIFIED: kept only with a comfortable
 *  margin at its stale price, dropped otherwise, and always reported (see
 *  `unverifiedVerdict`); the booker re-fetches and reports it unbookable if it
 *  truly cannot be priced. The kickoff buffer is checked
 *  FIRST and without a fetch, from the scrape kickoff and the last LIVE kickoff
 *  seen for the event (`liveKickoff`, carried across rounds). */
async function checkLegLive<L extends SafetyLeg>(
  leg: L,
  deps: Pick<SlipSafetyDeps<L, unknown>, "fetchEventData" | "resolveLive" | "mapMarket">,
  params: BookingSafetyParams,
  nowMs: number,
  eventCache: Map<string, Promise<FetchResult>>,
  liveKickoff: Map<string, number>,
  log: (line: string) => void = () => {}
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
  const { data, reason: fetchReason } = await fetched;
  if (!data) return unverifiedVerdict(leg, params, base, fetchReason ?? "no_data", log);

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
  // [sharp plan step 2] Core legs carry the engine's fair odds: below it, the leg is -EV by the engine's own maths.
  const pg = params.priceGuard ?? "log";
  if (pg !== "off" && typeof leg.fairOdds === "number" && leg.fairOdds > 1 && live < leg.fairOdds) {
    const detail = `live ${live.toFixed(2)} is under the fair odds ${leg.fairOdds.toFixed(2)} (taken at ${leg.odds})`;
    if (pg === "on")
      return { ok: false, drop: { ...base, reason: "PRICE_BELOW_FAIR", liveOdds: live, detail } };
    log(`[price-guard] LOG ONLY, would drop ${leg.fixture} | ${leg.market}: ${detail}`);
  }
  // [§23] Seven-slip legs (skipPriceGuard) book at whatever live price exists:
  // no price-window drop and no live value re-check (market/selection binding
  // still verified; kickoff/unmappable/suspended drops still run).
  if (leg.driftGuard === true && live < params.repriceMinRatio * leg.odds) {
    return {
      ok: false,
      drop: {
        ...base,
        reason: "ODDS_DRIFT",
        liveOdds: live,
        detail:
          `live ${live} < ${params.repriceMinRatio} x analysed ${leg.odds} ` +
          `(ratio ${(live / leg.odds).toFixed(3)})`,
      },
    };
  }
  if (leg.skipPriceGuard === true || leg.driftGuard === true) {
    // Owner directive 2026-11-21: no 1.01 legs. The band is the only price rule on these legs.
    const band = priceBandDrop(leg, live, params.priceBand);
    if (band) return { ok: false, drop: { ...base, ...band, liveOdds: live } };
  }
  if (leg.skipPriceGuard === true) return { ok: true, liveOdds: live };
  const win = priceWindowDrop(leg, live, params);
  if (win) return { ok: false, drop: { ...base, ...win, liveOdds: live } };
  // [§16.11] Live value re-check (directive legs only: they carry `bookAs`).
  if (bookAs && params.liveValue) {
    const v =
      typeof leg.gateMin === "number"
        ? slipGateVerdict(leg, data, bookAs, params.liveValue)
        : liveValueVerdict(leg, data, bookAs, live, params.liveValue);
    if (v.kind === "skip") {
      log(
        `[booking-safety] LIVE_VALUE skipped (leg kept) ${leg.fixture} | ${leg.market} | ${v.why}`
      );
    } else if (v.kind === "gone") {
      return {
        ok: false,
        drop: {
          ...base,
          reason: "LIVE_VALUE_GONE",
          liveOdds: live,
          detail: v.detail,
          liveValue: v.value,
        },
      };
    }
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
  const drops: SafetyDrop[] = [];
  const record = (d: SafetyDrop): void => {
    drops.push(d);
    log(
      `[booking-safety] DROP ${d.fixture} | ${d.market} | ${d.reason} | ` +
        `stale ${d.staleOdds ?? "n/a"} live ${d.liveOdds ?? "n/a"} | ${d.detail} ` +
        `(round ${d.round}, ${d.stage})`
    );
  };
  // Cap-exempt legs (§18.1: goal markets, OVER15, GOALS_FAV, DC12) skip the
  // per-type count but still count toward the slip's total limit. [review F8]
  // The per-type key is the method's `cap_type` when the leg carries one (the
  // same key the engine and the slip policy cap on), else the legacy
  // `marketCapKey` (every AH rung = one type). A trimmed leg is recorded once
  // (SLIP_CAP, stage "cap") - never trimmed silently - and is not blacklisted.
  const capRecorded = new Set<string>();
  const capLegs = (ls: readonly L[], round: number): L[] => {
    const perType = new Map<string, number>();
    const out: L[] = [];
    for (const l of ls) {
      let why: string | null = null;
      if (out.length >= params.maxPicks) {
        why = `over the slip limit caps.max_picks (${params.maxPicks})`;
      } else if (!l.typeCapExempt) {
        const key = l.capType ? `cap_type:${l.capType}` : marketCapKey(l.marketType ?? l.market);
        const n = perType.get(key) ?? 0;
        if (n >= params.maxSameMarketPerSlip) {
          why = `${l.capType ? `cap_type ${l.capType}` : `market type ${key}`} already holds ${params.maxSameMarketPerSlip} legs`;
        } else {
          perType.set(key, n + 1);
        }
      }
      if (why === null) {
        out.push(l);
        continue;
      }
      const id = `${l.eventId ?? l.fixture}|${l.market}`;
      if (capRecorded.has(id)) continue;
      capRecorded.add(id);
      record({
        round,
        stage: "cap",
        fixture: l.fixture,
        eventId: l.eventId ?? null,
        market: l.market,
        marketType: l.marketType ?? null,
        reason: "SLIP_CAP",
        staleOdds: Number.isFinite(l.odds) ? l.odds : null,
        liveOdds: null,
        detail: why,
      });
    }
    return out;
  };
  const blacklist = new Set<string>();
  const liveKickoff = new Map<string, number>();
  let legs = capLegs(initialLegs, 1);
  let rounds = 0;
  // Legs of the CURRENT round kept with no live price; reset every round.
  let unverified: LiveUnverified[] = [];
  // Fetch failures already retried to exhaustion: later rounds reuse them rather
  // than re-spending the whole backoff on an event that just failed.
  const failedFetch = new Map<string, FetchResult>();

  const dropAndRefill = (found: SafetyDrop[], round: number): void => {
    for (const d of found) {
      record(d);
      if (d.eventId) blacklist.add(d.eventId);
      blacklist.add(d.fixture);
    }
    legs = capLegs(deps.rebuild(blacklist), round + 1);
  };

  for (let round = 1; round <= params.maxRounds; round++) {
    rounds = round;
    if (legs.length === 0)
      return { legs, unverified, outcome: null, drops, rounds, exhausted: false };

    // 1. kickoff buffer + live re-price of EVERY leg on the slip, this round
    const eventCache = new Map<string, Promise<FetchResult>>();
    for (const [id, res] of failedFetch) eventCache.set(id, Promise.resolve(res));
    unverified = [];
    const priceDrops: SafetyDrop[] = [];
    for (const leg of legs) {
      const chk = await checkLegLive(
        leg,
        deps,
        params,
        now().getTime(),
        eventCache,
        liveKickoff,
        log
      );
      if (!chk.ok) priceDrops.push({ ...chk.drop, round, stage: "reprice" });
      else if (chk.unverified) unverified.push(chk.unverified);
    }
    for (const [id, pending] of eventCache) {
      const res = await pending;
      if (!res.data) failedFetch.set(id, res);
    }
    if (priceDrops.length > 0) {
      dropAndRefill(priceDrops, round);
      if (round === params.maxRounds)
        return { legs, unverified, outcome: null, drops, rounds, exhausted: true };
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
    const flag = (
      leg: L,
      reason: SafetyDropReason,
      detail: string,
      liveOdds: number | null = null
    ): void => {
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
        liveOdds,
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
      if (why) {
        flag(leg, "WRONG MARKET BOUND", why);
        continue;
      }
      // [review F4] The identity is right; now the PRICE it was booked at: the
      // slip's odds window and the drift rule against the stale price, exactly
      // as at re-price (the book can move between the re-price and the bind).
      // [§23] Seven-slip legs skip the post-bind price check (the market /
      // selection comparison above still runs: WRONG MARKET BOUND).
      const bo = bl.boundOdds;
      const bandAtBind =
        typeof bo === "number" &&
        Number.isFinite(bo) &&
        (leg.skipPriceGuard === true || leg.driftGuard === true)
          ? priceBandDrop(leg, bo, params.priceBand)
          : null;
      if (bandAtBind) {
        flag(leg, bandAtBind.reason, `booked price: ${bandAtBind.detail}`, bo);
      } else if (typeof bo === "number" && Number.isFinite(bo) && leg.skipPriceGuard !== true) {
        const w = priceWindowDrop(leg, bo, params);
        if (w) flag(leg, w.reason, `booked price: ${w.detail}`, bo);
      } else if (
        typeof bo === "number" &&
        Number.isFinite(bo) &&
        leg.driftGuard === true &&
        bo < params.repriceMinRatio * leg.odds
      ) {
        flag(
          leg,
          "ODDS_DRIFT",
          `booked price: ${bo} < ${params.repriceMinRatio} x analysed ${leg.odds} ` +
            `(ratio ${(bo / leg.odds).toFixed(3)})`,
          bo
        );
      }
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
      return { legs, unverified, outcome: out, drops, rounds, exhausted: false };
    }
    if (bookedDrops.length === 0)
      return { legs, unverified, outcome: out, drops, rounds, exhausted: false };
    dropAndRefill(bookedDrops, round);
    if (round === params.maxRounds)
      return { legs, unverified, outcome: null, drops, rounds, exhausted: true };
  }
  return { legs, unverified, outcome: null, drops, rounds, exhausted: true };
}
