/** [EP2-11] Governance panel census — Step 10.4/10.5 as computed data.
 *
 *  One consolidated object the card quotes verbatim: coverage (computed, never
 *  typed), the quarantine list, the outlier screen's rank-effect, price-
 *  integrity results, harness verdicts, the candidate funnel, and the
 *  unavailability lines. Plus the three static honesty statements (rounding
 *  precision, combo independence assumption, page-vs-engine anti-drift).
 *
 *  Rank-effect honesty note: a full counterfactual re-rank without the MD
 *  screen is NOT claimed. What IS computed is the overlap: every boarded row
 *  whose fixture the ≥8/≥12 screen touched (excluded boxes or HT inference),
 *  listed with the touch counts — the effect is reported, never hidden.
 *
 *  Pure, synchronous, no I/O. Deterministic: same inputs ⇒ same census.
 */

export interface GovernanceQuarantineRow {
  rowId: string;
  reasons: string[];
}

export interface GovernanceAffectedRow {
  fixture: string;
  market: string;
  excluded: number;
  htInferred: number;
}

export interface Governance {
  coverage: {
    sidecar: number;
    reported: number;
    analyzed: number;
    skipped: number;
    byStatus: Record<string, number>;
  };
  quarantine: { enforced: boolean; count: number; rows: GovernanceQuarantineRow[] };
  outlierRankEffect: {
    screened: number;
    excluded: number;
    flaggedOnly: number;
    allLost: number;
    affectedBoardedRows: GovernanceAffectedRow[];
  };
  priceIntegrity: { mode: string; checked: number; matched: number; mismatched: number } | null;
  harness: {
    mode: string;
    verdict: string;
    v1: string;
    vPi: string;
    vDiv: string;
    vNull: string;
    v3: string;
  } | null;
  funnel: {
    enumerated: number;
    pricedEligible: number;
    viableDeduped: number;
    shipped: number;
  } | null;
  combosOnBoard: number;
  unavailability: string[];
  statements: { precision: string; independence: string; antiDrift: string };
}

export const GOVERNANCE_PRECISION =
  "Round only at display: every number on this card is rounded by the renderer alone; " +
  "the engine computes at full precision.";

export const GOVERNANCE_INDEPENDENCE =
  "Combo legs are priced as the product of de-vigged leg probabilities — the model " +
  "assumes leg independence, stated here, not hidden.";

export const GOVERNANCE_ANTIDRIFT =
  "The page's own boards, flags, DQS labels and best-bet tags are cross-reference only — " +
  "they never enter pricing inputs; disagreements surface as findings, never as adjustments.";

interface BoardRowLike {
  home: string;
  away: string;
  market: string;
  occamPenalty?: number | null;
}

interface MdFixtureLike {
  key: string;
  fixture: string;
  excluded: number;
  htInferred: number;
  allLost: boolean;
}

export function buildGovernance(input: {
  sidecarEvents: number;
  fixturesAnalyzed: number;
  /** One engine report per scraped fixture (incl. vetoed/insufficient rows) —
   *  the "zero skipped" denominator. skipped = sidecar − reported. */
  fixtureReports: Array<{ status?: string | null }>;
  mdScreenCensus?: {
    fixturesScreened: number;
    excluded: number;
    flaggedOnly: number;
    htInferred: number;
    allLost: number;
    fixtures: MdFixtureLike[];
  } | null;
  boardRows: readonly BoardRowLike[];
  harness?: {
    mode: string;
    verdict: string;
    v1: { sampled: number; matched: number; skipped: number };
    vPi: { status: string; matched: number; mismatched: number; skipped: number };
    vDiv: { status: string; groupsChecked: number };
    vNull: { status: string; tailGuardedOnBoard: number };
    v3: string;
    quarantine: Array<{ rowId?: string; id?: string; reasons?: string[]; codes?: string[] }>;
    quarantineEnforced: boolean;
  } | null;
  priceIntegrityCensus?: {
    mode: string;
    candidateLegsChecked?: number;
    matched?: number;
    mismatched?: number;
  } | null;
  candidateCensus?: {
    enumerated: number;
    pricedEligible: number;
    viableDeduped: number;
    shipped: number;
  } | null;
  webGateStatus?: string;
  deviationRiskCount?: number;
  consensusZeroed?: number;
  nullMapCensus?: {
    noGoalsSourceCount?: number;
    missingByField?: Record<string, number>;
  } | null;
  playerPropsAbsent?: boolean;
  tailGuardedRows?: number;
}): Governance {
  // Coverage, honestly: every sidecar payload must own exactly one engine
  // report carrying a named status (ANALYZED / GATE_VETOED / INSUFFICIENT_DATA
  // / SKIPPED_STARTED). Vetoed fixtures are EXPLAINED, not skipped — only a
  // payload with no report at all counts as skipped (zero tolerated).
  const byStatus: Record<string, number> = {};
  for (const fr of input.fixtureReports) {
    const s = fr.status ?? "UNKNOWN";
    byStatus[s] = (byStatus[s] ?? 0) + 1;
  }
  const reported = input.fixtureReports.length;
  const skipped = Math.max(0, input.sidecarEvents - reported);

  // Rank-effect overlap: boarded rows on fixtures the screen touched.
  const touched = new Map<string, MdFixtureLike>();
  for (const f of input.mdScreenCensus?.fixtures ?? []) {
    if (f.excluded > 0 || f.htInferred > 0 || f.allLost) touched.set(f.fixture, f);
  }
  const affectedBoardedRows: GovernanceAffectedRow[] = [];
  for (const r of input.boardRows) {
    const name = `${r.home} v ${r.away}`;
    const t = touched.get(name);
    if (t) {
      affectedBoardedRows.push({
        fixture: name,
        market: r.market,
        excluded: t.excluded,
        htInferred: t.htInferred,
      });
    }
  }

  const h = input.harness;
  const quar = (h?.quarantine ?? []).slice(0, 20).map((q) => ({
    rowId: q.rowId ?? q.id ?? "unknown-row",
    reasons: q.reasons ?? q.codes ?? [],
  }));

  const pi = input.priceIntegrityCensus;
  const unavailability: string[] = [];
  if (input.webGateStatus === "BLOCKED") {
    // The exact zeroed count lives inside the engine run; the pipeline does
    // not re-derive it — the line states the scope honestly either way.
    const scope =
      input.consensusZeroed != null
        ? `consensus zeroed on ${input.consensusZeroed} row(s)`
        : `consensus zeroed across the viable pool`;
    unavailability.push(
      `unified-platform consensus unavailable (web-gate BLOCKED) — ${scope}, rank is data-only; ` +
        `${input.deviationRiskCount ?? 0} deviation-risk row(s) listed as findings`
    );
  }
  const noGoals = input.nullMapCensus?.noGoalsSourceCount ?? 0;
  if (noGoals > 0)
    unavailability.push(
      `${noGoals} fixture(s) have no granular goals source — tails guarded, never synthesised`
    );
  const pa = input.nullMapCensus?.missingByField?.playerAvailability ?? 0;
  if (input.playerPropsAbsent === true || pa > 0) {
    unavailability.push(
      `player props unavailable${pa > 0 ? ` (${pa} fixture(s) missing playerAvailability)` : ""} — documented, never replaced by a prior`
    );
  }
  if ((input.tailGuardedRows ?? 0) > 0) {
    unavailability.push(
      `${input.tailGuardedRows} tail row(s) display-only under the xG coverage guard`
    );
  }

  return {
    coverage: {
      sidecar: input.sidecarEvents,
      reported,
      analyzed: input.fixturesAnalyzed,
      skipped,
      byStatus,
    },
    quarantine: {
      enforced: h?.quarantineEnforced ?? false,
      count: h?.quarantine.length ?? 0,
      rows: quar,
    },
    outlierRankEffect: {
      screened: input.mdScreenCensus?.fixturesScreened ?? 0,
      excluded: input.mdScreenCensus?.excluded ?? 0,
      flaggedOnly: input.mdScreenCensus?.flaggedOnly ?? 0,
      allLost: input.mdScreenCensus?.allLost ?? 0,
      affectedBoardedRows,
    },
    priceIntegrity: pi
      ? {
          mode: pi.mode,
          checked: pi.candidateLegsChecked ?? 0,
          matched: pi.matched ?? 0,
          mismatched: pi.mismatched ?? 0,
        }
      : null,
    harness: h
      ? {
          mode: h.mode,
          verdict: h.verdict,
          v1: `${h.v1.matched}/${h.v1.sampled} matched · ${h.v1.skipped} skipped`,
          vPi: `${h.vPi.status} ${h.vPi.matched}/${h.vPi.matched + h.vPi.mismatched}`,
          vDiv: `${h.vDiv.status} ${h.vDiv.groupsChecked} groups`,
          vNull: `${h.vNull.status} tail-guarded on board: ${h.vNull.tailGuardedOnBoard}`,
          v3: h.v3,
        }
      : null,
    funnel: input.candidateCensus
      ? {
          enumerated: input.candidateCensus.enumerated,
          pricedEligible: input.candidateCensus.pricedEligible,
          viableDeduped: input.candidateCensus.viableDeduped,
          shipped: input.candidateCensus.shipped,
        }
      : null,
    combosOnBoard: input.boardRows.filter((r) => (r.occamPenalty ?? 0) > 0).length,
    unavailability,
    statements: {
      precision: GOVERNANCE_PRECISION,
      independence: GOVERNANCE_INDEPENDENCE,
      antiDrift: GOVERNANCE_ANTIDRIFT,
    },
  };
}
