/** [2026-11-11] `--recodes` / `--resend` — the recovery paths for a day whose card
 *  shipped without its booking codes, or with a caption that lost them.
 *
 *  `--recodes`: the booking half lives in `@oracle/runtime`'s `recodesDay` (it owns
 *  the method file, the booking safety and the renderer). `--resend`: no booking at
 *  all, just the day's card rendered and sent again with current caption logic.
 *  This module is the delivery half of both: it holds the Telegram sender, the
 *  delivery ledger and the worker's root/env, so a recovery obeys exactly the same
 *  rules as a normal delivery — one document per date unless an explicit override
 *  carries a written reason.
 *
 *  Owner rules this must never break:
 *   - never mint a second code for a slip that already has one (the runtime side
 *     re-books only the kinds with no code, and merges the old tickets back);
 *   - a delivered day is re-sent only with a stated reason (>= 12 chars), stored
 *     in the ledger by `sendTelegramDocument`;
 *   - the HTML re-sent is the one rendered from this day's artifact — no fresh
 *     engine run, so the board cannot change under the owner.
 */
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { redeliveryReasonOk, sendTelegramDocument } from "@oracle/notify";
import { type RecodesResult, recodesDay, renderTop39Html } from "@oracle/runtime";
import { withBookingCodes } from "./captionCodes.js";
import { truncateCaption } from "./dailyAcquisition.js";
import { env, PYTHON_BIN, ROOT } from "./workerContext.js";
import { watDateString, writeHeartbeat } from "./workerUtils.js";

/** Where the card's HTML comes from on a recovery run. Same signature as the
 *  runtime's `renderTop39Html`, so a test can hand in a fake. */
type Render = typeof renderTop39Html;
type Send = typeof sendTelegramDocument;

/** One delivery, shared by `--recodes` and `--resend`: the caption goes on the
 *  first part, the rest carry the head line and their index. Never sends a card
 *  without a caption, never sends a partial set silently. */
async function deliverParts(input: {
  date: string;
  root: string;
  caption: string;
  parts: readonly string[];
  reason: string;
  dryRun: boolean;
  label: "recodes" | "resend";
  mode: "recodes" | "resend";
  heartbeat: Record<string, unknown>;
  send?: Send;
}): Promise<number> {
  const { date, root, caption, parts, reason, label } = input;
  if (parts.length === 0) {
    throw new Error(`--${label}: nothing to send for ${date} (no part files)`);
  }
  if (!caption.trim()) {
    throw new Error(
      `--${label}: ${date}'s JSON artifact carries no delivery caption — refusing to send a card with no codes line`
    );
  }
  let sent = 0;
  if (input.dryRun) return sent;
  const total = parts.length;
  for (let i = 0; i < total; i++) {
    const path = parts[i] as string;
    const zipped = path.endsWith(".gz");
    const ok = await (input.send ?? sendTelegramDocument)(
      env.TELEGRAM_BOT_TOKEN as string,
      env.TELEGRAM_CHAT_ID as string,
      path,
      truncateCaption(
        i === 0
          ? zipped
            ? `${caption}\n[attachment zipped — unzip to open in browser]`
            : caption
          : `${caption.split("\n")[0] ?? ""}${total > 1 ? ` [file ${i + 1}/${total}]` : ""}${
              zipped ? " (zipped)" : ""
            }`
      ),
      {
        deliveryDate: date,
        ledgerRoot: root,
        forceRedelivery: true,
        redeliveryReason: reason,
      }
    );
    if (ok) sent += 1;
  }
  if (sent !== total) {
    throw new Error(`--${label}: only ${sent}/${total} part(s) of ${date} reached Telegram`);
  }
  writeHeartbeat("recodes", { date, mode: input.mode, reason, parts: sent, ...input.heartbeat });
  return sent;
}

export interface RecodesCliOpts {
  /** Board date `YYYY-MM-DD`; defaults to today (WAT). */
  date?: string;
  /** Why the day is being re-coded. Required, >= 12 characters. */
  reason: string;
  root?: string;
  /** Re-code and re-render but do not send (verification runs). */
  dryRun?: boolean;
  /** Test seams. */
  deps?: Parameters<typeof recodesDay>[0]["deps"] & {
    send?: typeof sendTelegramDocument;
    recodesDay?: typeof recodesDay;
  };
}

export interface RecodesCliResult {
  date: string;
  run: RecodesResult;
  /** Parts delivered (0 when nothing was sent). */
  sent: number;
  /** True when the card was re-sent. */
  delivered: boolean;
}

/** Re-code and re-send one day's card. Throws only on a precondition the operator
 *  can fix (bad reason, nothing on disk, renderer produced no page) — a slip that
 *  still cannot book is reported, never invented. */
export async function runRecodesCli(opts: RecodesCliOpts): Promise<RecodesCliResult> {
  if (!redeliveryReasonOk(opts.reason)) {
    throw new Error(
      '--recodes needs a written reason (>= 12 characters), e.g. --redeliver-reason "codes missing: DNS outage during booking"'
    );
  }
  const root = opts.root ?? ROOT;
  const date = opts.date ?? watDateString();
  const run = await (opts.deps?.recodesDay ?? recodesDay)({
    date,
    root,
    reason: String(opts.reason).trim(),
    ...(PYTHON_BIN ? { pythonBin: PYTHON_BIN } : {}),
    ...(opts.dryRun === true ? { dryRun: true } : {}),
    // Stream as it runs (the booking takes minutes; a silent recovery is useless),
    // but do NOT re-print `run.log` afterwards — that would double every line.
    log: (line: string) => process.stdout.write(`${line}\n`),
    ...(opts.deps ? { deps: opts.deps } : {}),
  });

  if (run.issued.length > 0) {
    process.stdout.write(`[recodes] codes issued for ${date}: ${run.issued.join(", ")}\n`);
  }
  if (run.stillMissing.length > 0) {
    process.stderr.write(
      `[recodes] WARN still no code for ${date}: ${run.stillMissing
        .map((m) => `${m.kind} (${m.reason})`)
        .join("; ")}\n`
    );
  }
  if (!run.changed) {
    return { date, run, sent: 0, delivered: false };
  }

  const htmlPath = run.render?.htmlPath ?? null;
  const parts = run.render?.htmlPartPaths ?? [];
  if (htmlPath == null || parts.length === 0) {
    // Never send a card whose page is missing or stale: the ledger would record a
    // delivery the owner cannot open.
    throw new Error(
      `--recodes re-coded ${date} but the renderer produced no page (${run.render?.error ?? "unknown"}) — nothing sent`
    );
  }

  let sent = 0;
  if (opts.dryRun !== true) {
    const caption = withBookingCodes(run.caption ?? "", date, root);
    sent = await deliverParts({
      date,
      root,
      caption,
      parts,
      reason: String(opts.reason).trim(),
      dryRun: false,
      label: "recodes",
      mode: "recodes",
      heartbeat: { issued: run.issued, stillMissing: run.stillMissing.map((m) => m.kind) },
      ...(opts.deps?.send ? { send: opts.deps.send } : {}),
    });
    process.stdout.write(
      `[recodes] DELIVERED ${date} re-coded card (${sent} part(s), codes: ${
        run.issued.join(", ") || "none new"
      })\n`
    );
  }

  return { date, run, sent, delivered: sent > 0 };
}

export interface ResendCliOpts {
  /** Board date `YYYY-MM-DD`; defaults to today (WAT). */
  date?: string;
  /** Why the card is being sent a second time. Required, >= 12 characters. */
  reason: string;
  root?: string;
  /** Render and check, send nothing. */
  dryRun?: boolean;
  deps?: { send?: Send; render?: Render };
}

export interface ResendCliResult {
  date: string;
  /** Deliverable part paths produced by the renderer. */
  parts: string[];
  sent: number;
  delivered: boolean;
  /** The caption as it went out (codes merged in). */
  caption: string;
}

/** `--resend`: deliver a day's card again with the CURRENT caption logic, without
 *  booking or re-running anything.
 *
 *  [2026-11-11] This exists because the first recovery on 11-11 was itself lossy:
 *  the re-coded artifact held eight codes, but the merged caption was 1,226
 *  characters and Telegram's 1,024 cut the last two (`YLSZY8`, `VZFDHR`) away.
 *  The artifact was right and the card was wrong, so the fix had to reach the
 *  owner — and the only honest way to do that is one more reasoned delivery of the
 *  SAME board, never a rebuilt one.
 *
 *  Never books, never touches `.tmp/booking_<date>.json`, never touches the board
 *  JSON. It re-renders the HTML from the board on disk (same prep and split policy
 *  as the pipeline) and sends it with `forceRedelivery` + the stated reason. */
export async function runResendCli(opts: ResendCliOpts): Promise<ResendCliResult> {
  if (!redeliveryReasonOk(opts.reason)) {
    throw new Error(
      '--resend needs a written reason (>= 12 characters), e.g. --redeliver-reason "caption lost two codes to the 1024 cap"'
    );
  }
  const root = opts.root ?? ROOT;
  const date = opts.date ?? watDateString();
  const reason = String(opts.reason).trim();
  const boardPath = join(root, ".tmp", `top39_final_${date}.json`);
  if (!existsSync(boardPath)) {
    throw new Error(`--resend: no board artifact at ${boardPath} — nothing to send`);
  }
  let baseCaption = "";
  try {
    const board = JSON.parse(readFileSync(boardPath, "utf8")) as {
      delivery?: { caption?: unknown };
    };
    baseCaption = typeof board.delivery?.caption === "string" ? board.delivery.caption : "";
  } catch {
    throw new Error(`--resend: ${boardPath} is not readable JSON — nothing to send`);
  }
  const rendered = await (opts.deps?.render ?? renderTop39Html)({
    date,
    jsonPath: boardPath,
    root,
    tmpDir: join(root, ".tmp"),
    ...(PYTHON_BIN ? { pythonBin: PYTHON_BIN } : {}),
  });
  if (rendered.htmlPath == null || rendered.htmlPartPaths.length === 0) {
    throw new Error(
      `--resend: the renderer produced no page for ${date} (${rendered.error ?? "unknown"}) — nothing sent`
    );
  }
  const caption = withBookingCodes(baseCaption, date, root);
  process.stdout.write(
    `[resend] caption ${caption.length} chars, ${rendered.htmlPartPaths.length} part(s)\n`
  );
  const sent = await deliverParts({
    date,
    root,
    caption,
    parts: rendered.htmlPartPaths,
    reason,
    dryRun: opts.dryRun === true,
    label: "resend",
    mode: "resend",
    heartbeat: {},
    ...(opts.deps?.send ? { send: opts.deps.send } : {}),
  });
  if (sent > 0) process.stdout.write(`[resend] DELIVERED ${date} card again (${sent} part(s))\n`);
  return { date, parts: rendered.htmlPartPaths, sent, delivered: sent > 0, caption };
}

/** `--date YYYY-MM-DD` / `--date=YYYY-MM-DD` — the board date to re-code. */
export function recodesDateArg(argv: readonly string[]): string | undefined {
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i] as string;
    if (arg === "--date") {
      const next = argv[i + 1];
      return next && /^\d{4}-\d{2}-\d{2}$/.test(next) ? next : undefined;
    }
    if (arg.startsWith("--date=")) {
      const v = arg.slice("--date=".length);
      return /^\d{4}-\d{2}-\d{2}$/.test(v) ? v : undefined;
    }
  }
  return undefined;
}

/** Does this date still have a booking artifact? Used by the CLI to fail early
 *  with a clear message instead of half-running. */
export function hasBookingArtifact(date: string, root: string = ROOT): boolean {
  return existsSync(join(root, ".tmp", `booking_${date}.json`));
}
