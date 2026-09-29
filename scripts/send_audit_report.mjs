/** One-off manual sender for the ORACLE independent-audit HTML (C6).
 *  Mirrors scripts/send_top39_report.mjs: same sendTelegramDocument path,
 *  self-sufficient .env loading, structured egress failure.
 *  Usage: node scripts/send_audit_report.mjs [YYYY-MM-DD]
 *
 *  Sends the audit HTML AFTER the board (the audit is the cross-check, never
 *  the deliverable of record). Part-split siblings (-part{i}of{n}) are sent
 *  in order when the renderer split them; the oversized primary is never sent.
 */
import { existsSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { lastTelegramFailure, sendTelegramDocument } from "../packages/notify/dist/index.js";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");

const envPath = join(ROOT, ".env");
if (existsSync(envPath)) process.loadEnvFile(envPath);

const date = process.argv[2] ?? new Date().toISOString().slice(0, 10);
const dir = join(ROOT, ".tmp", "audit");
const primary = join(dir, `oracle-audit-${date}.html`);

function partsFor() {
  try {
    const base = `oracle-audit-${date}-part`;
    return readdirSync(dir)
      .filter((n) => n.startsWith(base) && n.endsWith(".html"))
      .map((n) => {
        const m = /-part(\d+)of\d+\.html$/.exec(n);
        return { n, i: m ? Number(m[1]) : 0 };
      })
      .sort((a, b) => a.i - b.i)
      .map((x) => join(dir, x.n));
  } catch {
    return [];
  }
}

const token = process.env.TELEGRAM_BOT_TOKEN;
const chatId = process.env.TELEGRAM_CHAT_ID;
if (!token || !chatId) {
  // biome-ignore lint/suspicious/noConsole: one-shot CLI diagnostics go to stderr
  console.error("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set");
  process.exit(1);
}

const parts = partsFor();
const targets = parts.length ? parts : existsSync(primary) ? [primary] : [];
if (!targets.length) {
  // biome-ignore lint/suspicious/noConsole: one-shot CLI diagnostics go to stderr
  console.error(`audit HTML not found for ${date} in ${dir}`);
  process.exit(1);
}

let failed = 0;
for (let i = 0; i < targets.length; i++) {
  const label =
    targets.length > 1
      ? `ORACLE independent audit — ${date} (part ${i + 1} of ${targets.length})`
      : `ORACLE independent audit — ${date} (independent cross-check, engine quoted never consumed)`;
  const ok = await sendTelegramDocument(token, chatId, targets[i], label);
  // biome-ignore lint/suspicious/noConsole: one-shot CLI diagnostics go to stdout
  console.log(`${ok ? "sent" : "FAILED"}: ${targets[i]}`);
  if (!ok) failed++;
}
if (failed) {
  const failure = lastTelegramFailure();
  // biome-ignore lint/suspicious/noConsole: one-shot CLI diagnostics go to stderr
  console.error(
    `audit send failed for ${date}: ${failure ? JSON.stringify(failure) : "no failure recorded"}`
  );
  process.exit(1);
}
