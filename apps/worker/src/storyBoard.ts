/** HTML 2 board delivery (owner 2026-11-29): the second daily Telegram document, sent right after the canonical board.
 *
 *  The Python engine writes `.tmp/oracle_engine/story_board_<date>.json` (tools/hfpts_story_board.py); this module
 *  renders it with `tools/render_story_board.py` and sends the HTML as its own ledger slot (`board2`), so it is
 *  date-scoped and write-once and can never block or replace the canonical board. It never throws: a failure is
 *  returned as a status and logged, and the canonical delivery is unaffected. */

import { execFile } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { sendTelegramDocument } from "@oracle/notify";
import { resolvePythonBin } from "@oracle/runtime";

export type StoryBoardStatus = "delivered" | "skipped" | "failed";
export interface StoryBoardResult {
  status: StoryBoardStatus;
  detail: string;
}

export interface StoryBoardDeps {
  /** Renders `boardJson` to `outHtml`; resolves with the process exit code. */
  render: (boardJson: string, outHtml: string, root: string) => Promise<number>;
  send: typeof sendTelegramDocument;
  exists: (path: string) => boolean;
  readJson: (path: string) => unknown;
}

export function storyBoardPaths(root: string, date: string): { json: string; html: string } {
  return {
    json: join(root, ".tmp", "oracle_engine", `story_board_${date}.json`),
    html: join(root, ".tmp", "reports", `oracle-story-board-${date}.html`),
  };
}

/** A bare "python" is not on a Windows service's PATH (2026-11-30: board 2 failed "renderer exit 1" under the service
 *  while the same command worked from a shell), so use the same absolute-path resolver as the rest of the worker. */
export function storyBoardPython(env: NodeJS.ProcessEnv = process.env): string {
  return env.ORACLE_PYTHON || resolvePythonBin();
}

function defaultRender(boardJson: string, outHtml: string, root: string): Promise<number> {
  const python = storyBoardPython();
  return new Promise((resolve) => {
    execFile(
      python,
      ["-m", "tools.render_story_board", "--board", boardJson, "--out", outHtml],
      { cwd: root, timeout: 120_000, env: { ...process.env, PYTHONUTF8: "1" }, windowsHide: true },
      (err) => {
        const code = (err as (NodeJS.ErrnoException & { code?: unknown }) | null)?.code;
        resolve(err ? (typeof code === "number" ? code : 1) : 0);
      }
    );
  });
}

const DEFAULT_DEPS: StoryBoardDeps = {
  render: defaultRender,
  send: sendTelegramDocument,
  exists: existsSync,
  readJson: (p) => JSON.parse(readFileSync(p, "utf-8")),
};

interface BoardCounts {
  fixtures?: number;
  selected?: number;
  top?: number;
}

export function storyBoardCaption(date: string, counts: BoardCounts): string {
  return (
    `ORACLE Board 2: story-to-market selections — ${date}\n` +
    `${counts.selected ?? 0} of ${counts.fixtures ?? 0} fixtures have a selection; the Top ${counts.top ?? 0} come first, ` +
    `then one section per story family. Every selection has a plain-English rationale and the data behind it. ` +
    `Ranked by data conviction. Tap a fixture to expand.`
  );
}

export async function deliverStoryBoard(
  opts: {
    date: string;
    root: string;
    token: string;
    chatId: string;
    forceRedelivery?: boolean;
    redeliveryReason?: string | null;
  },
  deps: StoryBoardDeps = DEFAULT_DEPS
): Promise<StoryBoardResult> {
  const { json, html } = storyBoardPaths(opts.root, opts.date);
  try {
    if (!deps.exists(json)) {
      return { status: "skipped", detail: `no story board data for ${opts.date} (${json})` };
    }
    const board = deps.readJson(json) as { counts?: BoardCounts };
    if (!board?.counts?.selected) {
      return { status: "skipped", detail: `story board for ${opts.date} has no selections` };
    }
    const code = await deps.render(json, html, opts.root);
    if (code !== 0 || !deps.exists(html)) {
      return { status: "failed", detail: `renderer exit ${code}` };
    }
    const ok = await deps.send(
      opts.token,
      opts.chatId,
      html,
      storyBoardCaption(opts.date, board.counts),
      {
        deliveryDate: opts.date,
        ledgerRoot: opts.root,
        ledgerKind: "board2",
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
