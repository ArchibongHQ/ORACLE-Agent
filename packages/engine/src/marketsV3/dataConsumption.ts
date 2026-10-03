/** [2026-09-06 — full data consumption]
 *  Derives computational signals from EVERY scraped field the adapter forwards
 *  on `OracleEngineFixture.rawScraped` (the full SportyBet stats + top-level
 *  enrichment). Prior to this module the engine lived on a ~12-field projection
 *  (form/goals/xg/h2h/standings/…), which is why the report's Data-Consumption
 *  Audit showed most acquired fields as "report-only" or "dormant".
 *
 *  Each derived signal feeds the engine when the field is present:
 *    scoringConceding.{btts,failed_to_score,clean_sheet,scoring_1h}  → BTTS/FTS/HT priors
 *    possessionValue.shots_on_target_avg                             → SOT λ tilt
 *    recentCorners + recentCornersAgainst                            → corner total/spread
 *    recentGoals.scored_avg                                          → recency λ confirmation
 *    topGoals / topAssists                                           → creator/poacher presence
 *    lineup (count/players)                                          → XI-confirmed context
 *    teamProfiles (manager/stadium)                                  → derby/stability context
 *    referee.cardsPerGame                                            → cards-λ variance
 *    weather (wind/rain/temp)                                        → environmental dampener
 *    commentary                                                      → streak/fact corroboration
 *    liveInjuries.count                                              → availability downgrade
 *    marketDepth / statscoverage                                     → DQS breadth bonus
 *
 *  Pure + fail-open: absent fields ⇒ inert, never throw, never fabricate.
 */

import { type MdScreenInput, screenMatchDetails } from "./matchPlausibility.js";
import type { OracleEngineFixture } from "./oracleBetMarketEngine.js";

export interface DataConsumptionSignals {
  scoringConceding?: {
    home: {
      btts: number | null;
      fts: number | null;
      cs: number | null;
      fh: number | null;
      /** [E2 2026-09-27] Per-match venue-split goals (normalised A-10 path) —
       *  G11-venue-goals's evidence, carried so the tally reads the SAME
       *  single derivation as every other scoringConceding consumer. */
      scored: number | null;
      conceded: number | null;
    };
    away: {
      btts: number | null;
      fts: number | null;
      cs: number | null;
      fh: number | null;
      scored: number | null;
      conceded: number | null;
    };
  };
  sotRate?: { home: number | null; away: number | null };
  corners?: { total: number | null; homeFor: number | null; awayFor: number | null };
  recentGoals?: { home: { scored: number | null }; away: { scored: number | null } };
  creators?: { home: boolean; away: boolean };
  lineupsConfirmed?: { home: boolean; away: boolean };
  teamProfile?: { homeManager?: string; awayManager?: string; stadiumCapacity?: number };
  refereeCardsPerGame?: number;
  weatherLambdaMult?: number;
  liveInjuryCount?: number;
  dqsBreadthBonus?: number;
  commentaryFlags?: Array<{ label: string; kind: "boost" | "caution" | "info"; basis: string }>;
  /** [2026-09-06 — owner confluence directive] Fixture-level independent
   *  goal-richness indicator count (real xG, FT recent scored_avg, BTTS rates,
   *  SOT attack, season O2.5 base rate, FH goal share, per-minute density,
   *  H2H overs rate, SH goal volume). A fixture with
   *  count ≥ VL.goalRichConfluenceMin must seat its primary pick in a
   *  goals-family market — the market the data supports most, not the largest
   *  arithmetic EV. Each indicator counted once; absent ⇒ 0 (never fabricated).
   *  [2026-09-10 Phase D] +Ind 8 (H2H overs) and +Ind 9 (SH goal volume) —
   *  the directive's explicit "H2H overs" / "SH goals" evidence inputs,
   *  derived from the sidecar's h2h.matches scorelines and the recent-match
   *  half-time (htGf/htGa) columns. Both fail-open like every other indicator. */
  goalConfluence?: { count: number; detail: string[] };
  /** [2026-09-06 — owner confluence directive] Same counter for the corners
   *  family (home/away for-rate, combined total, opponent concession, height
   *  nudge) — drives the corners-family seat directive (B4/Batch-2 wiring). */
  cornerConfluence?: { count: number; detail: string[] };
  /** [2026-09-07 — HT seat directive] Fixture-level independent FIRST-HALF
   *  scoring indicator count (FH goal share, both-sides-early, FT-trend×FH).
   *  Drives the HT seat: "a fixture with heavy strong HF Over 0.5/1.5 should
   *  get a HT bet market". Base-rate discipline (MatchPulse 2025/26, 390
   *  teams/40+ leagues): HT Over 0.5 hits ~85% league-wide, so the counter's
   *  thresholds sit in the discriminating tail (FH share ≥ 0.55 vs the ~0.45
   *  norm), never on the base rate itself. */
  fhConfluence?: { count: number; detail: string[] };
  /** [2026-09-06 — owner confluence directive] Fixture-level data-dominant
   *  side ("if Home is to Win too") — from goals scored differential + H2H win
   *  share. "home"/"away" when a side leads by ≥ the bar, else null. */
  dominantSide?: "home" | "away" | null;
  /** [2026-09-13 E1 — v3 A-10/R10] Diagnostics from the scoring-row normaliser
   *  (normaliseScoringSide): "SC-COUNTS/n=<n>" (integer-counts row divided by
   *  n), "SC-NO-N" (matches absent ⇒ fail-open, values used as-is), and
   *  "SC-OUT-OF-RANGE:<field>=<raw>" (post-normalisation value outside its
   *  legal domain ⇒ null, never clamped/cast — R10). Absent ⇒ every row was a
   *  clean per-match-rate feed. One entry per side, prefixed home:/away:. */
  scoringNormalisationFlags?: string[];
  /** [2026-09-13 E3-wiring — v3 F-7] SUPPRESSION rule counter (0–4): any TWO
   *  of bothO25≤.45 · bothO35≤.35 · combined FTS ≥1.0 · both 1H ≤.3/m seat the
   *  suppression family (the Under itself is banned — the family ships via the
   *  priced ±1.0/±1.5 AH pivot leg, H-5-gated). Every input is an A-10/E1
   *  normalised value; absent fields never contribute. */
  suppressionConfluence?: { count: number; detail: string[] };
  /** [2026-09-13 E3-wiring — v3 H] HT-INEL marker: the scoring row is PRESENT
   *  but the 1H rate is a placeholder ("—") ⇒ the HT family is INELIGIBLE,
   *  not zero-evidence. Kept as a marker (familyLadder consumes it), never
   *  cast to 0. */
  htIneligible?: boolean;
  /** [2026-09-14 E4 — v3 D-6/F-8] Per-side scoring-row sample depth (the raw
   *  `matches` field). null when the side has no scoring row — absent ≠ thin
   *  (fail-open: no row never halves a stake). Drives thin-sample staking:
   *  either side n≤2 ⇒ half tier stake; n=1 ⇒ family capped at min-stake. */
  scoringN?: { home: number | null; away: number | null };
}

const num = (v: unknown): number | undefined =>
  typeof v === "number" && Number.isFinite(v) ? v : undefined;

/** [2026-10-03] Numeric coercion for fields the feed delivers as STRINGS.
 *
 *  `teamProfiles.*.stadium.capacity` arrives as `"8000"`, not `8000` — measured on
 *  the committed capture: present on 112 of 224 events and a string on **every
 *  one of them**. Read through `num()` above, which requires
 *  `typeof v === "number"`, `stadiumCapacity` was therefore ALWAYS `undefined` in
 *  production: the venue-capacity input was dead, and §6's "venue HFA scaling
 *  tier" had nothing to read.
 *
 *  This is the same defect class as overhaul E2, where prices arriving as JSON
 *  strings silently disabled every de-vig branch in the engine. The failure is
 *  invisible either way: no error, just a field that is never populated.
 *
 *  Deliberately a SEPARATE helper rather than a change to `num()`. `num()` is
 *  used for counts where a string genuinely means malformed data, and widening
 *  it would loosen those reads without evidence. Only fields confirmed to
 *  arrive as strings use this. `Number("")` is 0, so the blank guard below is
 *  what keeps an empty value absent rather than reading it as zero. */
const numeric = (v: unknown): number | undefined => {
  if (typeof v === "number") return Number.isFinite(v) ? v : undefined;
  if (typeof v === "string") {
    const t = v.trim();
    if (t === "") return undefined;
    const n = Number(t);
    return Number.isFinite(n) ? n : undefined;
  }
  return undefined;
};

/** [2026-09-13 E1 — v3 A-10 + R10] Scoring-row normaliser.
 *
 * `scoringConceding` side rows arrive in TWO shapes (verified on the live
 * 2026-09-13 sidecar: 195 of 205 side-rows were count-shaped):
 *   (a) per-match decimal RATES — the scraper's avg() of the gismo "…average"
 *       fields (scored_avg 1.6 over 5 matches) — used as-is;
 *   (b) integer COUNTS — season totals (scored_avg 5, conceded_avg 0 over
 *       matches 2) — must be divided by n before any rate comparison.
 * Discriminator (v3 A-10): BOTH scored AND conceded are non-negative integers
 * AND scored > matches ⇒ counts. Anything else is treated as rates — the
 * `scored > matches` guard is what keeps a legitimate per-match 2.0 average on
 * a 5-match sample (2 > 5 is false) on the rates path.
 *
 * R10 semantics: a value outside its legal domain AFTER normalisation (rates
 * outside [0,1]; per-match goal averages negative) returns null with a
 * diagnostic flag — never clamped, never cast, never silently 0 (the exact
 * defect class that zeroed G5/H2/H3/FTS on the 09-13 independent tally).
 * `matches` absent/invalid ⇒ fail-open: values are used as-is (the prior
 * behaviour) and the row is stamped "SC-NO-N" — a documented assumption,
 * never a silent one. Pure + never throws. */
export interface NormalisedScoringSide {
  /** Per-match goals scored average (NOT bounded by 1 — a 2.5/match attack is
   *  legitimate); null when absent or negative after normalisation. */
  scored: number | null;
  /** Per-match goals conceded average; same domain rules as `scored`. */
  conceded: number | null;
  /** BTTS rate in [0,1]; null when absent or out-of-range post-normalisation. */
  btts: number | null;
  /** Failed-to-score rate in [0,1]; same rules as `btts`. */
  fts: number | null;
  /** Clean-sheet rate in [0,1]; same rules as `btts`. */
  cs: number | null;
  /** First-half-scoring rate in [0,1]; same rules as `btts`. */
  fh: number | null;
  /** Diagnostics: "SC-COUNTS/n=<n>", "SC-NO-N", "SC-OUT-OF-RANGE:<field>=<raw>". */
  flags: string[];
}

const nonNegInt = (v: unknown): v is number =>
  typeof v === "number" && Number.isInteger(v) && v >= 0;

/** Normalise ONE side's scoringConceding row (see NormalisedScoringSide). */
export function normaliseScoringSide(
  d: Record<string, unknown> | undefined | null,
  matches?: unknown
): NormalisedScoringSide {
  const dd = (d && typeof d === "object" ? d : {}) as Record<string, unknown>;
  const flags: string[] = [];
  const n = num(matches);
  const scoredRaw = num(dd.scored_avg);
  const concededRaw = num(dd.conceded_avg);
  const countsShaped =
    n != null &&
    n > 0 &&
    nonNegInt(scoredRaw) &&
    nonNegInt(concededRaw) &&
    (scoredRaw as number) > n;
  if (countsShaped) flags.push(`SC-COUNTS/n=${n}`);
  else if (n == null || n <= 0) flags.push("SC-NO-N");
  const div = countsShaped ? (n as number) : 1;

  const goalAvg = (raw: number | null | undefined, key: string): number | null => {
    if (raw == null) return null;
    const v = raw / div;
    if (v < 0) {
      flags.push(`SC-OUT-OF-RANGE:${key}=${raw}`);
      return null;
    }
    return v;
  };
  const rate = (key: string): number | null => {
    const raw = num(dd[key]);
    if (raw == null) return null;
    const v = raw / div;
    if (v < 0 || v > 1) {
      flags.push(`SC-OUT-OF-RANGE:${key}=${raw}`);
      return null;
    }
    return v;
  };

  return {
    scored: goalAvg(scoredRaw, "scored_avg"),
    conceded: goalAvg(concededRaw, "conceded_avg"),
    btts: rate("btts_rate"),
    fts: rate("failed_to_score_rate"),
    cs: rate("clean_sheet_rate"),
    fh: rate("scoring_1h_rate"),
    flags,
  };
}

/** [2026-09-13 E2 — v3 A-13] Shared token guards for every ??-fallback chain
 *  feeding λ math (sportyBetStats λ inputs, analyzeFixtureMarkets input
 *  construction). A hostile token — "—", "", "—/1.667", BOM-prefixed numeric
 *  strings, NaN, -1, Infinity — must fall through to the NEXT source, never
 *  propagate into λ: `??` alone only falls on null/undefined, so each chain
 *  operand is wrapped. VALUE-RETURNING (number | undefined), not boolean — a
 *  boolean predicate would return false, and `false ?? next` does NOT fall
 *  through, re-creating the exact poisoning these guards exist to kill. */
export function validPer90(v: unknown): number | undefined {
  return typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : undefined;
}

/** Rate-domain guard: validPer90 AND ≤ 1 (BTTS/FTS/CS/FH/O2.5-style rates). */
export function validRate(v: unknown): number | undefined {
  return typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1 ? v : undefined;
}

/** Root stats blob — the adapter forwards it either at rawScraped.stats or
 *  flattened. Sources each field from BOTH locations defensively. */
function statsOf(raw: Record<string, unknown>): Record<string, unknown> {
  const inner = raw["stats"];
  return (inner && typeof inner === "object" ? inner : raw) as Record<string, unknown>;
}
export function deriveDataConsumption(fx: OracleEngineFixture): DataConsumptionSignals {
  const raw = fx.rawScraped ?? {};
  const safe = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const st = statsOf(safe);
  const out: DataConsumptionSignals = {};

  // ── scoringConceding (richest pre-match goals subtab) ─────────────────────
  const scObj = st["scoringConceding"] as Record<string, unknown> | undefined;
  if (scObj?.home || scObj?.away) {
    // [2026-09-13 E1 — v3 A-10/R10] Every scoringConceding read routes through
    // normaliseScoringSide: integer-counts rows are divided by n, out-of-domain
    // values become null+flag instead of pct()'s silent clamp, and a missing n
    // is a documented SC-NO-N fail-open (values as-is) — never a silent
    // assumption. This is the single derivation every downstream consumer
    // (BTTS/FTS/CS priors, FH share, goal confluence) reads.
    const scFlags: string[] = [];
    const side = (k: "home" | "away") => {
      const d = (scObj[k] ?? {}) as Record<string, unknown>;
      const norm = normaliseScoringSide(d, d.matches);
      for (const f of norm.flags) scFlags.push(`${k}:${f}`);
      return {
        btts: norm.btts,
        fts: norm.fts,
        cs: norm.cs,
        fh: norm.fh,
        scored: norm.scored,
        conceded: norm.conceded,
      };
    };
    const home = side("home");
    const away = side("away");
    out.scoringConceding = { home, away };
    // [2026-09-14 E4 — v3 D-6/F-8] Per-side sample depth for thin-sample
    // staking: the raw `matches` field, null when the side has no row.
    out.scoringN = {
      home: num(((scObj.home ?? {}) as Record<string, unknown>).matches) ?? null,
      away: num(((scObj.away ?? {}) as Record<string, unknown>).matches) ?? null,
    };
    if (scFlags.length > 0) out.scoringNormalisationFlags = scFlags;
  }

  // ── possessionValue → SOT (goals-adjacent attack quality) ─────────────────
  const pvObj = st["possessionValue"] as Record<string, unknown> | undefined;
  if (pvObj?.home || pvObj?.away) {
    const side = (k: "home" | "away") => {
      const d = (pvObj[k] ?? {}) as Record<string, unknown>;
      return num(d.shots_on_target_avg) ?? null;
    };
    out.sotRate = { home: side("home"), away: side("away") };
  }

  // ── recentCorners + Against → corner total / half-side ────────────────────
  const rcObj = st["recentCorners"] as Record<string, unknown> | undefined;
  const rcaObj = st["recentCornersAgainst"] as Record<string, unknown> | undefined;
  if (rcObj && rcaObj) {
    const homeFor = num(rcObj.home);
    const awayFor = num(rcObj.away);
    const homeAgainst = num(rcaObj.home);
    const awayAgainst = num(rcaObj.away);
    if (homeFor != null && awayFor != null && homeAgainst != null && awayAgainst != null) {
      const hAvg = (homeFor + awayAgainst) / 2;
      const aAvg = (awayFor + homeAgainst) / 2;
      out.corners = { total: hAvg + aAvg, homeFor: hAvg, awayFor: aAvg };
    }
  }

  // ── recentGoals recency confirmation ──────────────────────────────────────
  const rgObj = st["recentGoals"] as Record<string, unknown> | undefined;
  if (rgObj?.home || rgObj?.away) {
    out.recentGoals = {
      home: { scored: num((rgObj.home as Record<string, unknown>)?.scored_avg) ?? null },
      away: { scored: num((rgObj.away as Record<string, unknown>)?.scored_avg) ?? null },
    };
  }

  // ── topGoals / topAssists → creator/poacher presence ──────────────────────
  const taObj = st["topAssists"] as Record<string, unknown> | undefined;
  const tgObj = st["topGoals"] as Record<string, unknown> | undefined;
  out.creators = {
    home: !!(taObj?.home || tgObj?.home),
    away: !!(taObj?.away || tgObj?.away),
  };

  // ── lineup (XI rows) → confirmed-XI context ───────────────────────────────
  const luObj = st["lineup"] as
    | {
        home?: { players?: unknown[]; count?: number };
        away?: { players?: unknown[]; count?: number };
      }
    | undefined;
  if (luObj) {
    out.lineupsConfirmed = {
      home: !!((luObj.home?.count ?? 0) > 0 || (luObj.home?.players?.length ?? 0) > 0),
      away: !!((luObj.away?.count ?? 0) > 0 || (luObj.away?.players?.length ?? 0) > 0),
    };
  }

  // ── teamProfiles (manager / stadium) → derby/atmosphere context ───────────
  const tpObj = st["teamProfiles"] as
    | { home?: Record<string, unknown>; away?: Record<string, unknown> }
    | undefined;
  if (tpObj) {
    out.teamProfile = {
      homeManager:
        typeof tpObj.home?.manager === "string" ? (tpObj.home.manager as string) : undefined,
      awayManager:
        typeof tpObj.away?.manager === "string" ? (tpObj.away.manager as string) : undefined,
      stadiumCapacity: numeric((tpObj.home?.stadium as Record<string, unknown>)?.capacity),
    };
  }

  // ── referee cards rate (shadow variance) ──────────────────────────────────
  const rfObj = (safe["referee"] ?? st["referee"]) as
    | { cardsPerGame?: number; cards_avg?: number }
    | undefined;
  if (rfObj) out.refereeCardsPerGame = num(rfObj.cardsPerGame) ?? num(rfObj.cards_avg) ?? undefined;

  // ── weather → environmental λ dampener ────────────────────────────────────
  const wxObj = (safe["weather"] ?? st["weather"]) as Record<string, unknown> | undefined;
  if (wxObj) {
    const windKph = num(wxObj.windKph) ?? num(wxObj.wind_kph);
    const rainMm = num(wxObj.rainMm) ?? num(wxObj.precipMm) ?? num(wxObj.rain_mm);
    const tempC = num(wxObj.tempC) ?? num(wxObj.temperatureC);
    let mult = 1;
    if (windKph != null && windKph > 24) mult *= 0.96;
    if (rainMm != null && rainMm > 2) mult *= 0.97;
    if (tempC != null && tempC < 2) mult *= 0.97;
    out.weatherLambdaMult = mult;
  }

  // ── liveInjuries count → availability downgrade ───────────────────────────
  const liObj = (safe["liveInjuries"] ?? st["liveInjuries"]) as
    | { home?: { count?: number }; away?: { count?: number } }
    | undefined;
  if (liObj) out.liveInjuryCount = (num(liObj.home?.count) ?? 0) + (num(liObj.away?.count) ?? 0);

  // ── marketDepth / statscoverage → DQS breadth bonus ───────────────────────
  const mdObj = st["marketDepth"];
  const scovObj = st["statscoverage"];
  let breadth = 0;
  if (mdObj != null) breadth += 1;
  if (scovObj && typeof scovObj === "object") {
    const trueFlags = Object.entries(scovObj as Record<string, unknown>).filter(
      ([, v]) => v === true
    ).length;
    if (trueFlags >= 10) breadth += 1;
  }
  if (breadth > 0) out.dqsBreadthBonus = breadth;

  // ── commentary → corroboration flags ──────────────────────────────────────
  const cm = st["commentary"];
  if (Array.isArray(cm)) {
    const flags = (cm as unknown[])
      .filter((x): x is string => typeof x === "string")
      .slice(0, 4)
      .map((s) => {
        if (/haven'?t lost/i.test(s))
          return { label: s.slice(0, 90), kind: "boost" as const, basis: "commentary" };
        if (/haven'?t (won|conceded|scored)/i.test(s))
          return { label: s.slice(0, 90), kind: "caution" as const, basis: "commentary" };
        return { label: s.slice(0, 90), kind: "info" as const, basis: "commentary" };
      });
    if (flags.length) out.commentaryFlags = flags;
  }

  // ── [2026-09-06 — owner confluence directive] Independent-indicator counts ─
  // A fixture whose data shows goal-richness from MULTIPLE independent
  // indicators must seat its primary pick in a goals-family market; corner
  // richness seats the corners family (B4 wiring in Batch 2). Each indicator
  // is counted once and individually gated against real scraped values — an
  // absent field never contributes. detail[] carries the human-readable
  // evidence for the card ("goals 5/6 indicators" chips).
  {
    const goalDetail: string[] = [];
    let gCount = 0;
    const gh = st["goals"] as
      | {
          home?: { avg_scored?: number; avg_conceded?: number };
          away?: { avg_scored?: number; avg_conceded?: number };
        }
      | undefined;
    const sc = out.scoringConceding;
    const rg = out.recentGoals;
    const sot = out.sotRate;
    const xgh = st["xg"] as
      | { home?: { xgf?: number; xga?: number }; away?: { xgf?: number; xga?: number } }
      | undefined;
    const ou = st["overunder"] as
      | { home?: Record<string, number>; away?: Record<string, number> }
      | undefined;
    // Indicator 1 — real xG ensemble present (strongest basis). Waits for the
    // engine's own hasRealXg judgment: raw xg fields with xg_confidence high.
    const xgConf =
      (st["xg_confidence"] as string | undefined) ??
      (xgh as Record<string, unknown> | undefined)?.["confidence"];
    const realXg = !!xgh?.home?.xgf || !!xgh?.away?.xgf || xgConf === "high";
    if (realXg) {
      gCount++;
      goalDetail.push("real xG");
    }
    // Indicator 2 — FT-goals trend: either side's recent scored_avg ≥ 2.8
    if (rg?.home?.scored != null && rg.home.scored >= 2.8) {
      gCount++;
      goalDetail.push(`FT ${rg.home.scored.toFixed(1)} avg`);
    } else if (rg?.away?.scored != null && rg.away.scored >= 2.8) {
      gCount++;
      goalDetail.push(`FT ${rg.away.scored.toFixed(1)} avg`);
    }
    // Indicator 3 — BTTS rates (both sides score often): btts ≥ 0.45 on ≥6 sample
    if (
      sc?.home?.btts != null &&
      sc.away?.btts != null &&
      sc.home.btts >= 0.45 &&
      sc.away.btts >= 0.45
    ) {
      gCount++;
      goalDetail.push("BTTS rates");
    }
    // Indicator 4 — SOT attack quality (possessionValue): either side ≥ 3.5
    if (sot?.home != null && sot.home >= 3.5) {
      gCount++;
      goalDetail.push("SOT attack");
    } else if (sot?.away != null && sot.away >= 3.5) {
      gCount++;
      goalDetail.push("SOT attack");
    }
    // Indicator 5 — season O2.5 live base rate: either venue ≥ 0.5
    const hO = (ou?.home as Record<string, number> | undefined)?.["over_2_5"];
    const aO = (ou?.away as Record<string, number> | undefined)?.["over_2_5"];
    if ((hO != null && hO >= 0.5) || (aO != null && aO >= 0.5)) {
      gCount++;
      goalDetail.push("O2.5 base");
    }
    // Indicator 6 — FH/SH goal share (scoring_1h_rate): scoringConceding fh high
    if (sc?.home?.fh != null && sc.home.fh >= 0.6) {
      gCount++;
      goalDetail.push("FH share");
    } else if (sc?.away?.fh != null && sc.away.fh >= 0.6) {
      gCount++;
      goalDetail.push("FH share");
    }
    // Indicator 7 — goals-per-minute density (goalMinutes histogram, B-0/P8
    // token-host shell — fires only once the scraper actually captures it).
    // Tolerant shape: {home:[{minute,n}|counts], away:[...]} or a raw list.
    // Counts a goal every time the binned histogram sums to ≥ 3 on either
    // side — the directive's "per minutes goal" evidence input. Fail-open:
    // absent goalMinutes (today's lake) adds nothing, exactly like every
    // other indicator here.
    {
      const gmObj = st["goalMinutes"] as Record<string, unknown> | undefined;
      if (gmObj) {
        const binTotal = (side: unknown): number => {
          if (!Array.isArray(side)) return 0;
          let total = 0;
          for (const bin of side) {
            if (typeof bin === "number") total += bin;
            else if (bin && typeof bin === "object") {
              const v =
                (bin as Record<string, unknown>)["n"] ??
                (bin as Record<string, unknown>)["goals"] ??
                (bin as Record<string, unknown>)["count"];
              if (typeof v === "number") total += v;
            }
          }
          return total;
        };
        const homeGoals = binTotal(gmObj["home"]);
        const awayGoals = binTotal(gmObj["away"]);
        if (homeGoals >= 3 || awayGoals >= 3) {
          gCount++;
          goalDetail.push(`per-min goals ${Math.max(homeGoals, awayGoals)}`);
        }
      }
    }
    // Indicator 8 — [2026-09-10 Phase D — H2H overs rate] The directive
    // explicitly names "H2H overs" as an independent goal-richness indicator:
    // a fixture whose head-to-head meetings regularly clear 2.5 total goals
    // (scoreline sum ≥ 3) is betting-consistent with a goals market. Gated on
    // n ≥ 3 and a rate ≥ 0.6 — a single 4-3 meeting is not evidence (mirrors
    // the MIN_H2H_SAMPLE discipline used for H2H win-share elsewhere).
    {
      const h2hObj = st["h2h"] as
        | { total?: number; matches?: Array<{ home_goals?: number; away_goals?: number }> }
        | undefined;
      const meetings = h2hObj?.matches;
      if (Array.isArray(meetings) && (h2hObj?.total ?? meetings.length) >= 3) {
        let overs = 0;
        for (const mtg of meetings) {
          const hg = num(mtg.home_goals);
          const ag = num(mtg.away_goals);
          if (hg != null && ag != null && hg + ag >= 3) overs++;
        }
        const rate = meetings.length > 0 ? overs / meetings.length : 0;
        if (rate >= 0.6) {
          gCount++;
          goalDetail.push(`H2H overs ${overs}/${meetings.length}`);
        }
      }
    }
    // Indicator 9 — [2026-09-10 Phase D — SH goal volume] Second-half observed
    // goal env derived from the LAST-5 match details (per-match htGf/htGa half
    // goals): SH_scored = gf − htGf. Either side averaging ≥ 1.5 second-half
    // goals scored across the recent window is an independent goal-richness
    // tail (the directive's "SH goals") — distinct from the FT average
    // (Ind 2) and from the FH share (Ind 6/fhConfluence) because it isolates
    // the late-game volume, which is exactly what 2nd-half + FH/FH-Over
    // markets price off.
    {
      // [E1 — 2026-09-27] Routed through the SAME plausibility screen the
      // adapter applies. Before this, Ind 9 counted impossible boxes here even
      // though `recentMatches` had been cleaned upstream — the V-1 parity test
      // caught the divergence (engine G9 vs re-derived G8). Both paths now read
      // screened boxes, so the counter and its independent re-derivation agree.
      const rmdRaw = st["recentMatchDetails"] as MdScreenInput | null | undefined;
      // [2026-10-03 overhaul X15] PARITY PAIR with
      // packages/runtime/src/validationHarness.ts `rederiveConfluence`. Both sides
      // must screen identically or V-1 false-fails the board on exactly the
      // fixtures X15 exists to clean. `recentMatchDetails` carries only
      // {home, away}, so the league has to travel with it for the senior's-vs-
      // youth/women carve-out to be reachable at all.
      const screened = screenMatchDetails(
        rmdRaw == null ? null : { ...rmdRaw, league: fx.league ?? "" }
      );
      const shAvg = (
        side: Array<{ gf?: number; htGf?: number | null; htGfInferred?: boolean }> | undefined
      ): number | null => {
        if (!Array.isArray(side) || side.length === 0) return null;
        let sum = 0;
        let n = 0;
        for (const m of side) {
          // OBSERVED htGf only. R4 synthesizes an absent htGf from the side's own
          // FT average, so counting it here would manufacture an SH-goals
          // indicator out of a modelled number — fabrication, not evidence.
          if (m.htGfInferred === true) continue;
          const gf = num(m.gf);
          const ht = num(m.htGf);
          if (gf != null && ht != null) {
            sum += Math.max(0, gf - ht);
            n++;
          }
        }
        return n > 0 ? sum / n : null;
      };
      const shH = shAvg(screened.home);
      const shA = shAvg(screened.away);
      if ((shH != null && shH >= 1.5) || (shA != null && shA >= 1.5)) {
        gCount++;
        goalDetail.push(`SH ${Math.max(shH ?? 0, shA ?? 0).toFixed(1)} avg`);
      }
    }
    if (gh) {
      gCount++;
      goalDetail.push("season goals");
    } // baseline score-rate present
    if (gCount > 0) out.goalConfluence = { count: gCount, detail: goalDetail.slice(0, 8) };

    const cornerDetail: string[] = [];
    let cCount = 0;
    const crn = out.corners;
    if (crn?.total != null) {
      if (crn.total >= 9.5) {
        cCount++;
        cornerDetail.push(`total ${crn.total.toFixed(1)}`);
      }
      if (crn.homeFor != null && crn.homeFor >= 5.0) {
        cCount++;
        cornerDetail.push(`home ${crn.homeFor.toFixed(1)}`);
      }
      if (crn.awayFor != null && crn.awayFor >= 5.0) {
        cCount++;
        cornerDetail.push(`away ${crn.awayFor.toFixed(1)}`);
      }
    }
    const rcRaw = st["recentCorners"];
    const rcaRaw = st["recentCornersAgainst"];
    // [2026-09-14 E6 — v3 H-6] C3 TIGHTENED: mere blob PRESENCE (recentCorners
    // exists / squadAverages exists) is NOT corner evidence — the two old
    // presence bonuses are REMOVED. The C3 corroborator is now exactly one
    // of: (a) combined shot volume — SOT+SOF+blocked summed over BOTH sides
    // ≥15 with ALL 6 fields proven (fewer ⇒ the `C3-PARSE` flag rides the
    // detail, never a silent skip); (b) an H2H row with ACTUAL numeric corner
    // fields (a "corner" substring is not evidence). (c) a league
    // corner-baseline row is an analyst-side input the engine does not
    // derive — documented, not fabricated. The rate indicators above
    // (total/home/away means) are unchanged.
    void rcRaw;
    void rcaRaw;
    {
      const pv = st["possessionValue"] as Record<string, unknown> | undefined;
      if (pv?.home || pv?.away) {
        const sideShots = (k: "home" | "away"): { sum: number; present: number } => {
          const d = (pv?.[k] ?? {}) as Record<string, unknown>;
          const sot = num(d.shots_on_target_avg);
          const sof = num(d.shots_off_target_avg);
          const blk = num(d.shots_blocked_avg);
          return {
            sum: (sot ?? 0) + (sof ?? 0) + (blk ?? 0),
            present: [sot, sof, blk].filter((v) => v != null).length,
          };
        };
        const hShots = sideShots("home");
        const aShots = sideShots("away");
        const fieldsProven = hShots.present + aShots.present;
        const shotVolume = hShots.sum + aShots.sum;
        if (fieldsProven === 6 && shotVolume >= 15) {
          cCount++;
          cornerDetail.push(`shot volume ${shotVolume.toFixed(1)} (6 fields)`);
        } else if (fieldsProven < 6) {
          // the flag, not a count — the analyst-side C3-PARSE marker
          cornerDetail.push(`C3-PARSE: ${fieldsProven}/6 shot fields`);
        }
      }
      const h2hObj = st["h2h"] as Record<string, unknown> | undefined;
      const h2hMatches = h2hObj?.matches;
      if (Array.isArray(h2hMatches) && h2hMatches.length > 0) {
        const hasNumericCorners = h2hMatches.some((m) => {
          const r = (m ?? {}) as Record<string, unknown>;
          return (
            num(r.home_corners) != null ||
            num(r.away_corners) != null ||
            num(r.corners) != null ||
            num(r.homeCorners) != null ||
            num(r.awayCorners) != null
          );
        });
        if (hasNumericCorners) {
          cCount++;
          cornerDetail.push("H2H corner stats");
        }
      }
    }
    const saObj = st["squadAverages"] as Record<string, unknown> | undefined;
    void saObj;
    // [E6] emit when ANY indicator counted OR a C3-PARSE flag rides the
    // detail — a partial shot-volume payload is a visible handled state,
    // never a silent skip.
    if (cCount > 0 || cornerDetail.length > 0)
      out.cornerConfluence = { count: cCount, detail: cornerDetail.slice(0, 6) };

    // ── [2026-09-07 — HT seat directive] First-half confluence counter ──────
    // Independent HT indicators, each gated on real scraped values (absent ⇒
    // 0, never fabricated). A fixture with a heavy FH signal must be able to
    // seat its primary in the HT goals market (fh_over05/fh_over15) when the
    // model's ρ-scaled half-grid probability is also strong.
    {
      const fhDetail: string[] = [];
      let fCount = 0;
      const fhH = sc?.home?.fh ?? null;
      const fhA = sc?.away?.fh ?? null;
      // Indicator 1 — FH goal share ≥ 0.55 on either side (scoring_1h_rate).
      // The ~0.45 share is the league norm; ≥ 0.55 is the early-heavy tail.
      if ((fhH != null && fhH >= 0.55) || (fhA != null && fhA >= 0.55)) {
        fCount++;
        fhDetail.push("FH share ≥55%");
      }
      // Indicator 2 — BOTH sides early (fh ≥ 0.45 each): first-half goals
      // don't depend on one team only; this is the BTTS-style HT signal.
      if (fhH != null && fhA != null && fhH >= 0.45 && fhA >= 0.45) {
        fCount++;
        fhDetail.push("FH both ≥45%");
      }
      // Indicator 3 — early-heavy attack: recent FT scoring trend ≥ 2.2 on
      // the SAME side whose FH share ≥ 0.5 (goal volume arriving early).
      if (rg?.home?.scored != null && rg.home.scored >= 2.2 && fhH != null && fhH >= 0.5) {
        fCount++;
        fhDetail.push("home FT×FH");
      } else if (rg?.away?.scored != null && rg.away.scored >= 2.2 && fhA != null && fhA >= 0.5) {
        fCount++;
        fhDetail.push("away FT×FH");
      }
      if (fCount > 0) out.fhConfluence = { count: fCount, detail: fhDetail };
    }

    // ── [2026-09-13 E3-wiring — v3 F-7] SUPPRESSION counter + HT-INEL marker ─
    // The v3 Supp rules (frozen prompt §H, verbatim semantics): any TWO of
    //   both O2.5 ≤ 0.45 · both O3.5 ≤ 0.35 · combined FTS ≥ 1.0 ·
    //   both 1H goals ≤ 0.3/m   (all normalised, A-10 — sc/ou are).
    // Each rule counted once, gated on BOTH sides' real values (an absent
    // field never contributes — fail-open like every other counter).
    {
      const suppDetail: string[] = [];
      let suppCount = 0;
      const hO25 = (ou?.home as Record<string, number> | undefined)?.["over_2_5"];
      const aO25 = (ou?.away as Record<string, number> | undefined)?.["over_2_5"];
      const hO35 = (ou?.home as Record<string, number> | undefined)?.["over_3_5"];
      const aO35 = (ou?.away as Record<string, number> | undefined)?.["over_3_5"];
      if (hO25 != null && aO25 != null && hO25 <= 0.45 && aO25 <= 0.45) {
        suppCount++;
        suppDetail.push("both O2.5 ≤.45");
      }
      if (hO35 != null && aO35 != null && hO35 <= 0.35 && aO35 <= 0.35) {
        suppCount++;
        suppDetail.push("both O3.5 ≤.35");
      }
      if (
        sc?.home?.fts != null &&
        sc?.away?.fts != null &&
        (sc.home.fts as number) + (sc.away.fts as number) >= 1.0
      ) {
        suppCount++;
        suppDetail.push(
          `FTS ${((sc.home.fts as number) + (sc.away.fts as number)).toFixed(2)} ≥1.0`
        );
      }
      if (
        sc?.home?.fh != null &&
        sc?.away?.fh != null &&
        (sc.home.fh as number) <= 0.3 &&
        (sc.away.fh as number) <= 0.3
      ) {
        suppCount++;
        suppDetail.push("both 1H ≤.3");
      }
      if (suppCount > 0) out.suppressionConfluence = { count: suppCount, detail: suppDetail };

      // HT-INEL (v3 H: "HT rates `—` → H = INELIGIBLE (not 0)"): detected on
      // the RAW scoringConceding row — the E1 normaliser correctly yields null
      // for a placeholder 1H rate; this marker preserves WHY it is null. Any
      // side carrying the placeholder makes the HT family ineligible (H2/H3
      // need both sides' rates). Present-but-invalid ≠ absent.
      const scRawInel = st["scoringConceding"] as Record<string, unknown> | undefined;
      const inelSide = (k: "home" | "away"): boolean => {
        const d = (scRawInel?.[k] ?? {}) as Record<string, unknown>;
        const v = d["scoring_1h_rate"];
        return v != null && num(v) == null; // present but not a valid number
      };
      if ((scRawInel?.home || scRawInel?.away) && (inelSide("home") || inelSide("away"))) {
        out.htIneligible = true;
      }
    }

    // Dominant side ("if Home is to Win too") — goals scored differential nets
    // out the home/away sides; H2H win share seals it when the sample is usable.
    let dom: "home" | "away" | null = null;
    const gHome = gh?.home?.avg_scored == null ? null : Number(gh.home.avg_scored);
    const gAway = gh?.away?.avg_scored == null ? null : Number(gh.away.avg_scored);
    if (gHome != null && gAway != null && Math.abs(gHome - gAway) >= 0.35) {
      dom = gHome > gAway ? "home" : "away";
    }
    out.dominantSide = dom as "home" | "away" | null;
  }

  return out;
}

/** True when any computational signal was derived (audit + flags gate). */
export function hasDataSignals(s: DataConsumptionSignals): boolean {
  const keys = Object.keys(s);
  return keys.length > 0 && !(keys.length === 1 && "commentaryFlags" in s);
}
