/** [E1 — 2026-09-27 ingestion plausibility gate] THE screen between the scrape
 *  and every MD-derived rate in the engine.
 *
 *  WHY THIS EXISTS (owner directive + independent audit, 2026-09-27)
 *  ------------------------------------------------------------------
 *  Real SportyBet feeds carry IMPOSSIBLE scoreboxes in `recentMatchDetails`:
 *  total goals of 19, 25, 41, clustered on identical dates (23/08, 30/08, 09/09)
 *  and concentrated in a handful of tiers (Serie D, Tercera Federacion, some
 *  women's leagues). Before this module those boxes flowed VERBATIM into the
 *  engine: runtime/src/oracleBetMarketSlate.ts mapped them with
 *  `gf: num(m.gf) ?? 0` and no bound, after which every consumer was poisoned —
 *    · math/index.ts `applyTemporalDecay` (recency-weighted lambda, clamp 0.1..4.5)
 *    · oracleBetMarketEngine.ts DRI recency tilt (ratio clamped 0.65..1.5)
 *    · oracleBetMarketEngine.ts `csRate` (clean-sheet rate last-5)
 *    · oracleBetMarketEngine.ts HT/SH split (fhMh/fhMa from recentMatches)
 *    · dataConsumption.ts goalConfluence Ind 2 (FT recent scored_avg)
 *  A single 22-1 box drives one side's lambda to the LAMBDA_MAX = 4.5 ceiling
 *  (goalsV3/lambda.ts), i.e. a fixture whose true mu is ~2.6 is priced off
 *  mu = 9.0. The audit measured ~31 fixtures materially mispriced this way —
 *  including the board's own "best bets" — and, symmetrically, genuine edges
 *  SUPPRESSED because a corrupted input dragged a real blend off-line.
 *
 *  WHY THE HARD BOUND IS 12
 *  ------------------------
 *  `LAMBDA_MAX` is 4.5 PER SIDE, so any single completed match contributing
 *  >= 6 goals to one side already exceeds the engine's own ceiling on its own.
 *  No legitimate box can survive that clamp; excluding it therefore costs
 *  nothing and removes the distortion entirely. Total >= 12 is the audit's own
 *  "impossible artifact" bound and is the frozen default.
 *
 *  MODES (ORACLE_MD_SCREEN — same tri-state law as ORACLE_V3_HARNESS /
 *  ORACLE_V3_TALLY; an unrecognised value falls back to the SAFE default):
 *    "on"      ENFORCE the hard rules (R1 total >= hardMax, R2 HT/FT order,
 *              R3 shape). Owner decision 2026-09-27: this is the DEFAULT.
 *    "shadow"  compute + record the ledger, exclude NOTHING (review mode).
 *    "off"     no screen at all — byte-identical to the pre-E1 adapter.
 *
 *  THE SOFT BAND IS SEPARATE (ORACLE_MD_SOFT, default "shadow"): R6
 *  (total >= softMax, default 8) is REPORTED but not enforced until the owner
 *  reviews the ledger and flips it. Two flags, one purpose each — a single
 *  flag doing both would make "review the soft band" impossible to express.
 *
 *  R4 (HT backfill) is ADDITIVE and always on: an absent htGf/htGa becomes
 *  `round(gf * share)` tagged `htInferred`, which restores the H1-share /
 *  HT-O0.5 evidence slots that were previously dead for every null-HT fixture.
 *  It never excludes and never overwrites a scraped value.
 *
 *  R5 lives in `detectFeedCorruptionClusters` (slate-level, pure) so E1b's
 *  Feed-Corruption Census can report which leagues/dates are corrupt.
 *
 *  Pure, deterministic, never throws. No I/O beyond one-time env-override logs.
 *  Mirrored by @oracle/runtime's validationHarness V-1 re-derivation and by
 *  tools/goals_engine — all three MUST agree or V-1 false-fails the board. */

import { V3_FIRST_HALF_SHARE_DEFAULT } from "./engines/half.js";

export type MdScreenMode = "on" | "shadow" | "off";

/** Rule ids. `HARD`/IMPOSSIBILITY rules exclude (in "on"); `MD-NULL` and
 *  `MD-TOTAL-SOFT` are report-only until the relevant flag is promoted. */
export type MdScreenRule =
  | "MD-TOTAL-HARD"
  | "MD-HT-ORDER"
  | "MD-SHAPE"
  | "MD-TOTAL-SOFT"
  | "MD-NULL";

/** The rules that ARE feed-corruption evidence. Only these may be reported as a
 *  corrupted feed — the soft band is a judgement call and a partial box is a
 *  gap, not a corruption. */
export const MD_CORRUPTION_RULES: readonly MdScreenRule[] = [
  "MD-SHAPE",
  "MD-HT-ORDER",
  "MD-TOTAL-HARD",
];

export interface MdScreenConfig {
  mode: MdScreenMode;
  /** R1 threshold, inclusive: total >= this is impossible. Frozen default 12. */
  hardMaxTotal: number;
  /** R6 threshold, inclusive: total >= this is suspicious. Frozen default 8. */
  softMaxTotal: number;
  /** Whether R6 actually excludes (false = report-only). */
  softEnforce: boolean;
}

/** Env names, exported so tests and the report can name them without literals. */
export const MD_SCREEN_ENV = "ORACLE_MD_SCREEN";
export const MD_SOFT_ENV = "ORACLE_MD_SOFT";
export const MD_HARD_MAX_ENV = "ORACLE_MD_MAX_HARD";
export const MD_SOFT_MAX_ENV = "ORACLE_MD_MAX_SOFT";

/** Names already logged, so an owner override is announced ONCE (the
 *  protocolConstants.ts rule) without freezing the value at module load —
 *  this gate must stay unit-testable with per-test env, and it runs once per
 *  fixture so the re-read cost is irrelevant. */
const LOGGED = new Set<string>();

function logOnce(name: string, msg: string): void {
  if (LOGGED.has(name)) return;
  LOGGED.add(name);
  process.stderr.write(msg);
}

/** Parse a tri-state mode. Unrecognised => `def` (never silently "on"). */
export function parseMdScreenMode(raw: string | undefined, def: MdScreenMode): MdScreenMode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "on" || v === "shadow" || v === "off") return v;
  if (raw !== undefined && raw !== "") {
    logOnce(
      "md-screen-bad-mode",
      `[mdScreen] ${MD_SCREEN_ENV}=${raw} unrecognised — kept ${def}\n`
    );
  }
  return def;
}

function numEnv(name: string, def: number, lo: number, hi: number): number {
  const raw = process.env[name];
  if (raw === undefined || raw === "") return def;
  const v = Number(raw);
  if (!Number.isFinite(v) || v < lo || v > hi) {
    logOnce(
      `md-screen-${name}`,
      `[mdScreen] ${name}=${raw} out of range [${lo},${hi}] — frozen default ${def} kept\n`
    );
    return def;
  }
  logOnce(`md-screen-${name}`, `[mdScreen] ${name}=${v} (owner override, default ${def})\n`);
  return v;
}

/** Resolve the config from env. Screens "on" by default (owner 2026-09-27);
 *  the soft band reports only until ORACLE_MD_SOFT=on. */
export function resolveMdScreenConfig(): MdScreenConfig {
  return {
    mode: parseMdScreenMode(process.env[MD_SCREEN_ENV], "on"),
    hardMaxTotal: numEnv(MD_HARD_MAX_ENV, MD_HARD_MAX_DEFAULT, 3, 60),
    softMaxTotal: numEnv(MD_SOFT_MAX_ENV, MD_SOFT_MAX_DEFAULT, 2, 30),
    softEnforce: parseMdScreenMode(process.env[MD_SOFT_ENV], "shadow") === "on",
  };
}

// ── Box shapes ───────────────────────────────────────────────────────────────

/** Raw scraped box, tolerating string|number|null (the scraper emits both). */
export interface MdBoxInput {
  venue?: unknown;
  gf?: unknown;
  ga?: unknown;
  htGf?: unknown;
  htGa?: unknown;
  date?: unknown;
}

/** A box that survived the screen — the ONLY shape the engine may consume. */
export interface CleanMdBox {
  venue: "home" | "away";
  gf: number;
  ga: number;
  /** null = genuinely unknown and NOT inferred. */
  htGf: number | null;
  htGa: number | null;
  date?: string;
  /** True when AT LEAST ONE of htGf/htGa was DERIVED (R4) rather than scraped.
   *  Convenience flag for the summary/report — see the per-field flags below
   *  for the ones consumers must actually branch on. */
  htInferred?: boolean;
  /** True when htGf specifically was SYNTHESIZED (the scraped cell was absent).
   *  Per-field, because the two halves carry DIFFERENT evidence:
   *   · a side's own second-half goals = gf − htGf needs only that side's htGf;
   *   · 1H share = htGf/gf likewise needs only htGf.
   *  So a consumer deriving half-time EVIDENCE from `htGf` must require
   *  `htGfInferred !== true`, while a consumer that merely needs the half PAIR
   *  for grid pricing uses the numbers as-is. Without this distinction R4's
   *  `round(gf × share)` would manufacture a "Fast starters"/SH-goals indicator
   *  — fabrication, not observation. */
  htGfInferred?: boolean;
  /** True when htGa specifically was synthesized (see `htGfInferred`). */
  htGaInferred?: boolean;
}

/** One row of the excluded-box ledger (E1b Feed-Corruption Census input). */
export interface MdExcludedBox {
  side: "home" | "away";
  /** Position within that side's scraped list (stable ordering). */
  index: number;
  gf: number | null;
  ga: number | null;
  htGf: number | null;
  htGa: number | null;
  date: string | null;
  rule: MdScreenRule;
  detail: string;
  /** False when the rule fired in report-only mode (box was still kept). */
  excluded: boolean;
}

export interface MdSideScreen {
  kept: CleanMdBox[];
  /** Rules that fired for this side, deduped, in R1..R6 order. */
  rules: MdScreenRule[];
  ledger: MdExcludedBox[];
  /** Scraped count before the screen. */
  scraped: number;
}

/** Numeric-string tolerant (the scraper emits both). Anything else => null. */
function num(v: unknown): number | null {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (typeof v === "string") {
    const t = v.trim();
    if (t === "" || t === "—" || t === "-") return null;
    const n = Number(t);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

const RULE_ORDER: MdScreenRule[] = [
  "MD-SHAPE",
  "MD-HT-ORDER",
  "MD-TOTAL-HARD",
  "MD-TOTAL-SOFT",
  "MD-NULL",
];

/** Absent means the scraper emitted nothing for the cell — NOT a bad value.
 *  Absent falls back to the pre-E1 adapter semantics (`?? 0`) and is recorded
 *  as MD-NULL (report-only); treating it as corruption would destroy the
 *  SH-goals evidence on every partially-scraped box (the V-1 parity incident). */
const isAbsent = (v: unknown): boolean => v == null || (typeof v === "string" && v.trim() === "");

/** Present but not a usable non-negative integer (negative, fractional,
 *  garbage string). Absent is deliberately NOT a violation here. */
const isInvalidInt = (v: unknown): boolean => {
  if (isAbsent(v)) return false;
  const n = num(v);
  return n == null || n < 0 || !Number.isInteger(n);
};

/** Screen ONE side's boxes. Pure: `mode: "off"` and `mode: "shadow"` both
 *  return every box with its scraped numbers untouched, so neither can change
 *  engine output — only "on" excludes, and only the soft rule when
 *  `cfg.softEnforce`. */
export function screenMatchDetailsSide(
  boxes: readonly MdBoxInput[] | null | undefined,
  side: "home" | "away",
  cfg: MdScreenConfig
): MdSideScreen {
  const list = Array.isArray(boxes) ? boxes : [];
  const out: MdSideScreen = { kept: [], rules: [], ledger: [], scraped: list.length };
  if (cfg.mode === "off") {
    // Byte-identical to the pre-E1 adapter: verbatim pass-through.
    out.kept = list.map((m) => ({
      venue: m.venue === "away" ? "away" : "home",
      gf: num(m.gf) ?? 0,
      ga: num(m.ga) ?? 0,
      htGf: m.htGf != null ? num(m.htGf) : null,
      htGa: m.htGa != null ? num(m.htGa) : null,
      ...(m.date ? { date: String(m.date) } : {}),
    }));
    return out;
  }

  list.forEach((m, i) => {
    const gf = num(m.gf);
    const ga = num(m.ga);
    const htGf = m.htGf != null ? num(m.htGf) : null;
    const htGa = m.htGa != null ? num(m.htGa) : null;
    const date = m.date ? String(m.date) : null;

    // Precedence is fixed (first fired wins) — mirrors FAILURE_TAGS' canonical
    // order so the ledger is stable across runs.
    let rule: MdScreenRule | null = null;
    let detail = "";

    const shapeBad =
      isInvalidInt(m.gf) || isInvalidInt(m.ga) || isInvalidInt(m.htGf) || isInvalidInt(m.htGa);
    if (shapeBad) {
      rule = "MD-SHAPE";
      detail = `gf=${String(m.gf)} ga=${String(m.ga)} (present but not a non-negative integer pair)`;
    } else if (
      (htGf != null && htGf > (gf ?? 0)) ||
      (htGa != null && htGa > (ga ?? 0)) ||
      (htGf != null && htGa != null && (gf ?? 0) + (ga ?? 0) < htGf + htGa)
    ) {
      rule = "MD-HT-ORDER";
      detail = `FT ${gf}-${ga} vs HT ${htGf}-${htGa} (half cannot exceed full time)`;
    } else {
      // Pre-E1 adapter semantics for an absent cell: `num(v) ?? 0`. Kept so an
      // incomplete box is neither invented nor silently dropped — it is
      // recorded as MD-NULL below and excluded only from the corruption census.
      const gfh = gf ?? 0;
      const gah = ga ?? 0;
      const total = gfh + gah;
      if (total >= cfg.hardMaxTotal) {
        rule = "MD-TOTAL-HARD";
        detail = `total ${total} (>= hard max ${cfg.hardMaxTotal})`;
      } else if (total >= cfg.softMaxTotal) {
        rule = "MD-TOTAL-SOFT";
        detail = `total ${total} (>= soft max ${cfg.softMaxTotal})`;
      } else if (isAbsent(m.gf) || isAbsent(m.ga)) {
        rule = "MD-NULL";
        detail = `gf=${String(m.gf)} ga=${String(m.ga)} (cell absent — opposing goals default to 0)`;
      }
    }

    const isSoft = rule === "MD-TOTAL-SOFT";
    // MD-NULL is purely informational; the soft band excludes only once
    // ORACLE_MD_SOFT has been promoted to "on".
    const reportOnly = rule === "MD-NULL";
    const excludes = rule != null && !reportOnly && (!isSoft || cfg.softEnforce);
    const enforced = cfg.mode === "on" && excludes;

    if (rule != null) {
      if (!out.rules.includes(rule)) out.rules.push(rule);
      out.ledger.push({
        side,
        index: i,
        gf,
        ga,
        htGf,
        htGa,
        date,
        rule,
        detail: `${date ?? "no-date"} ${detail}`,
        excluded: enforced,
      });
    }

    if (enforced) return; // dropped — never enters `kept`
    out.kept.push({
      venue: m.venue === "away" ? "away" : "home",
      gf: gf ?? 0,
      ga: ga ?? 0,
      htGf,
      htGa,
      ...(date ? { date } : {}),
    });
  });

  out.rules.sort((a, b) => RULE_ORDER.indexOf(a) - RULE_ORDER.indexOf(b));
  return out;
}

/** Fixture-level screen verdict — the shape the adapter stamps and the report
 *  renders (E1b Feed-Corruption Census + the `dataArtifacts` chip). */
export interface MdScreenSummary {
  mode: MdScreenMode;
  hardMaxTotal: number;
  softMaxTotal: number;
  softEnforced: boolean;
  homeScraped: number;
  homeKept: number;
  awayScraped: number;
  awayKept: number;
  /** Boxes actually dropped (0 in shadow/off). */
  excluded: number;
  /** Boxes flagged but kept (the report-only band). */
  flaggedOnly: number;
  /** Rules that fired, deduped. */
  rules: MdScreenRule[];
  /** Rules recorded but NOT enforced — what the owner must review. */
  reportedOnly: MdScreenRule[];
  ledger: MdExcludedBox[];
  /** True when every scraped box on at least one side was dropped (R7 fires). */
  allLost: boolean;
  /** R4 — how many HT splits were inferred rather than scraped. */
  htInferred: number;
}

export interface MdScreenResult {
  home: CleanMdBox[];
  away: CleanMdBox[];
  summary: MdScreenSummary;
}

export interface MdScreenInput {
  home?: readonly MdBoxInput[] | null;
  away?: readonly MdBoxInput[] | null;
}

/** R4 — infer absent HT splits from that SIDE's own scraped boxes, falling back
 *  to the engine's own V3_FIRST_HALF_SHARE_DEFAULT. Applied per side (the
 *  fixture's home boxes and away boxes each get their own observed share),
 *  matching how the engine already handles per-side half rates
 *  (fhShareH/fhShareA) rather than forcing both teams onto one pooled number.
 *  NEVER overwrites a scraped value and NEVER excludes. Restores the H1-share /
 *  HT-O0.5 evidence slots that were dead for every null-HT fixture — 832 of
 *  1,507 boxes (55%) on the live 2026-09-27 slate. */
export function backfillHalfSplits(
  boxes: readonly CleanMdBox[],
  shareOverride?: number
): { boxes: CleanMdBox[]; inferred: number; share: number } {
  let ht = 0;
  let ft = 0;
  for (const b of boxes) {
    if (b.htGf == null || b.htGa == null) continue;
    ht += b.htGf + b.htGa;
    ft += b.gf + b.ga;
  }
  const observed = ft > 0 ? ht / ft : null;
  const share =
    shareOverride != null && Number.isFinite(shareOverride)
      ? shareOverride
      : (observed ?? V3_FIRST_HALF_SHARE_DEFAULT);
  // Prompt Step 3.2 clamp, tightened to the engine's half-share domain.
  const clamped = Math.max(0.35, Math.min(0.62, share));
  let inferred = 0;
  const out = boxes.map((b) => {
    const needHtGf = b.htGf == null;
    const needHtGa = b.htGa == null;
    if (!needHtGf && !needHtGa) return b; // fully scraped — untouched
    inferred += 1;
    // A round() can overshoot on a 0-goal side; clamp to the FT box so R2 stays
    // satisfied by construction (an inferred value can never be impossible).
    return {
      ...b,
      htGf: needHtGf ? Math.min(Math.round(b.gf * clamped), b.gf) : b.htGf,
      htGa: needHtGa ? Math.min(Math.round(b.ga * clamped), b.ga) : b.htGa,
      htInferred: true,
      // Per-field provenance: only the SYNTHESIZED cell is flagged, so a real
      // htGf alongside an absent htGa still counts as observed evidence.
      ...(needHtGf ? { htGfInferred: true } : {}),
      ...(needHtGa ? { htGaInferred: true } : {}),
    };
  });
  return { boxes: out, inferred, share: clamped };
}

/** The single entry point: screen both sides, then R4-backfill the survivors.
 *  Returns the boxes the engine may consume plus the summary the report needs. */
export function screenMatchDetails(
  details: MdScreenInput | null | undefined,
  cfg: MdScreenConfig = resolveMdScreenConfig()
): MdScreenResult {
  const h = screenMatchDetailsSide(details?.home, "home", cfg);
  const a = screenMatchDetailsSide(details?.away, "away", cfg);
  const bfh = backfillHalfSplits(h.kept);
  const bfa = backfillHalfSplits(a.kept);
  const ledger = [...h.ledger, ...a.ledger];
  const rules = [...new Set([...h.rules, ...a.rules])].sort(
    (x, y) => RULE_ORDER.indexOf(x) - RULE_ORDER.indexOf(y)
  );
  const excluded = ledger.filter((r) => r.excluded).length;
  return {
    home: bfh.boxes,
    away: bfa.boxes,
    summary: {
      mode: cfg.mode,
      hardMaxTotal: cfg.hardMaxTotal,
      softMaxTotal: cfg.softMaxTotal,
      softEnforced: cfg.softEnforce,
      homeScraped: h.scraped,
      homeKept: bfh.boxes.length,
      awayScraped: a.scraped,
      awayKept: bfa.boxes.length,
      excluded,
      flaggedOnly: ledger.length - excluded,
      rules,
      reportedOnly: [...new Set(ledger.filter((r) => !r.excluded).map((r) => r.rule))].sort(
        (x, y) => RULE_ORDER.indexOf(x) - RULE_ORDER.indexOf(y)
      ),
      ledger,
      allLost:
        (h.scraped > 0 && bfh.boxes.length === 0) || (a.scraped > 0 && bfa.boxes.length === 0),
      htInferred: bfh.inferred + bfa.inferred,
    },
  };
}

// ── R5 — slate-level feed-corruption census (E1b) ────────────────────────────

/** One fixture's contribution to the census. */
export interface FixtureMdLedger {
  /** `${home}|${away}` — raw names, no alias resolution (matches
   *  feedIntegrity.ts's fixtureKey convention minus the kickoff component). */
  key: string;
  league: string;
  ledger: readonly MdExcludedBox[];
}

/** A date- or league+date cluster of impossible boxes — the audit's signature of
 *  a corrupted feed rather than a freak result.
 *
 *  [2026-09-27 — real-data correction] The first cut keyed on
 *  (league, date, SHAPE) and found ZERO clusters on the live 2026-09-27 slate
 *  while 22 boxes were being excluded. The live shapes are 7-8, 8-7, 10-9,
 *  13-12, 20-21 — all DIFFERENT, so an identical-shape key can never fire. What
 *  the audit actually observed, and what the live data shows, is the same DATES
 *  recurring (30/08/26 appeared in 10 of the 22 affected fixtures). The key is
 *  therefore (scope, date) — the shape is recorded only as display metadata. */
export interface CorruptionCluster {
  /** "league-date" = one league on one date; "date" = the whole slate on one
   *  date (the cross-league signature, which is what actually fires live). */
  scope: "league-date" | "date";
  /** Null for the "date" scope. */
  league: string | null;
  date: string;
  /** Distinct fixtures carrying an impossible box in this cluster. */
  fixtures: number;
  /** Most common shape in the cluster — DISPLAY ONLY, never the key. */
  modalShape: string;
  /** Modal shape's total goals (drives the census ranking). */
  modalTotal: number;
  /** Up to 5 fixture keys, for the report. */
  samples: string[];
}

const MAX_SAMPLES = 5;

interface ClusterAcc {
  scope: CorruptionCluster["scope"];
  league: string | null;
  date: string;
  keys: Set<string>;
  shapes: Map<string, number>;
}

/** Flag any date (or league+date) where >= `minFixtures` DISTINCT fixtures carry
 *  an impossibility-class box. A shape appearing once is a freak result and is
 *  deliberately NOT clustered — never over-claim. Pure. */
export function detectFeedCorruptionClusters(
  fixtures: readonly FixtureMdLedger[],
  minFixtures = 3
): CorruptionCluster[] {
  const groups = new Map<string, ClusterAcc>();
  const bump = (
    scope: CorruptionCluster["scope"],
    league: string | null,
    date: string,
    key: string,
    shape: string
  ): void => {
    const gk = `${scope}|${league ?? ""}|${date}`;
    const g = groups.get(gk) ?? { scope, league, date, keys: new Set<string>(), shapes: new Map() };
    g.keys.add(key);
    g.shapes.set(shape, (g.shapes.get(shape) ?? 0) + 1);
    groups.set(gk, g);
  };

  for (const f of fixtures) {
    for (const row of f.ledger) {
      if (row.gf == null || row.ga == null || row.date == null) continue;
      // Only corruption-class rows cluster. The soft band is a judgement call
      // and a partial (MD-NULL) box is a gap — neither may ever be reported as
      // a corrupt feed.
      if (!MD_CORRUPTION_RULES.includes(row.rule)) continue;
      const shape = `${row.gf}-${row.ga}`;
      bump("date", null, row.date, f.key, shape);
      bump("league-date", f.league, row.date, f.key, shape);
    }
  }

  const out: CorruptionCluster[] = [];
  for (const g of groups.values()) {
    if (g.keys.size < minFixtures) continue;
    let modalShape = "";
    let modalCount = -1;
    for (const [shape, count] of g.shapes) {
      if (count > modalCount) {
        modalShape = shape;
        modalCount = count;
      }
    }
    const [mg, ma] = modalShape.split("-");
    out.push({
      scope: g.scope,
      league: g.league,
      date: g.date,
      fixtures: g.keys.size,
      modalShape,
      modalTotal: (Number(mg) || 0) + (Number(ma) || 0),
      samples: [...g.keys].sort().slice(0, MAX_SAMPLES),
    });
  }
  // Most-fixtures first, then the most impossible modal total, then the narrower
  // scope, then names — stable.
  return out.sort(
    (a, b) =>
      b.fixtures - a.fixtures ||
      b.modalTotal - a.modalTotal ||
      (a.scope === b.scope ? 0 : a.scope === "league-date" ? -1 : 1) ||
      (a.league ?? "").localeCompare(b.league ?? "") ||
      a.date.localeCompare(b.date)
  );
}

/** Human-readable ledger line for the report / logs. Verbatim numbers, never
 *  rounded — the reader must be able to re-derive the exclusion. */
export function formatMdLedgerRow(r: MdExcludedBox): string {
  const score =
    r.gf != null && r.ga != null ? `${r.gf}-${r.ga}` : `gf=${String(r.gf)} ga=${String(r.ga)}`;
  const ht = r.htGf != null || r.htGa != null ? ` HT ${String(r.htGf)}-${String(r.htGa)}` : "";
  return `${r.side}[${r.index}] ${score}${ht} ${r.date ?? "no-date"} — ${r.rule} (${
    r.excluded ? "EXCLUDED" : "flagged"
  }: ${r.detail})`;
}

export const MD_HARD_MAX_DEFAULT = 12;
export const MD_SOFT_MAX_DEFAULT = 8;
