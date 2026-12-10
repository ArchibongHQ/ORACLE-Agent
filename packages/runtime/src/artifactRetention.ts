/** [2026-12-05 storage clean-up] Bound the daily artifacts the pipeline leaves behind.
 *
 * On 2026-12-05 `.tmp` held 19 GB, and almost none of it was live state:
 *   - `top39_final_<date>.json` (+ `.prev`) at the `.tmp` root — ~5.5 GB, never pruned
 *     (only `reports/archive` had a retention rule);
 *   - `reports/` — 2.3 GB of HTML/HTML-split/workbook renders, one set per run;
 *   - `oracle_engine/` — 3.9 GB of `inputs_<date>.json`, `method_<date>.json` and
 *     engine outputs, one set per run;
 *   - `fixtures/archive/` — 1.3 GB of sidecar captures (now overwrite-only, see
 *     `archiveSidecar`).
 *
 * The daily board is the only artifact that must outlive its day (settlement reads
 * yesterday's card, `--resend` re-sends today's), so the default window is 3 days:
 * today, yesterday and the day before. Everything older is unreachable history.
 *
 * Mirrors `pruneBoardArchives` (same shape, same fail-open contract): never throws,
 * returns what it removed so a test — or the worker log — can assert on it. Only
 * files this pipeline writes are ever candidates; `.tmp/oracle-store` (the GBrain
 * ledger), `.tmp/learning`, `.tmp/models` and the heartbeat/ledger state files are
 * never touched. */
import { readdirSync, rmSync, statSync } from "node:fs";
import { join } from "node:path";

/** Default days of daily artifacts to keep (today included). */
export const ARTIFACT_KEEP_DAYS = 3;

export interface ArtifactRetentionResult {
  /** Board JSONs (+ `.prev`) removed from the `.tmp` root. */
  boards: number;
  /** Files removed under `.tmp/reports`. */
  reports: number;
  /** Files removed under `.tmp/oracle_engine`. */
  engine: number;
  /** Total bytes freed. */
  bytes: number;
}

const EMPTY: ArtifactRetentionResult = { boards: 0, reports: 0, engine: 0, bytes: 0 };

function keepDaysFromEnv(env: NodeJS.ProcessEnv): number {
  const raw = Number(env.ORACLE_ARTIFACT_KEEP_DAYS ?? String(ARTIFACT_KEEP_DAYS));
  return Number.isFinite(raw) && raw >= 1 ? Math.trunc(raw) : ARTIFACT_KEEP_DAYS;
}

/** Remove one file, counting it only when it is really gone. */
function drop(file: string, add: (bytes: number) => void): boolean {
  let size = 0;
  try {
    size = statSync(file).size;
  } catch {
    return false;
  }
  try {
    rmSync(file, { force: true });
    add(size);
    return true;
  } catch {
    return false;
  }
}

export function pruneDailyArtifacts(
  root: string,
  opts: {
    nowMs?: number;
    keepDays?: number;
    env?: NodeJS.ProcessEnv;
  } = {}
): ArtifactRetentionResult {
  const nowMs = opts.nowMs ?? Date.now();
  const keepDays = opts.keepDays ?? keepDaysFromEnv(opts.env ?? process.env);
  // Date-granularity window: today, yesterday, ... `keepDays` days in total. A
  // board written at 06:00 must survive its whole day, so the cut is UTC midnight
  // of the oldest kept day, never `now - keepDays` (which would drop yesterday's
  // card at 14:00 today).
  const dayMs = 86_400_000;
  const todayUtcMs = Math.floor(nowMs / dayMs) * dayMs;
  const cutoffMs = todayUtcMs - (keepDays - 1) * dayMs;
  const result: ArtifactRetentionResult = { ...EMPTY };
  const tmp = join(root, ".tmp");

  // 1. `top39_final_<date>.json` / `.prev` at the .tmp root. The date is in the
  //    name, so this is age-accurate even if a file was touched later.
  try {
    for (const name of readdirSync(tmp)) {
      const m = /^top39_final_(\d{4}-\d{2}-\d{2})\.json(\.prev)?$/.exec(name);
      if (!m) continue;
      if (Date.parse(`${m[1]}T00:00:00Z`) >= cutoffMs) continue;
      if (drop(join(tmp, name), (b) => (result.bytes += b))) result.boards++;
    }
  } catch {
    /* .tmp unreadable: skip the housekeeping, never fail the run */
  }

  // 2+3. Render and engine directories: everything is per-run scratch, so mtime is
  //      the right clock. Recursive, files only — no directory is removed.
  //      `reports/archive` is NOT scratch: it holds the one-per-board-date copies
  //      that `pruneBoardArchives` keeps for 14 days (settlement reads them), so it
  //      is skipped here rather than being cut to the shorter artifact window.
  const archiveDir = join(tmp, "reports", "archive");
  for (const [area, dir] of [
    ["reports", join(tmp, "reports")],
    ["engine", join(tmp, "oracle_engine")],
  ] as const) {
    const stack = [dir];
    while (stack.length) {
      const current = stack.pop() as string;
      let names: string[];
      try {
        names = readdirSync(current);
      } catch {
        continue;
      }
      for (const name of names) {
        const full = join(current, name);
        if (full === archiveDir) continue;
        let size = 0;
        let mtimeMs = 0;
        try {
          const st = statSync(full);
          if (st.isDirectory()) {
            stack.push(full);
            continue;
          }
          size = st.size;
          mtimeMs = st.mtimeMs;
        } catch {
          continue;
        }
        if (mtimeMs >= cutoffMs) continue;
        result.bytes += size;
        if (drop(full, () => undefined)) result[area]++;
      }
    }
  }

  return result;
}
