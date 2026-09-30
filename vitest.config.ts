import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const __dirname = dirname(fileURLToPath(import.meta.url));

/** Root-level runs only (e.g. `pnpm vitest run <path>` from the repo root).
 *  Per-package `turbo run test` uses each package's own vitest.config.ts.
 *
 *  [v2-P0 F-11] Retained stale worktrees under .claude/worktrees are full
 *  repo clones with uncommitted work — never run their tests from this tree.
 */
export default defineConfig({
  test: {
    exclude: ["**/.claude/worktrees/**", "**/node_modules/**", "**/dist/**"],
    environment: "node",
    // Match the per-package configs (30s): I/O-bound sweep tests trip under
    // the 5s default when run from the repo root.
    testTimeout: 30_000,
    hookTimeout: 30_000,
    retry: process.env.CI ? 1 : 0,
    // Mirror apps/worker/vitest.config.ts: worker suites must never stamp
    // the production heartbeat when run from the repo root.
    env: {
      ORACLE_HEARTBEAT_FILE: resolve(__dirname, ".vitest-reports/worker_heartbeat.test.json"),
    },
  },
});
