/** [2026-09-05 Phase 9 — Independent-Pass v2 protocol constants]
 *
 *  THE single frozen home for every protocol threshold the VL gates, the H2H
 *  ladder, the step-0 checks and the ship floor read. Owner-tunable via env
 *  vars (each override is logged ONCE at first read — a silent re-tune is
 *  exactly what this module exists to prevent). No I/O beyond the env log.
 *
 *  Consumers: marketsV3/protocolGates.ts (the gate evaluator), the engine's
 *  analyzeFixture wiring, and the §13 golden-parity tests which assert the
 *  EXACT frozen numbers the owner signed off on. */

function num(name: string, def: number, lo: number, hi: number): number {
  const raw = process.env[`ORACLE_${name}`];
  if (raw === undefined || raw === "") return def;
  const v = Number(raw);
  if (!Number.isFinite(v) || v < lo || v > hi) {
    process.stderr.write(
      `[protocol] ORACLE_${name}=${raw} out of range [${lo},${hi}] — frozen default ${def} kept\n`
    );
    return def;
  }
  process.stderr.write(`[protocol] ORACLE_${name}=${v} (owner override, default ${def})\n`);
  return v;
}

/** §6 environment band — a fixture whose goals environment falls outside the
 *  band is a step-0 exclusion (unscoreable slate context, not a pick). */
export const ENV_BAND = {
  min: num("ENV_BAND_MIN", 1.2, 0, 10),
  max: num("ENV_BAND_MAX", 4.5, 0, 10),
} as const;

/** §5 H2H ladder rungs R1–R4 (dominance → volatility classification). */
export const H2H_LADDER = {
  /** R1 DOMINANT: one side won >= this share of the last-N meetings. */
  r1DominantShare: num("H2H_R1_SHARE", 0.8, 0.5, 1),
  /** R2 VOLATILE: no rung-1 dominance and results split — favourites priced
   *  off H2H alone carry reduced confidence. */
  r2VolatileShare: num("H2H_R2_SHARE", 0.5, 0.3, 0.8),
  /** Minimum meetings for ANY rung classification (below → R0 UNKNOWN). */
  minMeetings: num("H2H_MIN_MEETINGS", 4, 2, 10),
  /** Stale-guard: meetings older than this many days are excluded from the ladder. */
  staleDays: num("H2H_STALE_DAYS", 900, 100, 3000),
} as const;

/** §7 variance-checklist edge weights (the ranker's tie-break contribution). */
export const EDGE_WEIGHTS = {
  consensus: num("EDGE_W_CONSENSUS", 1.0, 0, 5),
  greenFlags: num("EDGE_W_GREENFLAGS", 0.6, 0, 5),
  edge: num("EDGE_W_EDGE", 0.8, 0, 5),
  tier: num("EDGE_W_TIER", 0.4, 0, 5),
  goalsBoost: num("EDGE_W_GOALSBOOST", 0.02, 0, 0.2),
} as const;

/** VL gate thresholds (each gate's exact bar, all frozen numbers). */
export const VL = {
  /** VL-1 no-score H2H lock: meetings with 0 goals for either side lock the
   *  fixture to singles and cap post-gate confidence. */
  v1NoScoreConfCap: num("VL1_CONF_CAP", 0.6, 0, 1),
  /** VL-2 early-season deflator (played < threshold matches). */
  v2EarlySeasonPlayed: num("VL2_EARLY_PLAYED", 6, 1, 20),
  v2EarlySeasonDeflator: num("VL2_DEFLATOR", 0.75, 0, 1),
  /** VL-2's λ-skew cap — a goals environment above this is capped (Kilmarnock §13). */
  v2SkewCap: num("VL2_SKEW_CAP", 2.6, 1, 8),
  /** VL-4 elite-cup Asian Handicap floor (line must be at least this). */
  v4EliteCupAhFloor: num("VL4_AH_FLOOR", 2.5, 0, 5),
  /** VL-5 low-λ stress test: a side pick must survive λ_home+λ_away = 2.0 with
   *  p >= this to ship out of a totals-conflict fixture. */
  v5StressLambda: num("VL5_STRESS_LAMBDA", 2.0, 0, 6),
  v5StressMinP: num("VL5_STRESS_MIN_P", 0.45, 0, 1),
  /** VL-6 team-total gates (per-game rates). */
  v6Over15PerGame: num("VL6_O15_RATE", 2.0, 0, 6),
  v6Over05PerGame: num("VL6_O05_RATE", 1.2, 0, 6),
  /** VL-7 BTTS gate: both sides must score >= this rate, non-derby, and the
   *  H2H unders share must be below the bar. */
  v7BttsMinRate: num("VL7_BTTS_RATE", 1.1, 0, 6),
  v7H2hUndersMax: num("VL7_H2H_UNDERS", 0.6, 0, 1),
  /** VL-10 combo discipline: every combo leg must carry at least this model prob. */
  v10ComboMinLegProb: num("VL10_LEG_PROB", 0.75, 0, 1),
  /** [2026-09-06 — away-bias fix] Or-side compounds ("Away or Over 2.5",
   *  "Home/Draw & Over 2.5") are dominated by the GOALS leg: even a weak side
   *  (~20-25% win prob) compounds to ~65-70% via Over 2.5, producing picks
   *  that lose 1-0/2-0 — the owner's "kept picking Away when Home won"
   *  complaint. The pick's SIDE leg must carry genuine support: the side
   *  team's model win probability must clear this floor, else the compound is
   *  a goals bet mislabeled as side advice and is dropped. */
  orSideMinWinProb: num("OR_SIDE_MIN_WIN", 0.25, 0, 0.5),
  /** VL-8 market-agreement: model vs de-vigged market must agree within this
   *  many probability points, else the candidate is flagged (not dropped). */
  v8AgreementMaxPp: num("VL8_AGREEMENT_PP", 12, 0, 40),
  /** VL-8 audit-flag threshold: the candidate's bookProb is the RAW implied
   *  probability (1/odds, vig included), so a value pick ALWAYS has
   *  modelProb > bookProb by design. VL-8 must NEVER drop on that gap — it
   *  only records an audit note when the divergence is pathologically extreme
   *  (>= this many pp). Kept high on purpose: dropping here re-kills the edge
   *  the engine exists to find (the 09-06 incident). */
  v8AuditFlagPp: num("VL8_AUDIT_FLAG_PP", 30, 0, 60),
  /** [2026-09-06 — selection-objective fix, owner card review] A candidate
   *  whose MODEL probability is below this floor is never SELECTED into the
   *  slate (the longshot bias: ranking by |edge| rewards 23%-probability
   *  underdogs priced at 5.20 because their arithmetic edge is huge, but that
   *  edge is mostly model noise — Thaler–Ziemba favourite–longshot bias).
   *  The existing SHIP_FLOOR (0.55) was TRACE-ONLY (never enforced); this is
   *  the enforced selection floor. Distinct from SHIP_FLOOR so the two can
   *  diverge without a trace-only constant silently gating. */
  minModelProb: num("VL_MIN_MODEL_PROB", 0.35, 0, 0.9),
  /** [2026-09-06 — selection-objective fix] A candidate needs at least this
   *  DQS (data-quality score 0-100) to enter the slate. Tonight's card
   *  shipped a DQS-13 pick in a tier-D chaotic league — the engine had the
   *  guardrail but never required it for selection. */
  minDqsForSlate: num("VL_MIN_DQS_SLATE", 40, 0, 100),
  /** [2026-09-22 N6 fix — owner call "flip everything"] COMPLEMENT-REFILL floor.
   *  The tally-supremacy bar (`tallyScore >= 1`) is the PRIMARY slate law and is
   *  unchanged. But the owner law that the card carries exactly 50 fixtures and
   *  [2026-10-03 the ceiling is now 39 — owner ruling R1, "a MAXIMUM not a
   *  quota". The 50 below is the ceiling as it stood on 2026-09-22 and is left
   *  as written, because this records WHY the fix was made and rewriting a dated
   *  rationale to match today's number would falsify it.]
   *  the tally law can conflict: on 2026-09-22 the funnel showed the bar killing
   *  otherwise-floor-passing rows (e.g. `over25 model 60% / DQS 45 / tally 0.9`)
   *  so only 5 fixtures boarded. When the primary tier cannot fill `outputSize`,
   *  `selectLumpedSlate` refills the remaining seats from the BEST
   *  data-supported rows that clear the VL floors AND carry at least this many
   *  verified indicators — an evidence-present complement, never filler. A row
   *  below this bar (including tally 0 / no verified indicator) NEVER boards.
   *  Set to 1 to disable the refill entirely (byte-identical to the pre-fix
   *  slate); the refilled rows carry `slateComplement: true` and are counted in
   *  the funnel (`complementEligible` / `complementUsed`). */
  slateComplementMinTally: num("SLATE_COMPLEMENT_MIN_TALLY", 0.5, 0, 1),
  /** [2026-09-06 — owner confluence directive] A fixture whose data shows
   *  goal-richness from at least this many INDEPENDENT indicators (FT-goals
   *  trend, FH/SH goal share, real xG, O2.5 base rate, BTTS rates, SOT attack
   *  quality) must seat its primary pick in a goals-family market (Over 2.5 /
   *  BTTS / dominant-side or-market) rather than a raw side pick — the market
   *  the data supports most, not the largest arithmetic EV. Confluence earns
   *  the SEAT; evidence still wins the RANK within it; floors still gate. */
  goalRichConfluenceMin: num("GOAL_CONFLUENCE_MIN", 3, 1, 7),
  // [2026-09-07 — P1.4 corner seat] Independent corner-indicator threshold for
  // the corner-family seat (owner directive: "a fixture with 5-10 corner
  // indicators gets Total Corners Over 7.5"). Env-tunable per the frozen-
  // constants pattern; logged with the rest of VL_CONSTS at boot.
  cornerConfluenceMin: num("CORNER_CONFLUENCE_MIN", 5, 1, 10),
  /** [2026-09-06 — owner confluence directive] Same seat directive for the
   *  corners family (corner-rich fixture → Total Corners Over 7.5). Counter is
   *  computed now (deriveDataConsumption); the corners candidate wiring is
   *  the Batch-2/B4 item. */
  cornerRichConfluenceMin: num("CORNER_CONFLUENCE_MIN", 3, 1, 7),
  // [2026-09-07 — HT seat] First-half independent-indicator bar for the HT
  // seat ("a fixture with heavy strong HF Over 0.5/1.5 should get a HT bet
  // market"). Deliberately LOW (2 of 3): the HT Over 0.5 base rate is ~85%
  // league-wide, so the seat's discriminating power comes from the tail
  // thresholds in the counter + the strong-prob gate (FH_STRONG_PROB), not
  // from a rare confluence.
  fhConfluenceMin: num("FH_CONFLUENCE_MIN", 2, 1, 6),
  /** [2026-09-07 owner — Step 2: market-anchored λ] When the fixture's
   *  per-team sample is thin AND the book lists a 1X2,
   *  blend the ensemble λ SPLIT toward the market-implied split (Benter: on
   *  thin data the de-vigged market is a better prior than a 1-match average).
   *  The delivered card drifted to away underdogs because thin-data λ prices
   *  sides as coin-flips while the book shades the home favourite — every away
   *  leg looked +EV on a split that was pure noise. Anchoring the SPLIT (never
   *  the total — totals depth still rides the model) kills the artifact. */
  marketAnchorWeight: num("MARKET_ANCHOR_WEIGHT", 0.5, 0, 0.9),
  /** [2026-10-03 lambda hotfix — PR-A] Empirical-Bayes trust constant K in the
   *  `n/(n+K)` weight that (a) shrinks each side's attack/defence RATING toward
   *  1.0 before λ is built, (b) fades the market anchor with sample size and
   *  (c) scales the recency tilt bound. K = 6 => a 6-match side gets 50% trust.
   *  Replaces the old hard `marketAnchorMinSamples` gate, whose `n < 6` cliff
   *  left the most-shrunk band (n = 6-9) with a sudden full-weight anchor. */
  ratingShrinkK: num("RATING_SHRINK_K", 6, 1, 50),
} as const;

/** Post-gate ship floor — a candidate under this model probability never ships. */
export const SHIP_FLOOR = num("SHIP_FLOOR", 0.55, 0, 1);

/** §12.4 resolve-failure taxonomy S1–S11 — stamped on BetRecords by the
 *  resolve/calibration path so the ledger can separate OUR failure modes
 *  from upstream ones. Order is the canonical precedence (first match wins). */
export const FAILURE_TAGS = {
  S1: "sportybet site unreachable (probe down)",
  S2: "scrape produced 0 usable events",
  S3: "odds snapshot missing for pick",
  S4: "kickoff passed before resolution window",
  S5: "fixture/event on banned list at resolve time",
  S6: "market not quoted at fresh-odds re-check",
  S7: "engine gate vetoed the pick pre-ship",
  S8: "booking could not match the selection",
  S9: "report not delivered (send failure)",
  S10: "resolve job errored (exception)",
  S11: "ledger write failed after resolution",
} as const;

export type FailureTag = keyof typeof FAILURE_TAGS;

/** Guard: the frozen object must not be mutated at runtime. */
Object.freeze(ENV_BAND);
Object.freeze(H2H_LADDER);
Object.freeze(EDGE_WEIGHTS);
Object.freeze(VL);
Object.freeze(FAILURE_TAGS);
