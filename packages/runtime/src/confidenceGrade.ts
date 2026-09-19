/** [2026-09-14 E7+E9 — v3 X + H-7] Confidence grading + Strength Index.
 *
 *  v3 X (frozen prompt): every boarded row carries a COMPUTED grade —
 *    A = family ≥5 indicators; ALL scoring rows n≥3; T1; price within ~10%
 *        of the tally-implied fair; zero suppression conflicts; no negative
 *        H-7 modifiers → full tier stake (max 1.5%).
 *    B = family 4–5 indicators; n≥2 rows or one soft flag; T1/T2/T3 → tier stake.
 *    C = family at bar exactly; any n=1 row; GATE_VETOED; family-fallback
 *        descent; or a negative H-7 modifier → ≤0.5% (corner rows ≤0.25%).
 *  H-7 (frozen prompt §7): mined-but-unused rows adjust the row's confidence
 *  grade, never the indicator counts — a NEGATIVE modifier (key player out,
 *  pivot-value failure) caps the row at C.
 *  B-6/X: the Strength Index is the best-first re-sorted list so ranking and
 *  section order are both explicit (grade ⇒ count desc ⇒ stake desc ⇒ price
 *  asc among identical families).
 *
 *  E4 reconcile: the grade's stake binding is applied as min(grade-bound,
 *  row stake) — an E4-thin row can never be upgraded by its grade.
 *  DISPLAY/REPORT-ONLY this slice (B2 shadow): grades ride the artifact;
 *  the engine's own stakePct is untouched.
 *
 *  Pure + deterministic + never throws. */

export type ConfidenceGrade = "A" | "B" | "C";

export interface GradeRowInput {
  /** The seated family's verified indicator count (the tally count). */
  indicatorCount: number;
  /** Scoring-row sample depth per side (E1 scoringN); null = no row. */
  nHome: number | null;
  nAway: number | null;
  /** Engine conviction tier letter A–E (A/B ⇒ T1/T2, C ⇒ T3, D/E below). */
  tier: string;
  /** Negative H-7 modifier reason (e.g. a pivotValueFail) — caps at C. */
  negativeModifier?: string | null;
  /** True when the row shipped via a ladder DESCENT (not the first rung). */
  descent?: boolean;
  /** Price-vs-fair divergence as a fraction (|price − fair| / fair, fair =
   *  1/modelProb); null when the fair is uncomputable. */
  priceVsFair: number | null;
  /** Corner-family rows always bind ≤0.25% (v3 X). */
  isCorners: boolean;
}

/** [2026-09-19 tally-supremacy — Phase 5 wiring] The per-candidate weighted
 *  tally (engine marketTally.ts) ships a WEIGHTED score (empirical-Bayes
 *  shrink-weighted indicators). gradeRow keys on an integer indicator count —
 *  convert: each full 1.0 of weight = one verified indicator, a remainder
 *  ≥0.5 rounds up, and ANY stamped score counts as at least one indicator
 *  (matches the slate's tallyBar: a boarded candidate always has score ≥1). */
export function tallyScoreToCount(score: number | null | undefined): number {
  if (score == null || !Number.isFinite(score)) return 0;
  return Math.max(1, Math.round(score));
}

/** One computed answer for "what is best?" — grade, never narrated. */
export function gradeRow(input: GradeRowInput): ConfidenceGrade {
  // E7 — a negative H-7 modifier caps at C regardless of count.
  if (input.negativeModifier != null) return "C";
  // v3 X — descent rows, n=1 rows, at-bar families and corner rows are C.
  if (input.descent === true) return "C";
  const nValues = [input.nHome, input.nAway].filter((n): n is number => n != null);
  if (nValues.some((n) => n === 1)) return "C";
  const minN = nValues.length > 0 ? Math.min(...nValues) : null; // null = rows absent (fail-open, not thin)
  if (input.isCorners) return "C"; // corner/min rows always ≤0.25% (grade C)
  if (input.indicatorCount >= 5) {
    if (
      (minN == null || minN >= 3) &&
      (input.tier === "A" || input.tier === "B") &&
      (input.priceVsFair == null || input.priceVsFair <= 0.1)
    ) {
      return "A";
    }
    return "B";
  }
  if (input.indicatorCount >= 4 && (minN == null || minN >= 2)) {
    return input.tier === "D" || input.tier === "E" ? "C" : "B";
  }
  // family at bar exactly (≤3 indicators) — C
  return "C";
}

/** v3 X stake binding: A ⇒ full tier (max 1.5%), B ⇒ tier stake, C ⇒ ≤0.5%
 *  (corners ≤0.25%). Applied as min(grade-bound, row stake) — an E4-thin row
 *  can never be upgraded by its grade. */
export function bindStakeGrade(
  grade: ConfidenceGrade,
  stakePct: number | undefined,
  isCorners: boolean
): number {
  const cap = grade === "A" ? 1.5 : grade === "C" ? (isCorners ? 0.25 : 0.5) : 2;
  // NOTE: stakePct here is already in PERCENT of bankroll (0.58 = 0.58%) —
  // round to 2dp; the engine's fraction→percent conversion is upstream.
  const stake = stakePct ?? 0;
  return Math.round(Math.min(cap, stake) * 100) / 100;
}

/** The graded row the Strength Index sorts (structural, engine-agnostic). */
export interface StrengthRow {
  home: string;
  away: string;
  market: string;
  grade: ConfidenceGrade;
  indicatorCount: number;
  stakePct: number | undefined;
  bookOdds: number;
}

/** v3 X / B-6: best-first re-sort — grade (A best) ⇒ count desc ⇒ stake desc
 *  ⇒ price asc among identical families. Deterministic, never mutates. */
export function strengthIndex(rows: StrengthRow[]): StrengthRow[] {
  const rank = (g: ConfidenceGrade): number => (g === "A" ? 0 : g === "B" ? 1 : 2);
  return [...rows].sort((a, b) => {
    const g = rank(a.grade) - rank(b.grade);
    if (g !== 0) return g;
    const c = (b.indicatorCount ?? 0) - (a.indicatorCount ?? 0);
    if (c !== 0) return c;
    const s = (b.stakePct ?? 0) - (a.stakePct ?? 0);
    if (s !== 0) return s;
    return (a.bookOdds ?? 0) - (b.bookOdds ?? 0);
  });
}
