#!/usr/bin/env node
/**
 * [2026-09-06 — C10b/D16 parity lock]
 * Exports the engine's ENGINE_STATS_CONSUMPTION manifest (the SINGLE source
 * of truth for "which scraped SportyBet fields does the engine consume
 * computationally") to a JSON file the python renderer reads — so the card's
 * Data-Consumption Audit table can never drift from the engine manifest again
 * (the old renderer had a hand-maintained AUDIT_ROWS mirror that rotted:
 * statsConsumption.ts said gate/price while the HTML said report/dormant).
 *
 * Usage:  node packages/runtime/scripts/export_engine_stats.mjs
 * Writes: packages/runtime/scripts/engine_stats_consumption.json
 *
 * Parity is locked by BOTH directions:
 *   - packages/engine/test/statsConsumption.test.ts asserts this JSON deep-
 *     equals ENGINE_STATS_CONSUMPTION (the manifest changed ⇒ test fails
 *     until the export is re-run).
 *   - The python renderer reads THIS file, so the card always shows the
 *     manifest's true tier per field.
 */
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..", "..", "..");

const require = createRequire(import.meta.url);
// Resolve the WORKSPACE engine dist (not a node_modules copy) so the export
// always reflects the actual manifest the pipeline runs.
const engineDist = join(root, "packages", "engine", "dist", "index.js");
const engineMod = require(engineDist);
const { ENGINE_STATS_CONSUMPTION, SPORTYBET_STATS_UNIVERSE } = engineMod;

const out = join(here, "engine_stats_consumption.json");
const payload = JSON.stringify(ENGINE_STATS_CONSUMPTION, null, 2) + "\n";
writeFileSync(out, payload, "utf8");
console.log(
  `[parity] exported ${Object.keys(ENGINE_STATS_CONSUMPTION).length} manifest rows → ${out}\n` +
    `[parity] universe ${SPORTYBET_STATS_UNIVERSE.length} keys; manifest covers ${Object.keys(ENGINE_STATS_CONSUMPTION).length}`
);
