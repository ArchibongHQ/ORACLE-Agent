/**
 * [2026-08-29 W3 — ONE orchestration] The single Top-39 pipeline shared by the
 * worker cron and the CLI shim. Before this file, apps/worker/src/
 * oracleBetCandidates.ts and packages/runtime/scripts/top39_runner.mjs each
 * wired the engine with slightly different opts (news/platform/consensus/
 * calibration) — the exact divergence the single-engine architecture law
 * forbids. Every consumer now calls THIS function; the engine
 * (oracleBetMarketEngine.ts) remains the only analyst.
 *
 * Responsibilities (all IO lives here, not in the engine):
 *   1. load the SportyBet index for the date
 *   2. assemble engine opts: news intel, lake baselines, consensus, platform
 *      predictions, calibration factor (all fail-open when absent)
 *   3. run the engine slate ONCE
 *   4. persist .tmp/top39_final_{date}.json + an immutable timestamped archive
 *      (the settlement seeder joins against the archive, never the overwriteable
 *      primary — the Aug-28 lesson)
 *   5. render the HTML report (render_top39_html.py) and return its path
 */
import { spawn } from "node:child_process";
import {
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  rmSync,
  statSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import { join } from "node:path";
import { gzipSync } from "node:zlib";
import {
  CONTRACT_VERSION,
  MARKET_TYPE_SET,
  OD1_BANKER_EV_TOLERANCE,
  parseStrongBar,
  resetStrongBar,
  setStrongBar,
  sideOfMarket,
  valueEvFloorFor,
  varianceBandFor,
} from "@oracle/engine";
import { pruneDailyArtifacts } from "./artifactRetention.js";
import { bindStakeGrade, gradeRow, strengthIndex, tallyScoreToCount } from "./confidenceGrade.js";
import { type CaptionSlip, formatDeliveryCaption, formatNoBetCaption } from "./deliveryCaption.js";
import { applyDualKey, type DualKeyBoardRow, dualKeyLogLine } from "./dualKey.js";
import {
  archiveSidecar,
  buildEngineInputs,
  countReportedFixtures,
  engineBannedEventIds,
  engineOutDir,
  engineSlatePath,
  readLedgerN,
  resolveEngineMode,
  resolveEngineTimeoutMs,
  sidecarSha256,
  verifierEnabled,
  writeEngineInputs,
} from "./engineSeam.js";
import {
  type AnalystMode,
  methodFilePath,
  runEngineSlate,
  type SpawnFn,
  verifyFilePath,
} from "./engineSlate.js";
import { splitHtmlIntoParts, TELEGRAM_HTML_BUDGET_BYTES } from "./fixtureWorkbook.js";
import { buildGovernance } from "./governance.js";
import {
  buildNewsByTeam,
  isBannedEventId,
  loadLakeBaselines,
  loadPlatformByFixture,
  loadSportyBetIndex,
} from "./index.js";
import { degradedInputsSuffix, readInputHealth, withInputHealth } from "./inputHealthMeta.js";
import { kickoffGateCensus, stampKickoffGateRow } from "./kickoffGate.js";
import { buildLearningRows } from "./learningLoop.js";
import {
  applyMarketTypeCap,
  type BookingSafetyParams,
  bookSlipWithSafety,
  createLiveFetchCache,
  directiveWinOrPushProb,
  isTransportFetchReason,
  type LiveFetchCache,
  type LiveUnverified,
  loadBookingSafetyParams,
  type RepriceRow,
  repriceBoardRows,
  resolveOutageWaitMs,
  resolveRepriceMode,
  type SafetyDrop,
  type SafetyLeg,
} from "./reprice.js";
import { SPORTYBET_SIDECAR_PATH } from "./selectFixtures.js";
import {
  preservedBoardCaption,
  readPreservedBoardRows,
  readPreservedBoardSummary,
  writeSlateGuarded,
} from "./slateFileGuard.js";
import {
  ALL_SLIP_KINDS,
  BOOKING_CODE_MAX_LEGS,
  type BookingCode,
  baseKindOf,
  bookingBudgetMs,
  bookingMaxPicks,
  bookingPriorityOf,
  bookLongShotsEnabled,
  buildBookingCodes,
  buildMethodSlipCodes,
  buildSlipPolicy,
  buildSlipTicketPicks,
  derivedNameOf,
  goalRichOverFloorOf,
  isDerivedKind,
  isEvidenceLayout,
  isLongShotKind,
  isPushCapableMarketType,
  isSevenKind,
  isStatsLayout,
  isThemedKind,
  isV6Kind,
  legBookingRules,
  type MethodFileLike,
  methodLegIndex,
  methodLegKey,
  methodSlipMetaOf,
  methodSlipsOf,
  pushAwareEvOf,
  pushProbOf,
  recordCandidatesOf,
  resolveSlipPolicyMode,
  type SlipKey,
  type SlipLeg,
  type SlipRuleConstants,
  shouldBookSlip,
  slipFairJoint,
  slipKeysOf,
  slipKindsOf,
  slipNameOf,
  slipOrderRank,
  type TrimmedLeg,
  usesMetaSlipMaths,
} from "./slipPolicy.js";
import {
  deterministicSample,
  extractPriceCatalogue,
  type HarnessResult,
  type HarnessRow,
  type HarnessSample,
  loadHarnessChecklist,
  parseHarnessMode,
  pythonTallySample,
  runValidationHarness,
} from "./validationHarness.js";
import { deviationRiskRows, type WebGateResult, webGateStatus } from "./webGate.js";

/** Mirrors oracleBetMarketSlate's teamSlugOf — the platform_preds sidecar
 *  keys are slug|slug, so coverage lookups must match exactly. */
function teamSlugOf(team: string): string {
  const lowered = team.toLowerCase().trim();
  let s = "";
  for (const ch of lowered) s += /[\p{L}\p{N}]/u.test(ch) ? ch : "_";
  while (s.includes("__")) s = s.replace(/__/g, "_");
  return s.replace(/^_+|_+$/g, "");
}

// ── [2026-10-04 P8 — ORACLE_ENGINE] ─────────────────────────────────────────
// The Python engine is wired through the `runEngineSlate` facade (engineSlate.ts)
// and the ORACLE_ENGINE flag (`ts | shadow | python`, engineSeam.ts). The old
// pre-slate `runPythonEngineBoard` + agreement-first reorder
// (`applyPythonBoardAgreement`) are DELETED: a second engine may no longer
// silently reorder the TS board (owner ruling 2026-10-03, "one engine, one
// truth"). `ORACLE_PYTHON_ENGINE=on` still maps to `shadow` in resolveEngineMode.

/** Read the legacy `oracle_indep_run` board artifact for the date. Null on any
 *  miss (missing file, malformed JSON, no top39 array). Only the crown-replay
 *  accrual reads it now — it never touches the delivered board. */
export function loadPythonBoard(root: string, date: string): Array<Record<string, unknown>> | null {
  try {
    const p = join(root, ".tmp", "oracle_engine", `oracle_indep_top39_${date}.json`);
    if (!existsSync(p)) return null;
    const parsed = JSON.parse(readFileSync(p, "utf8")) as { top39?: unknown };
    return Array.isArray(parsed.top39) ? (parsed.top39 as Array<Record<string, unknown>>) : null;
  } catch {
    return null;
  }
}

// ── [Phase 4 — dual-key second-key wiring (SHADOW ONLY by default)] ───────────
// `ORACLE_DUALKEY=off|shadow|on` (legacy `ORACLE_DUAL_KEY` accepted as an
// alias; `ORACLE_DUALKEY` wins when both are set). Default `shadow`: the
// verdict is computed and logged, nothing is withheld. Unrecognised ⇒
// `shadow` — fail-safe toward visibility, never toward silent withholding
// (`on`) or silent pass-through (`off`).
export type DualKeyPipelineMode = "off" | "shadow" | "on";

export function resolveDualKeyMode(raw: string | undefined): DualKeyPipelineMode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "off" || v === "shadow" || v === "on") return v;
  return "shadow";
}

/** The raw value that `resolveDualKeyMode` did not recognise (empty when the
 *  value was valid or unset) — the caller logs it once. */
export function dualKeyPipelineWarning(raw: string | undefined): string {
  const v = (raw ?? "").trim();
  if (v === "" || resolveDualKeyMode(raw) === v.toLowerCase()) return "";
  return `[pipeline] ORACLE_DUALKEY=${v} unrecognised — default "shadow" kept (off|shadow|on)`;
}

/** Read the Python engine's decided slate (`slate_{date}.json` in the
 *  artifact root) and return its shipped rows (`selectedTop39`, falling back
 *  to `top39`). Null on any miss — missing file, malformed JSON, a slate for
 *  a different date (a concurrent run's file must never gate this run), or no
 *  rows. Null ⇒ the gate keeps every TS row and stamps `singleEngine`. */
export function readPythonSlateBoard(
  tmpRoot: string,
  date: string
): Array<Record<string, unknown>> | null {
  try {
    const p = engineSlatePath(tmpRoot, date);
    if (!existsSync(p)) return null;
    const parsed = JSON.parse(readFileSync(p, "utf8")) as {
      date?: unknown;
      selectedTop39?: unknown;
      top39?: unknown;
    };
    if (parsed.date !== date) return null;
    for (const list of [parsed.selectedTop39, parsed.top39]) {
      if (Array.isArray(list) && list.length > 0) {
        return list as Array<Record<string, unknown>>;
      }
    }
    return null;
  } catch {
    return null;
  }
}

const normTeam = (s: unknown): string =>
  String(s ?? "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();

// ── [Phase 3.4 observability — python-engine health] ────────────────────────
/** One recorded pre-slate Python-engine run: did its board load? */
export interface PythonEngineRun {
  date: string;
  ok: boolean;
}

export interface PythonEngineHealth {
  /** Runs considered (last `PYTHON_ENGINE_HEALTH_WINDOW`). */
  n: number;
  /** Runs where the board failed to load (TS-only fallback). */
  fallbacks: number;
  /** fallbacks / n (0 when n === 0). */
  fallbackRate: number;
  /** True when the recent fallback rate warrants an alert. */
  alert: boolean;
}

/** Rolling window considered by the health verdict (≈ two weeks of daily runs). */
export const PYTHON_ENGINE_HEALTH_WINDOW = 14;
/** Minimum recorded runs before an alert can fire (avoid day-1 noise). */
export const PYTHON_ENGINE_ALERT_MIN_RUNS = 5;
/** Fallback-rate (fraction) at/above which the alert trips. */
export const PYTHON_ENGINE_ALERT_FALLBACK_RATE = 0.5;
/** Retained history depth on disk (a superset of the considered window). */
export const PYTHON_ENGINE_HISTORY_CAP = 60;

/** Pure: summarise a run history into a health verdict. Only the most recent
 *  `window` runs are considered, and an alert fires only with enough samples
 *  AND a fallback rate at/above the threshold — so a single bad day cannot
 *  trip it, but a silent, sustained fallback (Python engine failing while TS
 *  carries the board) surfaces instead of looking like a healthy run. */
export function pythonEngineHealth(
  history: readonly PythonEngineRun[],
  window: number = PYTHON_ENGINE_HEALTH_WINDOW
): PythonEngineHealth {
  const recent = history.slice(-Math.max(1, window));
  const n = recent.length;
  const fallbacks = recent.reduce((s, r) => s + (r.ok ? 0 : 1), 0);
  const fallbackRate = n > 0 ? fallbacks / n : 0;
  const alert =
    n >= PYTHON_ENGINE_ALERT_MIN_RUNS && fallbackRate >= PYTHON_ENGINE_ALERT_FALLBACK_RATE;
  return { n, fallbacks, fallbackRate, alert };
}

/** Status-artifact path for the rolling health window. */
export function pythonEngineStatusPath(root: string): string {
  return join(root, ".tmp", "oracle_engine", "python_engine_status.json");
}

/** Pure: merge one run into a history, de-duping by date (a re-run of the same
 *  date replaces its earlier entry) and capping the retained depth. */
export function appendPythonEngineRun(
  history: readonly PythonEngineRun[],
  run: PythonEngineRun,
  cap: number = PYTHON_ENGINE_HISTORY_CAP
): PythonEngineRun[] {
  const without = history.filter((h) => h.date !== run.date);
  return [...without, run].slice(-Math.max(1, cap));
}

/** Read the rolling history (never throws — [] on any miss or malformed file). */
export function readPythonEngineHistory(root: string): PythonEngineRun[] {
  try {
    const parsed = JSON.parse(readFileSync(pythonEngineStatusPath(root), "utf8")) as {
      runs?: unknown;
    };
    if (!Array.isArray(parsed.runs)) return [];
    return parsed.runs.filter(
      (r): r is PythonEngineRun =>
        typeof r === "object" &&
        r !== null &&
        typeof (r as PythonEngineRun).date === "string" &&
        typeof (r as PythonEngineRun).ok === "boolean"
    );
  } catch {
    return [];
  }
}

/** Append this run's outcome and return the health verdict. Best-effort I/O:
 *  a write failure is swallowed — the monitor is a convenience, never a gate. */
export function recordPythonEngineRun(root: string, date: string, ok: boolean): PythonEngineHealth {
  const history = appendPythonEngineRun(readPythonEngineHistory(root), { date, ok });
  try {
    mkdirSync(join(root, ".tmp", "oracle_engine"), { recursive: true });
    writeFileSync(
      pythonEngineStatusPath(root),
      `${JSON.stringify({ runs: history }, null, 1)}\n`,
      "utf8"
    );
  } catch {
    // best-effort: monitoring must never break the pipeline
  }
  return pythonEngineHealth(history);
}

// ── [Crown-replay accrual] Per-fixture candidate-set archive ────────────────
// tools/replay_crown.py (PROMOTION_CHECKLIST §Crown-mode shadow procedure)
// replays support-mode vs ev-mode crowns over RECORDED per-fixture candidate
// sets at .tmp/oracle_engine/replay_sets/<date>.json. Nothing wrote those sets,
// so the ">=20 slate-dirs" replay had no input and history could not start.
// This block is that writer.
//
// The recorded pool is the PYTHON board's own rows (top39 + reserves): those
// carry the full crown contract (familyGroup/marketId/weightedSupport/
// edgePpShrunk/score/bookOdds/ev/evShrunk). The TS slate rows do NOT (no
// weightedSupport, no edgePpShrunk, no marketId), and an under-specified pool
// is worse than no pool: ev-mode ranks on edgePpShrunk, so a TS-only pool would
// crown nothing and then report a vacuous ""=="" mode agreement. Rows that
// lack the contract are therefore COUNTED and dropped — never guessed at, and
// never fabricated as zeros (an absent ev is omitted, not written as 0).
export function replaySetsDir(root: string): string {
  return join(root, ".tmp", "oracle_engine", "replay_sets");
}

/** How many days of board archives to keep. 14 covers the settlement-lag
 *  window (yesterday's board settles today, and a re-run may still need the
 *  previous run's copy); older dates are unreachable history. Override with
 *  ORACLE_ARCHIVE_RETENTION_DAYS; 0 disables the age cut entirely. */
export const ARCHIVE_RETENTION_DAYS = 14;

/** Applies the two archive rules after every board write: one archive per board
 *  date (newest run wins) and nothing older than the retention window.
 *
 *  Pure enough to test: takes the directory, reads filenames, unlinks. Returns
 *  the paths it removed so a caller (or a test) can assert on them. Never
 *  throws — a failed prune must not fail the run that just produced a card. */
export function pruneBoardArchives(
  archiveDir: string,
  nowMs: number = Date.now(),
  retentionDays: number = Number(
    process.env.ORACLE_ARCHIVE_RETENTION_DAYS ?? String(ARCHIVE_RETENTION_DAYS)
  )
): string[] {
  const removed: string[] = [];
  try {
    const cutoff = nowMs - retentionDays * 86_400_000;
    const byBoardDate = new Map<string, string[]>();
    for (const name of readdirSync(archiveDir)) {
      const m = /^top39_final_(\d{4}-\d{2}-\d{2})_/.exec(name);
      if (!m) continue;
      const list = byBoardDate.get(m[1]!) ?? [];
      list.push(name);
      byBoardDate.set(m[1]!, list);
    }
    for (const [boardDate, names] of byBoardDate) {
      // Newest by mtime wins; ties broken by name so the outcome is
      // deterministic rather than filesystem-order dependent.
      names.sort(
        (a, b) =>
          statSync(join(archiveDir, b)).mtimeMs - statSync(join(archiveDir, a)).mtimeMs ||
          b.localeCompare(a)
      );
      const expired = retentionDays > 0 && new Date(`${boardDate}T00:00:00Z`).getTime() < cutoff;
      const doomed = expired ? names : names.slice(1);
      for (const name of doomed) {
        try {
          unlinkSync(join(archiveDir, name));
          removed.push(name);
        } catch {
          /* another run got there first, or the file is locked: not fatal */
        }
      }
    }
  } catch {
    /* archive dir unreadable: keep the card, skip the housekeeping */
  }
  return removed;
}

/** Accrual kill-switch, ORACLE_REPLAY_ACCRUAL=off|false|0 (default ON — the
 *  accrual is the whole point of the block; the switch exists so the owner can
 *  stop writing without a code change). */
export function replayAccrualEnabled(raw: string | undefined): boolean {
  const v = (raw ?? "").trim().toLowerCase();
  return v !== "off" && v !== "false" && v !== "0";
}

/** Read the Python board's RESERVES — candidates that qualified but missed the
 *  top-39 cut, i.e. the rest of the pool the crown actually saw. Deliberately
 *  its own loader rather than an extra key on loadPythonBoard: that function's
 *  return shape is pinned by the pre-slate merge call site and its tests, and
 *  the crown pool wants MORE rows than the board merge does. Null on any miss. */
export function loadPythonBoardReserves(
  root: string,
  date: string
): Array<Record<string, unknown>> | null {
  try {
    const p = join(root, ".tmp", "oracle_engine", `oracle_indep_top39_${date}.json`);
    if (!existsSync(p)) return null;
    const parsed = JSON.parse(readFileSync(p, "utf8")) as { reserves?: unknown };
    return Array.isArray(parsed.reserves)
      ? (parsed.reserves as Array<Record<string, unknown>>)
      : null;
  } catch {
    return null;
  }
}

/** One recorded candidate in the shape replay_crown.py's crown_fixture reads.
 *  ev/evShrunk are optional because they are absent on a row that never had
 *  them — the crown's EV means stay honest rather than counting a fake 0. */
export interface ReplayCandidate {
  familyGroup: string;
  marketId: string;
  weightedSupport: number;
  edgePpShrunk: number;
  score: number;
  bookOdds: number;
  ev?: number;
  evShrunk?: number;
  marketName: string;
  specifier: string;
  selection: string;
  origin: "top39" | "reserve";
}

export interface ReplayFixtureSet {
  /** `${home} v ${away}` — the label replay_crown.py keys its champion map on. */
  fixture: string;
  home: string;
  away: string;
  league: string | null;
  candidates: ReplayCandidate[];
}

export interface ReplaySetsPayload {
  date: string;
  generatedAt: string;
  producer: string;
  consumer: string;
  /** The crown contract this file carries, stated in the artifact itself. */
  contract: string[];
  census: {
    rowsIn: number;
    fixtures: number;
    candidates: number;
    /** Rows dropped for lacking the crown contract (or a fixture identity). */
    skippedRows: number;
    /** Fixtures whose every row was dropped ⇒ no pool recorded for them. */
    skippedFixtures: number;
  };
  fixtures: ReplayFixtureSet[];
}

const REPLAY_CROWN_CONTRACT = [
  "familyGroup",
  "marketId",
  "weightedSupport",
  "edgePpShrunk",
  "score",
  "bookOdds",
  "ev",
  "evShrunk",
];

function replayNum(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function replayText(v: unknown): string {
  return typeof v === "string" ? v.trim() : String(v ?? "").trim();
}

/** Pure: build one date's replay payload from the Python board's candidate
 *  rows. No clock, no I/O (the caller passes generatedAt) — this is the test
 *  seam for the writer's shape. Rows keep first-seen order (top39 before
 *  reserves), fixtures keep first-seen order, so two runs of the same board
 *  produce byte-identical files. */
export function buildReplaySets(
  date: string,
  top39: ReadonlyArray<Record<string, unknown>>,
  opts?: { reserves?: ReadonlyArray<Record<string, unknown>>; generatedAt?: string }
): ReplaySetsPayload {
  const reserves = opts?.reserves ?? [];
  const pools = new Map<string, ReplayFixtureSet>();
  const seen = new Set<string>();
  let candidates = 0;
  let skippedRows = 0;
  for (const [origin, rows] of [
    ["top39", top39],
    ["reserve", reserves],
  ] as Array<["top39" | "reserve", ReadonlyArray<Record<string, unknown>>]>) {
    for (const row of rows) {
      const home = replayText(row.home);
      const away = replayText(row.away);
      const familyGroup = replayText(row.familyGroup);
      const weightedSupport = replayNum(row.weightedSupport);
      const edgePpShrunk = replayNum(row.edgePpShrunk);
      const score = replayNum(row.score);
      const bookOdds = replayNum(row.bookOdds);
      if (!home || !away || !familyGroup) {
        skippedRows++;
        continue;
      }
      // The four fields BOTH crown modes rank on. Without them the row cannot
      // be ranked honestly in either mode, so it is dropped, not zero-filled.
      if (weightedSupport == null || edgePpShrunk == null || score == null || bookOdds == null) {
        skippedRows++;
        continue;
      }
      const marketName = replayText(row.marketName);
      const specifier = replayText(row.specifier);
      const selection = replayText(row.selection);
      const marketId = replayText(row.marketId);
      // De-dup: the same candidate can reach both lists when a re-run reshuffles
      // the top-39 cut — one pool entry per candidate, never two.
      const rowKey = `${home}|${away}|${marketId}|${marketName}|${specifier}|${selection}`;
      if (seen.has(rowKey)) continue;
      seen.add(rowKey);
      const ev = replayNum(row.ev);
      const evShrunk = replayNum(row.evShrunk);
      const candidate: ReplayCandidate = {
        familyGroup,
        marketId,
        weightedSupport,
        edgePpShrunk,
        score,
        bookOdds,
        ...(ev != null ? { ev } : {}),
        ...(evShrunk != null ? { evShrunk } : {}),
        marketName,
        specifier,
        selection,
        origin,
      };
      const key = `${normTeam(home)}|${normTeam(away)}`;
      const pool = pools.get(key);
      if (pool) {
        pool.candidates.push(candidate);
      } else {
        const league = replayText(row.league);
        pools.set(key, {
          fixture: `${home} v ${away}`,
          home,
          away,
          league: league || null,
          candidates: [candidate],
        });
      }
      candidates++;
    }
  }
  const fixtures = [...pools.values()];
  return {
    date,
    generatedAt: opts?.generatedAt ?? new Date().toISOString(),
    producer: "packages/runtime/src/top39Pipeline.ts (buildReplaySets)",
    consumer: "tools/replay_crown.py --sets-dir .tmp/oracle_engine/replay_sets",
    contract: [...REPLAY_CROWN_CONTRACT],
    census: {
      rowsIn: top39.length + reserves.length,
      fixtures: fixtures.length,
      candidates,
      skippedRows,
      skippedFixtures: top39.length + reserves.length - candidates - skippedRows,
    },
    fixtures,
  };
}

/** Persist one date's replay sets. Best-effort by contract: any failure
 *  returns null (the card still ships) and a non-date string is refused
 *  outright, so a bad `date` can never escape the sets directory. */
export function writeReplaySets(
  root: string,
  date: string,
  payload: ReplaySetsPayload
): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return null;
  try {
    const dir = replaySetsDir(root);
    mkdirSync(dir, { recursive: true });
    const p = join(dir, `${date}.json`);
    writeFileSync(p, `${JSON.stringify(payload, null, 2)}\n`, "utf8");
    return p;
  } catch {
    return null;
  }
}

/** [2026-10-25 "a failure card is still a card"] The page a harness-blocked
 *  board ships instead of nothing.
 *
 *  The board-scope gate withholds the BOARD, not the fact that the day happened:
 *  the owner still gets an HTML document, and it says exactly which check refused
 *  the board and why. Picks, ranking, reserves and the raw scrape are emptied —
 *  a withheld page must never leak the rows the gate declined to certify, and a
 *  full card's raw dump is ~140MB, which is not why anyone opens a failure card.
 *  Everything evidential (validationHarness, fixtureReports, engineMeta,
 *  verdictTable) is kept, so the page is diagnosable on a phone.
 *
 *  Pure — exported for tests (packages/runtime/test/withheldBoard.test.ts). */
export function withheldBoardView(
  payload: Record<string, unknown>,
  boardFailures: ReadonlyArray<{ code: string; detail?: string }>
): Record<string, unknown> {
  const codes = boardFailures.map((c) => c.code);
  const cause =
    "board withheld by the validation harness" +
    (codes.length > 0 ? ` (${codes.join(", ")})` : "") +
    (boardFailures[0]?.detail ? `: ${boardFailures[0].detail}` : "");
  // [2026-11-22] The booked slips are dropped too: a withheld view must never
  // carry booking codes the gate refused to certify.
  const { slipPolicy: _withheldSlips, ...rest } = payload;
  return {
    ...rest,
    selectedTop39: [],
    top39: [],
    strengthIndex: [],
    reserves: [],
    rawFixtures: [],
    noBet: true,
    noBetCause: cause,
  };
}

export interface Top39PipelineResult {
  date: string;
  jsonPath: string;
  archivePath: string | null;
  htmlPath: string | null;
  /** [2026-09-12 — 413 delivery fix] Deliverable HTML paths — [htmlPath] when
   *  the page fits the Telegram budget, else the -part{i}of{n} split files
   *  (never the oversized primary). Sender loops these instead of one file. */
  htmlPartPaths: string[];
  viableCount: number;
  selectedCount: number;
  /** [2026-09-14 E8 — v3 W] Web-gate status (VERIFIED / PARTIAL(n/m) /
   *  BLOCKED) + the unverified deviation-risk rows the audit header lists. */
  webGate?: WebGateResult;
  deviationRiskRows?: Array<{
    home: string;
    away: string;
    market: string;
    risk: string;
    basis: string;
  }>;
  /** [2026-09-17 E10 — v3 G-10] Validation-harness verdict (shadow reports;
   *  live board-scope FAIL blocks the render, row-scope failures quarantine). */
  harness?: HarnessResult;
  harnessFailed?: boolean;
  /** [2026-09-17 E10b] Rows withheld by the quarantine (0 unless enforced). */
  quarantinedCount?: number;
  /** [2026-10-04 P8] Dual-key receipt: Python rows + rows in agreement with the
   *  TS board (shadow diff counts) or the Python board itself (python mode).
   *  Absent when Python produced no valid board this run (single-engine day). */
  pythonBoard?: { rows: number; agreed: number };
  /** [2026-10-04 P8] Which engine decided the board (ORACLE_ENGINE). */
  engine?: {
    mode: "ts" | "shadow" | "python" | "hfpts";
    used: "ts" | "python";
    fallback?: { cause: string; detail: string };
    shadowDiffPath?: string | null;
  };
  /** [2026-10-02 — overhaul B3/R3] The delivery caption, built here (pure, in
   *  deliveryCaption.ts) so the worker never hand-rolls one and the codes can
   *  never be dropped on the way to Telegram. Rendered WITHOUT the booked code
   *  strings at this point — those only exist after the booking step — so the
   *  worker calls `withBookingCodes()` on it. */
  caption: string;
  /** The slip codes, for the worker to merge with the booking artifact. */
  slipCodes: Array<{
    kind: string;
    label: string;
    legs: number;
    combinedOdds: number;
    hitProbModel: number;
    hitProbFair: number | null;
    evModel: number;
  }>;
  /** 0 qualifying picks ⇒ the B4 NO-BET card. A successful delivery.
   *  [2026-10-03 X5] Measured on the SHIPPED board, so a quarantine that
   *  empties the board reads as a no-bet day rather than an empty card. */
  noBet: boolean;
  /** [2026-10-03 X5] Why the board is empty (absent when rows shipped). */
  noBetCause?: string;
  /** [2026-10-04] True when the empty-slate guard kept an earlier good board:
   *  `caption`/`jsonPath`/HTML describe that board, `noBet` is false. */
  boardPreserved?: boolean;
  /** [W5a — METHOD §10.7] Per-slip booking-safety record: every leg dropped
   *  before/after booking (fixture, reason, stale vs live odds) so the report
   *  can show it. Absent when no slip was booked through the safety loop. */
  bookingSafety?: {
    params: BookingSafetyParams;
    slips: Array<{
      kind: string;
      rounds: number;
      exhausted: boolean;
      drops: SafetyDrop[];
      /** Legs kept although their live price could not be fetched. */
      unverified?: LiveUnverified[];
    }>;
  };
  /** [W5c — METHOD §10] Directive mode only: the five slips' booking outcome
   *  (code string or the reason there is none), in delivery order. The caption
   *  reads the codes from here; the renderer reads them from `booking_<date>.json`. */
  bookedCodes?: DirectiveBookedCode[];
  /** [W5b] Operational alerts raised while building the slate (engine failure,
   *  verifier disagreement / UNVERIFIED, ...) — `slate.engineAlerts`. Absent = none. */
  engineAlerts?: string[];
}

/** [2026-10-05] An AH-shaped market type (`ah_home_minus125`) that is not in the
 *  contract vocabulary. The settlement grader refuses such codes (its AH digit
 *  table is the contract's; an unknown code is never guessed), so a leg carrying
 *  one must not reach a booking slip. No emitter of such a code was found — the
 *  Python engine's `rung_market_type` / `_ah_type` refuse them and
 *  `contractViolations` rejects unknown types at the engine seam — so this is a
 *  last-line filter at the booking surface, not a fix for a known producer. */
export function isNonContractAhType(marketType: string | null | undefined): boolean {
  return (
    typeof marketType === "string" &&
    /^ah_(home|away)_(plus|minus)\d+$/.test(marketType) &&
    !MARKET_TYPE_SET.has(marketType)
  );
}

/* ══ [W5c — METHOD §10 / §10.7] Directive-mode booking ═══════════════════════
 *
 * Plain English: in directive mode the Python method has already decided which
 * legs sit on which of the twelve slips (ELITE, GOALS_RICH, OVER15, AH, INSURANCE,
 * MORNING, EVENING, LONGSHOTS, RANDOM, GOALS_FAV, DC12, CORNERS - METHOD_VERSION
 * 2026-10-12.2, §18; the reference profile still emits the older five BANKERS,
 * GOALS, GOALRICH, ACCA39, FULL, which book as before) and, for every leg,
 * written the exact SportyBet outcome to bet as `book_as`
 * {market_name, specifier, selection_desc}. This block books those slips
 * as-is - it never re-picks membership - and proves, against the LIVE SportyBet
 * market list, that the outcome it bound is the `book_as` one before a code is
 * kept. A leg whose live bind differs from `book_as` (or that cannot be mapped,
 * or that the verifier dropped) is dropped and the next-ranked leg of THAT slip
 * refills it; a leg is never re-bound to a different market. Everything is
 * written to `booking_<date>.json` (before the report renders) so the HTML and
 * the caption read the same codes. */

/** `book_as` of a method candidate: the SportyBet outcome to bet. */
export interface BookAsTriple {
  market_name: string;
  specifier: string;
  selection_desc: string;
  odds?: number;
}

/** One method candidate's booking identity (from `records[].pick` / `.candidates[]`). */
interface DirectiveBind {
  bookAs: BookAsTriple;
  /** The (cat, side) pair `mapMarket` binds the leg with. */
  cat: string;
  side: string;
}

/** A slip leg that carries its booking identity through the safety loop.
 *  `bookAs` is the engine's exact SportyBet outcome (same object as `bind.bookAs`). */
export type DirectiveLeg = SlipLeg & {
  bookAs: BookAsTriple;
  bind: DirectiveBind;
} & Partial<
    Pick<
      SafetyLeg,
      | "gateMin"
      | "oddsFloor"
      | "oddsFloorExclusive"
      | "oddsCeilExclusive"
      | "oddsCeil"
      | "typeCapExempt"
    >
  >;

/** One booked (or failed) slip, as persisted and as the caption reads it. */
export interface DirectiveBookedCode {
  kind: SlipKey;
  label: string;
  code: string | null;
  loadUrl: string | null;
  totalOdds: number;
  /** Legs actually in the booked code. */
  legCount: number;
  /** Why there is no code (absent when there is one). */
  error?: string;
  /** [§17.3] True for ACCA39 / FULL that were NOT booked on purpose (the
   *  `ORACLE_BOOK_LONG_SHOTS` env is off): the caption prints them as "optional
   *  long shot - not booked" with their market-fair chance, never with a code. */
  optionalLongShot?: boolean;
  /** [2026-10-19.3 §23.14 D3] True when the slip is not booked AND not
   *  delivered on purpose because its contract `booked` flag is still false
   *  (the themed slips before promotion). The caption omits the line entirely;
   *  the HTML still shows the computed slip. */
  notDelivered?: boolean;
  /** [§17.3] Market-fair chance of winning the slip (Π fair), 0-1. [§18] For a
   *  booked slip this is computed over the BOOKED legs. */
  marketFair?: number | null;
  /** [§17.3] Legs the slip would carry (set when it was not booked on purpose);
   *  [§18] the legs the method planned, before booking dropped any. */
  plannedLegs?: number;
  /** [§18.4] Model chance (Π p_val) over the booked legs. */
  modelJoint?: number | null;
  /** [§18.4] The method's own `slips_meta` figures for the planned slip. */
  plannedFairJoint?: number | null;
  plannedModelJoint?: number | null;
  plannedOdds?: number | null;
}

interface DirectiveTicket extends DirectiveBookedCode {
  booked: number;
  unmatched: number;
  hitProbModel: number;
  hitProbFair: number | null;
  evModel: number;
  /** Legs the method listed that this slip did not carry (ceiling, Under, ...). */
  droppedLegs: TrimmedLeg[];
  /** Legs removed because the independent verifier returned DROP for the fixture. */
  verifierDropped: TrimmedLeg[];
  legs: Array<Record<string, unknown>>;
  safetyDrops?: SafetyDrop[];
  safetyRounds?: number;
  /** Booked legs whose live price could not be fetched (LIVE_UNVERIFIED): they
   *  ride at the stale price with no live value re-check. Empty/absent = none. */
  liveUnverified?: LiveUnverified[];
}

export interface DirectiveBookingOutcome {
  tickets: DirectiveTicket[];
  omissions: string[];
  bookingSafety?: NonNullable<Top39PipelineResult["bookingSafety"]>;
}

type BookingModule = typeof import("@oracle/booking");
export interface DirectiveBookingDeps {
  bookAccumulator: BookingModule["bookAccumulator"];
  fetchEventData: BookingModule["fetchEventData"];
  mapMarket: BookingModule["mapMarket"];
  resolveSelection: BookingModule["resolveSelection"];
  isBannedEventId: (id: string) => boolean;
  now?: () => Date;
  log?: (line: string) => void;
  /** [review F5] The run's shared live-book cache (failed fetches, 2-min success
   *  reuse, fetch-time budget). Absent = one is created for this booking call, so
   *  the twelve slips still share it. */
  liveCache?: LiveFetchCache;
  /** [2026-11-11] Outage wait seam (tests). Default: a real timer. */
  sleep?: (ms: number) => Promise<void>;
  /** [2026-11-11] How long this booking call may wait for the live book to come
   *  back before it gives up on a slip (default `ORACLE_BOOKING_OUTAGE_WAIT_MS`,
   *  else 5 min). One shared budget across all slips: a stuck wire must delay the
   *  report by minutes, never by the sum of every slip's ladder. */
  outageWaitMs?: number;
  /** [v6 phase 2] Milliseconds clock for the ladder-v1 booking budget (default Date.now). */
  clockMs?: () => number;
}

/** True when the slate was written by the directive (green-flag-first) method.
 *  Mirrors `render_directive.is_directive_slate`. */
export function isDirectiveEngineMeta(meta: unknown): boolean {
  const m = meta as {
    census?: { selectionMode?: unknown };
    method?: { METHOD_VERSION?: unknown };
  } | null;
  return m?.census?.selectionMode === "directive" || Boolean(m?.method?.METHOD_VERSION);
}

interface MethodCandidateWithBook {
  type_key: string;
  cat?: string;
  side?: string;
  book_as?: Partial<BookAsTriple> | null;
}

/** `eventId|type_key` -> the candidate's booking identity. Candidates without a
 *  complete `book_as` are simply absent (their legs cannot be booked). */
export function directiveBindIndex(file: MethodFileLike): Map<string, DirectiveBind> {
  const out = new Map<string, DirectiveBind>();
  for (const rec of file.records ?? []) {
    // [review F2] corner candidates live only under `corners.candidates` (§20.10).
    const cands = [rec.pick, ...recordCandidatesOf(rec)] as Array<
      MethodCandidateWithBook | null | undefined
    >;
    for (const c of cands) {
      const b = c?.book_as;
      if (!c || !b || typeof b.market_name !== "string" || typeof b.selection_desc !== "string") {
        continue;
      }
      const key = methodLegKey(rec.eventId, c.type_key);
      if (out.has(key)) continue;
      const bookAs: BookAsTriple = {
        market_name: b.market_name,
        specifier: typeof b.specifier === "string" ? b.specifier : "",
        selection_desc: b.selection_desc,
        ...(typeof b.odds === "number" ? { odds: b.odds } : {}),
      };
      out.set(key, { bookAs, ...directivePairOf(bookAs, c.cat ?? "", c.side ?? "") });
    }
  }
  return out;
}

/** The (cat, side) label pair a directive pick carries for display/logs. The
 *  booker does NOT bind on it: the pick's `bookAs` is bound by exact equality
 *  (booking `bindPick`) and the bound triple is verified against `book_as`
 *  (`bookAsBindMismatch`), so a divergence is a drop, never a wrong bet. Team
 *  bands are re-expressed from `book_as` ("Goal Bounds" / "Home 1-3+"). */
function directivePairOf(
  b: BookAsTriple,
  cat: string,
  side: string
): { cat: string; side: string } {
  const gb = /^Goal Bounds\s*-\s*(Home|Away)$/i.exec(b.market_name.trim());
  if (gb?.[1]) return { cat: "Goal Bounds", side: `${gb[1]} ${b.selection_desc}` };
  return { cat, side };
}

/** The label a directive leg carries: the exact SportyBet outcome it books. */
export const bookAsLabel = (b: BookAsTriple): string =>
  [b.market_name, b.specifier, b.selection_desc].filter((x) => x !== "").join(" | ");

/** eventId -> reason, for every fixture the verifier returned DROP on. */
export function verifierDropMap(verify: unknown): Map<string, string> {
  const out = new Map<string, string>();
  const picks = (verify as { picks?: unknown } | null)?.picks;
  if (!Array.isArray(picks)) return out;
  for (const p of picks as Array<{ eventId?: unknown; verdict?: unknown; reasons?: unknown }>) {
    if (p?.verdict === "DROP" && typeof p.eventId === "string") {
      const why = Array.isArray(p.reasons) ? p.reasons.join("; ") : "";
      out.set(p.eventId, `verifier DROP${why ? `: ${why}` : ""}`);
    }
  }
  return out;
}

/** [review F3] `slip|eventId|type_key` -> reason, for every slip leg the verifier
 *  returned DROP on (`verify.slip_legs[]`, tools/oracle_verify/checks.py). A
 *  fixture-level DROP (`verify.picks`) removes the fixture from every slip; a
 *  slip-leg DROP removes that leg from THAT slip only. */
export function verifierSlipLegDropMap(verify: unknown): Map<string, string> {
  const out = new Map<string, string>();
  const legs = (verify as { slip_legs?: unknown } | null)?.slip_legs;
  if (!Array.isArray(legs)) return out;
  for (const x of legs as Array<{
    slip?: unknown;
    eventId?: unknown;
    type_key?: unknown;
    verdict?: unknown;
    reasons?: unknown;
  }>) {
    if (
      x?.verdict !== "DROP" ||
      typeof x.slip !== "string" ||
      typeof x.eventId !== "string" ||
      typeof x.type_key !== "string"
    ) {
      continue;
    }
    const why = Array.isArray(x.reasons) ? x.reasons.join("; ") : "";
    out.set(
      `${x.slip}|${methodLegKey(x.eventId, x.type_key)}`,
      `verifier DROP (slip leg)${why ? `: ${why}` : ""}`
    );
  }
  return out;
}

/** [review F1] Board row -> its method candidate (booking identity + vote
 *  probability + the leg fields the live checks need). Keyed `eventId|type_key`
 *  AND `eventId|<board label>`: a full-time total's board label is its side alone
 *  ("Over 1.5"), not its type_key ("Over/Under Over 1.5"), so a type_key-only join
 *  missed 6-9 rows a day and sent them down the legacy label path. */
export function directiveBoardIndex(
  file: MethodFileLike
): Map<string, { bind: DirectiveBind; leg: SlipLeg }> {
  const binds = directiveBindIndex(file);
  const out = new Map<string, { bind: DirectiveBind; leg: SlipLeg }>();
  for (const [key, leg] of methodLegIndex(file)) {
    const bind = binds.get(key);
    if (!bind || !leg.eventId) continue;
    out.set(key, { bind, leg });
    const byLabel = methodLegKey(leg.eventId, leg.market);
    if (!out.has(byLabel)) out.set(byLabel, { bind, leg });
  }
  return out;
}

/** One board row as the live re-price reads it. `hit` = the row's method
 *  candidate (directive boards, `directiveBoardIndex`): the row then carries its
 *  exact `book_as`, its vote probability `p_vote` (from the method file when the
 *  row lacks it), its kickoff, whether it is staked and its §19.5 odds floor. */
export function boardRepriceRow(
  c: { market: string; home: string; away: string },
  hit: { bind: DirectiveBind; leg: SlipLeg } | undefined,
  slipRules: SlipRuleConstants | undefined
): RepriceRow {
  const cr = c as Record<string, unknown>;
  const n = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
  // [§23] A seven-file row (skipPriceGuard leg) has no odds floor of any kind.
  const floor =
    hit && slipRules && hit.leg.skipPriceGuard !== true
      ? goalRichOverFloorOf(hit.leg, slipRules)
      : undefined;
  return {
    eventId: (cr.eventId as string | undefined) ?? null,
    market: c.market,
    marketType: (cr.marketType as string | undefined) ?? null,
    home: c.home,
    away: c.away,
    odds: (cr.bookOdds as number | undefined) ?? (cr.odds as number | undefined) ?? null,
    // A directive row's p is conditional on no push (METHOD §4.7); the
    // re-price reads P(win ∪ push). Legacy rows already ship that.
    pShip: hit
      ? directiveWinOrPushProb(n(cr.pShip) ?? n(cr.modelProb), n(cr.pPush))
      : (n(cr.pShip) ?? n(cr.modelProb)),
    pPush: n(cr.pPush),
    evShip: n(cr.evShip),
    ev: n(cr.ev),
    track: (cr.track as string | undefined) ?? null,
    ...(hit
      ? {
          bookAs: hit.bind.bookAs,
          pVote: n(cr.pVote) ?? n(hit.leg.pVote),
          kickoffUtc: (cr.kickoffUtc as string | undefined) ?? hit.leg.kickoffUtc,
          staked: (n(cr.stakePct) ?? 0) > 0,
          ...(floor !== undefined ? { oddsFloor: floor } : {}),
        }
      : {}),
  };
}

/** Read this run's `method_<date>.json` + `verify_<date>.json` (null when the
 *  method file is missing or unreadable; verify is optional). */
export function loadDirectiveInputs(
  tmpRoot: string,
  date: string
): { method: MethodFileLike; verify: unknown | null } | null {
  const outDir = engineOutDir(tmpRoot);
  let method: MethodFileLike;
  try {
    method = JSON.parse(readFileSync(methodFilePath(outDir, date), "utf8")) as MethodFileLike;
  } catch {
    return null;
  }
  let verify: unknown | null = null;
  try {
    const vp = verifyFilePath(outDir, date);
    // [2026-10-28 D4] Verdicts count only while the verifier is on; a stale file never bites.
    if (verifierEnabled() && existsSync(vp)) verify = JSON.parse(readFileSync(vp, "utf8"));
  } catch {
    verify = null;
  }
  return { method, verify };
}

/** [2026-11-11] The single transport cause behind a slip that booked NOTHING, or
 *  null when the book was reachable (then the story is a mapping/price/selection
 *  drop, and the slip must not be retried).
 *
 *  Reads the booker's own unmatched reasons first; falls back to the booking
 *  safety's drop details when the safety loop never got as far as the booker.
 *  A single non-transport reason anywhere = the wire was up. */
export function outageCauseOf(
  unmatched: ReadonlyArray<{ unmatchedReason?: string }> = [],
  drops: ReadonlyArray<{ detail?: string | null }> = []
): string | null {
  const strip = (raw: string): string =>
    raw.startsWith("fetch_failed:") ? raw.slice("fetch_failed:".length) : raw;
  const reasons = unmatched.map((u) => strip(String(u.unmatchedReason ?? "")));
  if (reasons.length > 0) {
    if (!reasons.every((r) => isTransportFetchReason(r))) return null;
    return reasons[0] ?? null;
  }
  const inner = drops
    .map((d) => {
      const detail = String(d.detail ?? "");
      // Two shapes carry the transport reason: the re-price/booking census writes
      // `fetch_failed:<reason>`, and the LIVE_UNVERIFIED policy writes
      // `live book unavailable (<reason>)`.
      const m =
        /fetch_failed:([^\s);]+)/.exec(detail) ?? /live book unavailable \(([^)]+)\)/.exec(detail);
      return m?.[1] ?? null;
    })
    .filter((x): x is string => typeof x === "string" && x.length > 0);
  if (inner.length === 0 || inner.length !== drops.length) return null;
  if (!inner.every((r) => isTransportFetchReason(r))) return null;
  return inner[0] ?? null;
}

/** [2026-11-11] Wait for the live book to answer again, probing on a fixed step.
 *  Returns whether it came back within the budget. The caller clears the failure
 *  cache and retries the slip only when this says `recovered`. */
export async function waitForLiveBook(opts: {
  probe: () => Promise<boolean>;
  budgetMs: number;
  stepMs?: number;
  sleep?: (ms: number) => Promise<void>;
  log?: (line: string) => void;
}): Promise<{ sleptMs: number; recovered: boolean }> {
  const step = Math.max(1, opts.stepMs ?? 20_000);
  const sleep = opts.sleep ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  let slept = 0;
  while (slept < opts.budgetMs) {
    const ms = Math.min(step, opts.budgetMs - slept);
    await sleep(ms);
    slept += ms;
    if (await opts.probe()) return { sleptMs: slept, recovered: true };
    opts.log?.(`[booking] OUTAGE-WAIT still unreachable after ${Math.round(slept / 1000)}s\n`);
  }
  return { sleptMs: slept, recovered: false };
}

/** Book the five method slips (spec §10 + §10.7). Never throws on a booking
 *  failure: a slip that cannot be booked comes back with `code: null` and the
 *  reason. */
export async function bookDirectiveSlips(input: {
  method: MethodFileLike;
  verify: unknown | null;
  params: BookingSafetyParams;
  deps: DirectiveBookingDeps;
  /** [§17.3] Book the optional long shots (ACCA39, FULL) too. Default: the
   *  `ORACLE_BOOK_LONG_SHOTS` env (`on|true|1|yes`); off = they are reported only. */
  bookLongShots?: boolean;
  /** [2026-10-28 D5] hfpts method: the slip builder's "no Under leg" drop is off. */
  allowUnder?: boolean;
  /** [2026-11-11] Re-code ONLY these slip keys (the `--recodes` tool): a kind
   *  that already carries a code is never re-booked, so re-issuing tomorrow's
   *  missing codes cannot mint a second code for a slip the owner already holds.
   *  Absent = every kind is built and booked (the normal pipeline). */
  onlyKinds?: readonly string[];
  /** [v6 phase 2] ladder-v1 booking time budget; default `ORACLE_BOOKING_BUDGET_S` (600 s). */
  budgetMs?: number;
}): Promise<DirectiveBookingOutcome> {
  const { method, verify, params, deps } = input;
  const bookLongShots = input.bookLongShots ?? bookLongShotsEnabled();
  // [2026-11-11] `--recodes`: only the kinds named, and a skipped kind leaves NO
  // omission behind (it already has a code; the caller merges the old ticket).
  const onlyKinds = input.onlyKinds ? [...input.onlyKinds] : null;
  const slips = methodSlipsOf(method);
  const slipMeta = methodSlipMetaOf(method);
  const metaMaths = usesMetaSlipMaths(method);
  // [v7 phase 1] v6 file (file-level marker): its legs get the drift guard.
  const isV6File = metaMaths || method.method?.selection === "v6";
  const legIndex = methodLegIndex(method);
  const binds = directiveBindIndex(method);
  const verifierDrops = verifierDropMap(verify);
  const verifierLegDrops = verifierSlipLegDropMap(verify);
  const liveCache = deps.liveCache ?? createLiveFetchCache(deps.fetchEventData);
  const tickets: DirectiveTicket[] = [];
  const omissions: string[] = [];
  const safetySlips: NonNullable<Top39PipelineResult["bookingSafety"]>["slips"] = [];
  const log = deps.log ?? ((line: string) => process.stderr.write(`${line}\n`));
  // [2026-11-11] ONE outage-wait budget for this booking call, and a hard cap so a
  // dead wire can never hold the report hostage.
  let outageWaitedMs = 0;
  const outageBudgetMs = Math.max(0, deps.outageWaitMs ?? resolveOutageWaitMs());

  // The membership the method wrote, minus what must not be booked: verifier
  // DROP fixtures, banned events, entries with no usable `book_as`, and whatever
  // the booking safety has blacklisted for this slip. Order is the method's, and
  // a dropped leg is refilled by the next-ranked entry of the SAME slip.
  // [2026-10-28 D6] `kind` is a slip KEY: a base kind or its `<KIND>_CORE`. A Core books
  // as its own ticket under the base kind's rules; `baseKindOf` maps it back.
  const buildSlip = (
    kind: SlipKey,
    blacklist: ReadonlySet<string>
  ): { code: BookingCode | null; legs: DirectiveLeg[]; omission: string | null } => {
    const entries = slips[kind] ?? [];
    const exclude = new Map(verifierDrops);
    for (const e of entries) {
      if (exclude.has(e.eventId)) continue;
      const key = methodLegKey(e.eventId, e.type_key ?? "");
      const leg = legIndex.get(key);
      const legDrop = verifierLegDrops.get(`${baseKindOf(kind, slipMeta)}|${key}`);
      if (legDrop) exclude.set(e.eventId, legDrop);
      else if (deps.isBannedEventId(e.eventId))
        exclude.set(e.eventId, "banned event - never booked");
      else if (blacklist.has(e.eventId) || (leg && blacklist.has(leg.fixture))) {
        exclude.set(e.eventId, "dropped by booking safety");
      } else if (!binds.has(key)) {
        exclude.set(e.eventId, "no book_as outcome on the method candidate");
      }
    }
    const built = buildMethodSlipCodes({
      slips,
      slipMeta,
      legs: legIndex,
      exclude,
      kinds: [kind],
      ...(input.allowUnder ? { allowUnder: true } : {}),
    });
    const code = built.codes.find((c) => c.kind === kind) ?? null;
    const legs: DirectiveLeg[] = (code?.legs ?? []).flatMap((l) => {
      const bind = binds.get(methodLegKey(l.eventId ?? "", l.typeKey ?? ""));
      if (!bind) return [];
      // [§18.1/§18.3/§19.5] the slip's own odds floor, gate and cap exemption.
      // [§23] a seven-slip leg needs no constants: only the cap exemption (no odds rules).
      const rules =
        params.slipRules ||
        isSevenKind(baseKindOf(kind, slipMeta)) ||
        isThemedKind(baseKindOf(kind, slipMeta)) ||
        isV6Kind(baseKindOf(kind, slipMeta))
          ? legBookingRules(baseKindOf(kind, slipMeta), l, params.slipRules)
          : null;
      return [
        {
          ...l,
          market: bookAsLabel(bind.bookAs),
          bookAs: bind.bookAs,
          bind,
          ...(isV6File ? { driftGuard: true } : {}),
          ...(rules
            ? {
                typeCapExempt: rules.typeCapExempt,
                ...(rules.oddsFloor !== undefined ? { oddsFloor: rules.oddsFloor } : {}),
                ...(rules.oddsFloorExclusive ? { oddsFloorExclusive: true } : {}),
                ...(rules.oddsCeilExclusive !== undefined
                  ? { oddsCeilExclusive: rules.oddsCeilExclusive }
                  : {}),
                ...(rules.oddsCeil !== undefined ? { oddsCeil: rules.oddsCeil } : {}),
                ...(rules.gateMin !== undefined ? { gateMin: rules.gateMin } : {}),
              }
            : {}),
        },
      ];
    });
    return { code, legs, omission: built.omissions[0] ?? null };
  };

  // [2026-11-11] The board re-price and this booking step share one cache. A
  // failure the re-price recorded must NOT be the answer booking gets: on
  // 2026-11-11 a 4.5-min DNS outage during the re-price memoised all 32 board
  // events and every slip that draws from them booked nothing, while the one slip
  // made of non-board events (LOWCONF) fetched fresh minutes later and booked 18
  // legs. Failures now also expire on their own (`LIVE_CACHE_FAILURE_TTL_MS`);
  // this clears them at the phase boundary as well.
  liveCache.clearFailures();

  // [v6 phase 2] ladder-v1: full slips first, then the rungs (TOP20 -> TOP3), then Multiscore,
  // under a time budget; core-v1 books in today's order with no budget.
  const clock = deps.clockMs ?? (() => Date.now());
  const started = clock();
  const budget = input.budgetMs ?? bookingBudgetMs();
  const keys = metaMaths ? bookingPriorityOf(slipKeysOf(method), slipMeta) : slipKeysOf(method);
  for (const kind of keys) {
    if (onlyKinds && !onlyKinds.includes(kind)) continue;
    if (metaMaths && clock() - started > budget) {
      tickets.push({
        kind,
        label: isDerivedKind(kind, slipMeta)
          ? derivedNameOf(kind, slipMeta)
          : slipNameOf(kind, slipMeta),
        code: null,
        loadUrl: null,
        totalOdds: 0,
        legCount: 0,
        error: "not booked: time budget",
        booked: 0,
        unmatched: 0,
        hitProbModel: 0,
        hitProbFair: null,
        evModel: 0,
        droppedLegs: [],
        verifierDropped: [],
        legs: [],
      });
      continue;
    }
    const first = buildSlip(kind, new Set());
    if (!first.code || first.legs.length === 0) {
      omissions.push(first.omission ?? `${kind}: no bookable legs`);
      continue;
    }
    const code0 = first.code;

    // [§17.3] ACCA39 / FULL are reported but not booked unless the long-shot env
    // is on; BANKERS / GOALS / GOALRICH follow the method's `book_by_default`.
    if (!shouldBookSlip(baseKindOf(kind, slipMeta), slipMeta[kind], bookLongShots)) {
      const fair = slipFairJoint(code0, slipMeta[kind]);
      tickets.push({
        kind,
        label: code0.label,
        code: null,
        loadUrl: null,
        totalOdds: 0,
        legCount: 0,
        error: isLongShotKind(kind)
          ? "optional long shot - not booked"
          : "the method sets book_by_default to false",
        ...(isLongShotKind(kind) ? { optionalLongShot: true } : {}),
        // D3: a themed slip whose contract `booked` flag is still false is
        // shown in the HTML but never delivered.
        notDelivered: !isLongShotKind(kind) && slipMeta[kind]?.book_by_default === false,
        marketFair: fair,
        plannedLegs: first.legs.length,
        plannedFairJoint: slipMeta[kind]?.fair_joint ?? code0.hitProbFair,
        plannedModelJoint: slipMeta[kind]?.p_joint ?? code0.hitProbModel,
        plannedOdds: slipMeta[kind]?.total_odds ?? code0.combinedOdds,
        booked: 0,
        unmatched: 0,
        hitProbModel: code0.hitProbModel,
        hitProbFair: code0.hitProbFair,
        evModel: code0.evModel,
        verifierDropped: (code0.dropped ?? []).filter((d) => d.reason.startsWith("verifier DROP")),
        droppedLegs: (code0.dropped ?? []).filter((d) => !d.reason.startsWith("verifier DROP")),
        legs: [],
      });
      continue;
    }

    const bookLegs = async (legs: readonly DirectiveLeg[]) => {
      const labelByEvent = new Map<string, string>();
      const picks: Array<Parameters<BookingModule["bookAccumulator"]>[0][number]> = [];
      for (const l of legs) {
        const [home, away] = l.fixture.split(" v ");
        if (l.eventId) labelByEvent.set(l.eventId, l.market);
        picks.push({
          home: home ?? l.fixture,
          away: away ?? "",
          league: l.league,
          kickoff: l.kickoffUtc ?? "",
          market: l.bind.cat,
          side: l.bind.side,
          odds: l.odds,
          stakePct: 0,
          confidence: 0,
          tier: "qualified" as const,
          ...(l.eventId ? { eventId: l.eventId } : {}),
          // [2026-10-11] The engine's exact outcome: bookAccumulator binds THIS by
          // exact equality (never via mapMarket) and reports the live market /
          // specifier / outcome it bound, which the safety loop verifies.
          bookAs: l.bookAs,
        });
      }
      // The safety loop matches booked picks back to legs by `market`, so hand
      // it the leg's own label rather than the (cat, side) the booker used.
      const restore = <T extends { market: string; eventId?: string }>(p: T): T => ({
        ...p,
        market: (p.eventId && labelByEvent.get(p.eventId)) || p.market,
      });
      // [review F5] the booker reads the SAME live cache: an event that just
      // failed is not re-fetched (and re-backed-off) once more per slip.
      // The cache holds exactly what `deps.fetchEventData` returned (the booker's
      // own event shape), so the cast only restores the type the cache erased.
      type BookerFetch = NonNullable<
        NonNullable<Parameters<BookingModule["bookAccumulator"]>[1]>["fetchEventData"]
      >;
      const b = await deps.bookAccumulator(picks, {
        fetchEventData: liveCache.fetch as BookerFetch,
      });
      const bookedLegs = b.bookedLegs.map((bl) => ({ ...bl, pick: restore(bl.pick) }));
      return {
        code: b.code,
        error: b.error ?? null,
        bookedLegs,
        unmatched: b.unmatched.map((u) => restore(u)),
        raw: { ...b, bookedLegs },
      };
    };

    const runSafety = () =>
      bookSlipWithSafety(
        first.legs,
        {
          fetchEventData: liveCache.fetch,
          // Every directive leg carries `bookAs`, so the safety loop resolves and
          // verifies that exact outcome and never consults a label mapping.
          mapMarket: (market, selection) => deps.mapMarket(market, selection),
          // `target.bookAs` rides through: resolveSelection's exact-bind path.
          resolveLive: (liveData, target) => {
            const res = deps.resolveSelection(
              liveData as Parameters<BookingModule["resolveSelection"]>[0],
              target as unknown as Parameters<BookingModule["resolveSelection"]>[1]
            );
            if (!res.matched) {
              return {
                matched: false,
                liveOdds: null,
                suspended: res.unmatched?.reason === "suspended",
              };
            }
            return { matched: true, liveOdds: res.selection.odds, suspended: false };
          },
          book: bookLegs,
          rebuild: (blacklist) => buildSlip(kind, blacklist).legs,
          ...(deps.now ? { now: deps.now } : {}),
          log,
        },
        // [2026-10-29 D11] 'Top best 40' is the one slip allowed past the contract's caps.max_picks (39):
        // without this the booking cap trims its 40th leg (SLIP_CAP) and the ticket books 39.
        // [v6 phase 2] ladder-v1: the base kind's ceiling and the key's own meta max_legs.
        {
          ...params,
          maxPicks: metaMaths
            ? bookingMaxPicks(
                baseKindOf(kind, slipMeta),
                params.maxPicks,
                slipMeta[kind]?.max_legs ?? null
              )
            : bookingMaxPicks(kind, params.maxPicks),
        }
      );

    let safety = await runSafety();

    // [2026-11-11] OUTAGE RETRY. A slip that booked NOTHING and whose every
    // failed leg failed on the wire was never compared to the live book: the
    // resolver was down, and dropping 32 legs is not a decision about them. Wait
    // (bounded, and out of one run-wide budget) for the book to answer, forget the
    // cached failures, and retry the slip ONCE. Never retried: a slip with any
    // market-level failure, or one that already has a code.
    if (!safety.outcome?.raw?.code && outageBudgetMs > 0) {
      const cause = outageCauseOf(
        safety.outcome?.raw?.unmatched ?? [],
        safety.drops.map((d) => ({ detail: d.detail }))
      );
      if (cause) {
        const remaining = outageBudgetMs - outageWaitedMs;
        if (remaining <= 0) {
          log(
            `[booking] OUTAGE-BUDGET spent (${Math.round(outageWaitedMs / 1000)}s) — ${kind} left unbooked (${cause})\n`
          );
        } else {
          log(
            `[booking] OUTAGE-RETRY ${kind}: ${cause} — waiting up to ${Math.round(remaining / 1000)}s for the live book\n`
          );
          const probeEvent = (safety.legs.find((l) => !!l.eventId)?.eventId ??
            first.legs.find((l) => !!l.eventId)?.eventId) as string | undefined;
          const waited = await waitForLiveBook({
            budgetMs: remaining,
            ...(deps.sleep ? { sleep: deps.sleep } : {}),
            log,
            probe: async () => {
              if (!probeEvent) return false;
              // Bypass the cache: the probe must see the wire, not a memory of it.
              const res = await deps.fetchEventData(probeEvent, { maxAttempts: 1 });
              return !!res.data;
            },
          });
          outageWaitedMs += waited.sleptMs;
          if (waited.recovered) {
            liveCache.clearFailures();
            safety = await runSafety();
            log(
              `[booking] OUTAGE-RETRY ${kind}: wire back after ${Math.round(waited.sleptMs / 1000)}s — retried, code=${safety.outcome?.raw?.code ?? "none"}\n`
            );
          }
        }
      }
    }

    // Only a slip that actually got a code carries LIVE_UNVERIFIED legs.
    const liveUnverified = safety.outcome?.raw?.code ? safety.unverified : [];
    if (safety.drops.length > 0 || safety.exhausted || liveUnverified.length > 0) {
      safetySlips.push({
        kind,
        rounds: safety.rounds,
        exhausted: safety.exhausted,
        drops: safety.drops,
        ...(liveUnverified.length > 0 ? { unverified: liveUnverified } : {}),
      });
    }
    const unverifiedIds = new Set(liveUnverified.map((u) => u.eventId));

    const trimmed = code0.dropped ?? [];
    // [§18.4] The slip's chances are computed on the legs that ended up BOOKED, not
    // on the planned list: a leg dropped at booking time must not inflate them.
    const bookedIds = new Set(
      (safety.outcome?.raw?.bookedLegs ?? [])
        .map((bl) => bl.pick.eventId)
        .filter((x): x is string => !!x)
    );
    const bookedSlipLegs = safety.legs.filter((l) => !!l.eventId && bookedIds.has(l.eventId));
    const bookedByEvent = new Map(bookedSlipLegs.map((l) => [l.eventId as string, l]));
    const prodOf = (f: (l: DirectiveLeg) => number | null | undefined): number | null => {
      if (bookedSlipLegs.length === 0) return null;
      let acc = 1;
      for (const l of bookedSlipLegs) {
        const v = f(l);
        if (typeof v !== "number" || !Number.isFinite(v) || v <= 0) return null;
        acc *= v;
      }
      return acc;
    };
    // [v6 phase 1] ladder-v1 and later: the engine's slip maths, but only while the built
    // slip still has the planned leg count (a verifier DROP etc. changes the ticket); core-v1
    // keeps today's.
    const useMeta =
      metaMaths && code0.legs.length === (slipMeta[kind]?.legs ?? slips[kind]?.length);
    const base = {
      kind,
      label: code0.label,
      hitProbModel: (useMeta ? slipMeta[kind]?.p_joint : null) ?? code0.hitProbModel,
      hitProbFair: (useMeta ? slipMeta[kind]?.fair_joint : null) ?? code0.hitProbFair,
      evModel: code0.evModel,
      marketFair: prodOf((l) => l.marketFair),
      modelJoint: prodOf((l) => l.modelProb),
      plannedLegs: first.legs.length,
      plannedFairJoint: slipMeta[kind]?.fair_joint ?? code0.hitProbFair,
      plannedModelJoint: slipMeta[kind]?.p_joint ?? code0.hitProbModel,
      plannedOdds: slipMeta[kind]?.total_odds ?? code0.combinedOdds,
      verifierDropped: trimmed.filter((d) => d.reason.startsWith("verifier DROP")),
      droppedLegs: trimmed.filter((d) => !d.reason.startsWith("verifier DROP")),
      ...(safety.drops.length > 0
        ? { safetyDrops: safety.drops, safetyRounds: safety.rounds }
        : {}),
      ...(liveUnverified.length > 0 ? { liveUnverified } : {}),
    };
    const booking = safety.outcome?.raw ?? null;
    if (!booking?.code) {
      // [2026-11-11] A slip that lost every leg to the WIRE was never compared to
      // the live book. Saying "booking safety: N leg(s) dropped, max_rounds
      // exhausted" sent the owner hunting a mapping bug through 13 slips that were
      // fine, while the resolver was down. Name the outage instead; the caption's
      // `plainReason` maps this sentence to "network outage — SportyBet unreachable".
      const wire = outageCauseOf(
        booking?.unmatched ?? [],
        safety.drops.map((d) => ({ detail: d.detail }))
      );
      const why = wire
        ? `booking unavailable - SportyBet unreachable (${wire})`
        : safety.exhausted
          ? `booking safety: ${safety.drops.length} leg(s) dropped, max_rounds (${params.maxRounds}) exhausted - no code shipped`
          : safety.legs.length === 0
            ? `no bookable legs left (${safety.drops.length} dropped by booking safety)`
            : (booking?.error ?? "no bookable legs (all unmatched)");
      tickets.push({
        ...base,
        code: null,
        loadUrl: null,
        totalOdds: 0,
        legCount: 0,
        booked: booking?.bookedLegs.length ?? 0,
        unmatched: booking?.unmatched.length ?? safety.legs.length,
        legs: [],
        error: why,
      });
      continue;
    }
    tickets.push({
      ...base,
      code: booking.code,
      loadUrl: booking.loadUrl,
      totalOdds: booking.totalOdds,
      legCount: booking.bookedLegs.length,
      booked: booking.bookedLegs.length,
      unmatched: booking.unmatched.length,
      legs: booking.bookedLegs.map((bl) => ({
        slip: kind,
        selection: bl.selectionLabel,
        fixture: `${bl.pick.home} v ${bl.pick.away}`,
        eventId: bl.pick.eventId ?? null,
        market: bl.sportyMarket,
        bookAs: bl.pick.bookAs ?? null,
        // What the live book actually bound (verified equal to bookAs above).
        bound: {
          marketId: bl.boundMarketId,
          market: bl.boundMarket,
          specifier: bl.boundSpecifier,
          outcomeId: bl.boundOutcomeId,
          outcome: bl.boundOutcome,
          odds: bl.boundOdds,
        },
        odds: bl.odds,
        ...(bl.line != null ? { line: bl.line } : {}),
        league: bl.pick.league ?? "",
        kickoff: bl.pick.kickoff ?? "",
        // [§18.4] the method's own numbers for this leg (report: booked-leg chance).
        ...(() => {
          const m = bl.pick.eventId ? bookedByEvent.get(bl.pick.eventId) : undefined;
          // [§23] every booked leg records the analysed price, the live bound
          // price and their drift (display): legs book at the live price.
          const oddsAnalysed =
            typeof m?.odds === "number" && Number.isFinite(m.odds) ? m.odds : null;
          const oddsLive =
            typeof bl.boundOdds === "number" && Number.isFinite(bl.boundOdds) ? bl.boundOdds : null;
          return m
            ? {
                fair: m.marketFair,
                p: m.modelProb,
                pVote: m.pVote ?? null,
                typeKey: m.typeKey ?? null,
                ...(oddsAnalysed != null ? { oddsAnalysed } : {}),
                ...(oddsLive != null
                  ? {
                      oddsLive,
                      drift:
                        oddsAnalysed != null && oddsAnalysed > 0
                          ? oddsLive / oddsAnalysed - 1
                          : null,
                    }
                  : {}),
              }
            : {};
        })(),
        ...(bl.pick.eventId && unverifiedIds.has(bl.pick.eventId)
          ? { liveStatus: "LIVE_UNVERIFIED" }
          : {}),
      })),
    });
  }

  // [v6 phase 2] ladder-v1: tickets go back into the file's slip_order (unknown keys last).
  if (metaMaths && Array.isArray(method.slip_order)) {
    const order = method.slip_order;
    tickets.sort((a, b) => slipOrderRank(order, a.kind) - slipOrderRank(order, b.kind));
  }
  return {
    tickets,
    omissions,
    ...(safetySlips.length > 0 ? { bookingSafety: { params, slips: safetySlips } } : {}),
  };
}

/** The `booking_<date>.json` the renderer (`render_directive.collect_codes`), the
 *  caption merge (`captionCodes.withBookingCodes`) and the Telegram sender read.
 *  `codes` and `tickets` both carry per-slip {code, legCount, totalOdds}; the
 *  renderer takes the first source that names a slip, the caption merge reads
 *  `tickets`, the sender reads the top-level `code` / `error`. */
export function directiveBookingArtifact(
  date: string,
  outcome: DirectiveBookingOutcome | null,
  methodVersion: string | null,
  failure?: string,
  /** [v6 phase 2] ladder-v1 only: the layout marker and slip order (core-v1 passes nothing). */
  layout?: { slipLayout: string; slipOrder: readonly string[] } | null
): Record<string, unknown> {
  const tickets = outcome?.tickets ?? [];
  const firstCode = tickets.find((t) => t.code)?.code ?? null;
  const codes: Record<string, unknown> = {};
  for (const t of tickets) {
    if (!t.code) continue;
    codes[t.kind] = {
      code: t.code,
      loadUrl: t.loadUrl,
      legCount: t.legCount,
      totalOdds: t.totalOdds,
    };
  }
  return {
    date,
    mode: "directive",
    ...(methodVersion ? { methodVersion } : {}),
    longShotsBooked: tickets.some((t) => t.code && isLongShotKind(t.kind)),
    codes,
    tickets: tickets.map((t) => ({
      kind: t.kind,
      label: t.label,
      code: t.code,
      loadUrl: t.loadUrl,
      totalOdds: t.totalOdds,
      legCount: t.legCount,
      booked: t.booked,
      unmatched: t.unmatched,
      hitProbModel: t.hitProbModel,
      hitProbFair: t.hitProbFair,
      evModel: t.evModel,
      droppedLegs: t.droppedLegs,
      verifierDropped: t.verifierDropped,
      ...(t.optionalLongShot
        ? {
            optionalLongShot: true,
            notBooked: true,
            plannedLegs: t.plannedLegs ?? 0,
            marketFair: t.marketFair ?? null,
          }
        : {
            plannedLegs: t.plannedLegs ?? t.legCount,
            marketFair: t.marketFair ?? null,
            modelJoint: t.modelJoint ?? null,
          }),
      plannedFairJoint: t.plannedFairJoint ?? null,
      plannedModelJoint: t.plannedModelJoint ?? null,
      plannedOdds: t.plannedOdds ?? null,
      ...(t.safetyDrops ? { safetyDrops: t.safetyDrops, safetyRounds: t.safetyRounds } : {}),
      ...(t.liveUnverified ? { liveUnverified: t.liveUnverified } : {}),
      ...(t.error ? { error: t.error } : {}),
      legs: t.legs,
    })),
    // Every booked leg that rode with no live price, across all slips (the
    // caption and the report list these; a leg is never kept silently).
    liveUnverified: tickets.flatMap((t) =>
      (t.liveUnverified ?? []).map((u) => ({ slip: t.kind, ...u }))
    ),
    ...(outcome?.bookingSafety ? { bookingSafety: outcome.bookingSafety } : {}),
    omissions: outcome?.omissions ?? [],
    legs: tickets.flatMap((t) => t.legs),
    code: firstCode,
    error: firstCode ? undefined : (failure ?? "no ticket returned a code"),
    bookedAt: new Date().toISOString(),
    ...(layout ? { slipLayout: layout.slipLayout, slipOrder: [...layout.slipOrder] } : {}),
  };
}

/** [v6 phase 2, F2] The ladder-v1 caption rows: the booking tickets (every key the booking walk
 *  reached, budget cut-offs included) plus the booking omissions of keys in `slip_order`, sorted
 *  by `slip_order` (an unknown key last). The kinds ladder-v1 dropped never get a line. */
export function ladderCaptionSlips(
  order: readonly string[],
  tickets: readonly DirectiveBookedCode[],
  omissions: readonly string[]
): CaptionSlip[] {
  const rows: CaptionSlip[] = [];
  for (const t of tickets) {
    if (t.notDelivered || rows.some((r) => r.kind === t.kind)) continue;
    rows.push({
      kind: t.kind as CaptionSlip["kind"],
      label: t.label.replace(/\s*\(\d+\)\s*$/, ""),
      legs: t.legCount,
      combinedOdds: t.code ? t.totalOdds : null,
      code: t.code,
      reason: t.code ? null : (t.error ?? "no code returned"),
      hitProbModel: null,
    });
  }
  for (const raw of omissions) {
    const [k, ...rest] = raw.split(":");
    const kind = String(k).trim();
    if (!order.includes(kind) || rows.some((r) => r.kind === kind)) continue;
    const why = rest.join(":").trim() || "no qualifying legs";
    rows.push({
      kind: kind as CaptionSlip["kind"],
      label: kind,
      legs: 0,
      combinedOdds: null,
      code: null,
      reason: why,
      hitProbModel: null,
      omitted: why,
    });
  }
  return rows.sort((a, b) => slipOrderRank(order, a.kind) - slipOrderRank(order, b.kind));
}

/** [v6 phase 2] "05:49 UTC" from the method file's scrape time (`scraped_at`, else `NOW`). */
export function oddsAsAtOf(
  method: { scraped_at?: unknown; NOW?: unknown } | undefined
): string | null {
  const raw = method?.scraped_at ?? method?.NOW;
  const m = typeof raw === "string" ? /T(\d{2}:\d{2})/.exec(raw) : null;
  return m ? `${m[1]} UTC` : null;
}

function loadCalibrationFactor(root: string): number | undefined {
  const f = join(root, ".tmp/oracle-store/calibration_factor.json");
  if (!existsSync(f)) return undefined;
  try {
    const j = JSON.parse(readFileSync(f, "utf8"));
    if (j?.accepted === true && typeof j.factor === "number" && j.factor > 0) return j.factor;
  } catch {
    /* malformed — inert */
  }
  return undefined;
}

/** R1 (owner 2026-10-02): the daily pick count is a MAXIMUM, never a quota. The
 *  engine's board ceiling, the delivered code's leg cap and the caption's
 *  "max N" all read this one constant so they cannot drift apart.
 *  [2026-10-28 D11] 39 -> 40 ("Top best 40"); the slip-key stays TOP39. */
export const BOARD_MAX_PICKS = 40;

// ── [2026-10-03 X5] NO-BET state after the validation gate ────────────────────
// Pure (test seam). The gate can withhold rows, so "did we ship a card?" can no
// longer be read off the engine's `noBet` flag alone: the engine selected rows
// and a quarantine removed them all, which IS a no-bet day. This resolves the
// SHIPPED board's no-bet state and always states a cause for an empty board —
// an empty card is a decision with a reason, never a silent hole.

export interface NoBetInput {
  /** Rows that survived the gate and ship. */
  shippedRows: number;
  /** Rows the engine selected (pre-gate). */
  selectedRows: number;
  /** Rows withheld by the quarantine. */
  withheldRows: number;
  /** The engine's own no-bet flag (selection-level). */
  engineNoBet: boolean;
  /** The reason codes behind the withheld rows, if known. */
  codes?: readonly string[];
}

export interface NoBetState {
  noBet: boolean;
  /** Human reason for the empty board; null when rows shipped. */
  cause: string | null;
}

export function resolveNoBet(input: NoBetInput): NoBetState {
  if (input.shippedRows > 0) return { noBet: false, cause: null };
  if (input.withheldRows > 0) {
    const codes = [...new Set(input.codes ?? [])].sort();
    return {
      noBet: true,
      cause:
        `all ${input.selectedRows} selected row(s) withheld by the validation harness ` +
        `quarantine${codes.length > 0 ? ` (${codes.join(", ")})` : ""}`,
    };
  }
  return {
    noBet: true,
    cause: input.engineNoBet
      ? "no qualifying candidates today (engine no-bet)"
      : "no rows survived selection and gating",
  };
}

/** The distinct reason codes behind the withheld rows (for the no-bet cause).
 *  Reads the harness quarantine block, never invents a code. */
function withheldRowCodes(
  harness: HarnessResult | null,
  withheld: ReadonlyArray<{ home: string; away: string; market: string }>
): string[] {
  if (harness == null) return [];
  const ids = new Set(withheld.map((c) => `${c.home}|${c.away}::${c.market}`));
  return [...new Set(harness.quarantine.filter((q) => ids.has(q.rowId)).flatMap((q) => q.codes))];
}

/** The six codes, in delivery order (R2's four + the §4.3a `supported` slip,
 *  owner amendment 2026-10-04, + the Phase 6 `lean` watchlist code, owner
 *  decision 2026-10-05: booked at 0% stake for review, never to bet). The
 *  caption and the pipeline both sort on this, so an omitted code still prints
 *  in its canonical position rather than being appended after the ones that
 *  did build. */
const SLIP_ORDER = [
  "full-board",
  "goals-only",
  "dc-only",
  "acca-builder",
  "supported",
  "lean",
] as const;

const _SLIP_LABELS: Record<string, string> = {
  "full-board": "Full Board",
  "goals-only": "Goals Only",
  "dc-only": "DC Only (1X/12/X2)",
  "acca-builder": "ACCA Builder",
  supported: "Supported",
  lean: "Lean (0% stake)",
};

const kindToLabel = (kind: string): string => _SLIP_LABELS[kind] ?? kind;

/** [Phase 6 R8 — review fix] The row identity used to re-join the live re-price
 *  to the board.
 *
 *  WHY THIS IS EXPORTED AND TESTED. The join originally read
 *  `${eventId}|${market}|${marketType}` — but read the `eventId` half from the
 *  MAPPED row (`eventId: … ?? null` ⇒ the string `"null"`) on one side and from
 *  the RAW board row (an ABSENT key ⇒ `"undefined"`) on the other. Those never
 *  compare equal, so every board row without an `eventId` was filtered out of
 *  the board: silently deleted from the slips, caption, HTML and booking, with
 *  an EMPTY `dropped` list in the census to say so. On the committed 2026-10-04
 *  golden board all 12 rows lack `eventId`, so the merge emptied the board
 *  outright — the exact failure `repriceBoardRows` documents ("a fetch failure
 *  keeps the row") and the reason it exists. The same key also collided across
 *  fixtures, because four rows on that board read the same market label.
 *
 *  THE RULE. `eventId` when present (the engine's own R13 identity), else the
 *  fixture pair — the fallback `tools/oracle_engine/analyst.py` uses. market and
 *  marketType stay in the key because one fixture can legitimately carry two
 *  legs of the same family at different lines. One builder, called with the same
 *  shape on both sides, so the null/undefined divergence is structurally
 *  impossible rather than merely avoided today.
 */
export function repriceRowKey(r: {
  eventId?: string | null;
  home?: string | null;
  away?: string | null;
  market?: string | null;
  marketType?: string | null;
}): string {
  const cr = r as Record<string, unknown>;
  const fixture = r.eventId ?? `${r.home ?? cr.home ?? ""}|${r.away ?? cr.away ?? ""}`;
  return `${fixture}|${r.market ?? ""}|${r.marketType ?? ""}`;
}

/** [2026-10-02 overhaul D8] Read the coverage manifest the acquisition step
 *  wrote. Fail-soft: a missing manifest is "no data health line", never an
 *  exception on the delivery path. */
function readCoverageReport(
  root: string,
  date: string
): { fields?: Record<string, unknown>; alerts?: unknown[]; fixtures?: number } | null {
  const p = join(root, ".tmp", "coverage", `endpoint_coverage_${date}.json`);
  if (!existsSync(p)) return null;
  try {
    const j = JSON.parse(readFileSync(p, "utf8")) as {
      fields?: Record<string, unknown>;
      alerts?: unknown[];
      fixtures?: number;
    };
    return j;
  } catch {
    return null; // malformed manifest is inert, never a delivery blocker
  }
}

/** The caption's one-line data health: `xg 172/224 · goals 151/224`. */
function readCoverageLine(root: string, date: string): string | null {
  const rep = readCoverageReport(root, date);
  const fields = rep?.fields;
  if (!fields) return null;
  const n = rep?.fixtures;
  const pick = (field: string): string | null => {
    const row = fields[field] as { present?: number } | undefined;
    if (!row || typeof row.present !== "number" || typeof n !== "number") return null;
    return `${field.replace(/^(stats|odds|event)\./, "")} ${row.present}/${n}`;
  };
  const parts = [pick("event.xg"), pick("stats.goals"), pick("stats.recentMatchDetails")].filter(
    (p): p is string => !!p
  );
  return parts.length > 0 ? parts.join(" · ") : null;
}

function countCoverageAlerts(root: string, date: string): number {
  return readCoverageReport(root, date)?.alerts?.length ?? 0;
}

function loadConsensusByEvent(root: string) {
  const store = join(root, ".tmp/oracle-store/closingOddsSnapshots.json");
  if (!existsSync(store)) return new Map();
  try {
    const snaps = JSON.parse(readFileSync(store, "utf8"));
    const num = (v: unknown): number | undefined => {
      const n = typeof v === "string" ? Number(v) : typeof v === "number" ? v : NaN;
      return Number.isFinite(n) && n > 1 ? n : undefined;
    };
    const m = new Map();
    for (const s of Array.isArray(snaps) ? snaps : []) {
      const h = num(s?.odds?.["1x2"]?.home);
      const d = num(s?.odds?.["1x2"]?.draw);
      const a = num(s?.odds?.["1x2"]?.away);
      if (h != null || d != null || a != null) {
        m.set(s.eventId, {
          ...(h != null ? { home: h } : {}),
          ...(d != null ? { draw: d } : {}),
          ...(a != null ? { away: a } : {}),
        });
      }
    }
    return m;
  } catch {
    return new Map();
  }
}

/** Telegram's sendDocument hard cap (bytes). Anything over this after the
 *  <details>-boundary split is gzipped (level 9 — HTML compresses ~8-12×)
 *  and the `.html.gz` path is delivered instead. Exported for the worker's
 *  own pre-send fallback (dailyAcquisition) so both layers agree on the cap. */
export const TELEGRAM_SEND_CAP_BYTES = 50 * 1024 * 1024;

/** Gzip `partPath` when it exceeds the send cap; otherwise return it
 *  unchanged. Returns the path the sender should deliver. Never throws —
 *  a gzip failure returns the original path and lets the sender try anyway. */
export function gzipOversizePart(partPath: string): string {
  let size = 0;
  try {
    size = statSync(partPath).size;
  } catch {
    return partPath;
  }
  if (size <= TELEGRAM_SEND_CAP_BYTES) return partPath;
  try {
    const gzPath = `${partPath}.gz`;
    writeFileSync(gzPath, gzipSync(readFileSync(partPath), { level: 9 }));
    process.stdout.write(
      `[pipeline] ${partPath.split(/[\\/]/).pop()} is ${(size / 1024 / 1024).toFixed(1)}MB (>50MB cap) — gzipped to ${(statSync(gzPath).size / 1024 / 1024).toFixed(1)}MB\n`
    );
    return gzPath;
  } catch (err) {
    process.stderr.write(`[pipeline] gzip fallback failed for ${partPath}: ${String(err)}\n`);
    return partPath;
  }
}

export interface RenderTop39Input {
  date: string;
  /** The board payload JSON the renderer reads (normally `.tmp/top39_final_{date}.json`). */
  jsonPath: string;
  root: string;
  /** `.tmp` for this run (`opts.outDir` on a replay). */
  tmpDir: string;
  pythonBin?: string;
  /** Refresh the engine-stats manifest and write the staking plan first — what a
   *  full pipeline run does so the card's audit + stake blocks are current.
   *  Default true; `--recodes` keeps it (the page is re-sent, so it must look
   *  exactly like a fresh render). */
  prepare?: boolean;
  log?: (line: string) => void;
}

export interface RenderTop39Result {
  htmlPath: string | null;
  /** Deliverable part paths (gzipped when over the send cap). Empty when no page
   *  was produced. */
  htmlPartPaths: string[];
  /** Why no page was produced (renderer missing is NOT an error: JSON-only runs). */
  error: string | null;
}

/** Render the board JSON into the Telegram HTML report and split it under the
 *  per-file budget. Extracted from `runTop39Pipeline` (2026-11-11) so the
 *  `--recodes` recovery tool re-renders a delivered day's card from the artifact
 *  on disk without re-running the engine, the board build or the re-price.
 *
 *  Never throws: a missing renderer, a failed spawn and a nonzero exit all come
 *  back as `htmlPath: null` + `error`, and a crashed render never leaves the
 *  previous run's page to be published (that was the 2026-10-04 stale-page bug). */
export async function renderTop39Html(input: RenderTop39Input): Promise<RenderTop39Result> {
  const log = input.log ?? ((line: string) => process.stdout.write(line));
  const { date, jsonPath, root, tmpDir } = input;
  const script = join(root, "packages", "runtime", "scripts", "render_top39_html.py");
  if (!existsSync(script)) {
    return { htmlPath: null, htmlPartPaths: [], error: "renderer script not found" };
  }
  const py = input.pythonBin ?? process.env.PYTHON_BIN ?? "python";
  const settle = (child: ReturnType<typeof spawn>): Promise<void> =>
    new Promise<void>((done) => {
      // [2026-10-09 — renderer ENOENT] An `'error'` event with NO listener is an
      // uncaught exception in Node, and `close` is not guaranteed after a failed
      // spawn — so settle on either event.
      let settled = false;
      const finish = () => {
        if (!settled) {
          settled = true;
          done();
        }
      };
      child.on("error", finish);
      child.on("close", finish);
    });

  if (input.prepare !== false) {
    // [2026-09-06 — C10b/D16 parity lock] Refresh the engine's
    // engine_stats_consumption.json manifest export from the freshly built engine
    // dist BEFORE rendering, so the card's Data-Consumption Audit always mirrors
    // the current ENGINE_STATS_CONSUMPTION (the old hand-maintained AUDIT_ROWS
    // mirror rotted; the renderer now reads only this JSON). Also guarded
    // in-reverse by statsConsumption.test.ts.
    const exportScript = join(root, "packages", "runtime", "scripts", "export_engine_stats.mjs");
    if (existsSync(exportScript)) {
      await settle(spawn(process.execPath, [exportScript], { cwd: root, stdio: "ignore" }));
    }
    // [2026-10-11 staking plan] Single-bet stake plan from the engine's method
    // file, written where the renderer looks for it. Fail-soft: a missing method
    // file or a Python error only means the report says "not generated".
    const stakesMethod = methodFilePath(engineOutDir(tmpDir), date);
    if (existsSync(stakesMethod)) {
      await settle(
        spawn(
          py,
          [
            "-m",
            "tools.staking.plan",
            "--method",
            stakesMethod,
            "--out",
            join(tmpDir, "staking", `stakes_${date}.json`),
          ],
          { cwd: root, stdio: "ignore" }
        )
      );
    }
  }

  // [2026-09-14 E8 — render robustness] stdio "ignore" made render crashes
  // SILENT (09-14: the pipeline logged "no HTML" with zero explanation). Capture
  // stderr + log a line on nonzero exit so the next failure is diagnosable from
  // the log without a manual re-run.
  let renderErr = "";
  const res = spawn(
    py,
    [script, date, jsonPath, join(tmpDir, "reports", `oracle-top39-bets-${date}.html`)],
    { cwd: root, stdio: ["ignore", "ignore", "pipe"] }
  );
  res.stderr.on("data", (d: Buffer) => {
    renderErr += d.toString();
  });
  let spawnError: string | null = null;
  res.on("error", (err: Error) => {
    spawnError = err.message;
    renderErr += `spawn error: ${err.message}\n`;
  });
  await settle(res);
  if (spawnError != null) {
    log(`[pipeline] renderer spawn FAILED (${spawnError}) — publishing no HTML from this run\n`);
  }
  if ((res.exitCode !== 0 && res.exitCode != null) || spawnError != null) {
    log(
      `[pipeline] render_exit=${res.exitCode ?? "spawn-error"} ${renderErr.slice(0, 2000).trim()}\n`
    );
  }
  const candidate = join(tmpDir, "reports", `oracle-top39-bets-${date}.html`);
  if (res.exitCode !== 0 || spawnError != null) {
    // [2026-10-04] A crashed render must NOT leave a previous run's HTML in place
    // and let `existsSync` publish it. A golden replay that "passes" against last
    // week's artifact is worse than one that fails, so the stale file is removed
    // and htmlPath stays null.
    log(`[pipeline] render FAILED - not publishing a stale HTML: ${candidate}\n`);
    try {
      rmSync(candidate, { force: true });
    } catch {
      /* already gone, or locked; the null htmlPath is the outcome either way */
    }
    return {
      htmlPath: null,
      htmlPartPaths: [],
      error: spawnError ?? `renderer exit ${res.exitCode ?? "?"}`,
    };
  }
  if (!existsSync(candidate)) {
    return { htmlPath: null, htmlPartPaths: [], error: "renderer produced no file" };
  }
  // [2026-09-12 — 413 delivery fix] A fully-enriched top-50 page with the complete
  // raw payload can approach Telegram's 50MB sendDocument limit (09-12: 81.6MB →
  // 413 → workbook fallback → "HTML never sent"). Split the rendered page at
  // <details> fixture boundaries into self-contained part files under
  // TELEGRAM_HTML_BUDGET_BYTES; the sender delivers the parts.
  // NOTE: the split runs fresh on every invocation (no on-disk reuse — a
  // re-rendered page is byte-different from older part files), and Node's
  // writeFileSync(string, "utf8") writes exact bytes (no CRLF translation).
  const htmlPartPaths: string[] = [];
  const byteSize = statSync(candidate).size;
  if (byteSize > TELEGRAM_HTML_BUDGET_BYTES) {
    const html = readFileSync(candidate, "utf8");
    const parts = splitHtmlIntoParts(html, TELEGRAM_HTML_BUDGET_BYTES);
    const base = candidate.replace(/\.html$/i, "");
    const n = parts.length;
    log(
      `[pipeline] report ${Math.round(byteSize / 1024 / 1024)}MB exceeds the Telegram budget — splitting into ${n} parts\n`
    );
    for (let i = 0; i < n; i++) {
      const p = `${base}-part${i + 1}of${n}.html`;
      writeFileSync(p, parts[i]!, "utf8");
      htmlPartPaths.push(gzipOversizePart(p));
    }
  } else {
    htmlPartPaths.push(gzipOversizePart(candidate));
  }
  return { htmlPath: candidate, htmlPartPaths, error: null };
}

export interface Top39PipelineOpts {
  date: string;
  /** Repo root (worker passes ROOT; CLI defaults to the repo root). */
  root: string;
  /** Deterministic analysis clock (ORACLE_NOW_UTC re-runs). */
  nowUtc?: Date;
  /** Skip HTML rendering (JSON-only runs). */
  skipRender?: boolean;
  /** Python binary for the renderer. */
  pythonBin?: string;
  /** [2026-10-02 — overhaul P0/G1] Pre-built fixture index. The golden-replay
   *  CLI injects the frozen 2026-10-02 sidecar here so a replay never reads
   *  (or is shadowed by) the live daily sidecar / lake / feed tier. Absent ⇒
   *  the normal loadSportyBetIndex chain runs, byte-identical to before. */
  index?: Awaited<ReturnType<typeof loadSportyBetIndex>>;
  /** [2026-10-02 — overhaul P0/G1] Redirect every artifact this run writes
   *  (board JSON, archive, booking, learning, HTML) into this directory
   *  instead of `<root>/.tmp`. Used by the replay so a golden run never
   *  overwrites (or is archived beside) today's live artifacts. */
  outDir?: string;
  /** [2026-10-03 P0 — engine-merge seam] The sidecar file ACTUALLY loaded.
   *
   *  WHY THIS IS AN OPT AND NOT A DERIVATION. Plan §4.2 requires the Python
   *  spawn to receive `--sidecar <path> --now <iso>`, because the current
   *  bridge passes only the DATE — so a replay silently used the LIVE sidecar
   *  and the host clock while claiming to be a golden run. `index` can be
   *  injected without saying which file it came from, so the path has to be
   *  stated by whoever injected it. Absent ⇒ the live index source string,
   *  which is what a normal run means by it. */
  sidecarPath?: string;
  /** [2026-10-04 P8] Opus-analyst stage for the PYTHON engine spawn
   *  (`--analyst`). Absent => `replay` when `sidecarPath` was stated (a golden
   *  replay must never call a live model), else `on` only when
   *  ORACLE_ANALYST=on, else `off`. Never read by the TS engine. */
  analyst?: AnalystMode;
  /** [2026-10-04 P8] Test seam: the child-process spawner the Python engine
   *  facade uses (production leaves it undefined => node's real spawn). */
  engineSpawnFn?: SpawnFn;
}

export async function runTop39Pipeline(
  opts: Top39PipelineOpts
): Promise<Top39PipelineResult | null> {
  const { date, root } = opts;
  // [2026-10-02 — overhaul P0/G1] An injected index (golden replay) bypasses
  // the load chain entirely; otherwise this is the unchanged live path.
  const index = opts.index ?? (await loadSportyBetIndex(date));
  if (!index?.events?.length) return null; // caller decides the no-fixtures UX
  // [2026-10-02 — overhaul P0/G1] Artifact root. Defaults to `<root>/.tmp` so
  // every existing join(root, ".tmp", …) below stays byte-identical; the replay
  // points it at `.tmp/replay/<date>` so a golden run is hermetic.
  const TMP = opts.outDir ?? join(root, ".tmp");

  // [v2-P8 F-09] Apply the data-derived STRONGLY bar before the slate runs.
  // Best-effort: absent/invalid JSON ⇒ the 85 / 0.65 fallback (logged).
  // [2026-10-03 P0] The resolved bar is kept for the engine inputs file — the
  // Python engine gates on the SAME bar (plan §4.2 lists strongBar as an input),
  // and a bar TS applied silently while Python assumed the default would be a
  // divergence with no visible cause.
  let strongBarForInputs: { overallGt: number; probGt: number } | undefined;
  try {
    const barPath = join(root, "docs", "strong_bar_calibration.json");
    const bar = parseStrongBar(existsSync(barPath) ? readFileSync(barPath, "utf8") : undefined);
    setStrongBar(bar);
    strongBarForInputs = { overallGt: bar.overallGt, probGt: bar.probGt };
    process.stdout.write(
      `[pipeline] STRONG-BAR: overall > ${bar.overallGt} AND prob > ${(bar.probGt * 100).toFixed(0)}%\n`
    );
  } catch {
    resetStrongBar();
  }

  const newsByTeam = await buildNewsByTeam(index.events, date);
  const lakeBaselines = loadLakeBaselines();
  const consensusByEvent = loadConsensusByEvent(root);
  const platformByFixture = loadPlatformByFixture(root, date);
  // [2026-09-14 E8 — v3 W] An EMPTY platform sidecar is the concrete
  // all-providers-failed state (the fetcher writes nothing on 402/403/off):
  // the engine must NOT lean on unified-platform consensus this run — pass
  // the BLOCKED flag into the slate (consensus zeroed, logged engine-side).
  const webGateBlocked = platformByFixture.size === 0;
  const calibrationFactor = loadCalibrationFactor(root);

  // [2026-10-03 P0 — engine-merge seam] Resolve ORACLE_ENGINE and WRITE the
  // inputs file the Python engine is spawned with. Both are deliberately
  // side-effect-only at P0: nothing reads them until P8, so a live board today
  // is byte-identical with or without this block. What P0 buys is that the
  // spawn arguments, the clock and the sidecar path are already being recorded
  // on every run — so P8's first act is wiring a file that already exists
  // rather than inventing the handover under delivery pressure.
  //
  // Plain English: we now write down what we fed the old engine, so the new
  // engine can be given exactly the same inputs when it takes over.
  const engineMode = resolveEngineMode(process.env);
  const pipelineClock = opts.nowUtc
    ? opts.nowUtc
    : process.env.ORACLE_NOW_UTC
      ? new Date(process.env.ORACLE_NOW_UTC as string)
      : new Date();
  // [2026-10-04 P8] A PATH the Python engine can open. `index.source` is only a
  // tier label ("lake" | "feed" | "sidecar"), never a path, so a live run points
  // at the live sidecar file; a replay states its frozen file via opts.sidecarPath.
  const engineSidecarPath = opts.sidecarPath ?? SPORTYBET_SIDECAR_PATH;
  // [2026-10-21 V2-STATUS] The population Python is handed. The gate and the
  // rendered coverage census both reconcile against THIS — the live card the
  // engine reports on — never the lake index, which mid-day still holds the
  // morning's fixtures for matches that have since kicked off (that drift
  // withheld a healthy 161-fixture board as "161 ≠ 189").
  const engineBannedIds = engineBannedEventIds(index.events, isBannedEventId);
  const sidecarFixtureCensus = countReportedFixtures(engineSidecarPath, root, engineBannedIds);
  const lakeCensus = (index.events ?? []).length;
  if (sidecarFixtureCensus > 0 && lakeCensus !== sidecarFixtureCensus) {
    process.stderr.write(
      `[pipeline] census drift (informational): lake ${lakeCensus} vs sidecar ` +
        `${sidecarFixtureCensus} — ${lakeCensus - sidecarFixtureCensus} lake fixture(s) are off ` +
        `today's card (kickoff passed or never priced); the board reconciles against the sidecar\n`
    );
  }
  const inputsPath = writeEngineInputs(
    TMP,
    buildEngineInputs(
      {
        date,
        sidecarPath: engineSidecarPath,
        nowUtc: pipelineClock,
        webGateBlocked,
        ...(calibrationFactor != null ? { calibrationFactor } : {}),
        ...(strongBarForInputs ? { strongBar: strongBarForInputs } : {}),
        newsByTeam: newsByTeam as unknown as Map<string, unknown[]>,
        platformByFixture: platformByFixture as unknown as Map<string, unknown[]>,
        consensusByEvent,
        lakeBaselines,
        // [2026-10-04 F] Python read none of these three: pivots staked as if
        // the ledger were empty, banned fixtures TS drops were priced, and the
        // slate could not prove which capture it read.
        ledgerN: readLedgerN(root),
        bannedEventIds: engineBannedIds,
        sidecarSha256: sidecarSha256(engineSidecarPath, root),
      },
      CONTRACT_VERSION
    )
  );
  // [2026-10-17 L1a] Live runs only (a replay already names its frozen sidecar): keep the exact
  // bytes the engine reads so this day's board can be replayed later.
  if (opts.sidecarPath == null) {
    const arch = archiveSidecar(engineSidecarPath, root, date);
    if (!arch.ok)
      process.stderr.write(`[pipeline] sidecar archive FAILED — ${arch.reason}
`);
    // [2026-12-05 owner ruling] Overwrite-only: this is the ONE capture kept for the
    // date (earlier captures are replaced), so the log names it and its sha — the
    // audit trail from `inputs_<date>.json.sidecarSha256` to bytes is the sha itself.
    else process.stdout.write(`[pipeline] sidecar capture ${arch.gz} (sha256 ${arch.sha256})\n`);
  }
  process.stdout.write(
    `[pipeline] engine-mode: ${engineMode.mode} (${engineMode.source})` +
      `${inputsPath ? ` · inputs ${inputsPath}` : " · inputs write failed (python cannot run)"}\n`
  );

  // [2026-10-04 P8 — engine-merge seam] ONE call site for the slate, whichever
  // engine decides it — always Python now (D20a); a Python failure yields the
  // NO-BET card plus an operator alert, never a TS board.
  // [§23] The live Opus 5.5 review is ON by default (veto-only); outage =
  // pass-through. ORACLE_ANALYST=off disables only the review.
  const analyst: AnalystMode =
    opts.analyst ??
    (opts.sidecarPath != null ? "replay" : process.env.ORACLE_ANALYST === "off" ? "off" : "on");
  // [D20a] The TS engine no longer decides or backs up a board, so no `tsRun`
  // is passed (runEngineSlate never called it).
  // [2026-10-25] The budget scales with the card the engine was handed: a fixed
  // 15 min killed the healthy 819-fixture run at 07:17. Logged so the next
  // timeout report carries the number it died against.
  const engineTimeoutMs = resolveEngineTimeoutMs(
    process.env,
    engineMode.mode,
    sidecarFixtureCensus
  );
  if (engineMode.mode === "python" || engineMode.mode === "hfpts") {
    process.stdout.write(
      `[pipeline] engine budget ${Math.round(engineTimeoutMs / 1000)}s for ${sidecarFixtureCensus} fixture(s)` +
        `${process.env.ORACLE_ENGINE_TIMEOUT_MS ? " (ORACLE_ENGINE_TIMEOUT_MS override)" : ""}\n`
    );
  }
  const engineRun = await runEngineSlate({
    mode: engineMode.mode,
    date,
    inputsPath,
    sidecarPath: engineSidecarPath,
    nowUtc: pipelineClock,
    analyst,
    tmpRoot: TMP,
    ...(opts.pythonBin ? { pythonBin: opts.pythonBin } : {}),
    timeoutMs: engineTimeoutMs,
    ...(opts.engineSpawnFn ? { spawnFn: opts.engineSpawnFn } : {}),
    // A hermetic replay (outDir set) must not write into the LIVE health window.
    ...(opts.outDir
      ? {}
      : {
          recordRun: (r: { date: string; ok: boolean }) => {
            const pyHealth = recordPythonEngineRun(root, r.date, r.ok);
            // [Phase 3.4 observability] A silent, sustained fallback (the Python
            // engine failing while TS carries the board) surfaces as an ALERT
            // instead of looking like a healthy run.
            if (pyHealth.alert) {
              process.stderr.write(
                `[pipeline][ALERT] python-engine fallback rate ` +
                  `${(pyHealth.fallbackRate * 100).toFixed(0)}% over last ${pyHealth.n} runs ` +
                  `(${pyHealth.fallbacks} fallbacks) — TS-only board shipping\n`
              );
            }
          },
        }),
  });
  const slate = engineRun.slate;
  const pythonDecided = engineRun.engineUsed === "python";
  const slateSelected = slate.selectedTop39 ?? [];
  // [2026-10-04 P8] Dual-key receipt for the renderer's chip + the result:
  // present only when Python actually produced a valid board this run
  // (shadow: the diff's own counts; python: the board IS Python's). Rows are
  // Python's MONEY rows: stake-0 Supported rows (§4.3a) are not picks.
  const pyMoneyRows = slateSelected.filter((r) => {
    const t = r as { track?: string; tier?: string };
    return t.track !== "supported" && t.tier !== "supported";
  }).length;
  const pythonReceipt: { mode: "shadow" | "python"; rows: number; agreed: number } | null =
    pythonDecided
      ? { mode: "python", rows: pyMoneyRows, agreed: pyMoneyRows }
      : engineRun.shadow?.python.ok && engineRun.shadow.summary
        ? {
            mode: "shadow",
            rows: engineRun.shadow.summary.pyRows - engineRun.shadow.summary.pySupportedRows,
            agreed: engineRun.shadow.summary.bothMoney,
          }
        : null;
  // "Single-engine day" caption warning: only when Python was the DECIDER and
  // failed (`python` mode fell back). In `shadow` Python is an observer, so a
  // Python miss must not alter the delivered caption (shadow never changes the
  // TS board); `ts` is the operator's explicit choice.
  const singleEngine =
    (engineRun.mode === "python" || engineRun.mode === "hfpts") && !pythonDecided;
  // ── [Phase 4 — dual-key second key] Python engine mode ONLY, on the TS
  // fallback board (when Python decided there are no TS rows to cross-check).
  // `shadow` (default) computes the verdict and logs it, NEVER withholds;
  // `on` withholds demoted rows; `off` skips. `ts` / `shadow` engine modes
  // never reach this block, so the default path is byte-identical.
  let selected = slateSelected;
  if ((engineRun.mode === "python" || engineRun.mode === "hfpts") && !pythonDecided) {
    const dkRaw = process.env.ORACLE_DUALKEY ?? process.env.ORACLE_DUAL_KEY;
    const dkMode = resolveDualKeyMode(dkRaw);
    const dkWarn = dualKeyPipelineWarning(dkRaw);
    if (dkWarn) process.stdout.write(`${dkWarn}\n`);
    if (dkMode !== "off") {
      // A missing/unreadable slate ⇒ null ⇒ singleEngine keeps every TS row.
      // Casts are structural only (`OracleBetCandidate` lacks the gate's
      // index signature): `verdict.rows` holds the SAME row objects, so the
      // `on`-path reassignment is identity-preserving.
      const verdict = applyDualKey(
        selected as unknown as DualKeyBoardRow[],
        readPythonSlateBoard(TMP, date),
        { mode: dkMode }
      );
      process.stdout.write(`${dualKeyLogLine(verdict)}\n`);
      if (verdict.demoted.length > 0) {
        process.stdout.write(
          `[pipeline] dual-key detail: ${verdict.demoted
            .slice(0, 12)
            .map((d) => `${d.key} · ${d.reason}`)
            .join("; ")}\n`
        );
      }
      if (dkMode === "on") selected = verdict.rows as unknown as typeof selected;
    }
  }
  const selectedSet = new Set(slateSelected);
  // ── [2026-09-14 E7+E9 — v3 X/H-7/B-6] Computed Confidence grade + Strength
  // Index. One computed answer for "what is best?": every row is graded
  // (A/B/C) from the seated family's tally count, the scoring-row sample
  // depth, the conviction tier, the price-vs-fair divergence, any negative
  // H-7 modifier (pivotValueFail caps at C) and its ladder descent — and the
  // Strength Index re-sorts the board best-first (grade ⇒ count ⇒ stake ⇒
  // price). DISPLAY-ONLY this slice (B2 shadow): the grades + the bound
  // stake ride the artifact; the engine's own stakePct is untouched.
  // [2026-10-04 P8] When PYTHON decided the board, the TS grade / Strength-Index
  // re-sort does not run: Python owns the ranking (and any `conf`/`strengthIndex`
  // it stamped rides through untouched). TS-decided boards are byte-identical.
  const graded = (pythonDecided ? [] : selected).map((c) => {
    const ladder = c.familyLadder;
    const family = ladder?.family ?? "GOALS";
    // [2026-09-19 tally-supremacy — Phase 5 wiring] The indicator count behind
    // the grade is now the CANDIDATE'S OWN weighted tally (engine marketTally,
    // empirical-Bayes shrink-weighted, stamped on every candidate by the slate
    // selection loop) — the same primary key that seated the pick. The old
    // family-confluence counters remain only as a fallback for legacy rows
    // without a stamped tally (fail-open, pre-tally payloads unchanged).
    const tallyCount = tallyScoreToCount(c.tallyScore);
    const indicatorCount =
      tallyCount > 0
        ? tallyCount
        : family === "CORNERS"
          ? (c.cornerConfluence?.count ?? 0)
          : family === "HT"
            ? (c.fhConfluence?.count ?? 0)
            : family === "SUPPRESSION"
              ? (c.suppressionConfluence?.count ?? 0)
              : (c.goalConfluence?.count ?? 0);
    const odds = c.bookOdds ?? 0;
    const modelProb = c.modelProb ?? 0;
    const fair = modelProb > 0 ? 1 / modelProb : null;
    const priceVsFair = fair != null && odds > 0 ? Math.abs(odds - fair) / fair : null;
    const isCorners = (c.marketType as string).startsWith("corners");
    const descent = ladder != null && ladder.family !== "PASS" && ladder.firstRung !== true;
    const grade = gradeRow({
      indicatorCount,
      nHome: c.scoringN?.home ?? null,
      nAway: c.scoringN?.away ?? null,
      tier: c.tier ?? "E",
      negativeModifier: c.pivotValueFail ?? null,
      descent,
      priceVsFair,
      isCorners,
    });
    return {
      row: c,
      grade,
      gradeStakePct: bindStakeGrade(grade, c.stakePct, isCorners),
      indicatorCount,
    };
  });
  const gradeByRow = new Map(graded.map((g) => [g.row, g]));
  const rendererRows = selected.map((c) => {
    if (pythonDecided) return { ...c, odds: c.bookOdds ?? 0 };
    const g = gradeByRow.get(c);
    return { ...c, odds: c.bookOdds ?? 0, conf: g?.grade, gradeStakePct: g?.gradeStakePct };
  });
  // [2026-09-17 E10b — QUARANTINE] The row identity the harness quarantines
  // and the pipeline withholds. Market-level, so a bad price on ONE market
  // never removes a clean sibling market row of the same fixture.
  const rowIdOf = (c: { home: string; away: string; market: string }): string =>
    `${c.home}|${c.away}::${c.market}`;
  // [EP2-7] Single pipeline clock: kickoff stamps AND the harness cutoff read
  // the same instant (ORACLE_NOW_UTC honored — a replay replays the gate too,
  // never wall-clock). Previously the cutoff used `new Date()` even under a
  // replay override, which broke replay equality.
  const pipelineNow =
    opts.nowUtc ?? (process.env.ORACLE_NOW_UTC ? new Date(process.env.ORACLE_NOW_UTC) : new Date());
  // v3 B-6/X: the Strength Index is computed AFTER the harness block below, so
  // a quarantined row can never appear in the best-first ranking.

  // ── [2026-09-14 E8 — v3 W] Web-gate status + deviation-risk list ───────────
  // Status from a BLOCKED fetch (empty sidecar) through PARTIAL/VERIFIED per
  // selected-fixture coverage; the risk list rides the audit header when
  // BLOCKED so the owner can manual-check the unverified families. External
  // predictions are never synthesised (v3 fabrication ban).
  const coveredSelected = selected.filter((c) => {
    const k1 = `${teamSlugOf(c.home)}|${teamSlugOf(c.away)}`;
    const k2 = `${teamSlugOf(c.away)}|${teamSlugOf(c.home)}`;
    return platformByFixture.has(k1) || platformByFixture.has(k2);
  }).length;
  const webGate: WebGateResult = webGateStatus(
    coveredSelected,
    selected.length,
    platformByFixture.size
  );

  // ── [2026-09-17 E10 — v3 G-10] Validation harness (V-1/V-2/V-3) ────────────
  // Post-slate, PRE-render gate. Shadow by default (ORACLE_V3_HARNESS, same
  // tri-state law as ORACLE_V3_TALLY): run + report + ride the payload, NEVER
  // blocks. "live" flips FAIL ⇒ no render; the worker fires the operational
  // harness-fail alert (bypasses the picks gate) and stamps the placeholder.
  const harnessMode = parseHarnessMode(process.env.ORACLE_V3_HARNESS);
  let harness: HarnessResult | null = null;
  let harnessFailed = false;
  if (harnessMode !== "off") {
    const norm = (s: string): string =>
      s
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, " ")
        .trim();
    type IndexEvent = (typeof index.events)[number];
    const eventByKey = new Map<string, IndexEvent>();
    for (const ev of index.events ?? []) {
      if (!ev.home || !ev.away) continue;
      eventByKey.set(`${norm(ev.home)}|${norm(ev.away)}`, ev);
      eventByKey.set(`${norm(ev.away)}|${norm(ev.home)}`, ev);
    }
    const countsOf = (c: IndexEvent | (typeof selected)[number]) => {
      const r = c as unknown as Record<string, { count?: number } | undefined>;
      return {
        goals: r.goalConfluence?.count ?? 0,
        fh: r.fhConfluence?.count ?? 0,
        corners: r.cornerConfluence?.count ?? 0,
        suppression: r.suppressionConfluence?.count ?? 0,
      };
    };
    const rows: HarnessRow[] = rendererRows.map((c) => {
      const cr = c as Record<string, unknown>;
      const home = cr.home as string;
      const away = cr.away as string;
      const ev = eventByKey.get(`${norm(home)}|${norm(away)}`);
      const detail = (ev as { detail?: unknown } | undefined)?.detail;
      const detailJson = detail != null ? JSON.stringify(detail) : "";
      const evRec = ev as Record<string, unknown> | undefined;
      const detailRec = detail as Record<string, unknown> | undefined;
      const counts = countsOf(cr as unknown as IndexEvent);
      const sn = cr.scoringN as { home?: number | null; away?: number | null } | undefined;
      return {
        key: `${home}|${away}`,
        // [2026-09-17 E10b] Market-level row identity = the quarantine unit.
        rowId: rowIdOf({ home, away, market: cr.market as string }),
        market: cr.market as string,
        odds: (cr.bookOdds as number | undefined) ?? (cr.odds as number | undefined) ?? 0,
        modelProb: (cr.modelProb as number | undefined) ?? null,
        nHome: sn?.home ?? null,
        nAway: sn?.away ?? null,
        goalsCount: counts.goals,
        fhCount: counts.fh,
        cornersCount: counts.corners,
        suppCount: counts.suppression,
        eventId:
          (detailRec?.eventId as string | undefined) ??
          (evRec?.eventId as string | undefined) ??
          null,
        kickoffUtc: (cr.kickoffUtc as string | undefined) ?? null,
        inIndex: ev != null,
        catalogue: detailJson ? extractPriceCatalogue(detailJson) : [],
        // [2026-10-03 X5] The row's core side, from the ENGINE's own
        // sideOfMarket — the same law slate.sanityGates counts the side-skew
        // census with, so a single-side-flood ❌ can name its offending rows
        // instead of guessing which rows were bad.
        side: sideOfMarket(String(cr.marketType ?? "")),
        // [EP2-3] Tail-guard stamp rides the candidate row (engine); the
        // divergence seat is never taken (engine-test guard) so the stamp is
        // a constant false the harness verifies.
        tailGuarded: (cr as Record<string, unknown>).tailGuard != null,
        divergenceSeated: false,
      };
    });
    // [2026-10-04 G] A PYTHON-decided board carries no family confluence
    // counters; V-1 checks its C'/X' tally against the row's own block votes
    // instead — on EVERY row (cheap), so one tampered row cannot hide outside a sample.
    const samples: HarnessSample[] = pythonDecided
      ? rendererRows.map((c, i) => {
          const cr = c as Record<string, unknown>;
          const k = `${norm(cr.home as string)}|${norm(cr.away as string)}`;
          // Raw detail feeds the V-NULL recount — once per fixture, so a second
          // row of the same fixture can never double-count a missing field.
          const first =
            rendererRows.findIndex((o) => {
              const or = o as Record<string, unknown>;
              return `${norm(or.home as string)}|${norm(or.away as string)}` === k;
            }) === i;
          const detail = (eventByKey.get(k) as { detail?: unknown } | undefined)?.detail;
          return pythonTallySample(
            cr,
            first ? ((detail ?? null) as Record<string, unknown> | null) : null,
            { hfpts: slate.engineMeta?.engineId === "hfpts" }
          );
        })
      : deterministicSample(
          [...rendererRows].sort((a, b) =>
            `${(a as Record<string, unknown>).home}|${(a as Record<string, unknown>).away}`.localeCompare(
              `${(b as Record<string, unknown>).home}|${(b as Record<string, unknown>).away}`
            )
          ),
          5
        ).map((c) => {
          const cr = c as Record<string, unknown>;
          const ev = eventByKey.get(`${norm(cr.home as string)}|${norm(cr.away as string)}`);
          const detail = (ev as { detail?: unknown } | undefined)?.detail;
          return {
            key: `${cr.home}|${cr.away}`,
            engine: countsOf(cr as unknown as IndexEvent),
            rawStats: (detail ?? null) as Record<string, unknown> | null,
            // [2026-10-03 overhaul X15] V-1 must apply the SAME plausibility screen
            // as the engine, including its senior's-vs-youth/women carve-out. Absent
            // ⇒ UNKNOWN ⇒ fail-open, never a guessed archetype.
            league: (cr.league as string | undefined) ?? "",
          };
        });
    harness = runValidationHarness({
      date,
      cutoffUtc: pipelineNow.toISOString(),
      samples,
      rows,
      fixtureReports: (slate.fixtureReports ?? []) as Array<{ status?: string | null }>,
      fixturesScraped: sidecarFixtureCensus,
      checklist: loadHarnessChecklist(root),
      // [2026-09-17 E10b] V-3 is its OWN gate, default OFF: a missing human
      // spot-check must never withhold the owner's card. The harness mode only
      // decides ENFORCEMENT (board-scope fail-closed + row quarantine).
      v3Blocking: process.env.ORACLE_V3_CHECKLIST_REQUIRED === "true",
      enforce: harnessMode === "live",
      // [2026-10-03 X5] The engine's Pre-Final Validation checklist + the side
      // census its side-skew claim is computed from. Before X5 this checklist
      // reached ONLY the renderer, so a ❌ decorated the card while every
      // offending row still shipped — the gate had no teeth. Feeding it here
      // makes it a gate input: a failing claim quarantines its rows (side
      // flood) or withholds the board (a claim with no row identity), with the
      // reason recorded on each quarantined row.
      ...(slate.validationChecks ? { preFinalValidation: slate.validationChecks } : {}),
      ...(slate.sanityGates
        ? {
            preFinalSideCensus: {
              sideSkew: slate.sanityGates.sideSkew,
              sideSkewTripped: slate.sanityGates.sideSkewTripped,
              sideAwayCount: slate.sanityGates.sideAwayCount,
              sideHomeCount: slate.sanityGates.sideHomeCount,
            },
          }
        : {}),
      // [EP2-3] V-PI / V-DIV / V-NULL census claims ride the same input. Each
      // census is absent when its gate is off (byte-identical release) — the
      // harness renders SKIP for an absent census, never a guessed verdict.
      ...(slate.priceIntegrityCensus
        ? {
            priceIntegrity: {
              tolPp: slate.priceIntegrityCensus.tolPp,
              matched: slate.priceIntegrityCensus.matched,
              mismatched: slate.priceIntegrityCensus.mismatched,
              candidateLegsChecked: slate.priceIntegrityCensus.candidateLegsChecked,
              legsChecked: slate.priceIntegrityCensus.legsChecked,
            },
          }
        : {}),
      ...(slate.divergenceReport
        ? {
            divergence: {
              marketGroups: slate.divergenceReport.marketGroups,
              blindSpotCount: slate.divergenceReport.blindSpotCount,
              strongBlindSpotCount: slate.divergenceReport.strongBlindSpotCount,
              bars: {
                blindSpotPp: slate.divergenceReport.bars.blindSpotPp,
                minN: slate.divergenceReport.bars.minN,
                minBlindShare: slate.divergenceReport.bars.minBlindShare,
              },
              ranked: slate.divergenceReport.marketGroupsRanked.map((g) => ({
                n: g.n,
                meanAbsEdgePp: g.meanAbsEdgePp,
                shareOver10pp: g.shareOver10pp,
                exploitability: g.exploitability,
              })),
              blindSpots: slate.divergenceReport.blindSpots.map((g) => ({
                n: g.n,
                meanAbsEdgePp: g.meanAbsEdgePp,
                shareOver10pp: g.shareOver10pp,
              })),
              strongBlindSpots: slate.divergenceReport.strongBlindSpots.map((g) => ({
                n: g.n,
                meanAbsEdgePp: g.meanAbsEdgePp,
              })),
            },
          }
        : {}),
      ...(slate.nullMapCensus
        ? {
            nullMap: {
              fixturesAudited: slate.nullMapCensus.fixturesAudited,
              fieldCount: slate.nullMapCensus.fieldCount,
              missingByField: slate.nullMapCensus.missingByField,
              noGoalsSourceCount: slate.nullMapCensus.noGoalsSourceCount,
              noGoalsSource: slate.nullMapCensus.noGoalsSource,
            },
          }
        : {}),
      tailGuardOn: slate.nullMapCensus?.mode === "on",
    });
    harnessFailed = harnessMode === "live" && harness.boardBlocked;
    process.stdout.write(
      `[pipeline] V-HARNESS: ${harness.verdict}${degradedInputsSuffix(readInputHealth(TMP, date))} (mode=${harness.mode}, ` +
        `V-1 ${harness.v1.matched}/${harness.v1.sampled} matched · ${harness.v1.skipped} skipped, ` +
        `V-PI ${harness.vPi.status} ${harness.vPi.matched}/${harness.vPi.matched + harness.vPi.mismatched + harness.vPi.skipped} · ` +
        `V-DIV ${harness.vDiv.status} ${harness.vDiv.groupsChecked} groups · ` +
        `V-NULL ${harness.vNull.status} (tail-guarded on board: ${harness.vNull.tailGuardedOnBoard}), ` +
        `V-3 ${harness.v3}, quarantine ${harness.quarantine.length}` +
        `${harness.quarantineEnforced ? " ENFORCED" : " advisory"})\n`
    );
    if (harnessFailed) {
      // BOARD-scope only: the counting itself is suspect ⇒ fail-closed.
      process.stdout.write(
        `[pipeline] V-HARNESS FAIL — board BLOCKED (board-scope): ${harness.checks
          .filter((c) => !c.ok && c.scope !== "row")
          .map((c) => `${c.code}(${c.detail})`)
          .join("; ")
          .slice(0, 1500)}\n`
      );
    }
    if (harness.quarantine.length > 0) {
      process.stdout.write(
        `[pipeline] V-HARNESS quarantine${harness.quarantineEnforced ? " (WITHHELD)" : " (advisory)"}: ` +
          `${harness.quarantine
            .slice(0, 12)
            .map((q) => `${q.key} · ${q.market} [${q.codes.join("+")}]`)
            .join("; ")}\n`
      );
    }
  }

  // ── [2026-09-17 E10b — QUARANTINE rollout (owner Option B)] ──────────────
  // The owner's rule: the card must ALWAYS arrive. So a corrupt ROW is
  // withheld instead of the whole board: quarantined rows never reach the HTML
  // table, the Strength Index ranking or the booking slip — every clean row
  // still ships, and the report's QUARANTINE section names exactly what was
  // withheld and why (code + human detail). A BOARD-scope failure is the one
  // case that still withholds the board (above), because a broken counter
  // makes every row's evidence suspect.
  // Shadow mode reports the same list WITHOUT withholding — a board mutation
  // stays behind the flag until the E11 corpus replay clears it.
  const quarantinedRowIds = new Set(harness?.quarantineEnforced ? harness.quarantinedRowIds : []);
  // [EP2-7] Kickoff-gate proof, stamped at pipeline time (determinism law):
  // every shipped row carries its bettable-by deadline + still-to-play state.
  // [EP2-9] Variance band (display-only): stamped only when
  // ORACLE_VARIANCE_BAND is shadow/on; off (default) ⇒ today's exact artifact.
  const varianceMode = (() => {
    const v = (process.env.ORACLE_VARIANCE_BAND ?? "").trim().toLowerCase();
    if (v === "shadow" || v === "on") return v;
    if (v !== "" && v !== "off") {
      process.stderr.write(
        `[pipeline] ORACLE_VARIANCE_BAND=${process.env.ORACLE_VARIANCE_BAND} unrecognised — safe default off kept\n`
      );
    }
    return "off" as const;
  })();
  // [2026-10-03 X5] The pre-final gate's rows are dropped HERE — after the
  // harness ran, before every downstream consumer (slips, ranking, booking,
  // learning, payload, caption). Nothing downstream can re-admit them.
  const boardRows = rendererRows
    .filter((c) => !quarantinedRowIds.has(rowIdOf(c)))
    .map((c) => {
      const cr = c as Record<string, unknown>;
      const base = {
        ...c,
        ...stampKickoffGateRow(cr.kickoffUtc as string | null | undefined, pipelineNow),
      };
      if (varianceMode === "off") return base;
      const sn = cr.scoringN as { home?: number | null; away?: number | null } | undefined;
      const ns = [sn?.home, sn?.away].filter(
        (n): n is number => typeof n === "number" && Number.isFinite(n)
      );
      const band = varianceBandFor({
        lowVariance: cr.lowVariance === true,
        odds: (cr.bookOdds as number | undefined) ?? (cr.odds as number | undefined) ?? 0,
        sampleN: ns.length > 0 ? Math.min(...ns) : null,
      });
      return band == null ? base : { ...base, varianceBand: band };
    });
  const quarantinedRows = rendererRows.filter((c) => quarantinedRowIds.has(rowIdOf(c)));
  // [2026-10-03 X5] The NO-BET day stays REACHABLE through a quarantine: an
  // emptied board IS a no-bet day, and the engine's own `slate.noBet` (false —
  // it did select rows) would otherwise ship an empty board with no stated
  // reason. `noBetCause` names why whenever rows were withheld.
  const noBetState = resolveNoBet({
    shippedRows: boardRows.length,
    selectedRows: rendererRows.length,
    withheldRows: quarantinedRows.length,
    engineNoBet: slate.noBet,
    codes: withheldRowCodes(harness, quarantinedRows),
  });
  const noBet = noBetState.noBet;
  const noBetCause = noBetState.cause;
  if (noBet && noBetCause) {
    process.stdout.write(`[pipeline] NO-BET: ${noBetCause}\n`);
  }
  // The log reports the DISCOVERED set (shadow discovers without withholding,
  // so the enforced partition above is empty there).
  const discovered = harness?.quarantine ?? [];
  if (discovered.length > 0) {
    process.stdout.write(
      `[pipeline] quarantine${harness?.quarantineEnforced ? " (WITHHELD)" : " (advisory — not withheld)"}: ` +
        `${discovered.length} row(s) of ${rendererRows.length}\n`
    );
  }

  // ── [2026-09-14 E7+E9 — v3 X/H-7/B-6] Strength Index (best-first) ────────
  // Computed AFTER the harness so a withheld row can never be recommended.
  const strengthIndexList: unknown[] = pythonDecided
    ? (((slate as { strengthIndex?: unknown }).strengthIndex as unknown[] | undefined) ?? [])
    : strengthIndex(
        graded
          .filter((g) => !quarantinedRowIds.has(rowIdOf(g.row)))
          .map((g) => ({
            home: g.row.home,
            away: g.row.away,
            market: g.row.market,
            grade: g.grade,
            indicatorCount: g.indicatorCount,
            stakePct: g.row.stakePct,
            bookOdds: g.row.bookOdds ?? 0,
          }))
      ).map((r, i) => ({ rank: i + 1, ...r }));

  // [C3] Just-outside reserves — next 5 ranked candidates not selected.
  const reserves = pythonDecided
    ? (slate.reserves ?? []).slice(0, 5).map((c) => ({ ...c, odds: c.bookOdds ?? 0 }))
    : (slate.candidates ?? [])
        .filter((c) => !selectedSet.has(c))
        .sort((a, b) => (b.consensus ?? 0) - (a.consensus ?? 0))
        .slice(0, 5)
        .map((c) => ({ ...c, odds: c.bookOdds ?? 0 }));

  mkdirSync(TMP, { recursive: true });
  const jsonPath = join(TMP, `top39_final_${date}.json`);
  // [EP2-8 — S2 SHADOW ONLY] The Step-7 slip this board WOULD book: computed
  // and published, never booked. The legacy `bookAccumulator` path below runs
  // untouched until the S3 flip. Absent when ORACLE_SLIP_POLICY is off, so
  // `off` is byte-identical. Computed BEFORE the payload so the artifact can
  // carry it (the booking block stays where it is — render reads the booking
  // file, so booking must land before render).
  const slipMode = resolveSlipPolicyMode();
  // [Phase 6 R8] Live re-price: every board row is re-checked against the LIVE
  // book before the slip policy builds codes. Rows whose live EV falls below
  // the track floor (or that suspended) are dropped with a census reason;
  // fetch failures KEEP the row. `off` (ORACLE_REPRICE=off) is byte-identical
  // to the pre-Phase-6 pipeline.
  const repriceMode = resolveRepriceMode();
  // [review F5] ONE live-book cache for the board re-price AND the slip booking
  // below (failed fetches remembered, 2-min success reuse, fetch-time budget).
  let liveCache: LiveFetchCache | null = null;
  let repricedRows = boardRows;
  let repriceCensus = null as null | Awaited<ReturnType<typeof repriceBoardRows>>["census"];
  if (repriceMode === "on" && boardRows.length > 0) {
    const booking = await import("@oracle/booking");
    // [2026-10-11] Directive boards: each row's exact SportyBet outcome (`book_as`)
    // from the method file, keyed eventId|type_key (a board row's `market` IS the
    // type_key). The re-price then resolves that outcome instead of the legacy
    // label mapper, which cannot map team totals / Goal Bounds / 2nd-half 1X2+DC /
    // "Home Team Or Over X.5" (the 15 "fetch-failed" rows of 2026-10-11).
    // [review F1] The index also carries each row's method leg: p_vote (the pick
    // edge gate is judged on it, §19.7), goal-rich Over floor (§19.5), and it
    // joins on the board label too ("Over 1.5" is the row of "Over/Under Over 1.5").
    const repriceBinds = isDirectiveEngineMeta(slate.engineMeta)
      ? (() => {
          const di = loadDirectiveInputs(TMP, date);
          return di ? directiveBoardIndex(di.method) : null;
        })()
      : null;
    const safetyParams = repriceBinds ? loadBookingSafetyParams() : null;
    // [§23] Seven-slip boards book at whatever live price exists: the board
    // re-price skips its price window, EV floor and live value re-check.
    const sevenBoard = (() => {
      try {
        const di = isDirectiveEngineMeta(slate.engineMeta) ? loadDirectiveInputs(TMP, date) : null;
        const m = di?.method;
        return !!m && slipKindsOf(m).some((k) => isSevenKind(k));
      } catch {
        return false;
      }
    })();
    liveCache ??= createLiveFetchCache(booking.fetchEventData);
    const repriced = await repriceBoardRows(
      boardRows.map((c) =>
        boardRepriceRow(
          c,
          repriceBinds?.get(
            methodLegKey(String((c as { eventId?: unknown }).eventId ?? ""), String(c.market))
          ),
          safetyParams?.slipRules
        )
      ),
      {
        fetchEventData: liveCache.fetch,
        ...(safetyParams
          ? { directive: { ...safetyParams, ...(sevenBoard ? { seven: true as const } : {}) } }
          : {}),
        resolveLive: (liveData, target) => {
          const res = booking.resolveSelection(
            liveData as Parameters<typeof booking.resolveSelection>[0],
            target as Parameters<typeof booking.resolveSelection>[1]
          );
          if (res.matched) {
            return { matched: true, liveOdds: res.selection.odds, suspended: false };
          }
          const reason = res.unmatched?.reason ?? null;
          return { matched: false, liveOdds: null, suspended: reason === "suspended" };
        },
        mapMarket: (market, selection) => booking.mapMarket(market, selection),
        evFloorFor: (track, odds) =>
          track === "banker" ? OD1_BANKER_EV_TOLERANCE : valueEvFloorFor(odds),
        pushAwareEv: (p, pushProb, odds) => pushAwareEvOf(p, pushProb, odds),
        pushProbOf: (r) => pushProbOf(r),
        isPushCapableMarketType,
      }
    );
    repriceCensus = repriced.census;
    // [Review fix] The row identity used to re-join the re-price to the board.
    // Exported as `repriceRowKey` and pinned by
    // `test/repriceRowKey.test.ts` — see its docstring for the exact defect.
    const rowKeyOf = repriceRowKey;
    const liveByRow = new Map(repriced.rows.map((r) => [rowKeyOf(r), r]));
    const kept = new Set(repriced.rows.map((r) => rowKeyOf(r)));
    repricedRows = boardRows
      .filter((c) => kept.has(rowKeyOf(c)))
      .map((c) => {
        const r = liveByRow.get(rowKeyOf(c));
        if (!r) return c;
        return {
          ...c,
          liveOdds: r.liveOdds,
          evLive: r.evLive,
          ...(r.repriceFailed ? { repriceFailed: true } : {}),
          ...(r.repriceSkipped ? { repriceSkipped: true } : {}),
        };
      });
    // Thread the recovered push share onto the slip rows below: the booking
    // step judges push-capable legs on a push-aware live EV (R7). The odds
    // are required — pushProbOf recovers π from the (p, ev, odds) triple,
    // and without them it always returns null (a silent no-op loop).
    for (const c of repricedRows) {
      const cr = c as Record<string, unknown>;
      if (cr.pushProb == null) {
        const pi = pushProbOf({
          marketType: (cr.marketType as string | undefined) ?? null,
          pShip: (cr.pShip as number | undefined) ?? null,
          modelProb: (cr.modelProb as number | undefined) ?? null,
          evShip: (cr.evShip as number | undefined) ?? null,
          ev: (cr.ev as number | undefined) ?? null,
          odds: (cr.bookOdds as number | undefined) ?? (cr.odds as number | undefined) ?? null,
        });
        if (pi != null) (c as Record<string, unknown>).pushProb = pi;
      }
    }
    process.stdout.write(
      `[pipeline] REPRICE (${repriceMode}): checked ${repriceCensus.checked}, ` +
        `kept ${repriceCensus.kept}, dropped ${repriceCensus.dropped.length}, ` +
        `fetch-failed ${repriceCensus.fetchFailed.length}` +
        // Unmappable / no_live_price rows are NOT network failures: say so.
        (() => {
          const notNet = repriceCensus.fetchFailed.filter(
            (f) => f.reason === "unmappable" || f.reason === "no_live_price"
          ).length;
          return notNet > 0 ? ` (of which ${notNet} unmappable/no-live-price, not network)` : "";
        })() +
        "\n"
    );
    // [2026-11-11] A re-price where the fetch failures are ALL transport errors is
    // an OUTAGE, not a data verdict — and the booking step downstream draws from
    // the same events. Say it in one loud line: on 2026-11-11 this line read
    // "checked 32, kept 32, dropped 0, fetch-failed 32" and looked routine, while
    // 13 slips then booked nothing from those same 32 events.
    if (repriceCensus.fetchFailed.length > 0) {
      const reasons = repriceCensus.fetchFailed.map((f) => f.reason);
      const wire = reasons.filter((r) => isTransportFetchReason(r)).length;
      if (wire === reasons.length) {
        process.stderr.write(
          `[pipeline] WARN REPRICE outage: every one of the ${reasons.length} fetch failures is a transport/DNS error (${reasons[0]}) — SportyBet was unreachable, no row was compared to the live book. Booking gets a fresh attempt (failures expire; the outage breaker caps the cost).\n`
        );
      }
    }
    // [Review fix] The join must be LOSSLESS except for measured drops. A row
    // that vanishes here without a census drop reason is a key mismatch, which
    // is how the `undefined`/`null` bug above deleted the whole board with an
    // empty `dropped` list — invisible in the artifact. Fail loudly instead:
    // a board cannot ship silently smaller than the re-price measured.
    // Every BOARD row must be accounted for: either it survived, or its key is one
    // the re-price actually dropped. Counted over ROWS, not keys — comparing
    // `boardRows.length - dropped.length` against the merged count mixed two
    // populations and would have aborted delivery on a key COLLISION (two
    // same-named fixtures), which is a data problem, not the join failure this
    // guard exists to catch.
    //
    // A drop record always carries an eventId (rows without one are kept and
    // flagged `repriceSkipped`, never dropped), so its key is reconstructible.
    const droppedKeys = new Set(
      repriceCensus.dropped.map((d) =>
        rowKeyOf({ eventId: d.eventId, market: d.market, marketType: d.marketType })
      )
    );
    const droppedBoardRows = boardRows.filter((c) => droppedKeys.has(rowKeyOf(c))).length;
    const expectedSurvivors = boardRows.length - droppedBoardRows;
    if (repricedRows.length !== expectedSurvivors) {
      throw new Error(
        `[pipeline] REPRICE join lost rows: ${boardRows.length} board rows, ` +
          `${droppedBoardRows} matched a measured drop ⇒ expected ` +
          `${expectedSurvivors} survivors, merged ${repricedRows.length}. ` +
          `The re-price join key does not round-trip; refusing to ship a ` +
          `silently truncated board.`
      );
    }
    // A key collision would hand two different fixtures ONE row's live price.
    // It cannot truncate the board (so it must not abort delivery), but it is
    // never correct, so it is loud rather than silent.
    if (kept.size !== repriced.rows.length) {
      throw new Error(
        `[pipeline] REPRICE join key COLLISION: ${repriced.rows.length} re-priced ` +
          `rows collapse to ${kept.size} distinct keys. Two fixtures share a ` +
          `market label and have no eventId to separate them, so one would ` +
          `inherit the other's live price. Give them eventIds (R13).`
      );
    }
    // The repriced set IS the board from here on: a row that cannot be booked
    // at its floor is not presented as a pick anywhere downstream (slips,
    // caption, HTML, learning). Splice in place so every later `boardRows`
    // reader sees the same set; when the mode is off the arrays are identical.
    boardRows.splice(0, boardRows.length, ...repricedRows);
  }
  const slipInputOf = (c: (typeof repricedRows)[number]) => {
    const cr = c as Record<string, unknown>;
    const num = (v: unknown): number | null =>
      typeof v === "number" && Number.isFinite(v) ? v : null;
    return {
      home: c.home,
      away: c.away,
      league: (c.league as string | undefined) ?? null,
      kickoffUtc: (cr.kickoffUtc as string | undefined) ?? null,
      eventId: (cr.eventId as string | undefined) ?? null,
      market: c.market,
      marketType: (cr.marketType as string | undefined) ?? null,
      odds: (cr.bookOdds as number | undefined) ?? (cr.odds as number | undefined) ?? null,
      bookOdds: (cr.bookOdds as number | undefined) ?? null,
      modelProb: (cr.modelProb as number | undefined) ?? null,
      // [2026-10-02 B1] the de-vigged fair, the shipped probability, the shipped
      // EV, the track and the pivot provenance — all four are inputs to the
      // codes and the caption, so they are mapped here rather than re-read from
      // the raw candidate at each call site.
      marketFair: num(cr.marketFair),
      pShip: num(cr.pShip),
      evShip: num(cr.evShip),
      // [2026-10-02 fix] `ev` is the fallback the ACCA Builder ranks on when the
      // row carries no S1 `evShip`. Omitting it made every row read as
      // "no EV at all", so the builder reported fewer than 3 qualifying legs and
      // omitted the slip even when the whole board qualified.
      ev: num(cr.ev),
      edge: num(cr.edge),
      track: (cr.track as string | undefined) ?? null,
      // [2026-10-04 §4.3a] `tier` + `x` (X') feed the 5th `supported` slip;
      // slipPolicy keeps Supported rows out of the four money codes.
      tier: (cr.tier as string | undefined) ?? null,
      x: num(cr.x),
      pivotedFrom: (cr.pivotedFrom as string | undefined) ?? null,
      lateSingleOnly: cr.lateSingleOnly === true,
      leagueFamily: (cr.leagueFamily as string | undefined) ?? null,
      corroborationCount: (cr.corroborationCount as number | undefined) ?? null,
      varianceBand: (cr.varianceBand as string | undefined) ?? null,
      stakePct: (cr.stakePct as number | undefined) ?? null,
      stillToPlay: (cr.stillToPlay as boolean | undefined) ?? null,
      tailGuarded: cr.tailGuard != null,
    };
  };
  const slipInputRows = repricedRows.map(slipInputOf);
  // [2026-10-02 B1/R2] The six codes (Full Board, Goals Only, DC Only, ACCA
  // Builder, + Supported per §4.3a, + Lean per Phase 6). Built whenever the slip policy is on; published in the artifact,
  // booked on the on-path below, and read by the caption builder (B3) so the
  // caption and the HTML can never disagree about what was booked.
  const slipPolicy =
    slipMode === "off" ? null : buildSlipPolicy(slipInputRows, slipMode, { nowUtc: pipelineNow });
  const bookingCodes = slipPolicy?.codes ?? [];
  if (slipPolicy) {
    process.stdout.write(
      `[pipeline] SLIP (${slipPolicy.mode}): ` +
        bookingCodes.map((c) => `${c.kind}:${c.legs.length}`).join(" ") +
        ` | hit ` +
        bookingCodes.map((c) => `${c.kind} ${(c.hitProbModel * 100).toFixed(1)}%`).join(" ") +
        (slipPolicy.omissions?.length ? ` | omitted: ${slipPolicy.omissions.join("; ")}` : "") +
        "\n"
    );
  }
  // [P4 RSS-P5] Source provenance + feed health — the report shows which tier
  // (lake → feed → scraper sidecar) served the card and the feed's shape.
  const { getFeedHealth } = await import("./selectFixtures.js");
  const feedHealth = await getFeedHealth(date);
  const payload = {
    date,
    generatedAt: new Date().toISOString(),
    analysisVersion: slate.analysisVersion,
    // [2026-09-14 E8 — v3 W] WEB-GATE status + deviation-risk rows (audit
    // header + JSON artifact; the renderer lists them when BLOCKED).
    webGate,
    deviationRisk: webGate.status === "BLOCKED" ? deviationRiskRows(boardRows) : [],
    // [2026-09-17 E10 — v3 G-10] Harness verdict rides the artifact (audit
    // provenance); in shadow mode a FAIL is visible without blocking.
    ...(harness ? { validationHarness: harness } : {}),
    // [2026-09-17 E10b — quarantine rollout] Top-level alias of
    // validationHarness.quarantine: the withheld rows with every reason code,
    // so the renderer's QUARANTINE section reads one obvious key. In shadow
    // mode the identical list ships as ADVISORY (nothing was withheld).
    ...(harness ? { quarantine: harness.quarantine } : {}),
    // [2026-09-24 D-4 owner ruling] 50 is a CEILING, not a floor: the card
    // carries min(50, qualifiers) best-first by tally then green-flags. The
    // legacy 44/42/39 question was a stale OUTPUT_A_MAX=39 constant, now unified.
    boardCounts: {
      // [2026-10-02 R1/S4] 39 is a CEILING, never a quota. Fewer is allowed;
      // 0 is allowed (the B4 NO-BET day). Nothing pads to reach it.
      ceiling: BOARD_MAX_PICKS,
      selectedRows: boardRows.length,
      quarantinedRows: quarantinedRows.length,
      fixtureReports: (slate.fixtureReports ?? []).length,
      statusMix: Object.entries(
        (slate.fixtureReports ?? []).reduce<Record<string, number>>((acc, fr) => {
          const s = (fr as { status?: string }).status ?? "UNKNOWN";
          acc[s] = (acc[s] ?? 0) + 1;
          return acc;
        }, {})
      ),
    },
    fixturesAnalyzed: slate.fixturesAnalyzed,
    viableCount: slate.viableCount,
    fixtureCount: slate.fixtureCount ?? selectedSet.size,
    // [Phase 6 R8] The live re-price census: every measured drop with its
    // reason, every fetch failure (row kept, price stale). Absent when the
    // re-price is off — never an empty object pretending to have measured.
    ...(repriceCensus ? { repriceCensus } : {}),
    // [2026-10-04 P8] Dual-key receipt (shadow ok / python decided only); absent
    // ⇒ single-engine day. Replaces the retired agreement-merge receipt.
    ...(pythonReceipt ? { pythonBoard: pythonReceipt } : {}),
    // [2026-10-04 P8] Engine provenance, carried through from the facade. All
    // four are schema keys; absent on a plain TS slate (mode ts) ⇒ the ts board
    // is byte-identical to before.
    ...(slate.engine ? { engine: slate.engine } : {}),
    // [2026-11-23 Issue 4] The worker's pre-engine input checklist rides along.
    ...(slate.engineMeta
      ? { engineMeta: withInputHealth(slate.engineMeta, readInputHealth(TMP, date)) }
      : {}),
    ...(slate.engineFallback ? { engineFallback: slate.engineFallback } : {}),
    ...(slate.engineFallbackCause ? { engineFallbackCause: slate.engineFallbackCause } : {}),
    // [EP2-7] Kickoff-gate proof: the split the card states, stamped from the
    // pipeline clock. Absent only on pre-EP2-7 payloads (renderer states that).
    kickoffGate: kickoffGateCensus(
      boardRows.map((c) => ({
        stillToPlay: (c as Record<string, unknown>).stillToPlay as boolean | null,
      })),
      (slate.fixtureReports ?? []).map((fr) => (fr as { status?: string }).status),
      pipelineNow
    ),
    // [EP2-8] The Step-7 slip + three booking codes, published in the
    // artifact; booked only on the on-path below (slipMode == "on").
    ...(slipPolicy ? { slipPolicy: { ...slipPolicy } } : {}),
    // [EP2-11] Governance census — Step 10.4/10.5 as computed data. Always
    // computed (report-only text, no behaviour): coverage, quarantine, the
    // outlier screen's rank-effect overlap, PI/harness/funnel quotes and the
    // unavailability lines. The renderer states absences per key.
    governance: buildGovernance({
      // [2026-10-21] The coverage census reconciles against the fixtures the
      // engine was handed, so `skipped` cannot report 28 fixtures that are
      // merely off today's card as un-analysed.
      sidecarEvents: sidecarFixtureCensus,
      fixturesAnalyzed: slate.fixturesAnalyzed,
      fixtureReports: (slate.fixtureReports ?? []).map((fr) => ({
        status: (fr as { status?: string }).status ?? null,
      })),
      ...(slate.mdScreenCensus
        ? {
            mdScreenCensus: {
              fixturesScreened: slate.mdScreenCensus.fixturesScreened,
              excluded: slate.mdScreenCensus.excluded,
              flaggedOnly: slate.mdScreenCensus.flaggedOnly,
              htInferred: slate.mdScreenCensus.htInferred,
              allLost: slate.mdScreenCensus.allLost,
              fixtures: (slate.mdScreenCensus.fixtures ?? []).map((f) => ({
                key: f.key,
                fixture: f.fixture,
                excluded: f.excluded,
                htInferred: f.htInferred,
                allLost: f.allLost,
              })),
            },
          }
        : {}),
      boardRows: boardRows.map((c) => {
        const cr = c as Record<string, unknown>;
        return {
          home: c.home,
          away: c.away,
          market: c.market,
          occamPenalty: (cr.occamPenalty as number | undefined) ?? null,
        };
      }),
      ...(harness ? { harness } : {}),
      ...(slate.priceIntegrityCensus
        ? {
            priceIntegrityCensus: {
              mode: slate.priceIntegrityCensus.mode,
              candidateLegsChecked: slate.priceIntegrityCensus.candidateLegsChecked,
              matched: slate.priceIntegrityCensus.matched,
              mismatched: slate.priceIntegrityCensus.mismatched,
            },
          }
        : {}),
      ...(slate.candidateCensus ? { candidateCensus: slate.candidateCensus } : {}),
      webGateStatus: webGate.status,
      deviationRiskCount: webGate.status === "BLOCKED" ? deviationRiskRows(boardRows).length : 0,
      ...(slate.nullMapCensus
        ? {
            nullMapCensus: {
              noGoalsSourceCount: slate.nullMapCensus.noGoalsSourceCount,
              missingByField: slate.nullMapCensus.missingByField,
            },
          }
        : {}),
      playerPropsAbsent: !existsSync(join(root, "tools", "testdata", "player_stats")),
      tailGuardedRows: slate.tailGuardedRows ?? 0,
    }),
    // [2026-10-02 P3] The Selection-v3 census, at PAYLOAD level (not inside
    // `governance`, which is buildGovernance's own argument object and ignores
    // unknown keys — a placement that silently dropped it). Track counts, the
    // Under→AH pivot count, and the near-misses with the single bar each failed:
    // the report's near-miss panel and the caption's "why only N picks" story
    // both read this, so the board can never shrink without a stated reason.
    ...(slate.selectionV3Census ? { selectionV3Census: slate.selectionV3Census } : {}),
    indexSource: index.source ?? "sidecar",
    feedHealth,
    top39: boardRows,
    selectedTop39: boardRows,
    // [2026-09-14 E7+E9 — v3 X] Per-row Confidence grades (renderer Conf
    // column) + the best-first Strength Index (B-6: ranking made explicit).
    strengthIndex: strengthIndexList,
    reserves,
    verdictTable: slate.verdictTable,
    verdictSummary: slate.verdictSummary,
    sanityGates: slate.sanityGates,
    // [2026-10-03 X5] The SHIPPED board's no-bet truth, not the engine's. When
    // a gate withholds every selected row, `slate.noBet` is still false (the
    // engine did select) while `top39` is empty — an empty board claiming it
    // was not a no-bet day, with no stated cause. `noBetCause` names the reason
    // so the empty card is explained rather than silent.
    noBet,
    noBetCause: noBetCause ?? undefined,
    validationChecks: slate.validationChecks,
    // [2026-08-31 RC5 fix] Veto Census + per-fixture topVetoes — the WHY behind
    // every missing market ships inside the delivered artifact.
    // [2026-08-31 RC5 fix] Veto Census + per-fixture topVetoes — the WHY behind
    // every missing market ships inside the delivered artifact.
    vetoCensus: slate.vetoCensus,
    // [E1 2026-09-27 — MD plausibility gate] The Feed-Corruption Census: which
    // fixtures the screen touched, under which rules, and how many HT splits are
    // inferred. The renderer's data-quality panel quotes this verbatim.
    ...(slate.mdScreenCensus ? { mdScreenCensus: slate.mdScreenCensus } : {}),
    // ── [Episode-1 G1/G2/G3 2026-09-27] Report-only panels, passed through
    // VERBATIM (no reshaping) so the delivered JSON is the single source the
    // renderer, the audit and the owner all read. Each key is absent when its
    // flag is "off" — the honest "not computed" state, never an empty object.
    ...(slate.priceIntegrityCensus ? { priceIntegrityCensus: slate.priceIntegrityCensus } : {}),
    ...(slate.divergenceReport ? { divergenceReport: slate.divergenceReport } : {}),
    ...(slate.nullMapCensus ? { nullMapCensus: slate.nullMapCensus } : {}),
    ...(slate.candidateCensus ? { candidateCensus: slate.candidateCensus } : {}),
    ...(slate.boardPolicyCensus ? { boardPolicyCensus: slate.boardPolicyCensus } : {}),
    // [review fix] The fitted calibration table this run applied, so the Phase 7
    // reproducibility footer can name the fit WITHOUT reading
    // `tools/oracle_engine/fixtures/calibration_k.json` off the render box —
    // that file is absent in some checkouts and may hold a different fit than
    // the one this board was built with, either of which breaks the
    // byte-identical-render property the footer asserts.
    //
    // THIS PASS-THROUGH IS LOAD-BEARING AND WAS MISSING. The renderer reads
    // `.tmp/top39_final_{date}.json` — the TS payload built HERE — not the engine
    // slate. Every engine-owned key reaches the renderer only by being named
    // here, so stamping `slate["calibrationFit"]` in run.py was not enough: the
    // footer would have read `not stamped` on every run, in every mode, and the
    // unit test passed only because it called `repro_html()` with a hand-built
    // dict. Absent when ORACLE_CALIBRATION is off — the honest "no fit applied".
    ...(slate.calibrationFit ? { calibrationFit: slate.calibrationFit } : {}),
    tailGuardedRows: slate.tailGuardedRows ?? 0,
    fixtureReports: slate.fixtureReports ?? [],
    gapManifest: slate.gapManifest ?? [],
    // [2026-09-03 owner directive] ALL fixtures scraped daily from SportyBet ship
    // in the report, alongside the full scraped stats/odds data and news intel/gap-fill.
    // Persist the raw sidecar events verbatim (home/away/league/kickoff/marketCount
    // + the full enriched detail: odds, stats (+xg/availability/weather/referee/
    // liveInjuries merged), statscoverage). The renderer shows every single one under
    // a per-fixture dropdown — engine status is irrelevant here, nothing is dropped.
    rawFixtures: index.events.map((e) => ({
      key: e.eventId ?? `${e.home}-${e.away}`,
      eventId: e.eventId ?? null,
      home: e.home,
      away: e.away,
      league: e.league ?? null,
      leagueId: e.leagueId ?? null,
      kickoff_utc: e.kickoff_utc ?? null,
      marketCount: e.marketCount ?? 0,
      detail: e.detail ?? null,
    })),
  };

  // [2026-10-04] The pipeline is now the ONLY writer of this file (the worker
  // batch's competing write is retired), so the 2026-08-21 empty-slate clobber
  // guard moves here — it used to sit on the batch's write, which this same run
  // overwrote moments later, leaving this write unprotected. A re-run that finds
  // every fixture kicked off (or a stale sidecar) produces 0 rows; that must not
  // overwrite a good board from earlier the same day.
  const slateWrite = writeSlateGuarded(
    jsonPath,
    () => JSON.stringify(payload, null, 2),
    boardRows.length
  );
  // [2026-10-04] A preserved board means caption/booking/return must describe the
  // KEPT board, not this run's empty in-memory payload (see `caption` below).
  const boardPreserved = slateWrite.preserved;
  if (slateWrite.preserved) {
    process.stdout.write(
      `[pipeline] SLATE PRESERVED — this run produced 0 rows and an earlier good slate ` +
        `for ${date} was kept (empty-slate clobber guard, 2026-08-21)\n`
    );
  }
  // [2026-10-07] Metadata refresh on preserve. The KEPT rows stay byte-for-byte,
  // but the six-code slipPolicy and the caption are rebuilt from them by CURRENT
  // code: the guard's restore pins the earlier run's `delivery` block forever,
  // so Phase-6 `lean` (owner decision 2026-10-05) never reached the preserved
  // golden boards and tools/test_golden_acceptance.py saw five kinds, not six.
  const preservedMetaRows: Array<Record<string, unknown>> | null = boardPreserved
    ? readPreservedBoardRows(jsonPath)
    : null;
  const slipPolicyMeta =
    preservedMetaRows && slipMode !== "off"
      ? buildSlipPolicy(
          preservedMetaRows.map((r) => slipInputOf(r as (typeof repricedRows)[number])),
          slipMode,
          { nowUtc: pipelineNow }
        )
      : null;
  if (slipPolicyMeta) {
    process.stdout.write(
      `[pipeline] SLIP (meta-refresh): rebuilt on ${preservedMetaRows?.length ?? 0} kept rows — ` +
        (slipPolicyMeta.omissions?.length
          ? `omitted: ${slipPolicyMeta.omissions.join("; ")}`
          : "all six built") +
        "\n"
    );
  }
  const captionMetaRows: ReadonlyArray<Record<string, unknown>> = preservedMetaRows ?? boardRows;

  // Immutable archive — the settlement seeder joins against THIS, never the
  // overwriteable primary (the Aug-28 pre-settlement artifact was lost).
  //
  // [2026-10-02 retention] The writer used to append one full board per RUN
  // with no bound, so retries dominated the directory: 175 files / 4.4 GB for
  // 36 board dates, with 2026-09-30 alone at 83 runs / 947 MB. Two rules now
  // apply after each write, and both are deliberate:
  //   1. keep ONE archive per board date (the newest run). The board is a pure
  //      function of its inputs, so a re-run of the same date supersedes the
  //      earlier copy rather than adding a second copy of the same fact.
  //   2. drop board dates older than ARCHIVE_RETENTION_DAYS.
  // The settlement seeder still has exactly one target per board date, which is
  // all it ever joined against.
  const archiveDir = join(TMP, "reports", "archive");
  mkdirSync(archiveDir, { recursive: true });
  const stamp = new Date().toISOString().replace(/[:.]/g, "-");
  const archivePath = join(archiveDir, `top39_final_${date}_${stamp}.json`);
  writeFileSync(archivePath, readFileSync(jsonPath));
  pruneBoardArchives(archiveDir);

  // [2026-12-05 owner ruling] The board JSON at the `.tmp` root, `reports/` and
  // `oracle_engine/` used to grow forever (5.5 + 2.3 + 3.9 GB by 2026-12-05). Same
  // fail-open housekeeping as the archive rule above: only files older than the
  // keep window (default 3 days) are removed, so today's card stays re-sendable.
  const pruned = pruneDailyArtifacts(root);
  if (pruned.boards + pruned.reports + pruned.engine > 0) {
    process.stdout.write(
      `[pipeline] retention: dropped ${pruned.boards} old board JSON(s), ${pruned.reports} report file(s), ` +
        `${pruned.engine} engine file(s) (${Math.round(pruned.bytes / (1024 * 1024))} MB)\n`
    );
  }

  // Render the HTML report (Python renderer) unless skipped.
  let htmlPath: string | null = null;
  // [2026-09-10 Phase E] The render block moved AFTER booking (see the
  // booking section below, now directly before the return): the renderer
  // reads .tmp/booking_{date}.json for the HTML BOOKING SLIP section —
  // selections ship inside the HTML document (never the truncated Telegram
  // text), so booking must land before render.

  // [2026-09-06 — runner-path auto-booking (owner contract: analyze → book →
  // send code + HTML TOGETHER)] The worker cron path already books; the CLI
  // runner did NOT, so manual evening re-runs shipped a card whose caption
  // said "Booking: pending". This fires the SAME bookAccumulator the worker
  // uses (Tier① rows only, banned-gate pre-filter, ENABLE_SPORTYBET_BOOKING
  // kill-switch) and persists .tmp/booking_{date}.json so send_top39_telegram
  // carries the fresh code in the same message. The unified rows carry the
  // outcome inside `market` with no side — mapMarket now splits combined
  // labels (the rawOutcome fix), so side stays null here.
  const bookingEnabled = process.env.ENABLE_SPORTYBET_BOOKING !== "false";
  // [W5a — §10.7] Per-slip drop record, filled by the slip on-path below.
  let bookingSafety: Top39PipelineResult["bookingSafety"];
  // [W5c — METHOD §10] Directive mode: the five slips' booked codes, for the caption.
  let directiveBooked: DirectiveBookedCode[] | undefined;
  // [v6 phase 2] the method file and booking omissions, for the ladder-v1 caption.
  let directiveMethodFile: MethodFileLike | undefined;
  let directiveOmissions: readonly string[] = [];
  const directiveMode = isDirectiveEngineMeta(slate.engineMeta);
  if (bookingEnabled && boardRows.length > 0) {
    // [2026-09-07 owner fix] The engine candidates carry NO eventId (they are
    // ranked rows, not SportyBet events) — resolve it from the loaded index by
    // team-name match so bookAccumulator can open the event page. Without this
    // every leg was skipped "no eventId" and the card shipped no booking code.
    const eventIdByKey = new Map<string, string>();
    const norm = (s: string): string =>
      s
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, " ")
        .trim();
    for (const ev of index.events ?? []) {
      // [2026-09-07 v2] The SportyBet event's eventId lives on detail.eventId,
      // NOT the event row (probe: 130/130 have detail.eventId, 0 on the event).
      const id = ev.eventId ?? ev.detail?.eventId;
      if (!id || !ev.home || !ev.away) continue;
      eventIdByKey.set(`${norm(ev.home)}|${norm(ev.away)}`, id);
      eventIdByKey.set(`${norm(ev.away)}|${norm(ev.home)}`, id);
    }
    try {
      const { isBannedEventId } = await import("@oracle/runtime");
      const { bookAccumulator, fetchEventData, mapMarket, resolveSelection } = await import(
        "@oracle/booking"
      );
      // [2026-10-02 B1/B2/R2] ORACLE_SLIP_POLICY=on books the codes (four money
      // codes + the §4.3a Supported slip + the Phase 6 Lean slip) as separate
      // tickets — Full Board, Goals Only, DC Only, ACCA Builder, Supported,
      // Lean — instead
      // of the legacy all-rows accumulator. A code with no legs is omitted with
      // its reason recorded on the artifact; nothing is padded. The legacy
      // all-rows accumulator below only runs when the slip policy is OFF.
      // [W5c — METHOD §10 / §10.7] Directive mode books the method's five slips
      // from `method_<date>.json` (membership + `book_as` as written by the
      // engine), writes `booking_<date>.json` here - BEFORE the renderer runs -
      // and never reaches the legacy slip / all-rows paths below.
      if (directiveMode) {
        const inputs = loadDirectiveInputs(TMP, date);
        let directiveOutcome: DirectiveBookingOutcome | null = null;
        let directiveFailure: string | undefined;
        if (!inputs) {
          directiveFailure = "directive method file unavailable - no slips booked";
          process.stderr.write(`[pipeline] SLIP-BOOK skipped: ${directiveFailure}
`);
        } else {
          liveCache ??= createLiveFetchCache(fetchEventData);
          directiveOutcome = await bookDirectiveSlips({
            method: inputs.method,
            verify: inputs.verify,
            params: loadBookingSafetyParams(),
            deps: {
              bookAccumulator,
              fetchEventData,
              mapMarket,
              resolveSelection,
              isBannedEventId,
              liveCache,
            },
            // [2026-10-28 D5] hfpts may ship Under legs; the slip builder's drop is off for it.
            ...(slate.engineMeta?.engineId === "hfpts" ? { allowUnder: true } : {}),
          });
          bookingSafety = directiveOutcome.bookingSafety;
          directiveMethodFile = inputs.method;
          directiveOmissions = directiveOutcome.omissions;
          directiveBooked = directiveOutcome.tickets.map((t) => ({
            kind: t.kind,
            label: t.label,
            code: t.code,
            loadUrl: t.loadUrl,
            totalOdds: t.totalOdds,
            legCount: t.legCount,
            ...(t.error ? { error: t.error } : {}),
            ...(t.optionalLongShot
              ? {
                  optionalLongShot: true,
                  marketFair: t.marketFair ?? null,
                  plannedLegs: t.plannedLegs ?? 0,
                }
              : {}),
          }));
          for (const t of directiveOutcome.tickets) {
            process.stdout.write(
              `[pipeline] SLIP-BOOKED ${t.kind} ${t.label}: code=${t.code ?? "none"} ` +
                `booked=${t.booked} unmatched=${t.unmatched} verifierDropped=${t.verifierDropped.length} ` +
                `safetyDrops=${t.safetyDrops?.length ?? 0}
`
            );
          }
        }
        mkdirSync(TMP, { recursive: true });
        writeFileSync(
          join(TMP, `booking_${date}.json`),
          JSON.stringify(
            directiveBookingArtifact(
              date,
              directiveOutcome,
              (inputs?.method.METHOD_VERSION as string | undefined) ?? null,
              directiveFailure,
              inputs && usesMetaSlipMaths(inputs.method)
                ? {
                    slipLayout: String(
                      inputs.method.slip_layout ?? inputs.method.method?.slip_layout ?? ""
                    ),
                    slipOrder: inputs.method.slip_order ?? [],
                  }
                : null
            ),
            null,
            2
          )
        );
      } else if (slipMode === "on" && slipPolicy) {
        const tickets = bookingCodes.map((t) => ({
          kind: t.kind,
          label: t.label,
          legs: t.legs,
        }));
        const ticketResults: Array<{
          kind: string;
          label: string;
          code: string | null;
          loadUrl: string | null;
          totalOdds: number;
          booked: number;
          unmatched: number;
          hitProbModel?: number;
          hitProbFair?: number | null;
          evModel?: number;
          legs: Array<Record<string, unknown>>;
          safetyDrops?: SafetyDrop[];
          safetyRounds?: number;
          error?: string;
        }> = [];
        // [W5a — METHOD §10.7] Every slip is live re-priced, booked, bound-market
        // verified, and refilled/re-booked from its ranked pool (dropped fixtures
        // blacklisted per slip) up to booking.max_rounds. With no drop this books
        // the initial legs exactly once — the pre-W5a behaviour.
        const safetyParams = loadBookingSafetyParams();
        const safetySlips: NonNullable<Top39PipelineResult["bookingSafety"]>["slips"] = [];
        for (const t of tickets) {
          const src = bookingCodes.find((c) => c.kind === t.kind);
          // The last book() call's refusal counts, for the stated error / unmatched total.
          let nonContract = 0;
          let bannedOut = 0;
          const bookLegs = async (legs: readonly SlipLeg[]) => {
            const contractLegs = legs.filter((l) => !isNonContractAhType(l.marketType));
            nonContract = legs.length - contractLegs.length;
            if (nonContract > 0) {
              process.stderr.write(
                `[pipeline] SLIP-BOOK ${t.kind}: refused ${nonContract} non-contract AH leg(s) ` +
                  `(${legs
                    .filter((l) => isNonContractAhType(l.marketType))
                    .map((l) => l.marketType)
                    .join(", ")}) — never booked\n`
              );
            }
            const { picks, unmatchedLegs } = buildSlipTicketPicks(
              contractLegs,
              eventIdByKey,
              isBannedEventId
            );
            bannedOut = unmatchedLegs;
            if (picks.length === 0) {
              return {
                code: null,
                bookedLegs: [],
                unmatched: [],
                raw: null as Awaited<ReturnType<typeof bookAccumulator>> | null,
              };
            }
            const b = await bookAccumulator(picks);
            return {
              code: b.code,
              error: b.error ?? null,
              bookedLegs: b.bookedLegs,
              unmatched: b.unmatched,
              raw: b as Awaited<ReturnType<typeof bookAccumulator>> | null,
            };
          };
          // The slip's ranked pool = the board rows in board order, minus the
          // fixtures this slip has dropped; the per-type cap is applied over the
          // pool so the next-ranked rows fill in, then the slip's own builder
          // re-applies its bucket, 39-leg limit and concentration cap.
          const rebuild = (blacklist: ReadonlySet<string>): SlipLeg[] => {
            const pool = slipInputRows.filter(
              (r) =>
                !(r.eventId && blacklist.has(r.eventId)) && !blacklist.has(`${r.home} v ${r.away}`)
            );
            const capped = applyMarketTypeCap(
              pool,
              (r) => r.marketType ?? r.market,
              safetyParams.maxSameMarketPerSlip,
              Number.POSITIVE_INFINITY,
              (r) => (r.track === "supported" || r.tier === "supported" ? "S" : "M")
            );
            const rebuilt = buildBookingCodes(capped, BOOKING_CODE_MAX_LEGS, {
              nowUtc: pipelineNow,
            });
            return rebuilt.find((c) => c.kind === t.kind)?.legs ?? [];
          };
          const safety = await bookSlipWithSafety(
            t.legs,
            {
              fetchEventData,
              resolveLive: (liveData, target) => {
                const res = resolveSelection(
                  liveData as Parameters<typeof resolveSelection>[0],
                  target as unknown as Parameters<typeof resolveSelection>[1]
                );
                if (res.matched) {
                  return { matched: true, liveOdds: res.selection.odds, suspended: false };
                }
                return {
                  matched: false,
                  liveOdds: null,
                  suspended: res.unmatched?.reason === "suspended",
                };
              },
              mapMarket: (market, selection) => mapMarket(market, selection),
              book: bookLegs,
              rebuild,
            },
            safetyParams
          );
          if (safety.drops.length > 0 || safety.exhausted || safety.unverified.length > 0) {
            safetySlips.push({
              kind: t.kind,
              rounds: safety.rounds,
              exhausted: safety.exhausted,
              drops: safety.drops,
              ...(safety.unverified.length > 0 ? { unverified: safety.unverified } : {}),
            });
          }
          const booking = safety.outcome?.raw ?? null;
          const safetyNote =
            safety.drops.length > 0
              ? { safetyDrops: safety.drops, safetyRounds: safety.rounds }
              : {};
          if (!booking) {
            ticketResults.push({
              kind: t.kind,
              label: t.label,
              code: null,
              loadUrl: null,
              totalOdds: 0,
              booked: 0,
              unmatched: t.legs.length,
              ...(src
                ? {
                    hitProbModel: src.hitProbModel,
                    hitProbFair: src.hitProbFair,
                    evModel: src.evModel,
                  }
                : {}),
              legs: [],
              ...safetyNote,
              error: safety.exhausted
                ? `booking safety: ${safety.drops.length} leg(s) dropped, max_rounds (${safetyParams.maxRounds}) exhausted — no code shipped`
                : safety.legs.length === 0 && safety.drops.length > 0
                  ? `no bookable legs left (${safety.drops.length} dropped by booking safety)`
                  : bannedOut > 0
                    ? `${bannedOut} leg(s) on banned events — never booked`
                    : nonContract > 0
                      ? `no bookable legs (${nonContract} non-contract AH code(s) refused)`
                      : "no bookable legs (all unmatched)",
            });
            continue;
          }
          ticketResults.push({
            kind: t.kind,
            label: t.label,
            code: booking.code,
            loadUrl: booking.loadUrl,
            totalOdds: booking.totalOdds,
            booked: booking.bookedLegs.length,
            unmatched: booking.unmatched.length + bannedOut + nonContract,
            ...(src
              ? {
                  hitProbModel: src.hitProbModel,
                  hitProbFair: src.hitProbFair,
                  evModel: src.evModel,
                }
              : {}),
            legs: booking.bookedLegs.map((bl) => ({
              ticket: t.label,
              selection: bl.selectionLabel,
              fixture: `${bl.pick.home} v ${bl.pick.away}`,
              market: bl.sportyMarket,
              odds: bl.odds,
              ...(bl.line != null ? { line: bl.line } : {}),
              league: bl.pick.league ?? "",
              kickoff: bl.pick.kickoff ?? "",
            })),
            ...safetyNote,
            ...(booking.code ? {} : { error: booking.error ?? "no code returned" }),
          });
          process.stdout.write(
            `[pipeline] SLIP-BOOKED ${t.kind} ${t.label}: code=${booking.code ?? "none"} ` +
              `booked=${booking.bookedLegs.length} unmatched=${booking.unmatched.length} ` +
              `safetyDrops=${safety.drops.length} rounds=${safety.rounds} ` +
              `modelHit=${src ? `${(src.hitProbModel * 100).toFixed(1)}%` : "n/a"}\n`
          );
        }
        if (safetySlips.length > 0) bookingSafety = { params: safetyParams, slips: safetySlips };
        const allLegs = ticketResults.flatMap((t) => t.legs);
        const firstCode = ticketResults.find((t) => t.code)?.code ?? null;
        writeFileSync(
          join(TMP, `booking_${date}.json`),
          JSON.stringify(
            {
              date,
              // [2026-10-02 B2] The persisted shape the caption (B3) reads: one
              // ticket per R2 code, each with its kind, its model/fair hit
              // probability and its multiplicative EV, plus the legs.
              mode: "codes",
              tickets: ticketResults.map((t) => ({
                kind: t.kind,
                label: t.label,
                code: t.code,
                loadUrl: t.loadUrl,
                totalOdds: t.totalOdds,
                booked: t.booked,
                unmatched: t.unmatched,
                hitProbModel: t.hitProbModel,
                hitProbFair: t.hitProbFair ?? null,
                evModel: t.evModel,
                ...(t.safetyDrops
                  ? { safetyDrops: t.safetyDrops, safetyRounds: t.safetyRounds }
                  : {}),
                ...(t.error ? { error: t.error } : {}),
              })),
              // [W5a — §10.7] Every leg the booking safety dropped, per slip.
              ...(bookingSafety ? { bookingSafety } : {}),
              // Codes that did NOT qualify, with their reason — so the caption
              // can print "— not booked (reason)" instead of silently dropping.
              omissions: slipPolicy.omissions ?? [],
              legs: allLegs,
              code: firstCode,
              error: firstCode ? undefined : "no ticket returned a code",
              bookedAt: new Date().toISOString(),
            },
            null,
            2
          )
        );
      } else {
        // [2026-09-17 E10b] Only the SHIPPED rows are booked — a quarantined row
        // must never reach the booking slip (its price/legality is unverified).
        const picks = boardRows
          .filter((c) => !isNonContractAhType((c as { marketType?: string | null }).marketType))
          .map((c) => ({
            home: c.home,
            away: c.away,
            league: c.league ?? "",
            kickoff: c.kickoffUtc ?? "",
            market: c.market,
            side: null,
            odds: c.bookOdds ?? c.odds ?? 0,
            stakePct: c.stakePct ?? 0,
            confidence: c.modelProb ?? 0,
            tier: "qualified" as const,
            ...(c.eventId
              ? { eventId: c.eventId }
              : { eventId: eventIdByKey.get(`${norm(c.home)}|${norm(c.away)}`) }),
          }))
          .filter((p) => !(p.eventId && isBannedEventId(p.eventId)));
        if (picks.length > 0) {
          const booking = await bookAccumulator(picks);
          try {
            const bookingDir = TMP;
            mkdirSync(bookingDir, { recursive: true });
            writeFileSync(
              join(bookingDir, `booking_${date}.json`),
              JSON.stringify(
                {
                  date,
                  code: booking.code,
                  loadUrl: booking.loadUrl,
                  totalOdds: booking.totalOdds,
                  bookedLegs: booking.bookedLegs.length,
                  unmatched: booking.unmatched.length,
                  // [2026-09-10 Phase E — booking-slip legs] Same per-leg shape
                  // the worker path persists: SportyBet naming (selection /
                  // fixture / market / odds) for the HTML BOOKING SLIP section.
                  legs: booking.bookedLegs.map((l) => ({
                    selection: l.selectionLabel,
                    fixture: `${l.pick.home} v ${l.pick.away}`,
                    market: l.sportyMarket,
                    odds: l.odds,
                    ...(l.line != null ? { line: l.line } : {}),
                    league: l.pick.league ?? "",
                    kickoff: l.pick.kickoff ?? "",
                  })),
                  error: booking.code ? undefined : (booking.error ?? "no code returned"),
                  bookedAt: booking.bookedAt,
                },
                null,
                2
              )
            );
            if (booking.code) {
              process.stdout.write(
                `[pipeline] booked ${booking.bookedLegs.length} legs (${booking.unmatched.length} unmatched) → code ${booking.code}\n`
              );
            } else if (booking.error) {
              process.stderr.write(`[pipeline] booking unavailable: ${booking.error}\n`);
            }
          } catch (writeErr) {
            // Booking itself succeeded but the artifact write failed — never
            // block report delivery for a sidecar file.
            process.stderr.write(`[pipeline] booking artifact write failed: ${String(writeErr)}\n`);
          }
        }
      } // end legacy all-rows accumulator (slip on-path above)
    } catch (bookingErr) {
      // Booking must never break the pipeline — the card still ships.
      process.stderr.write(`[pipeline] booking skip (${String(bookingErr)})\n`);
    }
  }

  // [EP2-12] Learning-loop log — shipped + shadow-dropped rows with the EP2
  // slice fields. Fail-open file write (try/catch): the compounding asset
  // must never break today's delivery. Closing odds stay null until the CLV
  // sweep fills them; recalibration/E4/E6 consume the log only past ≥200 rows.
  try {
    const learningRows = buildLearningRows(
      date,
      boardRows.map((c) => {
        const cr = c as Record<string, unknown>;
        const num = (v: unknown): number | null =>
          typeof v === "number" && Number.isFinite(v) ? v : null;
        return {
          home: c.home,
          away: c.away,
          league: c.league ?? "",
          market: c.market,
          marketType: (cr.marketType as string | undefined) ?? null,
          bookOdds: num(cr.bookOdds) ?? num(cr.odds),
          modelProb: num(cr.modelProb),
          // [2026-10-24] The value basis the board prices with — without this
          // the ledger could only record the model-basis EV and every shipped
          // STRONG row looked negative-EV (see learningLoop.ts docblock).
          valueProb: num(cr.pVote),
          marketFair: num(cr.marketFair),
          ev: num(cr.ev),
          edge: num(cr.edge),
          tier: (cr.tier as string | undefined) ?? null,
          corroborationCount: num(cr.corroborationCount),
          corroborationReasons: Array.isArray(cr.corroborationReasons)
            ? (cr.corroborationReasons as string[])
            : undefined,
          varianceBand: (cr.varianceBand as string | undefined) ?? null,
          wouldDropReason: typeof cr.wouldDropReason === "string" ? cr.wouldDropReason : null,
        };
      }),
      (slate.boardPolicyCensus?.dropped ?? []).map((d) => ({
        fixture: d.fixture,
        league: d.league,
        market: d.market,
        policyTier: d.policyTier,
        wouldDropReason: d.wouldDropReason,
      }))
    );
    writeFileSync(
      join(TMP, `learning_${date}.json`),
      JSON.stringify({ date, rows: learningRows }, null, 2)
    );
    process.stdout.write(
      `[pipeline] LEARNING: ${learningRows.filter((r) => r.rowKind === "shipped").length} shipped + ` +
        `${learningRows.filter((r) => r.rowKind === "dropped").length} dropped → .tmp/learning_${date}.json\n`
    );
  } catch (learningErr) {
    process.stderr.write(`[pipeline] learning-log skip (${String(learningErr)})\n`);
  }

  // [E7a] Sidecar-completeness accrual — one timestamped sample per run
  // (slot → tier → event count). Moving the cron earlier needs this series:
  // a single morning's count proves nothing, but N days of (sampledAt,
  // events) shows when the sidecar fills. Fail-open append, never blocking.
  try {
    const fh = feedHealth as unknown as
      | { exists?: boolean; itemCount?: number; todayCount?: number; source?: string }
      | undefined;
    const sample = {
      date,
      sampledAt: pipelineNow.toISOString(),
      tier: index.source ?? "sidecar",
      sidecarEvents: (index.events ?? []).length,
      feedExists: fh?.exists ?? false,
      feedItems: fh?.itemCount ?? 0,
      feedToday: fh?.todayCount ?? 0,
      boarded: boardRows.length,
    };
    writeFileSync(join(TMP, "sidecar_completeness.jsonl"), `${JSON.stringify(sample)}\n`, {
      flag: "a",
    });
  } catch (sampleErr) {
    process.stderr.write(`[pipeline] completeness-sample skip (${String(sampleErr)})\n`);
  }

  // ── [2026-09-10 Phase E] Render AFTER booking ─────────────────────────────
  // The renderer reads .tmp/booking_{date}.json for the HTML BOOKING SLIP
  // section (the owner's 4-line per-leg block: selection / fixture / market /
  // odds). Selections live INSIDE the HTML document — Telegram only ever
  // receives the HTML file + a short caption + the booking code, never the
  // truncated selection list.
  //
  // [2026-10-25 "a failure card is still a card"] A board-scope harness FAIL
  // used to skip the renderer entirely and return htmlPath:null. On 2026-10-25
  // the Python engine hit its 900s ceiling, the slate was an honest NO-BET
  // failure card, V2-STATUS failed (0 fixtureReports vs 819 scraped) and the
  // owner received NO document at all — only a text alert. "No artefact" is
  // indistinguishable from "the worker is dead", and it left the ledger empty,
  // so nothing downstream could even tell the difference. The renderer now
  // always runs; when the harness withheld the BOARD it renders a WITHHELD view
  // (no picks, the failing codes named) and THAT page ships. The gate still
  // wins: the rows it refused to certify never appear in the page.
  let renderSrc = jsonPath;
  if (harnessFailed) {
    const boardFailures = (harness?.checks ?? []).filter((c) => !c.ok && c.scope !== "row");
    renderSrc = join(TMP, `top39_withheld_${date}.json`);
    try {
      writeFileSync(
        renderSrc,
        JSON.stringify(
          withheldBoardView(payload as Record<string, unknown>, boardFailures),
          null,
          2
        )
      );
      process.stdout.write(
        `[pipeline] WITHHELD card → ${renderSrc} (${boardFailures.length} board-scope failure(s))\n`
      );
    } catch (err) {
      process.stderr.write(`[pipeline] withheld card write failed: ${String(err)}\n`);
    }
  }
  const htmlPartPaths: string[] = [];
  // [2026-11-22 harness-fail leak] ...but the WITHHELD page is no longer
  // rendered. The renderer reads the booking artifact on its own, so the
  // "withheld" page still printed every slip and booking code (2026-11-22,
  // message 2700), and it overwrote the day's real board file. A FAIL returns
  // htmlPath null; the worker sends a short text notice. The withheld JSON
  // above stays on disk as the diagnostic record.
  if (!opts.skipRender && !harnessFailed) {
    // [2026-11-11] Renderer block extracted to `renderTop39Html` so the `--recodes`
    // recovery tool re-renders a delivered day from the artifact on disk with the
    // EXACT same prep (stats manifest + staking plan), split and gzip policy.
    const rendered = await renderTop39Html({
      date,
      jsonPath: renderSrc,
      root,
      tmpDir: TMP,
      ...(opts.pythonBin ? { pythonBin: opts.pythonBin } : {}),
    });
    if (rendered.error && rendered.htmlPath == null) {
      process.stderr.write(
        `[pipeline] no HTML from this run (${rendered.error}) — the JSON artifact stands\n`
      );
    }
    if (rendered.htmlPath) htmlPath = rendered.htmlPath;
    htmlPartPaths.push(...rendered.htmlPartPaths);
  }

  // [Phase 3.4-A] Python-engine shadow run — best-effort, never blocks
  // delivery. Runs the canonical-direction engine against the same sidecar
  // AFTER the board artifact lands; outputs go to .tmp/oracle_engine/ (never
  // the delivery path). Parity evaluation (direction agreement, ledger
  // precision, full-board + AH-settlement parity) is a weekly manual review
  // until the promotion gates pass — see ENGINE_ROLES.md. Skipped when the
  // harness failed (no board to compare against), in slip-only runs, or when
  // [2026-10-04 P8] The pre-slate Python run + board merge are gone, so this
  // legacy tail run now fires on every live run (it feeds only the crown-replay
  // accrual below, never the delivered board). A hermetic replay (outDir set)
  // skips it — it writes into the LIVE .tmp.
  const legacyTailShadow = !harnessFailed && !opts.outDir;
  if (legacyTailShadow) {
    try {
      const py = opts.pythonBin ?? process.env.PYTHON_BIN ?? "python";
      const shadow = spawn(py, ["-m", "tools.oracle_engine.oracle_indep_run", date], {
        cwd: root,
        stdio: ["ignore", "ignore", "pipe"],
        timeout: 10 * 60_000,
      });
      let shadowErr = "";
      shadow.stderr.on("data", (d: Buffer) => {
        shadowErr += d.toString();
      });
      // [2026-10-09] Best-effort means best-effort: a `python` that cannot be
      // resolved must log and continue (the board is already on disk and
      // delivery happens after this hook), never take the process down with an
      // unhandled 'error' event. `close` is not guaranteed after a failed
      // spawn, so settle on either.
      let shadowSpawnError: string | null = null;
      shadow.on("error", (e: Error) => {
        shadowSpawnError = e.message;
      });
      await new Promise<void>((done) => {
        let settled = false;
        const finish = () => {
          if (!settled) {
            settled = true;
            done();
          }
        };
        shadow.on("close", finish);
        shadow.on("error", finish);
      });
      process.stdout.write(
        shadowSpawnError != null
          ? `[pipeline] python-shadow skipped: ${shadowSpawnError}\n`
          : `[pipeline] python-shadow exit=${shadow.exitCode ?? "?"}${shadowErr ? ` ${shadowErr.slice(0, 500).trim()}` : ""}\n`
      );
    } catch (err) {
      process.stdout.write(`[pipeline] python-shadow skipped: ${String(err).slice(0, 200)}\n`);
    }
  }

  // [Crown-replay accrual] Archive this date's per-fixture candidate pools so
  // tools/replay_crown.py has an input for the >=20-slate-dir replay
  // (PROMOTION_CHECKLIST §Crown-mode shadow procedure). Best-effort exactly
  // like the python-shadow hook above, and placed after it: the board artifact
  // has already landed, a plain writeFileSync is used (no subprocess ⇒ no
  // stdio/timeout surface), and nothing here is read by delivery. The source is
  // the board's OWN rows — pre-slate when ORACLE_PYTHON_ENGINE=on merged them,
  // else the artifact the shadow run just wrote — so what is recorded is the
  // pool the crown actually saw. No board ⇒ nothing recorded (never a
  // synthetic empty set that would inflate the slate count).
  if (replayAccrualEnabled(process.env.ORACLE_REPLAY_ACCRUAL)) {
    const accrualBoard = legacyTailShadow ? loadPythonBoard(root, date) : null;
    if (accrualBoard != null) {
      const reserves = loadPythonBoardReserves(root, date) ?? [];
      const replay = buildReplaySets(date, accrualBoard, { reserves });
      if (replay.census.candidates === 0) {
        process.stdout.write("[pipeline] replay-accrual: no candidate rows — nothing recorded\n");
      } else {
        const replayPath = writeReplaySets(root, date, replay);
        process.stdout.write(
          replayPath != null
            ? `[pipeline] replay-accrual: ${replay.census.fixtures} fixtures / ` +
                `${replay.census.candidates} candidates → ${replayPath}` +
                (replay.census.skippedRows > 0
                  ? ` (${replay.census.skippedRows} row(s) lacked the crown contract — dropped)`
                  : "") +
                "\n"
            : "[pipeline] replay-accrual write failed — skipped (never blocks delivery)\n"
        );
      }
    } else {
      process.stdout.write("[pipeline] replay-accrual: no python board — nothing recorded\n");
    }
  }

  // ── [2026-10-02 overhaul B3/R3 + B4] The delivery caption ────────────────
  // Built HERE, from the same numbers the board artifact carries, so the
  // headline can never disagree with the table. Booked code strings are not
  // known yet (booking ran above and writes its own artifact), so the codes go
  // out as "— not booked" and the worker merges the real ones via
  // `withBookingCodes()`.
  const numOf = (v: unknown): number | null =>
    typeof v === "number" && Number.isFinite(v) ? v : null;
  // [R2] The SET is fixed at six codes (four + Supported + Lean), but a code with no qualifying legs must
  // appear in the caption stating WHY — an omitted builder is information, a
  // silently missing one reads as a bug and quietly becomes three codes.
  const captionPolicy = slipPolicyMeta ?? slipPolicy;
  // [§17.3] ACCA39 / FULL are optional long shots: with ORACLE_BOOK_LONG_SHOTS off they
  // are NOT booked, and the caption says so with their market-fair chance (no code).
  const longShotsOptional = directiveMode && !bookLongShotsEnabled();
  // [v6 phase 2] ladder-v1: the caption speaks for exactly the keys of the file's slip_order.
  const ladderOrder =
    directiveMethodFile && usesMetaSlipMaths(directiveMethodFile)
      ? (directiveMethodFile.slip_order ?? [])
      : null;
  const captionSlips = (): CaptionSlip[] => {
    if (ladderOrder && directiveBooked)
      return ladderCaptionSlips(ladderOrder, directiveBooked, directiveOmissions);
    const hidden = new Set(
      (directiveBooked ?? []).filter((b) => b.notDelivered).map((b) => b.kind)
    );
    const built: CaptionSlip[] = (captionPolicy?.codes ?? [])
      .filter((c) => !hidden.has(c.kind))
      .map((c) => ({
        // A `<KIND>_CORE` key has no emoji / short name; the caption falls back to its
        // label (the caption adds the leg count itself, so the label's own is stripped).
        kind: c.kind as CaptionSlip["kind"],
        label: isDerivedKind(c.kind) ? c.label.replace(/\s*\(\d+\)\s*$/, "") : c.label,
        legs: c.legs.length,
        combinedOdds: c.combinedOdds,
        code: null,
        reason: "not booked yet",
        hitProbModel: c.hitProbModel,
        ...(longShotsOptional && isLongShotKind(c.kind)
          ? { optionalLongShot: true, marketFair: c.hitProbFair, reason: "optional long shot" }
          : {}),
      }));
    // [W5c] Directive mode: booking ran above, so the caption carries the real codes.
    if (directiveBooked) {
      for (const b of directiveBooked) {
        if (b.notDelivered) continue;
        const row = built.find((x) => x.kind === b.kind);
        if (!row) continue;
        if (row.optionalLongShot) {
          // Not booked on purpose: keep the long-shot line; take the booking
          // step's market-fair chance when it has one.
          if (b.marketFair != null) row.marketFair = b.marketFair;
          continue;
        }
        row.code = b.code;
        if (b.code) {
          row.legs = b.legCount;
          row.combinedOdds = b.totalOdds;
          row.reason = null;
        } else {
          row.reason = b.error ?? "no code returned";
        }
      }
    }
    for (const raw of captionPolicy?.omissions ?? []) {
      const [kind, ...rest] = raw.split(":");
      if (hidden.has(String(kind).trim() as CaptionSlip["kind"])) continue;
      const why = rest.join(":").trim() || "no qualifying legs";
      built.push({
        kind: String(kind).trim() as CaptionSlip["kind"],
        label: kindToLabel(String(kind).trim()),
        legs: 0,
        combinedOdds: null,
        code: null,
        reason: why,
        hitProbModel: null,
        omitted: why,
      });
    }
    // [v6 phase 2] ladder-v1 with no booking run: only slip_order keys, in that order.
    if (ladderOrder)
      return built
        .filter((s) => ladderOrder.includes(s.kind))
        .sort((a, b) => slipOrderRank(ladderOrder, a.kind) - slipOrderRank(ladderOrder, b.kind));
    const order: readonly string[] = [...ALL_SLIP_KINDS, ...SLIP_ORDER];
    return built.sort((a, b) => order.indexOf(a.kind) - order.indexOf(b.kind));
  };
  const rowsForCaption = captionMetaRows as unknown as Array<Record<string, unknown>>;
  const countTrack = (t: string): number =>
    rowsForCaption.filter((r) => String(r.track ?? "") === t).length;
  // [P8 review] stake-0 Supported rows (§4.3a, Python engine) are not picks:
  // they ride their own 5th code, never the pick count or "best value".
  const moneyForCaption = rowsForCaption.filter(
    (r) => r.track !== "supported" && r.tier !== "supported"
  );
  const bestRow = moneyForCaption
    .filter((r) => numOf(r.evShip ?? r.ev) != null && (numOf(r.bookOdds ?? r.odds) ?? 0) > 1)
    .sort((a, b) => (numOf(b.evShip ?? b.ev) ?? 0) - (numOf(a.evShip ?? a.ev) ?? 0))[0];
  // [2026-10-03 X5] `noBet` / `noBetCause` are computed with the quarantine
  // partition above (post-filter), so a gate-emptied board takes this path.
  // [2026-10-04] When the guard preserved an earlier board, the HTML and the
  // slate file show THAT board, so the caption is the earlier run's caption with
  // an explicit "board preserved" note — never this run's empty NO-BET card.
  const freshCaption = formatDeliveryCaption({
    date,
    picks: moneyForCaption.length,
    maxPicks: BOARD_MAX_PICKS,
    valueCount: countTrack("value"),
    bankerCount: countTrack("banker"),
    pivotCount: rowsForCaption.filter((r) => r.pivotedFrom != null).length,
    slips: captionSlips(),
    bestValue: bestRow
      ? {
          fixture: `${bestRow.home} v ${bestRow.away}`,
          market: String(bestRow.market ?? ""),
          odds: numOf(bestRow.bookOdds ?? bestRow.odds) ?? 0,
          ev: numOf(bestRow.evShip ?? bestRow.ev) ?? 0,
        }
      : null,
    dataHealth: readCoverageLine(root, date),
    coverageAlerts: countCoverageAlerts(root, date),
    singleEngine,
    // [W5b D20e] The verifier's one-line verdict (ALL CHECKS PASS / n dropped /
    // UNVERIFIED) — never shed from the caption. No stamp ⇒ nothing verified it.
    verifierStatus: slate.verifier?.status ?? "UNVERIFIED",
    // [v6 phase 2] ladder-v1: compact lines in slip_order, no best-value line, odds "as at".
    ...(ladderOrder
      ? {
          layout:
            directiveMethodFile && isEvidenceLayout(directiveMethodFile)
              ? "evidence-v1"
              : directiveMethodFile && isStatsLayout(directiveMethodFile)
                ? "stats-v1"
                : "ladder-v1",
          slipOrder: ladderOrder,
          oddsAsAt: oddsAsAtOf(directiveMethodFile as { NOW?: unknown }),
        }
      : {}),
  });
  // [2026-10-07] On preserve the caption is BUILT from the kept rows with
  // current code (all six slip kinds) and then wrapped with the note — the
  // earlier run's frozen caption is no longer reused, so a preserved board
  // cannot ship a caption that predates a slip kind or a wording fix.
  const caption = boardPreserved
    ? preservedBoardCaption(date, freshCaption)
    : noBet
      ? formatNoBetCaption({
          date,
          fixturesConsidered: (slate.fixtureReports ?? []).length || (index.events ?? []).length,
          nearMisses: Math.min(10, reserves.length),
        })
      : freshCaption;
  // The caption + the six codes ride the BOARD artifact too, so the acceptance
  // oracle (tools/test_golden_acceptance.py) and the HTML renderer read the
  // same string the owner will read on Telegram.
  // [2026-10-04] Guarded for the same reason as the write above. This second
  // write re-persists the board with the caption, the NO-BET state and the six
  // slip codes attached, so the acceptance oracle and the renderer read the same
  // string the owner sees on Telegram. It is a separate statement because the
  // renderer consumes the first write in between — but it lands on the SAME
  // path, so an unguarded write here would quietly undo the empty-slate
  // protection applied above: the good slate would be restored and then
  // immediately overwritten with the empty payload.
  // [2026-10-07] On preserve the ROWS come from the kept file (the in-memory
  // payload is this run's empty one) and only `delivery` is refreshed; the
  // guard's row count is the KEPT count, so the metadata write passes and the
  // rows stay byte-for-byte.
  const deliveryBlock = {
    caption,
    noBet: noBet && !boardPreserved,
    slipPolicy: slipPolicyMeta ?? slipPolicy,
  };
  const secondPayload = preservedMetaRows
    ? (() => {
        // The kept file carries slipPolicy at TOP level (first write) and at
        // `delivery.slipPolicy` (second write) — refresh BOTH, or the
        // acceptance oracle (which reads the top level) keeps the old run's
        // kinds while the caption shows the new ones.
        const kept = JSON.parse(readFileSync(jsonPath, "utf8")) as Record<string, unknown>;
        return {
          ...kept,
          ...(slipPolicyMeta ? { slipPolicy: slipPolicyMeta } : {}),
          delivery: deliveryBlock,
        };
      })()
    : { ...payload, delivery: deliveryBlock };
  writeSlateGuarded(
    jsonPath,
    () => JSON.stringify(secondPayload, null, 2),
    preservedMetaRows ? preservedMetaRows.length : boardRows.length
  );

  // [2026-10-05] A preserved board: the counts and slip codes returned must
  // describe the KEPT board, not this run's empty in-memory state (0 picks, no
  // slips) — the worker logs/heartbeats them as what was delivered.
  const preservedSummary = boardPreserved ? readPreservedBoardSummary(jsonPath) : null;
  return {
    date,
    jsonPath,
    archivePath,
    // [2026-10-25] Never null: a harness-blocked run renders the WITHHELD card
    // (see the render gate), and that document is what the worker delivers as a
    // notice. A missing document was the 2026-10-25 silent-failure mode.
    htmlPath,
    htmlPartPaths,
    viableCount: preservedSummary?.viableCount ?? slate.viableCount,
    selectedCount: preservedSummary?.selectedCount ?? slate.fixtureCount ?? boardRows.length,
    caption,
    // A preserved board is not a no-bet day: the earlier run shipped picks.
    noBet: noBet && !boardPreserved,
    ...(boardPreserved ? { boardPreserved: true } : {}),
    ...(noBetCause && !boardPreserved ? { noBetCause } : {}),
    slipCodes:
      (slipPolicyMeta ?? slipPolicy)?.codes.map((c) => ({
        kind: c.kind,
        label: c.label,
        legs: c.legs.length,
        combinedOdds: c.combinedOdds,
        hitProbModel: c.hitProbModel,
        hitProbFair: c.hitProbFair,
        evModel: c.evModel,
      })) ??
      preservedSummary?.slipCodes ??
      [],
    /** [2026-09-17 E10b] Rows withheld by the quarantine (0 unless enforced). */
    quarantinedCount: quarantinedRows.length,
    ...(webGate != null ? { webGate } : {}),
    ...(pythonReceipt
      ? { pythonBoard: { rows: pythonReceipt.rows, agreed: pythonReceipt.agreed } }
      : {}),
    /** [2026-10-04 P8] Which engine decided + any fallback / shadow-diff path. */
    engine: {
      mode: engineRun.mode,
      used: engineRun.engineUsed,
      ...(engineRun.fallback ? { fallback: engineRun.fallback } : {}),
      ...(engineRun.shadow ? { shadowDiffPath: engineRun.shadow.path } : {}),
    },
    ...(webGate?.status === "BLOCKED" ? { deviationRiskRows: deviationRiskRows(boardRows) } : {}),
    ...(harness ? { harness } : {}),
    ...(harnessFailed ? { harnessFailed: true } : {}),
    ...(bookingSafety ? { bookingSafety } : {}),
    ...(directiveBooked ? { bookedCodes: directiveBooked } : {}),
    // [W5b] The engine/verifier operational alerts (each already logged with
    // the `[pipeline][ALERT]` prefix by runEngineSlate) for the delivery layer.
    ...((slate.engineAlerts?.length ?? 0) > 0 ? { engineAlerts: slate.engineAlerts } : {}),
  };
}
