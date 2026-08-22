/** One-off manual sender for the Top-39 dashboard HTML.
 *  Uses the same sendTelegramDocument path (caption truncation fix included)
 *  so a too-long caption can no longer block delivery.
 *  Usage: node scripts/send_top39_report.mjs YYYY-MM-DD   */
import { readFileSync } from "node:fs";
import { sendTelegramDocument } from "../packages/notify/dist/index.js";

const date = process.argv[2] ?? new Date().toISOString().slice(0, 10);
const htmlPath = `C:/Users/HP PC/Documents/ORACLE/ORACLE Agent/.tmp/reports/oracle-top39-bets-${date}.html`;

const token = process.env.TELEGRAM_BOT_TOKEN;
const chatId = process.env.TELEGRAM_CHAT_ID;
if (!token || !chatId) {
  console.error("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set");
  process.exit(1);
}

try {
  readFileSync(htmlPath);
} catch (e) {
  console.error(`HTML not found at ${htmlPath}: ${e.message}`);
  process.exit(1);
}

const ok = await sendTelegramDocument(
  token,
  chatId,
  htmlPath,
  `ORACLE Top-39 value picks — ${date} (holistic insurance-adjusted +EV dashboard, merged holistic + deterministic slate)`
);
if (ok) {
  console.log(`Sent Top-39 HTML dashboard for ${date} (${htmlPath})`);
} else {
  console.error("send failed");
  process.exit(1);
}
