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
  scoringConceding: "gate", // [2026-09-06] venue splits → BTTS/FTS/HT priors + flags
  recentCorners: "gate", // [2026-09-06] corner total/spread → corner flags + corners λ
  recentCornersAgainst: "gate", // [2026-09-06] opponent concession → corner total/spread
  recentGoals: "price", // [2026-09-06] recency λ confirmation
  disciplinary: "report", // alias consumed via the adapter's `cards` mapping
  referee: "gate", // [2026-09-06] cards rate → cards-λ variance (shadow) + flags
  marketDepth: "gate", // [2026-09-06] catalogue depth → DQS breadth bonus
  possessionValue: "price", // [2026-09-06] SOT rate → λ tilt
  squadAverages: "gate", // [2026-09-06] height nudge → corners model (existing)
  venue: "report", // stadium/capacity → rawstats (used by teamProfiles context)
  weather: "price", // [2026-09-06] environmental λ dampener (wind/rain/cold)
  liveInjuries: "gate", // [2026-09-06] live count → availability downgrade term
  commentary: "gate", // [2026-09-06] streak/fact corroboration flags
  positionHistory: "report", // past-season position → rawstats (momentum read)
  // ── acquired but dormant (consumed nowhere — honest state) ─────────────────
  statscoverage: "gate", // [2026-09-06] coverage breadth → DQS breadth bonus
  lineup: "gate", // [2026-09-06] confirmed-XI presence → confidence context
  teamProfiles: "gate", // [2026-09-06] manager/stadium → derby/context flags
  topAssists: "gate", // [2026-09-06] creator presence → goals-support flag
  topGoals: "gate", // [2026-09-06] poacher presence → goals-support flag
  matchStats: "gate", // [2026-09-06] post-live SOT/shots → SOT λ tilt (shadow)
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
