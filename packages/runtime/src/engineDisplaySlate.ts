/**
 * [2026-10-04 P8 — engine-merge TS seam] The facade entry for the SECONDARY,
 * display-only slate callers: the web `/picks/` page, the fixtures-markets HTML
 * top-picks table, the worker's caption summary and the unified-batch candidates
 * writer.
 *
 * Plain English: these four places only need "today's picks" to show on a page or
 * in a caption — they are not the delivered board and they have no engine inputs
 * file to hand to Python. So they ask the one engine facade for a board but always
 * in `ts` mode (the TS engine, untouched). That keeps "which engine?" answerable in
 * one place (engineSlate.ts) without letting a web request spawn Python or
 * overwrite the daily run's shadow diff.
 *
 * WHY NOT `resolveEngineMode`. `shadow` and `python` both need a real inputs file
 * (`writeEngineInputs`, written once per day by `runTop39Pipeline`). These callers
 * have none, so `shadow` would just record a bogus "python failed" diff over the
 * pipeline's real one. The delivered board is the one that honours ORACLE_ENGINE.
 *
 * PUBLIC API: `runDisplaySlate(args): Promise<SlateResult>`.
 */

import { join } from "node:path";
import type { OracleBetMarketSlate } from "@oracle/engine";
import { runEngineSlate, type SlateResult } from "./engineSlate.js";

export async function runDisplaySlate(args: {
  date: string;
  /** The existing TS engine call, e.g. `() => runOracleBetMarketSlate(events, {...})`. */
  tsRun: () => Promise<OracleBetMarketSlate> | OracleBetMarketSlate;
}): Promise<SlateResult> {
  const run = await runEngineSlate({
    mode: "ts",
    tsRun: args.tsRun,
    date: args.date,
    inputsPath: null,
    sidecarPath: "",
    nowUtc: new Date(),
    analyst: "off",
    tmpRoot: join(process.cwd(), ".tmp"),
  });
  return run.slate;
}
