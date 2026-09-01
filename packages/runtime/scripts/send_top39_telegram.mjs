#!/usr/bin/env node
/** Top-39 Telegram delivery — [2026-08-31 owner directive].
 *
 *  Sends the freshly-rendered daily Top-39 HTML report to the owner's Telegram
 *  chat, with a goals-rich-first caption summary (goalProfile === "goals-rich"
 *  rows highlighted, per the goals-rich/low-ceiling emphasis encoded in the
 *  engine). Uses the SAME notify primitives as the worker (single send path).
 *
 *  Usage (from repo root or packages/runtime):
 *    node packages/runtime/scripts/send_top39_telegram.mjs 2026-08-31
 */
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { sendTelegramDocument, sendTelegramText } from "@oracle/notify";

const __dir = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dir, "../../..");

// Minimal .env loader (no dotenv dependency; keys only, values never logged).
const env = {};
try {
  for (const line of readFileSync(join(ROOT, ".env"), "utf8").split(/\r?\n/)) {
    const m = line.match(/^\s*([A-Z_0-9]+)\s*=\s*(.*)\s*$/);
    if (m) env[m[1]] = m[2].replace(/^["']|["']$/g, "");
  }
} catch {
  /* fail-open — process env may still carry the creds */
}
const TOKEN = process.env.TELEGRAM_BOT_TOKEN || env.TELEGRAM_BOT_TOKEN || "";
const CHAT = process.env.TELEGRAM_CHAT_ID || env.TELEGRAM_CHAT_ID || "";
if (!TOKEN || !CHAT) {
  console.error("ERROR: TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID missing — not sending.");
  process.exit(1);
}

const date = process.argv[2] ?? new Date().toISOString().slice(0, 10);
const jsonPath = join(ROOT, ".tmp", `top39_final_${date}.json`);
const htmlPath = join(ROOT, ".tmp", "reports", `oracle-top39-bets-${date}.html`);

const payload = JSON.parse(readFileSync(jsonPath, "utf8"));
const rows = payload.selectedTop39 ?? [];
if (!rows.length) {
  console.error("ERROR: empty selectedTop39 — nothing to deliver.");
  process.exit(1);
}
const goalRich = rows.filter((c) => c.goalProfile === "goals-rich");

const fmt = (c, i) =>
  `${String(i).padStart(2, "0")}. ${c.home} v ${c.away} — ${c.market} @ ` +
  `${(c.bookOdds ?? c.odds ?? 0).toFixed(2)} | p${Math.round((c.modelProb ?? 0) * 100)}% ` +
  `EV +${((c.ev ?? 0) * 100 || 0).toFixed(1)}pp | ${c.tier ?? "?"}` +
  (c.lambdaBasis ? ` λ:${c.lambdaBasis}` : "") +
  (c.goalProfile === "goals-rich" ? " ⚽" : "");

// ── Caption (≤1024 chars) on the document itself ─────────────────────────────
const grCount = goalRich.length;
const avgEv = (rows.reduce((s, c) => s + (c.ev ?? 0), 0) / rows.length) * 100;
const caption =
  `🏆 ORACLE Top-39 — ${date} (engine v3 re-run, BTB doctrine)\n` +
  `⚽ Goal-rich aligned: ${grCount}/${rows.length} picks · avg EV +${avgEv.toFixed(1)}pp · ` +
  `${payload.fixturesAnalyzed ?? "?"} fixtures analyzed\n` +
  `De-vigged market prior + G1–G7 gates + base-rate anchoring (Gate 12) + ` +
  `Devil's-Advocate pass. Under-goals ban enforced. ⚽ = goals-rich pick.\n` +
  `Top 5:\n` +
  rows
    .slice(0, 5)
    .map((c, i) => fmt(c, i + 1))
    .join("\n");

// ── Full ranked list as text message(s), goals-rich section first ───────────
const sections = [];
if (goalRich.length) {
  sections.push(
    `⚽ GOALS-RICH PICKS (${grCount}) — high-probability, data-backed goal markets:\n` +
      goalRich.map((c) => fmt(c, rows.indexOf(c) + 1)).join("\n")
  );
}
const rest = rows.filter((c) => c.goalProfile !== "goals-rich");
for (let i = 0; i < rest.length; i += 14) {
  sections.push(
    `📋 FULL RANKED LIST (${i + 1}–${Math.min(i + 14, rest.length)} of ${rest.length} non-goal picks):\n` +
      rest
        .slice(i, i + 14)
        .map((c) => fmt(c, rows.indexOf(c) + 1))
        .join("\n")
  );
}

let okDoc = false;
if (existsSync(htmlPath)) {
  okDoc = await sendTelegramDocument(TOKEN, CHAT, htmlPath, caption);
}
console.log(`document delivered: ${okDoc}`);

for (const s of sections) {
  // Telegram hard cap 4096 chars per message.
  for (let i = 0; i < s.length; i += 3900) {
    await sendTelegramText(TOKEN, CHAT, s.slice(i, i + 3900));
  }
}
console.log(`delivered ${sections.length} text section(s) + document for ${date}`);
