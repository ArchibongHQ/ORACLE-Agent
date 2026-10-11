/** [2026-10-09] Cross-process advisory lock for the two heavy worker jobs.
 *
 * WHY: `acquireChain.ts`'s `trackAcquireJob` and `dailyAcquisition.ts`'s
 * `fixtureReportInFlight` are both IN-PROCESS module state, so they only ever
 * dedupe work inside one Node process. The daily pipeline is actually driven
 * by two processes — the OracleWorker daemon's cron and the SYSTEM-task
 * `oracle_watchdog.ps1` catch-up (`node dist --run-acquire-and-report`) — and
 * on 2026-10-09 both ran at once: the catch-up's python-less TS board
 * overwrote the worker's full python board while the worker's own report was
 * still rendering it (`.tmp/top39_final_2026-10-09.json` rewritten at 09:30,
 * 10:01, 10:06, 10:11 …). The heartbeat's delivered-guard protects the
 * single-HTML law but protects NOTHING about the board artifact itself.
 *
 * HOW: an atomic `wx` create of `.tmp/oracle_<name>.lock` holding
 * `{pid, name, startedAt}`. A holder whose pid is dead or whose lease is past
 * `RUN_LOCK_TTL_MS` is considered gone and the lock is stolen — so a crash
 * can never permanently wedge the day's pipeline. Nested acquisition from the
 * SAME process is allowed (the acquire job's `onAcquired` callback fires the
 * report while acquire still holds its own lock) and is refcounted, so the
 * file survives until the outermost holder releases.
 *
 * FAIL-OPEN by design: if the lock cannot be created or read for any reason
 * OTHER than a live foreign holder, we proceed and log. Skipping real work
 * because a lock file misbehaved is strictly worse than the double-run this
 * exists to prevent — the delivered-guard and the in-process lease still
 * stand behind it. Two separate names (`acquire`, `report`) are used so a
 * long scrape can never delay delivery: the report only contends with another
 * report. */

import {
  closeSync,
  existsSync,
  mkdirSync,
  openSync,
  readFileSync,
  renameSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { dirname, join } from "node:path";

/** Longer than the worst legitimate run (the acquire ladder's ceiling:
 *  scrape 40 + enrich top-up 15 + news 25 + cloud sync 5 ≈ 85 min) — past
 *  this the holder is treated as gone even if its pid is still alive. Kept in
 *  step with `$RunLockTtlMinutes` in tools/oracle_watchdog.ps1, which decides
 *  the same question on the other side (pinned by runLock.test.ts). */
export const RUN_LOCK_TTL_MS = 90 * 60 * 1000;

export interface RunLockHandle {
  /** Lock name (`acquire` / `report`). */
  name: string;
  /** Absolute path of the lock file. */
  path: string;
  /** True when this process already held the lock — release is refcounted. */
  nested: boolean;
}

export type RunLockResult =
  | { ok: true; handle: RunLockHandle; note?: string }
  | { ok: false; reason: string };

interface LockFileShape {
  pid?: unknown;
  name?: unknown;
  startedAt?: unknown;
}

/** Path of the lock file for `name` under `<root>/.tmp`. */
export function runLockPath(root: string, name: string): string {
  return join(root, ".tmp", `oracle_${name}.lock`);
}

/** Is `pid` still a live process? A permission error means the process EXISTS
 *  (we merely cannot signal it), so only a genuine ESRCH counts as dead. */
function pidAlive(pid: number): boolean {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    return (err as NodeJS.ErrnoException)?.code === "EPERM";
  }
}

/** Read the lock file's holder, or null when it is unreadable/corrupt. */
function readHolder(path: string): { pid: number; startedAtMs: number } | null {
  try {
    const raw = JSON.parse(readFileSync(path, "utf8")) as LockFileShape;
    const pid = typeof raw.pid === "number" ? raw.pid : NaN;
    const startedAtMs = Date.parse(String(raw.startedAt ?? ""));
    if (!Number.isInteger(pid) || Number.isNaN(startedAtMs)) return null;
    return { pid, startedAtMs };
  } catch {
    return null;
  }
}

/** True when the file's holder is gone (dead pid, expired lease) or unreadable —
 *  i.e. safe to steal. Exported for tests and for the PowerShell-side check's
 *  documented semantics (oracle_watchdog.ps1 mirrors this rule). */
export function isStaleLock(path: string, nowMs: number = Date.now()): boolean {
  if (!existsSync(path)) return true;
  const holder = readHolder(path);
  if (!holder) return true;
  if (nowMs - holder.startedAtMs > RUN_LOCK_TTL_MS) return true;
  return !pidAlive(holder.pid);
}

const heldInProcess = new Map<string, number>();

/** Test-only seam: runs between reading the bytes judged stale and moving the
 *  file aside, so a test can substitute a live holder's lock and assert the
 *  losing thief stands down instead of deleting the winner's file. Never set
 *  outside tests. */
let beforeStealHook: (() => void) | null = null;

export function _setBeforeStealHook(fn: (() => void) | null): void {
  beforeStealHook = fn;
}

function createLock(path: string, name: string): void {
  mkdirSync(dirname(path), { recursive: true });
  const fd = openSync(path, "wx");
  try {
    writeFileSync(
      fd,
      JSON.stringify({ pid: process.pid, name, startedAt: new Date().toISOString() })
    );
  } finally {
    closeSync(fd);
  }
}

/** Try to take the `<root>/.tmp/oracle_<name>.lock` for THIS process.
 *
 *  Returns `ok:false` only when a LIVE foreign holder owns it — every other
 *  outcome proceeds (fail-open, logged in `note`). */
export function acquireRunLock(root: string, name: string): RunLockResult {
  const path = runLockPath(root, name);

  // Re-entrant for this process: refcount, never re-create the file.
  const nestedCount = heldInProcess.get(path);
  if (nestedCount != null) {
    heldInProcess.set(path, nestedCount + 1);
    return { ok: true, handle: { name, path, nested: true } };
  }

  const holder = (): { pid: number; startedAtMs: number } | null => readHolder(path);

  /** Live, unexpired foreign holder -> busy. Anything else (dead pid, expired
   *  lease, unreadable file) -> not held, so the caller steals. */
  const heldByLiveProcess = (): { pid: number; startedAtMs: number } | null => {
    const h = holder();
    if (!h) return null;
    if (!pidAlive(h.pid) || Date.now() - h.startedAtMs > RUN_LOCK_TTL_MS) return null;
    return h;
  };

  for (let attempt = 0; attempt < 2; attempt += 1) {
    try {
      createLock(path, name);
      heldInProcess.set(path, 1);
      return {
        ok: true,
        handle: { name, path, nested: false },
        ...(attempt === 1 ? { note: "stale lock stolen" } : {}),
      };
    } catch (err) {
      if ((err as NodeJS.ErrnoException)?.code !== "EEXIST") {
        // Cannot create (read-only dir, bad path, …) — proceed as if unlocked.
        return {
          ok: true,
          handle: { name, path, nested: false },
          note: `lock unavailable (${(err as Error).message}) — proceeding unlocked`,
        };
      }
    }
    // Somebody else's file: live holder -> busy, gone/unreadable holder ->
    // CAS-steal it and retry the atomic create once.
    const live = heldByLiveProcess();
    if (live) {
      const ageMin = Math.round((Date.now() - live.startedAtMs) / 60000);
      return { ok: false, reason: `${name} lock held by pid ${live.pid} (${ageMin}min old)` };
    }

    // CAS-style steal. `rename` is a single filesystem operation, so at most
    // one racer can move a GIVEN file aside, and comparing the moved file
    // against the bytes we judged stale catches the loser's case: the winner
    // has already replaced the lock, so the loser is now holding the winner's
    // FRESH file — that gets put back and the loser answers busy instead of
    // both processes running the pipeline. A bare rm+create has neither
    // property (the loser would delete the winner's lock), which is exactly
    // the double-run this module exists to prevent. A rollback that itself
    // loses (a third racer took the slot) leaves the file at the `.stale.*`
    // path — inert, never read by anything, and logged loudly below.
    let observed: string;
    try {
      observed = readFileSync(path, "utf8");
    } catch {
      continue; // vanished under us — retry the create
    }
    // Test seam sits HERE — between reading the bytes we judged stale and
    // moving the file — so a test can substitute a live holder's lock and
    // prove the loser stands down rather than deleting the winner's file.
    beforeStealHook?.();
    const staleTemp = `${path}.stale.${process.pid}`;
    try {
      renameSync(path, staleTemp);
    } catch {
      continue; // somebody else moved it first — retry the create
    }
    let moved: string | null = null;
    try {
      moved = readFileSync(staleTemp, "utf8");
    } catch {
      moved = null;
    }
    if (moved !== observed) {
      // Not the file we judged stale — someone replaced the lock between our
      // read and our rename. Restore their lock (never delete it) and stand
      // down: busy is the safe answer when we cannot prove the holder is gone.
      try {
        renameSync(staleTemp, path);
      } catch {
        process.stderr.write(
          `[runlock] WARN could not restore ${staleTemp} after a lost steal race\n`
        );
      }
      return { ok: false, reason: `${name} lock changed during steal — standing down` };
    }
    rmSync(staleTemp, { force: true });
  }
  return heldByLiveProcess()
    ? { ok: false, reason: `${name} lock held by another process` }
    : {
        ok: true,
        handle: { name, path, nested: false },
        note: "lock steal failed — proceeding unlocked",
      };
}

/** Release one acquisition. The file is deleted only by the OUTERMOST holder
 *  of this process, and only if it is still ours — a stolen lock belongs to
 *  whoever stole it. Never throws: a lock that cannot be released expires on
 *  its own via `RUN_LOCK_TTL_MS`. */
export function releaseRunLock(handle: RunLockHandle): void {
  const count = heldInProcess.get(handle.path);
  if (count == null) return;
  if (count > 1) {
    heldInProcess.set(handle.path, count - 1);
    return;
  }
  heldInProcess.delete(handle.path);
  try {
    const holder = readHolder(handle.path);
    if (holder && holder.pid === process.pid) rmSync(handle.path, { force: true });
  } catch {
    // Best effort — the TTL is the backstop.
  }
}

/** Test-only: forget this process's in-memory refcounts. */
export function _resetRunLocks(): void {
  heldInProcess.clear();
  beforeStealHook = null;
}
