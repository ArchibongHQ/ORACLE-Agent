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
    // [2026-09-24 test/production heartbeat-path leak] Worker suites must never
    // win the shared PRODUCTION heartbeat: workerUtils' HEARTBEAT_FILE resolves
    // from ORACLE_HEARTBEAT_FILE at module load. Root-caused finding: the
    // clvLedgerRefresh/f1CoverageClock end-to-end suites stamped fixture values
    // (`f1Coverage`/`clvLedger`, date 2026-09-20) into the LIVE
    // .tmp/worker_heartbeat.json while their real sidecar landed in the test
    // tmp dir. With this env set, every test write lands in .vitest-reports/.
    env: {
      ORACLE_HEARTBEAT_FILE: resolve(__dirname, ".vitest-reports/worker_heartbeat.test.json"),
    },
  },
  resolve: {
    alias: {
      "@oracle/engine": resolve(__dirname, "../../packages/engine/src/index.ts"),
      "@oracle/storage": resolve(__dirname, "../../packages/storage/src/index.ts"),
      "@oracle/llm": resolve(__dirname, "../../packages/llm/src/index.ts"),
    },
  },
});
