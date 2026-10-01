/** Canonical storage keys — single source of truth. Maps to the existing ORACLE localStorage keys
 *  so MemoryAdapter state stays compatible with pre-refactor data shapes. */
export const STORAGE_KEYS = {
  teamsElo: "oracle_v2026_teams",
  teamsPi: "oracle_v2026_pi",
  calibrationLedger: "oracle_v2026_ledger",
  ragStore: "oracle_v2026_3_12_rag_store",
  decisionDisagreementLog: "oracle_decision_disagreement",
  bankrollState: "oracle_v2026_bankroll",
  // Phase 2 — scored history ledger
  analysisRecords: "oracle_v2026_analysis",
  resolutionRecords: "oracle_v2026_resolution",
  // S2 pilot — counterfactual ledger: graded-but-discarded legs, kept OUT of
  // the calibration ledger so selection metrics never pollute pricing factors.
  counterfactualLedger: "oracle_v2026_counterfactual",
  // §11A — run manifests
  runManifests: "oracle_v2026_manifests",
  // PR-8a — T-30m closing-odds re-snapshot (real CLV / steam-signal capture)
  closingOddsSnapshots: "oracle_v2026_closing_odds",
} as const;

export type StorageKey = (typeof STORAGE_KEYS)[keyof typeof STORAGE_KEYS];
