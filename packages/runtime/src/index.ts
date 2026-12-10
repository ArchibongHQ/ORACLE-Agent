/** @oracle/runtime — shared application layer.
 *  Env loading, fixture sourcing, the canonical analyse/resolve path, and HTML reporting.
 *  Consumed by apps/worker, apps/cli, and apps/web so no analysis logic is duplicated. */

export type { AnalyzeOptions, AnalyzeResult, ResolveDayResult } from "./analyze.js";
export { CLV_ELIGIBLE_LEAGUES, resolveDay, runAnalysis } from "./analyze.js";
// [2026-12-05] Daily-artifact retention: boards/reports/oracle_engine stay bounded.
export type { ArtifactRetentionResult } from "./artifactRetention.js";
export {
  ARTIFACT_KEEP_DAYS,
  pruneDailyArtifacts,
} from "./artifactRetention.js";
export type { SettlementFamilyBreakdown, SideBiasAudit, SideBiasRow } from "./calibrationFeed.js";
export {
  appendResolvedToLedger,
  DEFAULT_LEDGER_MAX,
  formatCalibrationMetrics,
  formatSettlementBreakdown,
  formatSideBiasAudit,
  loadLedgerState,
  rollupSegmentClv,
  settlePick,
  sideBiasAudit,
} from "./calibrationFeed.js";
export { CLINE_MODEL_CHAIN, isClineAvailable, runClineAgent } from "./clineAgent.js";
// [Benter framework] CLV ledger — the honest long-run edge KPI.
export {
  buildClvLedger,
  type ClosingIndex,
  type ClvEntry,
  type ClvLedgerResult,
  type ClvPickInput,
  loadClosingIndex,
} from "./clvLedger.js";
export type { ColumnFillReport, ColumnFillStat } from "./columnFillReport.js";
export { buildColumnFillReport } from "./columnFillReport.js";
export type {
  CommentBarAction,
  CommentBarActionType,
  CommentBarResult,
} from "./commentBarOrchestrator.js";
export { runCommentBarInstruction } from "./commentBarOrchestrator.js";
// [2026-09-14 E7+E9 — v3 X/H-7] Computed Confidence grade + Strength Index.
export {
  bindStakeGrade,
  type ConfidenceGrade,
  type GradeRowInput,
  gradeRow,
  type StrengthRow,
  strengthIndex,
} from "./confidenceGrade.js";
export type { DailyFixtureReportDeps } from "./dailyFixtureReport.js";
export {
  buildNewsByTeam,
  generateAndWriteDailyFixtureReport,
  renderDailyFixtureReport,
  writeDailyFixtureReport,
} from "./dailyFixtureReport.js";
export type { DailyNewsRow } from "./dailyStore.js";
export {
  fixturesPartitionExists,
  loadDailyFixtures,
  loadDailyNews,
  teamSlug,
} from "./dailyStore.js";
export { type DisplayCandidates, loadDisplayCandidates } from "./displayCandidates.js";
export type { DnbInput, DnbVerdict } from "./dnbDetector.js";
export { evaluateDnb } from "./dnbDetector.js";
export { runDisplaySlate } from "./engineDisplaySlate.js";
export type { EngineInputsArgs, EngineInputsFile, EngineMode } from "./engineSeam.js";
// [2026-10-03 P0 — engine-merge seam] The ORACLE_ENGINE flag and the inputs-file
// writer the Python engine is spawned with. Exported from the barrel so the
// worker, the web server and the golden replay all read the SAME resolution —
// three callers each parsing the flag themselves is how two of them end up
// disagreeing about which engine decided the board.
export {
  buildEngineInputs,
  ENGINE_MODE_ENV,
  ENGINE_MS_PER_FIXTURE,
  ENGINE_PYTHON_TIMEOUT_CEILING_MS,
  ENGINE_PYTHON_TIMEOUT_MS,
  ENGINE_SHADOW_TIMEOUT_MS,
  ENGINE_TIMEOUT_ENV,
  engineInputsPath,
  engineOutDir,
  engineSlatePath,
  LEGACY_ENGINE_MODE_ENV,
  parseEngineMode,
  resolveEngineMode,
  resolveEngineTimeoutMs,
  writeEngineInputs,
} from "./engineSeam.js";
// [2026-10-04 P8 — engine-merge TS seam] The ONE facade every board caller uses
// to get a slate (ts | shadow | python) + the shadow-diff writer.
export type {
  AnalystMode,
  EngineChild,
  EngineFailureCause,
  EngineMeta,
  EngineRunRecord,
  EngineSlateRun,
  EngineSlateStamp,
  EngineSpawnResult,
  EngineValidation,
  PythonEngineSlate,
  RunEngineSlateOpts,
  SlateResult,
  SpawnFn,
  SpawnPythonEngineOpts,
} from "./engineSlate.js";
export {
  contractViolations,
  ENGINE_CAUSE_DETAIL_MAX,
  ENGINE_DEFAULT_TIMEOUT_MS,
  ENGINE_TAIL_BYTES,
  // Aliased: `killProcessTree` is already this barrel's name for fixtures.ts's own
  // (different) process-tree killer.
  killProcessTree as killEngineProcessTree,
  PYTHON_EXIT_MEANING,
  pythonSlateToResult,
  runEngineSlate,
  spawnPythonEngine,
  validateEngineSlate,
} from "./engineSlate.js";
export type { GoalsV3Config } from "./env.js";
export {
  buildConfig,
  buildGoalsV3Config,
  loadEnv,
  loadLakeBaselineSamples,
  loadLakeBaselines,
  loadLakeHfa,
  validateConfig,
} from "./env.js";
// [refactor P1-3] feed-integrity stage (Rule 0.14) + consolidated SRL patterns
export type {
  FeedIntegrityVerdict,
  FixtureIntegrityResult,
  MarketsBlockEntry,
  SlateIntegrityReport,
} from "./feedIntegrity.js";
export {
  checkFixtureIntegrity,
  crossCheckHeadline1x2,
  detectSrlTwin,
  runFeedIntegrity,
  scanDuplicateBlocks,
} from "./feedIntegrity.js";
export type { FetchResult } from "./fixtures.js";
export {
  fetchFixtureByName,
  fetchTodaysFixtures,
  gameToFixtureJob,
  killProcessTree,
  resolvePythonBin,
  SPORT_TO_LEAGUE,
  toEngineWeather,
} from "./fixtures.js";
export type {
  FixtureReportFiles,
  FixtureWorkbookDeps,
  MarketRowGroup,
  XgCoverage,
} from "./fixtureWorkbook.js";
export {
  buildMarketRowGroups,
  computeXgCoverage,
  generateAndWriteFixtureWorkbook,
  listFixtureReportFiles,
  renderFixturesMarketsPage,
  renderFixturesWorkbook,
  renderMarketsWorkbook,
  TELEGRAM_FILE_BUDGET_BYTES,
  writeFixtureReportFiles,
  writeFixturesMarketsPage,
} from "./fixtureWorkbook.js";
export type { GoalsArtifact } from "./goalsArtifact.js";
export { readGoalsArtifact, writeGoalsArtifact } from "./goalsArtifact.js";
export type { GoalsFunnelOptions, GoalsFunnelResult } from "./goalsFunnel.js";
export { runGoalsFunnel, sportyEventToFixtureJob } from "./goalsFunnel.js";
export type { GoalsPreFilterResult } from "./goalsPreFilter.js";
export {
  DEFAULT_PRE_FILTER_POOL_SIZE,
  GOALS_RICH_LEAGUES,
  preFilterGoalsCandidates,
  scoreGoalsPotential,
} from "./goalsPreFilter.js";
export type { GoalsScreenResult } from "./goalsScreen.js";
export {
  DEFAULT_SCREEN_BATCH_SIZE,
  mergeScreenedCandidates,
  screenGoalsCandidates,
} from "./goalsScreen.js";
export type {
  V3Completeness,
  V3EnrichmentState,
  V3LineHitRates,
  V3MandatoryField,
} from "./goalsV3/completeness.js";
export {
  deriveLineHitRates,
  heightenedTrendsAligned,
  scoreCompleteness,
  V3_COMPLETENESS_WEIGHTS,
} from "./goalsV3/completeness.js";
export { applyCrossBatchVeto, crossBatchVetoKeys } from "./goalsV3/crossBatchVeto.js";
export type { V3Eligibility, V3EligibilityStatus } from "./goalsV3/eligibility.js";
export { classifyEligibility, GOALS_V3_WHITELIST } from "./goalsV3/eligibility.js";
export { byPredictabilityV3, scorePredictabilityV3 } from "./goalsV3/predictability.js";
export type { SlateArbiterVerdicts } from "./goalsV3/slateArbiter.js";
export {
  applySlateVerdicts,
  DEFAULT_GOALS_ARBITER_TIMEOUT_MS,
  reviewGoalsSlate,
  slateLegKey,
} from "./goalsV3/slateArbiter.js";
export type { CappedLogEntry, GoalsWorkbookInput } from "./goalsWorkbook.js";
export {
  generateAndWriteGoalsWorkbook,
  renderGoalsWorkbook,
  writeGoalsWorkbook,
} from "./goalsWorkbook.js";
// [2026-10-02 - ORACLE overhaul P0/G1] Golden replay loader (frozen 2026-10-02 slate).
export {
  buildGoldenIndex,
  GOLDEN_AS_SHIPPED_PATH,
  GOLDEN_DATE,
  GOLDEN_DAYS,
  GOLDEN_NOW_UTC,
  GOLDEN_SIDECAR_PATH,
  type GoldenDay,
  goldenDay,
  goldenEngineOpts,
  loadGoldenRecords,
  loadGoldenSidecar,
} from "./goldenReplay.js";
export type { GuardVerdict } from "./guardrails.js";
export { checkBlowoutFavorite, checkImplausibleEdge, checkLongShotTrap } from "./guardrails.js";
export { enrichWithH2H } from "./h2h.js";
export type { HardwareCapabilities } from "./hardware.js";
export { detectHardware, isGpuCapable } from "./hardware.js";
export type { LineupSummary } from "./lineups.js";
export { enrichWithLineups, findLineupSummary, loadLineupSummaries } from "./lineups.js";
export {
  detectLowScoringSignal,
  EXCLUDED_MARKETS,
  isExcludedMarket,
  LOW_SCORING_SUBSTITUTE_AH,
  LOW_VARIANCE_MARKETS,
  type LowVarianceMarket,
  modelProbForMarket,
  selectLowScoringSubstitute,
} from "./marketSelector.js";
export type { V3FieldPopulation, V3TrackedField } from "./marketsV3/completenessInputs.js";
export {
  formatPopulationLog,
  inspectEvent,
  summarizeFieldPopulation,
  V3_TRACKED_FIELDS,
} from "./marketsV3/completenessInputs.js";
export type { CrossCheckResult, CrossCheckVerdict } from "./marketsV3/goalsCrossCheck.js";
export {
  CROSSCHECK_DISAGREE_PENALTY,
  crossCheckGoalsPick,
  GOALS_CROSSCHECK_FAMILIES,
} from "./marketsV3/goalsCrossCheck.js";
export type {
  MarketsV3GateConfig,
  MarketsV3GateResult,
  MarketsV3SlateSummary,
} from "./marketsV3/pipeline.js";
export {
  buildMarketsV3GateConfig,
  gateMarketsV3Fixture,
  gateMarketsV3Slate,
} from "./marketsV3/pipeline.js";
export type { SlateGateOutcome, SlateGateSummary } from "./marketsV3/slateGate.js";
export { formatSlateGateLog, prefilterMarketsV3Jobs } from "./marketsV3/slateGate.js";
export type {
  MarketsV3SlateOutputs,
  MiniAccaAppendix,
  SlateMarketCoverage,
  TwoTierSlate,
  TwoTierSlateOptions,
} from "./marketsV3/slateOutputs.js";
export {
  buildManifestDeliveredSlate,
  buildMarketsV3SlateOutputs,
  buildMiniAccaAppendix,
  buildTwoTierSlate,
  curateActionableByV3Outputs,
  formatMarketCoverageNote,
  formatMiniAccaAppendix,
  rollupCoverage,
} from "./marketsV3/slateOutputs.js";
export type { NewsIntelYield } from "./newsIntel.js";
export { enrichWithNewsIntel, enrichWithNewsIntelReport } from "./newsIntel.js";
export {
  isSourceFresh,
  parseNewsIntelV2,
  type StructuredNewsItemV2,
  validateNewsItem,
} from "./newsV2.js";
// [Audit 2026] Odds-provider registry hooks (deferred item #14) — new bookmaker
// adapters register here instead of editing the chain.
export type { NormalizedOdds, OddsProvider } from "./oddsProviders.js";
export {
  buildOddsProviders,
  registerOddsProvider,
  runOddsChain,
} from "./oddsProviders.js";
// ── Oracle Bet Market & Deterministic Engine adapter (merged 2026-08-21) ────
export type { PlatformPrediction, SlateRunOptions } from "./oracleBetMarketSlate.js";
export {
  // [2026-09-05 Phase 7] banned/events gate helper — worker pre-filters
  // booking legs, runtime checks before the engine
  isBannedEventId,
  loadPlatformByFixture,
  runOracleBetMarketSlate,
  toOracleEngineFixture,
} from "./oracleBetMarketSlate.js";
export type { CounterLeg, LegVerdict, PuntLeg } from "./punt.js";
export {
  ADJUST_MIN_CONFIDENCE_DELTA,
  counterSlip,
  loadedSlipToJobs,
  rawLegToMarketSide,
} from "./punt.js";
export type { PuntDayState, PuntSlipState } from "./puntState.js";
export {
  markFulfilled,
  markPrompted,
  readPuntState,
  SLIP_LABELS,
  shouldReprompt,
} from "./puntState.js";
// [2026-11-11] `--recodes`: re-issue the codes a delivered day is missing from the
// artifacts on disk — never re-runs the engine, never mints a second code.
export {
  type MissingCode,
  mergeRecodedArtifact,
  missingCodeKinds,
  type RecodesOpts,
  type RecodesResult,
  recodesDay,
} from "./recodes.js";
export {
  aggregateGateReasons,
  aggregateSafetyKillCounts,
  CSS as REPORT_CSS,
  esc,
  pct,
  renderReport,
  writeReport,
} from "./report.js";
export type { GreenFlagSummary } from "./reportPatterns.js";
export {
  buildFixtureDataAnalysis,
  compareGreenFlagSummaries,
  slateGreenFlagProfile,
  summarizeGreenFlags,
} from "./reportPatterns.js";
export type { EnrichedResolutionRecord, ResolveResult } from "./resolveFixtures.js";
export {
  computeRealisedClv,
  computeSharpReferenceClv,
  formatClv,
  LEAGUE_TO_SPORT,
  resolveRecords,
} from "./resolveFixtures.js";
export type { PuntResult } from "./runPunt.js";
export { formatPuntResult, runPuntAnalysis } from "./runPunt.js";
export type {
  SelectionCandidate,
  SelectionResult,
  SelectionStats,
  SportyBetEvent,
  SportyBetEventDetail,
  SportyBetIndex,
} from "./selectFixtures.js";
export {
  DEFAULT_MAX_FIXTURES_PER_RUN,
  findSidecarDetail,
  findSportyBetEventId,
  loadSportyBetIndex,
  ORACLE_PRIORITY_LEAGUES,
  SPORTYBET_SIDECAR_PATH,
  scoreFixture,
  selectFixtures,
  sidecarKey,
} from "./selectFixtures.js";
export type { GoalsLeg, GoalsSelectionResult, GoalsSelectOptions } from "./selectGoals.js";
export {
  avgConceded,
  avgScored,
  computeMiniAccaStats,
  DEFAULT_GOALS_MIN_CONFIDENCE,
  DEFAULT_GOALS_MIN_IMPLIED,
  DEFAULT_GOALS_TARGET_LEGS,
  GOALS_MARKETS,
  goalsDataGate,
  INTL_TOURNAMENT_RE,
  pickSafestGoalsLeg,
  selectGoalsAccumulator,
} from "./selectGoals.js";
// [2026-10-28 D9] Natural-English Telegram agent (Sonnet plans over a fixed action registry).
export {
  ACTIONS as SFPT_ACTIONS,
  type ActionName as SfptActionName,
  type ActionOutput as SfptActionOutput,
  type AuditEntry as SfptAuditEntry,
  buildAnswerPrompt,
  buildPickMapPrompt,
  buildPlanPrompt,
  type ChatDeps as SfptChatDeps,
  type CliResult as SfptCliResult,
  callClaudeCli,
  formatChunks,
  isBareBookingCode,
  keywordFallback,
  marketToKey,
  numbersGrounded,
  type PickInput as SfptPickInput,
  parsePastedPicks,
  parsePlan,
  resolvePicks,
  runSfptChat,
  SONNET_MODEL,
} from "./sfptChat.js";
export type {
  ShadowDiff,
  ShadowDiffCtx,
  ShadowFixtureSplit,
  ShadowPair,
  ShadowRow,
} from "./shadowDiff.js";
export { diffSlates, shadowDiffPath, writeShadowDiff } from "./shadowDiff.js";
export type { SharpFeedContext, SharpOddsRecord } from "./sharpFeed.js";
export {
  computeSharpFeedCoverage,
  DEFAULT_SHARP_FEED_TIMEOUT_MS,
  fetchSharpFairPrice,
  SHARP_ODDS_STORAGE_KEY,
  sharpOddsRecordId,
} from "./sharpFeed.js";
export {
  type AdaptedShippedRows,
  adaptShippedRows,
  formatShippedBankers,
  loadShippedSlate,
  type ShippedSlate,
  type ShippedSlateSource,
  shippedRowDropReason,
  shippedRowToBet,
  shippedSlatePath,
} from "./shippedSlate.js";
export {
  countSelectedRows,
  restoreSlateBackup,
  shouldPreservePreviousSlate,
  slateBackupPath,
  writeSlateGuarded,
} from "./slateFileGuard.js";
// [S0 settlement-shelf revival] shipped-slate → AnalysisRecord bridge.
export type { ShippedSlateRow, SlateBridgeResult } from "./slateSettlementBridge.js";
export { slateFixtureId, slateRowsToAnalysisRecords } from "./slateSettlementBridge.js";
export { blendRecencyScored, MIN_PLAYED_FOR_OVERRIDE } from "./sportyBetStats.js";
export {
  isSrlTeamName,
  isSrlVirtualLabel,
  SRL_TEAM_SUFFIX_RE,
  SRL_VIRTUAL_RE,
  stripSrlSuffix,
} from "./srlPatterns.js";
// [2026-08-29 W3 — ONE orchestration] The single Top-39 pipeline (worker cron
// AND CLI shim both call this; the engine remains the only analyst).
export {
  // [2026-11-11] Outage seams: one booking call gets a bounded wait for the live
  // book, and a slip is retried only when every failure was the wire.
  outageCauseOf,
  type RenderTop39Input,
  type RenderTop39Result,
  // [2026-11-11] The renderer block, extracted so `--recodes` can re-render a
  // delivered day from the artifact on disk (same prep, split and gzip policy).
  renderTop39Html,
  runTop39Pipeline,
  type Top39PipelineOpts,
  type Top39PipelineResult,
  waitForLiveBook,
} from "./top39Pipeline.js";
// [2026-08-25 M8 collapse] runtime/betCandidates.ts DELETED — pick ranking lives
// solely in the engine (selectedTop39). BetCandidate/summarizeTopPicks survive
// as delivery-formatting helpers in topBankers.ts; rankBetCandidates is retired.
export type { BankerCandidate, BetCandidate } from "./topBankers.js";
export {
  buildTopBankers,
  computeBankerConviction,
  formatTopBankers,
  renderTopBankersHtml,
  STAKE_CLASS_L_MAX_PCT,
  STAKE_CLASS_L_PCT,
  STAKE_CLASS_X_PCT,
  summarizeTopPicks,
  TOP_BANKERS_COUNT,
} from "./topBankers.js";
// [2026-09-17 E10 — v3 G-10] Validation harness (V-1/V-2/V-3 board gate).
export {
  deterministicSample,
  extractPriceCatalogue,
  type HarnessCheck,
  type HarnessChecklist,
  type HarnessInput,
  type HarnessMode,
  type HarnessResult,
  type HarnessRow,
  type HarnessSample,
  loadHarnessChecklist,
  parseHarnessMode,
  type RederivedCounters,
  rederiveConfluence,
  runValidationHarness,
} from "./validationHarness.js";
// [2026-09-14 E8 — v3 W] Web-gate status + deviation-risk derivation.
export {
  type DeviationRiskRow,
  deviationRiskRows,
  WEB_GATE_PROVIDERS,
  type WebGateResult,
  type WebGateStatus,
  webGateStatus,
} from "./webGate.js";
// [merge 2026-10-04] The golden-replay re-export below used to sit HERE as well
// as in its alphabetical position above. Git auto-merged this file - it never
// conflicted, so no one owned it - and kept BOTH sides' block, which produced 12
// TS2300 "Duplicate identifier" errors. The alphabetical one is kept because it
// sorts with the other `g*` exports and it is the copy main wrote; this one is
// gone. A duplicate export block is silent in review because the file looks
// unchanged at a glance and both halves read correctly in isolation.
