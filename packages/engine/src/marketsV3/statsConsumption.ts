/** [2026-09-05 Phase 3 — data-consumption audit manifest]
 *  The canonical answer to the owner's standing question "which of the
 *  scraped SportyBet fields does the engine actually consume?". One entry per
 *  acquired `stats` field group:
 *    "price"   — feeds candidate pricing / gating / λ (computational)
 *    "gate"    — feeds a gate, veto, or DQS term (computational)
 *    "report"  — rendered in the delivered report only (no computation)
 *    "none"    — acquired but consumed nowhere yet (honest dormant state)
 *  The renderer's Data-Consumption Audit table and the manifest parity test
 *  both read THIS list (test: packages/engine/test/statsConsumption.test.ts
 *  walks the canonical SportyBetStats key universe against it; the python
 *  renderer mirrors the same rows in AUDIT_ROWS — keep the two in sync).
 */
export type StatsConsumption = "price" | "gate" | "report" | "none";

export const ENGINE_STATS_CONSUMPTION: Record<string, StatsConsumption> = {
  // ── pricing inputs (λ / market probabilities) ──────────────────────────────
  goals: "price", // season scored/conceded → ensemble λ
  xg: "price", // real-xG ensemble λ (highest quality basis)
  overunder: "price", // O/U hit-rates → regime + Gate-12 base rates
  h2h: "price", // H2H meetings → λ corroboration + dominance signals
  recentMatchDetails: "price", // sidecar source of engine `recentMatches`
  recentMatches: "price", // last-5 details → recency-weighted λ + DRI
  form: "price", // last-5 string → recency blend + streak gates
  // ── gating / veto / DQS inputs ─────────────────────────────────────────────
  standings: "gate", // played sample → nHome/nAway + sample damping
  corners: "gate", // corner means → DQS term + corner flags (B4)
  cards: "gate", // card means → archetype escalation + P_adj factor (B5)
  congestion: "gate", // rest days → variance penalty (O3)
  availability: "gate", // key-player proxy → newsTierShift-style gating
  // ── report-only (rendered, not computational) ──────────────────────────────
  scoringConceding: "report", // venue splits → report pattern path + rawstats
  recentCorners: "report", // per-side corner averages → rawstats/panel
  recentCornersAgainst: "report", // opponent corner concession → rawstats
  recentGoals: "report", // recent scored_avg → report recency display
  disciplinary: "report", // alias consumed via the adapter's `cards` mapping
  referee: "report", // assignment name + empirical cards rate (shadow)
  marketDepth: "report", // catalogue depth annotation
  possessionValue: "report", // PV chart payload — rendered in rawstats
  squadAverages: "report", // age/height → rawstats (+ height corner nudge)
  venue: "report", // stadium/capacity → rawstats
  weather: "report", // temp/conditions → rawstats
  liveInjuries: "report", // injury rows → rawstats
  commentary: "report", // insight strings → rawstats
  positionHistory: "report", // past-season position → rawstats
  // ── acquired but dormant (consumed nowhere — honest state) ─────────────────
  statscoverage: "none", // scraper capability flags — not an analysis input
  lineup: "none", // B-0 lineups — rendered raw only (P9 B6 will consume)
  teamProfiles: "none", // B-0 jerseys/stadium — rendered raw only
  topAssists: "none", // B-0 assists — rendered raw only (P9 B6 will consume)
  topGoals: "none", // B-0 top scorers — rendered raw only (P9 B6 will consume)
  matchStats: "none", // B-0 post-live player stats — rendered raw only
  goalMinutes: "none", // SIR-token shell — not captured yet (P8)
  injuries: "none", // SIR-token shell — not captured yet (P8)
};

/** The canonical acquired-stats key universe every fixture's rawstats block
 *  can carry (renderer HAND_RENDERED_STATS + B-0 blocks + catch-all keys). */
export const SPORTYBET_STATS_UNIVERSE: readonly string[] = [
  "form",
  "standings",
  "goals",
  "scoringConceding",
  "overunder",
  "xg",
  "h2h",
  "recentCorners",
  "recentCornersAgainst",
  "recentGoals",
  "recentMatchDetails",
  "disciplinary",
  "squadAverages",
  "congestion",
  "positionHistory",
  "topGoals",
  "topAssists",
  "possessionValue",
  "venue",
  "availability",
  "weather",
  "referee",
  "liveInjuries",
  "commentary",
  "marketDepth",
  "statscoverage",
  "lineup",
  "teamProfiles",
  "matchStats",
  "goalMinutes",
  "injuries",
  "corners",
  "cards",
];

/** True when the manifest accounts for EVERY key in the universe — the parity
 *  invariant the statsConsumption test locks. */
export function manifestCoversUniverse(): { ok: boolean; missing: string[] } {
  const missing = SPORTYBET_STATS_UNIVERSE.filter((k) => !(k in ENGINE_STATS_CONSUMPTION));
  return { ok: missing.length === 0, missing };
}