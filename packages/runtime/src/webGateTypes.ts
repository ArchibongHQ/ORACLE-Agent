/** Structural readonly shape deviationRiskRows consumes (the engine
 *  candidate's market fields + provenance). Kept separate so webGate.ts stays
 *  free of engine imports (the runtime package's report seam). */
export interface OracleBetCandidateLike {
  home: string;
  away: string;
  market?: string | null;
  marketType?: string | null;
  side?: string | null;
  pivotedFrom?: string | null;
}
