/**
 * [2026-10-04 P8 / rewritten 2026-10-11 W5b] The facade entry for the SECONDARY,
 * display-only slate callers: the web `/picks/` page, the fixtures-markets HTML
 * top-picks table, the worker's caption summary and the unified-batch candidates
 * writer.
 *
 * Plain English: these four places only need "today's picks" to show on a page or
 * in a caption. They show the PYTHON board - the one the daily run decided and the
 * independent verifier checked - read from the files that run wrote
 * (`.tmp/oracle_engine/slate_{date}.json` + `verify_{date}.json`). They never run
 * the TS engine (retired as a decision-maker, D20a) and never spawn Python (they
 * have no engine inputs file, and a web request must not start a pipeline). If the
 * daily run has not produced a board yet, they get an explicit NO-BET card that
 * says so, never a guessed board.
 *
 * PUBLIC API: `runDisplaySlate(args): Promise<SlateResult>`.
 */

import { join } from "node:path";
import { engineFailureSlate, loadPythonSlateFromDisk, type SlateResult } from "./engineSlate.js";

export async function runDisplaySlate(args: {
  date: string;
  /** Repo/work root that holds `.tmp/`. REQUIRED.
   *
   *  [2026-10-25 phantom board] This used to default to `process.cwd()`. Every
   *  display caller in the worker runs with cwd = `apps/worker`, while the daily
   *  run writes its board under `ROOT/.tmp/oracle_engine/`, so the defaulted
   *  read resolved `apps/worker/.tmp/oracle_engine/slate_{date}.json` — a path
   *  that has never existed. Consequence on every morning: the caption summary
   *  produced a NO-BET card, `CLV ledger: 0/0` and `settlement shelf: 0/0` were
   *  computed from an empty slate, and the display read's `persistGapManifest`
   *  wrote an empty heartbeat. A caller can no longer omit the root, and an
   *  untyped caller that does gets a named error instead of a silent empty board.
   */
  root: string;
}): Promise<SlateResult> {
  if (typeof args.root !== "string" || args.root.trim() === "") {
    throw new Error(
      "runDisplaySlate: root is required — the board lives at <root>/.tmp/oracle_engine/, " +
        "never at the process cwd (see 2026-10-25 phantom-board incident)"
    );
  }
  const tmpRoot = join(args.root, ".tmp");
  const loaded = loadPythonSlateFromDisk({ tmpRoot, date: args.date });
  if (loaded.ok) return loaded.slate;
  // No board yet: a NO-BET card with the reason. Not an engine failure alert -
  // a display surface cannot tell "not run yet" from "run failed"; the daily run
  // raises its own alert when Python fails.
  return engineFailureSlate({
    date: args.date,
    nowUtc: new Date().toISOString(),
    inputsHash: null,
    cause: "spawn",
    detail: `no python board to display yet: ${loaded.detail}`,
    alerts: [],
  });
}
