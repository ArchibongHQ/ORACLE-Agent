/** ORACLE web server — zero-dep node:http.
 *  GET /          → Google-search-styled fixture input page
 *  POST /analyze  → analyse a typed fixture OR a pasted/uploaded list → HTML report
 *  GET /reports/:date → serve a previously generated report
 *  GET /picks/:date   → Top-39 value-picks table for a date
 *  GET /health    → liveness probe
 *
 *  Binds 0.0.0.0 by default for cloud deployment (set HOST=127.0.0.1 for local-only). Auth deferred — PRD §1.3. */

import { readFile } from "node:fs/promises";
import http from "node:http";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import type { FixtureJob, OracleConfig } from "@oracle/engine";
import { parseFixtureList } from "@oracle/engine";
import {
  buildConfig,
  fetchFixtureByName,
  formatPuntResult,
  loadEnv,
  loadSportyBetIndex,
  markFulfilled,
  readGoalsArtifact,
  readPuntState,
  runAnalysis,
  runCommentBarInstruction,
  runDisplaySlate,
  runOracleBetMarketSlate,
  runPuntAnalysis,
} from "@oracle/runtime";
import type { StoragePort } from "@oracle/storage";
import { GBrainAdapter, STORAGE_KEYS } from "@oracle/storage";
import {
  renderGoalsPage,
  renderNotice,
  renderPage,
  renderPicksPage,
  renderPuntPage,
} from "./page.js";

const __dir = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dir, "../../..");
const REPORTS_DIR = join(ROOT, ".tmp/reports");

export interface WebDeps {
  storage: StoragePort;
  config: OracleConfig;
}

export interface WebResponse {
  status: number;
  headers: Record<string, string>;
  body: string;
}

const html = (status: number, body: string): WebResponse => ({
  status,
  headers: { "content-type": "text/html; charset=utf-8" },
  body,
});
const jsonRes = (status: number, obj: unknown): WebResponse => ({
  status,
  headers: { "content-type": "application/json" },
  body: JSON.stringify(obj),
});

/** Parse a POST body (JSON or form-encoded) into the analyse fields. */
function parseBody(
  body: string,
  contentType: string
): {
  query?: string;
  league?: string;
  list?: string;
  code?: string;
  date?: string;
  instruction?: string;
} {
  if (!body) return {};
  if (contentType.includes("application/json")) {
    try {
      return JSON.parse(body) as Record<string, string>;
    } catch {
      return {};
    }
  }
  const params = new URLSearchParams(body);
  const out: {
    query?: string;
    league?: string;
    list?: string;
    code?: string;
    date?: string;
    instruction?: string;
  } = {};
  const q = params.get("query");
  if (q) out.query = q;
  const l = params.get("league");
  if (l) out.league = l;
  const list = params.get("list");
  if (list) out.list = list;
  const code = params.get("code");
  if (code) out.code = code;
  const date = params.get("date");
  if (date) out.date = date;
  const instruction = params.get("instruction");
  if (instruction) out.instruction = instruction;
  return out;
}

function splitFixture(s: string): { home: string; away: string } | null {
  const parts = s.split(/\s+vs\.?\s+/i);
  if (parts.length !== 2) return null;
  const home = parts[0]?.trim(),
    away = parts[1]?.trim();
  if (!home || !away) return null;
  return { home, away };
}

/** Pure request handler — routing + body. Returns a WebResponse (no socket I/O). */
export async function handleRequest(
  method: string,
  urlPath: string,
  body: string,
  contentType: string,
  deps: WebDeps
): Promise<WebResponse> {
  if (method === "GET" && urlPath === "/") return html(200, renderPage());
  // [Audit 2026] One-glance system status: heartbeats + store vitals. The
  // /health JSON probe stays machine-facing; this is the human-facing view of
  // the same signals plus pipeline volume (records analysed, closing-odds
  // snapshots captured), so "is ORACLE actually running and producing?" no
  // longer requires SSH + log grepping.
  if (method === "GET" && urlPath === "/dashboard") {
    return html(200, await renderDashboard(deps));
  }

  if (method === "GET" && urlPath === "/health") {
    // Worker heartbeat — stamped by apps/worker after each successful batch/resolve.
    let worker: unknown = null;
    try {
      worker = JSON.parse(await readFile(join(ROOT, ".tmp/worker_heartbeat.json"), "utf8"));
    } catch {
      /* worker not run yet on this machine — report null */
    }
    // Bot heartbeat — stamped by apps/bot after each successful Telegram poll cycle.
    let bot: unknown = null;
    try {
      bot = JSON.parse(await readFile(join(ROOT, ".tmp/bot_heartbeat.json"), "utf8"));
    } catch {
      /* bot not run yet on this machine — report null */
    }
    // [Audit 2026] LLM provider cooldowns — which cascade rungs are currently
    // rate-limited and for how long (item 7 completion). Empty array = all
    // rungs available. Best-effort: llm may not be linked in every deploy shape.
    let providerCooldowns: Array<{ key: string; coolingForMs: number }> = [];
    try {
      const { providerHealthSnapshot } = await import("@oracle/llm");
      providerCooldowns = providerHealthSnapshot();
    } catch {
      /* llm package unavailable — report empty */
    }
    return jsonRes(200, { ok: true, worker, bot, providerCooldowns });
  }

  if (method === "GET" && urlPath === "/punt") {
    return html(200, renderPuntPage(readPuntState(ROOT)));
  }

  if (method === "POST" && urlPath === "/punt") {
    const { code } = parseBody(body, contentType);
    if (!code?.trim()) {
      return html(400, renderPuntPage(readPuntState(ROOT), "⚠️ Enter a booking code."));
    }
    const result = await runPuntAnalysis(code.trim(), deps);
    if (result.oracleCode) markFulfilled(ROOT, code.trim());
    const block = formatPuntResult(result).replace(
      /[&<>]/g,
      (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c] as string
    );
    return html(200, renderPuntPage(readPuntState(ROOT), block));
  }

  if (method === "POST" && urlPath === "/comment") {
    const { date, instruction } = parseBody(body, contentType);
    if (!date?.trim() || !instruction?.trim()) {
      return html(400, renderNotice("Nothing to run", "Enter both a date and an instruction."));
    }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date.trim())) {
      return html(400, renderNotice("Bad request", "Date must be YYYY-MM-DD."));
    }
    const result = await runCommentBarInstruction(instruction.trim(), date.trim(), deps);
    if (
      result.action === "reanalyze_fixture" &&
      result.understood &&
      result.resultText.startsWith("<!DOCTYPE")
    ) {
      return html(200, result.resultText);
    }
    return html(200, renderPage(result.resultText));
  }

  if (method === "GET" && urlPath === "/goals") {
    const date = new Date().toISOString().slice(0, 10);
    const artifact = await readGoalsArtifact(date, join(ROOT, ".tmp/goals"));
    return html(200, renderGoalsPage(date, artifact));
  }

  if (method === "GET" && urlPath.startsWith("/goals/")) {
    const date = urlPath.slice("/goals/".length);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date))
      return html(400, renderNotice("Bad request", "Date must be YYYY-MM-DD."));
    const artifact = await readGoalsArtifact(date, join(ROOT, ".tmp/goals"));
    return html(200, renderGoalsPage(date, artifact));
  }

  if (method === "GET" && urlPath.startsWith("/reports/")) {
    const date = urlPath.slice("/reports/".length);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date))
      return html(400, renderNotice("Bad request", "Report date must be YYYY-MM-DD."));
    try {
      const file = await readFile(join(REPORTS_DIR, `oracle-${date}.html`), "utf8");
      return html(200, file);
    } catch {
      return html(404, renderNotice("Not found", `No report for ${date}.`));
    }
  }

  // Top-39 value picks for a date — same consensus ranking the daily HTML
  // report's Top-39 table + Telegram caption use (Phase H).
  if (method === "GET" && urlPath.startsWith("/picks/")) {
    const date = urlPath.slice("/picks/".length);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date))
      return html(400, renderNotice("Bad request", "Picks date must be YYYY-MM-DD."));
    try {
      const index = await loadSportyBetIndex(date);
      if (!index?.events.length) {
        return html(404, renderNotice("Not found", `No picks for ${date}.`));
      }
      // [2026-08-25 engine-consolidation, M8] The /picks/ page consumes THE
      // SINGLE ENGINE slate — no parallel summarizeGreenFlags/rankBetCandidates
      // path. selectedTop39 rows adapt onto the BetCandidate shape that
      // renderPicksPage already renders.
      // [2026-10-04 P8] Through the engine facade (display-only, ts mode — a web
      // request has no engine inputs file, so it never spawns Python).
      const slate = await runDisplaySlate({
        date,
        tsRun: () => runOracleBetMarketSlate(index.events, { date }),
      });
      const candidates = slate.selectedTop39.map((c) => ({
        home: c.home,
        away: c.away,
        league: c.league,
        kickoffUtc: c.kickoffUtc,
        market: c.market,
        bookOdds: c.bookOdds,
        modelProb: c.modelProb,
        marketProb: c.bookProb,
        ev: c.ev,
        edge: c.edge,
        flagCount: c.flagCount,
        flags: c.flags,
        dqs: c.dqs,
        consensus: c.consensus,
        reason: c.rationale,
      }));
      return html(200, renderPicksPage(date, candidates));
    } catch {
      return html(404, renderNotice("Not found", `No picks for ${date}.`));
    }
  }

  if (method === "POST" && urlPath === "/analyze") {
    const { query, league, list } = parseBody(body, contentType);

    let jobs: FixtureJob[];
    if (list?.trim()) {
      jobs = parseFixtureList(list);
    } else if (query?.trim()) {
      const split = splitFixture(query);
      if (!split)
        return html(
          400,
          renderNotice("Could not parse", `Expected "Home vs Away", got "${query}".`)
        );
      const job = await fetchFixtureByName(
        split.home,
        split.away,
        deps.config.oddsApiKey,
        league || undefined
      );
      jobs = job ? [job] : [];
    } else {
      return html(400, renderNotice("Nothing to analyse", "Enter a fixture or paste a list."));
    }

    if (!jobs.length) {
      return html(
        200,
        renderNotice(
          "No odds found",
          "Could not find live odds for that fixture. Try a league hint, or paste the fixture into the list box."
        )
      );
    }

    const { reportHtml } = await runAnalysis(jobs, deps, {
      trigger: "manual",
      batchOptions: { rankingMode: deps.config.rankingMode },
      includeFixtureEnrichment: true,
    });
    return html(200, reportHtml);
  }

  return html(404, renderNotice("Not found", `No route for ${method} ${urlPath}.`));
}

function esc(v: unknown): string {
  if (v === null || v === undefined) return "";
  // Entities built by concatenation so formatters can't normalize them away.
  const AMP = "&" + "amp;";
  const LT = "&" + "lt;";
  const GT = "&" + "gt;";
  return String(v).replace(/&/g, AMP).replace(/</g, LT).replace(/>/g, GT);
}

async function readJsonFile(path: string): Promise<unknown> {
  try {
    return JSON.parse(await readFile(path, "utf8"));
  } catch {
    return null;
  }
}

/** [Audit 2026] Human-facing status dashboard (GET /dashboard). */
async function renderDashboard(deps: WebDeps): Promise<string> {
  const worker = (await readJsonFile(join(ROOT, ".tmp/worker_heartbeat.json"))) as Record<
    string,
    unknown
  > | null;
  const bot = (await readJsonFile(join(ROOT, ".tmp/bot_heartbeat.json"))) as Record<
    string,
    unknown
  > | null;

  let records = 0;
  let lastAnalysed = "—";
  let snapshots = 0;
  try {
    const analysis =
      (await deps.storage.get<Array<{ analysedAt?: string }>>(STORAGE_KEYS.analysisRecords)) ?? [];
    records = analysis.length;
    const times = analysis
      .map((r) => r.analysedAt ?? "")
      .filter(Boolean)
      .sort();
    lastAnalysed = times.at(-1) ?? "—";
    const snaps = (await deps.storage.get<unknown[]>(STORAGE_KEYS.closingOddsSnapshots)) ?? [];
    snapshots = snaps.length;
  } catch {
    /* store unavailable — dashboard still renders with zeros */
  }

  const row = (label: string, value: string) =>
    `<tr><td>${esc(label)}</td><td><b>${esc(value)}</b></td></tr>`;
  return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>ORACLE Dashboard</title>
<style>body{font-family:-apple-system,"Segoe UI",Roboto,sans-serif;background:#0f1512;color:#e8efe9;margin:0;padding:32px}
h1{font-size:20px}table{border-collapse:collapse;margin-top:12px}
td{padding:6px 14px;border-bottom:1px solid #26332c;font-size:14px}
td:first-child{color:#8ea69c}.ok{color:#57d8b4}.warn{color:#f0a94e}</style></head><body>
<h1>ORACLE — System Dashboard</h1>
<table>
${row("Worker heartbeat", worker ? JSON.stringify(worker).slice(0, 120) : "⚠ none on disk")}
${row("Bot heartbeat", bot ? JSON.stringify(bot).slice(0, 120) : "⚠ none on disk")}
${row("Analysis records", String(records))}
${row("Last analysed at", lastAnalysed)}
${row("Closing-odds snapshots", String(snapshots))}
</table>
<p style="color:#8ea69c;font-size:12px">Machine-readable probe: <a style="color:#57d8b4" href="/health">/health</a></p>
</body></html>`;
}

function readReqBody(req: http.IncomingMessage): Promise<string> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    req.on("data", (c) => chunks.push(c as Buffer));
    req.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    req.on("error", reject);
  });
}

export interface ServerOptions {
  port?: number;
  host?: string;
  deps?: WebDeps;
}

/** Start the HTTP server. Owns a single GBrainAdapter unless deps are injected (tests). */
export function startServer(opts: ServerOptions = {}): http.Server {
  const port = opts.port ?? Number(process.env.PORT ?? 8787);
  const host = opts.host ?? process.env.HOST ?? "0.0.0.0";
  const deps: WebDeps = opts.deps ?? {
    storage: new GBrainAdapter(join(ROOT, ".tmp/gbrain")),
    config: buildConfig(
      loadEnv(join(ROOT, ".env")),
      join(ROOT, ".tmp/oracle-store/league_baselines.json")
    ),
  };

  const server = http.createServer((req, res) => {
    void (async () => {
      try {
        const method = req.method ?? "GET";
        const urlPath = (req.url ?? "/").split("?")[0]!;
        const body = method === "POST" ? await readReqBody(req) : "";
        const contentType = req.headers["content-type"] ?? "";
        const r = await handleRequest(method, urlPath, body, contentType, deps);
        res.writeHead(r.status, r.headers);
        res.end(r.body);
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        res.writeHead(500, { "content-type": "text/html; charset=utf-8" });
        res.end(renderNotice("Server error", msg));
      }
    })();
  });

  server.listen(port, host, () => {});
  return server;
}

const isMain = process.argv[1] != null && import.meta.url === pathToFileURL(process.argv[1]).href;
if (isMain) startServer();
