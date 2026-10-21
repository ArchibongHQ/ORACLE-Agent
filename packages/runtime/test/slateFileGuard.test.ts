// [2026-10-04] `.tmp/top39_final_{date}.json` had TWO writers in the same run.
//
// `runUnifiedBatchOnce` awaits `deliverOracleBetCandidates`, which wrote the
// slate, and then fires `afterBatch` = `sendDailyFixtureReport`, which runs
// `runTop39Pipeline`, which wrote the SAME path again. The batch's write was
// always the one that lost.
//
// The payloads were not equivalent either: the batch's shipped `selectedTop39`
// with `odds`/`kickoff`/`stakePct` aliases and none of `slipPolicy`,
// `bookingCodes`, `validationHarness`, `webGate` or `kickoffGate`; the
// pipeline's is the superset. So the artifact's contents depended on statement
// order rather than on a decision.
//
// And the 2026-08-21 empty-slate clobber guard was attached to the batch's
// write — protecting a file that was overwritten moments later — while the
// pipeline's write, the one that survives, had no guard at all. So a re-run that
// found every fixture kicked off could still destroy the day's board.
//
// These tests pin the invariant (one writer) and the guard's behaviour.

import {
  mkdtempSync,
  readFileSync as read,
  readdirSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  countSelectedRows,
  preservedBoardCaption,
  readPreservedBoardSummary,
  readPreservedCaption,
  restoreSlateBackup,
  shouldPreservePreviousSlate,
  slateBackupPath,
  writeSlateGuarded,
} from "../src/slateFileGuard.js";
// [flake fix] THIS IMPORT'S PLACEMENT IS LOAD-BEARING — see the "flake guard"
// describe at the bottom of this file before moving it.
//
// `isNonContractAhType` lives in `top39Pipeline.ts`, a 3.9k-line module whose
// graph (engine + storage + ajv + exceljs …) costs seconds to transform and
// link. It used to be fetched with a dynamic import from INSIDE an `it()` body,
// which charged that cost to vitest's per-test `testTimeout` (30s here). The
// cost is pure CPU, so it was deterministic when idle and unbounded when not:
// 16.5s isolated (55% of budget), 32.5s of transform on 4 busy cores — i.e.
// "20/20 in isolation, 19/20 under CPU contention, `Test timed out in
// 30000ms`", always this one test. Module loading is NOT bounded by
// `testTimeout`, so the heavy graph belongs at module scope, where it is paid
// once at collection and can never fail a test on the clock.
import { isNonContractAhType } from "../src/top39Pipeline.js";

/** Repo root, resolved from THIS FILE rather than `process.cwd()`. Vitest runs
 *  the suite from the package directory when the whole workspace is under test but
 *  from the repo root when the file is run alone, so a cwd-relative path makes
 *  these source assertions pass in isolation and fail in CI — the worst possible
 *  failure mode for a test whose entire job is to notice a file is not where it
 *  should be. */
const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");

function tmpDir(): string {
  return mkdtempSync(join(tmpdir(), "slate-guard-"));
}

const GOOD = JSON.stringify({ selectedTop39: [{ id: 1 }, { id: 2 }, { id: 3 }] }, null, 2);
const EMPTY = JSON.stringify({ selectedTop39: [] }, null, 2);

describe("slateFileGuard — the 2026-08-21 empty-slate clobber guard", () => {
  it("keeps a good slate when a re-run produces nothing", () => {
    const d = tmpDir();
    try {
      const p = join(d, "top39_final_2026-10-04.json");
      writeFileSync(p, GOOD, "utf8");

      const res = writeSlateGuarded(p, () => EMPTY, 0);

      expect(res.preserved).toBe(true);
      expect(res.written).toBe(false);
      expect(readFileSync(p, "utf8")).toBe(GOOD);
      expect(countSelectedRows(p)).toBe(3);
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("writes an empty slate when there is nothing good to preserve", () => {
    // First run of the day, or every fixture legitimately kicked off. An empty
    // board is a valid NO-BET day (owner ruling R1) and must be allowed to land.
    const d = tmpDir();
    try {
      const p = join(d, "top39_final_2026-10-04.json");
      const res = writeSlateGuarded(p, () => EMPTY, 0);
      expect(res).toEqual({ written: true, preserved: false });
      expect(countSelectedRows(p)).toBe(0);
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("lets a non-empty re-run replace a smaller one", () => {
    // The guard must not become a stickiness hack: a genuinely better slate for
    // the same date has to be able to land.
    const d = tmpDir();
    try {
      const p = join(d, "top39_final_2026-10-04.json");
      writeFileSync(p, GOOD, "utf8");
      const bigger = JSON.stringify({ selectedTop39: [{ id: 1 }, { id: 2 }] }, null, 2);
      const res = writeSlateGuarded(p, () => bigger, 2);
      expect(res).toEqual({ written: true, preserved: false });
      expect(countSelectedRows(p)).toBe(2);
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("an empty run cannot clobber a good slate twice in a row", () => {
    // The second empty run must still find the good slate, not the backup it
    // consumed, or a third run would be free to write the empty one.
    const d = tmpDir();
    try {
      const p = join(d, "top39_final_2026-10-04.json");
      writeFileSync(p, GOOD, "utf8");
      writeSlateGuarded(p, () => EMPTY, 0);
      const second = writeSlateGuarded(p, () => EMPTY, 0);
      expect(second.preserved).toBe(true);
      expect(readFileSync(p, "utf8")).toBe(GOOD);
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("treats an unreadable previous file as unknown, not as empty", () => {
    // -1 means "cannot tell". If that read as 0 the guard would try to restore
    // from a backup of garbage.
    const d = tmpDir();
    try {
      const p = join(d, "top39_final_2026-10-04.json");
      writeFileSync(p, "{not json", "utf8");
      expect(countSelectedRows(p)).toBe(-1);
      expect(shouldPreservePreviousSlate(p, 0, countSelectedRows(p))).toBe(false);
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("counts each of the three row shapes the artifact has carried", () => {
    const d = tmpDir();
    try {
      for (const [name, body, want] of [
        ["selected.json", { selected: [1, 2] }, 2],
        ["selectedTop39.json", { selectedTop39: [1, 2, 3] }, 3],
        ["candidates.json", { candidates: [1] }, 1],
        ["unknown.json", { somethingElse: [1, 2] }, -1],
      ] as const) {
        const p = join(d, name);
        writeFileSync(p, JSON.stringify(body), "utf8");
        expect(countSelectedRows(p)).toBe(want);
      }
      expect(countSelectedRows(join(d, "absent.json"))).toBe(-1);
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("restores nothing when there is no good backup", () => {
    const d = tmpDir();
    try {
      const p = join(d, "top39_final_2026-10-04.json");
      writeFileSync(p, GOOD, "utf8");
      expect(restoreSlateBackup(p)).toBe(false);
      expect(readFileSync(p, "utf8")).toBe(GOOD);
      expect(slateBackupPath(p)).toBe(`${p}.prev`);
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });
});

describe("one owner for top39_final_{date}.json", () => {
  const PIPELINE = "packages/runtime/src/top39Pipeline.ts";
  const BATCH = "apps/worker/src/oracleBetCandidates.ts";
  const src = (rel: string): string => read(join(REPO, rel), "utf8");

  /** The pipeline writes the slate path TWICE on purpose: once for the renderer,
   *  then again with the caption/no-bet/slips attached so the acceptance oracle
   *  and the renderer read the same string. Two sequential writes in ONE module
   *  are a deliberate two-stage publish, not the two-writer bug. So the invariant
   *  is not "one write call" — it is "one module persists it, and every write
   *  goes through the clobber guard". */
  it("the pipeline persists the slate only through the guard", () => {
    const pipeline = src(PIPELINE);
    expect(pipeline).toContain("writeSlateGuarded(");
    // Any bare write straight onto the slate path bypasses the guard. This is the
    // real hole the first version of this test found: the second (delivery)
    // write was unguarded, so an empty run would restore the good slate and then
    // immediately overwrite it with the empty payload.
    expect(pipeline).not.toMatch(/writeFileSync\(\s*jsonPath/);
  });

  it("the worker batch no longer persists the slate at all", () => {
    const batch = src(BATCH);
    // Every remaining mention of the slate path is a READ: the CLV ledger and the
    // telemetry summaries consume the board, and the 2026-10-21 board-change check
    // only stats its mtime. A reader is legitimate; a writer is the bug. So assert
    // each mention is inside a read (readFileSync, or statSync for the mtime).
    const mentions = batch.match(/top39JsonPath\([^)]*\)/g) ?? [];
    expect(mentions.length).toBeGreaterThan(0); // it is still read
    for (const line of batch.split("\n")) {
      if (!line.includes("top39JsonPath(")) continue;
      if (/^\s*(\/\/|\*|\/\*)/.test(line)) continue; // prose about it
      if (/function\s+top39JsonPath/.test(line)) continue; // the path helper itself
      expect(line).toMatch(/(readFileSync|statSync)\(/);
    }
  });

  it("nothing else in the worker claims to write the slate path", () => {
    // The batch no longer imports the filesystem verbs a persistence would need.
    const batch = src(BATCH);
    expect(batch).not.toContain("mkdirSync");
    expect(batch).not.toContain("renameSync");
  });

  it("no module under apps/*/src or packages/*/src other than the pipeline defines AND writes the slate path", () => {
    // `readdirSync` then `statSync` per entry is a TOCTOU pair: a build or dev
    // watcher writing into `src` while this suite runs can delete an entry in
    // between, and the bare `statSync` would then throw ENOENT and fail the test
    // for a reason that has nothing to do with the invariant. An entry that no
    // longer exists cannot define or write the slate path, so skipping it loses
    // no coverage — the assertions below are unchanged.
    const walk = (dir: string, out: string[] = []): string[] => {
      for (const name of readdirSync(dir)) {
        if (name === "node_modules" || name === "dist") continue;
        const full = join(dir, name);
        let isDir: boolean;
        try {
          isDir = statSync(full).isDirectory();
        } catch {
          continue; // vanished between readdir and stat
        }
        if (isDir) walk(full, out);
        else if (/\.(ts|mts)$/.test(name) && !name.endsWith(".d.ts")) out.push(full);
      }
      return out;
    };
    const roots: string[] = [];
    for (const top of ["apps", "packages"]) {
      for (const pkg of readdirSync(join(REPO, top))) {
        const srcDir = join(REPO, top, pkg, "src");
        try {
          if (statSync(srcDir).isDirectory()) roots.push(srcDir);
        } catch {
          /* no src dir */
        }
      }
    }
    const DEFINES_SLATE_PATH = /join\([^)]*top39_final_\$\{[^}]+\}\.json/;
    // A write verb whose TARGET is the slate path (by helper, by the usual
    // variable names, or inline). Other writes (e.g. the CLV ledger) are fine.
    const WRITES_SLATE =
      /\b(writeFileSync|renameSync|copyFileSync|appendFileSync|writeSlateGuarded)\(\s*(top39JsonPath\(|jsonPath\b|slatePath\b|[^)]*top39_final_)/;
    const definers: string[] = [];
    for (const file of roots.flatMap((r) => walk(r))) {
      const code = read(file, "utf8")
        .split(/\r?\n/)
        .filter((l) => !/^\s*(\/\/|\*|\/\*)/.test(l))
        .join("\n");
      if (!DEFINES_SLATE_PATH.test(code)) continue;
      const rel = file
        .slice(REPO.length + 1)
        .split("\\")
        .join("/");
      definers.push(rel);
      // The pipeline is the one owner; any other definer of the path is a reader.
      if (rel !== PIPELINE)
        expect(code, `${rel} must not write the slate`).not.toMatch(WRITES_SLATE);
    }
    expect(definers).toContain(PIPELINE);
  });
});

describe("preserved board — caption coherence (empty re-run kept the good slate)", () => {
  it("readPreservedCaption returns the earlier run's delivery.caption", () => {
    const d = tmpDir();
    try {
      const p = join(d, "top39_final_2026-10-04.json");
      writeFileSync(
        p,
        JSON.stringify({ selectedTop39: [{ id: 1 }], delivery: { caption: "39 picks today" } }),
        "utf8"
      );
      expect(readPreservedCaption(p)).toBe("39 picks today");
      writeFileSync(p, JSON.stringify({ selectedTop39: [{ id: 1 }] }), "utf8");
      expect(readPreservedCaption(p)).toBeNull();
      expect(readPreservedCaption(join(d, "missing.json"))).toBeNull();
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("preservedBoardCaption states the preservation and never says NO-BET", () => {
    const c = preservedBoardCaption("2026-10-04", "39 picks today");
    expect(c).toContain("Board preserved (2026-10-04)");
    expect(c).toContain("39 picks today");
    expect(c).not.toMatch(/NO[- ]BET/i);
    expect(preservedBoardCaption("2026-10-04", null)).toContain("Board preserved");
  });

  it("end to end: an empty re-run keeps the file, and its caption is the earlier one", () => {
    const d = tmpDir();
    try {
      const p = join(d, "top39_final_2026-10-04.json");
      writeFileSync(
        p,
        JSON.stringify({ selectedTop39: [{ id: 1 }], delivery: { caption: "earlier caption" } }),
        "utf8"
      );
      const r = writeSlateGuarded(p, () => EMPTY, 0);
      expect(r.preserved).toBe(true);
      expect(preservedBoardCaption("2026-10-04", readPreservedCaption(p))).toContain(
        "earlier caption"
      );
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("the pipeline wires the preserved state into caption and return value", () => {
    const pipeline = read(join(REPO, PIPELINE_PATH), "utf8");
    // [2026-10-07] The caption is REBUILT from the kept rows with current code
    // (all six slip kinds, fresh wording) and only then wrapped with the
    // preservation note — it is no longer the earlier run's frozen string.
    expect(pipeline).toContain("preservedBoardCaption(date, freshCaption)");
    expect(pipeline).toMatch(/noBet:\s*noBet && !boardPreserved/);
    // The refresh reads the KEPT rows and rebuilds slipPolicy from them.
    expect(pipeline).toContain("readPreservedBoardRows(jsonPath)");
    expect(pipeline).toContain("slipPolicyMeta");
  });
});

const PIPELINE_PATH = "packages/runtime/src/top39Pipeline.ts";

describe("preserved board — slip codes and counts come from the KEPT board", () => {
  const policy = {
    codes: [
      {
        kind: "full-board",
        label: "Full Board (2)",
        legs: [{}, {}],
        combinedOdds: 4.2,
        hitProbModel: 0.12,
        hitProbFair: 0.09,
        evModel: 0.2,
      },
      { kind: "goals-only", label: "Goals Only", legs: [{}], combinedOdds: 1.9, hitProbModel: 0.5 },
    ],
  };

  it("reads delivery.slipPolicy codes, fixtureCount and viableCount from the preserved file", () => {
    const d = tmpDir();
    try {
      const p = join(d, "top39_final_2026-10-04.json");
      writeFileSync(
        p,
        JSON.stringify({
          selectedTop39: [{ id: 1 }, { id: 2 }],
          fixtureCount: 2,
          viableCount: 17,
          delivery: { caption: "c", slipPolicy: policy },
        }),
        "utf8"
      );
      // An empty re-run is refused, then the summary describes the earlier board.
      expect(writeSlateGuarded(p, () => EMPTY, 0).preserved).toBe(true);
      const s = readPreservedBoardSummary(p);
      expect(s?.selectedCount).toBe(2);
      expect(s?.viableCount).toBe(17);
      expect(s?.slipCodes).toHaveLength(2);
      expect(s?.slipCodes[0]).toEqual({
        kind: "full-board",
        label: "Full Board (2)",
        legs: 2,
        combinedOdds: 4.2,
        hitProbModel: 0.12,
        hitProbFair: 0.09,
        evModel: 0.2,
      });
      // Missing optional numbers degrade to a stated null/0, never NaN.
      expect(s?.slipCodes[1]).toMatchObject({ hitProbFair: null, evModel: 0, legs: 1 });
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("falls back to top-level slipPolicy (first-write-only file) and to null when unreadable", () => {
    const d = tmpDir();
    try {
      const p = join(d, "top39_final_2026-10-04.json");
      writeFileSync(p, JSON.stringify({ selectedTop39: [{ id: 1 }], slipPolicy: policy }), "utf8");
      expect(readPreservedBoardSummary(p)?.slipCodes).toHaveLength(2);
      expect(readPreservedBoardSummary(p)?.selectedCount).toBe(1);
      expect(readPreservedBoardSummary(join(d, "missing.json"))).toBeNull();
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  });

  it("the pipeline returns the preserved summary instead of the empty run's slips and counts", () => {
    const pipeline = read(join(REPO, PIPELINE_PATH), "utf8");
    expect(pipeline).toContain("readPreservedBoardSummary(jsonPath)");
    expect(pipeline).toMatch(/preservedSummary\?\.slipCodes \?\?/);
    expect(pipeline).toMatch(/preservedSummary\?\.selectedCount \?\?/);
  });
});

describe("booking surface — non-contract AH codes are never booked", () => {
  it("flags AH-shaped codes outside the contract vocabulary, passes every contract rung", () => {
    // `isNonContractAhType` is imported at module scope on purpose — see the
    // import comment. Loading its module graph in here made the test's duration
    // a function of free CPU and blew the 30s per-test budget under contention.
    for (const bad of [
      "ah_home_minus125",
      "ah_away_plus175",
      "ah_home_plus45",
      "ah_away_minus0125",
    ]) {
      expect(isNonContractAhType(bad), bad).toBe(true);
    }
    for (const ok of [
      "ah_home_minus025",
      "ah_away_plus05",
      "ah_home_minus075",
      "ah_away_plus1",
      "ah_home_minus15",
      "ah_away_plus2",
      "ah_home_minus25",
      "ah_away_plus3",
      "ah_home_minus35",
    ]) {
      expect(isNonContractAhType(ok), ok).toBe(false);
    }
    // Non-AH and absent types are not this filter's business.
    for (const other of ["over25", "dc_1x", "dnb_home", "", null, undefined]) {
      expect(isNonContractAhType(other as string | null | undefined)).toBe(false);
    }
  });

  it("both booking paths in the pipeline filter on it", () => {
    const pipeline = read(join(REPO, PIPELINE_PATH), "utf8");
    expect(pipeline).toContain("legs.filter((l) => !isNonContractAhType(l.marketType))");
    expect(pipeline).toMatch(/boardRows\s*\.filter\(\(c\) => !isNonContractAhType\(/);
  });
});

// REGRESSION — the flake this file was fixed for.
//
// SYMPTOM: 20/20 in isolation, 19/20 on a contended box, always the same test
// (`flags AH-shaped codes outside the contract vocabulary …`) and always `Test
// timed out in 30000ms`. Reproduced here by saturating 4 cores: the file failed
// 19/20 with exactly that error while it had passed 20/20 idle minutes earlier.
//
// CAUSE: that test's body resolved `../src/top39Pipeline.js` with a dynamic
// module load. The module is 3,884 lines and drags in the engine, storage, ajv
// and exceljs; vite must transform and link the whole graph before the load
// resolves. That is a CPU-bound, seconds-long job, and because it sat inside a
// test body it was charged to the per-test wall clock: 16.5s idle (55% of the
// 30s budget, reported by vitest) and 32.5s of transform under contention —
// same code, same assertions, different verdict. No filesystem or guard logic
// was ever at fault.
//
// The invariant pinned below is the one that actually broke: no block with a
// wall-clock budget may contain a module-graph load. These tests read this
// file's own source, so they fail against the pre-fix shape deterministically
// and without ever measuring a duration.
describe("flake guard — no test body pays for a module-graph load", () => {
  const SELF = read(fileURLToPath(import.meta.url), "utf8");

  /** This file with comment lines removed. A commented-out static import must
   *  not satisfy the check below, and a comment mentioning a module load must
   *  not trip the dynamic-load check — so both read CODE, never SELF. */
  const CODE = SELF.split(/\r?\n/)
    .filter((l) => !/^\s*(\/\/|\*|\/\*)/.test(l))
    .join("\n");

  /** Offset of the first top-level `describe(`. Everything above it is module
   *  scope, which vitest bounds by neither `testTimeout` nor `hookTimeout`. */
  const firstDescribeAt = CODE.search(/^describe\(/m);

  it("binds isNonContractAhType with a static import, above the first describe", () => {
    const bind =
      /import\s*\{[^}]*\bisNonContractAhType\b[^}]*\}\s*from\s*"[^"]*top39Pipeline\.js"/.exec(CODE);
    expect(bind, "top39Pipeline must be bound by a static import").not.toBeNull();
    const at = bind?.index ?? -1;
    expect(at).toBeGreaterThanOrEqual(0);
    expect(firstDescribeAt).toBeGreaterThan(0);
    // Above the first describe == module scope == not wall-clock budgeted.
    expect(at).toBeLessThan(firstDescribeAt);
  });

  it("performs no dynamic module load at all", () => {
    // A dynamic load is only safe above that line, but nothing in this file
    // needs one at any depth, so the cheap and total rule is: there is none.
    expect(CODE).not.toMatch(/await\s+import\s*\(/);
    expect(CODE).not.toMatch(/[^.a-zA-Z]import\s*\(\s*["'`]/);
  });
});
