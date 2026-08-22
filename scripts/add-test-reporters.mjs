#!/usr/bin/env node
// Audit item: surface flaky-test history through turbo cache.
// Adds a junit reporter writing to .vitest-reports/junit.xml in every workspace
// vitest.config.ts; pairs with turbo.json test.outputs = [".vitest-reports/**"].
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = dirname(fileURLToPath(import.meta.url)) + "/..";
const SKIP = new Set(["node_modules", ".claude", "dist", ".git", "archive"]);

function walk(dir, out = []) {
  let entries;
  try {
    entries = readdirSync(dir, { withFileTypes: true });
  } catch {
    return out;
  }
  for (const e of entries) {
    if (e.isDirectory()) {
      if (!SKIP.has(e.name)) walk(join(dir, e.name), out);
    } else if (e.name === "vitest.config.ts") {
      out.push(join(dir, e.name));
    }
  }
  return out;
}

const INJECT = `
    // JUnit report for CI flake-history (cached by turbo — see turbo.json).
    reporters: process.env.CI ? ["default", "junit"] : "default",
    outputFile: ".vitest-reports/junit.xml",`;

let changed = 0;
for (const file of walk(ROOT)) {
  const src = readFileSync(file, "utf8");
  if (/outputFile/.test(src)) continue;
  const next = src.replace(/(\btest:\s*\{)/, `$1${INJECT}`);
  if (next !== src) {
    writeFileSync(file, next);
    console.log(`reporters added: ${file}`);
    changed++;
  }
}
console.log(`done — ${changed} config(s) updated`);
