import { defineConfig } from "vitest/config";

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
  },
});
