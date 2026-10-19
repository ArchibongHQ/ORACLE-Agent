#!/usr/bin/env node
/**
 * ORACLE service supervisor (2026-10-15 permanent fix).
 *
 * WHY: on 2026-10-15 the Telegram bot sat dead across the whole morning
 * batch (09:30 acquire, 09:35 unified batch, 10:00 punt prompt) with only
 * hourly "bot appears offline" Telegram alerts to show for it. The worker
 * can alert but cannot restart a sibling process; start-local.js launches
 * and forgets. This supervisor launches web → bot → worker (staggered, as
 * before), then watches:
 *   .tmp/bot_heartbeat.json          (bot poll liveness, 10-min stale)
 *   .tmp/bot_restart_requested.json  (worker's machine-readable nudge)
 *   child process exits              (immediate relaunch with backoff)
 * A dead bot is relaunched in ~1 min instead of whenever a human reads
 * Telegram. The worker keeps its own hourly alert as the backstop.
 *
 * Use: node scripts/supervise.mjs (or: pnpm supervise)
 * Env: ORACLE_SUPERVISE_ONCE=1 → launch + one health pass, then exit (CI).
 */
import { spawn } from "node:child_process";
import { existsSync, readFileSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const TMP = join(ROOT, ".tmp");
const BOT_HEARTBEAT = join(TMP, "bot_heartbeat.json");
const RESTART_REQUEST = join(TMP, "bot_restart_requested.json");
const BOT_STALE_MS = 10 * 60 * 1000;
const HEALTH_TICK_MS = 60 * 1000;
const RESTART_BACKOFF_MS = 30 * 1000;

const services = [
  { label: "oracle-web", filter: "@oracle/web", script: "start", heartbeat: null },
  { label: "oracle-bot", filter: "@oracle/bot", script: "start", heartbeat: BOT_HEARTBEAT },
  { label: "oracle-worker", filter: "@oracle/worker", script: "start", heartbeat: null },
];

const children = new Map();
const lastRestart = new Map();

function launch(svc) {
  const prev = children.get(svc.label);
  try {
    prev?.kill("SIGTERM");
  } catch {
    /* already dead */
  }
  process.stdout.write(`[supervise] launching ${svc.label}...\n`);
  const child = spawn("pnpm", ["--filter", svc.filter, "run", svc.script], {
    cwd: ROOT,
    stdio: "inherit",
    shell: true,
  });
  child.on("exit", (code) => {
    process.stderr.write(
      `[supervise] ${svc.label} exited with code ${code ?? "?"} — relaunching\n`
    );
    children.delete(svc.label);
    setTimeout(() => launch(svc), RESTART_BACKOFF_MS);
  });
  children.set(svc.label, child);
  lastRestart.set(svc.label, Date.now());
}

function heartbeatAgeMs(path) {
  try {
    const raw = JSON.parse(readFileSync(path, "utf8"));
    if (!raw?.at) return Infinity;
    return Date.now() - new Date(raw.at).getTime();
  } catch {
    return Infinity;
  }
}

function healthPass() {
  // 1. Dead children are relaunched by the exit handler; this covers the
  //    "process alive but wedged" case via the bot heartbeat.
  const botAge = heartbeatAgeMs(BOT_HEARTBEAT);
  const botChild = children.get("oracle-bot");
  const sinceRestart = Date.now() - (lastRestart.get("oracle-bot") ?? 0);
  if (botAge > BOT_STALE_MS && sinceRestart > BOT_STALE_MS && botChild) {
    process.stderr.write(
      `[supervise] bot heartbeat stale (${Math.round(botAge / 60000)}m) — restarting oracle-bot\n`
    );
    launch(services[1]);
    try {
      if (existsSync(RESTART_REQUEST)) rmSync(RESTART_REQUEST);
    } catch {
      /* best-effort */
    }
    return;
  }
  // 2. Worker's explicit restart nudge (written on every stale 10-min tick).
  if (existsSync(RESTART_REQUEST) && sinceRestart > RESTART_BACKOFF_MS) {
    process.stderr.write(`[supervise] worker requested bot restart — restarting oracle-bot\n`);
    launch(services[1]);
    try {
      rmSync(RESTART_REQUEST);
    } catch {
      /* best-effort */
    }
  }
}

function shutdown(signal) {
  process.stdout.write(`\n[supervise] shutting down all services...\n`);
  for (const c of children.values()) {
    try {
      c.kill(signal);
    } catch {
      /* already dead */
    }
  }
}

process.on("SIGINT", () => {
  shutdown("SIGINT");
  setTimeout(() => process.exit(0), 2000);
});
process.on("SIGTERM", () => {
  shutdown("SIGTERM");
  setTimeout(() => process.exit(0), 2000);
});

// Stagger: web → 3s → bot → 3s → worker (same as start-local.js before it).
launch(services[0]);
setTimeout(() => launch(services[1]), 3_000);
setTimeout(() => launch(services[2]), 6_000);

if (process.env.ORACLE_SUPERVISE_ONCE === "1") {
  setTimeout(() => {
    healthPass();
    process.exit(0);
  }, 6_500);
} else {
  setTimeout(function tick() {
    try {
      healthPass();
    } catch (e) {
      process.stderr.write(`[supervise] health pass failed: ${String(e)}\n`);
    }
    setTimeout(tick, HEALTH_TICK_MS);
  }, 60_000);
  process.stdout.write(
    "[supervise] all services queued + heartbeat watch active. Press Ctrl+C to stop all.\n"
  );
}
