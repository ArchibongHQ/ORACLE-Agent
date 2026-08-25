/**
 * [Benter framework] Closing-line-value (CLV) ledger — the KPI Benter called
 * the only honest long-run test of a real edge.
 *
 *   clvPct = (takenOdds / closingOdds − 1) × 100
 *
 * Positive = the pick beat the closing price (the most efficient public point).
 * Consistently positive CLV is strong evidence of genuine edge REGARDLESS of
 * short-term win/loss variance; negative CLV with wins is luck. Joins today's
 * delivered Top-39 picks against the T-30m closing-odds snapshots captured by
 * the worker's sweep (STORAGE_KEYS.closingOddsSnapshots). Pure functions, no
 * I/O — persistence lives in the caller.
 */
import type { ClosingOddsSnapshot } from "@oracle/engine";

export interface ClvPickInput {
  home: string;
  away: string;
  kickoffUtc: string;
  market: string;
  bookOdds: number;
  eventId?: string;
}

export interface ClvEntry {
  home: string;
  away: string;
  kickoffUtc: string;
  market: string;
  takenOdds: number;
  closingOdds: number | null;
  /** (taken/closing − 1) × 100; null when no matching closing snapshot. */
  clvPct: number | null;
  matched: boolean;
}

export interface ClvLedgerResult {
  entries: ClvEntry[];
  matchedCount: number;
  /** Mean CLV across MATCHED picks only (null when none matched). */
  meanClvPct: number | null;
}

const norm = (s: string): string => s.toLowerCase().trim().replace(/\s+/g, " ");

/** Best-effort resolution of the pick's closing price from a snapshot's odds
 *  block, keyed on the canonical market label the engine emits. */
function closingOddsFor(market: string, o: ClosingOddsSnapshot["odds"]): number | null {
  const num = (v: unknown): number | null => {
    const n = typeof v === "string" ? Number(v) : typeof v === "number" ? v : NaN;
    return Number.isFinite(n) && n > 1 ? n : null;
  };
  const m = market.toLowerCase();
  if (m.includes("home") && m.includes("win")) return num(o["1x2"]?.home);
  if (m.includes("away") && m.includes("win")) return num(o["1x2"]?.away);
  if (m === "draw") return num(o["1x2"]?.draw);
  if (m.startsWith("double chance 1x")) return num(o.dc?.["1x"]);
  if (m.startsWith("double chance 12")) return num(o.dc?.["12"]);
  if (m.startsWith("double chance x2")) return num(o.dc?.x2);
  if (m.startsWith("dnb home") || m.includes("draw no bet (home)")) return num(o.dnb?.home);
  if (m.startsWith("dnb away") || m.includes("draw no bet (away)")) return num(o.dnb?.away);
  if (m === "btts yes") return num(o.btts?.yes);
  if (m === "btts no") return num(o.btts?.no);
  const ouMatch = m.match(/over (\d)\.5/);
  if (ouMatch) {
    const key = `ou${ouMatch[1]}5` as "ou15" | "ou25" | "ou35";
    return num((o as Record<string, { over?: number | string | null }>)[key]?.over);
  }
  const ahHome = /ah home -(\d(?:\.5)?)/.exec(m);
  if (ahHome && Math.abs(Number(ahHome[1]) - Math.abs(o.ah?.line ?? 99)) < 0.01)
    return num(o.ah?.home);
  const ahAway = /ah away \+(\d(?:\.5)?)/.exec(m);
  if (ahAway && Math.abs(Number(ahAway[1]) - (o.ah?.line ?? 99)) < 0.01)
    return num(o.ah?.away);
  return null;
}

export function buildClvLedger(
  picks: ClvPickInput[],
  snapshots: ClosingOddsSnapshot[]
): ClvLedgerResult {
  // Index snapshots twice: by eventId (exact) and by normalized pairing+date
  // (fallback when eventIds differ between scrape generations).
  const byEvent = new Map<string, ClosingOddsSnapshot>();
  const byPair = new Map<string, ClosingOddsSnapshot>();
  for (const s of snapshots) {
    byEvent.set(s.eventId, s);
    byPair.set(`${norm(s.fixtureId.split("|")[0] ?? "")}|${s.kickoff.slice(0, 10)}`, s);
  }

  const entries: ClvEntry[] = picks.map((p) => {
    let snap: ClosingOddsSnapshot | undefined;
    if (p.eventId) snap = byEvent.get(p.eventId);
    if (!snap) {
      const pairKey = `${[p.home, p.away].map(norm).sort().join("|")}|${p.kickoffUtc.slice(0, 10)}`;
      snap =
        byPair.get(pairKey) ??
        [...byEvent.values()].find(
          (s) =>
            s.kickoff.slice(0, 10) === p.kickoffUtc.slice(0, 10) &&
            ([p.home, p.away].every((t) => s.fixtureId.toLowerCase().includes(norm(t))) ||
              [p.home, p.away].every((t) => s.eventId.toLowerCase().includes(norm(t))))
        );
    }
    const closing = snap ? closingOddsFor(p.market, snap.odds) : null;
    const clvPct =
      closing != null && p.bookOdds > 0
        ? Math.round((p.bookOdds / closing - 1) * 10000) / 100
        : null;
    return {
      home: p.home,
      away: p.away,
      kickoffUtc: p.kickoffUtc,
      market: p.market,
      takenOdds: p.bookOdds,
      closingOdds: closing,
      clvPct,
      matched: closing != null,
    };
  });

  const matched = entries.filter((e) => e.clvPct != null);
  const meanClvPct =
    matched.length > 0
      ? Math.round(
          (matched.reduce((s, e) => s + (e.clvPct as number), 0) / matched.length) * 100
        ) / 100
      : null;
  return { entries, matchedCount: matched.length, meanClvPct };
}
