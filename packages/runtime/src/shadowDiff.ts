/**
 * [2026-10-04 P8 — engine-merge TS seam] The shadow diff: what the Python
 * engine WOULD have shipped, set beside what the TS engine DID ship, for one
 * date. Written to `<tmpRoot>/oracle_engine/shadow_diff_{date}.json` in
 * `ORACLE_ENGINE=shadow` (plan §4.2).
 *
 * Plain English: a side-by-side of the two boards — which picks both engines
 * agree on, which fixtures they both like but bet differently, and what each
 * one has that the other does not. It is evidence for the cutover decision and
 * never changes the board that ships.
 *
 * PUBLIC API (stable):
 *   type ShadowDiff, ShadowDiffCtx, ShadowRow, ShadowPair, ShadowFixtureSplit
 *   fn   diffSlates(tsSlate: unknown, pySlate: unknown, ctx): ShadowDiff   — pure
 *   fn   shadowDiffPath(tmpRoot, date): string
 *   fn   writeShadowDiff(tmpRoot, date, diff, writeFile?): string | null   — best-effort
 *
 * RULES. Informational only: inputs are `unknown`, nothing throws on a missing
 * or malformed field (absent ⇒ null), and output ordering is deterministic
 * (fixture key, then marketType) so the same inputs give byte-identical JSON.
 * A fixture is identified by `eventId` when present, else normalised
 * `home|away`; when either side carries both, the eventId wins for every row
 * on that fixture (so a TS row with an eventId still matches a Python row
 * without one).
 */
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { MARKET_TYPE_CLASS, MARKET_TYPE_SET, type MarketType } from "@oracle/engine";
import { engineOutDir } from "./engineSeam.js";

export interface ShadowRow {
  fixtureKey: string;
  fixture: string;
  league: string | null;
  marketType: string | null;
  market: string | null;
  odds: number | null;
  ev: number | null;
  track: string | null;
  tier: string | null;
  stakePct: number | null;
  cPrime: number | null;
  xPrime: number | null;
}

export interface ShadowPair {
  fixtureKey: string;
  fixture: string;
  league: string | null;
  marketType: string | null;
  ts: ShadowRow;
  py: ShadowRow;
}

export interface ShadowFixtureSplit {
  fixtureKey: string;
  fixture: string;
  league: string | null;
  ts: ShadowRow[];
  py: ShadowRow[];
}

export interface ShadowDiffCtx {
  date: string;
  nowUtc: string | null;
  inputsHash: string | null;
  /** How the Python run ended (the diff is written even when it failed). */
  python?: { ok: true } | { ok: false; cause: string; detail: string };
  /** Top-N veto reasons to keep (default 10). */
  topVetoReasons?: number;
}

export interface ShadowDiff {
  kind: "oracle-engine-shadow-diff";
  generatedFrom: { date: string; nowUtc: string | null; inputsHash: string | null };
  python: { ok: true } | { ok: false; cause: string; detail: string } | null;
  counts: {
    tsRows: number;
    pyRows: number;
    tsFixtures: number;
    pyFixtures: number;
    both: number;
    sameFixtureDifferentMarket: number;
    tsOnly: number;
    pyOnly: number;
    pyUnderLegs: number;
    /** Python rows on the stake-0 Supported tier (§4.3a) — included in pyRows. */
    pySupportedRows: number;
    /** `both` pairs whose Python row is a money (Value/Banker) row. */
    bothMoney: number;
  };
  /** pyRows − tsRows. */
  boardSizeDelta: number;
  stakeTotals: { tsPct: number; pyPct: number };
  both: ShadowPair[];
  sameFixtureDifferentMarket: ShadowFixtureSplit[];
  tsOnly: ShadowRow[];
  pyOnly: ShadowRow[];
  /** Under-goals legs on the Python board. Must be empty (owner rule 2). */
  pyUnderLegs: ShadowRow[];
  analystStatus: string | null;
  pyVetoReasons: Array<{ reason: string; count: number }>;
  engineMeta: Record<string, unknown> | null;
}

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === "string" && v !== "" ? v : null);
const num = (v: unknown): number | null => {
  const n = typeof v === "string" && v.trim() !== "" ? Number(v) : v;
  return typeof n === "number" && Number.isFinite(n) ? n : null;
};
const int = (v: unknown): number | null => {
  const n = num(v);
  return n != null && Number.isInteger(n) ? n : null;
};
const normTeam = (s: unknown): string =>
  String(s ?? "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
const cmp = (a: string, b: string): number => (a < b ? -1 : a > b ? 1 : 0);
const round4 = (n: number): number => Math.round(n * 10_000) / 10_000;

/** The shipped list: selectedTop39 when non-empty, else top39. */
function boardRows(slate: unknown): Array<Record<string, unknown>> {
  if (!isRecord(slate)) return [];
  const sel = Array.isArray(slate.selectedTop39) ? slate.selectedTop39.filter(isRecord) : [];
  if (sel.length > 0) return sel;
  return Array.isArray(slate.top39) ? slate.top39.filter(isRecord) : [];
}

const haOf = (r: Record<string, unknown>): string => `${normTeam(r.home)}|${normTeam(r.away)}`;

function toShadowRow(r: Record<string, unknown>, key: string): ShadowRow {
  return {
    fixtureKey: key,
    fixture: `${String(r.home ?? "?")} v ${String(r.away ?? "?")}`,
    league: str(r.league),
    marketType: str(r.marketType),
    market: str(r.market),
    odds: num(r.bookOdds),
    ev: num(r.evShip) ?? num(r.ev),
    track: str(r.track),
    tier: str(r.tier),
    stakePct: num(r.stakePct),
    cPrime: int(r.cPrime),
    xPrime: int(r.xPrime),
  };
}

const rowOrder = (a: ShadowRow, b: ShadowRow): number =>
  cmp(a.fixtureKey, b.fixtureKey) ||
  cmp(a.marketType ?? "", b.marketType ?? "") ||
  cmp(a.market ?? "", b.market ?? "");

function isUnderLeg(mt: string | null): boolean {
  return mt != null && MARKET_TYPE_SET.has(mt) && MARKET_TYPE_CLASS[mt as MarketType].underLeg;
}

/** A §4.3a Supported row (stake 0, never a money pick). */
const isSupported = (r: ShadowRow): boolean => r.track === "supported" || r.tier === "supported";

function vetoReasons(py: unknown, topN: number): Array<{ reason: string; count: number }> {
  if (!isRecord(py) || !isRecord(py.vetoCensus) || !isRecord(py.vetoCensus.byCategory)) return [];
  return Object.entries(py.vetoCensus.byCategory)
    .map(([reason, c]) => ({ reason, count: num(c) ?? 0 }))
    .sort((a, b) => b.count - a.count || cmp(a.reason, b.reason))
    .slice(0, Math.max(0, topN));
}

/** Pure, deterministic, never throws. */
export function diffSlates(tsSlate: unknown, pySlate: unknown, ctx: ShadowDiffCtx): ShadowDiff {
  const tsRaw = boardRows(tsSlate);
  const pyRaw = boardRows(pySlate);

  // home|away → eventId, from whichever side knows it (sorted ⇒ deterministic).
  const alias = new Map<string, string>();
  for (const r of [...tsRaw, ...pyRaw]) {
    const id = str(r.eventId);
    if (id == null) continue;
    const ha = haOf(r);
    const prev = alias.get(ha);
    if (prev == null || cmp(id, prev) < 0) alias.set(ha, id);
  }
  const keyOf = (r: Record<string, unknown>): string => {
    const id = str(r.eventId) ?? alias.get(haOf(r));
    return id != null ? `id:${id}` : haOf(r);
  };

  const ts = tsRaw.map((r) => toShadowRow(r, keyOf(r))).sort(rowOrder);
  const py = pyRaw.map((r) => toShadowRow(r, keyOf(r))).sort(rowOrder);

  const group = (rows: ShadowRow[]): Map<string, ShadowRow[]> => {
    const m = new Map<string, ShadowRow[]>();
    for (const r of rows) {
      const g = m.get(r.fixtureKey);
      if (g) g.push(r);
      else m.set(r.fixtureKey, [r]);
    }
    return m;
  };
  const tsBy = group(ts);
  const pyBy = group(py);
  const fixtures = [...new Set([...tsBy.keys(), ...pyBy.keys()])].sort(cmp);

  const both: ShadowPair[] = [];
  const split: ShadowFixtureSplit[] = [];
  const tsOnly: ShadowRow[] = [];
  const pyOnly: ShadowRow[] = [];
  for (const fx of fixtures) {
    const tRows = [...(tsBy.get(fx) ?? [])];
    const pRows = [...(pyBy.get(fx) ?? [])];
    const tLeft: ShadowRow[] = [];
    for (const t of tRows) {
      const i = pRows.findIndex((p) => p.marketType != null && p.marketType === t.marketType);
      if (i >= 0) {
        const p = pRows.splice(i, 1)[0];
        both.push({
          fixtureKey: fx,
          fixture: t.fixture,
          league: t.league ?? p.league,
          marketType: t.marketType,
          ts: t,
          py: p,
        });
      } else {
        tLeft.push(t);
      }
    }
    if (tLeft.length > 0 && pRows.length > 0) {
      const first = tLeft[0];
      split.push({
        fixtureKey: fx,
        fixture: first.fixture,
        league: first.league ?? pRows[0].league,
        ts: tLeft,
        py: pRows,
      });
    } else {
      tsOnly.push(...tLeft);
      pyOnly.push(...pRows);
    }
  }

  const pyUnderLegs = py.filter((r) => isUnderLeg(r.marketType));
  const stake = (rows: ShadowRow[]): number =>
    round4(rows.reduce((s, r) => s + (r.stakePct ?? 0), 0));
  const engineMeta = isRecord(pySlate) && isRecord(pySlate.engineMeta) ? pySlate.engineMeta : null;

  return {
    kind: "oracle-engine-shadow-diff",
    generatedFrom: { date: ctx.date, nowUtc: ctx.nowUtc, inputsHash: ctx.inputsHash },
    python: ctx.python ?? null,
    counts: {
      tsRows: ts.length,
      pyRows: py.length,
      tsFixtures: tsBy.size,
      pyFixtures: pyBy.size,
      both: both.length,
      sameFixtureDifferentMarket: split.length,
      tsOnly: tsOnly.length,
      pyOnly: pyOnly.length,
      pyUnderLegs: pyUnderLegs.length,
      pySupportedRows: py.filter(isSupported).length,
      bothMoney: both.filter((b) => !isSupported(b.py)).length,
    },
    boardSizeDelta: py.length - ts.length,
    stakeTotals: { tsPct: stake(ts), pyPct: stake(py) },
    both,
    sameFixtureDifferentMarket: split,
    tsOnly,
    pyOnly,
    pyUnderLegs,
    analystStatus: engineMeta ? str(engineMeta.analystStatus) : null,
    pyVetoReasons: vetoReasons(pySlate, ctx.topVetoReasons ?? 10),
    engineMeta,
  };
}

export function shadowDiffPath(tmpRoot: string, date: string): string {
  return join(engineOutDir(tmpRoot), `shadow_diff_${date}.json`);
}

/** Best-effort write: the path on success, null on any failure (never throws). */
export function writeShadowDiff(
  tmpRoot: string,
  date: string,
  diff: ShadowDiff,
  writeFile?: (path: string, data: string) => void
): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return null;
  try {
    const p = shadowDiffPath(tmpRoot, date);
    const body = `${JSON.stringify(diff, null, 2)}\n`;
    if (writeFile) writeFile(p, body);
    else {
      mkdirSync(dirname(p), { recursive: true });
      writeFileSync(p, body, "utf8");
    }
    return p;
  } catch {
    return null;
  }
}
