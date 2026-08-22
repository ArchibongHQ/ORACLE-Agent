#!/usr/bin/env node
/** [Audit 2026] ORACLE MCP server — deferred item #12, now implemented.
 *
 *  Zero-dependency Model Context Protocol server over stdio (newline-delimited
 *  JSON-RPC 2.0, per the MCP stdio transport). Exposes ORACLE's operational
 *  jobs as tools so ANY MCP client (Claude Code, an IDE agent, a scheduler
 *  bot) can drive the feedback loop without shell access to this box:
 *
 *    oracle_status          — store vitals + worker/bot heartbeats
 *    oracle_backfill        — stamp resolved scores onto analysis records
 *    oracle_self_audit      — Brier/log-loss/reliability calibration report
 *
 *  Design notes:
 *  - Wraps the existing scripts/*.mjs jobs as child processes rather than
 *    importing @oracle/* — keeps this file dependency-free and version-stable
 *    against workspace refactors.
 *  - State-changing tools (backfill) are idempotent by construction; still,
 *    callers should treat oracle_backfill as a maintenance action.
 *
 *  Register in an MCP client config, e.g. (Claude Code):
 *    claude mcp add oracle -- node "<repo>/tools/mcp_server.mjs"
 */
import { spawn } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const STORE_DIR = process.env.ORACLE_STORE_DIR ?? join(ROOT, ".tmp/oracle-store");
const PROTOCOL_VERSION = "2025-06-18";
// Literal newline built at runtime so the source never embeds escape sequences
// that editors/formatters might normalize.
const NL = String.fromCodePoint(10);

// ── Tool implementations ────────────────────────────────────────────────────

function loadStore(name) {
  const p = join(STORE_DIR, name);
  if (!existsSync(p)) return null;
  try {
    const raw = JSON.parse(readFileSync(p, "utf8"));
    return Array.isArray(raw) ? raw : Array.isArray(raw?.records) ? raw.records : null;
  } catch {
    return null;
  }
}

function toolStatus() {
  const analysis = loadStore("oracle_v2026_analysis.json") ?? [];
  const resolutions = loadStore("oracle_v2026_resolution.json") ?? [];
  const stamped = analysis.filter((r) => Number.isFinite(r?.result?.homeGoals)).length;
  const readHeartbeat = (f) => {
    const p = join(ROOT, ".tmp", f);
    if (!existsSync(p)) return null;
    try {
      return JSON.parse(readFileSync(p, "utf8"));
    } catch {
      return null;
    }
  };
  return {
    content: [
      {
        type: "text",
        text: JSON.stringify(
          {
            storeDir: STORE_DIR,
            analysisRecords: analysis.length,
            resolutionRecords: resolutions.length,
            resultsStamped: stamped,
            calibrationCoverage: analysis.length ? +(stamped / analysis.length).toFixed(3) : 0,
            workerHeartbeat: readHeartbeat("worker_heartbeat.json"),
            botHeartbeat: readHeartbeat("bot_heartbeat.json"),
          },
          null,
          2
        ),
      },
    ],
  };
}

function runScript(script, args = []) {
  return new Promise((resolve) => {
    const child = spawn(process.execPath, [join(ROOT, "scripts", script), ...args], {
      cwd: ROOT,
      timeout: 120_000,
    });
    let out = "";
    let err = "";
    child.stdout.on("data", (c) => (out += c));
    child.stderr.on("data", (c) => (err += c));
    child.on("close", (code) => resolve({ code, output: `${out}${err}`.trim().slice(0, 4000) }));
    child.on("error", (e) => resolve({ code: -1, output: String(e) }));
  });
}

async function toolBackfill(args) {
  const cliArgs = [];
  if (args?.dryRun === true) cliArgs.push("--dry-run");
  if (typeof args?.storeDir === "string") cliArgs.push("--store", args.storeDir);
  const r = await runScript("backfill_results.mjs", cliArgs);
  return {
    content: [
      {
        type: "text",
        text: `exit=${r.code}
${r.output}`,
      },
    ],
    isError: r.code !== 0,
  };
}

async function toolSelfAudit(args) {
  const cliArgs = ["--min-samples", String(args?.minSamples ?? 30)];
  if (typeof args?.storeDir === "string") cliArgs.push("--store", args.storeDir);
  const r = await runScript("self_audit_calibration.mjs", cliArgs);
  return {
    content: [
      {
        type: "text",
        text: `exit=${r.code}
${r.output}`,
      },
    ],
    isError: r.code !== 0,
  };
}

const TOOLS = [
  {
    name: "oracle_status",
    description:
      "ORACLE system status: analysis/resolution record counts, calibration coverage, worker+bot heartbeats.",
    inputSchema: { type: "object", properties: {}, additionalProperties: false },
  },
  {
    name: "oracle_backfill",
    description:
      "Stamp resolved final scores onto analysis records (idempotent offline join). Set dryRun=true to preview counts without writing.",
    inputSchema: {
      type: "object",
      properties: {
        dryRun: { type: "boolean", description: "Preview only — do not write the store." },
        storeDir: { type: "string", description: "Override the store directory." },
      },
      additionalProperties: false,
    },
  },
  {
    name: "oracle_self_audit",
    description:
      "Calibration self-audit: Brier score, log loss, reliability buckets for ORACLE's stored picks vs recorded outcomes.",
    inputSchema: {
      type: "object",
      properties: {
        minSamples: {
          type: "number",
          description: "Minimum samples per reliability bucket (default 30).",
        },
        storeDir: { type: "string", description: "Override the store directory." },
      },
      additionalProperties: false,
    },
  },
];

// ── Minimal MCP stdio loop ──────────────────────────────────────────────────

function reply(id, result) {
  process.stdout.write(`${JSON.stringify({ jsonrpc: "2.0", id, result })}${NL}`);
}
function replyError(id, code, message) {
  process.stdout.write(`${JSON.stringify({ jsonrpc: "2.0", id, error: { code, message } })}${NL}`);
}

let buffer = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => {
  buffer += chunk;
  for (;;) {
    const idx = buffer.indexOf(NL);
    if (idx < 0) break;
    const line = buffer.slice(0, idx).trim();
    buffer = buffer.slice(idx + 1);
    if (!line) continue;
    let msg;
    try {
      msg = JSON.parse(line);
    } catch {
      replyError(null, -32700, "Parse error");
      continue;
    }
    void handle(msg);
  }
});
process.stdin.on("end", () => process.exit(0));

async function handle(msg) {
  const { id, method, params } = msg;
  if (method === undefined && msg.result !== undefined) return; // response frame
  switch (method) {
    case "initialize":
      reply(id, {
        protocolVersion: PROTOCOL_VERSION,
        capabilities: { tools: {} },
        serverInfo: { name: "oracle-mcp", version: "1.0.0" },
      });
      break;
    case "notifications/initialized":
      break; // notification — no reply
    case "ping":
      reply(id, {});
      break;
    case "tools/list":
      reply(id, { tools: TOOLS });
      break;
    case "tools/call": {
      const tool = TOOLS.find((t) => t.name === params?.name);
      if (!tool) {
        replyError(id, -32602, `Unknown tool: ${params?.name}`);
        break;
      }
      try {
        const result =
          tool.name === "oracle_status"
            ? toolStatus()
            : tool.name === "oracle_backfill"
              ? await toolBackfill(params?.arguments)
              : await toolSelfAudit(params?.arguments);
        reply(id, result);
      } catch (err) {
        reply(id, {
          content: [{ type: "text", text: String(err) }],
          isError: true,
        });
      }
      break;
    }
    default:
      if (id !== undefined && id !== null) replyError(id, -32601, `Method not found: ${method}`);
  }
}

process.stderr.write(`[oracle-mcp] ready on stdio${NL}`);
