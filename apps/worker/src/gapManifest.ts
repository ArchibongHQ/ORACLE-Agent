/** The engine gap manifest — the ONE handoff from "what the board lacked" to
 *  "what the next gap-fill targets".
 *
 *  WHY THIS FILE EXISTS (2026-10-23, F-04-class defect proven on disk)
 *  `.tmp/oracle_engine/slate_2026-10-23.json` carries a **285-entry**
 *  `gapManifest` (newsIntel ×281, h2h ×54, xg ×5, form ×5). The worker's
 *  `oracleGapManifest` heartbeat for the same day said
 *  `{fixturesWithGaps: 0, tally: {}}`, so `runStatsGapFill` logged
 *  "0 fixture(s) with gaps" and its targeted pass never fired.
 *
 *  Root cause: the heartbeat was written from `deliverOracleBetCandidates`'s
 *  DISPLAY read of the board (`runDisplaySlate`, D20a — the TS engine no longer
 *  decides anything), which ran at 06:51:42Z while the real board was written at
 *  07:55:42 WAT. With no board on disk yet, `loadPythonSlateFromDisk` returns
 *  `engineFailureSlate(...)`: `viableCount: 0`, no `gapManifest`, and noBetCause
 *  `"ENGINE_FAILURE ..."`. The old block did `slate.slate.gapManifest ?? []` and
 *  dutifully persisted that emptiness OVER the last real manifest.
 *
 *  So the defect is not "reads a file nobody writes" — the file is written, and
 *  correctly. It is "a failed read is persisted as a finding". Two rules fix it,
 *  and both live here so the two writers cannot drift apart:
 *    1. A slate that says it failed (`engineFailure`, or an `ENGINE_FAILURE`
 *       noBetCause) is NOT a board: persist nothing, so yesterday's/this
 *       morning's real manifest is never clobbered by a failed read.
 *    2. The authoritative writer is the REPORT path, immediately after
 *       `runTop39Pipeline` wrote the board it is about to ship. The display read
 *       stays a secondary writer for the case where a valid board is already on
 *       disk.
 *  Note the contract: `report.build_gap_manifest` (Python) and its TS twin cover
 *  exactly xg / form / h2h / venueSplit / newsIntel — the inputs the ENGINE
 *  scores with. `injuries`, `goalMinutes` and `referee` are NOT part of it; their
 *  absence is `gapfill_daily.py`'s job, reported by `enrich-granular` and the
 *  gap-fill heartbeat, not by this manifest. Reading a 0-gap manifest as
 *  "everything is complete" was the mistake — it means "complete for scoring",
 *  nothing more. */

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { ROOT } from "./workerContext.js";
import { writeHeartbeat } from "./workerUtils.js";

export interface GapEntry {
  key: string;
  fixture: string;
  missing: string[];
}

export interface GapManifestHeartbeat {
  date: string;
  /** Where this manifest was read from: "report-pipeline" | "display-slate". */
  source: string;
  fixturesWithGaps: number;
  gaps: GapEntry[];
  tally: Record<string, number>;
}

/** The engine's own board artifact for `date` (schema in contract/). */
export function engineSlatePath(date: string): string {
  return join(ROOT, ".tmp", "oracle_engine", `slate_${date}.json`);
}

/** The engine's slate file parsed, or null when absent/unreadable. */
export function readEngineSlate(date: string): unknown | null {
  try {
    return JSON.parse(readFileSync(engineSlatePath(date), "utf8"));
  } catch {
    return null;
  }
}

/** Compute the heartbeat payload from a slate. Returns null when the slate is
 *  not a real board (see rule 1 above) — callers must then persist NOTHING. */
export function gapManifestFromSlate(
  slate: unknown,
  date: string,
  source: string
): GapManifestHeartbeat | null {
  if (!slate || typeof slate !== "object" || Array.isArray(slate)) return null;
  const s = slate as Record<string, unknown>;
  if (s.engineFailure) return null;
  if (typeof s.noBetCause === "string" && s.noBetCause.startsWith("ENGINE_FAILURE")) return null;
  const raw = s.gapManifest;
  // A real board always carries the key (contract/slate.schema.json). Absent =
  // an older/partial artifact, not a zero-gap board.
  if (!Array.isArray(raw)) return null;
  const gaps: GapEntry[] = [];
  for (const g of raw) {
    if (!g || typeof g !== "object") continue;
    const rec = g as Record<string, unknown>;
    const missing = Array.isArray(rec.missing)
      ? rec.missing.filter((m): m is string => typeof m === "string" && m.length > 0)
      : [];
    if (missing.length === 0) continue;
    gaps.push({
      key: typeof rec.key === "string" ? rec.key : "",
      fixture: typeof rec.fixture === "string" ? rec.fixture : "",
      missing,
    });
  }
  const tally: Record<string, number> = {};
  for (const g of gaps) for (const m of g.missing) tally[m] = (tally[m] ?? 0) + 1;
  return { date, source, fixturesWithGaps: gaps.length, gaps, tally };
}

/** Write the heartbeat the next gap-fill reads. Returns false when there was
 *  nothing trustworthy to persist (and says why). Never throws. */
export function persistGapManifest(
  manifest: GapManifestHeartbeat | null,
  opts: { reason?: string } = {}
): boolean {
  if (!manifest) {
    process.stdout.write(
      `[gap-manifest] not persisted — ${opts.reason ?? "no valid board to read a manifest from"}\n`
    );
    return false;
  }
  writeHeartbeat("oracleGapManifest", { ...manifest } as unknown as Record<string, unknown>);
  const summary =
    Object.entries(manifest.tally)
      .sort((a, b) => b[1] - a[1])
      .map(([k, v]) => `${k}×${v}`)
      .join(", ") || "none";
  process.stdout.write(
    `[gap-manifest] ${manifest.date} (${manifest.source}): ${manifest.fixturesWithGaps} ` +
      `fixture(s) with missing inputs (${summary})\n`
  );
  return true;
}

/** Convenience: read the engine board for `date` and persist its manifest. */
export function persistGapManifestFromBoard(date: string, source: string): boolean {
  const slate = readEngineSlate(date);
  if (slate === null) {
    return persistGapManifest(null, {
      reason: `no readable engine slate at ${engineSlatePath(date)}`,
    });
  }
  return persistGapManifest(gapManifestFromSlate(slate, date, source));
}
