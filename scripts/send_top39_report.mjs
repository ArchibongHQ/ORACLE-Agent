/** One-off manual sender for the Top-39 dashboard HTML.
 *  Uses the same sendTelegramDocument path (caption truncation fix included)
 *  so a too-long caption can no longer block delivery.
 *  Usage: node scripts/send_top39_report.mjs YYYY-MM-DD
 *
 *  [TODO-15, 2026-09-15] Now self-sufficient: loads .env itself (previously the
 *  caller had to export TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID by hand, so a bare
 *  `node scripts/send_top39_report.mjs <date>` printed "not set" and exited 1)
 *  and reports the structured egress failure via lastTelegramFailure() instead
 *  of a bare "send failed" — the 09-14 card's non-arrival was invisible because
 *  the only signal was the boolean. */
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { lastTelegramFailure, sendTelegramDocument } from "../packages/notify/dist/index.js";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");

// process.loadEnvFile (Node >=20.12) is the dependency-free way to read .env;
// an already-exported env var still wins, since loadEnvFile does not overwrite.
const envPath = join(ROOT, ".env");
if (existsSync(envPath)) process.loadEnvFile(envPath);

const date = process.argv[2] ?? new Date().toISOString().slice(0, 10);
const htmlPath = join(ROOT, ".tmp", "reports", `oracle-top39-bets-${date}.html`);

const token = process.env.TELEGRAM_BOT_TOKEN;
const chatId = process.env.TELEGRAM_CHAT_ID;
if (!token || !chatId) {
  // biome-ignore lint/suspicious/noConsole: one-shot CLI diagnostics go to stderr
  console.error("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set");
  process.exit(1);
}
// biome-ignore lint/suspicious/noConsole: one-shot CLI diagnostics go to stdout
console.log(`[resend] chat=${chatId} proxy=${process.env.ORACLE_TG_PROXY ?? "(direct)"}`);

try {
  readFileSync(htmlPath);
} catch (e) {
  // biome-ignore lint/suspicious/noConsole: one-shot CLI diagnostics go to stderr
  console.error(`HTML not found at ${htmlPath}: ${e instanceof Error ? e.message : String(e)}`);
  process.exit(1);
}

const ok = await sendTelegramDocument(
  token,
  chatId,
  htmlPath,
  `ORACLE Top-39 value picks — ${date} (holistic insurance-adjusted +EV dashboard, merged holistic + deterministic slate)`
);
if (ok) {
  // biome-ignore lint/suspicious/noConsole: one-shot CLI diagnostics go to stdout
  console.log(`Sent Top-39 HTML dashboard for ${date} (${htmlPath})`);
} else {
  // The retry loop has already run (bounded attempts + backoff); surface WHY
  // instead of a bare boolean so a non-delivery is diagnosable.
  const failure = lastTelegramFailure();
  // biome-ignore lint/suspicious/noConsole: one-shot CLI diagnostics go to stderr
  console.error(
    `send failed for ${date}: ${failure ? JSON.stringify(failure) : "no failure recorded"}`
  );
  process.exit(1);
}
