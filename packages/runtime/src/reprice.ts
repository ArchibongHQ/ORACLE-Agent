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
