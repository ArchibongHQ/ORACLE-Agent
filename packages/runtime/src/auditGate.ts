/** [2026-10-02 — ORACLE overhaul Phase 4 / T3] The audit engine (engine #3)
 *  becomes a PRE-SHIP GATE, at ROW level, fail-closed.
 *
 *  WHERE IT USED TO RUN. `apps/worker/src/auditSlot.ts` ran the audit at 09:45,
 *  ten minutes AFTER the 09:35 board shipped, in `shadow` (plan §1.1 defect 4).
 *  Of the three engines only the TS pricer therefore decided anything; the
 *  audit could only describe a board that had already gone out, and nothing
 *  gated it. This module moves the same script into the pipeline, after
 *  selection and before booking. The 09:45 slot stays as a post-hoc report.
 *
 *  FAIL-CLOSED AT ROW LEVEL, FAIL-OPEN AT INFRASTRUCTURE LEVEL. These are two
 *  different questions and conflating them is how the previous design ended up
 *  with no gate at all:
 *
 *  - **Row level — fail CLOSED.** The audit's job here is to name rows that
 *    must not ship: price drift > 5pp vs the catalogue, a kickoff that has
 *    already passed, an unmapped market, an Under that leaked past the
 *    selection rules, a duplicated fixture. Each of those quarantines THAT ROW
 *    and nothing else, so one bad leg never empties a good board.
 *  - **Infrastructure level — fail OPEN.** A crash, a non-zero exit, a
 *    timeout (120s), unreadable output or a missing script is NOT a verdict on
 *    the rows. It returns `ok: true`, an empty quarantine and a populated
 *    `infrastructureFailure` for the caller to log. A broken audit script must
 *    never empty the board — that is the same failure mode as shipping an
 *    unpriced board, just louder.
 *
 *  `ORACLE_AUDIT` gains `gate` (the new default) alongside `off|shadow`;
 *  unrecognised ⇒ `gate`. The 09:45 worker's own `parseAuditMode` should
 *  delegate here so the two halves cannot disagree about the vocabulary.
 *
 *  PURE CORE. `evaluateAuditReport` turns an audit report into a verdict and is
 *  the whole of the policy; `runAuditGate` adds the I/O (write the board,
 *  invoke `tools/oracle_audit/audit_run.py --board <path>`, read its JSON)
 *  behind an injectable `runAudit` seam so the policy is testable without a
 *  Python interpreter and the pipeline can hand in an already-computed report.
 */

import { spawn } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

// ── the tri-state cutover ───────────────────────────────────────────────────
/** `off`    — the audit does not gate the board (nor write a gate artifact).
 *  `shadow` — the audit runs and every quarantine is COMPUTED AND REPORTED,
 *              but no row is withheld: the rollback that proves the gate's
 *              verdict is read before it is obeyed.
 *  `gate`   — row-level failures quarantine that row. The new default. */
export type AuditGateMode = "off" | "shadow" | "gate";

export const AUDIT_ENV = "ORACLE_AUDIT";

/** Unrecognised ⇒ `gate`, the safe default for a GATE (an unrecognised value
 *  must never silently downgrade a pre-ship gate back to a report). */
export function parseAuditGateMode(raw: string | undefined): AuditGateMode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "off" || v === "shadow" || v === "gate") return v;
  return "gate";
}

/** The raw value `parseAuditGateMode` did not recognise ("" when valid/unset). */
export function auditGateModeWarning(raw: string | undefined): string {
  const v = (raw ?? "").trim();
  if (v === "" || parseAuditGateMode(raw) === v.toLowerCase()) return "";
  return `[pipeline] ORACLE_AUDIT=${v} unrecognised — default "gate" kept (off|shadow|gate)`;
}

// ── policy constants ────────────────────────────────────────────────────────
/** Price drift vs the catalogue, in probability units (0.05 = 5pp). */
export const AUDIT_MAX_PRICE_DRIFT_PP = 0.05;
/** Minutes of lead a shipped row must still have. The audit's own figure is
 *  `KO_BUFFER_MIN = 10`; the pipeline's ship gate is stricter (60), so 10 here
 *  catches only a genuinely blown kickoff, which is what a pre-ship audit
 *  should care about. */
export const AUDIT_MIN_KO_LEAD_MINUTES = 10;
/** Wall-clock budget for the audit process. A crash here is an infrastructure
 *  failure ⇒ fail-open, never an empty board. */
export const AUDIT_TIMEOUT_MS = 120_000;

// ── the shapes ──────────────────────────────────────────────────────────────
/** One row the audit refused. `reason` is the audit's own reason code, passed
 *  through verbatim so the report and the log say the same thing. */
export interface AuditQuarantine {
  key: string;
  market: string;
  reason: string;
}

export interface AuditGateResult {
  /** True when the board may ship as-is (no row quarantined, OR the audit
   *  could not be run — fail-open). */
  ok: boolean;
  quarantined: AuditQuarantine[];
  /** Set when the audit itself could not produce a verdict (crash, non-zero
   *  exit, timeout, unreadable/missing output, missing script). Fail-open. */
  infrastructureFailure?: string;
  mode: AuditGateMode;
  /** Rows the audit was asked about. */
  considered: number;
  /** Rows the audit actually reported on (a short count is itself a finding,
   *  surfaced so a silently-skipped board is visible). */
  examined: number;
}

/** One finding as `audit_run.py --board` emits it. `key` is the pipeline's
 *  `rowIdOf` string so the quarantine list joins onto the board without a
 *  second identity scheme. */
export interface AuditFinding {
  key: string;
  market?: string | null;
  reason: string;
}

/** The `--board` mode's JSON payload. `ok: false` means the script could not
 *  do its job — that is an INFRASTRUCTURE failure, not a row failure. */
export interface AuditBoardReport {
  schema: "oracle-audit-gate/1";
  ok: boolean;
  error?: string | null;
  boardRows: number;
  sidecarEvents?: number | null;
  examined: number;
  findings: AuditFinding[];
}

export interface AuditGateOptions {
  mode: AuditGateMode;
  /** Absolute repo root (the script path and the sidecar are resolved from it). */
  root: string;
  date: string;
  pythonBin?: string;
  timeoutMs: number;
  /** Where the board JSON is written for `--board`. Defaults to
   *  `<root>/.tmp/audit_gate/board_{date}.json`. */
  boardPath?: string;
  /** The catalogue capture the audit checks the board against. Defaults to
   *  `<root>/.tmp/fixtures/sportybet_today.json` (the golden replay points it
   *  at the frozen `.gz`, so the gate replays too). */
  sidecarPath?: string;
  /** Injection seam: given the board path, produce the report (or throw /
   *  return null for an infrastructure failure). Defaults to spawning
   *  `tools/oracle_audit/audit_run.py`. */
  runAudit?: (boardPath: string, opts: AuditGateOptions) => Promise<AuditBoardReport | null>;
  /** Where the clock comes from for the KO check. Defaults to `now`, passed in
   *  by the pipeline so a golden replay replays the gate too. */
  now?: Date;
}

export const DEFAULT_AUDIT_GATE_TIMEOUT_MS = AUDIT_TIMEOUT_MS;

// ── the pure core ───────────────────────────────────────────────────────────
/**
 * Turn an audit report into a verdict. No I/O, no clock: everything the policy
 * needs is in `report` and `rows`.
 *
 * Findings are matched to rows by `key` (the pipeline's `rowIdOf`). A finding
 * whose key is not on the board is dropped rather than turned into a quarantine
 * of a row that does not exist; the `examined` count is what surfaces a stale or
 * partial report, so an inert gate is visible instead of quietly passing.
 */
export function evaluateAuditReport<
  T extends { home: string; away: string; market?: string | null },
>(
  rows: readonly T[],
  report: AuditBoardReport | null,
  opts: { mode: AuditGateMode }
): AuditGateResult {
  const considered = rows.length;
  if (opts.mode === "off") {
    return { ok: true, quarantined: [], mode: opts.mode, considered, examined: 0 };
  }
  if (!report || report.ok === false) {
    const why = report?.error ? String(report.error) : "audit produced no report";
    return {
      ok: true, // FAIL-OPEN: an infrastructure failure is not a row verdict
      quarantined: [],
      infrastructureFailure: why,
      mode: opts.mode,
      considered,
      examined: 0,
    };
  }

  const known = new Set(rows.map((r) => auditRowId(r)));
  const seen = new Set<string>();
  const quarantined: AuditQuarantine[] = [];
  for (const f of report.findings ?? []) {
    const key = String(f.key ?? "");
    if (!key || !known.has(key) || seen.has(key)) continue;
    seen.add(key);
    quarantined.push({
      key,
      market: String(f.market ?? rows.find((r) => auditRowId(r) === key)?.market ?? ""),
      reason: String(f.reason ?? "unspecified"),
    });
  }

  // A report that examined fewer rows than it was handed is not a verdict on
  // the rest, but it is ALSO not a row-level failure: do not quarantine on it,
  // do report it. Quarantining unexamined rows would turn a partial audit into
  // a mass deletion, which is the failure mode this module exists to prevent.
  const shortCount = report.examined < considered;
  return {
    ok: quarantined.length === 0,
    quarantined,
    ...(shortCount && quarantined.length === 0
      ? { infrastructureFailure: `audit examined ${report.examined} of ${considered} rows` }
      : {}),
    mode: opts.mode,
    considered,
    examined: report.examined,
  };
}

/** The repo-wide row identity (`top39Pipeline`'s `rowIdOf`). */
export function auditRowId(row: { home: string; away: string; market?: string | null }): string {
  return `${row.home}|${row.away}::${row.market ?? ""}`;
}

/** Apply a verdict to the board: the surviving rows, in order. In `shadow`
 *  nothing is withheld — the quarantine list is still returned so the caller
 *  can report it. */
export function applyAuditGate<T extends { home: string; away: string; market?: string | null }>(
  rows: readonly T[],
  result: AuditGateResult
): T[] {
  if (result.mode !== "gate" || result.quarantined.length === 0) return [...rows];
  const drop = new Set(result.quarantined.map((q) => q.key));
  return rows.filter((r) => !drop.has(auditRowId(r)));
}

// ── the I/O wrapper ─────────────────────────────────────────────────────────
/**
 * Run the pre-ship audit gate. Never throws: every failure becomes
 * `infrastructureFailure` + `ok: true` (fail-open).
 */
export async function runAuditGate<
  T extends { home: string; away: string; market?: string | null },
>(
  boardRows: readonly T[],
  opts: Partial<AuditGateOptions> & { root: string; date: string }
): Promise<AuditGateResult> {
  const o: AuditGateOptions = {
    mode: parseAuditGateMode(opts.mode as string | undefined),
    root: opts.root,
    date: opts.date,
    pythonBin: opts.pythonBin,
    timeoutMs: opts.timeoutMs ?? DEFAULT_AUDIT_GATE_TIMEOUT_MS,
    boardPath: opts.boardPath,
    sidecarPath: opts.sidecarPath,
    runAudit: opts.runAudit,
    now: opts.now,
  };

  if (o.mode === "off") {
    return { ok: true, quarantined: [], mode: o.mode, considered: boardRows.length, examined: 0 };
  }

  let report: AuditBoardReport | null = null;
  try {
    const boardPath = o.boardPath ?? defaultBoardPath(o.root, o.date);
    // The board is written with an explicit `asOf`/`nowUtc` so the audit's KO
    // check replays under a frozen clock instead of reading the wall clock.
    mkdirSync(join(boardPath, ".."), { recursive: true });
    writeFileSync(
      boardPath,
      JSON.stringify(
        {
          schema: "oracle-board-for-audit/1",
          date: o.date,
          asOf: (o.now ?? new Date()).toISOString(),
          top39: boardRows,
        },
        null,
        1
      ),
      "utf8"
    );
    report = o.runAudit ? await o.runAudit(boardPath, o) : await spawnAudit(boardPath, o);
  } catch (err) {
    report = null;
    return {
      ok: true,
      quarantined: [],
      infrastructureFailure: `audit gate could not run: ${
        err instanceof Error ? err.message : String(err)
      }`,
      mode: o.mode,
      considered: boardRows.length,
      examined: 0,
    };
  }
  return evaluateAuditReport(boardRows, report, { mode: o.mode });
}

function defaultBoardPath(root: string, date: string): string {
  return join(root, ".tmp", "audit_gate", `board_${date}.json`);
}

/** Default runner: spawn `tools/oracle_audit/audit_run.py --board <path>` and
 *  read its `--report-out` JSON. Returns `null` on ANY infrastructure failure —
 *  the caller turns that into a fail-open verdict with the reason attached.
 *
 *  Invoked as a SCRIPT, not `-m`: `tools/oracle_audit/` is not a package (it
 *  uses flat sibling imports and a `sys.path` insert), so the module form would
 *  fail and a fail-open-on-every-day gate is worse than no gate. */
async function spawnAudit(
  boardPath: string,
  opts: AuditGateOptions
): Promise<AuditBoardReport | null> {
  const py = opts.pythonBin ?? process.env.PYTHON_BIN ?? "python";
  const reportPath = `${boardPath}.audit.json`;
  const script = join(opts.root, "tools", "oracle_audit", "audit_run.py");
  return new Promise<AuditBoardReport | null>((resolve) => {
    let settled = false;
    const done = (v: AuditBoardReport | null): void => {
      if (settled) return;
      settled = true;
      resolve(v);
    };
    let child: ReturnType<typeof spawn>;
    try {
      child = spawn(
        py,
        [
          script,
          "--board",
          boardPath,
          "--report-out",
          reportPath,
          "--sidecar",
          opts.sidecarPath ?? join(opts.root, ".tmp", "fixtures", "sportybet_today.json"),
          "--now",
          (opts.now ?? new Date()).toISOString(),
        ],
        { cwd: opts.root, stdio: ["ignore", "ignore", "pipe"], timeout: opts.timeoutMs }
      );
    } catch {
      resolve(null);
      return;
    }
    let stderr = "";
    child.stderr?.on("data", (d: Buffer) => {
      stderr += d.toString();
    });
    const timer = setTimeout(() => {
      try {
        child.kill();
      } catch {
        /* already gone */
      }
      done(null);
    }, opts.timeoutMs);
    child.on("error", () => {
      clearTimeout(timer);
      done(null);
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      if (code !== 0) {
        done(null);
        return;
      }
      try {
        done(JSON.parse(readFileSync(reportPath, "utf8")) as AuditBoardReport);
      } catch {
        void stderr;
        done(null);
      }
    });
  });
}

/** One `[pipeline]` line summarising a verdict (the caller writes it; this
 *  module stays I/O-free apart from `runAuditGate` itself). */
export function auditGateLogLine(result: AuditGateResult): string {
  const infra = result.infrastructureFailure
    ? ` · FAIL-OPEN (${result.infrastructureFailure})`
    : "";
  const withheld =
    result.mode === "gate" && result.quarantined.length > 0
      ? ` · WITHHELD ${result.quarantined.length}`
      : result.quarantined.length > 0
        ? ` · (shadow, ${result.quarantined.length} would be withheld)`
        : "";
  return (
    `[pipeline] audit-gate[${result.mode}]: ok=${result.ok} examined ${result.examined}/${result.considered}` +
    `${withheld}${infra}`
  );
}
