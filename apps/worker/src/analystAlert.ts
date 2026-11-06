/**
 * [2026-10-18] Telegram alert when the Sonnet verifier review ships short.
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

function alreadyAlerted(key: string, date: string, status: string): boolean {
  try {
    const hb = JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as Record<
      string,
      { date?: string; status?: string } | undefined
    >;
    const last = hb[key];
    return last?.date === date && last?.status === status;
  } catch {
    return false;
  }
}

export type AnalystAlertResult = "sent" | "deduped" | "none" | "no-credentials";

/**
 * Read the board at `jsonPath` and, when its Sonnet verifier review ran short, send ONE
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
    if (!outage) return await noteVerifierComplete(board.engineMeta, opts);
    process.stderr.write(`[analyst-alert] ${opts.date}: ${outage.note}\n`);
    if (!opts.botToken || !opts.chatId) return "no-credentials";
    if (alreadyAlerted("analystOutageAlert", opts.date, outage.status)) return "deduped";
    await (opts.send ?? sendTelegramText)(
      opts.botToken,
      opts.chatId,
      `ORACLE — Sonnet verifier review ${outage.status} for ${opts.date}. ` +
        `${outage.note.slice(0, 600)}. ` +
        `The picks shipped without the Sonnet verifier check on the legs it did not read. ` +
        (/refilled leg/.test(outage.note)
          ? `This is the engine's refill step, not the claude CLI: the CLI answered, but legs added after Sonnet's removals were not re-read.`
          : `Check the worker's claude CLI version and login (CLAUDE_BIN).`)
    );
    writeHeartbeat("analystOutageAlert", { date: opts.date, status: outage.status });
    return "sent";
  } catch (err) {
    process.stderr.write(`[analyst-alert] failed (ignored): ${String(err)}\n`);
    return "none";
  }
}

/**
 * [2026-11-02] A resumed verifier run (the Claude session limit had cut the first one short) that now
 * covers every leg: tell the owner once per date, so a "partial" alert is not left standing.
 */
async function noteVerifierComplete(
  engineMeta: unknown,
  opts: { date: string; botToken?: string; chatId?: string; send?: typeof sendTelegramText }
): Promise<AnalystAlertResult> {
  const meta = (engineMeta ?? {}) as { analystStatus?: unknown; analystResumed?: unknown };
  if (meta.analystStatus !== "on" || meta.analystResumed !== true) return "none";
  if (!opts.botToken || !opts.chatId) return "no-credentials";
  if (alreadyAlerted("analystCompleteNote", opts.date, "complete")) return "deduped";
  await (opts.send ?? sendTelegramText)(
    opts.botToken,
    opts.chatId,
    `ORACLE — Sonnet verifier complete for ${opts.date}: the retry reviewed the legs the first run missed.`
  );
  writeHeartbeat("analystCompleteNote", { date: opts.date, status: "complete" });
  return "sent";
}

// ── [2026-10-28 D7] hfpts → deprecated python engine fallback ─────────────────

const ENGINE_FALLBACK_WARNING = /^engine-fallback: hfpts /;

/** The fallback note a board's `engineMeta.warnings` carries, or null when hfpts decided. */
export function engineFallbackNote(engineMeta: unknown): string | null {
  if (!engineMeta || typeof engineMeta !== "object") return null;
  const warnings = (engineMeta as { warnings?: unknown }).warnings;
  if (!Array.isArray(warnings)) return null;
  return (
    warnings.find((w): w is string => typeof w === "string" && ENGINE_FALLBACK_WARNING.test(w)) ??
    null
  );
}

/**
 * Read the board at `jsonPath` and, when the HFPTS engine failed and the deprecated
 * python engine decided the day, send ONE Telegram message per date (same dedupe
 * store as the analyst alert, under its own heartbeat key). Never throws.
 */
export async function alertEngineFallback(opts: {
  jsonPath: string | undefined;
  date: string;
  botToken: string | undefined;
  chatId: string | undefined;
  send?: typeof sendTelegramText;
}): Promise<AnalystAlertResult> {
  try {
    if (!opts.jsonPath) return "none";
    const board = JSON.parse(readFileSync(opts.jsonPath, "utf8")) as { engineMeta?: unknown };
    const note = engineFallbackNote(board.engineMeta);
    if (!note) return "none";
    process.stderr.write(`[engine-fallback-alert] ${opts.date}: ${note}\n`);
    if (!opts.botToken || !opts.chatId) return "no-credentials";
    if (alreadyAlerted("engineFallbackAlert", opts.date, "fallback")) return "deduped";
    await (opts.send ?? sendTelegramText)(
      opts.botToken,
      opts.chatId,
      `ORACLE — HFPTS engine failed for ${opts.date}; the deprecated python engine decided today's board. ` +
        `${note.slice(0, 600)}. Check the worker log for [engine-fallback].`
    );
    writeHeartbeat("engineFallbackAlert", { date: opts.date, status: "fallback" });
    return "sent";
  } catch (err) {
    process.stderr.write(`[engine-fallback-alert] failed (ignored): ${String(err)}\n`);
    return "none";
  }
}
