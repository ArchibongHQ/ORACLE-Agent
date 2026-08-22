#!/usr/bin/env node
/** [Audit 2026] One-shot Vitest ^2 → ^4 adoption across every workspace
 *  package.json (mirrors adopt-catalogs.mjs). Idempotent. */
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const ROOT = process.cwd();
let changed = 0;

function walk(dir) {
  for (const name of readdirSync(dir, { withFileTypes: true })) {
    if (name.name === "node_modules" || name.name.startsWith(".")) continue;
    const p = join(dir, name.name);
    if (name.isDirectory()) {
      walk(p);
    } else if (name.name === "package.json") {
      const raw = readFileSync(p, "utf8");
      const next = raw.replace(/"vitest": "\^2\.0\.0"/g, '"vitest": "^4.0.0"');
      if (next !== raw) {
        writeFileSync(p, next);
        changed++;
        console.log(`[vitest4] updated ${p}`);
      }
    }
  }
}

walk(ROOT);
console.log(`[vitest4] done — ${changed} package.json(s) updated`);
