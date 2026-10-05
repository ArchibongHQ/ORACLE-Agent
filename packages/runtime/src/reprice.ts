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
  /** Scrape price. */
  odds?: number | null;
  /** Shipped probability (engine convention: P(win ∪ push)). */
  pShip?: number | null;
  /** P(push), when the row carries it. */
  pPush?: number | null;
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
      evLive = deps.pushAwareEv(p, num(r.pPush), liveOdds);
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

/** ORACLE_REPRICE: `off` skips the live re-price (byte-identical to the
 *  pre-Phase-6 pipeline). Default on: every failure mode keeps the row, so
 *  `on` without a network degrades to the same board with flags set. */
export function resolveRepriceMode(raw?: string): "on" | "off" {
  const v = (raw ?? process.env.ORACLE_REPRICE ?? "on").trim().toLowerCase();
  return v === "off" ? "off" : "on";
}
