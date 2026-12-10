/**
 * [2026-12-05 outage] Page the owner when Telegram REJECTS the bot token.
 *
 * 2026-12-03..05: the token in `.env` was revoked (BotFather issued a new one).
 * Every board send returned `HTTP 401 Unauthorized`, and the only trace was
 * `[telegram-egress] sendDocument failed after 1 attempt(s) - HTTP 401` — 117
 * stderr lines across three days, no page, no alert. The alert path itself
 * (`buildNotifiers` → `notifyAll`) is Telegram-only on this box, so a dead token
 * silenced the very channel that should have reported it.
 *
 * This runs after a failed board send and asks one question: is the CREDENTIAL
 * dead, or is the network down? Only the first needs the owner, and only the
 * first is reported — a DNS blip is the retry lane's job (it already has one).
 *
 * Once per date (heartbeat-deduped, same pattern as analystAlert.ts), fail-open:
 * an alarm problem must never block or delay delivery.
 */

import { readFileSync } from "node:fs";
import { type BatchSummary, buildNotifiers, checkTelegramToken, notifyAll } from "@oracle/notify";
import { HEARTBEAT_FILE, writeHeartbeat } from "./workerUtils.js";

const ALARM_EVENT = "telegramCredentialAlarm";

export type TelegramCredentialAlertResult =
  | "alarm" // credential rejected, owner notified (first time today)
  | "deduped" // credential rejected, already flagged for this date
  | "healthy" // token works — the send failed for some other reason
  | "inconclusive"; // no token, or a transport error: not a credential verdict

export interface TelegramCredentialAlertDeps {
  /** Health probe override (tests inject; production uses the real getMe). */
  check?: typeof checkTelegramToken;
  /** Fallback channels (Slack/email/OpenClaw) — never Telegram, which is the broken thing. */
  fanOut?: (text: string, env: Record<string, string | undefined>) => Promise<void>;
}

function alreadyAlerted(date: string): boolean {
  try {
    const hb = JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as Record<
      string,
      { date?: string } | undefined
    >;
    return hb[ALARM_EVENT]?.date === date;
  } catch {
    return false;
  }
}

/** Push the alarm onto every OTHER configured channel. Telegram itself is skipped:
 *  the point of the alarm is that Telegram is not working. */
async function defaultFanOut(text: string, env: Record<string, string | undefined>): Promise<void> {
  const others = buildNotifiers(env).filter((n) => n.name !== "telegram");
  if (!others.length) return;
  const summary: BatchSummary = {
    date: env.ORACLE_ALARM_DATE ?? "",
    analysed: 0,
    actionableCount: 0,
    errors: 0,
    actionable: [],
    alertText: text,
  };
  await notifyAll(others, summary);
}

export async function alertTelegramCredentialFailure(opts: {
  date: string;
  botToken: string | undefined;
  env?: Record<string, string | undefined>;
  deps?: TelegramCredentialAlertDeps;
}): Promise<TelegramCredentialAlertResult> {
  try {
    if (!opts.botToken) return "inconclusive";
    const health = await (opts.deps?.check ?? checkTelegramToken)(opts.botToken);
    if (health.ok) return "healthy";
    if (!health.credentialDead) return "inconclusive";
    if (alreadyAlerted(opts.date)) return "deduped";

    const line =
      `Telegram rejected the bot token (HTTP ${health.status} ${health.description}) on ${opts.date}. ` +
      `No board can reach the chat until TELEGRAM_BOT_TOKEN in .env is rotated and ` +
      `OracleWorker + OracleBot are restarted.`;
    // Distinct, grep-able marker so a dead credential is never again one line
    // among a log full of ordinary retries.
    process.stderr.write(`[DELIVERY BLOCKED] ${line}\n`);

    try {
      await (opts.deps?.fanOut ?? defaultFanOut)(line, {
        ...(opts.env ?? {}),
        ORACLE_ALARM_DATE: opts.date,
      });
    } catch (err) {
      process.stderr.write(`[DELIVERY BLOCKED] fallback alert failed: ${String(err)}\n`);
    }

    writeHeartbeat(ALARM_EVENT, {
      date: opts.date,
      status: health.status,
      description: health.description,
    });
    return "alarm";
  } catch (err) {
    process.stderr.write(`[DELIVERY BLOCKED] credential check failed (ignored): ${String(err)}\n`);
    return "inconclusive";
  }
}
