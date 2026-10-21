/** Build-freshness watchdog — unit tests for checkBuildFreshness /
 *  diagnoseBuildFreshness. Two modes under test:
 *
 *   - content mode (a `<pkg>/dist/.build-stamp.json` exists): dist + src content
 *     hashes decide FRESH / STALE / CACHE_REPLAY — the 2026-10-21 regression
 *     where turbo replayed cached dist output with its ORIGINAL mtimes and a
 *     perfectly fresh build read as STALE.
 *   - legacy mode (no stamp): the git-commit-time vs dist-mtime comparison and
 *     its mtime fallback, unchanged.
 *
 * Uses a disposable fake repoRoot (packages/<name>/{src,dist}) so this never
 * touches the real repo's build output. node:child_process is mocked
 * (dataHealthLine.test.ts convention) — the default implementation throws,
 * simulating "no git", so the legacy tests below exercise the mtime fallback and
 * git-mode tests override the mock per-test. Mirrors catalogOverlay.test.ts's
 * mkdtemp + afterEach cleanup convention. */
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  utimesSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ execFileSync: vi.fn() }));
vi.mock("node:child_process", () => ({ execFileSync: mocks.execFileSync }));

import {
  checkBuildFreshness,
  diagnoseBuildFreshness,
  getStaleBuildNote,
  setStaleBuildNote,
  writeBuildStamp,
} from "../src/buildFreshness.js";

let repoRoot: string;

beforeEach(() => {
  repoRoot = mkdtempSync(join(tmpdir(), "oracle-build-freshness-"));
  mocks.execFileSync.mockReset();
  mocks.execFileSync.mockImplementation(() => {
    throw new Error("git: command not found");
  });
});

afterEach(() => {
  rmSync(repoRoot, { recursive: true, force: true });
});

/** Writes a file and stamps its mtime explicitly — Windows/CI filesystems can
 *  have coarse mtime resolution, so tests set times far enough apart
 *  (well beyond the 60s stale threshold) to be unambiguous either way. */
function writeAt(path: string, atSecondsFromEpoch: number): void {
  mkdirSync(join(path, ".."), { recursive: true });
  writeFileSync(path, "x");
  const t = new Date(atSecondsFromEpoch * 1000);
  utimesSync(path, t, t);
}

/** Rewrites only a file's mtime — the shape a turbo cache replay produces
 *  (fresh content, original archive timestamps) and what a `git pull` does. */
function touchAt(path: string, atSecondsFromEpoch: number): void {
  const t = new Date(atSecondsFromEpoch * 1000);
  utimesSync(path, t, t);
}

function stampFor(distDir: string): string {
  return join(distDir, ".build-stamp.json");
}

function makePackage(
  group: "packages" | "apps",
  name: string,
  opts: {
    pkgName?: string;
    srcAtSec?: number;
    distAtSec?: number;
    skipSrc?: boolean;
    skipDist?: boolean;
  } = {}
): void {
  const pkgRoot = join(repoRoot, group, name);
  mkdirSync(pkgRoot, { recursive: true });
  writeFileSync(
    join(pkgRoot, "package.json"),
    JSON.stringify({ name: opts.pkgName ?? `@oracle/${name}` })
  );
  if (!opts.skipSrc) writeAt(join(pkgRoot, "src", "index.ts"), opts.srcAtSec ?? 1_000_000);
  if (!opts.skipDist) writeAt(join(pkgRoot, "dist", "index.js"), opts.distAtSec ?? 1_000_000);
}

describe("checkBuildFreshness", () => {
  it("returns no warnings when dist is newer than src", () => {
    makePackage("packages", "engine", { srcAtSec: 1_000_000, distAtSec: 1_000_500 });
    expect(checkBuildFreshness(repoRoot)).toEqual([]);
  });

  it("returns no warnings when src is newer than dist but within the 60s threshold", () => {
    makePackage("packages", "engine", { srcAtSec: 1_000_030, distAtSec: 1_000_000 });
    expect(checkBuildFreshness(repoRoot)).toEqual([]);
  });

  it("flags a package whose src is newer than dist by more than 60s, using package.json's name", () => {
    makePackage("packages", "engine", {
      pkgName: "@oracle/engine",
      srcAtSec: 1_000_000 + 4200,
      distAtSec: 1_000_000,
    });
    const warnings = checkBuildFreshness(repoRoot);
    expect(warnings).toHaveLength(1);
    expect(warnings[0]).toBe("@oracle/engine dist STALE (src > dist by 4200s)");
  });

  it("skips a package missing src/ or dist/", () => {
    makePackage("packages", "no-dist", { skipDist: true });
    makePackage("packages", "no-src", { skipSrc: true });
    expect(checkBuildFreshness(repoRoot)).toEqual([]);
  });

  it("scans both packages/* and apps/*, flagging multiple stale packages", () => {
    makePackage("packages", "engine", {
      pkgName: "@oracle/engine",
      srcAtSec: 2_000_100,
      distAtSec: 2_000_000,
    });
    makePackage("apps", "worker", {
      pkgName: "@oracle/worker",
      srcAtSec: 3_000_200,
      distAtSec: 3_000_000,
    });
    const warnings = checkBuildFreshness(repoRoot);
    expect(warnings.sort()).toEqual(
      [
        "@oracle/engine dist STALE (src > dist by 100s)",
        "@oracle/worker dist STALE (src > dist by 200s)",
      ].sort()
    );
  });

  it("never throws and returns [] when packages/ and apps/ don't exist", () => {
    const empty = mkdtempSync(join(tmpdir(), "oracle-build-freshness-empty-"));
    try {
      expect(() => checkBuildFreshness(empty)).not.toThrow();
      expect(checkBuildFreshness(empty)).toEqual([]);
    } finally {
      rmSync(empty, { recursive: true, force: true });
    }
  });

  it("never throws given a nonexistent repoRoot entirely", () => {
    expect(() => checkBuildFreshness(join(repoRoot, "does-not-exist"))).not.toThrow();
    expect(checkBuildFreshness(join(repoRoot, "does-not-exist"))).toEqual([]);
  });
});

describe("checkBuildFreshness — git commit-time mode", () => {
  it("REGRESSION: no warning when the last src commit predates dist, even though src mtimes are newer (post-git-pull shape)", () => {
    // git pull rewrote src mtimes to "now" (10000s past dist) but the last
    // commit touching src predates the dist build — the build is current.
    makePackage("packages", "engine", { srcAtSec: 1_010_000, distAtSec: 1_000_000 });
    mocks.execFileSync.mockReturnValue(Buffer.from("999000\n"));
    expect(checkBuildFreshness(repoRoot)).toEqual([]);
  });

  it("flags when the last src commit is newer than dist by more than 60s, ignoring src mtimes", () => {
    // src mtimes equal dist (would be fresh under the old check) — but the
    // last commit touching src postdates the dist build by 4200s.
    makePackage("packages", "engine", {
      pkgName: "@oracle/engine",
      srcAtSec: 1_000_000,
      distAtSec: 1_000_000,
    });
    mocks.execFileSync.mockReturnValue(Buffer.from("1004200\n"));
    expect(checkBuildFreshness(repoRoot)).toEqual([
      "@oracle/engine dist STALE (src > dist by 4200s)",
    ]);
  });

  it("asks git for the package's forward-slash src pathspec with repoRoot as cwd", () => {
    makePackage("packages", "engine", {});
    mocks.execFileSync.mockReturnValue(Buffer.from("999000\n"));
    checkBuildFreshness(repoRoot);
    expect(mocks.execFileSync).toHaveBeenCalledWith(
      "git",
      ["log", "-1", "--format=%ct", "--", "packages/engine/src"],
      expect.objectContaining({ cwd: repoRoot })
    );
  });

  it("falls back to the mtime comparison when git output is empty (no commit history)", () => {
    makePackage("packages", "engine", {
      pkgName: "@oracle/engine",
      srcAtSec: 1_004_200,
      distAtSec: 1_000_000,
    });
    mocks.execFileSync.mockReturnValue(Buffer.from("\n"));
    expect(checkBuildFreshness(repoRoot)).toEqual([
      "@oracle/engine dist STALE (src > dist by 4200s)",
    ]);
  });

  it("warns about the fallback exactly once per scan, no matter how many packages", () => {
    makePackage("packages", "engine", {});
    makePackage("apps", "worker", {});
    // [2026-09-26 lint fix] buildFreshness.ts writes the fallback notice via
    // process.stderr.write, not console.warn (biome noConsole) — spy the
    // stream the code actually uses.
    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      checkBuildFreshness(repoRoot); // default mock throws → fallback for both packages
      const fallbackWarns = errSpy.mock.calls.filter((c) =>
        String(c[0]).includes("falling back to mtime")
      );
      expect(fallbackWarns).toHaveLength(1);
    } finally {
      errSpy.mockRestore();
    }
  });
});

describe("checkBuildFreshness — content-based build stamp", () => {
  /** Writes the stamp for the fake workspace, i.e. what a build step does. */
  function stampEngine(): string[] {
    return writeBuildStamp(repoRoot);
  }

  it("REGRESSION 2026-10-21: content matches + old dist mtime => CACHE_REPLAY, never STALE", () => {
    makePackage("packages", "engine", {
      pkgName: "@oracle/engine",
      srcAtSec: 1_010_000, // checkout-time src mtime, 10000s "newer"
      distAtSec: 1_000_000,
    });
    expect(stampEngine()).toEqual(["packages/engine/dist/.build-stamp.json"]);
    // turbo replay shape: identical bytes, original archive mtimes, so src mtimes
    // look 10000s newer than dist — the old mtime-only check called this STALE.
    touchAt(join(repoRoot, "packages", "engine", "dist", "index.js"), 1_000_000);
    touchAt(join(repoRoot, "packages", "engine", "src", "index.ts"), 1_010_000);

    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      // No warning string at all => index.ts raises no alert, no Telegram note.
      expect(checkBuildFreshness(repoRoot)).toEqual([]);
      const lines = errSpy.mock.calls.map((c) => String(c[0]));
      expect(lines.filter((line) => line.includes("CACHE_REPLAY"))).toHaveLength(1);
      expect(lines.filter((line) => line.includes("WARN") || line.includes("STALE"))).toEqual([]);
      expect(lines.filter((line) => line.includes("not stale"))).toHaveLength(1);
    } finally {
      errSpy.mockRestore();
    }

    const [diagnosis] = diagnoseBuildFreshness(repoRoot);
    expect(diagnosis.verdict).toBe("CACHE_REPLAY");
    expect(diagnosis.level).toBe("INFO");
    expect(diagnosis.evidence).toBe("stamp");
    expect(diagnosis.detail).toContain("10000s");
    expect(diagnosis.detail).toContain("turbo cache restore, not stale");
  });

  it("dist content differs from the stamp => STALE, even when the mtimes look fresh", () => {
    makePackage("packages", "engine", {
      pkgName: "@oracle/engine",
      srcAtSec: 1_000_000,
      distAtSec: 1_000_000,
    });
    stampEngine();
    // Different bytes now, and dist's mtime is NEWER than src's — the mtime
    // comparison alone would have called this fresh.
    writeFileSync(join(repoRoot, "packages", "engine", "dist", "index.js"), "y");
    touchAt(join(repoRoot, "packages", "engine", "dist", "index.js"), 1_010_000);

    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      expect(checkBuildFreshness(repoRoot)).toEqual([
        "@oracle/engine dist STALE (dist content differs from build stamp: index.js modified)",
      ]);
      const replays = errSpy.mock.calls
        .map((c) => String(c[0]))
        .filter((line) => line.includes("CACHE_REPLAY"));
      expect(replays).toEqual([]);
    } finally {
      errSpy.mockRestore();
    }

    const [diagnosis] = diagnoseBuildFreshness(repoRoot);
    expect(diagnosis.verdict).toBe("STALE");
    expect(diagnosis.level).toBe("WARN");
    expect(diagnosis.evidence).toBe("stamp");
  });

  it("src content changed since the stamp => STALE (rebuild needed)", () => {
    makePackage("packages", "engine", {
      pkgName: "@oracle/engine",
      srcAtSec: 1_010_000,
      distAtSec: 1_010_000,
    });
    stampEngine();
    writeFileSync(join(repoRoot, "packages", "engine", "src", "index.ts"), "changed");

    expect(checkBuildFreshness(repoRoot)).toEqual([
      "@oracle/engine dist STALE (src content changed since the build stamp was written)",
    ]);
    expect(diagnoseBuildFreshness(repoRoot)[0].evidence).toBe("stamp");
  });
});

describe("getStaleBuildNote/setStaleBuildNote", () => {
  afterEach(() => {
    setStaleBuildNote(undefined); // reset module-level stash between tests
  });

  it("returns undefined before anything is stashed", () => {
    expect(getStaleBuildNote()).toBeUndefined();
  });

  it("returns exactly what was set", () => {
    setStaleBuildNote("⚠️ build freshness: @oracle/engine dist STALE (src > dist by 4200s)");
    expect(getStaleBuildNote()).toBe(
      "⚠️ build freshness: @oracle/engine dist STALE (src > dist by 4200s)"
    );
  });
});

describe("checkBuildFreshness — build stamp, edge cases", () => {
  it("an extra file in dist/ => STALE, and the message names it", () => {
    makePackage("packages", "engine", { pkgName: "@oracle/engine" });
    writeBuildStamp(repoRoot);
    writeAt(join(repoRoot, "packages", "engine", "dist", "stray.js"), 1_000_000);

    expect(checkBuildFreshness(repoRoot)).toEqual([
      "@oracle/engine dist STALE (dist content differs from build stamp: stray.js added)",
    ]);
  });

  it("excludes the stamp from its own digest and ignores mtimes, so re-stamping is idempotent", () => {
    makePackage("packages", "engine", { pkgName: "@oracle/engine" });
    const distDir = join(repoRoot, "packages", "engine", "dist");
    writeBuildStamp(repoRoot);
    const first = JSON.parse(readFileSync(stampFor(distDir), "utf8")) as {
      distDigest: string;
      files: Record<string, string>;
    };

    // Same bytes, different clock — what a cache replay restores.
    touchAt(join(distDir, "index.js"), 1_500_000);
    touchAt(join(repoRoot, "packages", "engine", "src", "index.ts"), 1_500_000);
    writeBuildStamp(repoRoot);
    const second = JSON.parse(readFileSync(stampFor(distDir), "utf8")) as {
      distDigest: string;
      files: Record<string, string>;
    };

    expect(second.distDigest).toBe(first.distDigest);
    expect(second.files).toEqual(first.files);
    // The stamp never hashes itself into the tree it describes.
    expect(Object.keys(second.files)).toEqual(["index.js"]);
    expect(checkBuildFreshness(repoRoot)).toEqual([]);
  });

  it("content matches and mtimes agree => FRESH, on the INFO level, without invoking git", () => {
    makePackage("packages", "engine", { pkgName: "@oracle/engine" });
    writeBuildStamp(repoRoot);
    touchAt(join(repoRoot, "packages", "engine", "dist", "index.js"), 1_000_500);

    const [diagnosis] = diagnoseBuildFreshness(repoRoot);
    expect(diagnosis.verdict).toBe("FRESH");
    expect(diagnosis.level).toBe("INFO");
    expect(diagnosis.evidence).toBe("stamp");
    // Content mode is pure fs — no git subprocess per package.
    expect(mocks.execFileSync).not.toHaveBeenCalled();
    expect(checkBuildFreshness(repoRoot)).toEqual([]);
  });

  it("a corrupt or wrong-version stamp falls back to the legacy mtime path", () => {
    makePackage("packages", "engine", {
      pkgName: "@oracle/engine",
      srcAtSec: 1_004_200,
      distAtSec: 1_000_000,
    });
    const distDir = join(repoRoot, "packages", "engine", "dist");
    writeFileSync(stampFor(distDir), "{not json");
    expect(checkBuildFreshness(repoRoot)).toEqual([
      "@oracle/engine dist STALE (src > dist by 4200s)",
    ]);
    expect(diagnoseBuildFreshness(repoRoot)[0].evidence).toBe("mtime");

    writeFileSync(
      stampFor(distDir),
      JSON.stringify({ version: 99, distDigest: "x", srcDigest: "y", files: {} })
    );
    expect(diagnoseBuildFreshness(repoRoot)[0].verdict).toBe("STALE");
    expect(diagnoseBuildFreshness(repoRoot)[0].evidence).toBe("mtime");
  });
});

describe("checkBuildFreshness — skip and legacy-fallback contract", () => {
  it("skips packages with no dist/ (nothing to compare) — no diagnosis, no stamp", () => {
    makePackage("packages", "no-dist", { skipDist: true });
    makePackage("apps", "no-src", { skipSrc: true });

    expect(diagnoseBuildFreshness(repoRoot)).toEqual([]);
    expect(checkBuildFreshness(repoRoot)).toEqual([]);
    expect(writeBuildStamp(repoRoot)).toEqual([]);
    expect(existsSync(stampFor(join(repoRoot, "packages", "no-dist", "dist")))).toBe(false);
  });

  it("no stamp => the legacy mtime comparison decides (backwards compatible)", () => {
    makePackage("packages", "engine", {
      pkgName: "@oracle/engine",
      srcAtSec: 1_004_200,
      distAtSec: 1_000_000,
    });
    expect(existsSync(stampFor(join(repoRoot, "packages", "engine", "dist")))).toBe(false);

    expect(checkBuildFreshness(repoRoot)).toEqual([
      "@oracle/engine dist STALE (src > dist by 4200s)",
    ]);
    expect(diagnoseBuildFreshness(repoRoot)[0]).toMatchObject({
      verdict: "STALE",
      level: "WARN",
      evidence: "mtime",
    });
  });

  it("warns only about the stale package when a cache replay sits beside it", () => {
    makePackage("packages", "engine", { pkgName: "@oracle/engine" });
    makePackage("apps", "worker", { pkgName: "@oracle/worker" });
    writeBuildStamp(repoRoot);

    // engine: replayed cache — same bytes, old mtimes.
    touchAt(join(repoRoot, "packages", "engine", "dist", "index.js"), 1_000_000);
    touchAt(join(repoRoot, "packages", "engine", "src", "index.ts"), 1_010_000);
    // worker: genuinely stale dist content.
    writeFileSync(join(repoRoot, "apps", "worker", "dist", "index.js"), "rewritten");

    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      expect(checkBuildFreshness(repoRoot)).toEqual([
        "@oracle/worker dist STALE (dist content differs from build stamp: index.js modified)",
      ]);
      const lines = errSpy.mock.calls.map((c) => String(c[0]));
      expect(lines.filter((line) => line.includes("INFO") && line.includes("engine"))).toHaveLength(
        1
      );
      expect(lines.filter((line) => line.includes("WARN") && line.includes("engine"))).toEqual([]);
    } finally {
      errSpy.mockRestore();
    }
  });
});
