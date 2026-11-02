/** sfptChat — natural-English Telegram agent for the SFPT selection engine (owner decision D9).
 *
 *  Free-text messages are PLANNED by Sonnet 5.5 (local Claude CLI) into a list of
 *  actions drawn from a FIXED registry (`ACTIONS`). Sonnet never runs anything: this
 *  module validates the plan, executes each action through an injected executor
 *  (`deps.exec`), then asks Sonnet to write the reply ONLY from those outputs. A reply
 *  containing a number that is not in the outputs is discarded for the raw template text.
 *
 *  Pure/testable: no network, no shell except `callClaudeCli`, which never throws. */

import { execFile, spawn } from "node:child_process";
import { existsSync, mkdirSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";

// ── Action registry ──────────────────────────────────────────────────────────

export type ActionName =
  | "candidates"
  | "acca"
  | "adjudicate"
  | "keys"
  | "report"
  | "today"
  | "yesterday"
  | "status"
  | "fixtures"
  | "analyse"
  | "punt"
  | "picks"
  | "run"
  | "scrape"
  | "goals_run"
  | "resolve"
  | "validate"
  | "coverage"
  | "config";

export type Args = Record<string, unknown>;

export interface PickInput {
  home: string;
  away: string;
  market: string;
  selection: string;
  odds: number;
  key?: string;
}

export interface ActionSpec {
  adminOnly: boolean;
  /** One-line schema shown to the planner. */
  schema: string;
  /** Plain-English triggers shown to the planner. */
  triggers: string;
  /** Returns the cleaned args, or null when required args are missing/invalid. */
  validate: (raw: Args) => Args | null;
}

const DATE_RX = /^\d{4}-\d{2}-\d{2}$/;
const str = (v: unknown, max = 160): string | null =>
  typeof v === "string" && v.trim() && v.trim().length <= max ? v.trim() : null;
const num = (v: unknown): number | null => {
  const n = typeof v === "string" && v.trim() ? Number(v) : v;
  return typeof n === "number" && Number.isFinite(n) ? n : null;
};
const clampInt = (v: unknown, def: number, max: number): number => {
  const n = num(v);
  if (n === null || n < 1) return def;
  return Math.min(Math.floor(n), max);
};
const oddsArg = (v: unknown): number | null => {
  const n = num(v);
  return n !== null && n > 1 && n < 100 ? n : null;
};
const dateArg = (v: unknown): string | null =>
  typeof v === "string" && DATE_RX.test(v.trim()) ? v.trim() : null;

const noArgs = (): Args => ({});

function validatePicks(v: unknown): PickInput[] | null {
  if (!Array.isArray(v) || v.length === 0 || v.length > 60) return null;
  const out: PickInput[] = [];
  for (const p of v) {
    if (!p || typeof p !== "object") return null;
    const r = p as Args;
    const home = str(r.home);
    const away = str(r.away);
    const odds = oddsArg(r.odds);
    if (!home || !away || odds === null) return null;
    const market = typeof r.market === "string" ? r.market.trim().slice(0, 160) : "";
    const selection = typeof r.selection === "string" ? r.selection.trim().slice(0, 160) : "";
    const key = str(r.key, 60);
    out.push({ home, away, market, selection, odds, ...(key ? { key } : {}) });
  }
  return out;
}

export const ACTIONS: Record<ActionName, ActionSpec> = {
  candidates: {
    adminOnly: false,
    schema: "candidates{n?:int (default 40, max 60), minOdds?:number, maxOdds?:number}",
    triggers:
      "bet candidates / best picks / selections / signals / value / banker picks from a fixtures file, folder or snapshot",
    validate: (a) => {
      const out: Args = { n: clampInt(a.n, 40, 60) };
      const lo = oddsArg(a.minOdds);
      const hi = oddsArg(a.maxOdds);
      if (lo !== null) out.minOdds = lo;
      if (hi !== null) out.maxOdds = hi;
      return out;
    },
  },
  acca: {
    adminOnly: false,
    schema: "acca{n?:int (default 10, max 40), book?:boolean}",
    triggers: "an acca / accumulator / slip / multiple / the top N legs",
    validate: (a) => ({ n: clampInt(a.n, 10, 40), book: a.book === true }),
  },
  adjudicate: {
    adminOnly: false,
    schema: "adjudicate{picks:[{home,away,market,selection,odds}]}",
    triggers:
      "the user pastes or lists their own picks and asks to adjudicate / check / verify / keep-modify-remove them",
    validate: (a) => {
      const picks = validatePicks(a.picks);
      return picks ? { picks } : null;
    },
  },
  keys: {
    adminOnly: false,
    schema: "keys{fixture:string 'Home v Away'}",
    triggers: "list the priceable market keys for one fixture",
    validate: (a) => {
      const fixture = str(a.fixture);
      return fixture ? { fixture } : null;
    },
  },
  report: {
    adminOnly: false,
    schema: "report{date?:YYYY-MM-DD}",
    triggers: "send the HTML report (today or a date)",
    validate: (a) => {
      const d = dateArg(a.date);
      return d ? { date: d } : {};
    },
  },
  today: {
    adminOnly: false,
    schema: "today",
    triggers: "today's summary",
    validate: noArgs,
  },
  yesterday: {
    adminOnly: false,
    schema: "yesterday",
    triggers: "yesterday's results",
    validate: noArgs,
  },
  status: {
    adminOnly: false,
    schema: "status",
    triggers: "is the bot / worker running, last run time",
    validate: noArgs,
  },
  fixtures: {
    adminOnly: false,
    schema: "fixtures{date?:YYYY-MM-DD}",
    triggers: "send the raw scraped fixtures data report",
    validate: (a) => {
      const d = dateArg(a.date);
      return d ? { date: d } : {};
    },
  },
  analyse: {
    adminOnly: false,
    schema: "analyse{home:string, away:string, league?:string}",
    triggers: "analyse one named fixture",
    validate: (a) => {
      const home = str(a.home);
      const away = str(a.away);
      if (!home || !away) return null;
      const league = str(a.league);
      return { home, away, ...(league ? { league } : {}) };
    },
  },
  punt: {
    adminOnly: false,
    schema: "punt{code:string (4-16 letters/digits)}",
    triggers: "counter-analyse a SportyBet booking code",
    validate: (a) => {
      const code = str(a.code, 16);
      return code && /^[A-Za-z0-9]{4,16}$/.test(code) ? { code } : null;
    },
  },
  picks: {
    adminOnly: false,
    schema: "picks",
    triggers: "reprint today's board legs",
    validate: noArgs,
  },
  run: {
    adminOnly: true,
    schema: "run",
    triggers: "run the full daily analysis batch now",
    validate: noArgs,
  },
  scrape: {
    adminOnly: true,
    schema: "scrape",
    triggers: "scrape SportyBet now",
    validate: noArgs,
  },
  goals_run: {
    adminOnly: true,
    schema: "goals_run",
    triggers: "run the goals ACCA pipeline now",
    validate: noArgs,
  },
  resolve: {
    adminOnly: true,
    schema: "resolve",
    triggers: "resolve yesterday's fixtures",
    validate: noArgs,
  },
  validate: {
    adminOnly: true,
    schema: "validate",
    triggers: "check missing API keys",
    validate: noArgs,
  },
  coverage: {
    adminOnly: true,
    schema: "coverage",
    triggers: "list league coverage",
    validate: noArgs,
  },
  config: {
    adminOnly: true,
    schema: "config{k:string, v:string}",
    triggers: "change a setting",
    validate: (a) => {
      const k = str(a.k, 64);
      const v = str(a.v, 256);
      if (!k || !v || !/^[A-Za-z0-9_]{1,64}$/.test(k) || !/^[\w.+-]{1,256}$/.test(v)) return null;
      return { k, v };
    },
  },
};
export const MAX_ACTIONS = 3;
export const SONNET_MODEL = "claude-sonnet-5-5";

// ── Plan prompt + parsing ────────────────────────────────────────────────────

export function buildPlanPrompt(opts: {
  text: string;
  isAdmin: boolean;
  today: string;
  snapshotAgeHours?: number | null;
}): string {
  const names = (Object.keys(ACTIONS) as ActionName[]).filter(
    (n) => opts.isAdmin || !ACTIONS[n].adminOnly
  );
  const registry = names.map((n) => `- ${ACTIONS[n].schema} :: ${ACTIONS[n].triggers}`).join("\n");
  const age =
    opts.snapshotAgeHours == null
      ? "unknown"
      : `${Math.round(opts.snapshotAgeHours * 10) / 10} hours`;
  return [
    "You are the planner for ORACLE, a football betting-selection assistant on Telegram.",
    "Turn the user's message into a list of ACTIONS from the fixed registry below. You do not run anything; code does.",
    "",
    "ACTION REGISTRY (name{args} :: when to use it):",
    registry,
    "",
    "Trigger lists:",
    `1. candidates: ${ACTIONS.candidates.triggers}.`,
    `2. acca: ${ACTIONS.acca.triggers}. Set book=true only if the user asks to book / load it on SportyBet.`,
    `3. adjudicate: ${ACTIONS.adjudicate.triggers}. Copy each pick into picks[] as {home,away,market,selection,odds}.`,
    "",
    `Today is ${opts.today}. Fixture snapshot age: ${age}.`,
    `The user is ${opts.isAdmin ? "ADMIN" : "a regular user (admin actions are unavailable)"}.`,
    "",
    "OUTPUT CONTRACT. Return JSON only, exactly this shape, no prose, no markdown fences:",
    '{"actions":[{"name":"...","args":{...}}],"clarify":"optional question"}',
    `Rules: at most ${MAX_ACTIONS} actions; use only names from the registry; never invent actions; never include shell commands;`,
    'if the request is ambiguous or no action fits, return {"actions":[],"clarify":"<one short question>"}.',
    "",
    "USER MESSAGE:",
    opts.text.slice(0, 6000),
  ].join("\n");
}

export interface PlanAction {
  name: ActionName;
  args: Args;
}

export interface Plan {
  ok: boolean;
  actions: PlanAction[];
  clarify?: string;
  /** Human-readable notes about admin-only actions refused for a non-admin. */
  refusals: string[];
  /** Names/args dropped as unknown or invalid. */
  dropped: string[];
  error?: string;
}

function unwrapEnvelope(raw: string): string {
  const t = raw.trim();
  if (t.startsWith("{")) {
    try {
      const env = JSON.parse(t) as Record<string, unknown>;
      if (typeof env.result === "string") return env.result;
    } catch {
      /* not an envelope — treat as the plan itself */
    }
  }
  return t;
}

function stripFences(s: string): string {
  const m = s.match(/```(?:json)?\s*([\s\S]*?)```/i);
  return (m ? (m[1] ?? "") : s).trim();
}

export function parsePlan(rawCliOutput: string, opts: { isAdmin: boolean }): Plan {
  const bad = (error: string): Plan => ({
    ok: false,
    actions: [],
    refusals: [],
    dropped: [],
    error,
  });
  if (typeof rawCliOutput !== "string" || !rawCliOutput.trim()) return bad("empty plan");
  const inner = stripFences(unwrapEnvelope(rawCliOutput));
  const first = inner.indexOf("{");
  const last = inner.lastIndexOf("}");
  let parsed: unknown;
  try {
    if (first < 0 || last <= first) throw new Error("no object");
    parsed = JSON.parse(inner.slice(first, last + 1));
  } catch {
    return bad("plan was not valid JSON");
  }
  if (!parsed || typeof parsed !== "object") return bad("plan was not an object");
  const obj = parsed as Args;
  const list = Array.isArray(obj.actions) ? obj.actions : [];
  const plan: Plan = { ok: true, actions: [], refusals: [], dropped: [] };
  for (const item of list) {
    if (!item || typeof item !== "object") continue;
    const rec = item as Args;
    const name = typeof rec.name === "string" ? rec.name.trim() : "";
    if (!Object.hasOwn(ACTIONS, name)) {
      plan.dropped.push(name || "(unnamed)");
      continue;
    }
    const spec = ACTIONS[name as ActionName];
    if (spec.adminOnly && !opts.isAdmin) {
      plan.refusals.push(`"${name}" is admin-only, so I did not run it.`);
      continue;
    }
    const rawArgs =
      rec.args && typeof rec.args === "object" && !Array.isArray(rec.args)
        ? (rec.args as Args)
        : {};
    const args = spec.validate(rawArgs);
    if (!args) {
      plan.dropped.push(`${name} (invalid args)`);
      continue;
    }
    plan.actions.push({ name: name as ActionName, args });
  }
  if (typeof obj.clarify === "string" && obj.clarify.trim()) {
    plan.clarify = obj.clarify.trim().slice(0, 400);
  }
  return plan;
}

// ── Claude CLI ───────────────────────────────────────────────────────────────

export interface CliResult {
  ok: boolean;
  text: string;
  error?: string;
}

function killTree(pid: number | undefined): void {
  if (pid == null) return;
  if (process.platform === "win32") {
    execFile("taskkill", ["/pid", String(pid), "/T", "/F"], () => {});
  } else {
    try {
      process.kill(pid, "SIGKILL");
    } catch {
      /* already gone */
    }
  }
}

/** [2026-10-29] A bare `claude -p` run from the repo loads the global/project instructions, every skill and
 *  the tool list into EACH call (~65k input tokens, ~$0.26 measured). The chat agent needs none of it (one
 *  turn, JSON in/out), so run from an empty directory with skills, tools, MCP and session saving off
 *  (~7k tokens, ~$0.03). */
export const CLI_LEAN_ARGS: readonly string[] = [
  "--disable-slash-commands",
  "--tools",
  "",
  "--strict-mcp-config",
  "--no-session-persistence",
  "--setting-sources",
  "user",
  "--exclude-dynamic-system-prompt-sections",
];

function leanCliCwd(): string | undefined {
  const dir = join(tmpdir(), "oracle_claude_cwd");
  try {
    mkdirSync(dir, { recursive: true });
    return dir;
  } catch {
    return undefined;
  }
}

function resolveClaudeBin(): string {
  if (process.env.CLAUDE_BIN?.trim()) return process.env.CLAUDE_BIN.trim();
  const cand = join(
    homedir(),
    ".local",
    "bin",
    process.platform === "win32" ? "claude.exe" : "claude"
  );
  return existsSync(cand) ? cand : "claude";
}

const LIMIT_RX = /usage limit|rate limit|limit reached|too many requests|overloaded|\b429\b|quota/i;

/** Spawns `claude -p --model <model> --output-format json --max-turns 1` with the prompt on
 *  stdin. Never throws. Error strings: "timeout", "not installed", "usage limit", else the cause. */
export function callClaudeCli(
  prompt: string,
  opts: { timeoutMs?: number; model?: string } = {}
): Promise<CliResult> {
  const timeoutMs = opts.timeoutMs ?? 60_000;
  const model = opts.model ?? SONNET_MODEL;
  return new Promise((resolve) => {
    const profile = process.env.CLAUDE_USERPROFILE;
    const env = profile
      ? { ...process.env, USERPROFILE: profile, HOME: profile }
      : { ...process.env };
    let out = "";
    let err = "";
    let settled = false;
    const done = (r: CliResult) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(r);
    };
    let child: ReturnType<typeof spawn>;
    const bin = resolveClaudeBin();
    try {
      child = spawn(
        bin,
        ["-p", "--model", model, "--output-format", "json", "--max-turns", "1", ...CLI_LEAN_ARGS],
        {
          env,
          cwd: leanCliCwd(),
        }
      );
    } catch (e) {
      resolve({ ok: false, text: "", error: `claude CLI not installed (${String(e)})` });
      return;
    }
    const timer = setTimeout(() => {
      killTree(child.pid);
      done({ ok: false, text: "", error: `timeout after ${Math.round(timeoutMs / 1000)}s` });
    }, timeoutMs);
    const CAP = 512 * 1024;
    child.stdout?.on("data", (c: Buffer) => {
      if (out.length < CAP) out += c.toString("utf8");
    });
    child.stderr?.on("data", (c: Buffer) => {
      if (err.length < 8192) err += c.toString("utf8");
    });
    child.on("error", (e: NodeJS.ErrnoException) =>
      done({
        ok: false,
        text: "",
        error:
          e.code === "ENOENT"
            ? `claude CLI not installed (${bin})`
            : `claude CLI failed to start: ${e.message}`,
      })
    );
    child.on("close", (code) => {
      let result = "";
      let isError = false;
      try {
        const env2 = JSON.parse(out) as Record<string, unknown>;
        if (typeof env2.result === "string") result = env2.result;
        isError = env2.is_error === true;
      } catch {
        result = out.trim();
      }
      if (isError || code !== 0 || !result.trim()) {
        const msg = (isError ? result : err || result || `exit ${code}`).trim().slice(0, 300);
        done({
          ok: false,
          text: "",
          error: LIMIT_RX.test(msg) ? `usage limit (${msg.slice(0, 120)})` : msg || `exit ${code}`,
        });
        return;
      }
      done({ ok: true, text: result });
    });
    child.stdin?.on("error", () => {});
    child.stdin?.write(prompt);
    child.stdin?.end();
  });
}

// ── Answer prompt + numeric grounding ────────────────────────────────────────

export interface ActionOutput {
  name: string;
  ok: boolean;
  text: string;
}

export function buildAnswerPrompt(opts: { userText: string; results: ActionOutput[] }): string {
  const blocks = opts.results
    .map((r) => `### ${r.name}${r.ok ? "" : " (FAILED)"}\n${r.text.slice(0, 12000)}`)
    .join("\n\n");
  return [
    "You write the Telegram reply for ORACLE, a football betting-selection assistant.",
    "Write the reply ONLY from the executor outputs below. Rules:",
    '- Plain football English. Lead each reason with the deciding fact, then the price logic, then any swap; use counts ("8 of 10") not vague words.',
    "- Do NOT introduce any number, odds, percentage, date or time that is not in the outputs.",
    "- Keep pick lines in the template format: `7. 20:45 | Home v Away (League) | Selection @odds | stats 90% vs odds 73% | reason`.",
    "- Keep adjudication grouped KEEP / MODIFY / REMOVE / REVIEW with one reason line per pick.",
    "- Keep any caveat lines (starting with #) as short notes at the top; keep acca cumulative lines as-is.",
    "- If an output FAILED or says REVIEW, say so plainly. No greetings, no sign-off, no markdown tables.",
    "",
    `USER ASKED: ${opts.userText.slice(0, 1000)}`,
    "",
    "EXECUTOR OUTPUTS:",
    blocks,
  ].join("\n");
}

const NUM_RX = /(?<![A-Za-z])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![A-Za-z])\d+(?:\.\d+)?/g;

function numbersIn(s: string): string[] {
  return (s.match(NUM_RX) ?? []).map((n) => n.replace(/,/g, ""));
}

/** True only if every number in `reply` appears in `outputs` (within rounding; a fraction and its
 *  percent form count as the same number). List-marker numerals ("1. ") are ignored. */
export function numbersGrounded(reply: string, outputs: string | string[]): boolean {
  const src = Array.isArray(outputs) ? outputs.join("\n") : outputs;
  const pool = [...new Set(numbersIn(src))].map(Number);
  const cleaned = reply.replace(/^\s*\d+[.)]\s/gm, "");
  for (const tok of numbersIn(cleaned)) {
    const r = Number(tok);
    const dec = tok.includes(".") ? (tok.split(".")[1] ?? "").length : 0;
    const tol = 0.5 * 10 ** -dec + 1e-9;
    const hit = pool.some(
      (o) => Math.abs(r - o) <= tol || Math.abs(r - o * 100) <= tol || Math.abs(r - o / 100) <= tol
    );
    if (!hit) return false;
  }
  return true;
}

// ── Bare booking-code rule ───────────────────────────────────────────────────

const CODE_STOPWORDS = new Set([
  "PICKS",
  "ACCA",
  "VALUE",
  "TODAY",
  "HELP",
  "STATUS",
  "REPORT",
  "GOALS",
  "START",
  "KEYS",
  "HELLO",
]);

/** A bare message is a SportyBet booking code only when it is 4-16 alphanumerics AND either
 *  mixes digits with letters, or is all upper-case. Plain words ("picks", "acca", "value") are not. */
export function isBareBookingCode(token: string): boolean {
  const t = token.trim();
  if (!/^[A-Za-z0-9]{4,16}$/.test(t)) return false;
  if (CODE_STOPWORDS.has(t.toUpperCase())) return false;
  const mixed = /\d/.test(t) && /[A-Za-z]/.test(t);
  return mixed || t === t.toUpperCase();
}

// ── Chunking ─────────────────────────────────────────────────────────────────

export function formatChunks(text: string, max = 4000): string[] {
  const chunks: string[] = [];
  let cur = "";
  const push = () => {
    if (cur) chunks.push(cur);
    cur = "";
  };
  for (const line of text.split("\n")) {
    if (line.length > max) {
      push();
      for (let i = 0; i < line.length; i += max) chunks.push(line.slice(i, i + max));
      continue;
    }
    if (cur && cur.length + 1 + line.length > max) push();
    cur = cur ? `${cur}\n${line}` : line;
  }
  push();
  return chunks.length ? chunks : [""];
}

// ── Pasted picks ─────────────────────────────────────────────────────────────

export interface ParsedPicks {
  picks: PickInput[];
  unparsed: string[];
}

const FIX_RX = /^(.+?)\s+(?:v|vs\.?|-v-)\s+(.+)$/i;

export function parsePastedPicks(text: string): ParsedPicks {
  const picks: PickInput[] = [];
  const unparsed: string[] = [];
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.replace(/^\s*(?:\d+[.)]|[-*•])\s+/, "").trim();
    if (!line) continue;
    let parts: string[];
    let odds: number | null = null;
    const at = line.match(/\s@\s*(\d+(?:\.\d+)?)\s*$/);
    if (/\s[/|]\s/.test(line)) {
      parts = line.split(/\s[/|]\s/).map((s) => s.trim());
      const last = parts[parts.length - 1] ?? "";
      if (/^@?\s*\d+(?:\.\d+)?$/.test(last)) {
        odds = Number(last.replace("@", ""));
        parts = parts.slice(0, -1);
      }
    } else if (at) {
      odds = Number(at[1]);
      parts = line
        .slice(0, at.index)
        .split(/\s[-–—]\s/)
        .map((s) => s.trim());
    } else {
      unparsed.push(rawLine.trim());
      continue;
    }
    const fixIdx = parts.findIndex((p) => FIX_RX.test(p));
    if (odds === null || !(odds > 1) || fixIdx < 0) {
      unparsed.push(rawLine.trim());
      continue;
    }
    const m = (parts[fixIdx] as string).match(FIX_RX);
    const rest = parts.filter((_, i) => i !== fixIdx);
    // Slip layout is selection / fixture / market; inline layout is fixture - market - selection.
    const [selection, market] =
      fixIdx === 0 ? [rest[1] ?? "", rest[0] ?? ""] : [rest[0] ?? "", rest[1] ?? ""];
    picks.push({
      home: (m?.[1] ?? "").trim(),
      away: (m?.[2] ?? "").trim(),
      market,
      selection,
      odds,
    });
  }
  return { picks, unparsed };
}

const norm = (s: string): string =>
  s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();

function sideOf(sel: string, home: string, away: string): "home" | "away" | null {
  const s = norm(sel);
  if (/^home\b/.test(s)) return "home";
  if (/^away\b/.test(s)) return "away";
  const h = norm(home);
  const a = norm(away);
  const hit = (team: string) =>
    !!team && (s.startsWith(team) || team.startsWith(s.split(" ")[0] ?? "~~"));
  if (hit(h) && !hit(a)) return "home";
  if (hit(a) && !hit(h)) return "away";
  return null;
}

const lineStr = (n: number): string => String(Number(n.toFixed(2)));

/** Common market wording -> engine key (SKILL.md Appendix B). null when not in the table. */
export function marketToKey(
  p: Pick<PickInput, "home" | "away" | "market" | "selection">
): string | null {
  const m = norm(p.market);
  const s = norm(p.selection);
  const both = `${m} ${s}`;
  const yes = /^(yes|y)\b/.test(s) || (/\bto win either half\b/.test(m) && !/\bno\b/.test(s));

  if (/win either half/.test(m)) {
    const side = /\bhome\b/.test(m)
      ? "home"
      : /\baway\b/.test(m)
        ? "away"
        : sideOf(p.market, p.home, p.away);
    return yes && side ? `${side === "home" ? 50 : 51}|Yes` : null;
  }
  if (/score in both halves/.test(m)) {
    const side = /\bhome\b/.test(m) ? "home" : /\baway\b/.test(m) ? "away" : null;
    return yes && side ? `${side === "home" ? 56 : 57}|Yes` : null;
  }
  if (/\b(1st|2nd|first|second) half|\bhalf\b|corner|card|booking/.test(both)) return null;

  if (/gg ng|gg|both teams to score|btts/.test(m)) {
    if (/^(yes|gg)\b/.test(s)) return "29|Yes";
    if (/^(no|ng)\b/.test(s)) return "29|No";
    return null;
  }
  if (/double chance/.test(m)) {
    const t = s
      .replace(/\bor\b/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    if (/^(1x|home draw|draw home)$/.test(t)) return "10|1X";
    if (/^(x2|draw away|away draw)$/.test(t)) return "10|X2";
    if (/^(12|home away|away home)$/.test(t)) return "10|12";
    return null;
  }
  if (/draw no bet|\bdnb\b/.test(m)) {
    const side = sideOf(p.selection, p.home, p.away);
    return side ? `11|${side}` : null;
  }
  if (/asian handicap/.test(m)) {
    const mm = p.selection.match(/^(.*?)\s*\(\s*([+-]?\d+(?:\.\d+)?)\s*\)\s*$/);
    if (!mm) return null;
    const side = sideOf(mm[1] ?? "", p.home, p.away);
    return side ? `16|${side}|${lineStr(Number(mm[2]))}` : null;
  }
  // Team totals: "Home Team Over/Under", "Home Goals" ...
  const tt = m.match(/^(home|away)\b.*\b(total|goals|over under|over|under)\b/);
  const ou = p.selection.match(/^\s*(over|under)\s*(\d+(?:\.\d+)?)\s*$/i);
  if (tt && ou) {
    return `${tt[1] === "home" ? 19 : 20}|${ou[1]?.toLowerCase() === "over" ? "O" : "U"}|${lineStr(Number(ou[2]))}`;
  }
  // Total goals: market may be "Over/Under" or the selection alone "Over 2.5".
  const ou2 = ou ?? p.market.match(/^\s*(over|under)\s*(\d+(?:\.\d+)?)\s*$/i);
  if (ou2 && (/over under|total|goals|^$/.test(m) || ou === null)) {
    return `18|${ou2[1]?.toLowerCase() === "over" ? "O" : "U"}|${lineStr(Number(ou2[2]))}`;
  }
  return null;
}

export function buildPickMapPrompt(opts: { pick: PickInput; keysOutput: string }): string {
  return [
    "Map ONE bet to the engine's market key. Choose ONLY a key that appears in the KEYS list below; never invent one.",
    'Return JSON only: {"key":"<exact key from the list>"} or {"key":null} when nothing matches exactly.',
    "",
    `BET: ${opts.pick.home} v ${opts.pick.away} | market: ${opts.pick.market} | selection: ${opts.pick.selection} | odds ${opts.pick.odds}`,
    "",
    "KEYS (one per line, may include a description):",
    opts.keysOutput.slice(0, 12000),
  ].join("\n");
}

export function parsePickMap(raw: string, keysOutput: string): string | null {
  const inner = stripFences(unwrapEnvelope(raw));
  const a = inner.indexOf("{");
  const b = inner.lastIndexOf("}");
  if (a < 0 || b <= a) return null;
  try {
    const key = (JSON.parse(inner.slice(a, b + 1)) as Args).key;
    return typeof key === "string" && key && keysOutput.includes(key) ? key : null;
  } catch {
    return null;
  }
}

// ── Orchestrator ─────────────────────────────────────────────────────────────

export type Executor = (args: Args) => Promise<string>;

export interface AuditEntry {
  ts: string;
  chatId?: string;
  text: string;
  plan: unknown;
  ok: boolean;
  usedFallback: boolean;
  note?: string;
}

export interface ChatDeps {
  exec: Partial<Record<ActionName, Executor>>;
  chatId?: string;
  today?: string;
  snapshotAgeHours?: number | null;
  /** `keys` output for one fixture - lets Sonnet map unusual market wording. */
  keysFor?: (fixture: string) => Promise<string>;
  audit?: (entry: AuditEntry) => void | Promise<void>;
}

export type CallCli = (prompt: string) => Promise<CliResult>;

export interface ResolvedPicks {
  mapped: Array<{ home: string; away: string; key: string; odds: number }>;
  review: string[];
}

/** pick wording -> engine key: table first, then Sonnet (given the fixture's keys), else REVIEW. */
export async function resolvePicks(opts: {
  picks: PickInput[];
  keysFor?: (fixture: string) => Promise<string>;
  callCli?: CallCli;
}): Promise<ResolvedPicks> {
  const mapped: ResolvedPicks["mapped"] = [];
  const review: string[] = [];
  for (const p of opts.picks) {
    let key: string | null = p.key ?? marketToKey(p);
    if (!key && opts.keysFor && opts.callCli) {
      try {
        const keysOutput = await opts.keysFor(`${p.home} v ${p.away}`);
        const r = await opts.callCli(buildPickMapPrompt({ pick: p, keysOutput }));
        if (r.ok) key = parsePickMap(r.text, keysOutput);
      } catch {
        /* falls through to REVIEW */
      }
    }
    if (key) mapped.push({ home: p.home, away: p.away, key, odds: p.odds });
    else
      review.push(
        `REVIEW: ${p.home} v ${p.away}, ${p.market || "?"} ${p.selection} @${p.odds}: could not map this market to a priceable key.`
      );
  }
  return { mapped, review };
}

const ANSWERED_BY_SONNET = new Set<ActionName>(["candidates", "acca", "adjudicate"]);

export async function runSfptChat(opts: {
  text: string;
  isAdmin: boolean;
  deps: ChatDeps;
  callCli: CallCli;
}): Promise<{ replies: string[]; plan: Plan | null; usedFallback: boolean }> {
  const { text, isAdmin, deps, callCli } = opts;
  const today = deps.today ?? new Date().toISOString().slice(0, 10);
  const notes: string[] = [];
  let plan: Plan | null = null;
  let usedFallback = false;

  const cli = await callCli(
    buildPlanPrompt({ text, isAdmin, today, snapshotAgeHours: deps.snapshotAgeHours })
  );
  if (cli.ok) {
    plan = parsePlan(cli.text, { isAdmin });
    if (!plan.ok) {
      notes.push(`Sonnet's plan was unusable (${plan.error}); used keyword matching.`);
      plan = null;
    }
  } else {
    notes.push(`Sonnet unavailable (${cli.error ?? "unknown"}); used keyword matching.`);
  }
  if (!plan) {
    usedFallback = true;
    plan = keywordFallback(text, isAdmin, today);
  }

  const audit = async (ok: boolean, note?: string) => {
    try {
      await deps.audit?.({
        ts: new Date().toISOString(),
        ...(deps.chatId ? { chatId: deps.chatId } : {}),
        text,
        plan,
        ok,
        usedFallback,
        ...(note ? { note } : {}),
      });
    } catch {
      /* audit is best-effort */
    }
  };

  const head = [...notes];
  if (!plan) {
    head.push(
      'I could not tell what you want. Try: "best picks", "acca of 10", "check my picks" (paste them), or /help.'
    );
    await audit(false, "no plan");
    return { replies: formatChunks(head.join("\n")), plan, usedFallback };
  }
  head.push(...plan.refusals);
  if (!plan.actions.length) {
    if (plan.clarify) head.push(plan.clarify);
    else if (!plan.refusals.length)
      head.push("I could not map that to anything I can do. Try /help.");
    await audit(plan.refusals.length === 0 && !!plan.clarify, "no actions");
    return { replies: formatChunks(head.join("\n")), plan, usedFallback };
  }

  const todo = plan.actions.slice(0, MAX_ACTIONS);
  if (plan.actions.length > MAX_ACTIONS) {
    head.push(
      `I ran the first ${MAX_ACTIONS} of ${plan.actions.length} requested actions. Ask again for the rest.`
    );
  }

  const results: ActionOutput[] = [];
  const reviewLines: string[] = [];
  for (const a of todo) {
    const exec = deps.exec[a.name];
    if (!exec) {
      results.push({ name: a.name, ok: false, text: `"${a.name}" is not available right now.` });
      continue;
    }
    try {
      let args = a.args;
      let extra = "";
      if (a.name === "adjudicate") {
        const r = await resolvePicks({
          picks: a.args.picks as PickInput[],
          keysFor: deps.keysFor,
          callCli: cli.ok ? callCli : undefined,
        });
        extra = r.review.join("\n");
        reviewLines.push(...r.review);
        if (!r.mapped.length) {
          results.push({ name: a.name, ok: false, text: extra });
          continue;
        }
        args = { picks: r.mapped };
      }
      const out = await exec(args);
      results.push({ name: a.name, ok: true, text: extra ? `${out}\n${extra}` : out });
    } catch (e) {
      results.push({
        name: a.name,
        ok: false,
        text: `${a.name} failed: ${e instanceof Error ? e.message : String(e)}`,
      });
    }
  }

  const raw = results
    .map((r) => r.text)
    .filter((t) => t.trim())
    .join("\n\n");
  let body = raw;
  if (cli.ok && results.some((r) => r.ok && ANSWERED_BY_SONNET.has(r.name as ActionName))) {
    const ans = await callCli(buildAnswerPrompt({ userText: text, results }));
    if (ans.ok && ans.text.trim() && numbersGrounded(ans.text, raw)) body = ans.text.trim();
    else
      notes.push(
        ans.ok
          ? "(Sonnet's wording had numbers not in the data, so this is the standard layout.)"
          : "(Sent in the standard layout.)"
      );
  }
  // A REVIEW line is a pick we could not price: never let Sonnet's wording swallow it.
  const missing = reviewLines.filter((l) => !body.includes(l));
  if (missing.length) body = `${body}\n${missing.join("\n")}`;
  await audit(results.every((r) => r.ok));
  const tail = notes.filter((n) => n.startsWith("("));
  const lead = head.filter((n) => !n.startsWith("("));
  // Handlers that send their own Telegram messages return "": nothing left to say.
  const finalText = [...lead, body, ...tail].filter(Boolean).join("\n\n");
  return { replies: finalText.trim() ? formatChunks(finalText) : [], plan, usedFallback };
}

// ── Deterministic fallback ───────────────────────────────────────────────────

function extractN(text: string): number | undefined {
  const rx = [
    /\btop\s+(\d{1,3})\b/i,
    /\bbest\s+(\d{1,3})\b/i,
    /\b(\d{1,3})\s*(?:legs?|picks?|selections?|candidates?|games?|matches|bets?)\b/i,
    /\b(?:acca|accumulator|slip|multiple)\s+(?:of\s+)?(\d{1,3})\b/i,
    /\bof\s+(\d{1,3})\b/i,
  ];
  for (const r of rx) {
    const m = text.match(r);
    if (m) return Number(m[1]);
  }
  return undefined;
}

function extractOdds(text: string): Args {
  const out: Args = {};
  const between = text.match(/\bbetween\s+(\d+(?:\.\d+)?)\s+(?:and|to|-)\s+(\d+(?:\.\d+)?)/i);
  if (between) {
    out.minOdds = Number(between[1]);
    out.maxOdds = Number(between[2]);
  }
  const lo = text.match(/\bmin(?:imum)?\s+odds?\s+(?:of\s+)?(\d+(?:\.\d+)?)/i);
  const hi = text.match(/\bmax(?:imum)?\s+odds?\s+(?:of\s+)?(\d+(?:\.\d+)?)/i);
  if (lo) out.minOdds = Number(lo[1]);
  if (hi) out.maxOdds = Number(hi[1]);
  return out;
}

const mk = (name: ActionName, args: Args = {}): PlanAction => ({
  name,
  args: ACTIONS[name].validate(args) ?? {},
});

/** Deterministic classifier used when Sonnet is unavailable. null when nothing matches. */
export function keywordFallback(text: string, isAdmin: boolean, today?: string): Plan | null {
  const t = text.trim();
  if (!t) return null;
  const low = t.toLowerCase();
  const plan = (actions: PlanAction[], extra: Partial<Plan> = {}): Plan => ({
    ok: true,
    actions,
    refusals: [],
    dropped: [],
    ...extra,
  });
  const adminOnly = (name: ActionName): Plan =>
    isAdmin
      ? plan([mk(name)])
      : plan([], { refusals: [`"${name}" is admin-only, so I did not run it.`] });

  // 1. adjudicate: pasted/listed picks
  if (
    /\badjudicat\w*|\b(?:keep|modify|remove)\b[^\n]*\b(?:keep|modify|remove)\b|\b(?:check|verify|review|audit)\s+(?:my|these|the|our)\s+(?:picks?|selections?|bets?|legs?|slip)/i.test(
      t
    )
  ) {
    const parsed = parsePastedPicks(t);
    if (parsed.picks.length) return plan([mk("adjudicate", { picks: parsed.picks })]);
    return plan([], {
      clarify:
        "Paste your picks one per line, like: Man City v Brighton - Home Team to Win Either Half - Yes @1.38",
    });
  }
  // 2. punt a booking code
  const code = t
    .split(/\s+/)
    .find((w) => /\d/.test(w) && /[A-Za-z]/.test(w) && isBareBookingCode(w));
  if (code && /\b(punt|booking code|counter|analy[sz]e (?:this )?code|code)\b/i.test(t)) {
    return plan([mk("punt", { code })]);
  }
  // 3. keys for a fixture
  const keysM = t.match(/\bkeys?\b(?:\s+(?:for|of))?\s+(.+?\s+(?:v|vs\.?)\s+.+)$/i);
  if (keysM) return plan([mk("keys", { fixture: (keysM[1] ?? "").trim() })]);
  // 4. acca
  if (
    /\b(acca|accas|accumulators?|slips?|multiples?|multi-?bets?|parlay)\b|\btop\s+\d+\s+legs?\b|\b\d+\s+legs?\b/i.test(
      t
    )
  ) {
    const n = extractN(t);
    return plan([
      mk("acca", {
        ...(n ? { n } : {}),
        book: /\b(book(?:ed|ing)?|load|sportybet code|booking code)\b/i.test(t),
      }),
    ]);
  }
  // 5. candidates
  if (
    /\b(bet candidates?|candidates?|best (?:\d+\s+)?(?:picks?|bets?|selections?)|top \d+ (?:picks?|selections?|bets?)|selections?|signals?|value(?: bets?| picks?)?|bankers?)\b/i.test(
      t
    )
  ) {
    const n = extractN(t);
    return plan([mk("candidates", { ...(n ? { n } : {}), ...extractOdds(t) })]);
  }
  // 6. analyse one fixture
  const an = t.match(
    /\b(?:analy[sz]e|analysis(?: of)?|preview)\s+(.+?)\s+(?:v|vs\.?)\s+(.+?)(?:\s*,\s*(.+))?$/i
  );
  if (an)
    return plan([mk("analyse", { home: an[1], away: an[2], ...(an[3] ? { league: an[3] } : {}) })]);
  // 7. reports
  const day = (offset: number): string => {
    const d = new Date(`${today ?? new Date().toISOString().slice(0, 10)}T00:00:00Z`);
    d.setUTCDate(d.getUTCDate() + offset);
    return d.toISOString().slice(0, 10);
  };
  const iso = t.match(/\b(\d{4}-\d{2}-\d{2})\b/)?.[1];
  const when = iso ?? (/\byesterday/i.test(t) ? day(-1) : undefined);
  if (/\breport\b/i.test(t)) return plan([mk("report", when ? { date: when } : {})]);
  if (/\bfixtures?\b/i.test(t) && !/\bwhy\b/i.test(t))
    return plan([mk("fixtures", when ? { date: when } : {})]);
  // 8. admin actions
  if (/\bgoals[ _-]?run\b|\brun (?:the )?goals\b/.test(low)) return adminOnly("goals_run");
  if (/\b(?:run|trigger|start)\s+(?:the\s+)?(?:daily\s+)?(?:batch|analysis|pipeline)\b/.test(low))
    return adminOnly("run");
  if (/\bscrape\b/.test(low)) return adminOnly("scrape");
  if (/\bresolve\b/.test(low)) return adminOnly("resolve");
  if (/\bvalidate\b|\bmissing (?:api )?keys\b/.test(low)) return adminOnly("validate");
  if (/\bcoverage\b/.test(low)) return adminOnly("coverage");
  const cfg = t.match(/\bset\s+([A-Z][A-Z0-9_]{2,63})\s+(?:to\s+)?([\w.+-]{1,256})\s*$/);
  if (cfg) return isAdmin ? plan([mk("config", { k: cfg[1], v: cfg[2] })]) : adminOnly("config");
  // 9. status-type
  if (/\byesterday\b|\bresults?\b/.test(low)) return plan([mk("yesterday")]);
  if (/\bstatus\b|\bheartbeat\b|\b(?:bot|worker)\b.*\b(?:up|running|alive)\b/.test(low))
    return plan([mk("status")]);
  if (/\bpicks?\b|\bboard\b/.test(low)) return plan([mk("picks")]);
  if (/\btoday\b/.test(low)) return plan([mk("today")]);
  return null;
}
