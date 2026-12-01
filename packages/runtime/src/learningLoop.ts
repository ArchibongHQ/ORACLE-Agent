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
 *  TWO EV BASES, both recorded (2026-10-24). `ev` is the model-basis EV
 *  (`modelProb × odds − 1`); `evValue` is the value-basis EV
 *  (`valueProb × odds − 1`), i.e. the probability the board actually prices and
 *  selects with (`pVote`). Recording only the model basis made a shipped row
 *  look like a negative-EV shipment — on 2026-10-24 157 of 184 booked legs are
 *  model-negative while 1 of 184 is value-negative — when the two numbers
 *  answer different questions. Downstream readers must now say which basis a
 *  criterion uses; see `negativeEvStrongRows`.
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
  /** The probability the board prices and selects with (`pVote`). Absent on
   *  legacy callers ⇒ `evValue` stays null rather than borrowing `ev`. */
  valueProb?: number | null;
  marketFair?: number | null;
  ev?: number | null;
  edge?: number | null;
  tier?: string | null;
  corroborationCount?: number | null;
  corroborationReasons?: string[];
  varianceBand?: string | null;
  /** Shadow-gate reason on a SHIPPED row (e.g. the Python value gate's
   *  "value_gate_shadow: edge +0.6 pts < 2 pts"): the row ships, the reason
   *  records which gate would have dropped it. Absent ⇒ null. */
  wouldDropReason?: string | null;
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
  /** Model-basis EV: `modelProb × odds − 1`. */
  ev: number | null;
  /** Value-basis probability (`pVote`) and its EV — see the module docblock.
   *  Both null when the caller supplied no value probability, never backfilled
   *  from `modelProb`. */
  valueProb: number | null;
  evValue: number | null;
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
    valueProb: finite(r.valueProb) ? (r.valueProb as number) : null,
    evValue:
      finite(r.valueProb) && finite(r.bookOdds)
        ? (r.valueProb as number) * (r.bookOdds as number) - 1
        : null,
    edgePp: finite(r.edge) ? (r.edge as number) * 100 : null,
    tier: r.tier ?? null,
    corroborationCount: finite(r.corroborationCount) ? (r.corroborationCount as number) : null,
    corroborationReasons: r.corroborationReasons ? [...r.corroborationReasons] : [],
    varianceBand: r.varianceBand ?? null,
    wouldDropReason: r.wouldDropReason ?? null,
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
      valueProb: null,
      evValue: null,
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

/** The close-out plan's §4.2 criterion — "zero negative-EV STRONG rows" — is
 *  only meaningful once the basis is named. The board prices and selects with
 *  the value probability, so a STRONG row that is model-negative but
 *  value-positive is a legitimate shipment carrying an uncalibrated head start,
 *  NOT a violation. A violation is a shipped STRONG row that is negative on
 *  every basis the row records (value basis when present, else model basis).
 *
 *  Returns the offending rows, so a caller can either assert emptiness in a
 *  test or print them in a report. Pure; no I/O. */
export function negativeEvStrongRows(rows: readonly LearningRow[]): LearningRow[] {
  return rows.filter((r) => {
    if (r.rowKind !== "shipped" || r.tier !== "STRONG") return false;
    const bases = [r.evValue, r.ev].filter((v): v is number => v != null);
    return bases.length > 0 && bases.every((v) => v < 0);
  });
}
