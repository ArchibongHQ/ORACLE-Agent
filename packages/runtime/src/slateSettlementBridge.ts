/** S0 settlement-shelf revival — bridge the shipped slate onto AnalysisRecord.
 *
 *  The live pipeline (oracleBetCandidates → runOracleBetMarketSlate) ships
 *  OracleBetCandidate rows but never writes STORAGE_KEYS.analysisRecords, so
 *  resolveDay's settle path reads a frozen shelf and early-returns with zero
 *  settlements (and auto-tighten below it never runs). This module converts
 *  shipped slate rows into minimal, HONEST AnalysisRecords — never invented:
 *  fixture identity verbatim; λ panel verbatim when present (rows WITHOUT a
 *  lambda block are SKIPPED — settle needs a real 1x2 for RPS, and a made-up
 *  triple would poison resolution metrics); 1x2 re-derived from the SAME λ via
 *  the engine's own grid math (buildV3Grid + resultProbs); topPick mapped with
 *  family from marketType + mp = pre-calibration modelProb.
 *
 *  Pure: no I/O, never throws. The caller persists via upsertBulk on
 *  STORAGE_KEYS.analysisRecords keyed by analysisId (idempotent reruns).
 */
import {
  ANALYSIS_SCHEMA_VERSION,
  type AnalysisRecord,
  buildV3Grid,
  type EVMarket,
  leagueFamily,
  type MarketFamily,
  resultProbs,
} from "@oracle/engine";

/** Tier-1 leagues with Pinnacle coverage — mirrors CLV_ELIGIBLE_LEAGUES. */
const CLV_LEAGUES = new Set([
  "Premier League",
  "La Liga",
  "Bundesliga",
  "Serie A",
  "Ligue 1",
  "Champions League",
  "Europa League",
  "FIFA World Cup",
]);

/** Minimal shipped-row shape — the fields the bridge actually reads. */
export interface ShippedSlateRow {
  home: string;
  away: string;
  league: string;
  kickoffUtc: string;
  market: string;
  marketType: string;
  bookOdds: number;
  modelProb: number;
  preCalibrationProb?: number;
  ev?: number;
  lambda?: { lH: number; lA: number; rho: number } | null;
  /** [EP2-12] Learning-loop fields — stamped into `ep2Learning` when present,
   *  absent on pre-EP2-12 callers (the block is simply omitted). */
  tier?: string | null;
  corroborationCount?: number | null;
  corroborationReasons?: string[];
  varianceBand?: string | null;
  marketFair?: number | null;
  edge?: number | null;
  /** [BTB §4.8 pivot] The Under market label this shipped AH row was pivoted
   *  from. Carried by delivered-board rows (Python stamps `pivotedFrom`; TS
   *  candidates carry `OracleBetCandidate.pivotedFrom`) and forwarded onto the
   *  top pick so the settled ledger row feeds the S6 pivot count. */
  pivotedFrom?: string | null;
}

/** [2026-10-24 SOT split] The settle family for shots ON TARGET.
 *
 *  `sot_*` (catalogue id 900393, lines 3.5–13.5) is a DIFFERENT quantity from
 *  `shots_*` (total shots, id 900394, lines 19.5–30.5): a 7.5 line on shots on
 *  target is an ordinary fixture, the same line on total shots is impossible.
 *  So `sot_*` must never be aliased onto the engine's `"shots"` family — that
 *  conflation is precisely the defect the 2026-10-24 split exists to kill, and
 *  a mislabelled row is a row that gets compared against the wrong rungs.
 *
 *  The engine's `MarketFamily` union (`packages/engine/src/markets/index.ts`,
 *  engine-owned, outside this package) has no member for it yet. That is safe
 *  by construction rather than by hope: `settlePick`'s switch
 *  (calibrationFeed.ts:73) has no `shots_on_target` arm, so it takes `default`
 *  and returns null — the pick is SKIPPED and COUNTED per family
 *  (`appendResolvedToLedger`'s `byFamily`), never graded off the goal score.
 *  That is the only honest answer until a settlement source carries real SOT
 *  counts, and it beats what the old code did: drop the whole row, and with it
 *  the fixture's λ panel + 1x2 triple (the whole reason this bridge exists).
 *  When the engine adds the member, `asEngineFamily` below is a no-op widening
 *  and should be deleted. */
export const SOT_FAMILY = "shots_on_target" as const;

/** Everything this bridge can stamp on `EVMarket.family`: the engine's union
 *  plus the one count family the union does not name yet (see SOT_FAMILY). */
export type BridgeMarketFamily = MarketFamily | typeof SOT_FAMILY;

/** The ONE place a bridge family is narrowed onto the engine's typed field.
 *  No family can reach a settle arm it does not belong to: an arm the settle
 *  path does not know is `settlePick`'s `default` (skip + count), never a
 *  goal-score rule. */
function asEngineFamily(family: BridgeMarketFamily): MarketFamily {
  return family as MarketFamily;
}

/** marketType → settle family. Unsettleable-from-FT-score ⇒ still mapped so
 *  the skip is COUNTED per family (corners/cards/AH/half), never silent. */
const MARKET_TYPE_FAMILY: Record<string, MarketFamily> = {
  over05: "goals_ou",
  over15: "goals_ou",
  over175: "goals_ou",
  over20: "goals_ou",
  over225: "goals_ou",
  over25: "goals_ou",
  over275: "goals_ou",
  over30: "goals_ou",
  over325: "goals_ou",
  over35: "goals_ou",
  over40: "goals_ou",
  over45: "goals_ou",
  team_home_over05: "team_total",
  team_home_over15: "team_total",
  team_away_over05: "team_total",
  team_away_over15: "team_total",
  btts_yes: "btts",
  btts_no: "btts",
  dc_1x: "double_chance",
  dc_12: "double_chance",
  dc_x2: "double_chance",
  dnb_home: "dnb",
  dnb_away: "dnb",
  match_result: "match_result",
};

export function familyFor(marketType: string): BridgeMarketFamily | null {
  const direct = MARKET_TYPE_FAMILY[marketType];
  if (direct) return direct;
  const m = marketType.toLowerCase();
  // ── Physical COUNT ladders run FIRST, ahead of the generic Under rule ──────
  // These lines count shots / shots on target / corners / cards — never goals —
  // and their Under legs are spelled `*_under_*`. The goal-total rule below
  // matches any string containing `_under`, so under the old ordering a
  // `sot_under_7_5`, `shots_under_19_5`, `corners_under_9_5` or
  // `cards_under_2_5` row came back as `goals_ou` and `settlePick` graded it
  // against the FINAL SCORE: "Under 7.5" then wins every ordinary match. Each
  // count ladder therefore resolves to its own family (all of which refuse to
  // settle from a 1x2 score), never to the goal-total rule.
  if (m.startsWith("sot_")) return SOT_FAMILY;
  // A pre-split `shots_*` line in the 4.5–13.5 range (that name family is gone
  // from the contract as of 2026-10-24; those lines are `sot_*` now) still
  // lands here and resolves to `"shots"`, which refuses to settle — so a stale
  // persisted row can be counted, but can never be graded off a goal total.
  if (m.startsWith("shots_")) return "shots";
  if (m.startsWith("corners_")) return "corners";
  if (m.startsWith("cards_")) return "cards";
  if (m.startsWith("under") || m.includes("_under")) return "goals_ou";
  if (m.startsWith("ah_")) return "asian_handicap";
  if (m.startsWith("fh_") || m.startsWith("sh_")) return "half";
  if (m.startsWith("team_")) return "team_total";
  if (m.startsWith("dc")) return "double_chance";
  if (m.startsWith("dnb")) return "dnb";
  return null;
}

function finite(n: unknown): n is number {
  return typeof n === "number" && Number.isFinite(n);
}

function slug(s: string): string {
  return s
    .toLowerCase()
    .replace(/\s+/g, "_")
    .replace(/[^a-z0-9_]/g, "");
}

/** Same formula as batch/index.ts makeFixtureId — the resolve join key. */
export function slateFixtureId(home: string, away: string, kickoffUtc: string): string {
  return `${slug(home)}_vs_${slug(away)}_${kickoffUtc.replace(/\D/g, "").slice(0, 12)}`;
}

export interface SlateBridgeResult {
  records: AnalysisRecord[];
  skippedNoLambda: number;
  skippedNoFamily: number;
}

export function slateRowsToAnalysisRecords(
  rows: ShippedSlateRow[],
  date: string,
  analysedAt?: string
): SlateBridgeResult {
  const records: AnalysisRecord[] = [];
  let skippedNoLambda = 0;
  let skippedNoFamily = 0;
  const now = analysedAt ?? new Date().toISOString();
  for (const row of rows) {
    const lam = row.lambda;
    if (!lam || !finite(lam.lH) || !finite(lam.lA) || !finite(lam.rho)) {
      skippedNoLambda++;
      continue;
    }
    const family = familyFor(row.marketType);
    if (!family) {
      skippedNoFamily++;
      continue;
    }
    if (!finite(row.modelProb) || row.modelProb <= 0 || row.modelProb >= 1) {
      skippedNoLambda++;
      continue;
    }
    if (!finite(row.bookOdds) || row.bookOdds <= 1) {
      skippedNoLambda++;
      continue;
    }
    const fixtureId = slateFixtureId(row.home, row.away, row.kickoffUtc);
    const rp = resultProbs(buildV3Grid(lam.lH, lam.lA, lam.rho));
    const mp =
      finite(row.preCalibrationProb) && row.preCalibrationProb > 0 && row.preCalibrationProb < 1
        ? row.preCalibrationProb
        : row.modelProb;
    const ip = 1 / row.bookOdds;
    const topPick: EVMarket = {
      cat: row.market,
      label: row.market,
      market: family as EVMarket["market"],
      side: row.market,
      family: asEngineFamily(family),
      mp,
      modelProb: mp,
      ip,
      rawEdge: mp - ip,
      ev: finite(row.ev) ? (row.ev as number) : mp * row.bookOdds - 1,
      odds: row.bookOdds,
      stake: 0,
      stakeAmt: 0,
      rankingScore: 0,
      varianceMod: 1,
      ...(row.pivotedFrom ? { pivotedFrom: row.pivotedFrom } : {}),
    };
    records.push({
      analysisId: `${fixtureId}:ORACLE_SLATE:calib_${date}`,
      runId: `slate_${date}`,
      schemaVersion: ANALYSIS_SCHEMA_VERSION,
      calibrationSnapshotId: `calib_${date}`,
      fixtureId,
      home: row.home,
      away: row.away,
      league: row.league,
      kickoff: row.kickoffUtc,
      lambdaH: lam.lH,
      lambdaA: lam.lA,
      probabilities: { home: rp.pHome, draw: rp.pDraw, away: rp.pAway },
      regime: "SLATE",
      rankingMode: "CONFIDENCE_WEIGHTED",
      liquidityTag: CLV_LEAGUES.has(row.league) ? "CLV_ELIGIBLE" : "CALIBRATION_ONLY",
      evMarkets: [topPick],
      llmPick: null,
      deterministicTopPick: topPick,
      decisionReplay: null,
      frozenOddsAtAnalysis: null,
      analysedAt: now,
      // [EP2-12] Learning-loop block — present only when the caller stamps
      // EP2 fields; pre-EP2-12 rows omit it (old readers unaffected).
      ...(row.tier != null ||
      row.corroborationCount != null ||
      row.varianceBand != null ||
      row.marketFair != null
        ? {
            ep2Learning: {
              rowKind: "shipped" as const,
              ...(row.tier != null ? { tier: row.tier } : {}),
              ...(row.corroborationCount != null
                ? { corroborationCount: row.corroborationCount }
                : {}),
              ...(row.corroborationReasons
                ? { corroborationReasons: [...row.corroborationReasons] }
                : {}),
              ...(row.varianceBand != null ? { varianceBand: row.varianceBand } : {}),
              ...(finite(row.marketFair) ? { devigProb: row.marketFair as number } : {}),
              ...(finite(row.edge) ? { edgePp: (row.edge as number) * 100 } : {}),
              oddsAtPublish: row.bookOdds,
              leagueFamily: leagueFamily(row.league),
              closingOdds: null,
            },
          }
        : {}),
    });
  }
  return { records, skippedNoLambda, skippedNoFamily };
}
