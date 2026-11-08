import { createHash } from "node:crypto";
import {
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import { isAbsolute, join } from "node:path";
import { gzipSync } from "node:zlib";

/** [2026-10-03 P0 — engine-merge seam] Which engine decides the board.
 *
 *  [2026-10-28 HFPTS] A FOURTH mode, `hfpts`, is now the DEFAULT: the single-file
 *  HFPTS selection engine (`tools.hfpts_selection_engine`). `python` now names the
 *  OLD engine (`tools.oracle_engine`), kept only as the one-shot D7 fallback when
 *  hfpts fails and as an explicit, DEPRECATED rollback (`ORACLE_ENGINE=python`).
 *
 *  THE MODES (plan §4.2):
 *   - `ts`      — the legacy TS engine decides; Python is not spawned. The
 *                 hermetic mode (the golden replay pins it explicitly).
 *   - `shadow`  — TS decides (the default P8 → P9; 2026-10-04 until the cutover); the Python engine
 *                 runs and writes `shadow_diff_{date}.json`. Informational
 *                 only, never a veto, so a full day of divergence is visible
 *                 BEFORE anyone flips to `python`.
 *   - `python`  — the default from the P9 cutover (2026-10-04, owner rule: golden
 *                 acceptance green on 10-02 AND 10-03 and the validation harness
 *                 accepts Python boards) until hfpts (2026-10-28). Python decides and writes the slate;
 *                 TS validates it against `contract/slate.schema.json` and falls
 *                 back to its own board on any violation (a stamped fallback).
 *                 Set ORACLE_ENGINE=shadow|ts to roll back without a rebuild.
 *
 *  Plain English: which program picks the bets. The switch is a setting, not a
 *  rewrite, and there is always a working answer if the new one fails.
 *
 *  LEGACY FLAG. `ORACLE_PYTHON_ENGINE=on` (the 2026-10-01 flip-on) maps to
 *  `shadow`. That is a deliberate DOWNGRADE of behaviour, not an alias: the old
 *  "on" ran the Python engine and merged its board into TS by
 *  *agreement-first ordering* (`applyPythonBoardAgreement`, deleted in P8)
 *  — exactly the silent two-engine arrangement the owner ruled out on
 *  2026-10-03 ("three engines disagree silently; one engine, one truth"). Under
 *  `shadow` the Python board can reorder nothing.
 *
 *  UNKNOWN VALUES FALL BACK TO `ts`. A typo in a service's environment must not
 *  silently promote an unreleased engine to decider on a live morning. */
export type EngineMode = "ts" | "shadow" | "python" | "hfpts";

/** The module `python -m <module> run ...` spawns for each engine. Both accept the
 *  same CLI and write the same `slate_<date>.json` / `method_<date>.json`. */
export const HFPTS_ENGINE_MODULE = "tools.hfpts_selection_engine";
export const LEGACY_ENGINE_MODULE = "tools.oracle_engine";

/** The old second-engine cross-check (`tools.oracle_verify`; NOT the Sonnet verifier,
 *  which runs inside the engine and is switched by ORACLE_ANALYST) is OFF by default (D4): it runs only
 *  when `ORACLE_VERIFIER` is on|true|1|yes. Plain English: the second, independent
 *  re-check is opt-in; without it the board ships as the engine decided it. */
export const VERIFIER_ENV = "ORACLE_VERIFIER";
export function verifierEnabled(env: NodeJS.ProcessEnv = process.env): boolean {
  return ["on", "true", "1", "yes"].includes((env[VERIFIER_ENV] ?? "").trim().toLowerCase());
}

export const ENGINE_MODE_ENV = "ORACLE_ENGINE";
/** The 2026-10-01 flag. Retired in P8 (`applyPythonBoardAgreement` deleted);
 *  still read here so an operator who set it explicitly keeps the mode they
 *  asked for (`off` ⇒ ts) when ORACLE_ENGINE is absent. */
export const LEGACY_ENGINE_MODE_ENV = "ORACLE_PYTHON_ENGINE";

export function parseEngineMode(raw: string | undefined): EngineMode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "ts" || v === "shadow" || v === "python" || v === "hfpts") return v;
  return "ts";
}

/** Resolve the mode from the environment, honouring the legacy flag only when
 *  ORACLE_ENGINE is ABSENT — an explicit new flag always wins, so the migration
 *  can be staged per service. Returns the mode plus a one-line reason for the
 *  log: which engine decided the board must always be answerable from the
 *  worker log, never guessed. */
export function resolveEngineMode(env: NodeJS.ProcessEnv = process.env): {
  mode: EngineMode;
  source: string;
} {
  const raw = env[ENGINE_MODE_ENV];
  if (raw != null && raw.trim() !== "") {
    const v = raw.trim().toLowerCase();
    const mode = parseEngineMode(raw);
    return {
      mode,
      source:
        mode === v
          ? `${ENGINE_MODE_ENV}=${v}`
          : `${ENGINE_MODE_ENV}=${raw} unrecognised — safe default ts kept`,
    };
  }
  const legacy = env[LEGACY_ENGINE_MODE_ENV];
  if (legacy != null && legacy.trim() !== "") {
    const v = legacy.trim().toLowerCase();
    if (v === "on") {
      return {
        mode: "shadow",
        source: `${LEGACY_ENGINE_MODE_ENV}=on → shadow (retired flag reordered the TS board; the new flag never does)`,
      };
    }
    if (v === "shadow") return { mode: "shadow", source: `${LEGACY_ENGINE_MODE_ENV}=shadow` };
    return { mode: "ts", source: `${LEGACY_ENGINE_MODE_ENV}=off` };
  }
  return { mode: "hfpts", source: `${ENGINE_MODE_ENV} unset — default hfpts (2026-10-28 cutover)` };
}

/** [2026-10-03 P0] The inputs file the Python engine is SPAWNED with:
 *  `.tmp/oracle_engine/inputs_{date}.json` (plan §4.2).
 *
 *  Plain English: everything TS knows and Python cannot fetch for itself — the
 *  news lake, the platform predictions, the closing-odds consensus, the
 *  calibration factor — handed over as one file, so both engines read the same
 *  facts on the same run.
 *
 *  `sidecarPath` and `nowUtc` are FIELDS, not CLI arguments, because they are
 *  the two inputs most likely to drift: a replay that silently used the live
 *  sidecar and today's clock produced a "deterministic" board that was neither. */
export interface EngineInputsFile {
  contractVersion: string;
  date: string;
  /** The sidecar ACTUALLY loaded, verbatim. */
  sidecarPath: string;
  /** The clock the board was priced against. */
  nowUtc: string;
  /** [2026-10-03 P0] The web gate's own verdict. It was DROPPED at the slate
   *  adapter boundary (`oracleBetMarketSlate.ts`), so the engine could not see
   *  that every platform provider had failed; plan §4.2 fixes that here. */
  webGateBlocked: boolean;
  calibrationFactor?: number;
  strongBar?: { overallGt: number; probGt: number };
  bannedEventIds?: string[];
  newsByTeam?: Record<string, unknown[]>;
  platformByFixture?: Record<string, unknown[]>;
  consensusByEvent?: Record<string, { home?: number; draw?: number; away?: number }>;
  lakeBaselines?: Record<string, number>;
  /** sha256 of the sidecar bytes, so a slate can name the exact capture it
   *  read — the reproducibility anchor for the golden replay. */
  sidecarSha256?: string;
  /** [2026-10-04 F] Settled PIVOT count in the calibration ledger (see
   *  `readLedgerN`). Python's S6 stakes a pivot at 0.25% until this reaches 50. */
  ledgerN?: number;
}

/** Pure (test seam): assemble the inputs document. Maps become plain objects
 *  because the artifact crosses a PROCESS boundary — a `Map` serialises to `{}`
 *  and the Python engine would silently see no news at all. */
export function buildEngineInputs(
  args: EngineInputsArgs,
  contractVersion: string
): EngineInputsFile {
  const mapToObj = <T>(m: Map<string, T> | undefined): Record<string, T> | undefined =>
    m == null ? undefined : Object.fromEntries(m);
  const news = mapToObj(args.newsByTeam);
  const platform = mapToObj(args.platformByFixture);
  const consensus = mapToObj(args.consensusByEvent);
  return {
    contractVersion,
    date: args.date,
    sidecarPath: args.sidecarPath,
    nowUtc: args.nowUtc.toISOString(),
    webGateBlocked: args.webGateBlocked,
    ...(args.calibrationFactor != null ? { calibrationFactor: args.calibrationFactor } : {}),
    ...(args.strongBar ? { strongBar: args.strongBar } : {}),
    ...(args.bannedEventIds ? { bannedEventIds: [...args.bannedEventIds] } : {}),
    ...(news ? { newsByTeam: news } : {}),
    ...(platform ? { platformByFixture: platform } : {}),
    ...(consensus ? { consensusByEvent: consensus } : {}),
    ...(args.lakeBaselines ? { lakeBaselines: args.lakeBaselines } : {}),
    ...(args.sidecarSha256 ? { sidecarSha256: args.sidecarSha256 } : {}),
    ...(args.ledgerN != null ? { ledgerN: args.ledgerN } : {}),
  };
}

/** [2026-10-04 F] Settled records in the calibration ledger the worker's
 *  resolve job writes (MemoryAdapter key `oracle_v2026_ledger` under
 *  `<root>/.tmp/oracle-store`). win/loss/push only. Fail-open: absent or
 *  malformed => undefined, so the inputs file omits it (Python defaults to 0)
 *  rather than stating a count nobody measured.
 *
 *  [2026-10-05 B] Python reads `ledgerN` ONLY for the S6 pivot gate ("0.25%
 *  until the shadow ledger carries n ≥ 50", staking.py / selectionV3.ts), so n
 *  is the settled PIVOT population — rows carrying a non-empty `pivotedFrom`.
 *  Counting every settled bet unlocked full quarter-Kelly on pivots once 50
 *  unrelated DNB/Over rows settled, with no pivot ever measured. The resolve
 *  job does not stamp `pivotedFrom` today, so this is 0 (pivots stay at 0.25%,
 *  the same as the TS engine's hard-coded `ledgerN: 0`) until it does. */
export function readLedgerN(root: string): number | undefined {
  const f = join(root, ".tmp", "oracle-store", "oracle_v2026_ledger.json");
  if (!existsSync(f)) return undefined;
  try {
    const rows = JSON.parse(readFileSync(f, "utf8")) as unknown;
    if (!Array.isArray(rows)) return undefined;
    return rows.filter((r) => {
      const rec = r as { outcome?: unknown; pivotedFrom?: unknown } | null;
      const o = rec?.outcome;
      const settled = o === "win" || o === "loss" || o === "push";
      return settled && typeof rec?.pivotedFrom === "string" && rec.pivotedFrom !== "";
    }).length;
  } catch {
    return undefined;
  }
}

/** [2026-10-04 F] sha256 of the sidecar bytes handed to Python (relative paths
 *  resolve against `root`). Unreadable => undefined (omitted, never guessed). */
export function sidecarSha256(path: string, root: string): string | undefined {
  try {
    return createHash("sha256")
      .update(readFileSync(isAbsolute(path) ? path : join(root, path)))
      .digest("hex");
  } catch {
    return undefined;
  }
}

/** [2026-10-21 V2-STATUS] Fixtures the engine was actually asked to analyze:
 *  the sidecar's `events` minus the owner-banned ids Python drops before it
 *  writes a report. V2-STATUS reconciles the report count against THIS number.
 *
 *  It is not the lake index on purpose. Mid-day a re-scrape returns only the
 *  fixtures still on the card (a kicked-off match leaves the card but stays in
 *  the lake partition), so the lake census keeps yesterday's morning count
 *  while the engine — fed the sidecar — reports the live card. On 2026-10-21
 *  that read as `fixtureReports (161) ≠ scraped fixtures (189)` and withheld a
 *  healthy board: the 28 extra lake rows had all kicked off. Comparing report
 *  count to the population handed to Python still catches a genuinely dropped
 *  or crashed fixture (the gate's job), and cannot be fooled by card shrinkage.
 *
 *  Unreadable sidecar => 0, which the harness treats as "census unknown" and
 *  skips — the same fail-open posture as `sidecarSha256`. */
export function countReportedFixtures(
  path: string,
  root: string,
  bannedEventIds: readonly string[] = []
): number {
  try {
    const raw = JSON.parse(readFileSync(isAbsolute(path) ? path : join(root, path), "utf8")) as {
      events?: Array<Record<string, unknown>>;
    };
    if (!Array.isArray(raw?.events)) return 0;
    if (bannedEventIds.length === 0) return raw.events.length;
    const banned = new Set(bannedEventIds);
    return raw.events.filter((ev) => !banned.has(String(ev?.eventId ?? ""))).length;
  } catch {
    return 0;
  }
}

/** [2026-10-17 L1a] Keep a gzipped copy of the exact sidecar bytes the engine reads, plus its
 *  sha256, as `.tmp/fixtures/archive/sportybet_<date>.json.gz` / `.sha256`. The daily scrape
 *  overwrites `sportybet_today.json`, which made 10-13..10-15 unreplayable. Copies older than
 *  `keepDays` are pruned. Never throws: a failed archive is returned as `{ ok: false }` so the
 *  caller can log it, and never blocks the run.
 *
 *  [2026-10-21 P3] One slot per DATE inherited the very bug it was built to stop: the 10:00
 *  capture of a day was destroyed by any later run of the same day. On 2026-10-21 the 12:24
 *  re-run replaced the bytes `verify_2026-10-21.json` pinned (`28f9a2bb…`) with `3e9542ac…`,
 *  so three board revisions of one day left exactly one reproducible capture — none of the
 *  delivered ones. Two files are written now:
 *    - `sportybet_<date>.json.gz` / `.sha256` — newest capture of the date (unchanged name, so
 *      every existing replay/reader keeps working);
 *    - `sportybet_<date>_<UTCstamp>_<sha12>.json.gz` / `.sha256` — immutable per-run snapshot.
 *      The name carries the timestamp and a content prefix, so the exact bytes a run recorded
 *      in `inputs_<date>.json` (`sidecarSha256`) can always be found again by globbing. */
export function archiveSidecar(
  path: string,
  root: string,
  date: string,
  keepDays = 45,
  now: Date = new Date()
): { ok: true; gz: string; sha256: string; runGz: string } | { ok: false; reason: string } {
  try {
    const bytes = readFileSync(isAbsolute(path) ? path : join(root, path));
    const sha256 = createHash("sha256").update(bytes).digest("hex");
    const dir = join(root, ".tmp", "fixtures", "archive");
    mkdirSync(dir, { recursive: true });
    const gz = join(dir, `sportybet_${date}.json.gz`);
    writeFileSync(gz, gzipSync(bytes));
    writeFileSync(
      join(dir, `sportybet_${date}.sha256`),
      `${sha256}
`
    );
    const stamp = now
      .toISOString()
      .replace(/\.\d+Z$/, "Z")
      .replace(/[-:]/g, "");
    const runGz = join(dir, `sportybet_${date}_${stamp}_${sha256.slice(0, 12)}.json.gz`);
    writeFileSync(runGz, gzipSync(bytes));
    writeFileSync(
      join(dir, `sportybet_${date}_${stamp}_${sha256.slice(0, 12)}.sha256`),
      `${sha256}\n`
    );
    const cutoff = Date.parse(`${date}T00:00:00Z`) - keepDays * 86_400_000;
    for (const f of readdirSync(dir)) {
      const m = /^sportybet_(\d{4}-\d{2}-\d{2})(?:_.*)?\.(json\.gz|sha256)$/.exec(f);
      if (m && Date.parse(`${m[1]}T00:00:00Z`) < cutoff) unlinkSync(join(dir, f));
    }
    return { ok: true, gz, sha256, runGz };
  } catch (e) {
    return { ok: false, reason: e instanceof Error ? e.message : String(e) };
  }
}

/** [2026-10-04 F] The event ids the TS adapter treats as banned
 *  (`oracleBetMarketSlate.ts`: the event's own flag OR the daily list), so the
 *  Python engine drops exactly the fixtures TS drops. */
export function engineBannedEventIds(
  events: ReadonlyArray<{ eventId?: string | number | null; banned?: boolean }>,
  isBanned: (eventId: string) => boolean
): string[] {
  const out: string[] = [];
  for (const e of events) {
    if (e.eventId == null || e.eventId === "") continue;
    const id = String(e.eventId);
    if (e.banned === true || isBanned(id)) out.push(id);
  }
  return out;
}

/** The row shape TS hands over. Deliberately loose on the news / platform
 *  payloads (those are the scraper's schema, not the contract's) and strict on
 *  the fields Python prices against. */
export interface EngineInputsArgs {
  date: string;
  sidecarPath: string;
  nowUtc: Date;
  webGateBlocked: boolean;
  calibrationFactor?: number;
  strongBar?: { overallGt: number; probGt: number };
  bannedEventIds?: Iterable<string>;
  newsByTeam?: Map<string, unknown[]>;
  platformByFixture?: Map<string, unknown[]>;
  consensusByEvent?: Map<string, { home?: number; draw?: number; away?: number }>;
  lakeBaselines?: Record<string, number>;
  sidecarSha256?: string;
  ledgerN?: number;
}

/** Where the Python engine's inputs and slate live. Derived from the artifact
 *  root rather than hard-coded, so a replay (TMP = `.tmp/replay/<date>`) is
 *  hermetic and cannot read the live run's files. */
export function engineOutDir(tmpRoot: string): string {
  return join(tmpRoot, "oracle_engine");
}

export function engineInputsPath(tmpRoot: string, date: string): string {
  return join(engineOutDir(tmpRoot), `inputs_${date}.json`);
}

export function engineSlatePath(tmpRoot: string, date: string): string {
  return join(engineOutDir(tmpRoot), `slate_${date}.json`);
}

/** [2026-10-03 P0] Write the inputs file. Best-effort BY CONTRACT: it returns
 *  the path on success and null on any failure, because the flag that consumes
 *  it is not live until P8 — a P0 write error must never break a live board. */
export function writeEngineInputs(tmpRoot: string, inputs: EngineInputsFile): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(inputs.date)) return null;
  try {
    const dir = engineOutDir(tmpRoot);
    mkdirSync(dir, { recursive: true });
    const p = engineInputsPath(tmpRoot, inputs.date);
    writeFileSync(p, `${JSON.stringify(inputs, null, 2)}\n`, "utf8");
    return p;
  } catch {
    return null;
  }
}

/** [2026-10-04 P8] Env override for how long the pipeline waits on the Python
 *  engine. The facade's shadow mode WAITS for Python (so the diff summary lands
 *  on the result), so an unbounded default would stall the morning run. */
export const ENGINE_TIMEOUT_ENV = "ORACLE_ENGINE_TIMEOUT_MS";
/** Shadow waits at most 5 min; python mode (Python decides, analyst may run)
 *  keeps the facade's 15 min floor. */
export const ENGINE_SHADOW_TIMEOUT_MS = 5 * 60_000;
export const ENGINE_PYTHON_TIMEOUT_MS = 15 * 60_000;
/** [2026-10-25] A FIXED python ceiling was the whole incident: the 2026-10-25
 *  card was 819 fixtures, the engine was killed at exactly 900_000ms (15:00.000),
 *  `python_engine_status` recorded `ok:false`, no slate was written and the day
 *  shipped nothing. The engine's cost grows with the card, so the budget does
 *  too: 2.5s per fixture, floored at the old 15 min and capped at 45 min. That
 *  is deliberately generous — an engine that finishes in 12 minutes never
 *  notices it, and an engine that needs 25 does not get killed mid-board.
 *  `ORACLE_ENGINE_TIMEOUT_MS` still wins over all of this. */
export const ENGINE_MS_PER_FIXTURE = 2_500;
export const ENGINE_PYTHON_TIMEOUT_CEILING_MS = 45 * 60_000;

/** `ORACLE_ENGINE_TIMEOUT_MS` (positive finite ms) wins; else 5 min for
 *  shadow/ts, and for python a floor of 15 min scaled by the card size
 *  (`fixtureCount`), capped at 45 min. An unknown/zero count keeps the floor. */
export function resolveEngineTimeoutMs(
  env: NodeJS.ProcessEnv,
  mode: EngineMode,
  fixtureCount?: number
): number {
  const raw = env[ENGINE_TIMEOUT_ENV];
  if (raw != null && raw.trim() !== "") {
    const n = Number(raw);
    if (Number.isFinite(n) && n > 0) return Math.floor(n);
  }
  if (mode !== "python" && mode !== "hfpts") return ENGINE_SHADOW_TIMEOUT_MS;
  const fixtures =
    typeof fixtureCount === "number" && Number.isFinite(fixtureCount)
      ? Math.floor(fixtureCount)
      : 0;
  if (fixtures <= 0) return ENGINE_PYTHON_TIMEOUT_MS;
  return Math.min(
    ENGINE_PYTHON_TIMEOUT_CEILING_MS,
    Math.max(ENGINE_PYTHON_TIMEOUT_MS, fixtures * ENGINE_MS_PER_FIXTURE)
  );
}
