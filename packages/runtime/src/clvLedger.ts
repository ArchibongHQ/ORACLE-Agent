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
 * the worker's sweep (STORAGE_KEYS.closingOddsSnapshots). `loadClosingIndex`
 * reads the closing-odds JSONL (the only I/O here); everything else is pure —
 * persistence lives in the caller.
 */
import { createReadStream } from "node:fs";
import { join } from "node:path";
import { createInterface } from "node:readline";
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
  /** [v6 0.3] Which source produced `closingOdds` (matched entries only). */
  closingSource?: "jsonl" | "legacy";
  /** [2026-09-20 A3] Present ONLY on unmatched entries — machine-readable
   *  failure class: "no_snapshot" | "odds_null_at_close" |
   *  "unresolvable_market:<label>". Makes a 0/N day diagnosable at a glance. */
  unmatchedReason?: string;
}

export interface ClvLedgerResult {
  entries: ClvEntry[];
  matchedCount: number;
  /** Mean CLV across MATCHED picks only (null when none matched). */
  meanClvPct: number | null;
}

/** One sighting of a closing price (a row of `.tmp/closing_odds/<date>.jsonl`,
 *  written by tools/settlement/closing_odds.py). */
export interface ClosingSighting {
  price: number;
  seenAt: string;
  kickoffUtc: string;
}

/** Index of the per-date closing-odds JSONL: eventId -> type_key -> sightings. */
export interface ClosingIndex {
  fileFound: boolean;
  byEvent: Map<string, Map<string, ClosingSighting[]>>;
}

/** Stream `<dir>/<date>.jsonl` line by line, keeping only rows for `eventIds`
 *  (the file can be ~190 MB/day). Fields used: eventId, type_key, odds_closing,
 *  seen_at, kickoff_utc. Never throws: a missing/unreadable file yields
 *  `fileFound: false`. */
export async function loadClosingIndex(
  dir: string,
  date: string,
  eventIds: Iterable<string>
): Promise<ClosingIndex> {
  const want = new Set<string>(eventIds);
  const byEvent = new Map<string, Map<string, ClosingSighting[]>>();
  const path = join(dir, `${date}.jsonl`);
  try {
    const stream = createReadStream(path, { encoding: "utf8" });
    const opened = new Promise<void>((resolve, reject) => {
      stream.once("open", () => resolve());
      stream.once("error", reject);
    });
    await opened;
    const rl = createInterface({ input: stream, crlfDelay: Infinity });
    for await (const line of rl) {
      if (!line) continue;
      // Cheap substring pre-filter: skip the JSON.parse unless a wanted id appears.
      let candidate = false;
      for (const id of want) {
        if (line.includes(id)) {
          candidate = true;
          break;
        }
      }
      if (!candidate) continue;
      try {
        const r = JSON.parse(line) as {
          eventId?: unknown;
          type_key?: unknown;
          odds_closing?: unknown;
          seen_at?: unknown;
          kickoff_utc?: unknown;
        };
        if (typeof r.eventId !== "string" || !want.has(r.eventId)) continue;
        if (typeof r.type_key !== "string" || typeof r.seen_at !== "string") continue;
        const price = typeof r.odds_closing === "number" ? r.odds_closing : Number.NaN;
        const kickoffUtc = typeof r.kickoff_utc === "string" ? r.kickoff_utc : "";
        let labels = byEvent.get(r.eventId);
        if (!labels) {
          labels = new Map();
          byEvent.set(r.eventId, labels);
        }
        const arr = labels.get(r.type_key) ?? [];
        arr.push({ price, seenAt: r.seen_at, kickoffUtc });
        labels.set(r.type_key, arr);
      } catch {
        // malformed line: skip
      }
    }
    return { fileFound: true, byEvent };
  } catch (err) {
    if ((err as NodeJS.ErrnoException)?.code !== "ENOENT") {
      process.stderr.write(`[clv-ledger] WARN closing_odds read failed (${path}): ${String(err)}
`);
    }
    return { fileFound: false, byEvent };
  }
}

/** Exact-key lookup: latest sighting strictly before kickoff. */
function jsonlClosing(
  idx: ClosingIndex,
  eventId: string | undefined,
  market: string,
  pickKickoffUtc: string
): { price: number | null; reason: string } {
  if (!idx.fileFound) return { price: null, reason: "no_closing_file" };
  const labels = eventId ? idx.byEvent.get(eventId) : undefined;
  if (!labels) return { price: null, reason: "event_absent_from_closing_file" };
  const rows = labels.get(market);
  if (!rows) return { price: null, reason: `label_absent_for_event:${market}` };
  let best: ClosingSighting | null = null;
  let bestSeen = Number.NEGATIVE_INFINITY;
  let nullBeforeKickoff = false;
  for (const r of rows) {
    const ko = parseUtc(r.kickoffUtc || pickKickoffUtc);
    const seen = parseUtc(r.seenAt);
    if (!Number.isFinite(ko) || !Number.isFinite(seen) || seen >= ko) continue;
    if (!(r.price > 1)) {
      nullBeforeKickoff = true;
      continue;
    }
    if (!best || seen > bestSeen) {
      best = r;
      bestSeen = seen;
    }
  }
  if (best) return { price: best.price, reason: "" };
  return {
    price: null,
    reason: nullBeforeKickoff ? "odds_null_at_close" : "only_post_kickoff_sightings",
  };
}

/** Date.parse reads a zone-less timestamp as local time; the Python writer means UTC. */
function parseUtc(s: string): number {
  let t = s.trim();
  if (/^\d{4}-\d{2}-\d{2} \d/.test(t)) t = t.replace(" ", "T");
  if (!/(?:Z|[+-]\d{2}:?\d{2})$/i.test(t)) t += "Z";
  return Date.parse(t);
}

const norm = (s: string): string => s.toLowerCase().trim().replace(/\s+/g, " ");

/** Best-effort resolution of the pick's closing price from a snapshot's odds
 *  block, keyed on the canonical market label the engine emits. The label
 *  universe mirrors the live slate (verified 2026-09-20): team totals, FH
 *  overs, integer OU lines, BTTS, DC, DNB — not just the classic 1X2/decimals
 *  families the original resolver handled. [2026-10-03] Goal Bounds team
 *  bands added (forward-compatible — resolves once snapshots carry `gb`). */
function closingOddsFor(market: string, o: ClosingOddsSnapshot["odds"]): number | null {
  const num = (v: unknown): number | null => {
    const n = typeof v === "string" ? Number(v) : typeof v === "number" ? v : NaN;
    return Number.isFinite(n) && n > 1 ? n : null;
  };
  const m = market.toLowerCase();
  // ── Team totals ("Home Over 0.5" / "Away Over 0.5") ─────────────────────────
  const tt = /^(home|away)\s+over\s+(\d+(?:\.\d+)?)/.exec(m);
  if (tt) {
    if (tt[2] === "0.5") {
      const blk = tt[1] === "home" ? o.tt_home_05 : o.tt_away_05;
      return num(blk?.over);
    }
    return null; // team-total ladder beyond 0.5: no closing key captured
  }
  // ── FH overs ("FH Over 0.5") ────────────────────────────────────────────────
  const fh = /^fh over (\d(?:\.\d+)?)/.exec(m);
  if (fh) return null; // _parse_odds emits no fh key — captured as future work
  // ── Integer OU ("Over 2") vs decimal OU ("Over 2.5 Goals") ─────────────────
  const intOu = /^over (\d+)$/.exec(m);
  if (intOu) return null; // integer lines: no closing key captured
  // ── Classic families ────────────────────────────────────────────────────────
  if (m.includes("home") && m.includes("win")) return num(o["1x2"]?.home);
  if (m.includes("away") && m.includes("win") && !m.includes("over")) return num(o["1x2"]?.away);
  if (m === "draw") return num(o["1x2"]?.draw);
  if (m.startsWith("double chance 1x")) return num(o.dc?.["1x"]);
  if (m.startsWith("double chance 12")) return num(o.dc?.["12"]);
  if (m.startsWith("double chance x2")) return num(o.dc?.x2);
  // [2026-10-21] The Python engine (the default board since #161) spells the same three
  // DC books out. Without these, every DC pick from a `python` slate stamped
  // `unresolvable_market` and never matched a closing price.
  if (m.startsWith("double chance home or draw")) return num(o.dc?.["1x"]);
  if (m.startsWith("double chance home or away")) return num(o.dc?.["12"]);
  if (m.startsWith("double chance draw or away")) return num(o.dc?.x2);
  if (m.startsWith("dnb home") || m.includes("draw no bet (home)")) return num(o.dnb?.home);
  if (m.startsWith("dnb away") || m.includes("draw no bet (away)")) return num(o.dnb?.away);
  if (m === "btts yes") return num(o.btts?.yes);
  if (m === "btts no") return num(o.btts?.no);
  const ouMatch = m.match(/over (\d)\.5/);
  if (ouMatch) {
    const key = `ou${ouMatch[1]}5` as "ou15" | "ou25" | "ou35";
    return num((o as Record<string, { over?: number | string | null }>)[key]?.over);
  }
  const underMatch = m.match(/under (\d)\.5/);
  if (underMatch) {
    const key = `ou${underMatch[1]}5` as "ou15" | "ou25" | "ou35";
    return num((o as Record<string, { under?: number | string | null }>)[key]?.under);
  }
  const ahHome = /ah home -(\d(?:\.5)?)/.exec(m);
  if (ahHome && Math.abs(Number(ahHome[1]) - Math.abs(o.ah?.line ?? 99)) < 0.01)
    return num(o.ah?.home);
  const ahAway = /ah away \+(\d(?:\.5)?)/.exec(m);
  if (ahAway && Math.abs(Number(ahAway[1]) - (o.ah?.line ?? 99)) < 0.01) return num(o.ah?.away);
  // ── Goal Bounds ("Goal Bounds - Away 1-3") ─────────────────────────────────
  // [2026-10-03] Resolves against the snapshot's `gb` block when present (see
  // ClosingOddsSnapshotOdds.gb). The scraper does not capture GB odds yet, so
  // today this still stamps `unresolvable_market:Goal Bounds - …` — honestly,
  // and the day the snapshots carry the block these picks start matching with
  // no code change here. Band keys are bare ("1-3"); trailing "+" (open-ended
  // top band) and whitespace are normalized, never rejected.
  const gb = /^goal bounds - (home|away) ([\d\s\-+]+)/.exec(m);
  if (gb) {
    const side = gb[1] as "home" | "away";
    const band = (gb[2] ?? "").replace(/\s+/g, "").replace(/\+$/, "");
    const blk = o.gb?.[side];
    if (blk && typeof blk === "object") {
      for (const [k, v] of Object.entries(blk)) {
        if (k.replace(/\s+/g, "").replace(/\+$/, "") === band) return num(v);
      }
    }
    return null; // block absent or band not captured: honestly unresolvable
  }
  return null;
}

/** Coarse machine-readable reason an entry failed to match — the 0/41-day
 *  diagnosability fix (A3): one glance at the ledger now says WHY nothing
 *  matched (no snapshot at all vs snapshot present but market unresolvable). */
function unmatchedReason(
  hasSnapshot: boolean,
  market: string,
  o: ClosingOddsSnapshot["odds"] | undefined
): string {
  if (!hasSnapshot || !o) return "no_snapshot";
  if (closingOddsFor(market, o) == null) return `unresolvable_market:${market}`;
  return "odds_null_at_close";
}

export function buildClvLedger(
  picks: ClvPickInput[],
  snapshots: ClosingOddsSnapshot[],
  closing?: ClosingIndex
): ClvLedgerResult {
  // Index snapshots twice: by eventId (exact) and by normalized pairing+date
  // (fallback when eventIds differ between scrape generations). The pair key
  // MUST be built the same way on both sides — sorted normalized team pair +
  // kickoff date — or the fallback can never match (found live 2026-09-20:
  // the snapshot side used only fixtureId.split("|")[0], the lookup side the
  // sorted pair ⇒ byPair was dead weight).
  const byEvent = new Map<string, ClosingOddsSnapshot>();
  const byPair = new Map<string, ClosingOddsSnapshot>();
  for (const s of snapshots) {
    byEvent.set(s.eventId, s);
    const [pairHome, pairAway] = s.fixtureId.split("|");
    const pairKey = `${[norm(pairHome ?? ""), norm(pairAway ?? "")].sort().join("|")}|${s.kickoff.slice(0, 10)}`;
    byPair.set(pairKey, s);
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
    const jl = closing ? jsonlClosing(closing, p.eventId, p.market, p.kickoffUtc) : null;
    const legacy = jl?.price == null && snap ? closingOddsFor(p.market, snap.odds) : null;
    const closingPrice = jl?.price ?? legacy;
    const source: "jsonl" | "legacy" | null =
      jl?.price != null ? "jsonl" : legacy != null ? "legacy" : null;
    const clvPct =
      closingPrice != null && p.bookOdds > 0
        ? Math.round((p.bookOdds / closingPrice - 1) * 10000) / 100
        : null;
    return {
      home: p.home,
      away: p.away,
      kickoffUtc: p.kickoffUtc,
      market: p.market,
      takenOdds: p.bookOdds,
      closingOdds: closingPrice,
      clvPct,
      matched: closingPrice != null,
      ...(source ? { closingSource: source } : {}),
      ...(closingPrice == null
        ? {
            unmatchedReason: jl
              ? `${jl.reason}; ${unmatchedReason(!!snap, p.market, snap?.odds)}`
              : unmatchedReason(!!snap, p.market, snap?.odds),
          }
        : {}),
    };
  });

  const matched = entries.filter((e) => e.clvPct != null);
  const meanClvPct =
    matched.length > 0
      ? Math.round((matched.reduce((s, e) => s + (e.clvPct as number), 0) / matched.length) * 100) /
        100
      : null;
  return { entries, matchedCount: matched.length, meanClvPct };
}
