/**
 * [2026-10-18] Telegram alert when the Opus review ships short.
 *
 * From 2026-10-16 every Opus call failed (`claude` CLI too old for Opus 5.5) and
 * the only trace was a warning line inside the HTML report. The engine now stamps
 * `analyst unavailable|partial: reviewed N of M legs (reason)` into
 * `engineMeta.warnings`; this reads it from the written board and tells the owner
 * once per (date, status). Fail-open: an alert problem never blocks delivery.
 */

import { readFileSync } from "node:fs";
import { sendTelegramText } from "@oracle/notify";
import { HEARTBEAT_FILE, writeHeartbeat } from "./workerUtils.js";

const ANALYST_WARNING = /^analyst (unavailable|partial):/;

export interface AnalystOutage {
  status: "unavailable" | "partial";
  /** The engine's own account, e.g. "analyst unavailable: reviewed 0 of 36 legs (API Error 400 ...)". */
  note: string;
}

/** The outage described by a board's `engineMeta`, or null when the review was complete or off. */
export function analystOutage(engineMeta: unknown): AnalystOutage | null {
  if (!engineMeta || typeof engineMeta !== "object") return null;
  const meta = engineMeta as { analystStatus?: unknown; warnings?: unknown };
  const warning = Array.isArray(meta.warnings)
    ? meta.warnings.find((w): w is string => typeof w === "string" && ANALYST_WARNING.test(w))
    : undefined;
  if (warning) {
    const status = ANALYST_WARNING.exec(warning)?.[1] === "partial" ? "partial" : "unavailable";
    return { status, note: warning };
  }
  // Older engine build without the warning line: the status alone still says it.
  if (meta.analystStatus === "unavailable") {
    return {
      status: "unavailable",
      note: "analyst unavailable (no reason reported by the engine)",
    };
  }
  return null;
}

function alreadyAlerted(date: string, status: string): boolean {
  try {
    const hb = JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as Record<
      string,
      { date?: string; status?: string } | undefined
    >;
    const last = hb.analystOutageAlert;
    return last?.date === date && last?.status === status;
  } catch {
    return false;
  }
}

export type AnalystAlertResult = "sent" | "deduped" | "none" | "no-credentials";

/**
 * Read the board at `jsonPath` and, when its Opus review ran short, send ONE
 * Telegram message per (date, status). Never throws.
 * `sendTelegramText` does not report delivery, so a failed send is still marked
 * as alerted; the report line and the worker log carry the same reason.
 */
export async function alertAnalystOutage(opts: {
  jsonPath: string | undefined;
  date: string;
  botToken: string | undefined;
  chatId: string | undefined;
  send?: typeof sendTelegramText;
}): Promise<AnalystAlertResult> {
  try {
    if (!opts.jsonPath) return "none";
    const board = JSON.parse(readFileSync(opts.jsonPath, "utf8")) as { engineMeta?: unknown };
    const outage = analystOutage(board.engineMeta);
    if (!outage) return "none";
    process.stderr.write(`[analyst-alert] ${opts.date}: ${outage.note}\n`);
    if (!opts.botToken || !opts.chatId) return "no-credentials";
    if (alreadyAlerted(opts.date, outage.status)) return "deduped";
    await (opts.send ?? sendTelegramText)(
      opts.botToken,
      opts.chatId,
      `ORACLE — Opus review ${outage.status} for ${opts.date}. ` +
        `${outage.note.slice(0, 600)}. ` +
        `The picks shipped without the Opus check on the legs it did not read. ` +
        `Check the worker's claude CLI version and login (CLAUDE_BIN).`
    );
    writeHeartbeat("analystOutageAlert", { date: opts.date, status: outage.status });
    return "sent";
  } catch (err) {
    process.stderr.write(`[analyst-alert] failed (ignored): ${String(err)}\n`);
    return "none";
  }
}
