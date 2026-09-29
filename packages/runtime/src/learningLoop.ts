/** [EP2-12] Step-9 learning-loop log — the compounding asset's row shape.
 *
 *  Every run appends one flat row per SHIPPED board row (full EP2 fields) and
 *  per shadow-DROPPED row (what exists: fixture, league, market, policy tier,
 *  wouldDropReason — the rest null, never synthesised). Closing odds ride as
 *  null until the CLV sweep fills them. Slices (tier × corr-band × source-test
 *  × league family) compute downstream the moment ≥200 rows settle — E6 stays
 *  visibly blocked until then (see checklist); recalibration and E4 veto
 *  calibration are explicitly deferred, never fabricated here.
 *
 *  Pure, synchronous, no I/O. Deterministic: same inputs ⇒ same rows.
 */
import { leagueFamily } from "@oracle/engine";

export interface LearningBoardRow {
  home: string;
  away: string;
  league: string;
  market: string;
  marketType?: string | null;
  bookOdds?: number | null;
  modelProb?: number | null;
  marketFair?: number | null;
  ev?: number | null;
  edge?: number | null;
  tier?: string | null;
  corroborationCount?: number | null;
  corroborationReasons?: string[];
  varianceBand?: string | null;
}

export interface LearningDroppedRow {
  fixture: string;
  league: string;
  market: string;
  policyTier: string | null;
  wouldDropReason: string;
}

export interface LearningRow {
  date: string;
  rowKind: "shipped" | "dropped";
  fixture: string;
  league: string;
  leagueFamily: string;
  market: string;
  marketType: string | null;
  oddsAtPublish: number | null;
  modelProb: number | null;
  devigProb: number | null;
  ev: number | null;
  edgePp: number | null;
  tier: string | null;
  corroborationCount: number | null;
  corroborationReasons: string[];
  varianceBand: string | null;
  wouldDropReason: string | null;
  closingOdds: null;
}

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** Prompt Step-9 corroboration bands: 2, 3, 4, 5, 6+. Null ⇒ unknown. */
export function corrBandOf(n: number | null | undefined): string {
  if (n == null) return "unknown";
  if (n <= 2) return "2";
  if (n === 3) return "3";
  if (n === 4) return "4";
  if (n === 5) return "5";
  return "6+";
}

/** Settlement slice key: tier × corr-band × league family. Source-test
 *  slices fan out over `corroborationReasons` downstream. */
export function sliceKeyOf(
  r: Pick<LearningRow, "tier" | "corroborationCount" | "leagueFamily">
): string {
  return `${r.tier ?? "?"}×${corrBandOf(r.corroborationCount)}×${r.leagueFamily}`;
}

export function buildLearningRows(
  date: string,
  boardRows: readonly LearningBoardRow[],
  dropped: readonly LearningDroppedRow[]
): LearningRow[] {
  const rows: LearningRow[] = boardRows.map((r) => ({
    date,
    rowKind: "shipped",
    fixture: `${r.home} v ${r.away}`,
    league: r.league,
    leagueFamily: leagueFamily(r.league),
    market: r.market,
    marketType: r.marketType ?? null,
    oddsAtPublish: finite(r.bookOdds) ? (r.bookOdds as number) : null,
    modelProb: finite(r.modelProb) ? (r.modelProb as number) : null,
    devigProb: finite(r.marketFair) ? (r.marketFair as number) : null,
    ev: finite(r.ev) ? (r.ev as number) : null,
    edgePp: finite(r.edge) ? (r.edge as number) * 100 : null,
    tier: r.tier ?? null,
    corroborationCount: finite(r.corroborationCount) ? (r.corroborationCount as number) : null,
    corroborationReasons: r.corroborationReasons ? [...r.corroborationReasons] : [],
    varianceBand: r.varianceBand ?? null,
    wouldDropReason: null,
    closingOdds: null,
  }));
  for (const d of dropped) {
    rows.push({
      date,
      rowKind: "dropped",
      fixture: d.fixture,
      league: d.league,
      leagueFamily: leagueFamily(d.league),
      market: d.market,
      marketType: null,
      oddsAtPublish: null,
      modelProb: null,
      devigProb: null,
      ev: null,
      edgePp: null,
      tier: d.policyTier,
      corroborationCount: null,
      corroborationReasons: [],
      varianceBand: null,
      wouldDropReason: d.wouldDropReason,
      closingOdds: null,
    });
  }
  return rows;
}
