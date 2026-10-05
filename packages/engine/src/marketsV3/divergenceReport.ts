/** [Episode-1 G2 / checklist E5 — 2026-09-27] The Mispricing Report, in the engine.
 *
 *  WHY THIS IS ITS OWN PRODUCT
 *  ---------------------------
 *  For every priced selection the engine already computes BOTH the grid-derived
 *  probability (`modelProb`) and the de-vigged market probability (the `qFair`
 *  the candidate loop anchors on). Their difference was used ONCE — as a gate
 *  input — and then discarded.
 *
 *  That difference is the most durable asset in the whole pipeline. A pick is a
 *  single bet that resolves in 90 minutes; "this book's 2nd-Half Double Chance
 *  is systematically priced 20-57pp away from a Poisson grid" is a structural
 *  claim about the BOOK that persists across fixtures and days. The retired
 *  Python audit fork (`divergence.py`, deleted in P10) produced it independently;
 *  this module produces it inside the engine so the delivered HTML can render it
 *  (the fork's copy was the diff target for anti-drift).
 *
 *  TALLY GUARD — READ THIS BEFORE EXTENDING
 *  ----------------------------------------
 *  Divergence is evidence about the BOOK, not about the fixture. It must NEVER
 *  enter `TallySide` / `TALLY_SLOTS` and must never be an input to the seat. If
 *  it were allowed into the tally, the engine would start selecting the fixtures
 *  whose PRICES are most wrong rather than the fixtures whose DATA most agrees —
 *  the opposite of tally supremacy, and exactly the drift the tally law
 *  prevents. It has its own ranking key (`exploitability`) and its own artifact
 *  key, and `divergenceReport.test.ts` asserts the separation mechanically.
 *
 *  WHAT IT READS
 *  -------------
 *  Whatever candidate rows the caller feeds it — currently each fixture's top
 *  candidates (`analyzeFixture` returns `candidates: top`), NOT literally every
 *  row the engine priced. Filtering to the board first would hide the very
 *  markets the engine declines to ship, which is where a book's structural
 *  blind spots live — hence top-candidates rather than board-only. The Python
 *  engine's port (`tools/oracle_engine/report.py:build_divergence_report`) feeds
 *  the whole priced pool instead, so the two reports' row counts are
 *  deliberately NOT comparable; do not diff them row-for-row.
 *
 *  MODES (ORACLE_DIVERGENCE — house tri-state law):
 *    "shadow"  (DEFAULT) compute + attach to the artifact; ranks nothing.
 *    "on"      today identical to shadow (reserved seat for a future consumer);
 *              tri-state on purpose so a consumer cannot appear by accident.
 *    "off"     not computed — `buildDivergenceReport` returns `undefined`, no
 *              artifact key appears, byte-identical release.
 *
 *  Pure, deterministic, never throws, never mutates its input rows. */

export type DivergenceMode = "on" | "shadow" | "off";

/** Env name, exported so tests and the report can name it without a literal. */
export const DIVERGENCE_ENV = "ORACLE_DIVERGENCE";

/** Blind-spot bar: a group whose mean |edge| clears this is a structural claim. */
export const BLIND_SPOT_PP = 10;
/** The strong bar — the engine's own "20-57pp 2H-DC" finding sits above it. */
export const STRONG_BLIND_SPOT_PP = 15;
/** Below this a "pattern" is one fixture's arithmetic, not a pattern. */
export const MIN_N_FOR_PATTERN = 3;
/** At least half a group's candidates must sit beyond the bar. */
export const MIN_BLIND_SHARE = 0.5;

const LOGGED = new Set<string>();

function logOnce(name: string, msg: string): void {
  if (LOGGED.has(name)) return;
  LOGGED.add(name);
  process.stderr.write(msg);
}

/** Parse a tri-state mode. Unrecognised => `def` (never silently "on"). */
export function parseDivergenceMode(raw: string | undefined, def: DivergenceMode): DivergenceMode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "on" || v === "shadow" || v === "off") return v;
  if (raw !== undefined && raw !== "") {
    logOnce(
      "divergence-bad-mode",
      `[divergence] ${DIVERGENCE_ENV}=${raw} unrecognised — kept ${def}\n`
    );
  }
  return def;
}

export function resolveDivergenceConfig(): { mode: DivergenceMode } {
  return { mode: parseDivergenceMode(process.env[DIVERGENCE_ENV], "shadow") };
}

// ── grouping keys ────────────────────────────────────────────────────────────

/** Women's/youth/reserve markers. A league carrying one is a DIFFERENT pricing
 *  regime — the engine already has a youth/reserve/women goals-pivot veto for
 *  exactly this reason — so a family key must never erase the marker. */
const WOMEN_YOUTH_MARKER = /\b(women'?s?|ladies|female|girls|youth|juniors?|academy|reserves?)\b/i;

/** Strip a league's sub-group so one competition is one family.
 *
 *  "Tercera Federacion, Group 7" -> "Tercera Federacion"
 *  "2. Liga, Division B, Group 2" -> "2. Liga"
 *
 *  A marker that the strip would have ERASED returns the ORIGINAL label instead
 *  ("Regionalliga, Women" stays "Regionalliga, Women"): distinctness beats
 *  tidiness, because grouping a women's/youth side into its parent league lets
 *  one pricing regime masquerade as another — and, in the audit's diversity-cap
 *  use, lets a group satisfy the cap twice.
 *
 *  DELIBERATE DIVERGENCE FROM the retired audit fork's classify.py: that module's
 *  `league_family` documents the same "markers are KEPT" intent but its
 *  comma-split executes AFTER the strip, so "Regionalliga, Women" collapses to
 *  "Regionalliga" anyway. The engine follows the intent, not the accident, which
 *  means the two divergence reports differ on comma-form women's/youth leagues.
 *  That is recorded here (not hidden) so the audit can be aligned to the engine
 *  rather than the engine quietly re-inheriting the bug. */
export function leagueFamily(league: string | null | undefined): string {
  const name = (league ?? "").trim();
  if (name === "") return "Unknown";
  // Note: no /g flag on these patterns, so the module-scope RegExps carry no
  // mutable lastIndex state across calls.
  let trimmed = name.replace(/\s*[,—-]\s*(group|grp|division|div)\b[^,]*$/i, "").trim();
  if (trimmed.includes(",")) trimmed = (trimmed.split(",")[0] ?? "").trim();
  if (trimmed === "") trimmed = name;
  if (WOMEN_YOUTH_MARKER.test(name) && !WOMEN_YOUTH_MARKER.test(trimmed)) return name;
  return trimmed;
}

/** Structural class for the report — "2nd-Half Double Chance is mispriced" is a
 *  finding; "market 90 is" is not. Driven by the market's own LABEL plus the
 *  engine's marketType token, in that order, because the label carries the half
 *  prefix the token sometimes omits (`sh_dc_1x` vs "2nd Half - Double Chance").

 *  Precedence is explicit and unit-pinned: half prefix, then family, then the
 *  catch-all. An unrecognised market returns "Other" — never guessed into a
 *  class that would flatter a group's numbers. */
export function marketClass(marketType: string | null | undefined, market?: string): string {
  const mt = (marketType ?? "").toLowerCase();
  const low = (market ?? "").toLowerCase();
  const isSh = low.includes("2nd half") || low.startsWith("2h") || mt.startsWith("sh_");
  const isFh = low.includes("1st half") || low.startsWith("1h") || mt.startsWith("fh_");
  const prefix = isSh ? "2H " : isFh ? "1H " : "";
  const has = (...needles: string[]): boolean =>
    needles.some((n) => mt.startsWith(n) || low.includes(n));

  if (
    has("dc1x_and", "dc12_and", "dcx2_and") ||
    low.includes("& over") ||
    low.includes("& over/under")
  ) {
    return `${prefix}Combo`;
  }
  if (mt.startsWith("bh_") || low.includes("both halves")) return `${prefix}Both Halves`;
  if (mt.startsWith("gb_") || low.includes("goal bounds")) return `${prefix}Goal Bounds`;
  if (has("corner")) return `${prefix}Corners`;
  if (has("shots_")) return `${prefix}Shots`;
  if (
    mt.startsWith("team_") ||
    (low.includes("team") && (low.includes("over") || low.includes("under")))
  ) {
    return `${prefix}Team Total`;
  }
  if (mt.startsWith("dc_") || low.includes("double chance")) return `${prefix}DC`;
  if (mt.startsWith("dnb_") || low.includes("draw no bet")) return `${prefix}DNB`;
  if (mt.startsWith("btts_") || low.includes("gg/ng") || low.includes("both teams"))
    return `${prefix}BTTS`;
  if (mt.startsWith("ah_") || low.includes("asian handicap")) return `${prefix}AH`;
  if (mt.startsWith("home_or_") || mt.startsWith("away_or_") || low.includes(" or over")) {
    return `${prefix}Side-or-Over`;
  }
  if (mt.startsWith("over") || mt.startsWith("under") || low.includes("over/under")) {
    return `${prefix}Total O/U`;
  }
  if (mt.startsWith("match_result")) return "1X2";
  return "Other";
}

// ── aggregation ──────────────────────────────────────────────────────────────

/** One priced selection. Structurally compatible with `OracleBetCandidate`, so
 *  the engine passes its own rows straight in — but declared here so this module
 *  owns no engine type and stays unit-testable on plain objects. */
export interface DivergenceCandidate {
  home: string;
  away: string;
  league: string;
  /** Human market label, e.g. "Double Chance 1X". */
  market: string;
  marketType: string;
  /** Grid-derived model probability. */
  modelProb: number;
  /** De-vigged market probability. Absent => the row is not examined (never
   *  guessed from bookProb, which is the RAW implied and carries the vig). */
  marketFair?: number;
  bookOdds?: number;
  gatePass?: boolean;
}

export interface DivergenceGroup {
  /** [marketClass, leagueFamily, market label]. */
  group: [string, string, string];
  marketClass: string;
  leagueFamily: string;
  /** Distinct fixtures in the group — the honest sample size. */
  fixtures: number;
  n: number;
  /** Signed mean (model − market) in pp: the DIRECTION of the bias. */
  meanEdgePp: number | null;
  /** Magnitude, pp — what the blind-spot bars are compared against. */
  meanAbsEdgePp: number | null;
  shareOver10pp: number;
  shareOver15pp: number;
  maxAbsEdgePp: number | null;
  /** n × mean|edge| — a repeated mispricing beats a one-off, so this ranks. */
  exploitability: number;
}

export interface DivergenceReport {
  mode: DivergenceMode;
  generatedAt: string;
  bars: { blindSpotPp: number; strongPp: number; minN: number; minBlindShare: number };
  candidatesExamined: number;
  /** Candidates carrying no de-vigged fair probability — excluded, and counted
   *  here rather than silently dropped (the honesty rule). */
  candidatesSkippedNoMarketFair: number;
  marketGroups: number;
  summary: {
    meanAbsEdgePp: number | null;
    shareOver10pp: number;
    shareOver15pp: number;
  };
  blindSpotCount: number;
  strongBlindSpotCount: number;
  /** Most exploitable first. */
  marketGroupsRanked: DivergenceGroup[];
  blindSpots: DivergenceGroup[];
  strongBlindSpots: DivergenceGroup[];
  /** Aggregates the reader can act on without reading the group table. */
  byMarketClass: Array<{
    key: string;
    n: number;
    meanEdgePp: number | null;
    meanAbsEdgePp: number | null;
    exploitability: number;
  }>;
  byLeagueFamily: Array<{
    key: string;
    n: number;
    meanEdgePp: number | null;
    meanAbsEdgePp: number | null;
    exploitability: number;
  }>;
  /** [EP2-10] League-family × market-class cross-tab: the structural pattern
   *  ("2H-DC systematically underpriced") in one table. Same n-weighted
   *  rollup math as byMarketClass/byLeagueFamily, combined key, top 40 by
   *  exploitability. Report-only. */
  byFamilyMatrix: Array<{
    leagueFamily: string;
    marketClass: string;
    n: number;
    meanAbsEdgePp: number | null;
    exploitability: number;
  }>;
  note: string;
}

const mean = (xs: number[]): number | null =>
  xs.length === 0 ? null : xs.reduce((a, b) => a + b, 0) / xs.length;

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** Every candidate the report may examine: both probabilities present and
 *  finite. Exported so the caller can count skips with the same rule. */
export function isExamined(c: DivergenceCandidate): boolean {
  return finite(c.modelProb) && finite(c.marketFair);
}

function summarise(key: [string, string, string], bucket: DivergenceCandidate[]): DivergenceGroup {
  const edges = bucket.map((c) => ((c.modelProb as number) - (c.marketFair as number)) * 100);
  const abss = edges.map((e) => Math.abs(e));
  const n = bucket.length;
  const mAbs = mean(abss);
  const fixtures = new Set(bucket.map((c) => `${c.home}|${c.away}`)).size;
  return {
    group: key,
    marketClass: key[0],
    leagueFamily: key[1],
    fixtures,
    n,
    meanEdgePp: mean(edges),
    meanAbsEdgePp: mAbs,
    shareOver10pp: n === 0 ? 0 : abss.filter((a) => a > BLIND_SPOT_PP).length / n,
    shareOver15pp: n === 0 ? 0 : abss.filter((a) => a > STRONG_BLIND_SPOT_PP).length / n,
    maxAbsEdgePp: abss.length === 0 ? null : Math.max(...abss),
    exploitability: n * (mAbs ?? 0),
  };
}

function rollup(
  rows: DivergenceGroup[],
  pick: (r: DivergenceGroup) => string
): Array<{
  key: string;
  n: number;
  meanEdgePp: number | null;
  meanAbsEdgePp: number | null;
  exploitability: number;
}> {
  const acc = new Map<string, { n: number; edge: number[]; abs: number[] }>();
  for (const r of rows) {
    const k = pick(r);
    const a = acc.get(k) ?? { n: 0, edge: [], abs: [] };
    a.n += r.n;
    if (finite(r.meanEdgePp)) a.edge.push(r.meanEdgePp * r.n);
    if (finite(r.meanAbsEdgePp)) a.abs.push(r.meanAbsEdgePp * r.n);
    acc.set(k, a);
  }
  return [...acc.entries()]
    .map(([key, a]) => {
      const totalEdge = a.edge.reduce((x, y) => x + y, 0);
      const totalAbs = a.abs.reduce((x, y) => x + y, 0);
      const meanEdgePp = a.n === 0 ? null : totalEdge / a.n;
      const meanAbsEdgePp = a.n === 0 ? null : totalAbs / a.n;
      return { key, n: a.n, meanEdgePp, meanAbsEdgePp, exploitability: a.n * (meanAbsEdgePp ?? 0) };
    })
    .sort((x, y) => y.exploitability - x.exploitability);
}

/** Build the report from the BROAD priced set. Returns `undefined` in mode
 *  "off" so the caller can omit the artifact key (byte-identical release).
 *
 *  A blind spot must be BOTH large and repeated: a single 57pp outlier on one
 *  fixture is not a pattern about the book, it is one fixture's arithmetic. */
export function buildDivergenceReport(
  candidates: readonly DivergenceCandidate[],
  opts: { generatedAt: string; mode?: DivergenceMode } = { generatedAt: "" }
): DivergenceReport | undefined {
  const mode = opts.mode ?? resolveDivergenceConfig().mode;
  if (mode === "off") return undefined;

  const examined: DivergenceCandidate[] = [];
  let skipped = 0;
  for (const c of candidates ?? []) {
    if (isExamined(c)) examined.push(c);
    else skipped += 1;
  }
  const groups = new Map<string, { key: [string, string, string]; rows: DivergenceCandidate[] }>();
  for (const c of examined) {
    const cls = marketClass(c.marketType, c.market);
    const fam = leagueFamily(c.league);
    const label = (c.market ?? "").trim() || (c.marketType ?? "unknown");
    const key: [string, string, string] = [cls, fam, label];
    const gk = `${cls}\u0000${fam}\u0000${label}`;
    const g = groups.get(gk) ?? { key, rows: [] };
    g.rows.push(c);
    groups.set(gk, g);
  }

  const all = [...groups.values()].map((g) => summarise(g.key, g.rows));
  const ranked = [...all].sort((a, b) => b.exploitability - a.exploitability);
  const blind = ranked.filter(
    (r) =>
      r.n >= MIN_N_FOR_PATTERN &&
      r.shareOver10pp >= MIN_BLIND_SHARE &&
      (r.meanAbsEdgePp ?? 0) > BLIND_SPOT_PP
  );
  const strong = blind.filter((r) => (r.meanAbsEdgePp ?? 0) > STRONG_BLIND_SPOT_PP);
  const absEdges = examined.map((c) =>
    Math.abs(((c.modelProb as number) - (c.marketFair as number)) * 100)
  );

  return {
    mode,
    generatedAt: opts.generatedAt,
    bars: {
      blindSpotPp: BLIND_SPOT_PP,
      strongPp: STRONG_BLIND_SPOT_PP,
      minN: MIN_N_FOR_PATTERN,
      minBlindShare: MIN_BLIND_SHARE,
    },
    candidatesExamined: examined.length,
    candidatesSkippedNoMarketFair: skipped,
    marketGroups: all.length,
    summary: {
      meanAbsEdgePp: mean(absEdges),
      shareOver10pp:
        absEdges.length === 0
          ? 0
          : absEdges.filter((a) => a > BLIND_SPOT_PP).length / absEdges.length,
      shareOver15pp:
        absEdges.length === 0
          ? 0
          : absEdges.filter((a) => a > STRONG_BLIND_SPOT_PP).length / absEdges.length,
    },
    blindSpotCount: blind.length,
    strongBlindSpotCount: strong.length,
    marketGroupsRanked: ranked.slice(0, 80),
    blindSpots: blind.slice(0, 60),
    strongBlindSpots: strong.slice(0, 30),
    byMarketClass: rollup(all, (r) => r.marketClass),
    byLeagueFamily: rollup(all, (r) => r.leagueFamily).slice(0, 40),
    // [EP2-10] Family × class cross-tab: same rollup, combined key, split
    // back into fields for the table. Sorted desc by exploitability already.
    byFamilyMatrix: rollup(all, (r) => `${r.leagueFamily}${"\u0000"}${r.marketClass}`)
      .slice(0, 40)
      .map((e) => {
        const [leagueFamily, marketClass] = e.key.split("\u0000");
        return {
          leagueFamily: leagueFamily ?? "",
          marketClass: marketClass ?? "",
          n: e.n,
          meanAbsEdgePp: e.meanAbsEdgePp,
          exploitability: e.exploitability,
        };
      }),
    note:
      "Divergence is evidence about the BOOK, never about the fixture. It does not enter the " +
      "tally and does not select the seat — it has its own ranking key (exploitability). " +
      `Groups with n < ${MIN_N_FOR_PATTERN} are reported but never tagged a pattern.`,
  };
}
