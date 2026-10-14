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
import { existsSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync as gzipFileSync } from "node:zlib";
import { sendTelegramDocument } from "@oracle/notify";

/** gzip file→file at a fixed level (zlib.gzipSync only accepts buffers). */
function gzipSync(src, dest, level) {
  const buf = readFileSync(src);
  const zipped = gzipFileSync(buf, { level });
  writeFileSync(dest, zipped);
}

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

// ── Caption (≤1024 chars) on the document itself ─────────────────────────────
// [2026-09-05 Phase 1 — owner decision 5] Picks live ONLY in the HTML report.
// The caption carries the slate headline + P6 fresh-odds delta + booking code.
// NO enumerated picks list in Telegram text.
const grCount = goalRich.length;
const avgEv = (rows.reduce((s, c) => s + (c.ev ?? 0), 0) / rows.length) * 100;
const fixtureCount = payload.fixtureCount ?? new Set(rows.map((c) => `${c.home}|${c.away}`)).size;
const fillerCount = rows.filter((c) => c.fillerTier3).length;

// [P6 Mission 1] Fresh-odds delta (written by tools/refresher_odds_delta.py).
// Fail-open: absent artifact → honest "not run" line, never fabricated.
let deltaLine = "Fresh-odds delta: not re-verified this run";
try {
  const deltaPath = join(ROOT, ".tmp", `odds_delta_${date}.json`);
  if (existsSync(deltaPath)) {
    const d = JSON.parse(readFileSync(deltaPath, "utf8"));
    deltaLine =
      `Fresh-odds delta: kept ${d.kept ?? 0} · moved ${d.moved ?? 0} · changed ${d.changed ?? 0}` +
      ` · dropped ${d.dropped ?? 0} · unverified ${d.unverified ?? 0}`;
  }
} catch {
  /* fail-open */
}

// [Phase 5] Stake-free booking code (auto-fired when the report lands; written
// to .tmp/booking_{date}.json). Fail-open: absent → the code ships when ready.
let bookingLine = "Booking: pending";
try {
  const bookingPath = join(ROOT, ".tmp", `booking_${date}.json`);
  if (existsSync(bookingPath)) {
    const b = JSON.parse(readFileSync(bookingPath, "utf8"));
    if (b.code) {
      bookingLine = `Booking code: ${b.code}${b.loadUrl ? `\n🔗 ${b.loadUrl}` : ""}`;
    } else if (b.error) {
      bookingLine = `Booking: unavailable (${b.error})`;
    }
  }
} catch {
  /* fail-open */
}

const caption =
  `🏆 ORACLE daily slate — ${date} (engine v3, 50-pick unification)\n` +
  `⚽ Picks: ${rows.length} rows across ${fixtureCount} fixtures ` +
  `(${grCount} goal-rich, ${fillerCount} T3 fillers flagged) · avg EV +${avgEv.toFixed(1)}pp\n` +
  `📊 ${payload.fixturesAnalyzed ?? "?"} fixtures analyzed · ` +
  `index source: ${payload.indexSource ?? "sidecar"} · feed today ` +
  `${payload.feedHealth?.todayCount ?? "?"}/${payload.feedHealth?.itemCount ?? "?"}\n` +
  `${deltaLine}\n${bookingLine}\n` +
  `📌 Full ranked picks live ONLY in the attached HTML report — nothing enumerated here.`;

let okDoc = false;
if (existsSync(htmlPath)) {
  // [2026-09-05 Phase 0] Telegram documents >50MB are rejected (DocumentTooBig).
  // >40MB → auto-gzip (level 9) to a .html.gz sibling and send THAT instead —
  // gzip on the real 09-04 full-slate artifact measured 12.5× (54.7MB → 4.1MB).
  // A gzipped card still exceeds 50MB (pathological, near-incompressible) is
  // logged honestly and skipped — no Telegram failure recorded.
  const size = statSync(htmlPath).size;
  const GZIP_THRESHOLD_BYTES = 40 * 1024 * 1024;
  const MAX_DOCUMENT_BYTES = 50 * 1024 * 1024;
  let sendPath = htmlPath;
  let captionExtra = "";
  if (size > GZIP_THRESHOLD_BYTES) {
    const gzPath = `${htmlPath}.gz`;
    gzipSync(htmlPath, gzPath, 9);
    const gzSize = statSync(gzPath).size;
    console.log(
      `document gzip: ${size} bytes → ${gzPath} (${gzSize} bytes, ${(size / gzSize).toFixed(1)}× smaller)`
    );
    sendPath = gzPath;
    captionExtra = `\n📦 HTML is ${size} bytes (>40MB) — shipped gzipped as ${gzPath.split(/[\\/]/).pop()} (${gzSize} bytes).`;
    if (gzSize > MAX_DOCUMENT_BYTES) {
      console.log(
        `document skipped: ${gzPath} is ${gzSize} bytes (gzip still > 50MB Telegram cap)`
      );
      sendPath = null;
    }
  } else if (size > MAX_DOCUMENT_BYTES) {
    console.log(`document skipped: ${htmlPath} is ${size} bytes (> 50MB Telegram cap)`);
    sendPath = null;
  }
  if (sendPath) {
    // [2026-10-13 ledger fix] Same date-scoped, repo-anchored ledger as the worker's
    // top39 path: without these a service-cwd invocation records the delivery in
    // the wrong file and the repo ledger never shows it.
    okDoc = await sendTelegramDocument(TOKEN, CHAT, sendPath, caption + captionExtra, {
      deliveryDate: date,
      ledgerRoot: ROOT,
    });
  }
}
console.log(`document delivered: ${okDoc}`);
console.log(`caption-only delivery for ${date} — picks live in the HTML (owner decision 5)`);
