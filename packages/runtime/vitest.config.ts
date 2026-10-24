import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const __dirname = dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  test: {
    // [v2-P0 F-11] Retained stale worktrees under .claude/worktrees are full repo clones;
    // never run their tests from this tree.
    exclude: ["**/.claude/worktrees/**", "**/node_modules/**", "**/dist/**"],
    // JUnit report for CI flake-history (cached by turbo — see turbo.json).
    reporters: process.env.CI ? ["default", "junit"] : "default",
    outputFile: ".vitest-reports/junit.xml",
    // Flake hardening (audit 2026): workbook/report tests are I/O-bound and trip
    // under parallel load; retry once on CI so a slow disk never fails the build.
    // [D1 turbo hook] 10s starved those same tests when `turbo run test` fans out
    // across every package on a box that also runs the OracleWorker/OracleBot
    // daemons — raised to the 30s precedent already set by packages/storage.
    testTimeout: 30_000,
    hookTimeout: 30_000,
    retry: process.env.CI ? 1 : 0,
    environment: "node",
    // [2026-10-24 local-runnability] `pool: "forks"`, not the default threads
    // pool. MEASURED: on this workstation's Node 24 the threads pool fails at
    // COLLECTION for EVERY file in this package —
    //   TypeError: Cannot read properties of undefined (reading 'config')
    //   FAIL test/calibrationFeed.test.ts [ ... ]   Tests: no tests
    // — including files nobody had touched, so no runtime test could be run
    // locally at all and therefore no runtime change could be validated. The
    // identical files pass under forks (env.test.ts 65/65;
    // slateSettlementBridge + calibrationFeed 38/38), and the engine package's
    // threads runs are unaffected, so the fault is this package's collection
    // under threads rather than any individual test. Root cause not isolated;
    // forks is the pool that actually executes the suite, so it is the honest
    // setting until someone does isolate it. Forks costs process startup per
    // file, not correctness.
    pool: "forks",
  },
  resolve: {
    alias: {
      "@oracle/engine": resolve(__dirname, "../engine/src/index.ts"),
      "@oracle/storage": resolve(__dirname, "../storage/src/index.ts"),
      "@oracle/llm": resolve(__dirname, "../llm/src/index.ts"),
      "@oracle/runtime": resolve(__dirname, "./src/index.ts"),
    },
  },
});
