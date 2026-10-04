import {
  type DataConsumptionSignals,
  deriveDataConsumption,
  hasDataSignals,
  validPer90,
  validRate,
} from "./marketsV3/dataConsumption.js";

export type {
  BatchJobResult,
  BatchOptions,
  BatchResult,
  FixtureJob,
  FixtureJobError,
  FixtureJobSuccess,
  GoalsCrossCheckFn,
  V3AssessmentStat,
  V3CrossCheckOutcome,
} from "./batch/index.js";
export {
  isRetriableNetworkError,
  makeFixtureId,
  parseFixtureList,
  runBatch,
  withRetry,
} from "./batch/index.js";
export { runPool } from "./batch/pool.js";
export type {
  BetRecord,
  CalibDriftGuard,
  CalibrationMetrics,
  CalibrationRecord,
  PlattParams,
  SignificanceGateOptions,
  SignificanceGateResult,
} from "./calibration/index.js";
export {
  applyPlatt,
  CalibrationEngine,
  calibDriftGuard,
  // [X12] The pinned Elo fusion weight and the sensitivity the RETIRED
  // multiplier used — exported so an external consumer can reproduce the
  // drift guard's `eloWeightShift` without reaching into calibration/index.ts.
  // `eloWeightShift` is REPORT-ONLY; it must never be multiplied into a weight.
  ELO_BASELINE_WEIGHT,
  ELO_WEIGHT_DRIFT_SENSITIVITY,
  expectedCalibrationError,
  isotonicCalibrateFp,
  logLoss,
  makeCalibFactorResolver,
  plattScale,
  SIGNIFICANCE_MIN_N,
  segmentKey,
  significanceAcceptGate,
} from "./calibration/index.js";
// ── [2026-10-02 E2] The shared probability core (Phase 2). One implementation
// of the margin-removal maths, mirrored by tools/oracle_engine/core.py so the
// TS pricer and the Python engine price the same book identically (parity
// contract: Phase 4 / T1). Pure arithmetic — no env, no clock, no I/O.
export {
  DevigInputError,
  devigPower,
  devigProportional,
  devigShin,
  impliedProbabilities,
  marginOf,
} from "./core/index.js";
export type { DecisionResult, FeedIntegritySignal, SlateSanitySignal } from "./decision/index.js";
export {
  buildEligibleBets,
  decide,
  logDisagreement,
  logPickDisagreement,
  validateSelection,
} from "./decision/index.js";
export type { MarketExecutorResult, MarketExecutorRiskParams } from "./decision/marketExecutor.js";
export { runAllMarketsLlmExecutor } from "./decision/marketExecutor.js";
export { OracleError, toAgentError } from "./errors.js";
export type { ExecutionResult, LeagueParam } from "./execution/index.js";
export {
  applyConvergenceTierToStake,
  applyRankingMode,
  ExecutionEngine,
  getLeagueParams,
  isPopularTeam,
} from "./execution/index.js";
export type { GbmLiveInputs, GbmModel } from "./gbm/index.js";
export {
  blendGbmIntoFp,
  buildGbmFeatureVector,
  GBM_FEAT_COLS,
  loadGbmModel,
  predictGbm,
} from "./gbm/index.js";
export type {
  V3AnalyzeInput,
  V3EVMarket,
  V3FixtureOdds,
  V3FixtureResult,
  V3LineHitRates,
  V3MarketAssessment,
  V3MarketMeta,
} from "./goalsV3/analyzeFixture.js";
export { analyzeGoalsFixtureV3, v3NbDispersion } from "./goalsV3/analyzeFixture.js";
export type {
  V3EdgeAssessment,
  V3GateOutcome,
  V3PenaltyFlags,
  V3Tier,
} from "./goalsV3/edgeGate.js";
export {
  devigOU,
  gateV3Edge,
  V3_EDGE_CAP_DEFAULT,
  V3_NOISE_GATE_DEFAULT,
  V3_PENALTY_PTS,
  V3_TIER_HEIGHTENED_FLOOR,
  V3_TIER_HIGH,
  V3_TIER_MEDIUM,
  V3_TIER_VERY_HIGH,
  v3PenaltyPts,
  v3Tier,
} from "./goalsV3/edgeGate.js";
export type { V3LambdaInput, V3Lambdas, V3TeamXg } from "./goalsV3/lambda.js";
export {
  computeV3Lambdas,
  ratingsBlendWeight,
  resolveRho,
  shrink,
  V3_LEAGUE_BASELINES,
  V3_LEAGUE_BASELINES_BY_ID,
  v3LeaguePerTeamAvg,
  xgBlendWeight,
} from "./goalsV3/lambda.js";
export type { Devigged1x2, MatchShape } from "./goalsV3/matchShape.js";
export { deriveMatchShape, SHAPE_LAMBDA_FLOOR } from "./goalsV3/matchShape.js";
export type { MarketCatalogEntry, MarketFamily } from "./markets/index.js";
export {
  devigThreeWay,
  devigTwoWay,
  extendCatalog,
  FAMILY_LABEL,
  familyOf,
  isPriceable,
  lookupMarket,
  MARKET_BY_ID,
  MARKET_CATALOG,
  PRICEABLE_FAMILIES,
} from "./markets/index.js";
export type {
  V3AllMarketsInput,
  V3AllMarketsResult,
  V3EmpiricalInputs,
  V3MarketOutcomeAssessment,
} from "./marketsV3/analyzeFixtureMarkets.js";
export { analyzeFixtureMarketsV3, sideMatches } from "./marketsV3/analyzeFixtureMarkets.js";
export type { V3MarketClass } from "./marketsV3/classes.js";
export {
  CLASS_L_MAX_ODDS,
  CLASS_M_MAX_ODDS,
  CLASS_ORDER,
  CLASS_S_MAX_ODDS,
  classifyMarket,
  STRUCTURAL_X_FAMILIES,
} from "./marketsV3/classes.js";
export { dcCovers, dirOfDesc, lineOfDesc, sideOfDesc } from "./marketsV3/descParse.js";
// ── [Episode-1 G1/G2/G3 2026-09-27] Report-only products ────────────────────
// Price integrity (G1), the Mispricing Report (G2), the null map + tail guard
// (G3). None of the three feeds a pricing/gating/selection decision; they exist
// so the delivered artifact can state what the engine knows about the BOOK, the
// FEED and the TAIL — see each module's header for the guard that keeps them
// out of the tally.
export type {
  DivergenceCandidate,
  DivergenceGroup,
  DivergenceMode,
  DivergenceReport,
} from "./marketsV3/divergenceReport.js";
export {
  BLIND_SPOT_PP,
  buildDivergenceReport,
  DIVERGENCE_ENV,
  isExamined,
  leagueFamily,
  MIN_BLIND_SHARE,
  MIN_N_FOR_PATTERN,
  marketClass,
  parseDivergenceMode,
  resolveDivergenceConfig,
  STRONG_BLIND_SPOT_PP,
} from "./marketsV3/divergenceReport.js";
// [BTB-doctrine trust/calibration/research layer — 2025/2026 architecture §5-§16]
export {
  type CompetitionClass,
  type CompetitionType,
  calibrationMetrics,
  classifyCompetition,
  computeResidual,
  deVigResearch,
  forecastabilityScore,
  isProxyXgSide,
  isRealXgSide,
  leakAdmissible,
  marketDispersion,
  modelDisagreement,
  predictionFreezeDiff,
  type Reliability,
} from "./marketsV3/doctrineLayer.js";
export type { ConsensusExamResult, QcCheck } from "./marketsV3/engineReportBlocks.js";
export type { V3CardsInput, V3CardsMeans } from "./marketsV3/engines/cards.js";
export {
  buildCardsGrid,
  CARDS_GRID_CAP,
  cardsMeans,
  priceCardsLikeHandicap,
  priceCardsLikeRange,
  priceCardsOutcome,
  priceCardsVariant,
  REFEREE_CARDS_ADJ_MAX,
  refereeCardsAdjustment,
} from "./marketsV3/engines/cards.js";
export type { V3CornersInput, V3CornersMeans } from "./marketsV3/engines/corners.js";
export {
  buildCornersGrid,
  CORNERS_GRID_CAP,
  CORNERS_HEIGHT_ADJ_MAX,
  CORNERS_HEIGHT_ADJ_PER_CM,
  CORNERS_R_DEFAULT,
  CORNERS_R_MAX,
  CORNERS_R_MIN,
  clampCornersDispersion,
  cornersMeans,
  heightCornersAdjustment,
  nbCDF,
  nbPMF,
  nbTailOver,
  nbTailUnder,
  priceCornersLikeHandicap,
  priceCornersLikeRange,
  priceCornersOutcome,
  priceCornersVariant,
} from "./marketsV3/engines/corners.js";
export { priceExoticsOutcome } from "./marketsV3/engines/exotics.js";
export { V3_FIRST_HALF_SHARE_DEFAULT } from "./marketsV3/engines/half.js";
export { priceShapeOutcome } from "./marketsV3/engines/shape.js";
export type { V3ShotsInput, V3ShotsMeans } from "./marketsV3/engines/shots.js";
export { priceShotsOutcome, shotsMeans } from "./marketsV3/engines/shots.js";
export { minuteShare, priceTimeWindow, V3_MINUTE_SHARE_TABLE } from "./marketsV3/engines/time.js";
export type { ParsedOU } from "./marketsV3/engines/totals.js";
export { parseOUDesc, priceOU, priceTotalsOutcome } from "./marketsV3/engines/totals.js";
export type { V3EngineCtx, V3Price } from "./marketsV3/engines/types.js";
export {
  blendEmpirical,
  EMPIRICAL_BLEND_N_CAP,
  EMPIRICAL_BLEND_W,
} from "./marketsV3/engines/types.js";
export {
  EP2_BOARD_MAX_PER_FIXTURE,
  EP2_BOARD_MAX_PER_LEAGUE_FAMILY,
  EP2_BOARD_N_DEFAULT,
  EP2_CORR_FLOOR_SHIPPED,
  EP2_CORR_OUTLIER_MIN,
  EP2_DE_VIG,
  EP2_HALF_SPLIT,
  EP2_HALF_SPLIT_MAX,
  EP2_HALF_SPLIT_MIN,
  EP2_MD_HARD,
  EP2_MD_SOFT,
  EP2_OUTLIER_MAX_SHIPPED,
  EP2_OUTLIER_MIN_CORROBORATIONS,
  EP2_PRICE_TOL_PP,
  EP2_SLIP_FLAT_PCT,
  EP2_SLIP_MAX_LEGS,
  EP2_SLIP_SINGLE_MAX_ODDS,
  EP2_SLIP_SINGLE_MIN_ODDS,
  EP2_SLIP_UNDER_BAN,
  EP2_TIER_A_MIN_CORR,
  EP2_TIER_A_MIN_EV,
  EP2_TIER_A_MIN_PROB,
  EP2_TIER_B_MIN_CORR,
  EP2_TIER_B_MIN_EV,
  EP2_TIER_B_MIN_PROB,
  EP2_TIER_C_MIN_CORR,
  EP2_TIER_C_MIN_EV,
  EP2_TIER_C_MIN_PROB,
} from "./marketsV3/episode2Laws.js";
export {
  applyPivotValueGuard,
  type FamilyLadderInput,
  type FamilyLadderResult,
  familyLadder,
  LADDER_ORDER,
  type LadderFamily,
  type LadderRung,
  type PivotGuardCandidate,
  type PivotValueGuardInput,
  type PivotValueGuardResult,
  parseV3TallyMode,
  pivotValueGuard,
  type V3TallyMode,
} from "./marketsV3/familyLadder.js";
export type {
  RouteCoverage,
  V3Engine,
  V3Route,
  V3Routing,
  V3Skip,
} from "./marketsV3/feedDictionary.js";
export {
  computeTailMarkets,
  isSkip,
  parseSpecifier,
  routeCoverage,
  routeMarket,
} from "./marketsV3/feedDictionary.js";
export type {
  FinishingRegressionCandidate,
  FinishingRegressionInput,
  FinishingRegressionResult,
} from "./marketsV3/finishingRegression.js";
export {
  FINISHING_REGRESSION_THRESHOLD_DEFAULT,
  formatFinishingRegressionShadow,
  shadowFinishingRegression,
} from "./marketsV3/finishingRegression.js";
export type { ResultProbs } from "./marketsV3/grid.js";
export {
  buildV3Grid,
  buildV3HalfGrid,
  poissonVector,
  resultProbs,
  sumWhere,
  V3_GRID_MAX_GOALS,
  winPushSplit,
} from "./marketsV3/grid.js";
export type {
  ManualMethodInput,
  ManualMethodVerdict,
  MethodTag,
} from "./marketsV3/manualMethodLayer.js";
// BTB §26 Absolute Selection Rule (audit 2026-08) — consolidated BEST BET / ALTERNATIVE /
// AH / ASIAN TOTAL / GEM / AVOID / NO BET block. See docs/audit/AUDIT_REPORT_2026-08.md §5.
// [2026-08-31 H3] Manual-Method Layer — the owner-approved independent
// analysis methodology (form/season PPG, strength edge, goals environment,
// fixture classification) as a permanent engine module.
export {
  classifyFixture,
  formPPG,
  goalsEnvironment,
  seasonPPG,
  strengthEdge,
} from "./marketsV3/manualMethodLayer.js";
export type {
  CandidateTally,
  MarketTallyBundle,
  MarketTallyInput,
  TallyIndicator,
  TallySide,
} from "./marketsV3/marketTally.js";
export {
  computeMarketTally,
  PRIORITY_SIDE_COUNT,
  PRIORITY_TALLY_SIDES,
  pBothScoreFromLambdas,
  projectCorners,
  shrinkWeight,
  slotCount,
  TALLY_SHRINK_K,
  TALLY_SLOTS,
  tallyForCandidate,
} from "./marketsV3/marketTally.js";
export type {
  MarketBucket,
  MarketSide,
  MarketType,
  MarketTypeClass,
  MarketTypeContractRow,
} from "./marketsV3/marketTypes.js";
// [2026-10-03 P0 — engine-merge contract] The market vocabulary. Exported from
// the barrel because it is now a CONTRACT, not an internal detail: the Python
// engine reads `contract/market_types.json` (generated from MARKET_TYPE_CLASS
// and locked by test/marketTypesContract.test.ts), so both engines classify a
// market from one source.
export {
  CONTRACT_VERSION,
  MARKET_TYPE_CLASS,
  MARKET_TYPE_SET,
  MARKET_TYPES,
  marketTypeContractRows,
} from "./marketsV3/marketTypes.js";
export type {
  CleanMdBox,
  CorruptionCluster,
  FixtureMdLedger,
  MdBoxInput,
  MdExcludedBox,
  MdScreenConfig,
  MdScreenInput,
  MdScreenMode,
  MdScreenResult,
  MdScreenRule,
  MdScreenSummary,
  MdSideScreen,
} from "./marketsV3/matchPlausibility.js";
export {
  backfillHalfSplits,
  detectFeedCorruptionClusters,
  formatMdLedgerRow,
  MD_CORRUPTION_RULES,
  MD_HARD_MAX_DEFAULT,
  MD_HARD_MAX_ENV,
  MD_SCREEN_ENV,
  MD_SOFT_ENV,
  MD_SOFT_MAX_DEFAULT,
  MD_SOFT_MAX_ENV,
  parseMdScreenMode,
  resolveMdScreenConfig,
  screenMatchDetails,
  screenMatchDetailsSide,
} from "./marketsV3/matchPlausibility.js";
export type {
  NullMapFixture,
  NullMapFixtureRow,
  NullMapMode,
  NullMapReport,
  TailGuardInput,
  TailGuardVerdict,
} from "./marketsV3/nullMap.js";
export {
  buildNullMapReport,
  buildNullMapRow,
  goalLineOf,
  hasGranularGoalsSource,
  NULL_MAP_ENV,
  NULL_MAP_FIELDS,
  parseNullMapMode,
  resolveNullMapConfig,
  summariseNullMapRows,
  TAIL_GUARD_MAX_PROB,
  TAIL_GUARD_MIN_SCORING_N,
  TAIL_MIN_LINE,
  tailGuardVerdict,
} from "./marketsV3/nullMap.js";
// ── Oracle Bet Market & Deterministic Engine (merged 2026-08-21) ────────────
// The single holistic deterministic bet-market engine: absorbs analyze_bets.py
// (retired), goals-prompt-v4 corrections, and the risk-adjusted +EV discovery
// methodology. See marketsV3/oracleBetMarketEngine.ts header for the full
// provenance and the encoded owner rules (Under ban, 1X2 deprioritization,
// NO BET as first-class, >150 scraped-markets depth floor).
// [2026-08-25] prioritise.ts DELETED per owner instruction #3 — its symbols are
// absorbed into the single engine (scoreV3Priority now tier-aware; chunkV3 /
// sortByV3Priority / V3_CHUNK_SIZE superseded by sortFixturesByPriority).
export type {
  AbsoluteSelection,
  AbsoluteSelectionOptions,
  AbsoluteSelectionRow,
  AbsoluteSelectionSlot,
  AhRung,
  CandidateCensus,
  CrossMarketConsistency,
  EngineAbsoluteSelection,
  EngineAbsoluteSelectionSlot,
  EngineGreenFlag,
  EngineGreenFlags,
  EngineOptions,
  EnginePanel,
  EnginePanelRow,
  EnsembleInfo,
  FixtureAnalysis,
  FixtureAnalysisPanel,
  GateResult,
  GoalRichAssessment,
  GoalsLine,
  LeagueTier,
  MatchRegime,
  ModelVsMarket,
  NewsEvidence,
  NewsRowV2,
  OddsMovement,
  OracleBetCandidate,
  OracleBetMarketSlate,
  OracleEngineFixture,
  OracleEngineGapFill,
  OracleEngineOdds,
  ScorelineRow,
  SelectionV3Run,
  SlateFunnel,
  SlateSelectOpts,
  V3AllGateOutcome,
  V3AllMarketsAssessment,
  V3AllMarketsPenaltyFlags,
  V3Confidence,
  V3PriorityInput,
} from "./marketsV3/oracleBetMarketEngine.js";
// [2026-10-02 P3] Engine-side S3 helpers (AH ladder read, strength components,
// the pivot builder, the slate-level v3 fill).
export {
  ahPivotRungs,
  ahWinPushSplit,
  allMarketsPenaltyPts,
  analyzeFixture,
  applyNewsDqs,
  assessGoalRich,
  buildAbsoluteSelection,
  buildCandidateCensus,
  buildEngineAbsoluteSelection,
  buildEngineGreenFlags,
  buildEnginePanel,
  buildEnsembleLambda,
  buildFixtureAnalysisPanel,
  // [Audit 2026] The v3 engine's simplified Poisson matrix keeps its own name —
  // it was shadowing math/index.ts's full Dixon-Coles+ZIP buildMatrix via the
  // barrel (export * silently drops clashing names), which made T102's ZIP
  // inflation assertion compare the v3 matrix against itself.
  buildMatrix as buildMatrixV3,
  buildUnderPivotCandidates,
  CLASS_GATE,
  CLASS_GATE_BLEND,
  CLASS_GATE_BLEND_HEIGHTENED,
  CLASS_GATE_HEIGHTENED,
  CLV_HONESTY_NOTE,
  CONGESTION_MAX_DAYS,
  computeDqs,
  corroborationStamp,
  crossMarketConsistency,
  DEFAULT_MIN_MARKETS,
  deriveO25BaseRates,
  deriveOddsConsistentSplit,
  deriveOddsMovement,
  detectRegime,
  devig1x2,
  devig2,
  devig3,
  evaluateNewsIntel,
  evidenceClassesOf,
  expectedGoals,
  familyOfMarketType,
  fullTime1x2Odds,
  GOAL_RICH_ALIGNMENT_BAR,
  GOAL_RICH_CONSENSUS_WEIGHT,
  GOAL_RICH_MAX_ODDS,
  GOAL_RICH_MIN_MU,
  GOAL_RICH_MIN_PROB,
  GOAL_RICH_TYPES,
  gate5FamilyOf,
  gateAllMarkets,
  gateG1ModelMarketDivergence,
  gateG2ModelThreshold,
  gateG3BttsHeavySuperior,
  gateG4BttsNoWhenOver25High,
  gateG5Dc12DrawProb,
  gateG6AwayWinLongPrice,
  goalRichTierBoost,
  greenFlagScoreOf,
  HFA_DEFAULT,
  HIGH_LEAGUE_AVG_MIN,
  HOME_FAVOURITE_MAX_ODDS,
  impliedQ,
  isGoalsFamilyMarket,
  isPriorityLeague,
  isValidO25Rate,
  lateSingleOnlyRows,
  leagueTier,
  MARKET_DEPTH_MIN,
  marginOfMarket,
  marketProbFromLambda,
  meetsMarketDepth,
  newsTierShift,
  ORACLE_SHIN_DEVIG,
  occamPenaltyFor,
  PATTERN_MIN_STRENGTH,
  PATTERN_RANK_BONUS,
  poissonPmf,
  poissonTailO25,
  RELATIVE_CAP_ODDS_FLOOR,
  RELATIVE_CAP_RATIO,
  RELATIVE_CAP_RATIO_X,
  rankMarket,
  runOracleBetMarketEngine,
  runSelectionV3,
  SHIN_Z_MAX,
  STREAK_MIN,
  sanitizeO25BaseRates,
  scanCataloguePrices,
  scoreV3Priority,
  selectionRowOf,
  selectLumpedSlate,
  shinDevig3,
  shrinkLakeBaselines,
  shrinkLeagueGpg,
  sideOfMarket,
  sortFixturesByPriority as sortByV3Priority,
  strengthComponentsOf,
  tierMinMarkets,
  toAbsoluteSelectionRows,
  V3_ALLMARKETS_PENALTY_PTS,
  V3_EV_FLOOR_DEFAULT,
  V3_LEAGUE_SHRINK_K,
  V3_PRIORITY_WEIGHTS,
  v3Confidence,
  v3ConfidenceBlend,
} from "./marketsV3/oracleBetMarketEngine.js";
export type {
  V3ChunkStatus,
  V3ClassMix,
  V3DeliveryCandidate,
  V3FinalSummaryInput,
  V3OutputB,
  V3OutputCandidate,
  V3OutputRow,
  V3SlateFixture,
  VarianceBand,
  VarianceBandInput,
} from "./marketsV3/outputs.js";
export {
  BEST_SINGLES_MAX,
  buildGateSurvivingPool,
  buildOutputA,
  buildOutputB,
  buildOutputC,
  buildOutputD,
  compareDeliveryRows,
  computeClassMix,
  formatChunkStatus,
  formatFinalSummary,
  MINI_ACCA_HAIRCUT,
  MINI_ACCA_MAX_LEGS,
  MINI_ACCA_MIN_LEGS,
  OUTPUT_A_MAX,
  OUTPUT_C_MAX,
  OUTPUT_C_MIN_ODDS,
  OUTPUT_D_MAX,
  OUTPUT_D_MIN_ODDS,
  RESPONSIBLE_GAMBLING_NOTE,
  SLATE_CEILING,
  varianceBandFor,
} from "./marketsV3/outputs.js";
// [O1–O4 owner overrides]
export {
  awayCleanSheetRate,
  detectHighStakes,
  foldConfidence,
  HIGH_STAKES_ENV_DEFLATOR,
  handicapRiskVetoReason,
  isHighVarianceLeague,
  RIVALRY_PAIRS,
} from "./marketsV3/ownerOverrides.js";
export type {
  H2hMeeting,
  PatternHit,
  PatternInput,
  PatternKind,
  PatternReport,
  TrapFlag,
  TrapKind,
} from "./marketsV3/patterns.js";
export { detectPatterns, PATTERN_THRESHOLDS } from "./marketsV3/patterns.js";
export type {
  FixedKeyLeg,
  LegVerdict,
  PriceIntegrityConfig,
  PriceIntegrityFinding,
  PriceIntegrityFixture,
  PriceIntegrityFixtureRow,
  PriceIntegrityMode,
  PriceIntegrityReport,
} from "./marketsV3/priceIntegrity.js";
export {
  buildPriceIntegrityReport,
  compareLegs,
  fixedKeyLegs,
  PRICE_INTEGRITY_ENV,
  PRICE_INTEGRITY_TOL_ENV,
  PRICE_INTEGRITY_TOL_PP_DEFAULT,
  parsePriceIntegrityMode,
  resolvePriceIntegrityConfig,
} from "./marketsV3/priceIntegrity.js";
// [2026-09-05 Phase 9 — Independent-Pass v2 protocol gates]
export {
  EDGE_WEIGHTS,
  ENV_BAND,
  FAILURE_TAGS,
  type FailureTag,
  H2H_LADDER,
  SHIP_FLOOR,
  VL,
} from "./marketsV3/protocolConstants.js";
export {
  evaluateProtocolGates,
  type H2HRung,
  type ProtocolEvaluation,
  type ProtocolGateVerdict,
  protocolEdgeWeightSum,
} from "./marketsV3/protocolGates.js";
export type {
  AllMarketsSanityInput,
  GoalsSanityInput,
  V3SanityFlag,
  V3SanityResult,
} from "./marketsV3/sanity.js";
export {
  formatSanityFlags,
  goalsSlateSanityChecks,
  slateSanityChecks,
} from "./marketsV3/sanity.js";
// [EP2-6 — S2 SHADOW ONLY] Selection Policy v2 census (report-only).
export type {
  BoardPolicyCensus,
  BoardPolicyRow,
  PolicyRow,
  PolicyTier,
  SelectionV2Mode,
  WouldDropReason,
} from "./marketsV3/selectionPolicyV2.js";
export {
  buildBoardPolicyCensus,
  isComboRow,
  parseSelectionV2Mode,
  policyKeyOf,
  policyRowOf,
  policyTierOf,
  resolveSelectionV2Mode,
  SELECTION_V2_ENV,
} from "./marketsV3/selectionPolicyV2.js";
// [2026-10-02 — ORACLE overhaul P3] Selection Policy v3 (S1–S6 plus the plan's
// three owner decisions, one constant each).
export type {
  AccaRankable,
  AccaRanking,
  DropReason,
  ExpressionView,
  FillOptions,
  FillResult,
  LeadState,
  PivotDecision,
  PivotLegInput,
  PivotRankedLeg,
  PivotSide,
  PivotTriggerInput,
  S1Verdict,
  SelectionRow,
  SelectionTrack,
  SelectionV3Census,
  SelectionV3Mode,
  StrengthComponent,
  StrengthScore,
  SubstitutableRow,
  SubstitutionAlternative,
} from "./marketsV3/selectionV3.js";
export {
  accaRankKey,
  BANKER_MAX_MARKET_MARGIN,
  BANKER_MIN_CORROBORATION,
  BANKER_MIN_CORROBORATION_N,
  BANKER_MIN_DATA_SOURCES,
  BANKER_MIN_EDGE_PP,
  BANKER_MIN_PROB,
  BANKER_ODDS_MAX,
  BANKER_ODDS_MIN,
  compareAcca,
  computeStrengthScore,
  emptyCensus as emptySelectionV3Census,
  evaluateS1,
  evOf,
  expressionViewOf,
  fillBoardV3,
  fullKelly,
  isDcOnlySlipLeg,
  isSlipEligible,
  kickoffLeadState,
  MARGIN_UNKNOWN_FAILS_CLOSED,
  MIN_SHIPPABLE_ODDS,
  marketMarginFromFair,
  OD1_BANKER_EV_TOLERANCE,
  OD2_DC_ONLY_SLIP_INCLUDES_SECOND_HALF_DC,
  OD3_ACCA_RANKING,
  PIVOT_AH0_MIN_WIN_PROB,
  PIVOT_AH1_MIN_ODDS,
  PIVOT_AH05_MIN_ODDS,
  PIVOT_SIDE_BAR,
  PIVOT_TRIGGER_MAX_MU,
  PIVOT_TRIGGER_MIN_P_UNDER25,
  parseSelectionV3Mode,
  passesS1,
  planUnderPivot,
  pushAwareEv,
  pushAwareSplit,
  rankKeyOf,
  resolveSelectionV3Mode,
  S4_BOARD_CEILING,
  S4_MAX_PER_FIXTURE,
  S4_MAX_PER_LEAGUE_FAMILY,
  S5_LATE_ROW_MIN_LEAD_MINUTES,
  S5_SHIP_MIN_LEAD_MINUTES,
  S6_BANKER_STAKE_PCT,
  S6_PIVOT_LEDGER_N,
  S6_PIVOT_STAKE_PCT,
  S6_VALUE_KELLY_FRACTION,
  S6_VALUE_STAKE_CAP_PCT,
  SELECTION_V3_ENV,
  STRENGTH_COMPONENT_SPEC,
  stakePctV3,
  substituteEquivalentExpressions,
  underPivotTrigger,
  VALUE_EV_FLOOR_BANDS,
  VALUE_MAX_DIVERGENCE_PP,
  VALUE_MAX_MARKET_MARGIN,
  VALUE_MIN_CORROBORATION,
  VALUE_MIN_EDGE_PP,
  VALUE_MIN_PROB,
  VALUE_ODDS_MAX,
  VALUE_ODDS_MIN,
  valueEvFloorFor,
} from "./marketsV3/selectionV3.js";
export type { SkewShrinkCandidate, SkewShrinkResult } from "./marketsV3/skewShrink.js";
export {
  formatSkewShrinkShadow,
  SKEW_SHRINK_FRACTION_DEFAULT,
  shadowSkewShrink,
} from "./marketsV3/skewShrink.js";
export type { DualSplit } from "./marketsV3/split.js";
export { deriveDualSplit, SHAPE_DISAGREEMENT_DELTA } from "./marketsV3/split.js";
export {
  ENGINE_STATS_CONSUMPTION,
  manifestCoversUniverse,
  SPORTYBET_STATS_UNIVERSE,
  type StatsConsumption,
} from "./marketsV3/statsConsumption.js";
export type { StrongBar } from "./marketsV3/strongBar.js";
export {
  getStrongBar,
  parseStrongBar,
  resetStrongBar,
  STRONG_BAR_FALLBACK,
  setStrongBar,
} from "./marketsV3/strongBar.js";
export type { UnpricedByDesignEntry } from "./marketsV3/unpriced.js";
export {
  isMarketIdRegistered,
  isSkipRegistered,
  noGridModelSubKey,
  UNPRICED_BY_DESIGN,
  unpricedByDesignKeys,
} from "./marketsV3/unpriced.js";
export * from "./math/index.js";
export type { PostmortemEntry, RAGEntry, RootCause } from "./rag/index.js";
export { PostmortemRegistry, postmortemRegistry, RAGSystem, ROOT_CAUSES } from "./rag/index.js";
export type { TeamRating } from "./ratings/index.js";
export { buildRatingsLambdaInput, ratingsXgd, TeamRatingsEngine } from "./ratings/index.js";
export type {
  RatingsWalkForwardFixture,
  RatingsWalkForwardResult,
} from "./ratings/walkForward.js";
export { runRatingsWalkForward } from "./ratings/walkForward.js";
export * from "./regime/index.js";
export type {
  ActionKind,
  AntiSycophancyResult,
  ConvergenceResult,
  FilterRecord,
  MLSafetyResult,
  ReversibilityVeto,
  SafetyPenaltySignals,
} from "./safety/index.js";
export {
  AntiSycophancyCircuit,
  ConvergenceScorer,
  familyPenaltyMultiplier,
  MLSafetyFilter,
} from "./safety/index.js";
export type { SafetyPipelineInput, SafetyPipelineResult } from "./safety/pipeline.js";
export { runSafetyPipeline } from "./safety/pipeline.js";
export { hasUnderComponent, isUnderDesc, stripUnderComponents } from "./safety/underBan.js";
export type {
  AgentError,
  AgentErrorCode,
  AllMarketEntry,
  AllMarketOutcome,
  AnalysisRecord,
  ClosingOddsSnapshot,
  ClosingOddsSnapshotOdds,
  ClvSourceQuality,
  DecisionContext,
  DecisionInput,
  DecisionOutput,
  DecisionReplay,
  DecisionShadow,
  Ep2Learning,
  EVMarket,
  FixtureOutcome,
  LiquidityTag,
  Matrix,
  OracleConfig,
  Outcome,
  PickRef,
  PickRefMarket,
  RankingMode,
  Regime,
  ResolutionRecord,
  ResolveOutcome,
  RunManifest,
  RunResult,
  RunState,
  ScoringRegime,
  SoftContextItem,
} from "./types.js";
export {
  ANALYSIS_SCHEMA_VERSION,
  CLOSING_ODDS_SCHEMA_VERSION,
  RESOLUTION_SCHEMA_VERSION,
  RUN_MANIFEST_SCHEMA_VERSION,
  type VoidReason,
} from "./types.js";
export {
  type DataConsumptionSignals,
  deriveDataConsumption,
  hasDataSignals,
  validPer90,
  validRate,
};
