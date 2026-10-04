/** [Episode-1 G3 / checklist E9 — 2026-09-27] Null-map audit + tail guard.
 *
 *  TWO JOBS, ONE REASON
 *  --------------------
 *  1. NULL MAP — the prompt's Step 2.4: track which granular fields are ABSENT
 *     per fixture (`xg`, `availability`, `lineup`, HT splits, H2H, season
 *     scoring/O-U, venue splits). Absence is not corruption (that is
 *     matchPlausibility's job) and it is not a gap in the board (that is the
 *     data-backing veto's job). It is a MAP: "how much of this fixture's
 *     evidence base is actually present", answerable from the delivered
 *     artifact instead of by re-reading 300 payloads.
 *
 *  WHICH OBJECT THE MAP READS [X1 2026-10-02 — the audited-the-wrong-object fix]
 *  --------------------------------------------------------------------------
 *  The field NAMES in `NULL_MAP_FIELDS` are the SIDECAR's own stat-block names.
 *  The map must therefore be handed a sidecar-keyed stats blob. Two shapes are
 *  accepted, both already on the engine fixture, and both are unwrapped by
 *  `statBlocks()` below:
 *
 *    · `fx.rawScraped` — the verbatim scraper detail (`{eventId, odds, stats,
 *      statscoverage}`), the same input `dataConsumption.ts` reads via its own
 *      `statsOf()`; every audited key is present verbatim. THIS IS THE COMPLETE
 *      OBJECT and the one the census must be given.
 *    · `fx.stats` — the adapter's TYPED PROJECTION of it, which is lossy: three
 *      blocks are renamed and three more are never forwarded at all (see
 *      `TYPED_FIELD_ALIASES` and the note on it).
 *
 *  Before this fix the map was handed `fx.stats` only and read sidecar names
 *  from it, so every renamed block and every un-forwarded block was reported
 *  ABSENT for every fixture: the 2026-10-02 golden replay claimed
 *  `recentGoals` / `scoringConceding` / `recentMatchDetails` absent 206/206
 *  when the sidecar itself carries them on 216 / 203 / 216 of 224 events. A
 *  census that reports a field the feed delivers ~95% of the time as missing
 *  for EVERY fixture is measuring the plumbing, not the feed — the X1 defect.
 *
 *  Presence is now resolved across every stats container the caller supplies,
 *  under each field's sidecar name and its typed alias, so either object yields
 *  a census of the FEED instead of a census of the plumbing.
 *
 *  2. TAIL GUARD — the prompt's Step 6 variance surcharge. A deep goal line
 *     priced off a FALLBACK λ with NO real xG support is not a value bet, it is
 *     the Poisson tail's disagreement with the book: post-mortem F1 measured
 *     5 of 6 Over 4.0/4.5 picks lost (−3.07u) exactly this way. The engine
 *     already refuses deep totals (≥3.5) without real xG, but a 2.5 line priced
 *     at p<0.60 off a league-baseline λ can still ship. This guard marks such a
 *     row DISPLAY-ONLY / watchlist — it mirrors the `CIRCULAR_LAMBDA_BASES`
 *     honesty pattern (a row whose λ cannot support its own EV claim is shown,
 *     never bet), and it is why the guard is "on" by default only for display.
 *
 *  WHY `xgBlended=false` IS THE RIGHT CONDITION
 *  --------------------------------------------
 *  A fallback λ that HAS real xG is still evidence-backed (F1/F2 on an
 *  xG-carrying fixture). The failure mode is specifically a λ whose basis is
 *  `league-baseline` or `market-implied-1x2` AND whose xG is absent — i.e. no
 *  fixture-specific information at all. `market-implied-1x2` is additionally
 *  circular (pricing EV off the market it is priced against), which is why the
 *  guard treats it as unsupported regardless of the probability.
 *
 *  MODES (ORACLE_TAIL_XG_GUARD — house tri-state law):
 *    "shadow"  (DEFAULT) compute + stamp the flag on rows for the report; the
 *              row still ships at its normal stake. The owner reviews the
 *              ledger, then flips.
 *    "on"      a guarded row is display-only (watchlist): the caller demotes it,
 *              never books it.
 *    "off"     not computed — no artifact key, no row field, byte-identical.
 *
 *  Pure, deterministic, never throws. */

import { CIRCULAR_LAMBDA_BASES } from "./lambdaFallback.js";

export type NullMapMode = "on" | "shadow" | "off";

/** Env name, exported so tests and the report can name it without a literal. */
export const NULL_MAP_ENV = "ORACLE_TAIL_XG_GUARD";

/** Tail guard: a goal line at or above this is a TAIL line (2.5 is not). */
export const TAIL_MIN_LINE = 3;
/** The probability below which a tail's model claim is not self-supporting. */
export const TAIL_GUARD_MAX_PROB = 0.6;
/** Sample-depth floor, matching the A-grade "all scoring rows n≥3" rule in
 *  confidenceGrade.ts — below it a rate is not a rate. */
export const TAIL_GUARD_MIN_SCORING_N = 3;

const LOGGED = new Set<string>();

function logOnce(name: string, msg: string): void {
  if (LOGGED.has(name)) return;
  LOGGED.add(name);
  process.stderr.write(msg);
}

/** Parse a tri-state mode. Unrecognised => `def` (never silently "on"). */
export function parseNullMapMode(raw: string | undefined, def: NullMapMode): NullMapMode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "on" || v === "shadow" || v === "off") return v;
  if (raw !== undefined && raw !== "") {
    logOnce("null-map-bad-mode", `[nullMap] ${NULL_MAP_ENV}=${raw} unrecognised — kept ${def}\n`);
  }
  return def;
}

export function resolveNullMapConfig(): { mode: NullMapMode } {
  return { mode: parseNullMapMode(process.env[NULL_MAP_ENV], "shadow") };
}

// ── the null map ─────────────────────────────────────────────────────────────

/** The granular groups the map audits. Keys are the sidecar's own stat-block
 *  names, so the census reads like the scrape it describes — and they are
 *  resolved against a sidecar-keyed blob (see `statBlocks` /
 *  `TYPED_FIELD_ALIASES` below), NOT blindly against `fx.stats`. */
export const NULL_MAP_FIELDS: readonly string[] = [
  "xg",
  "goals",
  "overunder",
  "scoringConceding",
  "recentMatchDetails",
  "recentGoals",
  "h2h",
  "standings",
  "form",
  "availability",
  "lineup",
  "possessionValue",
  "recentCorners",
  "disciplinary",
];

const isObj = (v: unknown): v is Record<string, unknown> =>
  v != null && typeof v === "object" && !Array.isArray(v);

/** A field counts as PRESENT only when it is an object with at least one
 *  non-empty own value — an empty `{}` is the scraper's way of saying "nothing
 *  acquired", and counting it as present would flatter the coverage line. */
function present(v: unknown): boolean {
  if (v == null) return false;
  if (Array.isArray(v)) return v.length > 0;
  if (typeof v === "string") return v.trim() !== "";
  if (typeof v === "number") return Number.isFinite(v);
  if (isObj(v)) return Object.values(v).some(present);
  return false;
}

/** Sidecar stat-block name → the name the adapter gives it on `fx.stats`.
 *
 *  `toOracleEngineFixture` (runtime/src/oracleBetMarketSlate.ts) projects the
 *  sidecar's stats down to the engine's typed fixture and RENAMES three blocks
 *  on the way: `recentMatchDetails`→`recentMatches` (through `screenMatchDetails`),
 *  `recentCorners`→`corners`, `disciplinary`→`cards`. Reading the sidecar name
 *  off the projection misses all three (the X1 defect).
 *
 *  TWO audited blocks have NO typed counterpart at all: `recentGoals` and
 *  `scoringConceding` are consumed via `fx.rawScraped` and are simply not
 *  forwarded into `fx.stats`. No alias can invent them — a caller that supplies
 *  only the typed projection genuinely cannot show them, and this module says so
 *  (ABSENT) rather than pretending otherwise. Hand it `fx.rawScraped` and they
 *  resolve. `lineup` is the same case: scraped, never projected. */
const TYPED_FIELD_ALIASES: Readonly<Record<string, readonly string[]>> = {
  recentMatchDetails: ["recentMatches"],
  recentCorners: ["corners"],
  disciplinary: ["cards"],
};

/** Every stats container worth auditing for one fixture, most general first.
 *
 *  Accepts EITHER a sidecar-keyed blob (whose stat blocks may sit under its own
 *  `stats` key — `fx.rawScraped`'s shape, identical to `dataConsumption.ts`'s
 *  `statsOf()`) OR a flat block map (the merged `stats` object itself, or the
 *  engine's typed projection). Both are kept rather than one being preferred,
 *  mirroring that module's "sources each field from BOTH locations defensively":
 *  the outer object is where a sidecar block can live when `stats` is null, and
 *  the inner one is where every block lives when it is not. */
function statBlocks(stats: unknown): readonly Record<string, unknown>[] {
  const outer = isObj(stats) ? stats : undefined;
  if (outer == null) return [];
  const inner = outer["stats"];
  return isObj(inner) ? [outer, inner] : [outer];
}

/** Is one audited field present-and-non-empty under its sidecar name OR under
 *  the adapter's typed name for it? */
function fieldPresent(field: string, blocks: readonly Record<string, unknown>[]): boolean {
  if (blocks.some((b) => present(b[field]))) return true;
  const aliases = TYPED_FIELD_ALIASES[field];
  if (aliases == null) return false;
  return aliases.some((alias) => blocks.some((b) => present(b[alias])));
}

/** The blocks that count as a granular goals source. Named once so the census
 *  and this predicate can never drift apart. */
const GOALS_SOURCE_FIELDS: readonly string[] = ["goals", "recentGoals", "recentMatchDetails", "xg"];

/** True when the fixture carries ANY granular goals source — the prompt's Step
 *  2.2 coverage-gate question ("analyze only fixtures with ≥1 granular goals
 *  source"), answered from one place so the null map and any future floor read
 *  the same definition. Season scoring, recent goals, screened MD boxes and
 *  real xG all count; a league baseline or a market-implied λ does not.
 *  Reads the same union as the census (sidecar blob or typed projection). */
export function hasGranularGoalsSource(stats: unknown): boolean {
  const blocks = statBlocks(stats);
  return GOALS_SOURCE_FIELDS.some((f) => fieldPresent(f, blocks));
}

export interface NullMapFixture {
  key: string;
  fixture: string;
  league: string;
  /** The stats blob to audit. Duck-typed: this module must not import the
   *  engine's fixture type, which imports it.
   *
   *  [X1] Either shape is accepted and both are read: the sidecar-keyed detail
   *  (`fx.rawScraped` — `fx.rawScraped.stats` is unwrapped automatically) or the
   *  engine's typed projection (`fx.stats` — the renamed blocks resolve through
   *  `TYPED_FIELD_ALIASES`; `recentGoals` / `scoringConceding` / `lineup` do not
   *  exist in it at all and are honestly reported ABSENT). Pass
   *  `fx.rawScraped` for a census of the FEED rather than of the plumbing. */
  stats: unknown;
  /** True when the fixture carries ANY granular goals source — the coverage
   *  gate's own question, answered here so the census can state it once. */
  hasGoalsSource?: boolean;
  /** HT splits inferred rather than scraped (from the E1 screen summary). */
  htInferred?: number;
}

export interface NullMapFixtureRow {
  key: string;
  fixture: string;
  league: string;
  missing: string[];
  presentCount: number;
  fieldCount: number;
  /** Share of audited fields present, in [0,1]. */
  coverageShare: number;
  /** No granular goals source at all — the fixture was priced off a prior. */
  noGoalsSource: boolean;
  htInferred: number;
}

export interface NullMapReport {
  mode: NullMapMode;
  fixturesAudited: number;
  fieldCount: number;
  /** Per-field absent count across the slate — the "which fields does this
   *  feed never have?" answer, which is a property of the FEED, not a fixture. */
  missingByField: Record<string, number>;
  /** Mean coverage share across audited fixtures, in [0,1]. */
  meanCoverageShare: number;
  /** Fixtures with no granular goals source — priced off a prior, never
   *  synthesized, and honestly listed. */
  noGoalsSourceCount: number;
  noGoalsSource: string[];
  /** Lowest coverage first (the fixtures whose evidence base is thinnest). */
  fixtures: NullMapFixtureRow[];
  note: string;
}

/** Build ONE fixture's row. Split out from the census so the engine can stamp it
 *  on the per-fixture analysis (the mdScreen pattern) and the slate can
 *  aggregate the stamped rows — one derivation, two consumers. */
export function buildNullMapRow(fx: NullMapFixture): NullMapFixtureRow {
  const blocks = statBlocks(fx.stats);
  const missing: string[] = [];
  for (const field of NULL_MAP_FIELDS) {
    if (!fieldPresent(field, blocks)) missing.push(field);
  }
  const presentCount = NULL_MAP_FIELDS.length - missing.length;
  return {
    key: fx.key,
    fixture: fx.fixture,
    league: fx.league,
    missing,
    presentCount,
    fieldCount: NULL_MAP_FIELDS.length,
    coverageShare: presentCount / NULL_MAP_FIELDS.length,
    noGoalsSource: fx.hasGoalsSource === false,
    htInferred: fx.htInferred ?? 0,
  };
}

/** Aggregate already-derived rows into the slate census. Returns `undefined` in
 *  mode "off" so the caller can omit the artifact key (byte-identical release). */
export function summariseNullMapRows(
  rows: readonly NullMapFixtureRow[],
  cfg: { mode: NullMapMode } = resolveNullMapConfig()
): NullMapReport | undefined {
  if (cfg.mode === "off") return undefined;
  const missingByField: Record<string, number> = {};
  for (const f of NULL_MAP_FIELDS) missingByField[f] = 0;
  const noGoalsSource: string[] = [];
  for (const r of rows) {
    for (const field of r.missing) {
      if (field in missingByField) missingByField[field] = (missingByField[field] ?? 0) + 1;
    }
    if (r.noGoalsSource) noGoalsSource.push(r.key);
  }
  const sorted = [...rows].sort(
    (a, b) => a.coverageShare - b.coverageShare || a.fixture.localeCompare(b.fixture)
  );
  const meanCoverageShare =
    sorted.length === 0 ? 0 : sorted.reduce((s, r) => s + r.coverageShare, 0) / sorted.length;
  return {
    mode: cfg.mode,
    fixturesAudited: sorted.length,
    fieldCount: NULL_MAP_FIELDS.length,
    missingByField,
    meanCoverageShare,
    noGoalsSourceCount: noGoalsSource.length,
    noGoalsSource,
    // Only the thin half is listed — a fully-covered fixture has nothing to say.
    fixtures: sorted.filter((r) => r.missing.length > 0 || r.noGoalsSource),
    note:
      "The null map records which granular fields are ABSENT. Absence is neither corruption " +
      "(matchPlausibility) nor a board gap (the data-backing veto) — it is the coverage " +
      "statement, and `missingByField` describes the FEED rather than any one fixture.",
  };
}

/** Build the slate null map from raw fixture inputs. */
export function buildNullMapReport(
  fixtures: readonly NullMapFixture[],
  cfg: { mode: NullMapMode } = resolveNullMapConfig()
): NullMapReport | undefined {
  return summariseNullMapRows(
    fixtures.map((f) => buildNullMapRow(f)),
    cfg
  );
}

// ── tail guard ───────────────────────────────────────────────────────────────

/** The candidate fields the guard reads — all of them already ride on
 *  `OracleBetCandidate`, so the engine passes its own row without mapping. */
export interface TailGuardInput {
  marketType: string;
  modelProb: number;
  /** λ provenance: "h2h" | "hit-rate" | "league-baseline" | "market-implied-1x2". */
  lambdaBasis?: string | null;
  /** True only when a REAL scraped xG block priced this λ. */
  hasRealXg?: boolean;
  /** Per-side season scoring sample depth. */
  scoringN?: { home: number | null; away: number | null } | null;
  /** Screened FT boxes available (recentMatchDetails survivors). */
  recentBoxes?: number | null;
}

export interface TailGuardVerdict {
  /** The line the guard read off the market type (null when not a goal line). */
  line: number | null;
  isTail: boolean;
  /** Reasons the row's own EV claim is not self-supporting (empty = clean). */
  reasons: string[];
  /** True when the row must be shown but never bet (mode "on" only acts on it). */
  displayOnly: boolean;
  /** One-line receipt for the report/logs; null when no reason fired. */
  detail: string | null;
}

/** Extract the goal line from an engine goal-market token.
 *
 *  The engine's encoding is `line × 10` for whole/half lines and `line × 100`
 *  for quarter lines — `over05`→0.5, `over25`→2.5, `over35`→3.5,
 *  `over45`→4.5, `over325`→3.25, `over375`→3.75. Decoding by digit-count is
 *  therefore exact, where a "first digits + last two digits" split would read
 *  `over05` as 5. Returns null for anything that is not a goal-line token —
 *  the guard must never guess a line for a market it does not understand. */
export function goalLineOf(marketType: string | null | undefined): number | null {
  const m = /^(?:over|under)(\d{2,3})$/.exec((marketType ?? "").toLowerCase());
  if (!m) return null;
  const digits = m[1] as string;
  const n = Number(digits);
  if (!Number.isFinite(n)) return null;
  const line = digits.length <= 2 ? n / 10 : n / 100;
  return Number.isFinite(line) && line > 0 ? line : null;
}

/** Decide whether this candidate's tail EV claim is self-supporting.
 *
 *  Fires (any one is enough) when the row is a TAIL goal line (≥3.0) AND:
 *   · the λ basis is CIRCULAR (market-implied) — pricing EV off the market it
 *     is priced against is never a real edge, at any probability; or
 *   · the model probability is below the self-supporting bar AND xG is absent
 *     AND the season scoring sample is thinner than the A-grade floor.
 *
 *  Everything absent ⇒ no verdict: an unknown basis is not a defect, and
 *  manufacturing a reason would be the fabrication the honesty laws forbid. */
export function tailGuardVerdict(
  input: TailGuardInput,
  cfg: { mode: NullMapMode } = resolveNullMapConfig()
): TailGuardVerdict {
  const line = goalLineOf(input.marketType);
  const isTail = line != null && line >= TAIL_MIN_LINE;
  const verdict: TailGuardVerdict = { line, isTail, reasons: [], displayOnly: false, detail: null };
  if (cfg.mode === "off" || !isTail) return verdict;

  const basis = (input.lambdaBasis ?? "").trim();
  // A string-typed view of the engine's own basis set: this module must not
  // re-declare the basis list (a copy would drift), and the cast is honest
  // because `basis` comes from the engine's own `LambdaBasis` field.
  const circular = basis !== "" && (CIRCULAR_LAMBDA_BASES as ReadonlySet<string>).has(basis);

  const nh = input.scoringN?.home ?? null;
  const na = input.scoringN?.away ?? null;
  const minN = nh == null && na == null ? null : Math.min(nh ?? 99, na ?? 99);
  const thinSample = minN != null && minN < TAIL_GUARD_MIN_SCORING_N;
  const lowProb = Number.isFinite(input.modelProb) && input.modelProb < TAIL_GUARD_MAX_PROB;
  const noXg = input.hasRealXg !== true;

  if (circular) {
    verdict.reasons.push(`circular λ (${basis}) — EV priced against its own source odds`);
  }
  if (lowProb && noXg && thinSample) {
    verdict.reasons.push(
      `P=${(input.modelProb * 100).toFixed(1)}% < ${(TAIL_GUARD_MAX_PROB * 100).toFixed(0)}% ` +
        `· no real xG · scoring n=${minN} < ${TAIL_GUARD_MIN_SCORING_N}`
    );
  }
  if (verdict.reasons.length === 0) return verdict;

  // In shadow the flag is RECORDED but not acted on, so the owner can size the
  // blast radius before the mode is flipped. In "on" it becomes display-only.
  verdict.displayOnly = cfg.mode === "on";
  verdict.detail =
    `tail guard (line ${line}): ${verdict.reasons.join("; ")} — ` +
    (verdict.displayOnly ? "display-only" : "recorded (shadow)");
  return verdict;
}
