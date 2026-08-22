/** BTB §26 — Absolute Selection Rule (audit 2026-08, docs/audit/AUDIT_REPORT_2026-08.md §5).
 *
 *  The Beat The Bookies core objective requires every analysis to conclude with a consolidated
 *  absolute-selection block: BEST BET, BEST ALTERNATIVE (different market family), BEST ASIAN
 *  HANDICAP, BEST ASIAN TOTAL, BEST GEM, AVOID (the tempting-by-probability value trap), and an
 *  explicit NO BET verdict when nothing qualifies. ORACLE already reduces each fixture to its
 *  single best surviving selection (§4.3) and ranks a slate-wide TOP-5, but no deterministic
 *  builder produced the full seven-slot block — this module closes that gap.
 *
 *  Pure, synchronous, no I/O. Structural typing: accepts any row carrying the fields below, so it
 *  consumes OracleBetCandidate rows (via `toAbsoluteSelectionRows`) or any future candidate shape
 *  without importing engine internals.
 *
 *  Doctrine encoded (BTB §27): probability is NOT value — ranking is by risk-adjusted EV, never
 *  by model probability. AVOID is precisely the highest-probability row that FAILS the value test.
 */

/** Minimal structural row the builder reads. `family` classifies the market group so the
 *  BEST_ALTERNATIVE "different family" rule and the AH/Asian-total slots can be resolved. */
export interface AbsoluteSelectionRow {
  /** Stable identifier, e.g. `${home}|${away}|${market}`. */
  id: string;
  /** Canonical market label, e.g. "AH Away +0.5", "Under 2.5". */
  label: string;
  /** Market family — see `familyOfMarketType` for the canonical mapping. */
  family: string;
  modelProb: number;
  odds: number;
  /** Risk-adjusted expected value as a fraction (0.08 = +8%). */
  ev: number;
  /** Data Quality Score 0–100 (BTB §5). */
  dqs: number;
  /** GEM flag from the mispricing detector (BTB §13/§30). */
  gem?: boolean;
  /** Gate outcome — rows that failed their gate are never selectable. */
  gatePass?: boolean;
}

export interface AbsoluteSelectionSlot {
  row: AbsoluteSelectionRow;
  /** BTB §32-J style human-readable justification. */
  reason: string;
}

export interface AbsoluteSelection {
  bestBet: AbsoluteSelectionSlot | null;
  bestAlternative: AbsoluteSelectionSlot | null;
  bestAsianHandicap: AbsoluteSelectionSlot | null;
  bestAsianTotal: AbsoluteSelectionSlot | null;
  bestGem: AbsoluteSelectionSlot | null;
  avoid: AbsoluteSelectionSlot | null;
  /** True when NO row cleared the value floor — the whole block collapses to NO BET (BTB §31). */
  noBet: boolean;
  verdict: string;
}

export interface AbsoluteSelectionOptions {
  /** Minimum risk-adjusted EV for a row to qualify (default 0 — BTB: positive EV required). */
  minEv?: number;
  /** Minimum DQS for a row to qualify (default 0 — callers may raise for thin-data slates). */
  minDqs?: number;
}

/** Map a v3 `MarketType` (or legacy family string) to a canonical market family. */
export function familyOfMarketType(mt: string): string {
  if (mt.startsWith("ah_")) return "asian-handicap";
  if (mt.startsWith("asian_total") || mt.startsWith("asian-total")) return "asian-total";
  if (mt.startsWith("btts")) return "btts";
  if (mt.startsWith("team_") && mt.includes("over")) return "team-total";
  if (mt.startsWith("over") || mt.startsWith("under")) return "goals-ou";
  if (
    mt.startsWith("htft") ||
    mt.includes("either_half") ||
    mt.includes("to_qualify") ||
    mt.includes("or_over")
  )
    return "derivative";
  if (mt.startsWith("dnb")) return "dnb";
  if (mt.startsWith("dc_")) return "double-chance";
  if (mt === "match_result" || mt === "1x2") return "result";
  return "other";
}

/** Adapt v3 `OracleBetCandidate`-shaped rows (structural subset) into builder rows. */
export function toAbsoluteSelectionRows(
  candidates: Array<{
    home: string;
    away: string;
    market: string;
    marketType: string;
    modelProb: number;
    bookOdds: number;
    ev: number;
    dqs: number;
    gem: boolean;
    gatePass: boolean;
  }>
): AbsoluteSelectionRow[] {
  return candidates.map((c) => ({
    id: `${c.home}|${c.away}|${c.market}`,
    label: c.market,
    family: familyOfMarketType(c.marketType),
    modelProb: c.modelProb,
    odds: c.bookOdds,
    ev: c.ev,
    dqs: c.dqs,
    gem: c.gem,
    gatePass: c.gatePass,
  }));
}

/** Rank key: risk-adjusted EV first (BTB §25/§27), then data quality, then model probability —
 *  deterministic total order so equal-EV ties never flip between runs. */
function rankKey(r: AbsoluteSelectionRow): [number, number, number] {
  return [r.ev, r.dqs, r.modelProb];
}

function better(a: AbsoluteSelectionRow, b: AbsoluteSelectionRow): boolean {
  const ka = rankKey(a);
  const kb = rankKey(b);
  if (ka[0] !== kb[0]) return ka[0] > kb[0];
  if (ka[1] !== kb[1]) return ka[1] > kb[1];
  return ka[2] > kb[2];
}

function pickBest(rows: AbsoluteSelectionRow[]): AbsoluteSelectionRow | null {
  let best: AbsoluteSelectionRow | null = null;
  for (const r of rows) if (!best || better(r, best)) best = r;
  return best;
}

function slot(row: AbsoluteSelectionRow | null, reason: string): AbsoluteSelectionSlot | null {
  return row ? { row, reason } : null;
}

/**
 * Build the BTB §26 absolute-selection block from a fixture's (or slate's) candidate rows.
 *
 * - Qualification: `ev > minEv` (strictly positive by default), `dqs >= minDqs`, and
 *   `gatePass !== false`. A row that failed its gate can never be selected (BTB §3/§31).
 * - BEST BET: highest risk-adjusted EV among qualifying rows.
 * - BEST ALTERNATIVE: best qualifying row from a DIFFERENT family than BEST BET (BTB §26:
 *   "preferably from a different market or with better downside protection").
 * - BEST ASIAN HANDICAP / BEST ASIAN TOTAL: best qualifying row in that family (null when the
 *   fixture has none — never fabricated, BTB §24).
 * - BEST GEM: best qualifying row flagged by the mispricing detector (BTB §30 validation is the
 *   detector's job; this slot only surfaces detector-approved gems).
 * - AVOID: among NON-qualifying rows, the one with the highest model probability — the classic
 *   "looks attractive by raw probability but fails the value test" trap (BTB §27/§32-H).
 * - NO BET: no qualifying rows at all (BTB §31).
 */
export function buildAbsoluteSelection(
  rows: AbsoluteSelectionRow[],
  opts: AbsoluteSelectionOptions = {}
): AbsoluteSelection {
  const minEv = opts.minEv ?? 0;
  const minDqs = opts.minDqs ?? 0;

  const qualifying = rows.filter((r) => r.ev > minEv && r.dqs >= minDqs && r.gatePass !== false);
  const rejected = rows.filter((r) => !qualifying.includes(r));

  const bestBetRow = pickBest(qualifying);
  const bestBet = slot(
    bestBetRow,
    bestBetRow
      ? `Strongest risk-adjusted value: EV ${(bestBetRow.ev * 100).toFixed(1)}% at ${bestBetRow.odds.toFixed(2)} (model ${(bestBetRow.modelProb * 100).toFixed(1)}%, fair ${(bestBetRow.odds > 0 ? 1 / bestBetRow.odds : 0).toFixed(2)}), DQS ${bestBetRow.dqs}.`
      : ""
  );

  const altPool = qualifying.filter(
    (r) =>
      r.id !== (bestBetRow?.id ?? "") && (bestBetRow === null || r.family !== bestBetRow.family)
  );
  const altRow = pickBest(altPool);
  const bestAlternative = slot(
    altRow,
    altRow
      ? `Next-best opportunity from a different market family (${altRow.family}): EV ${(altRow.ev * 100).toFixed(1)}% at ${altRow.odds.toFixed(2)}, DQS ${altRow.dqs}.`
      : ""
  );

  const ahRow = pickBest(qualifying.filter((r) => r.family === "asian-handicap"));
  const bestAsianHandicap = slot(
    ahRow,
    ahRow
      ? `Strongest Asian Handicap angle: ${ahRow.label} — EV ${(ahRow.ev * 100).toFixed(1)}% at ${ahRow.odds.toFixed(2)} (draw-protection priced in).`
      : ""
  );

  const atRow = pickBest(qualifying.filter((r) => r.family === "asian-total"));
  const bestAsianTotal = slot(
    atRow,
    atRow
      ? `Strongest Asian Total angle: ${atRow.label} — EV ${(atRow.ev * 100).toFixed(1)}% at ${atRow.odds.toFixed(2)} (quarter-line protection priced in).`
      : ""
  );

  const gemRow = pickBest(qualifying.filter((r) => r.gem === true));
  const bestGem = slot(
    gemRow,
    gemRow
      ? `Non-obvious mispricing: ${gemRow.label} — EV ${(gemRow.ev * 100).toFixed(1)}% at ${gemRow.odds.toFixed(2)}, supported by regime agreement and DQS ${gemRow.dqs}.`
      : ""
  );

  // AVOID: the most tempting failure — highest model probability among rows that did NOT
  // qualify (negative/insufficient EV, failed gate, or below the DQS floor).
  const avoidRow = pickBest(rejected.map((r) => ({ ...r, ev: r.modelProb })));
  const avoid = slot(
    avoidRow,
    avoidRow
      ? `Tempting by probability but fails the value test: ${avoidRow.label} at ${avoidRow.modelProb ? (avoidRow.modelProb * 100).toFixed(1) : "?"}% model probability — EV ${(avoidRow.ev * 100).toFixed(1)}%${avoidRow.gatePass === false ? ", failed its gate" : ""}${avoidRow.dqs < minDqs ? `, DQS ${avoidRow.dqs} below floor ${minDqs}` : ""}.`
      : ""
  );

  const noBet = qualifying.length === 0;
  const verdict = noBet
    ? "NO BET — no market meets the evidence/EV threshold (BTB §31)."
    : `BEST BET: ${bestBetRow!.label} @ ${bestBetRow!.odds.toFixed(2)} (EV +${(bestBetRow!.ev * 100).toFixed(1)}%).`;

  return {
    bestBet,
    bestAlternative,
    bestAsianHandicap,
    bestAsianTotal,
    bestGem,
    avoid,
    noBet,
    verdict,
  };
}
