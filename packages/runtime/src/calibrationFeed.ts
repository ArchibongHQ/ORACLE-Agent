/** PR-7 — calibration feedback loop write side.
 *
 *  Revives the dead `oracle_v2026_ledger`: after a day's fixtures resolve, settle
 *  each fixture's deterministic top pick against the final score and append the
 *  outcome to the calibration ledger. That ledger is what the engine's dormant
 *  `calibFactor` + isotonic 1x2 calibration read back (execution/index.ts:1709/1813),
 *  so without this write side those code paths were permanently no-ops.
 *
 *  Settlement is deterministic and family-scoped — only families we can settle
 *  purely from the final 1x2 score (match result / double chance / DNB / goals O/U /
 *  BTTS / team totals / correct score / asian_handicap) are recorded. Corners,
 *  cards, half-scoped markets, and exotics are skipped+counted:
 *    - corners/cards need counts ResolutionRecord doesn't capture at all.
 *    - half-scoped markets need the half-time score, which ResolutionRecord
 *      doesn't carry either.
 *    - asian_handicap [S1, CLOSED]: the line now rides the pick
 *      (EVMarket.hcpLine, threaded from route.hcpNum at analysis time), so
 *      AH settles as a pure (score, line) function — whole (push exact),
 *      half (no push), quarter (half-win/half-loss splits). Picks without a
 *      parsed line stay skipped+counted, never desc-parsed.
 *  `appendResolvedToLedger`'s per-family skip/settle breakdown (not just an
 *  aggregate count) makes this an explicit, auditable subset rather than a
 *  silent one — see its docstring. */
import type {
  AnalysisRecord,
  BetRecord,
  CalibrationMetrics,
  EVMarket,
  ResolutionRecord,
} from "@oracle/engine";
import {
  CalibrationEngine,
  dcCovers,
  dirOfDesc,
  lineOfDesc,
  segmentKey,
  sideOfDesc,
} from "@oracle/engine";
import type { StoragePort } from "@oracle/storage";
import { STORAGE_KEYS, withKeyLock } from "@oracle/storage";

/** Default cap on the persisted ledger (ORACLE_LEDGER_MAX). The local PGlite store
 *  rewrites the whole array on every append; an unbounded ledger eventually corrupts
 *  the WASM heap — same rationale as MAX_MANIFEST_HISTORY in analyze.ts. */
export const DEFAULT_LEDGER_MAX = 2000;

type SettleOutcome = "win" | "loss" | "push" | "half-win" | "half-loss";

/** The clean, single-outcome desc to settle from. Every EVMarket producer
 *  (execution/index.ts's per-family scanMarkets BLOCKs, its "AllMarkets Scan"
 *  catch-all, and marketsV3/analyzeFixtureMarkets.ts) sets `side` to the bare
 *  outcome text (e.g. "Draw or Away"); only `label` can be a composited
 *  display string (execution/index.ts's AllMarkets Scan path builds
 *  `${marketName} — ${outcome.desc}`, and the market catalog has entries like
 *  "Double Chance - 1UP" whose digits would otherwise contaminate parsing —
 *  see descParse.ts). Prefer `side`; fall back to `label` when absent. */
function settleDesc(pick: EVMarket): string {
  return (pick.side ?? pick.label ?? "").toLowerCase();
}

/** Deterministically settle one pick against the final score. Returns null when
 *  the family/desc can't be settled from the 1x2 score alone (caller skips+logs). */
export function settlePick(
  pick: EVMarket,
  homeGoals: number,
  awayGoals: number
): SettleOutcome | null {
  const desc = settleDesc(pick);
  const total = homeGoals + awayGoals;
  const actual: "home" | "draw" | "away" =
    homeGoals > awayGoals ? "home" : homeGoals < awayGoals ? "away" : "draw";

  switch (pick.family) {
    case "match_result": {
      if (desc.includes("draw") || desc.trim() === "x") return actual === "draw" ? "win" : "loss";
      const side = sideOfDesc(desc);
      return side ? (actual === side ? "win" : "loss") : null;
    }
    case "double_chance": {
      const covers = dcCovers(desc);
      return covers ? (covers.has(actual) ? "win" : "loss") : null;
    }
    case "dnb": {
      const side = sideOfDesc(desc);
      if (!side) return null;
      if (actual === "draw") return "push";
      return actual === side ? "win" : "loss";
    }
    case "goals_ou": {
      const dir = dirOfDesc(desc);
      const line = lineOfDesc(desc);
      if (!dir || line === null) return null;
      if (total === line) return "push";
      const over = total > line;
      return dir === "over" ? (over ? "win" : "loss") : over ? "loss" : "win";
    }
    case "team_total": {
      const side = sideOfDesc(desc);
      const dir = dirOfDesc(desc);
      const line = lineOfDesc(desc);
      if (!side || !dir || line === null) return null;
      const g = side === "home" ? homeGoals : awayGoals;
      if (g === line) return "push";
      const over = g > line;
      return dir === "over" ? (over ? "win" : "loss") : over ? "loss" : "win";
    }
    case "btts": {
      const yes = /\b(yes|gg)\b/.test(desc);
      const no = /\b(no|ng)\b/.test(desc);
      if (!yes && !no) return null;
      const both = homeGoals > 0 && awayGoals > 0;
      return (yes ? both : !both) ? "win" : "loss";
    }
    case "asian_handicap": {
      // [S1] Grade AH as a pure (score, line) function. The line rides the
      // pick (EVMarket.hcpLine, threaded from the route — never parsed out
      // of display text); the side resolves via sideOfDesc like every other
      // family. Whole ball: push exact. Half ball: no push possible.
      // Quarter ball: two half-stakes (floor/half-ceil split) combined —
      // win+push = half-win, loss+push = half-loss (win+loss is impossible:
      // the halves differ by exactly 0.5 on integer goal margins).
      const line = (pick as { hcpLine?: unknown }).hcpLine;
      if (typeof line !== "number" || !Number.isFinite(line)) return null;
      const side = sideOfDesc(desc);
      if (!side) return null;
      const margin =
        (side === "home" ? homeGoals : awayGoals) +
        line -
        (side === "home" ? awayGoals : homeGoals);
      const settleHalf = (m: number): SettleOutcome | null => {
        if (!Number.isInteger(m * 2)) return null;
        if (m > 0) return "win";
        if (m < 0) return "loss";
        return "push";
      };
      const frac = line - Math.floor(line);
      if (frac !== 0.25 && frac !== 0.75) {
        return settleHalf(margin);
      }
      const lo = Math.floor(line * 2) / 2;
      const first = settleHalf(margin - (line - lo));
      const second = settleHalf(margin + (lo + 0.5 - line));
      if (!first || !second) return null;
      if (first === second) return first;
      if (first === "win" || second === "win") return "half-win";
      if (first === "loss" || second === "loss") return "half-loss";
      return "push";
    }
    case "correct_score": {
      // Same regex as engines/exotics.ts's priceCorrectScore — the only desc
      // shape that ever reaches a live pick (no "any other score" catch-all
      // is priced), so no other format needs handling here.
      const m = desc.match(/^(\d+)\s*[-:]\s*(\d+)$/);
      if (!m) return null;
      const h = Number.parseInt(m[1]!, 10);
      const a = Number.parseInt(m[2]!, 10);
      return h === homeGoals && a === awayGoals ? "win" : "loss";
    }
    default:
      // corners / cards / half / exotics — not settleable
      // from the final 1x2 score this round; see the file header for why
      // each specific family stays unsettled (data gap vs. line-recoverability
      // gap are different reasons, not one blanket "no data" bucket).
      return null;
  }
}

// ── [2026-09-05 Phase 4] methodTag + O1-O5 override taxonomy ─────────────────
// Mirrors the calibration Breakdown grouping: family → method tag; the
// O1-O5 override strings are read from the AnalysisRecord when present.
function methodTagOf(family: string | undefined): string {
  switch (family) {
    case "goals_ou":
    case "team_total":
    case "btts":
    case "half":
      return "goals-family";
    case "double_chance":
    case "dnb":
    case "asian_handicap":
      return "insurance";
    case "match_result":
      return "result";
    default:
      return "other";
  }
}

/** [2026-09-05 Phase 9 - SS12.4] The resolve-failure tag (S1-S11, engine's
 * FAILURE_TAGS taxonomy) stamped by the resolve path when the pick could not
 * be resolved for an observable reason. Read off the AnalysisRecord (same
 * opt-in pattern as overridesOf) - the ledger records it verbatim, never
 * invents one. Undefined when the pick resolved normally. */
function failureTagOf(rec: AnalysisRecord): string | undefined {
  const t = (rec as unknown as { failureTag?: string }).failureTag;
  return typeof t === "string" && /^S([1-9]|1[01])$/.test(t) ? t : undefined;
}
function overridesOf(rec: AnalysisRecord): string[] | undefined {
  const o = (rec as unknown as { overrides?: string[] }).overrides;
  return Array.isArray(o) && o.length > 0 ? [...new Set(o)].sort() : undefined;
}

/** Build a resolved BetRecord from an analysis record + its resolution, or null
 *  when the pick's family can't be settled. `id = analysisId` makes re-resolving
 *  the same fixture idempotent (upsert, never duplicate). */
function toBetRecord(rec: AnalysisRecord, res: ResolutionRecord): BetRecord | null {
  const pick = rec.deterministicTopPick;
  if (!pick) return null;
  return betFromPick(pick, rec, res, true);
}

/** Shared builder: shipped picks go to the calibration ledger, discarded
 *  (S2 pilot) to the counterfactual ledger with shipped:false. */
function betFromPick(
  pick: EVMarket,
  rec: AnalysisRecord,
  res: ResolutionRecord,
  shipped: boolean,
  idSuffix = ""
): BetRecord | null {
  const outcome = settlePick(pick, res.homeGoals, res.awayGoals);
  if (!outcome) return null;
  const clv = res.realisedCLV ?? null;
  return {
    id: `${rec.analysisId}${idSuffix}`,
    status: "resolved",
    home: rec.home,
    away: rec.away,
    league: rec.league,
    mp: pick.mp,
    odds: pick.odds,
    outcome,
    shipped,
    homeGoals: res.homeGoals,
    awayGoals: res.awayGoals,
    closingOdds: clv != null && pick.odds ? pick.odds / (1 + clv) : undefined,
    clv,
    fp: {
      home: rec.probabilities.home,
      draw: rec.probabilities.draw,
      away: rec.probabilities.away,
    },
    marketType: pick.cat,
    family: pick.family,
    methodTag: methodTagOf(pick.family),
    ...(pick.pivotedFrom ? { pivotedFrom: pick.pivotedFrom } : {}),
    ...(overridesOf(rec) ? { overrides: overridesOf(rec) } : {}),
    ...(failureTagOf(rec) ? { failureTag: failureTagOf(rec) } : {}),
    resolvedAt: res.resolvedAt,
    loggedAt: rec.analysedAt,
    // [Wave 2, WS2-A] segmentKey + epoch for calculate()'s per-segment
    // calibFactor accumulation. `epoch` is the DECIDED date (analysedAt's
    // date portion, the same field already used for `loggedAt` above) — not
    // res.resolvedAt, which is when the fixture finished, not when the pick
    // was priced (and therefore not the field the P0-2/P0-3 pricing-behavior
    // boundary check needs).
    segmentKey: rec.league && pick.family ? segmentKey(rec.league, pick.family) : undefined,
    epoch: rec.analysedAt ? rec.analysedAt.slice(0, 10) : undefined,
  };
}

/** [S2 pilot] Grade the top-K non-shipped legs per fixture as counterfactuals.
 *  Ranked by rankingScore desc, excluding the shipped top pick (matched by
 *  label+odds). Returns BetRecords with shipped:false — the caller writes
 *  them to the counterfactual key ONLY. */
export const COUNTERFACTUAL_TOP_K = 3;
export function gradeDiscarded(
  rec: AnalysisRecord,
  res: ResolutionRecord,
  k = COUNTERFACTUAL_TOP_K
): BetRecord[] {
  const shipped = rec.deterministicTopPick;
  const keyOf = (m: EVMarket): string => `${m.label ?? ""}@${m.odds ?? 0}`;
  const shippedKey = shipped ? keyOf(shipped) : null;
  const cands = (rec.evMarkets ?? [])
    .filter((m) => keyOf(m) !== shippedKey)
    .sort((a, b) => (b.rankingScore ?? 0) - (a.rankingScore ?? 0))
    .slice(0, k);
  const out: BetRecord[] = [];
  cands.forEach((m, i) => {
    const bet = betFromPick(m, rec, res, false, `:cf${i}`);
    if (bet) out.push(bet);
  });
  return out;
}

/** Per-family settle/skip counts from one appendResolvedToLedger call — makes
 *  a ledger that's silently settling only a biased subset of families visible
 *  (e.g. "half: 0 settled, 12 skipped" every single day) instead of looking
 *  identical to a healthy ledger behind one aggregate `skipped` number. */
export type SettlementFamilyBreakdown = Record<string, { settled: number; skipped: number }>;

/** Settle each resolved fixture's top pick and upsert into the calibration ledger
 *  under ONE key lock (read → dedupe-by-id → prune → write). Never per-pick
 *  round-trips. Returns the appended/skipped counts (+ per-family breakdown)
 *  and the post-write metrics. */
export async function appendResolvedToLedger(
  storage: StoragePort,
  resolved: ResolutionRecord[],
  dayRecords: AnalysisRecord[],
  opts: { maxLedger?: number; epochStart?: string } = {}
): Promise<{
  appended: number;
  skipped: number;
  byFamily: SettlementFamilyBreakdown;
  metrics: CalibrationMetrics;
}> {
  const maxLedger = opts.maxLedger ?? DEFAULT_LEDGER_MAX;
  const byFixture = new Map(dayRecords.map((r) => [r.fixtureId, r]));
  const settled: BetRecord[] = [];
  let skipped = 0;
  const byFamily: SettlementFamilyBreakdown = {};
  const bump = (family: string | undefined, key: "settled" | "skipped") => {
    const fam = family ?? "unknown";
    byFamily[fam] ??= { settled: 0, skipped: 0 };
    byFamily[fam][key]++;
  };
  for (const res of resolved) {
    const rec = byFixture.get(res.fixtureId);
    const bet = rec ? toBetRecord(rec, res) : null;
    if (bet) {
      settled.push(bet);
      bump(bet.family, "settled");
    } else {
      skipped++;
      bump(rec?.deterministicTopPick?.family, "skipped");
    }
    // [S2 pilot] Grade the top-3 discarded legs into the SEPARATE
    // counterfactual ledger — never into calibration (pricing factors must
    // only learn from shipped picks). Same idempotency + bound discipline.
    if (rec) {
      const cfs = gradeDiscarded(rec, res);
      if (cfs.length) {
        await withKeyLock(STORAGE_KEYS.counterfactualLedger, async () => {
          const existing =
            (await storage.get<BetRecord[]>(STORAGE_KEYS.counterfactualLedger)) ?? [];
          const byId = new Map<string, BetRecord>(existing.map((b) => [b.id ?? "", b]));
          for (const b of cfs) byId.set(b.id!, b);
          await storage.set(
            STORAGE_KEYS.counterfactualLedger,
            Array.from(byId.values()).slice(-maxLedger)
          );
        });
      }
    }
  }

  const engine = new CalibrationEngine(storage);
  if (settled.length === 0) {
    const existing = (await storage.get<BetRecord[]>(STORAGE_KEYS.calibrationLedger)) ?? [];
    return {
      appended: 0,
      skipped,
      byFamily,
      metrics: engine.calculate(existing, opts.epochStart),
    };
  }

  const metrics = await withKeyLock(STORAGE_KEYS.calibrationLedger, async () => {
    const existing = (await storage.get<BetRecord[]>(STORAGE_KEYS.calibrationLedger)) ?? [];
    const byId = new Map<string, BetRecord>(existing.map((b) => [b.id ?? "", b]));
    for (const b of settled) byId.set(b.id!, b);
    const merged = Array.from(byId.values()).slice(-maxLedger);
    await storage.set(STORAGE_KEYS.calibrationLedger, merged);
    return engine.calculate(merged, opts.epochStart);
  });
  return { appended: settled.length, skipped, byFamily, metrics };
}

/** Read side: load the ledger once and compute its metrics. Fail-open — a missing,
 *  corrupt, or non-array ledger returns null so the engine keeps calibFactor=1.0
 *  and the run continues (PR-7 hard constraint). `epochStart` [Wave 2, WS2-A]:
 *  threaded through to `calculate()` so segment-mode metrics use the caller's
 *  configured `calibrationEpochStart` rather than the hardcoded fallback. */
export async function loadLedgerState(
  storage: StoragePort,
  epochStart?: string
): Promise<{ bets: BetRecord[]; metrics: CalibrationMetrics } | null> {
  try {
    const bets = await storage.get<BetRecord[]>(STORAGE_KEYS.calibrationLedger);
    if (!Array.isArray(bets)) return null;
    return { bets, metrics: new CalibrationEngine(storage).calculate(bets, epochStart) };
  } catch {
    return null;
  }
}

/** [Wave 3, WS3-D] Slate-wide rollup of CalibrationMetrics.segmentClv — total
 *  post-epoch bet count across every (league,family) segment, the covered
 *  fraction (recovering `covered = round(n * coverage)` per segment, per that
 *  field's own doc comment), and the coverage-weighted mean sharp-reference
 *  CLV over only the covered bets. `clv` is null when nothing is covered yet
 *  (never a fake zero). This IS the metric WS2-C's un-zero-weight criterion
 *  for S02-S05 reads ("≥95% coverage over 7 consecutive slates") — surfacing
 *  it as a headline lets that bar be watched at a glance instead of only via
 *  a manual ledger query. */
export function rollupSegmentClv(m: CalibrationMetrics): { clv: number | null; coverage: number } {
  const segments = Object.values(m.segmentClv ?? {});
  let totalN = 0;
  let totalCovered = 0;
  let coveredClvSum = 0;
  for (const seg of segments) {
    totalN += seg.n;
    const covered = Math.round(seg.n * seg.coverage);
    totalCovered += covered;
    if (seg.clv != null) coveredClvSum += seg.clv * covered;
  }
  return {
    clv: totalCovered > 0 ? coveredClvSum / totalCovered : null,
    coverage: totalN > 0 ? totalCovered / totalN : 0,
  };
}

/** One-line human-readable metrics block for the resolve report / Telegram. */
export function formatCalibrationMetrics(m: CalibrationMetrics): string {
  const pct = (x: number) => `${(x * 100).toFixed(1)}%`;
  const num = (x: number | null, dp = 4) => (x != null ? x.toFixed(dp) : "n/a");
  const sharpClv = rollupSegmentClv(m);
  return [
    `n=${m.resolvedCount}`,
    `hit=${pct(m.winRate)}`,
    `Brier=${num(m.brier)}`,
    `ECE=${num(m.ece)}`,
    `logLoss=${num(m.logLoss)}`,
    `CLV=${pct(m.clv)}`,
    `sharpCLV=${sharpClv.clv != null ? num(sharpClv.clv) : "n/a"} (cov=${pct(sharpClv.coverage)})`,
    `calibFactor=${m.calibFactor.toFixed(3)}`,
  ].join(" · ");
}

/** One-line per-family settle/skip breakdown for the resolve report — makes a
 *  ledger that's silently biased toward 1x2-derivable families visible in the
 *  same place calibration metrics already surface. Omits families with zero
 *  activity; returns null when nothing settled or skipped this run. */
export function formatSettlementBreakdown(byFamily: SettlementFamilyBreakdown): string | null {
  const families = Object.keys(byFamily).sort();
  if (families.length === 0) return null;
  const parts = families.map((f) => {
    const { settled, skipped } = byFamily[f]!;
    return `${f}=${settled}/${settled + skipped}`;
  });
  return `Settlement by family (settled/total): ${parts.join(", ")}`;
}

// ── [2026-09-07 — A4 side-bias audit] ────────────────────────────────────────
// Report-only class-specific reliability audit over the calibration ledger.
// The classic football-modelling side bias is class-shaped: a model can look
// well-calibrated in aggregate while systematically overstating home chances
// (or understating draws). The published benchmark this audit follows
// (Football Proof AI, 1,900 EPL matches) makes the same methodological point:
// "one aggregate can hide class-specific failure" — read home/draw/away
// reliability SEPARATELY. Each row: mean predicted probability for the class,
// observed frequency of the class, and bias = observed − predicted (positive
// ⇒ the model UNDERSTATES the class; negative ⇒ overstates). This is an
// AUDIT, not a correction: nothing here feeds back into pricing until the
// owner decides, and small samples are labelled, never hidden.

export interface SideBiasRow {
  n: number;
  meanProb: number;
  observed: number;
  bias: number;
}

export interface SideBiasAudit {
  totalN: number;
  classes: {
    home: SideBiasRow | null;
    draw: SideBiasRow | null;
    away: SideBiasRow | null;
  };
}

/** Pure: per-class (home/draw/away) reliability rows from settled ledger bets.
 *  Only bets with numeric 1x2 probabilities AND final scores contribute — an
 *  absent field never contributes (same fail-open rule as the whole feed). */
export function sideBiasAudit(bets: BetRecord[]): SideBiasAudit {
  const acc: Record<"home" | "draw" | "away", { n: number; sum: number; hits: number }> = {
    home: { n: 0, sum: 0, hits: 0 },
    draw: { n: 0, sum: 0, hits: 0 },
    away: { n: 0, sum: 0, hits: 0 },
  };
  for (const b of bets) {
    const h = typeof b.fp?.home === "number" ? b.fp.home : null;
    const d = typeof b.fp?.draw === "number" ? b.fp.draw : null;
    const a = typeof b.fp?.away === "number" ? b.fp.away : null;
    const hg = typeof b.homeGoals === "number" ? b.homeGoals : null;
    const ag = typeof b.awayGoals === "number" ? b.awayGoals : null;
    if (h == null || d == null || a == null || hg == null || ag == null) continue;
    const actual: "home" | "draw" | "away" = hg > ag ? "home" : hg < ag ? "away" : "draw";
    for (const cls of ["home", "draw", "away"] as const) {
      const p = cls === "home" ? h : cls === "draw" ? d : a;
      acc[cls].n += 1;
      acc[cls].sum += p;
      if (actual === cls) acc[cls].hits += 1;
    }
  }
  const row = (x: { n: number; sum: number; hits: number }): SideBiasRow | null => {
    if (x.n === 0) return null;
    const meanProb = x.sum / x.n;
    const observed = x.hits / x.n;
    return { n: x.n, meanProb, observed, bias: observed - meanProb };
  };
  return {
    totalN: acc.home.n,
    classes: { home: row(acc.home), draw: row(acc.draw), away: row(acc.away) },
  };
}

/** One-line human-readable side-bias block for the resolve report. Returns
 *  null when the ledger has no settleable bets. Classes with fewer than
 *  `minN` observations carry an explicit small-sample tag instead of a
 *  confident number — bias on n=8 is noise, and saying so IS the report. */
export function formatSideBiasAudit(a: SideBiasAudit, minN = 30): string | null {
  if (a.totalN === 0) return null;
  const pct = (x: number) => `${(x * 100).toFixed(1)}%`;
  const cell = (cls: string, r: SideBiasRow | null): string => {
    if (!r) return `${cls}=n/a`;
    const small = r.n < minN ? " (small n)" : "";
    const dir = r.bias >= 0 ? "under" : "over";
    return `${cls}: pred ${pct(r.meanProb)} vs obs ${pct(r.observed)} (bias ${pct(r.bias)}, ${dir}stated, n=${r.n}${small})`;
  };
  return `Side-bias audit — ${cell("home", a.classes.home)}; ${cell("draw", a.classes.draw)}; ${cell("away", a.classes.away)}`;
}
