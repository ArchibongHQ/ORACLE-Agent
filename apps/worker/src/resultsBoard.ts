/** Results & settlement board delivery (owner 2026-12-05): the third daily Telegram document, sent at 23:59 WAT.
 *
 *  Two Python steps, in order:
 *    1. `tools.results_board` grades the day (booking file + priced candidates + a fresh results fetch) and writes
 *       `.tmp/oracle_engine/results_board_<date>.json`;
 *    2. `tools.render_results_board` turns that JSON into one self-contained HTML file.
 *  The HTML then goes out as its own ledger slot (`board3`) — date-scoped and write-once, exactly like board 2, so
 *  it can never block or replace the morning boards.
 *
 *  This module never throws: a failure is returned as a status and logged by the caller. A day with nothing to
 *  settle is `skipped`, not `failed`.
 */

import { execFile } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { sendTelegramDocument } from "@oracle/notify";
import { resolvePythonBin } from "@oracle/runtime";

export type ResultsBoardStatus = "delivered" | "skipped" | "failed";
export interface ResultsBoardResult {
  status: ResultsBoardStatus;
  detail: string;
}

export interface ResultsBoardDeps {
  /** Grades the day and writes `boardJson`; resolves with the process exit code. */
  build: (date: string, boardJson: string, root: string) => Promise<number>;
  /** Renders `boardJson` to `outHtml`; resolves with the process exit code. */
  render: (boardJson: string, outHtml: string, root: string) => Promise<number>;
  send: typeof sendTelegramDocument;
  exists: (path: string) => boolean;
  readJson: (path: string) => unknown;
}

export function resultsBoardPaths(root: string, date: string): { json: string; html: string } {
  return {
    json: join(root, ".tmp", "oracle_engine", `results_board_${date}.json`),
    html: join(root, ".tmp", "reports", `oracle-results-board-${date}.html`),
  };
}

/** A bare "python" is not on a Windows service's PATH (2026-11-30: board 2 failed "renderer exit 1" under the
 *  service), so use the same absolute-path resolver as the rest of the worker. */
export function resultsBoardPython(env: NodeJS.ProcessEnv = process.env): string {
  return env.ORACLE_PYTHON || resolvePythonBin();
}

function runPython(
  args: string[],
  root: string,
  timeout: number,
  env: NodeJS.ProcessEnv
): Promise<number> {
  const python = resultsBoardPython(env);
  return new Promise((resolve) => {
    execFile(
      python,
      args,
      { cwd: root, timeout, env: { ...env, PYTHONUTF8: "1" }, windowsHide: true },
      (err) => {
        const code = (err as (NodeJS.ErrnoException & { code?: unknown }) | null)?.code;
        resolve(err ? (typeof code === "number" ? code : 1) : 0);
      }
    );
  });
}

function defaultBuild(date: string, boardJson: string, root: string): Promise<number> {
  // The results fetch is the slow step on a full slate (~700 fixtures at ~1.7/s), so allow 15 minutes.
  return runPython(
    ["-m", "tools.results_board", "--date", date, "--out", boardJson],
    root,
    900_000,
    process.env
  );
}

function defaultRender(boardJson: string, outHtml: string, root: string): Promise<number> {
  return runPython(
    ["-m", "tools.render_results_board", "--board", boardJson, "--out", outHtml],
    root,
    180_000,
    process.env
  );
}

const DEFAULT_DEPS: ResultsBoardDeps = {
  build: defaultBuild,
  render: defaultRender,
  send: sendTelegramDocument,
  exists: existsSync,
  readJson: (p) => JSON.parse(readFileSync(p, "utf-8")),
};

export interface ResultsCounts {
  slips?: number;
  slips_won?: number;
  slips_lost?: number;
  slips_pending?: number;
  fixtures?: number;
  legs?: number;
  won?: number;
  lost?: number;
  push?: number;
  pending?: number;
  decided?: number;
  hit_pct?: number | null;
  roi_pct?: number | null;
}

export function resultsBoardCaption(date: string, counts: ResultsCounts): string {
  const hit = counts.hit_pct == null ? "n/a" : `${counts.hit_pct}%`;
  const pending = counts.pending ?? 0;
  return (
    `ORACLE results & settlement — ${date}\n` +
    `Slips: ${counts.slips_won ?? 0} won, ${counts.slips_lost ?? 0} lost, ${counts.slips_pending ?? 0} still open ` +
    `of ${counts.slips ?? 0}.\n` +
    `Legs: ${counts.won ?? 0} won, ${counts.lost ?? 0} lost, ${counts.push ?? 0} push, ${pending} pending ` +
    `(${counts.decided ?? 0} decided, ${hit} hit).\n` +
    `Tier 1 is every slip leg by leg; Tier 2 is every fixture we took a market on, with its score; Tier 3 is the ` +
    `analysis (market, league, senior vs junior, price band).` +
    (pending > 0
      ? `\n${pending} leg(s) had no final score by the 23:59 cut-off and are shown as pending, not lost.`
      : "")
  );
}

export async function deliverResultsBoard(
  opts: {
    date: string;
    root: string;
    token: string;
    chatId: string;
    forceRedelivery?: boolean;
    redeliveryReason?: string | null;
    /** Skip the results fetch and grade whatever is already on disk (used by tests and re-renders). */
    noFetch?: boolean;
  },
  deps: ResultsBoardDeps = DEFAULT_DEPS
): Promise<ResultsBoardResult> {
  const { json, html } = resultsBoardPaths(opts.root, opts.date);
  try {
    const buildCode = opts.noFetch ? 0 : await deps.build(opts.date, json, opts.root);
    if (buildCode !== 0) {
      return { status: "failed", detail: `results board builder exit ${buildCode}` };
    }
    if (!deps.exists(json)) {
      return { status: "skipped", detail: `no results board data for ${opts.date} (${json})` };
    }
    const board = deps.readJson(json) as { counts?: ResultsCounts };
    if (!board?.counts?.legs) {
      return { status: "skipped", detail: `results board for ${opts.date} has no legs to settle` };
    }
    const renderCode = await deps.render(json, html, opts.root);
    if (renderCode === 2) {
      return { status: "skipped", detail: `results board for ${opts.date} rendered nothing` };
    }
    if (renderCode !== 0 || !deps.exists(html)) {
      return { status: "failed", detail: `renderer exit ${renderCode}` };
    }
    const ok = await deps.send(
      opts.token,
      opts.chatId,
      html,
      resultsBoardCaption(opts.date, board.counts),
      {
        deliveryDate: opts.date,
        ledgerRoot: opts.root,
        ledgerKind: "board3",
        forceRedelivery: opts.forceRedelivery === true,
        redeliveryReason: opts.redeliveryReason ?? null,
      }
    );
    return ok
      ? { status: "delivered", detail: html }
      : { status: "failed", detail: "Telegram did not accept the document" };
  } catch (err) {
    return { status: "failed", detail: err instanceof Error ? err.message : String(err) };
  }
}
