/**
 * [2026-10-09 WS4 vocabulary drift] THE parity pin for the harness's frozen
 * python-tally vocabulary.
 *
 * `PYTHON_TALLY_BLOCKS` in `../src/validationHarness.ts` used to carry a
 * comment — "verbatim from `BLOCKS` in `tools/oracle_engine/evidence.py`,
 * keep the two in sync" — and nothing enforcing it. WS4 (commit 03fd1c1,
 * 2026-10-09 00:32) then routed `candidates.tally` through
 * `signal_families.score_tally`, so every directive-mode row started stamping
 * `F1`…`F10` instead of the nine legacy block names. The harness called every
 * one of them `unknown block F1`, the defect is BOARD scope, and the 09:23
 * card was withheld and replaced by a Telegram alert — with the C'/X' counts
 * agreeing on all 39 rows, i.e. a pure vocabulary drift, not a counting bug.
 *
 * This test reads the PYTHON source (the side that actually runs — the engine
 * is `python -m`, not the TS dist) and asserts the harness's two sets are
 * EXACTLY the engine's two vocabularies, both directions. A renamed, added or
 * removed block therefore fails CI on the engine commit instead of failing the
 * owner's card at 09:24.
 */

import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  PYTHON_TALLY_BLOCKS,
  PYTHON_TALLY_BLOCKS_LEGACY,
  PYTHON_TALLY_FAMILY_BLOCKS,
  PYTHON_TALLY_SOURCE_BLOCKS,
} from "../src/validationHarness.js";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");

/** First top-level `NAME = (...)` tuple of string literals in a python source. */
function tupleOfStrings(file: string, name: string): string[] {
  const src = readFileSync(resolve(ROOT, file), "utf8");
  const m = new RegExp(`^${name}\\s*=\\s*\\(([^)]*)\\)`, "m").exec(src);
  if (!m) {
    throw new Error(
      `${file}: no top-level \`${name} = (...)\` anchor — the parity pin cannot see the engine's vocabulary`
    );
  }
  const names = [...(m[1] ?? "").matchAll(/"([^"]+)"|'([^']+)'/g)].map(
    (x) => x[1] ?? (x[2] as string)
  );
  if (names.length === 0) throw new Error(`${file}: \`${name}\` parsed to zero names`);
  return names;
}

const setOf = (names: string[]): Set<string> => new Set(names);

describe("python tally vocabulary parity (harness ⇄ engine source)", () => {
  it("harness legacy set == evidence.py BLOCKS, exactly", () => {
    const engine = setOf(tupleOfStrings("tools/oracle_engine/evidence.py", "BLOCKS"));
    expect([...PYTHON_TALLY_BLOCKS_LEGACY].sort()).toEqual([...engine].sort());
    // both directions: a block the harness allows but the engine cannot cast
    // would silently weaken the tamper check.
    for (const name of PYTHON_TALLY_BLOCKS_LEGACY) expect(engine.has(name)).toBe(true);
  });

  it("harness family set == signal_families.py FAMILIES, exactly", () => {
    const engine = setOf(tupleOfStrings("tools/oracle_engine/signal_families.py", "FAMILIES"));
    expect([...PYTHON_TALLY_FAMILY_BLOCKS].sort()).toEqual([...engine].sort());
    for (const name of PYTHON_TALLY_FAMILY_BLOCKS) expect(engine.has(name)).toBe(true);
  });

  it("harness source-family set == source_families.py FAMILY_ORDER (+ the `xG` short alias)", () => {
    // `SEASON, RECENT, XG, H2H, TABLE, CONTEXT = "Season", "Recent5", ...` — the
    // method's data-source families (spec §3), stamped by run.py::_enrich.
    const src = readFileSync(resolve(ROOT, "tools/oracle_engine/source_families.py"), "utf8");
    const m = /^SEASON,[^=]*=\s*(.+)$/m.exec(src);
    if (!m) throw new Error('source_families.py: no `SEASON, ... = ".."` anchor');
    const engine = [...(m[1] ?? "").matchAll(/"([^"]+)"/g)].map((x) => x[1] as string);
    expect(engine.length).toBe(6);
    const harness = [...PYTHON_TALLY_SOURCE_BLOCKS].filter((n) => n !== "xG");
    expect(harness.sort()).toEqual([...engine].sort());
    expect(PYTHON_TALLY_SOURCE_BLOCKS.has("xG")).toBe(true);
  });

  it("PYTHON_TALLY_BLOCKS is the union of all three vocabularies (and only that)", () => {
    const union = new Set([
      ...PYTHON_TALLY_BLOCKS_LEGACY,
      ...PYTHON_TALLY_FAMILY_BLOCKS,
      ...PYTHON_TALLY_SOURCE_BLOCKS,
    ]);
    expect([...PYTHON_TALLY_BLOCKS].sort()).toEqual([...union].sort());
    expect(PYTHON_TALLY_BLOCKS.size).toBe(
      PYTHON_TALLY_BLOCKS_LEGACY.size +
        PYTHON_TALLY_FAMILY_BLOCKS.size +
        PYTHON_TALLY_SOURCE_BLOCKS.size
    );
  });

  it("the three vocabularies are pairwise disjoint (a name cannot mean two things)", () => {
    const sets = [
      PYTHON_TALLY_BLOCKS_LEGACY,
      PYTHON_TALLY_FAMILY_BLOCKS,
      PYTHON_TALLY_SOURCE_BLOCKS,
    ];
    for (const [i, a] of sets.entries()) {
      for (const [j, b] of sets.entries()) {
        if (i < j) for (const name of a) expect(b.has(name)).toBe(false);
      }
    }
  });
});
