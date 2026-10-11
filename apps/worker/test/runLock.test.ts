/** [2026-10-09] Unit tests for the cross-process run lock (runLock.ts) — the
 *  guard that stops the OracleWorker daemon and the watchdog catch-up process
 *  from running the acquire job / the report pipeline at the same time (the
 *  2026-10-09 board-clobber incident). */
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  _resetRunLocks,
  _setBeforeStealHook,
  acquireRunLock,
  isStaleLock,
  RUN_LOCK_TTL_MS,
  releaseRunLock,
  runLockPath,
} from "../src/runLock.js";

/** Repo root: apps/worker/test -> apps/worker -> apps -> repo. */
const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");

let root: string;

/** A pid that is genuinely dead: spawn a trivial process, use its pid after it
 *  exits (a made-up pid could always collide with a real one). */
function deadPid(): number {
  const res = spawnSync(process.execPath, ["-e", ""], { windowsHide: true });
  expect(res.pid).toBeGreaterThan(0);
  return res.pid;
}

function writeForeignLock(name: string, pid: number, startedAtMs: number): string {
  const path = runLockPath(root, name);
  mkdirSync(join(root, ".tmp"), { recursive: true });
  writeFileSync(
    path,
    JSON.stringify({ pid, name, startedAt: new Date(startedAtMs).toISOString() })
  );
  return path;
}

beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "oracle-runlock-"));
  _resetRunLocks();
});

afterEach(() => {
  _resetRunLocks();
  rmSync(root, { recursive: true, force: true });
});

describe("runLock — acquireRunLock", () => {
  it("takes a free lock and writes the holder file", () => {
    const res = acquireRunLock(root, "report");
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    const path = runLockPath(root, "report");
    expect(isStaleLock(path)).toBe(false);
    expect(res.handle.path).toBe(path);
    expect(res.handle.nested).toBe(false);
  });

  it("is re-entrant within one process and only frees on the outermost release", () => {
    const outer = acquireRunLock(root, "report");
    expect(outer.ok).toBe(true);
    if (!outer.ok) return;
    const inner = acquireRunLock(root, "report");
    expect(inner.ok).toBe(true);
    if (!inner.ok) return;
    expect(inner.handle.nested).toBe(true);

    releaseRunLock(inner.handle);
    // Outermost holder still owns it — deleting here is exactly the bug that
    // would let a second process in mid-run.
    expect(isStaleLock(outer.handle.path)).toBe(false);
    releaseRunLock(outer.handle);
    expect(isStaleLock(outer.handle.path)).toBe(true);
  });

  it("refuses a lock held by a live foreign holder and names the holder", () => {
    // Our own pid is used as the stand-in for "some other live process": it is
    // provably alive, and the file was NOT written through the API, so the
    // re-entrancy map cannot let us in.
    writeForeignLock("report", process.pid, Date.now());
    const res = acquireRunLock(root, "report");
    expect(res.ok).toBe(false);
    if (res.ok) return;
    expect(res.reason).toContain("held by pid");
    expect(res.reason).toContain("report lock");
  });

  it("steals a lock whose holder process is dead", () => {
    writeForeignLock("report", deadPid(), Date.now());
    const res = acquireRunLock(root, "report");
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    expect(res.note).toBe("stale lock stolen");
  });

  it("steals a lock whose lease has expired", () => {
    writeForeignLock("report", process.pid, Date.now() - RUN_LOCK_TTL_MS - 60_000);
    const res = acquireRunLock(root, "report");
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    expect(res.note).toBe("stale lock stolen");
  });

  it("steals an unreadable lock file", () => {
    const path = runLockPath(root, "report");
    mkdirSync(join(root, ".tmp"), { recursive: true });
    writeFileSync(path, "{not json");
    expect(isStaleLock(path)).toBe(true);
    const res = acquireRunLock(root, "report");
    expect(res.ok).toBe(true);
  });

  it("keeps the two job locks independent (a slow acquire cannot block the report)", () => {
    writeForeignLock("acquire", process.pid, Date.now());
    const res = acquireRunLock(root, "report");
    expect(res.ok).toBe(true);
  });

  it("fails open when the lock file cannot be created at all", () => {
    // A FILE where the .tmp directory should be: mkdir must fail, and the
    // pipeline must proceed unlocked rather than skip the day's work.
    const blocker = join(root, "blocker");
    writeFileSync(blocker, "not a directory");
    const res = acquireRunLock(join(blocker, "nested"), "report");
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    expect(res.note).toContain("proceeding unlocked");
  });

  it("release is a no-op for a handle this process never acquired", () => {
    const path = runLockPath(root, "report");
    writeForeignLock("report", process.pid, Date.now());
    // Must not delete another process's lock.
    releaseRunLock({ name: "report", path, nested: false });
    expect(isStaleLock(path)).toBe(false);
  });
});

describe("runLock — isStaleLock", () => {
  it("treats a missing file as free", () => {
    expect(isStaleLock(runLockPath(root, "report"))).toBe(true);
  });

  it("treats our own live pid as held", () => {
    const path = writeForeignLock("report", process.pid, Date.now());
    expect(isStaleLock(path)).toBe(false);
  });

  it("treats a malformed pid or a missing start time as free (stealable)", () => {
    mkdirSync(join(root, ".tmp"), { recursive: true });
    for (const [label, body] of [
      ["pid 0", { pid: 0, startedAt: new Date().toISOString() }],
      ["pid negative", { pid: -7, startedAt: new Date().toISOString() }],
      ["pid non-integer", { pid: 12.5, startedAt: new Date().toISOString() }],
      ["pid string", { pid: "1234", startedAt: new Date().toISOString() }],
      ["no startedAt", { pid: process.pid }],
    ] as const) {
      const path = runLockPath(root, "report");
      writeFileSync(path, JSON.stringify(body));
      expect(isStaleLock(path), label).toBe(true);
    }
  });
});

describe("runLock — CAS steal", () => {
  it("a stolen lock belongs to the thief and is released by it", () => {
    writeForeignLock("report", deadPid(), Date.now());
    const res = acquireRunLock(root, "report");
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    expect(res.note).toBe("stale lock stolen");
    expect(isStaleLock(res.handle.path)).toBe(false);
    releaseRunLock(res.handle);
    expect(isStaleLock(res.handle.path)).toBe(true);
  });

  it("stands down instead of deleting a lock that changed under the steal", () => {
    // Simulate the loser of a steal race: between judging the file stale and
    // moving it aside, the winner has already installed its own live lock.
    const path = writeForeignLock("report", deadPid(), Date.now());
    _setBeforeStealHook(() => {
      writeForeignLock("report", process.pid, Date.now());
    });
    const res = acquireRunLock(root, "report");
    expect(res.ok).toBe(false);
    if (res.ok) return;
    expect(res.reason).toContain("standing down");
    // The winner's lock is intact, not deleted by the loser.
    expect(isStaleLock(path)).toBe(false);
    expect(readFileSync(path, "utf8")).toContain(String(process.pid));
  });
});

describe("runLock — watchdog TTL parity", () => {
  it("RUN_LOCK_TTL_MS matches $RunLockTtlMinutes in oracle_watchdog.ps1", () => {
    // The two sides answer "is this lock stale?" independently; if their TTLs
    // drift apart the daemon and the watchdog start disagreeing about a live
    // run. Same source-pinning idea as tallyVocabularyParity.test.ts.
    const ps1 = readFileSync(join(ROOT, "tools", "oracle_watchdog.ps1"), "utf8");
    const m = /\$RunLockTtlMinutes\s*=\s*(\d+)/.exec(ps1);
    expect(m, "$RunLockTtlMinutes not found in oracle_watchdog.ps1").not.toBeNull();
    expect(Number(m?.[1])).toBe(RUN_LOCK_TTL_MS / 60000);
  });
});
