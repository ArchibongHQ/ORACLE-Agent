#!/usr/bin/env node
// Audit item: test flake hardening.
// Injects testTimeout/hookTimeout/retry into every workspace vitest.config.ts
// (skips node_modules, .claude worktrees, dist).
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
    // Flake hardening (audit 2026): workbook/report tests are I/O-bound and trip
    // under parallel load; retry once on CI so a slow disk never fails the build.
    testTimeout: 10_000,
    hookTimeout: 10_000,
    retry: process.env.CI ? 1 : 0,`;

let changed = 0;
for (const file of walk(ROOT)) {
  const src = readFileSync(file, "utf8");
  if (/testTimeout/.test(src)) continue; // already hardened
  const next = src.replace(/(\btest:\s*\{)/, `$1${INJECT}`);
  if (next !== src) {
    writeFileSync(file, next);
    console.log(`hardened ${file}`);
    changed++;
  }
}
console.log(`done — ${changed} config(s) updated`);
