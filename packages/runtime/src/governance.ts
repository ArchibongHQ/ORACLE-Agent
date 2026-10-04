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

// ASD-STE100 Issue 9. Short sentences, one idea each, active voice, present
// simple tense. No semicolons, no all-caps words, no banned words.
export const GOVERNANCE_PRECISION =
  "Numbers round only at display. The report rounds each number on this card. " +
  "The engine calculates at full precision.";

export const GOVERNANCE_INDEPENDENCE =
  "ORACLE calculates the value of a combination from the probability of each leg. " +
  "ORACLE first removes the bookmaker margin from each leg. " +
  "ORACLE assumes that each leg is independent. This report states that fact.";

export const GOVERNANCE_ANTIDRIFT =
  "The page boards, flags, quality scores and selection tags are for reference only. " +
  "They never enter the price. A difference appears in the results. " +
  "A difference never changes the price.";

/** The singular or the plural, so a count of 1 never reads "1 rows". */
function plural(count: number, one: string, many: string): string {
  return count === 1 ? one : many;
}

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
    const zeroed = input.consensusZeroed ?? 0;
    const scope =
      input.consensusZeroed != null
        ? `${zeroed} ${plural(zeroed, "row has", "rows have")} a consensus score of 0`
        : `Every row in the pool has a consensus score of 0`;
    const risks = input.deviationRiskCount ?? 0;
    unavailability.push(
      `The external data did not arrive. The report has no consensus data. ${scope}. ` +
        `The rank shows data only. The report lists ${risks} ${plural(risks, "row", "rows")} with a risk.`
    );
  }
  const noGoals = input.nullMapCensus?.noGoalsSourceCount ?? 0;
  if (noGoals > 0)
    unavailability.push(
      `${noGoals} ${plural(noGoals, "fixture has", "fixtures have")} no source for granular goal data. ` +
        `The engine sets a floor for the low goal scores. The engine does not create goal data.`
    );
  const pa = input.nullMapCensus?.missingByField?.playerAvailability ?? 0;
  if (input.playerPropsAbsent === true || pa > 0) {
    const count =
      pa > 0 ? ` ${pa} ${plural(pa, "fixture has", "fixtures have")} no player data.` : "";
    unavailability.push(
      `Data for player markets is not available.${count} ` +
        `This report names each field that has no data. ` +
        `The report does not use data from a past run.`
    );
  }
  const tails = input.tailGuardedRows ?? 0;
  if (tails > 0) {
    unavailability.push(
      `The report shows ${tails} ${plural(tails, "row", "rows")} for display only. ` +
        `The expected goals rule sets the limit for these rows.`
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
