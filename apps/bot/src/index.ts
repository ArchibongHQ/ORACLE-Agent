/** @oracle/bot — Telegram bot for ORACLE with full admin + user command set.
 *
 *  ACL model:
 *    ADMIN — TELEGRAM_CHAT_ID (the owner, single power user)
 *    USER  — any TELEGRAM_USER_IDS entry (comma-separated chat IDs in .env)
 *
 *  ADMIN commands (full control):
 *    /run              Trigger the full daily analysis batch immediately
 *    /goals-run        Trigger the goals ACCA pipeline (scrape → funnel → 5 slips → Telegram)
 *    /resolve          Resolve yesterday's fixtures and compute CLV
 *    /scrape           Fire the SportyBet fixture scraper right now
 *    /kaggle           Trigger the weekly Kaggle dataset refresh on-demand
 *    /settings         Show active config flags (bankroll, features, API key status)
 *    /config KEY VALUE Write a key=value pair to .env and hot-reload config
 *    /errors           Show AgentErrors from the last batch manifest
 *    /cost             Show LLM/API cost + ceiling from the last batch
 *    /validate         Check which required API keys are missing
 *    /coverage         List CLV-eligible and priority leagues
 *    /lineups          Show lineup data freshness
 *
 *  USER + ADMIN commands (read / analysis):
 *    /today            Today's picks summary (fixture count, actionable picks, booking code)
 *    /goals            Goals ACCA status — slip leg counts, booking state, age of last run
 *    /yesterday        Yesterday's resolved fixtures + realised CLV
 *    /picks            Today's board legs (TOP39) from the engine's method file
 *    /candidates [N]   SFPT bet candidates from the fixtures snapshot (default 40)
 *    /acca [N]         SFPT accumulator, top N legs (default 10)
 *    /adjudicate <picks>  KEEP / MODIFY / REMOVE verdicts on pasted picks
 *    /keys <Home v Away>  Priceable market keys for one fixture
 *    <free text>       Plain English: Sonnet 5.5 plans over a fixed action registry
 *    /report [date]    Send HTML report as a file (today or YYYY-MM-DD)
 *    /fixtures [date]  Send the raw scrape-fixtures report on demand (today or YYYY-MM-DD)
 *    /status           Worker heartbeat — last batch time, records, state
 *    /analyze <Home vs Away> [league]   Ad-hoc fixture analysis
 *    /punt <CODE>      Counter-analyse a SportyBet booking code
 *    <CODE>            Bare booking code — same as /punt <CODE>
 *    /help             List all commands available to you
 */

import { execFile } from "node:child_process";
import {
  appendFileSync,
  createWriteStream,
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  statSync,
  writeFileSync,
} from "node:fs";
import https from "node:https";
import { basename, dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import type { BatchSummary } from "@oracle/notify";
import {
  buildNotifiers,
  formatSummaryText,
  notifyAll,
  sendTelegramDocument,
  sendTelegramText,
  summarizeBatch,
} from "@oracle/notify";
import {
  buildConfig,
  CLV_ELIGIBLE_LEAGUES,
  callClaudeCli,
  fetchFixtureByName,
  fetchTodaysFixtures,
  findSidecarDetail,
  formatChunks,
  formatPuntResult,
  generateAndWriteFixtureWorkbook,
  isBareBookingCode,
  listFixtureReportFiles,
  loadEnv,
  loadSportyBetIndex,
  markFulfilled,
  ORACLE_PRIORITY_LEAGUES,
  parsePastedPicks,
  resolveDay,
  resolvePicks,
  resolvePythonBin,
  runAnalysis,
  runPuntAnalysis,
  runSfptChat,
  type SfptAuditEntry,
  type SfptChatDeps,
  SLIP_LABELS,
  validateConfig,
} from "@oracle/runtime";
import { GBrainAdapter } from "@oracle/storage";
import { PollFailureTracker, pollBackoffWithJitter, stderrLogSizeNote } from "./pollHealth.js";
import { collectHtmlParts, findAuditHtml, findDeliverableHtml } from "./reportFiles.js";

// ── Human-in-loop gate (Phase 5 #1) ──────────────────────────────────────────
// When auto-booking is enabled, ORACLE must NOT place a live stake without
// explicit admin confirmation. A pending booking is stored here for 60 seconds;
// the admin must reply /confirm YES (or /confirm NO) to proceed or cancel.

interface PendingBooking {
  summary: BatchSummary;
  expiresAt: number;
}

const pendingBookings = new Map<string, PendingBooking>();

/** Store a pending booking for the given chatId. Expires after 60 s. */
function setPendingBooking(chatId: string, summary: BatchSummary): void {
  pendingBookings.set(chatId, { summary, expiresAt: Date.now() + 60_000 });
}

function popPendingBooking(chatId: string): BatchSummary | null {
  const entry = pendingBookings.get(chatId);
  pendingBookings.delete(chatId);
  if (!entry || Date.now() > entry.expiresAt) return null;
  return entry.summary;
}

/** A natural-English request that must be confirmed (`/confirm YES`) before it runs. */
interface PendingAction {
  desc: string;
  run: () => Promise<void>;
  expiresAt: number;
}
const pendingActions = new Map<string, PendingAction>();

function setPendingAction(chatId: string, desc: string, run: () => Promise<void>): void {
  pendingActions.set(chatId, { desc, run, expiresAt: Date.now() + 60_000 });
}

function popPendingAction(chatId: string): PendingAction | null {
  const entry = pendingActions.get(chatId);
  pendingActions.delete(chatId);
  if (!entry || Date.now() > entry.expiresAt) return null;
  return entry;
}

const __dir = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dir, "../../..");
const DB_PATH = join(ROOT, ".tmp/gbrain");
// [2026-09-24 — test/production heartbeat-path leak fix] Same env overrides as
// the worker's workerUtils.ts: a test runner points these at its own tmp path
// so a suite can never stamp the LIVE heartbeat files. Production leaves both
// unset (the ROOT-anchored defaults below are unchanged).
const HEARTBEAT_FILE =
  process.env.ORACLE_HEARTBEAT_FILE?.trim() || join(ROOT, ".tmp", "worker_heartbeat.json");
const BOT_HEARTBEAT_FILE =
  process.env.ORACLE_BOT_HEARTBEAT_FILE?.trim() || join(ROOT, ".tmp", "bot_heartbeat.json");
const REPORTS_DIR = join(ROOT, ".tmp/reports");
// [C6] Independent-audit HTML lives beside the board artifacts, never mixed
// into them — the audit is the cross-check, sent after the board.
const AUDIT_DIR = join(ROOT, ".tmp", "audit");
const ENV_PATH = join(ROOT, ".env");

let env = loadEnv(ENV_PATH);

/** Builds the (home, away) -> eventId resolver summarizeBatch needs to populate
 *  ActionablePick.eventId — without it bookAccumulator skips every leg (no
 *  eventId means no SportyBet event lookup). Null when today's sidecar is
 *  missing/stale; callers degrade to no eventId, same as before this existed. */
async function buildEventIdResolver(): Promise<
  ((home: string, away: string) => string | undefined) | undefined
> {
  const index = await loadSportyBetIndex(new Date().toISOString().slice(0, 10));
  if (!index) return undefined;
  return (home, away) => findSidecarDetail(index.detailByKey, home, away)?.eventId;
}

const API = (token: string, method: string) => `https://api.telegram.org/bot${token}/${method}`;

// Node's global fetch (undici) pools TLS connections and ignores a `Connection:
// close` request header (it's a forbidden header). On some networks a pooled
// socket is silently RST between requests, so every reused call fails with
// "fetch failed" — observed live as the bot's getUpdates poll dying on every
// request after the first. Routing Telegram calls through node:https with a
// keepAlive:false agent forces a genuinely fresh connection per request, which
// is the one shape that works here.
const NO_KEEPALIVE_AGENT = new https.Agent({ keepAlive: false });

/** Telegram API call on a fresh (non-pooled) HTTPS connection. Returns parsed JSON. */
function tgRequest(
  url: string,
  opts: { method?: string; body?: string; timeoutMs?: number } = {}
): Promise<unknown> {
  const { method = "GET", body, timeoutMs = 15_000 } = opts;
  return new Promise((resolve, reject) => {
    const req = https.request(
      new URL(url),
      {
        method,
        agent: NO_KEEPALIVE_AGENT,
        timeout: timeoutMs,
        headers: body
          ? { "content-type": "application/json", "content-length": Buffer.byteLength(body) }
          : {},
      },
      (res) => {
        let data = "";
        res.setEncoding("utf8");
        res.on("data", (c) => {
          data += c;
        });
        res.on("end", () => {
          try {
            resolve(JSON.parse(data));
          } catch (err) {
            reject(err instanceof Error ? err : new Error(String(err)));
          }
        });
      }
    );
    req.on("error", reject);
    req.on("timeout", () => req.destroy(new Error("request timeout")));
    if (body) req.write(body);
    req.end();
  });
}

// ── ACL ───────────────────────────────────────────────────────────────────────

function getAdminId(): string {
  return env.TELEGRAM_CHAT_ID ?? "";
}

function getUserIds(): Set<string> {
  const raw = env.TELEGRAM_USER_IDS ?? "";
  const ids = raw
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  return new Set([getAdminId(), ...ids]);
}

function isAdmin(chatId: string): boolean {
  return chatId === getAdminId();
}

function isAllowed(chatId: string): boolean {
  return getUserIds().has(chatId);
}

// ── Telegram primitives ───────────────────────────────────────────────────────

const TOKEN = () => env.TELEGRAM_BOT_TOKEN ?? "";
const CHAT_ID = () => getAdminId();

async function sendTo(chatId: string, text: string): Promise<void> {
  // [v2-P1 F-02] Was a private tgRequest POST to api.telegram.org, bypassing
  // @oracle/notify — bot-originated sends were invisible to the shared retry
  // policy and 429 handling. Now delegates; replies are interactive and always
  // send (no ledger — the ledger lives in the document path only).
  const token = TOKEN();
  if (!token) return;
  await sendTelegramText(token, chatId, text);
}

/** Send long text as <=4000-char chunks (Telegram's limit is 4096) on line boundaries. */
async function sendChunks(chatId: string, text: string): Promise<void> {
  for (const chunk of formatChunks(text, 4000)) {
    if (chunk.trim()) await sendTo(chatId, chunk);
  }
}

async function sendMessage(text: string): Promise<void> {
  await sendTo(CHAT_ID(), text);
}

async function sendDocumentTo(chatId: string, filePath: string, caption: string): Promise<void> {
  // [v2-P1 F-02] Was a private fetch POST, bypassing @oracle/notify (no
  // retry policy, no ledger). Now delegates — the shared transport enforces
  // the SINGLE-DELIVERY LAW (refuses oracle-fixtures-markets-*) and the
  // date-scoped ledger, so a bot /report re-send can never double-deliver.
  const token = TOKEN();
  if (!token || !existsSync(filePath)) return;
  await sendTelegramDocument(token, chatId, filePath, caption, {
    deliveryDate: new Date().toISOString().slice(0, 10),
    ledgerRoot: ROOT,
  });
}

/** Send a split fixture-report file set (fixtures file + 0..n markets parts)
 *  sequentially with part-numbered captions. */
async function sendReportFiles(
  chatId: string,
  files: { fixturesPath: string; marketsPaths: string[] },
  baseCaption: string
): Promise<void> {
  const total = 1 + files.marketsPaths.length;
  const partCount = files.marketsPaths.length;
  await sendDocumentTo(chatId, files.fixturesPath, `${baseCaption} [file 1/${total}]`);
  for (let i = 0; i < files.marketsPaths.length; i++) {
    await sendDocumentTo(
      chatId,
      files.marketsPaths[i] as string,
      `${baseCaption} — markets [file ${i + 2}/${total}${partCount > 1 ? `, part ${i + 1} of ${partCount}` : ""}]`
    );
  }
}

// ── Heartbeat helpers ─────────────────────────────────────────────────────────

interface HeartbeatEntry {
  at: string;
  trigger?: string;
  fixtures?: number;
  records?: number;
  halted?: boolean;
  date?: string;
  candidates?: number;
  resolved?: number;
}

function readHeartbeat(): Record<string, HeartbeatEntry> {
  try {
    return JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as Record<string, HeartbeatEntry>;
  } catch {
    return {};
  }
}

function latestManifest(): Record<string, unknown> | null {
  try {
    const files = readdirSync(join(ROOT, ".tmp/manifests"))
      .filter((f) => f.endsWith(".json"))
      .sort()
      .reverse();
    if (!files[0]) return null;
    return JSON.parse(readFileSync(join(ROOT, ".tmp/manifests", files[0]), "utf8")) as Record<
      string,
      unknown
    >;
  } catch {
    return null;
  }
}

// ── Worker process check ──────────────────────────────────────────────────────

function checkWorkerProcess(): Promise<boolean> {
  return new Promise((resolve) => {
    execFile(
      "powershell",
      [
        "-Command",
        "Get-Process node -ErrorAction SilentlyContinue | Measure-Object | Select-Object -ExpandProperty Count",
      ],
      (err, stdout) => resolve(!err && parseInt(stdout.trim(), 10) > 0)
    );
  });
}

// ── Help text ─────────────────────────────────────────────────────────────────

function helpText(forAdmin: boolean): string {
  const user = [
    "*ORACLE*\n",
    "Just type what you want in plain English. Examples:",
    "• best picks, top 30",
    "• an acca of 12 legs",
    "• check my picks (paste them, one per line: Home v Away - market - selection @odds)",
    "• keys for Man City v Brighton",
    "Attach a fixtures .json or .json.gz file and I will run the engine on it.",
    "",
    "*Commands*",
    "/candidates \\[N\\] — SFPT bet candidates from the fixtures snapshot (default 40)",
    "/acca \\[N\\] — SFPT accumulator, top N legs (default 10)",
    "/adjudicate _picks_ — KEEP / MODIFY / REMOVE verdicts on your pasted picks",
    "/keys _Home v Away_ — priceable market keys for one fixture",
    "/picks — Today's board legs",
    "/today — Today's picks summary with fixture count, actionable picks, and booking code",
    "/goals — Today's goals ACCA slips (top picks, lottery)",
    "/yesterday — Yesterday's resolved fixtures and realised CLV scores",
    "/analyze _Home vs Away_ \\[league\\] — Run an ad-hoc analysis on any fixture right now",
    "/punt _CODE_ — Load a SportyBet slip, counter-analyse every leg, return an adjusted code",
    "",
    "*Reports & Status*",
    "/report \\[YYYY-MM-DD\\] — Receive the HTML analysis report as a file (defaults to today)",
    "/fixtures \\[YYYY-MM-DD\\] — Receive the raw scrape-fixtures report (odds, stats, news, full markets) — generates on demand if not already on disk",
    "/status — Worker heartbeat: last run time, records stored, goals ACCA state",
    "",
    "*Help*",
    "/help — Show this message",
  ];

  const admin = [
    "",
    "─────────────────────",
    "*Admin Commands*",
    "/run — Trigger the full daily analysis batch immediately",
    "/goals-run — Trigger the goals ACCA pipeline right now (scrape → funnel → slips → Telegram)",
    "/confirm YES|NO — Confirm or cancel a pending SportyBet booking (60 s window after /run)",
    "/scrape — Fire the SportyBet fixture scraper right now (pre-batch)",
    "/resolve — Resolve yesterday's fixtures and compute CLV",
    "/kaggle — Trigger the weekly Kaggle dataset refresh on-demand",
    "/settings — Show active config: bankroll, features on/off, API key status",
    "/config _KEY_ _VALUE_ — Write a .env key live (e.g. /config BANKROLL 2000)",
    "/errors — Show any AgentErrors from the last batch run",
    "/cost — Show LLM/API cost and ceiling from the last batch",
    "/validate — Check which required API keys are missing",
    "/coverage — List CLV-eligible and priority leagues",
    "/lineups — Show how fresh the lineup data is",
  ];

  return forAdmin ? [...user, ...admin].join("\n") : user.join("\n");
}

// ══════════════════════════════════════════════════════════════════════════════
// USER COMMANDS
// ══════════════════════════════════════════════════════════════════════════════

async function handleHelp(chatId: string): Promise<void> {
  await sendTo(chatId, helpText(isAdmin(chatId)));
}

async function handleStatus(chatId: string): Promise<void> {
  const hb = readHeartbeat();
  const batch = hb.lastBatch;
  const resolve = hb.lastResolve;
  const gb = hb.lastGoalsBatch as
    | { at?: string; topPicksLegs?: number; lotteryLegs?: number }
    | undefined;
  const lines: string[] = ["*ORACLE Status*\n"];

  if (batch) {
    const age = Math.round((Date.now() - new Date(batch.at).getTime()) / 60_000);
    lines.push(
      `📦 *Last batch:* ${batch.at.slice(0, 16).replace("T", " ")} UTC _(${age}m ago)_\n` +
        `   Trigger: ${String(batch.trigger ?? "?")} | Fixtures: ${String(batch.fixtures ?? "?")} | Records: ${String(batch.records ?? "?")}` +
        (batch.halted ? "\n   ⚠️ Cost cap halted batch early" : "")
    );
  } else {
    lines.push("📦 No batch recorded yet.");
  }

  if (gb?.at) {
    const gbAge = Math.round((Date.now() - new Date(gb.at).getTime()) / 60_000);
    lines.push(
      `\n⚽ *Last goals ACCA:* ${gb.at.slice(0, 16).replace("T", " ")} UTC _(${gbAge}m ago)_\n` +
        `   Top Picks: ${String(gb.topPicksLegs ?? 0)} | Lottery: ${String(gb.lotteryLegs ?? 0)}`
    );
  } else {
    lines.push("\n⚽ No goals ACCA run recorded. Use /goals-run (admin) or wait for 09:40 WAT.");
  }

  if (resolve) {
    lines.push(
      `\n🔍 *Last resolve:* ${String(resolve.date ?? "?")}\n` +
        `   Candidates: ${String(resolve.candidates ?? "?")} | Resolved: ${String(resolve.resolved ?? "?")}`
    );
  }

  const workerRunning = await checkWorkerProcess();
  lines.push(
    `\n${workerRunning ? "🟢" : "🔴"} Worker daemon: ${workerRunning ? "running" : "stopped"}`
  );

  await sendTo(chatId, lines.join("\n"));
}

async function handleToday(chatId: string): Promise<void> {
  const today = new Date().toISOString().slice(0, 10);
  const hb = readHeartbeat();
  const batch = hb.lastBatch;
  const batchDate = batch?.at?.slice(0, 10);

  if (batchDate !== today) {
    await sendTo(
      chatId,
      `ℹ️ No batch for today (${today}) yet.\nLast run: ${batchDate ?? "never"}.\n\n` +
        (isAdmin(chatId) ? "Use /run to trigger now." : "Check back after 09:00.")
    );
    return;
  }

  const reportPath = join(REPORTS_DIR, `oracle-${today}.html`);
  const hasReport = existsSync(reportPath);

  await sendTo(
    chatId,
    `📅 *Today (${today})*\n` +
      `Fixtures analysed: ${String(batch?.fixtures ?? "?")}\n` +
      `Records stored: ${String(batch?.records ?? "?")}\n` +
      (batch?.halted ? "⚠️ Cost cap halted batch early\n" : "") +
      (hasReport ? "\nUse /report to get the full HTML report." : "\nNo report file yet.")
  );
}

async function handleYesterday(chatId: string): Promise<void> {
  const hb = readHeartbeat();
  const resolve = hb.lastResolve;

  if (!resolve) {
    await sendTo(chatId, "ℹ️ No resolution data yet. Fixtures are resolved at 14:00 daily.");
    return;
  }

  const lines = [
    `🔍 *Yesterday's Results (${String(resolve.date ?? "?")})*`,
    `Candidates: ${String(resolve.candidates ?? "?")}`,
    `Resolved: ${String(resolve.resolved ?? "?")}`,
    `Unresolved: ${String((resolve.candidates ?? 0) - (resolve.resolved ?? 0))}`,
  ];

  await sendTo(chatId, lines.join("\n"));
}

/** [2026-10-28] Today's board legs (slips.TOP39) from the engine's method file.
 *  Null when the file is absent/unreadable so /picks falls back to heartbeat counts. */
function readBoardLines(today: string): string[] | null {
  try {
    const file = join(ROOT, ".tmp", "oracle_engine", `method_${today}.json`);
    if (!existsSync(file)) return null;
    const doc = JSON.parse(readFileSync(file, "utf8")) as {
      slips?: { TOP39?: Array<Record<string, unknown>> };
      records?: Array<{ eventId?: string; home?: string; away?: string }>;
    };
    const legs = doc.slips?.TOP39;
    if (!Array.isArray(legs) || !legs.length) return null;
    const names = new Map<string, string>();
    for (const r of doc.records ?? []) {
      if (r.eventId && r.home && r.away) names.set(r.eventId, `${r.home} v ${r.away}`);
    }
    return legs.map((l, i) => {
      const ko = typeof l.kickoff_utc === "string" ? new Date(l.kickoff_utc) : null;
      const hhmm =
        ko && !Number.isNaN(ko.getTime())
          ? new Date(ko.getTime() + 3_600_000).toISOString().slice(11, 16)
          : "--:--";
      const fixture = names.get(String(l.eventId ?? "")) ?? String(l.eventId ?? "?");
      return `${i + 1}. ${hhmm} | ${fixture} | ${String(l.type_key ?? "?")} @${String(l.odds ?? "?")}`;
    });
  } catch {
    return null;
  }
}

async function handlePicks(chatId: string): Promise<void> {
  const today = new Date().toISOString().slice(0, 10);
  const board = readBoardLines(today);
  if (board) {
    await sendChunks(
      chatId,
      [`Board ${today}: ${board.length} legs (kickoff WAT)`, ...board].join("\n")
    );
    return;
  }
  const hb = readHeartbeat();
  const batch = hb.lastBatch;
  const batchDate = batch?.at?.slice(0, 10);

  if (batchDate !== today) {
    await sendTo(
      chatId,
      `ℹ️ No board for today yet. Last batch was on ${batchDate ?? "unknown"}.\n` +
        (isAdmin(chatId)
          ? "Use /run to trigger a fresh batch."
          : "Picks will be available after the 09:00 run.")
    );
    return;
  }

  await sendTo(
    chatId,
    `📋 *Picks — ${today}*\n` +
      `Fixtures: ${String(batch?.fixtures ?? "?")} | Records: ${String(batch?.records ?? "?")}\n\n` +
      "Use /report to download the full annotated HTML report."
  );
}

async function handleGoals(chatId: string): Promise<void> {
  const today = new Date().toISOString().slice(0, 10);
  const hb = readHeartbeat();
  const gb = hb.lastGoalsBatch as
    | {
        at?: string;
        trigger?: string;
        analysed?: number;
        topPicksLegs?: number;
        lotteryLegs?: number;
        target?: number;
        topPicksBooked?: boolean;
        lotteryBooked?: boolean;
      }
    | undefined;

  if (!gb) {
    await sendTo(
      chatId,
      `ℹ️ No goals ACCA run recorded yet.\n` +
        (isAdmin(chatId)
          ? "Use /goals-run to trigger now (scrape → funnel → slips)."
          : "Goals slips are sent at 09:40 WAT daily.")
    );
    return;
  }

  const gbDate = gb.at?.slice(0, 10);
  const age = gb.at ? Math.round((Date.now() - new Date(gb.at).getTime()) / 60_000) : null;
  const isToday = gbDate === today;

  const lines = [
    `⚽ *Goals ACCA — ${gbDate ?? "?"}*${isToday ? " ✅ today" : " ⚠️ not today"}`,
    `Run: ${gb.trigger ?? "?"} | ${age !== null ? `${age}m ago` : ""}`,
    `Analysed: ${String(gb.analysed ?? "?")} fixtures`,
    ``,
    `*Slips*`,
    `🎯 Top Picks: ${String(gb.topPicksLegs ?? 0)} legs${gb.topPicksBooked ? " · booked ✅" : ""}`,
    `🎰 Lottery: ${String(gb.lotteryLegs ?? 0)}/${String(gb.target ?? 39)} legs${gb.lotteryBooked ? " · booked ✅" : ""}`,
    // EP2-2 (owner ruling 2026-09-28): Output 3 / Output 4 / mini-ACCA are
    // retired — never printed here again. Do not re-add these lines.
  ];

  if (!isToday) {
    lines.push(
      ``,
      isAdmin(chatId)
        ? `_Last run was ${gbDate ?? "unknown"}. Use /goals-run to trigger today's run._`
        : `_Goals slips fire daily at 09:40 WAT._`
    );
  }

  await sendTo(chatId, lines.join("\n"));
}

/** Send HTML files sequentially, numbering them when there is more than one. */
async function sendHtmlFiles(chatId: string, files: string[], baseCaption: string): Promise<void> {
  const total = files.length;
  for (let i = 0; i < total; i++) {
    const suffix = total > 1 ? ` [part ${i + 1}/${total}]` : "";
    await sendDocumentTo(chatId, files[i] as string, `${baseCaption}${suffix}`);
  }
}

/** /report — the analysed HTML report as a file.
 *
 *  HTML is the answer at EVERY step; spreadsheets are a genuine last resort:
 *    1. an engine-decision report already on disk;
 *    2. a fixtures-markets HTML page already on disk;
 *    3. generate one fresh from today's scrape (no LLM credits) and send HTML;
 *    4. only when no HTML can be produced at all, the raw .xlsx set.
 *
 *  Step 3 is the everyday path when /report is asked before the morning batch:
 *  it analyses what was already scraped and returns HTML, which is exactly what
 *  a report request means. */
async function handleReport(chatId: string, dateArg?: string): Promise<void> {
  const today = new Date().toISOString().slice(0, 10);
  const date = dateArg && /^\d{4}-\d{2}-\d{2}$/.test(dateArg) ? dateArg : today;

  const existing = findDeliverableHtml(REPORTS_DIR, date);
  if (existing.length) {
    await sendHtmlFiles(chatId, existing, `ORACLE report — ${date}`);
    // [C6] The independent audit follows the board, never replaces it — an
    // unrendered audit is silence (the board already shipped), never an error.
    const audit = findAuditHtml(AUDIT_DIR, date);
    if (audit.length) {
      await sendHtmlFiles(chatId, audit, `ORACLE independent audit — ${date}`);
    }
    return;
  }

  await sendTo(chatId, `⏳ No HTML report for ${date} yet — analysing today's scrape now…`);
  let generated: string[] = [];
  let fixtureCount: number | null = null;
  try {
    const result = await generateAndWriteFixtureWorkbook(date, REPORTS_DIR);
    if (result) {
      fixtureCount = result.fixtureCount;
      generated = result.htmlPartPaths.length
        ? result.htmlPartPaths
        : collectHtmlParts(result.htmlPagePath);
    }
  } catch (err) {
    process.stderr.write(
      `[bot] /report HTML generation failed: ${err instanceof Error ? err.message : String(err)}\n`
    );
  }

  if (generated.length) {
    await sendHtmlFiles(
      chatId,
      generated,
      `ORACLE report — ${date} (${fixtureCount ?? "?"} fixtures analysed)`
    );
    return;
  }

  // Last resort ONLY — never the first answer (see the reported bug above).
  const onDisk = await listFixtureReportFiles(date, REPORTS_DIR);
  if (onDisk) {
    await sendReportFiles(
      chatId,
      onDisk,
      `ORACLE raw scrape files — ${date} (HTML unavailable for this date)`
    );
    return;
  }

  await sendTo(
    chatId,
    `ℹ️ No report data for ${date} — SportyBet hasn't been scraped for that date. ${isAdmin(chatId) ? "Use /scrape to run scrape → analysis → HTML report." : "Check back after the next scrape."}`
  );
}

/** On-demand raw-fixture-data report (the scrape report, distinct from /report's
 *  engine-decision report) — fires immediately whenever asked, not just on the
 *  worker's 00:00/08:30 cron ticks. Generates it fresh from today's SportyBet
 *  sidecar when no file is already sitting on disk, so the request never comes
 *  back empty just because the cron tick hasn't fired yet. */
async function handleFixturesReport(chatId: string, dateArg?: string): Promise<void> {
  const today = new Date().toISOString().slice(0, 10);
  const date = dateArg && /^\d{4}-\d{2}-\d{2}$/.test(dateArg) ? dateArg : today;
  const onDisk = await listFixtureReportFiles(date, REPORTS_DIR);
  if (onDisk) {
    await sendReportFiles(chatId, onDisk, `ORACLE daily fixtures — ${date}`);
    return;
  }

  await sendTo(chatId, `⏳ Generating fixtures report for ${date}…`);
  try {
    const result = await generateAndWriteFixtureWorkbook(date, REPORTS_DIR);
    if (!result) {
      await sendTo(chatId, `ℹ️ No SportyBet fixtures found for ${date}.`);
      return;
    }
    await sendReportFiles(
      chatId,
      result,
      `ORACLE daily fixtures — ${date} (${result.fixtureCount} fixtures)`
    );
  } catch (err) {
    await sendTo(
      chatId,
      `⚠️ Fixtures report failed: ${err instanceof Error ? err.message : String(err)}`
    );
  }
}

async function handleAnalyze(chatId: string, query: string, league?: string): Promise<void> {
  const parts = query.match(/^(.+?)\s+vs\.?\s+(.+)$/i);
  if (!parts) {
    await sendTo(chatId, "⚠️ Format: `/analyze Home vs Away` or `/analyze Home vs Away, League`");
    return;
  }
  const home = parts[1]!.trim();
  const away = parts[2]!.trim();

  await sendTo(chatId, `⏳ Fetching odds for *${home} vs ${away}*…`);

  const config = buildConfig(env);
  const job = await fetchFixtureByName(home, away, config.oddsApiKey, league);

  if (!job) {
    await sendTo(
      chatId,
      `❌ Could not find live odds for *${home} vs ${away}*.\nTry adding a league hint: \`/analyze ${home} vs ${away}, Premier League\``
    );
    return;
  }

  await sendTo(chatId, `⚙️ Analysing *${home} vs ${away}*…`);
  const storage = new GBrainAdapter(DB_PATH);
  try {
    const { batch } = await runAnalysis([job], { storage, config }, { trigger: "manual" });
    const summary = summarizeBatch(batch, undefined, await buildEventIdResolver());
    await sendTo(chatId, formatSummaryText(summary));
  } catch (err) {
    await sendTo(chatId, `⚠️ Analysis failed: ${err instanceof Error ? err.message : String(err)}`);
  } finally {
    await storage.close();
  }
}

async function handlePunt(chatId: string, code: string): Promise<void> {
  await sendTo(chatId, `⏳ Analysing \`${code}\`…`);
  const storage = new GBrainAdapter(DB_PATH);
  try {
    const config = buildConfig(env);
    const result = await runPuntAnalysis(code, { storage, config });
    let fulfilledNote = "";
    if (result.oracleCode) {
      const slipIdx = markFulfilled(ROOT, code);
      if (slipIdx !== null) fulfilledNote = `\n\n_Logged against: ${SLIP_LABELS[slipIdx]}_`;
    }
    await sendTo(chatId, formatPuntResult(result) + fulfilledNote);
  } catch (err) {
    await sendTo(
      chatId,
      `⚠️ Punt analysis failed: ${err instanceof Error ? err.message : String(err)}`
    );
  } finally {
    await storage.close();
  }
}

// ══════════════════════════════════════════════════════════════════════════════
// ADMIN COMMANDS
// ══════════════════════════════════════════════════════════════════════════════

async function handleRun(chatId: string): Promise<void> {
  await sendTo(chatId, "⚙️ *Triggering daily batch…* This may take 1–3 minutes.");

  const storage = new GBrainAdapter(DB_PATH);
  const config = buildConfig(env);

  try {
    const newsKey = config.enableNewsIntel ? config.perplexityApiKey : undefined;
    const newsStorage = config.enableNewsIntel ? storage : undefined;
    const { jobs } = await fetchTodaysFixtures(
      config.oddsApiKey,
      config.enableWebSearchOddsFallback,
      config.geminiApiKey,
      config.footballDataApiKey,
      newsKey,
      config.sharpApiIoKey,
      config.apiFootballKey,
      config.oddsApiIoKey,
      config.oddsPapiKey,
      config.sportsGameOddsKey,
      config.maxFixturesPerRun,
      newsStorage,
      config.webOddsMinConsensus,
      config.webOddsVarianceThreshold
    );

    if (!jobs.length) {
      await sendTo(chatId, "ℹ️ No fixtures found for today.");
      await storage.close();
      return;
    }

    const { batch } = await runAnalysis(jobs, { storage, config }, { trigger: "manual" });

    const summary = summarizeBatch(batch, undefined, await buildEventIdResolver());

    await sendTo(chatId, formatSummaryText(summary));

    const notifiers = buildNotifiers(env);
    if (notifiers.length) await notifyAll(notifiers, summary);

    // [2026-08-22 owner fix A] A Telegram /run must ALSO produce the full
    // SportyBet scrape + consolidated fixtures-markets HTML report — previously
    // it only ran the API-based analysis and sent a text summary, so "triggered
    // from Telegram" never delivered the report. Fire-and-forget one-shot of
    // the worker's acquire+report chain (same pattern as handleGoalsRun); its
    // own daily-delivered guard makes it a no-op if today's report already went.
    try {
      // [2026-08-22 OOM fix] The 814-fixture report generation OOMs at a 2 GB
      // old-space cap (confirmed live: "Reached heap limit" at ~2.1 GB during
      // generateAndWriteFixtureWorkbook) — 4096 MB lets V8 GC under pressure
      // instead of dying silently mid-render and losing the day's report.
      const workerDist = join(ROOT, "apps", "worker", "dist", "index.js");
      execFile(
        process.execPath,
        ["--max-old-space-size=4096", workerDist, "--run-acquire-and-report"],
        { cwd: ROOT },
        async (err) => {
          if (err) {
            await sendTo(
              chatId,
              `⚠️ Scrape/report chain failed: \`${err.message.slice(0, 300)}\`
Check worker logs.`
            );
          } else {
            await sendTo(chatId, "✅ Scrape complete — fixtures & markets HTML report sent.");
          }
        }
      );
    } catch {
      /* never block the summary on the spawn */
    }

    // Phase 5 #1 — Human-in-loop gate before irreversible stake placement.
    // Do NOT auto-book. Instead, ask for explicit confirmation within 60 s.
    if (env.ENABLE_SPORTYBET_BOOKING === "true" && summary.actionable.length > 0) {
      setPendingBooking(chatId, summary);
      await sendTo(
        chatId,
        `⚠️ *Booking pending — irreversible action*\n` +
          `${summary.actionable.length} pick(s) ready to book on SportyBet.\n\n` +
          `Reply within 60 s:\n` +
          `• \`/confirm YES\` — place the accumulator now\n` +
          `• \`/confirm NO\` — cancel (no booking made)`
      );
    }
  } catch (err) {
    await sendTo(chatId, `⚠️ Batch failed: ${err instanceof Error ? err.message : String(err)}`);
  } finally {
    await storage.close();
  }
}

async function handleGoalsRun(chatId: string): Promise<void> {
  await sendTo(
    chatId,
    "⚽ *Triggering goals ACCA run…*\nScrape → funnel → 5 slips → Telegram. Takes 2–5 min."
  );
  const workerDist = join(ROOT, "apps", "worker", "dist", "index.js");
  // --max-old-space-size=4096: this box SIGKILLs the default-heap goals run mid-funnel
  // (Windows OOM — see oracle_turbo_oom_windows memory), and the fixture-report path
  // confirmed live 2026-08-22 that even 2 GB is not enough for full-slate generation
  // ("Reached heap limit" at ~2.1 GB). 4 GB lets V8 GC under pressure instead of the
  // process being killed before reaching slip dispatch / report delivery.
  execFile(
    process.execPath,
    ["--max-old-space-size=4096", workerDist, "--run-goals-now"],
    { cwd: ROOT },
    async (err) => {
      if (err) {
        await sendTo(
          chatId,
          `⚠️ Goals run failed: \`${err.message.slice(0, 300)}\`\nCheck worker logs.`
        );
      } else {
        await sendTo(
          chatId,
          "✅ Goals ACCA run complete — slips sent to Telegram. Use /goals for the summary."
        );
      }
    }
  );
}

/** /scrape — the FULL chain: scrape SportyBet → analyse the slate → send the HTML report.
 *
 *  Previously this ran tools/scrape_fixtures.py alone and only texted the raw
 *  scrape summary, so "/scrape" produced a notification and never a report
 *  (reported 2026-09-26). The worker's own --run-acquire-and-report one-shot is
 *  the chain that already works end to end — SportyBet scrape → Parquet lake →
 *  unified batch analysis → engine top-39 render → Telegram delivery — so
 *  /scrape now drives exactly that, then sends the rendered HTML to the
 *  REQUESTING chat (the worker's own notifier only reaches the admin chat).
 *
 *  4 GB heap: this box SIGKILLs the default heap mid-render on a full slate —
 *  same reason handleRun/handleGoalsRun pass --max-old-space-size. */
async function handleScrape(chatId: string): Promise<void> {
  const date = new Date().toISOString().slice(0, 10);
  await sendTo(
    chatId,
    "🔍 *Scraping SportyBet → analysing the slate → building the HTML report…*\nThis takes 2–5 minutes."
  );

  const workerDist = join(ROOT, "apps", "worker", "dist", "index.js");
  execFile(
    process.execPath,
    ["--max-old-space-size=4096", workerDist, "--run-acquire-and-report"],
    { cwd: ROOT, maxBuffer: 32 * 1024 * 1024 },
    async (err, stdout) => {
      if (err) {
        await sendTo(
          chatId,
          `⚠️ Scrape/analyse chain failed:\n\`\`\`\n${err.message.slice(0, 400)}\n\`\`\`\nCheck worker logs.`
        );
        return;
      }

      const html = findDeliverableHtml(REPORTS_DIR, date);
      if (html.length) {
        await sendHtmlFiles(chatId, html, `ORACLE report — ${date}`);
        // [C6] Same after-the-board audit follow-on as the on-disk path above.
        const audit = findAuditHtml(AUDIT_DIR, date);
        if (audit.length) {
          await sendHtmlFiles(chatId, audit, `ORACLE independent audit — ${date}`);
        }
        await sendTo(
          chatId,
          "✅ Scrape complete — analysis finished and the HTML report is above."
        );
        return;
      }

      const summary =
        stdout
          .match(/\[(?:scrape|acquire_daily|pipeline|fixture-report)\] .+/g)
          ?.slice(-6)
          .join("\n") ?? stdout.slice(-400);
      await sendTo(
        chatId,
        `✅ Scrape complete, but no HTML report was produced for ${date}.\n\`\`\`\n${summary}\n\`\`\``
      );
    }
  );
}

async function handleConfirm(chatId: string, answer: string): Promise<void> {
  const action = popPendingAction(chatId);
  if (action) {
    if (answer.toUpperCase() !== "YES") {
      await sendTo(chatId, "✅ Cancelled — nothing was changed.");
      return;
    }
    await action.run();
    return;
  }
  const summary = popPendingBooking(chatId);
  if (!summary) {
    await sendTo(
      chatId,
      "ℹ️ No pending booking (expired or already processed). Run /run again to start a new batch."
    );
    return;
  }
  if (answer.toUpperCase() !== "YES") {
    await sendTo(chatId, "✅ Booking cancelled — no stake placed.");
    return;
  }
  await sendTo(chatId, "⏳ Placing accumulator on SportyBet…");
  try {
    const { bookAccumulator } = await import("@oracle/booking");
    const booking = await bookAccumulator(summary.actionable);
    if (booking.code) {
      summary.bookingCode = booking.code;
      summary.bookingLoadUrl = booking.loadUrl ?? undefined;
      summary.bookingUnmatched = booking.unmatched;
      await sendTo(
        chatId,
        `✅ *Booked* — code: \`${booking.code}\`\n` +
          (booking.loadUrl ? `Load: ${booking.loadUrl}` : "") +
          (booking.unmatched?.length ? `\n⚠️ ${booking.unmatched.length} leg(s) unmatched` : "")
      );
    } else {
      await sendTo(chatId, `⚠️ Booking failed: ${booking.error ?? "no code returned"}`);
    }
  } catch (err) {
    await sendTo(chatId, `⚠️ Booking failed: ${err instanceof Error ? err.message : String(err)}`);
  }
}

async function handleResolve(chatId: string): Promise<void> {
  const config = buildConfig(env);
  if (!config.footballDataApiKey) {
    await sendTo(chatId, "❌ FOOTBALL_DATA_API_KEY not set — cannot resolve fixtures.");
    return;
  }

  await sendTo(chatId, "🔍 Resolving yesterday's fixtures…");
  const storage = new GBrainAdapter(DB_PATH);
  try {
    const yesterday = new Date(Date.now() - 86_400_000).toISOString().slice(0, 10);
    const { candidates, resolved, unmatched } = await resolveDay(
      storage,
      {
        footballDataApiKey: config.footballDataApiKey,
        oddsApiKey: config.oddsApiKey,
        geminiApiKey: config.geminiApiKey,
      },
      yesterday
    );
    await sendTo(
      chatId,
      `✅ *Resolved — ${yesterday}*\n` +
        `Candidates: ${String(candidates ?? 0)}\n` +
        `Resolved: ${resolved.length}\n` +
        `Unmatched: ${unmatched.length}`
    );
  } catch (err) {
    await sendTo(chatId, `⚠️ Resolve failed: ${err instanceof Error ? err.message : String(err)}`);
  } finally {
    await storage.close();
  }
}

async function handleKaggle(chatId: string): Promise<void> {
  await sendTo(
    chatId,
    "📦 Triggering Kaggle refresh… (runs in background, may take several minutes)"
  );
  const python = resolvePythonBin();
  const scripts = [
    [
      "fetch_odds_timeseries.py",
      ["--btb-dir", ".tmp/kaggle/beat-the-bookie", "--ah-dir", ".tmp/kaggle/ah-odds"],
    ],
    ["fetch_spi.py", []],
    ["fetch_fbref.py", []],
    ["fetch_transfermarkt.py", ["--player-scores-dir", ".tmp/kaggle/player-scores"]],
    ["fetch_xg.py", ["--kaggle-ppda-dir", ".tmp/kaggle/xg-ppda"]],
  ] as const;

  const total = scripts.length;
  let completed = 0;

  await Promise.all(
    scripts.map(
      ([script, args]) =>
        new Promise<void>((resolve) => {
          execFile(python, [join(ROOT, "tools", script), ...args], { cwd: ROOT }, async (err) => {
            completed++;
            if (err) {
              await sendTo(chatId, `⚠️ ${script}: ${err.message}`);
            } else {
              await sendTo(chatId, `✅ ${script} (${completed}/${total})`);
            }
            resolve();
          });
        })
    )
  );

  await sendTo(chatId, "✅ Kaggle refresh complete.");
}

async function handleSettings(chatId: string): Promise<void> {
  const config = buildConfig(env);
  const keyStatus = (val: string | undefined, name: string) =>
    val ? `✅ ${name}` : `❌ ${name} (missing)`;

  const lines = [
    "*ORACLE Settings*\n",
    "*Financial*",
    `Bankroll: £${config.bankroll}`,
    `Ranking mode: ${config.rankingMode ?? "CONFIDENCE_WEIGHTED"}`,
    `Max fixtures/run: ${String(config.maxFixturesPerRun ?? 50)}`,
    `Batch concurrency: ${String(config.batchConcurrency ?? 8)}`,
    "",
    "*Feature Flags*",
    `News intel (T0): ${config.enableNewsIntel ? "✅ on" : "❌ off"}`,
    `Swarm agents: ${config.enableSwarm ? "✅ on" : "❌ off"}`,
    `SportyBet booking: ${env.ENABLE_SPORTYBET_BOOKING === "true" ? "✅ on" : "❌ off"}`,
    `Web search fallback: ${config.enableWebSearchOddsFallback !== false ? "✅ on" : "❌ off"}`,
    `Auto-research: ${config.enableAutoResearch ? "✅ on" : "❌ off"}`,
    "",
    "*API Keys*",
    keyStatus(config.claudeApiKey, "Claude"),
    keyStatus(config.geminiApiKey, "Gemini"),
    keyStatus(config.oddsApiKey, "Odds API"),
    keyStatus(config.footballDataApiKey, "Football-Data"),
    keyStatus(config.apiFootballKey, "API-Football"),
    keyStatus(config.openrouterApiKey, "OpenRouter"),
    keyStatus(config.perplexityApiKey, "Perplexity (news intel)"),
    keyStatus(config.sharpApiIoKey, "SharpAPI.io"),
    keyStatus(config.oddsApiIoKey, "Odds-API.io"),
    keyStatus(config.sportsGameOddsKey, "SportsGameOdds"),
  ];

  await sendTo(chatId, lines.join("\n"));
}

async function handleConfigSet(chatId: string, key: string, value: string): Promise<void> {
  // Safety: only allow known .env keys to be written
  const ALLOWED_KEYS = new Set([
    "BANKROLL",
    "BATCH_CONCURRENCY",
    "MAX_FIXTURES_PER_RUN",
    "ENABLE_SPORTYBET_BOOKING",
    "ENABLE_NEWS_INTEL",
    "ENABLE_SWARM",
    "ENABLE_WEB_SEARCH_FALLBACK",
    "WEB_ODDS_MIN_CONSENSUS",
    "WEB_ODDS_VARIANCE_THRESHOLD",
    "ORACLE_AUTORESEARCH_ENABLED",
  ]);

  if (!ALLOWED_KEYS.has(key.toUpperCase())) {
    await sendTo(
      chatId,
      `❌ \`${key}\` is not a writable setting.\n\nWritable keys:\n${[...ALLOWED_KEYS].map((k) => `• \`${k}\``).join("\n")}`
    );
    return;
  }

  // Guard value content: allow digits, letters, dots, underscores, plus, minus only.
  // This prevents newline injection and dotenv-structure corruption.
  if (!/^[\w.+-]{1,256}$/.test(value)) {
    await sendTo(
      chatId,
      "❌ Value contains invalid characters. Only alphanumeric, `.`, `+`, `-`, `_` allowed (max 256 chars)."
    );
    return;
  }

  const k = key.toUpperCase();
  try {
    let contents = readFileSync(ENV_PATH, "utf8");
    const lineRegex = new RegExp(`^(#\\s*)?${k}=.*$`, "m");
    if (lineRegex.test(contents)) {
      contents = contents.replace(lineRegex, `${k}=${value}`);
    } else {
      contents = `${contents.trimEnd()}\n${k}=${value}\n`;
    }
    writeFileSync(ENV_PATH, contents, "utf8");
    // Hot-reload
    env = loadEnv(ENV_PATH);
    await sendTo(chatId, `✅ \`${k}\` set to \`${value}\` and reloaded.`);
  } catch (err) {
    await sendTo(
      chatId,
      `⚠️ Failed to write .env: ${err instanceof Error ? err.message : String(err)}`
    );
  }
}

async function handleErrors(chatId: string): Promise<void> {
  const manifest = latestManifest();
  if (!manifest) {
    await sendTo(chatId, "ℹ️ No manifest found — run /run to generate one.");
    return;
  }

  const errors = manifest.errors as
    | Array<{ code: string; message: string; fixtureId?: string }>
    | undefined;

  if (!errors?.length) {
    await sendTo(chatId, `✅ *No errors* in last batch (${String(manifest.runId ?? "?")}).`);
    return;
  }

  const lines = [`⚠️ *Errors — last batch*\n`];
  for (const e of errors.slice(0, 10)) {
    lines.push(`• \`${e.code}\`${e.fixtureId ? ` (${e.fixtureId})` : ""}: ${e.message}`);
  }
  if (errors.length > 10) lines.push(`…and ${errors.length - 10} more.`);

  await sendTo(chatId, lines.join("\n"));
}

async function handleCost(chatId: string): Promise<void> {
  const manifest = latestManifest();
  if (!manifest) {
    await sendTo(chatId, "ℹ️ No manifest found — run /run to generate one.");
    return;
  }

  const cost = manifest.cost as
    | { estimatedUsd: number | null; ceilingUsd: number | null; halted: boolean }
    | undefined;
  const totals = manifest.totals as
    | { analysed: number; actionable: number; errors: number }
    | undefined;

  const lines = [
    `💰 *Cost — ${String(manifest.runId ?? "last batch")}*`,
    `Estimated: ${cost?.estimatedUsd != null ? `$${cost.estimatedUsd.toFixed(4)}` : "unknown"}`,
    `Ceiling: ${cost?.ceilingUsd != null ? `$${cost.ceilingUsd}` : "none set"}`,
    `Halted by cap: ${cost?.halted ? "⚠️ Yes" : "No"}`,
    "",
    `Analysed: ${String(totals?.analysed ?? "?")} | Actionable: ${String(totals?.actionable ?? "?")} | Errors: ${String(totals?.errors ?? "?")}`,
  ];

  await sendTo(chatId, lines.join("\n"));
}

async function handleValidate(chatId: string): Promise<void> {
  const config = buildConfig(env);
  const errors = validateConfig(config);

  if (!errors.length) {
    await sendTo(chatId, "✅ All required API keys are present.");
    return;
  }

  const lines = [`⚠️ *Missing API keys (${errors.length})*\n`];
  for (const e of errors) {
    lines.push(`• ${e.message}`);
  }
  await sendTo(chatId, lines.join("\n"));
}

async function handleCoverage(chatId: string): Promise<void> {
  const clv = [...CLV_ELIGIBLE_LEAGUES].sort();
  const priority = [...ORACLE_PRIORITY_LEAGUES].filter((l) => !CLV_ELIGIBLE_LEAGUES.has(l)).sort();

  const lines = [
    "*League Coverage*\n",
    "*CLV-Eligible* _(full closing-odds tracking)_",
    ...clv.map((l) => `• ${l}`),
    "",
    "*Priority* _(analysed + picked, no CLV)_",
    ...priority.map((l) => `• ${l}`),
  ];

  await sendTo(chatId, lines.join("\n"));
}

async function handleLineups(chatId: string): Promise<void> {
  const lineupsPath = join(ROOT, ".tmp/oracle-store/oracle_lineups.json");
  if (!existsSync(lineupsPath)) {
    await sendTo(
      chatId,
      "❌ No lineup data found.\nLineups are fetched before the 09:00 batch via `fetch_lineups.py`.\nRequires `API_FOOTBALL_KEY`."
    );
    return;
  }

  try {
    const raw = JSON.parse(readFileSync(lineupsPath, "utf8")) as Record<
      string,
      { fetchedAt?: string }
    >;
    const count = Object.keys(raw).length;
    const sample = Object.values(raw)[0];
    const fetchedAt = sample?.fetchedAt ?? "unknown";
    const age =
      fetchedAt !== "unknown"
        ? `${Math.round((Date.now() - new Date(fetchedAt).getTime()) / 60_000)}m ago`
        : "unknown";

    await sendTo(
      chatId,
      `📋 *Lineup Data*\nFixtures with lineups: ${count}\nFetched: ${fetchedAt.slice(0, 16).replace("T", " ")} UTC _(${age})_`
    );
  } catch {
    await sendTo(chatId, "⚠️ Could not read lineup data.");
  }
}

// ══════════════════════════════════════════════════════════════════════════════
// SFPT ENGINE + NATURAL-ENGLISH AGENT (owner decision D9)
// ══════════════════════════════════════════════════════════════════════════════
// Free text is planned by Sonnet 5.5 (local Claude CLI) over a FIXED action
// registry (@oracle/runtime sfptChat.ts). Sonnet never runs a command: the
// executors below are the only things that execute, and they call the same
// handlers the slash commands use.

const ENGINE_PY = join(ROOT, "tools", "hfpts_selection_engine.py");
const DEFAULT_SNAPSHOT = join(ROOT, ".tmp", "fixtures", "sportybet_today.json");
const CHAT_DIR = join(ROOT, ".tmp", "hfpts_chat");
const AUDIT_FILE = join(CHAT_DIR, "audit.jsonl");

function newRunDir(): string {
  const dir = join(CHAT_DIR, new Date().toISOString().replace(/[:.]/g, "-"));
  mkdirSync(dir, { recursive: true });
  return dir;
}

/** Runs the SFPT engine CLI and resolves with its stdout. Rejects with a short reason. */
function runEngine(mode: string, snapshots: string[], extra: string[]): Promise<string> {
  return new Promise((resolve, reject) => {
    if (!existsSync(ENGINE_PY)) {
      reject(new Error("the SFPT engine (tools/hfpts_selection_engine.py) is not installed yet"));
      return;
    }
    const missing = snapshots.find((s) => !existsSync(s));
    if (missing) {
      reject(
        new Error(
          `no fixtures snapshot at ${basename(missing)}. Attach a fixtures .json/.json.gz file, or run /scrape first.`
        )
      );
      return;
    }
    execFile(
      resolvePythonBin(),
      ["-I", ENGINE_PY, mode, ...snapshots, ...extra],
      { cwd: ROOT, timeout: 240_000, maxBuffer: 32 * 1024 * 1024 },
      (err, stdout, stderr) => {
        if (err) {
          const tail = (stderr || err.message).trim().split("\n").slice(-4).join(" | ");
          reject(new Error(`engine ${mode} failed: ${tail.slice(0, 400)}`));
          return;
        }
        resolve(stdout.trim() || "(the engine returned no lines)");
      }
    );
  });
}

const engineCommon = (dir: string): string[] => [
  "--out",
  dir,
  "--now",
  new Date().toISOString().replace(/\.\d+Z$/, "Z"),
  "--tz-offset",
  "1",
];

const clampN = (v: unknown, def: number, max: number): number => {
  const n = typeof v === "number" ? Math.floor(v) : Number.NaN;
  return Number.isFinite(n) && n >= 1 ? Math.min(n, max) : def;
};

/** Hours since the (first) snapshot was written; null when unknown. */
function snapshotAgeHours(snapshots: string[]): number | null {
  try {
    return (Date.now() - statSync(snapshots[0] as string).mtimeMs) / 3_600_000;
  } catch {
    return null;
  }
}

async function engineCandidates(a: Record<string, unknown>, snaps: string[]): Promise<string> {
  const extra = ["--n", String(clampN(a.n, 40, 60))];
  if (typeof a.minOdds === "number") extra.push("--min-odds", String(a.minOdds));
  if (typeof a.maxOdds === "number") extra.push("--max-odds", String(a.maxOdds));
  return runEngine("candidates", snaps, [...extra, ...engineCommon(newRunDir())]);
}

interface AccaRow {
  eventId?: string;
  home?: string;
  away?: string;
  league?: string;
  ko?: string;
  selection?: string;
  odds?: number;
  p_comb?: number;
  book_as?: { market_name: string; specifier: string; selection_desc: string; odds?: number };
}

/** Book the first `n` engine legs on SportyBet (anonymous, no stake) - same call as runPunt. */
async function bookAccaRows(dir: string, n: number): Promise<string> {
  let rows: AccaRow[];
  try {
    rows = JSON.parse(readFileSync(join(dir, "acca.json"), "utf8")) as AccaRow[];
  } catch {
    return "Booking skipped: the engine wrote no acca.json.";
  }
  const picks = rows
    .slice(0, n)
    .filter((r) => r.eventId && r.home && r.away && typeof r.odds === "number")
    .map((r) => ({
      home: r.home as string,
      away: r.away as string,
      league: r.league ?? "",
      kickoff: r.ko ?? "",
      market: r.book_as
        ? `${r.book_as.market_name} ${r.book_as.selection_desc}`
        : (r.selection ?? ""),
      side: null,
      odds: r.odds as number,
      stakePct: 0,
      confidence: Math.round((r.p_comb ?? 0) * 100),
      eventId: r.eventId as string,
      ...(r.book_as ? { bookAs: r.book_as } : {}),
    }));
  if (!picks.length) return "Booking skipped: no legs with a SportyBet event id.";
  const { bookAccumulator } = await import("@oracle/booking");
  const booking = await bookAccumulator(picks);
  if (!booking.code) return `Booking failed: ${booking.error ?? "no code returned"}`;
  return (
    `Booked ${booking.bookedLegs.length} legs. SportyBet code: ${booking.code}` +
    (booking.loadUrl ? `\nLoad: ${booking.loadUrl}` : "") +
    (booking.unmatched?.length ? `\n${booking.unmatched.length} leg(s) could not be matched.` : "")
  );
}

async function engineAcca(a: Record<string, unknown>, snaps: string[]): Promise<string> {
  const n = clampN(a.n, 10, 40);
  const dir = newRunDir();
  const out = await runEngine("acca", snaps, ["--n", String(n), ...engineCommon(dir)]);
  if (a.book !== true) return out;
  try {
    return `${out}\n\n${await bookAccaRows(dir, n)}`;
  } catch (err) {
    return `${out}\n\nBooking failed: ${err instanceof Error ? err.message : String(err)}`;
  }
}

/** Group the engine's per-pick lines as KEEP / MODIFY / REMOVE / REVIEW; caveats stay on top. */
function groupAdjudication(stdout: string): string {
  const order = ["KEEP", "MODIFY", "REMOVE", "REVIEW"] as const;
  const groups: Record<string, string[]> = { KEEP: [], MODIFY: [], REMOVE: [], REVIEW: [] };
  const other: string[] = [];
  for (const line of stdout.split(/\r?\n/)) {
    const m = line.match(/^(KEEP|MODIFY|REMOVE|REVIEW)\s+(.*)$/);
    if (m) (groups[m[1] as string] as string[]).push(`- ${m[2]}`);
    else if (line.trim()) other.push(line);
  }
  if (order.every((v) => (groups[v] as string[]).length === 0)) return stdout;
  return [
    ...other,
    ...order.flatMap((v) => {
      const g = groups[v] as string[];
      return g.length ? [`${v} (${g.length})`, ...g] : [];
    }),
  ].join("\n");
}

async function engineAdjudicate(a: Record<string, unknown>, snaps: string[]): Promise<string> {
  const dir = newRunDir();
  const picksFile = join(dir, "picks.json");
  const picks = (a.picks as Array<{ home: string; away: string; key: string; odds: number }>).map(
    (p) => ({ home: p.home, away: p.away, key: p.key, odds: p.odds })
  );
  writeFileSync(picksFile, JSON.stringify(picks), "utf8");
  const out = await runEngine("adjudicate", snaps, ["--picks", picksFile, ...engineCommon(dir)]);
  return groupAdjudication(out);
}

/** A natural-English request for an irreversible/expensive action: park it behind /confirm YES. */
function gatedAction(chatId: string, desc: string, run: () => Promise<void>): Promise<string> {
  setPendingAction(chatId, desc, run);
  return Promise.resolve(`Reply /confirm YES within 60 s to ${desc} (/confirm NO cancels).`);
}

function buildChatDeps(chatId: string, snapshots?: string[]): SfptChatDeps {
  const snaps = snapshots?.length ? snapshots : [DEFAULT_SNAPSHOT];
  type Exec = (a: Record<string, unknown>) => Promise<string>;
  /** Wrap a handler that sends its own Telegram messages: nothing left to return. */
  const sent =
    (fn: (a: Record<string, unknown>) => Promise<void>): Exec =>
    async (a) => {
      await fn(a);
      return "";
    };
  const adminOnly =
    (fn: Exec): Exec =>
    async (a) => {
      if (!isAdmin(chatId)) throw new Error("admin-only action");
      return fn(a);
    };
  const optDate = (a: Record<string, unknown>): string | undefined =>
    typeof a.date === "string" ? a.date : undefined;
  return {
    chatId,
    today: new Date().toISOString().slice(0, 10),
    snapshotAgeHours: snapshotAgeHours(snaps),
    keysFor: (fixture) => runEngine("keys", snaps, ["--fixture", fixture]),
    audit: (entry: SfptAuditEntry) => {
      try {
        mkdirSync(CHAT_DIR, { recursive: true });
        appendFileSync(AUDIT_FILE, `${JSON.stringify(entry)}\n`, "utf8");
      } catch {
        /* audit is best-effort */
      }
    },
    exec: {
      candidates: (a) => engineCandidates(a, snaps),
      acca: (a) => engineAcca(a, snaps),
      adjudicate: (a) => engineAdjudicate(a, snaps),
      keys: (a) => runEngine("keys", snaps, ["--fixture", String(a.fixture)]),
      report: sent((a) => handleReport(chatId, optDate(a))),
      fixtures: sent((a) => handleFixturesReport(chatId, optDate(a))),
      today: sent(() => handleToday(chatId)),
      yesterday: sent(() => handleYesterday(chatId)),
      status: sent(() => handleStatus(chatId)),
      picks: sent(() => handlePicks(chatId)),
      analyse: sent((a) =>
        handleAnalyze(
          chatId,
          `${String(a.home)} vs ${String(a.away)}`,
          typeof a.league === "string" ? a.league : undefined
        )
      ),
      punt: sent((a) => handlePunt(chatId, String(a.code))),
      run: adminOnly(() =>
        gatedAction(chatId, "run the full daily analysis batch now", () => handleRun(chatId))
      ),
      scrape: adminOnly(sent(() => handleScrape(chatId))),
      goals_run: adminOnly(sent(() => handleGoalsRun(chatId))),
      resolve: adminOnly(sent(() => handleResolve(chatId))),
      validate: adminOnly(sent(() => handleValidate(chatId))),
      coverage: adminOnly(sent(() => handleCoverage(chatId))),
      config: adminOnly((a) =>
        gatedAction(chatId, `set ${String(a.k).toUpperCase()} to ${String(a.v)}`, () =>
          handleConfigSet(chatId, String(a.k), String(a.v))
        )
      ),
    },
  };
}

async function handleFreeText(chatId: string, text: string, snapshots?: string[]): Promise<void> {
  try {
    const { replies } = await runSfptChat({
      text,
      isAdmin: isAdmin(chatId),
      deps: buildChatDeps(chatId, snapshots),
      callCli: (prompt) => callClaudeCli(prompt),
    });
    for (const r of replies) if (r.trim()) await sendTo(chatId, r);
  } catch (err) {
    await sendTo(chatId, `⚠️ ${err instanceof Error ? err.message : String(err)}`);
  }
}

/** /candidates, /acca, /keys: call the same executor the agent would, no LLM involved. */
async function handleEngineCommand(
  chatId: string,
  name: "candidates" | "acca" | "keys",
  args: Record<string, unknown>,
  snapshots?: string[]
): Promise<void> {
  try {
    const exec = buildChatDeps(chatId, snapshots).exec[name];
    await sendChunks(chatId, exec ? await exec(args) : "not available");
  } catch (err) {
    await sendTo(chatId, `⚠️ ${err instanceof Error ? err.message : String(err)}`);
  }
}

/** /adjudicate <pasted picks>: parse, map to engine keys (table, then Sonnet, else REVIEW), adjudicate. */
async function handleAdjudicateCommand(
  chatId: string,
  body: string,
  snapshots?: string[]
): Promise<void> {
  const { picks, unparsed } = parsePastedPicks(body);
  if (!picks.length) {
    await sendTo(
      chatId,
      "⚠️ Paste your picks after /adjudicate, one per line:\nMan City v Brighton - Home Team to Win Either Half - Yes @1.38"
    );
    return;
  }
  try {
    const deps = buildChatDeps(chatId, snapshots);
    const { mapped, review } = await resolvePicks({
      picks,
      keysFor: deps.keysFor,
      callCli: (prompt) => callClaudeCli(prompt),
    });
    const parts: string[] = [];
    const adjudicate = deps.exec.adjudicate;
    if (mapped.length && adjudicate) parts.push(await adjudicate({ picks: mapped }));
    parts.push(...review);
    if (unparsed.length) {
      parts.push(`Could not read ${unparsed.length} line(s):\n${unparsed.join("\n")}`);
    }
    await sendChunks(chatId, parts.join("\n"));
  } catch (err) {
    await sendTo(chatId, `⚠️ ${err instanceof Error ? err.message : String(err)}`);
  }
}

/** Download a Telegram file (bots can fetch files up to 20 MB). */
function downloadTo(url: string, dest: string, timeoutMs = 120_000): Promise<void> {
  return new Promise((resolve, reject) => {
    const req = https.get(
      new URL(url),
      { agent: NO_KEEPALIVE_AGENT, timeout: timeoutMs },
      (res) => {
        if (res.statusCode !== 200) {
          res.resume();
          reject(new Error(`download HTTP ${String(res.statusCode)}`));
          return;
        }
        const ws = createWriteStream(dest);
        res.pipe(ws);
        ws.on("finish", () => resolve());
        ws.on("error", reject);
        res.on("error", reject);
      }
    );
    req.on("error", reject);
    req.on("timeout", () => req.destroy(new Error("download timeout")));
  });
}

interface TgDocument {
  file_id: string;
  file_name?: string;
  file_size?: number;
}

/** An attached .json / .json.gz is a fixtures snapshot: download it and run the caption (or candidates) on it. */
async function handleDocument(chatId: string, doc: TgDocument, caption?: string): Promise<void> {
  if (!isAllowed(chatId)) {
    await sendTo(chatId, "⛔ You are not authorised to use ORACLE.");
    return;
  }
  const name = basename(doc.file_name ?? "snapshot.json").replace(/[^\w.-]/g, "_");
  if (!/\.json(\.gz)?$/i.test(name)) {
    await sendTo(chatId, "ℹ️ Attach a fixtures snapshot as .json or .json.gz.");
    return;
  }
  if ((doc.file_size ?? 0) > 20 * 1024 * 1024) {
    await sendTo(
      chatId,
      "⚠️ Telegram only lets bots download files up to 20 MB. Send it gzipped (.json.gz)."
    );
    return;
  }
  try {
    const info = (await tgRequest(
      `${API(TOKEN(), "getFile")}?file_id=${encodeURIComponent(doc.file_id)}`,
      { timeoutMs: 15_000 }
    )) as { ok: boolean; result?: { file_path?: string } };
    const filePath = info.result?.file_path;
    if (!info.ok || !filePath) throw new Error("Telegram would not give a download path");
    const dest = join(newRunDir(), name);
    await downloadTo(`https://api.telegram.org/file/bot${TOKEN()}/${filePath}`, dest);
    await handleMessage(chatId, caption?.trim() || "bet candidates from this file", {
      snapshots: [dest],
    });
  } catch (err) {
    await sendTo(
      chatId,
      `⚠️ Could not read the attachment: ${err instanceof Error ? err.message : String(err)}`
    );
  }
}

// ══════════════════════════════════════════════════════════════════════════════
// Router
// ══════════════════════════════════════════════════════════════════════════════

/** Extract a bare booking code from a message. */
function extractCode(text: string): string | null {
  const t = text.trim();
  const cmd = t.match(/^\/punt(?:@\w+)?\s+([A-Za-z0-9]{4,16})$/i);
  if (cmd) return cmd[1] ?? null;
  if (/^[A-Za-z0-9]{4,16}$/.test(t)) return t;
  return null;
}

async function handleMessage(
  chatId: string,
  text: string,
  opts: { snapshots?: string[] } = {}
): Promise<void> {
  const t = text.trim();
  const parts = t.split(/\s+/);
  const cmd = (parts[0] ?? "").toLowerCase().replace(/@\w+$/, "");
  const args = parts.slice(1);

  // ── Access control ─────────────────────────────────────────────────────────
  if (!isAllowed(chatId)) {
    await sendTo(chatId, "⛔ You are not authorised to use ORACLE.");
    return;
  }

  // ── User commands (admin + user) ───────────────────────────────────────────
  if (cmd === "/start" || cmd === "/help") return handleHelp(chatId);
  if (cmd === "/status") return handleStatus(chatId);
  if (cmd === "/today") return handleToday(chatId);
  if (cmd === "/yesterday") return handleYesterday(chatId);
  if (cmd === "/picks") return handlePicks(chatId);
  if (cmd === "/goals") return handleGoals(chatId);

  // SFPT engine commands: same executors the natural-English agent uses, no LLM.
  if (cmd === "/candidates") {
    const n = Number.parseInt(args[0] ?? "", 10);
    return handleEngineCommand(
      chatId,
      "candidates",
      Number.isFinite(n) ? { n } : {},
      opts.snapshots
    );
  }
  if (cmd === "/acca") {
    const n = Number.parseInt(args[0] ?? "", 10);
    const book = args.some((a) => a.toLowerCase() === "book");
    return handleEngineCommand(
      chatId,
      "acca",
      { ...(Number.isFinite(n) ? { n } : {}), book },
      opts.snapshots
    );
  }
  if (cmd === "/adjudicate") {
    return handleAdjudicateCommand(
      chatId,
      t.replace(/^\/adjudicate(?:@\w+)?\s*/i, ""),
      opts.snapshots
    );
  }
  if (cmd === "/keys") {
    const fixture = args.join(" ").trim();
    if (!fixture) {
      await sendTo(chatId, "⚠️ Usage: `/keys Home v Away`");
      return;
    }
    return handleEngineCommand(chatId, "keys", { fixture }, opts.snapshots);
  }

  if (cmd === "/report") {
    return handleReport(chatId, args[0]);
  }

  if (cmd === "/fixtures") {
    return handleFixturesReport(chatId, args[0]);
  }

  if (cmd === "/analyze" || cmd === "/analyse") {
    const query = args.join(" ");
    // Support "Home vs Away, League" syntax
    const commaIdx = query.indexOf(",");
    const fixture = commaIdx >= 0 ? query.slice(0, commaIdx).trim() : query.trim();
    const league = commaIdx >= 0 ? query.slice(commaIdx + 1).trim() : undefined;
    if (!fixture) {
      await sendTo(chatId, "⚠️ Usage: `/analyze Home vs Away` or `/analyze Home vs Away, League`");
      return;
    }
    return handleAnalyze(chatId, fixture, league);
  }

  if (cmd === "/punt") {
    const code = extractCode(t);
    if (!code) {
      await sendTo(chatId, "⚠️ Usage: `/punt BOOKINGCODE`");
      return;
    }
    return handlePunt(chatId, code);
  }

  // Bare booking code: only a token that mixes digits and letters, or is all
  // upper-case. Plain words ("picks", "acca", "value") are free text for the agent.
  if (isBareBookingCode(t)) return handlePunt(chatId, t);

  // ── Admin-only commands ────────────────────────────────────────────────────
  if (!isAdmin(chatId)) {
    if (t.startsWith("/")) {
      await sendTo(chatId, "⛔ That command is admin-only. Use /help to see available commands.");
      return;
    }
    if (t) return handleFreeText(chatId, t, opts.snapshots);
    return;
  }

  if (cmd === "/run") return handleRun(chatId);
  if (cmd === "/goals-run" || cmd === "/goals_run") return handleGoalsRun(chatId);
  if (cmd === "/confirm") {
    const answer = args[0] ?? "";
    return handleConfirm(chatId, answer);
  }
  if (cmd === "/scrape") return handleScrape(chatId);
  if (cmd === "/resolve") return handleResolve(chatId);
  if (cmd === "/kaggle") return handleKaggle(chatId);
  if (cmd === "/settings") return handleSettings(chatId);
  if (cmd === "/errors") return handleErrors(chatId);
  if (cmd === "/cost") return handleCost(chatId);
  if (cmd === "/validate") return handleValidate(chatId);
  if (cmd === "/coverage") return handleCoverage(chatId);
  if (cmd === "/lineups") return handleLineups(chatId);

  if (cmd === "/config") {
    const key = args[0];
    const value = args
      .slice(1)
      .join(" ")
      .replace(/[\r\n]/g, " ")
      .trim();
    if (!key || !value) {
      await sendTo(chatId, "⚠️ Usage: `/config KEY value`");
      return;
    }
    return handleConfigSet(chatId, key, value);
  }

  // Unknown slash command
  if (t.startsWith("/")) return handleHelp(chatId);

  // Everything else is plain English for the Sonnet-planned agent.
  if (t) return handleFreeText(chatId, t, opts.snapshots);
}

// ══════════════════════════════════════════════════════════════════════════════
// Public outbound helpers (called by worker cron)
// ══════════════════════════════════════════════════════════════════════════════

/** Sends the named prompt for one of the three daily booking-code slips (see
 *  packages/runtime/src/puntState.ts SLIP_LABELS). Matching back to a slip is
 *  order-based — replies have no slip identifier of their own, so whichever
 *  slip is still pending gets closed by the next code reply, in slip order. */
export async function sendPuntPrompt(slipIndex: number): Promise<void> {
  const label = SLIP_LABELS[slipIndex] ?? `Slip ${slipIndex + 1}`;
  await sendMessage(
    `🌌 *${label}, drop it here* 👇\n` +
      "Reply with today's SportyBet booking code (or `/punt <CODE>`) and ORACLE will counter-analyse every leg."
  );
}

/** [2026-10-15 — no empty prompts] The 10:00 WAT punt cron used to fire on
 *  days the board was withheld (engine crash / harness FAIL), producing the
 *  "Full Board, drop it here" x3 + "0 analysed, 0 actionable" sequence on a
 *  day with no picks. Call this instead: one honest notice naming the cause. */
export async function sendBoardWithheldNotice(reason: string): Promise<void> {
  await sendMessage(
    `⚠️ *ORACLE — no board today.* ${reason}\n` +
      `No booking-code prompts will follow until the board is delivered.`
  );
}

// ══════════════════════════════════════════════════════════════════════════════
// Long-poll loop
// ══════════════════════════════════════════════════════════════════════════════

interface TgUpdate {
  update_id: number;
  message?: {
    chat: { id: number };
    text?: string;
    caption?: string;
    document?: { file_id: string; file_name?: string; file_size?: number };
  };
}

/** Liveness signal for external monitoring (the worker's checkBotHeartbeatFreshness
 *  reads this). Written after each successfully-completed poll cycle — not on every
 *  loop tick, so a real "can't reach Telegram" gap stays visible rather than masked
 *  by a process that's merely still running. Best-effort; a write failure must
 *  never interrupt the poll loop itself. */
function writeBotHeartbeat(): void {
  try {
    writeFileSync(BOT_HEARTBEAT_FILE, JSON.stringify({ at: new Date().toISOString() }), "utf8");
  } catch {
    /* best-effort */
  }
}

// [2026-10-21] Servy owns this bot's stderr writer — it redirects the service's
// fd 2 to `.tmp/servy_bot_stderr.log`, which grew to 9.5MB unrotated. The bot
// cannot rotate a file it only holds as a descriptor (renaming it needs a
// restart), so it does NOT try: once per process run it says the file is over
// the cap and how to clear it. Repeating that hourly would rebuild the very
// noise this change removes. Note the guard is set only when a note is written,
// so the hourly re-check below keeps looking until the file is actually large.
let stderrLogNoted = false;
function noteStderrLogSizeOnce(): void {
  if (stderrLogNoted) return;
  try {
    const logPath = join(ROOT, ".tmp", "servy_bot_stderr.log");
    const note = stderrLogSizeNote(logPath, statSync(logPath).size);
    if (!note) return;
    stderrLogNoted = true;
    process.stderr.write(`${note}\n`);
  } catch {
    /* best-effort: a missing/unreadable log must never touch the poll loop */
  }
}

/** Register the Telegram command menu (the "/" list) so it matches what this
 *  bot actually handles.
 *
 *  WHY: setMyCommands was never called anywhere in this repo, so Telegram showed
 *  NO command menu at all — clients only ever knew what a user had typed by
 *  hand, and anything added since the user last checked was invisible. That is
 *  the reported "the /commands don't reflect the updates" issue.
 *
 *  Telegram constraints handled here:
 *   - command names are `[a-z0-9_]{1,32}` — NO hyphens, so `/goals-run` cannot
 *     be registered as-is. It is registered as `goals_run` and the dispatcher
 *     accepts BOTH spellings.
 *   - the menu is scoped: the public list is the default for everyone, and the
 *     admin's own chat scope gets the full set, so users never see admin-only
 *     commands they cannot run.
 *
 *  Best-effort: a failure here must never stop the poll loop. */
async function registerCommandMenu(): Promise<void> {
  const token = TOKEN();
  if (!token) return;

  const publicCommands = [
    { command: "today", description: "Today's picks summary + booking code" },
    { command: "goals", description: "Today's goals ACCA slips" },
    { command: "picks", description: "Today's board legs" },
    { command: "candidates", description: "SFPT bet candidates (optional N)" },
    { command: "acca", description: "SFPT accumulator, top N legs" },
    { command: "adjudicate", description: "Keep/modify/remove verdicts on pasted picks" },
    { command: "keys", description: "Market keys for a fixture: Home v Away" },
    { command: "yesterday", description: "Yesterday's results + realised CLV" },
    { command: "report", description: "HTML analysis report as a file" },
    { command: "fixtures", description: "Raw scrape-fixtures data report" },
    { command: "analyze", description: "Analyse a fixture: Home vs Away" },
    { command: "punt", description: "Counter-analyse a booking code" },
    { command: "status", description: "Worker heartbeat + last run" },
    { command: "help", description: "List all available commands" },
  ];

  // Admin set = the public set plus the operator-only commands.
  const adminCommands = [
    ...publicCommands,
    { command: "run", description: "Run the full daily analysis batch now" },
    { command: "scrape", description: "Scrape → analyse → send the HTML report" },
    { command: "goals_run", description: "Run the goals ACCA pipeline now" },
    { command: "resolve", description: "Resolve yesterday's fixtures + CLV" },
    { command: "confirm", description: "Confirm or cancel a pending booking" },
    { command: "kaggle", description: "Refresh the Kaggle dataset now" },
    { command: "settings", description: "Show active config flags" },
    { command: "config", description: "Write a .env key live" },
    { command: "errors", description: "AgentErrors from the last batch" },
    { command: "cost", description: "LLM/API cost from the last batch" },
    { command: "validate", description: "Check for missing API keys" },
    { command: "coverage", description: "CLV-eligible + priority leagues" },
    { command: "lineups", description: "Lineup data freshness" },
  ];

  try {
    await tgRequest(API(token, "setMyCommands"), {
      method: "POST",
      body: JSON.stringify({ commands: publicCommands }),
      timeoutMs: 10_000,
    });
  } catch (err) {
    process.stderr.write(
      `[oracle-bot] setMyCommands (default scope) failed: ${err instanceof Error ? err.message : String(err)}\n`
    );
  }

  const adminId = CHAT_ID();
  if (!adminId) return;
  try {
    await tgRequest(API(token, "setMyCommands"), {
      method: "POST",
      body: JSON.stringify({
        commands: adminCommands,
        scope: { type: "chat", chat_id: adminId },
      }),
      timeoutMs: 10_000,
    });
  } catch (err) {
    process.stderr.write(
      `[oracle-bot] setMyCommands (admin scope) failed: ${err instanceof Error ? err.message : String(err)}\n`
    );
  }
}

export async function runBot(): Promise<void> {
  const token = TOKEN();
  const adminId = CHAT_ID();
  if (!token || !adminId) {
    process.stderr.write("TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID missing — bot will not start\n");
    return;
  }

  // Publish the command menu once at startup so the "/" list always matches the
  // handlers in this file (see registerCommandMenu's note on why this was
  // missing entirely). Idempotent — Telegram replaces the whole list.
  await registerCommandMenu();

  let offset = 0;

  // [2026-10-21] Poll-failure bookkeeping — replaces the fixed 3s retry AND the
  // one-line-per-failure write. A single DNS outage (getaddrinfo ENOTFOUND
  // api.telegram.org, 3,068 times) filled a 9.5MB unrotated stderr log and told
  // nobody anything. pollHealth.ts owns the schedule and the aggregation: backoff
  // 3s→6s→12s→24s→48s→60s capped with ±25% jitter, reset by the first success;
  // one counted line per hour per error class instead of one line per poll.
  const pollFailures = new PollFailureTracker();
  noteStderrLogSizeOnce(); // startup check; re-checked hourly below
  const stderrSizeCheck = setInterval(noteStderrLogSizeOnce, 60 * 60 * 1000);
  stderrSizeCheck.unref?.();

  // While a command is being processed the poll loop is blocked (single-threaded),
  // so the per-poll heartbeat above goes stale and the worker's 10-min freshness
  // check fires a false "bot offline" alert. Stamp the heartbeat on a timer while
  // (and only while) a command is in flight — the bot is alive, just busy. When
  // idle, this does nothing, so a genuine "can't reach Telegram" gap still shows.
  let busyProcessing = false;
  const busyHeartbeat = setInterval(() => {
    if (busyProcessing) writeBotHeartbeat();
  }, 60_000);
  busyHeartbeat.unref?.();

  for (;;) {
    try {
      // Pure short-polling (timeout=0 → Telegram returns immediately) over
      // tgRequest, which uses a fresh non-pooled HTTPS connection per call. On
      // this network a held long-poll AND a reused keep-alive socket both get
      // silently RST — observed live as the first poll after start succeeding
      // while every reused poll failed with "fetch failed". An instant return
      // on a fresh connection is the one shape that works here; the 2s pace
      // below keeps update latency low without hammering the API.
      const url = `${API(token, "getUpdates")}?timeout=0&offset=${offset}`;
      const data = (await tgRequest(url, { timeoutMs: 15_000 })) as {
        ok: boolean;
        result?: TgUpdate[];
      };
      writeBotHeartbeat(); // reached and parsed a response from Telegram — the loop is alive
      // First success of the run / after an outage: reset the backoff to attempt
      // 1 and summarise the incident in at most one line (nothing when the hour
      // has already reported it).
      for (const line of pollFailures.recovery()) process.stderr.write(`${line}\n`);
      if (data.ok && data.result) {
        for (const upd of data.result) {
          offset = upd.update_id + 1;
          const msg = upd.message;
          if (!msg?.text && !msg?.document) continue;
          busyProcessing = true;
          try {
            if (msg.document) {
              await handleDocument(String(msg.chat.id), msg.document, msg.caption);
            } else if (msg.text) {
              await handleMessage(String(msg.chat.id), msg.text);
            }
          } finally {
            busyProcessing = false;
          }
        }
      }
      await new Promise((r) => setTimeout(r, 2_000));
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      // Writes at most two lines: the unchanged single-line WARN on the first
      // failure after a recovery, plus the hourly aggregate when the window rolls.
      for (const line of pollFailures.record(msg)) process.stderr.write(`${line}\n`);
      // Exponential backoff with jitter, capped — a DNS outage must not spin at
      // full rate. `streak` is the 1-based attempt, so it resets on the first
      // success above and the next outage starts again from base pace.
      await new Promise((r) => setTimeout(r, pollBackoffWithJitter(pollFailures.streak)));
      // Write heartbeat after the backoff so a transient network blip doesn't
      // stale the worker's 10-min freshness check and fire a false alert.
      writeBotHeartbeat();
    }
  }
}

const isMain = process.argv[1] != null && import.meta.url === pathToFileURL(process.argv[1]).href;
if (isMain) {
  runBot().catch((_e) => {
    process.exit(1);
  });
}
