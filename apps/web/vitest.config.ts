import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const __dirname = dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  test: {
    // JUnit report for CI flake-history (cached by turbo — see turbo.json).
    reporters: process.env.CI ? ["default", "junit"] : "default",
    outputFile: ".vitest-reports/junit.xml",
    // Flake hardening (audit 2026): workbook/report tests are I/O-bound and trip
    // under parallel load; retry once on CI so a slow disk never fails the build.
    testTimeout: 10_000,
    hookTimeout: 10_000,
    retry: process.env.CI ? 1 : 0,
    environment: "node",
  },
  resolve: {
    alias: {
      "@oracle/engine": resolve(__dirname, "../../packages/engine/src/index.ts"),
      "@oracle/storage": resolve(__dirname, "../../packages/storage/src/index.ts"),
      "@oracle/runtime": resolve(__dirname, "../../packages/runtime/src/index.ts"),
    },
  },
});
