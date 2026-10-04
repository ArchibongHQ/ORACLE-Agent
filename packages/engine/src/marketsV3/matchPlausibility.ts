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
 *  X15 — THE SOFT BAND IS NOW PARTIALLY AN EXCLUSION (2026-10-03 independent fix)
 *  --------------------------------------------------------------------------
 *  The 2026-10-02 golden day carried **42 MD-TOTAL-SOFT hits that were only
 *  flagged** — annotated, counted, reported, and then shipped anyway. Every one
 *  of those fixtures was priced off a feed value this module had already
 *  declared it did not believe. "Report it and ship it anyway" is not a gate.
 *
 *  X15 promotes the top of the soft band to a real exclusion, but ONLY where a
 *  10+ goal box is genuinely impossible:
 *
 *    · total > 9 (i.e. >= 10) AND the league is a SENIOR MEN'S competition
 *      => EXCLUDED. A 9-goal box is NOT excluded (the bound is strictly > 9 and
 *      that is pinned by a test, because 8-1 / 5-4 do occur).
 *    · YOUTH / RESERVE / WOMEN => unchanged, FLAG-ONLY. Their highest-scoring
 *      real results genuinely reach the low teens (8-0, 10-0 are common in the
 *      feed), so the same bound is not evidence of corruption there. Excluding
 *      them would delete real matches, not corrupt ones.
 *
 *  This REUSES the engine's own canonical youth/reserve/women classifier,
 *  `shouldPivotGoalsOnly` (oracleBetMarketEngine.ts `PIVOT_GOALS_ONLY_RE`, which
 *  is byte-identical to @oracle/runtime's `YOUTH_RESERVE_WOMEN_RE` and is pinned
 *  equal to it by packages/runtime/test/srlPatterns.test.ts). A second regex here
 *  would be a third definition that can silently drift from the engine's existing
 *  youth/women policy — the exact carve-out X15 depends on.
 *
 *  Measured against the 95 leagues in the committed 2026-10-02 capture, that
 *  classifier agrees with a hand read of every league label. The module's other
 *  candidate classifier, doctrineLayer's `classifyCompetition`, does NOT: it
 *  disagrees on 7 of the 95 (Serie B / Brasileiro Serie B / Liga Premier Serie B
 *  / 2. Liga Division B / III Liga all mis-read as RESERVE, and "U21 UEFA European
 *  Championship, Qualification" mis-read as INTERNATIONAL) — so it was rejected.
 *
 *  ⚠️ THE LEAGUE MUST BE PASSED IN (read the code comments at `MdScreenInput`).
 *  `screenMatchDetails(details)` with no `league` cannot tell a senior's
 *  competition from a women's one, and this module will NOT guess: it stays
 *  flag-only and records the gap. That is deliberate, because the two league-less
 *  call sites (dataConsumption.ts Ind 9 and runtime's validationHarness V-1
 *  re-derivation) are a PARITY PAIR — guessing differently in either would
 *  false-fail the board, which is worse than shipping one box.
 *
 *  Pure, deterministic, never throws. No I/O beyond one-time env-override logs.
 *  Mirrored by @oracle/runtime's validationHarness V-1 re-derivation and by
 *  tools/goals_engine — all three MUST agree or V-1 false-fails the board. */

import { V3_FIRST_HALF_SHARE_DEFAULT } from "./engines/half.js";
import { shouldPivotGoalsOnly } from "./oracleBetMarketEngine.js";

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

// ── X15 — senior men's soft-band exclusion ───────────────────────────────────

/** [X15 — 2026-10-03] The senior-men's soft-band ceiling. The bound is
 *  **STRICTLY greater than this**: a box is excluded only when
 *  `total > MD_SOFT_MAX_SENIOR_MEN_TOTAL`, i.e. **total >= 10**.
 *
 *  A 9-goal box is therefore NOT excluded, and that is the point. The 9-goal
 *  senior's shapes on the committed 2026-10-02 capture are "First Division"
 *  4-5 and 5-4, "Kolmonen" 6-3 / 7-2 / 2-7 and "Liga 3" 0-9 — real results, so
 *  excluding at >= 9 would delete them. Do not move this number to make a test
 *  pass; it is the audit's specified bound.
 *
 *  It is deliberately INDEPENDENT of `softMaxTotal` (default 8). `softMaxTotal`
 *  is where flagging starts; this is where senior men's exclusion starts. They
 *  only coincide by accident and must not be conflated. */
export const MD_SOFT_MAX_SENIOR_MEN_TOTAL = 9;

/** Which pricing regime a league belongs to, as far as goal plausibility is
 *  concerned. `UNKNOWN` means the CALLER did not supply a league — this module
 *  never invents one. */
export type MdLeagueArchetype = "SENIOR_MEN" | "YOUTH_WOMEN" | "UNKNOWN";

/** Reuses the engine's canonical youth/reserve/women detector
 *  (`shouldPivotGoalsOnly` — `PIVOT_GOALS_ONLY_RE`, byte-identical to @oracle/
 *  runtime's `YOUTH_RESERVE_WOMEN_RE`, parity-pinned by
 *  packages/runtime/test/srlPatterns.test.ts).
 *
 *  Deliberately NOT `doctrineLayer.classifyCompetition`: its `RESERVE_RE`
 *  contains a bare `\bb\b`, so every "Serie B"-shaped senior men's league reads
 *  as a reserve side, and its competition patterns outrank the youth/women ones
 *  (so "U21 UEFA European Championship, Qualification" reads as INTERNATIONAL).
 *  On the 2026-10-02 capture that is 7 wrong classifications out of 95 leagues —
 *  the wrong answer in both directions: corrupt senior's boxes kept, real
 *  youth/women boxes dropped.
 *
 *  Note the name is about the market-family PIVOT, not about goals; the token set
 *  is the repo's one definition of "youth / reserve / women", which is exactly
 *  the distinction X15's carve-out needs. */
export function mdLeagueArchetype(league: string | null | undefined): MdLeagueArchetype {
  const l = (league ?? "").trim();
  if (l === "") return "UNKNOWN";
  return shouldPivotGoalsOnly(l) ? "YOUTH_WOMEN" : "SENIOR_MEN";
}

/** Why a box cannot be shipped. `null` from `isFeedCorruptionExcluded` means
 *  "not excluded" — the box stays, flagged. */
export interface MdExclusionReason {
  rule: MdScreenRule;
  archetype: MdLeagueArchetype;
  total: number;
  /** Single self-contained sentence, verbatim numbers, naming the league, the
   *  bound and the engine ceiling that makes the box impossible. This string is
   *  what the ledger, the report and the row gate all quote — a reader must be
   *  able to re-derive the decision from it alone. */
  reason: string;
}

/** [X15] THE feed-corruption exclusion decision, as one pure predicate.
 *
 *  Excluded iff ALL of:
 *    1. `cfg.mode === "on"` — "shadow" is the owner's review mode and by
 *       construction excludes NOTHING; "off" is the byte-identical rollback.
 *    2. the box already tripped the soft band (`rule === "MD-TOTAL-SOFT"`), i.e.
 *       the caller has classified it — this predicate never re-derives `rule`;
 *    3. `total > MD_SOFT_MAX_SENIOR_MEN_TOTAL` (so 10+), from the box's own
 *       scored goals, NOT from a re-read of the raw box; and
 *    4. the league archetype is `SENIOR_MEN`.
 *
 *  Returns `null` — box stays, flagged only — for youth/women (deliberate: an
 *  8-0 or 10-0 is a real result there, not corruption) and for `UNKNOWN`
 *  (no league supplied; guessing would break the dataConsumption/V-1 parity pair).
 *
 *  Called by `screenMatchDetailsSide` itself, so a league-aware call site gets
 *  real enforcement with no extra wiring. */
export function isFeedCorruptionExcluded(
  row: Pick<MdExcludedBox, "gf" | "ga" | "rule">,
  league: string | null | undefined,
  cfg: MdScreenConfig
): MdExclusionReason | null {
  if (cfg.mode !== "on") return null;
  if (row.rule !== "MD-TOTAL-SOFT") return null;
  if (row.gf == null || row.ga == null) return null;
  const total = row.gf + row.ga;
  if (!(total > MD_SOFT_MAX_SENIOR_MEN_TOTAL)) return null;
  const archetype = mdLeagueArchetype(league);
  if (archetype !== "SENIOR_MEN") return null;
  const l = (league ?? "").trim();
  return {
    rule: "MD-TOTAL-SOFT",
    archetype,
    total,
    reason:
      `total ${total} > ${MD_SOFT_MAX_SENIOR_MEN_TOTAL} in senior men's league "${l}" — ` +
      `soft band promoted to exclusion (X15): LAMBDA_MAX is 4.5 PER SIDE, so a box of ` +
      `this size cannot be a real result the engine can price from`,
  };
}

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
  /** [X15] Set only when the exclusion came from the senior-men's soft-band
   *  promotion, so the census/report can separate "the impossible band" from
   *  "the soft band we finally stopped shipping". Absent = not an X15 row. */
  excludedBy?: "X15-SENIOR-MEN-SOFT";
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
 *  `cfg.softEnforce` OR when X15 fires (a >9-goal box in a senior men's league).
 *
 *  @param league The fixture's competition. Optional only for backwards
 *    compatibility: WITHOUT IT the X15 senior-men's exclusion cannot be
 *    evaluated and every soft-band box stays flagged-only. See `MdScreenInput`. */
export function screenMatchDetailsSide(
  boxes: readonly MdBoxInput[] | null | undefined,
  side: "home" | "away",
  cfg: MdScreenConfig,
  league?: string | null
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
    // MD-NULL is purely informational; the soft band excludes once
    // ORACLE_MD_SOFT has been promoted to "on", OR once X15 fires (a >9-goal box
    // in a senior men's league), which does not wait for that flag.
    const reportOnly = rule === "MD-NULL";
    // X15 — evaluated for the soft band only, and it is the ONE soft exclusion
    // that does not require `softEnforce`: a 10+ goal senior's box is excluded
    // out of the box because it is not a judgement call in that regime.
    const x15 =
      rule != null && !reportOnly ? isFeedCorruptionExcluded({ gf, ga, rule }, league, cfg) : null;
    const excludes = rule != null && !reportOnly && (x15 != null || !isSoft || cfg.softEnforce);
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
        // The X15 reason is APPENDED, not substituted: the soft band's own
        // finding (total >= softMaxTotal) stays visible so the reader can see
        // both why it was flagged and why it is now fatal.
        detail: `${date ?? "no-date"} ${detail}${x15 != null ? `; EXCLUDED — ${x15.reason}` : ""}`,
        excluded: enforced,
        ...(x15 != null ? { excludedBy: "X15-SENIOR-MEN-SOFT" } : {}),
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
  /** [X15] Which regime the league was resolved to. `UNKNOWN` when the call
   *  site passed no league, which is exactly when the senior-men's exclusion is
   *  inert — the census must be able to say so rather than reporting "no
   *  corruption found" when it simply could not look. */
  archetype: MdLeagueArchetype;
  /** [X15] Boxes dropped by the senior-men's soft-band promotion (subset of
   *  `excluded`). This is the number the X15 item is measured on. */
  softExcluded: number;
  /** [X15] Soft-band boxes with total > 9 that were NOT excluded because the
   *  archetype was YOUTH_WOMEN (real results there) or UNKNOWN (no league
   *  supplied). Non-zero with archetype `UNKNOWN` is the standing reminder that
   *  a call site has not been wired yet. */
  softOverSeniorBoundKept: number;
}

export interface MdScreenResult {
  home: CleanMdBox[];
  away: CleanMdBox[];
  summary: MdScreenSummary;
}

export interface MdScreenInput {
  home?: readonly MdBoxInput[] | null;
  away?: readonly MdBoxInput[] | null;
  /** [X15 — 2026-10-03] The fixture's competition label, e.g. "Kolmonen",
   *  "Liga MX, Women", "U21 Friendly Games". Structural, so callers can pass
   *  `e.league` straight through.
   *
   *  ⚠️ WITHOUT THIS FIELD THE SENIOR-MEN'S EXCLUSION IS INERT. A league-less
   *  call keeps every soft-band box flagged-only — it does NOT exclude, and it
   *  does not guess. Two reasons that is the right default rather than
   *  fail-closed:
   *    1. Youth/women is a CARVE-OUT, not a nuance. Guessing "senior men's"
   *       when the label is unknown would drop real 8-0 / 10-0 youth and women's
   *       results — the exact opposite of the intent.
   *    2. `dataConsumption.ts` (engine Ind 9) and runtime's `validationHarness`
   *       (the V-1 re-derivation) are a PARITY PAIR that both call this without
   *       a league. Any asymmetric default between them false-fails the board.
   *      A shared default keeps them agreeing until both are wired together.
   *
   *  The production call site that DOES have the league is the adapter,
   *  `@oracle/runtime`'s `toOracleEngineFixture` (it sets `league: e.league ??
   *  ""` a few lines below the screen call). */
  league?: string | null;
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
 *  Returns the boxes the engine may consume plus the summary the report needs.
 *
 *  [X15] Pass `details.league` and this IS the enforcement point: a >9-goal soft
 *  box in a senior men's competition never reaches `home`/`away`, so every
 *  downstream consumer (applyTemporalDecay, the DRI tilt, csRate, the HT/SH
 *  split, goalConfluence, dataConsumption Ind 2/Ind 9) is clean by construction.
 *  No caller-side veto is needed — omitting a box from `kept` IS the exclusion.
 *
 *  Without `details.league` the screen still runs and still reports, but the
 *  senior-men's promotion is inert (see `MdScreenInput.league`). */
export function screenMatchDetails(
  details: MdScreenInput | null | undefined,
  cfg: MdScreenConfig = resolveMdScreenConfig()
): MdScreenResult {
  const league = details?.league ?? null;
  const archetype = mdLeagueArchetype(league);
  const h = screenMatchDetailsSide(details?.home, "home", cfg, league);
  const a = screenMatchDetailsSide(details?.away, "away", cfg, league);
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
      archetype,
      softExcluded: ledger.filter((r) => r.excludedBy === "X15-SENIOR-MEN-SOFT").length,
      softOverSeniorBoundKept: ledger.filter(
        (r) =>
          r.rule === "MD-TOTAL-SOFT" &&
          !r.excluded &&
          r.gf != null &&
          r.ga != null &&
          r.gf + r.ga > MD_SOFT_MAX_SENIOR_MEN_TOTAL
      ).length,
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
  // [X15] An X15 row's `detail` already carries the full sentence, so the
  // trailing "(EXCLUDED: …)" wrapper would print it twice. Prefix the source of
  // the exclusion instead — the reader still sees which rule fired and that the
  // box did not ship, without the duplication.
  const verdict =
    r.excludedBy === "X15-SENIOR-MEN-SOFT" ? "EXCLUDED (X15)" : r.excluded ? "EXCLUDED" : "flagged";
  return `${r.side}[${r.index}] ${score}${ht} ${r.date ?? "no-date"} — ${r.rule} (${verdict}: ${r.detail})`;
}

export const MD_HARD_MAX_DEFAULT = 12;
export const MD_SOFT_MAX_DEFAULT = 8;
