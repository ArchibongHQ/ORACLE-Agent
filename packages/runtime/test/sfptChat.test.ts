/** sfptChat: plan parsing, admin gating, keyword fallback, pasted picks, grounding, chunking,
 *  bare-code rule and the orchestrator. No network: the CLI is a fake. */
import { describe, expect, it } from "vitest";
import {
  ACTIONS,
  buildAnswerPrompt,
  buildPlanPrompt,
  type CliResult,
  callClaudeCli,
  formatChunks,
  isBareBookingCode,
  keywordFallback,
  marketToKey,
  numbersGrounded,
  parsePastedPicks,
  parsePlan,
  resolvePicks,
  runSfptChat,
} from "../src/sfptChat.js";

const plan = (actions: unknown[], extra: Record<string, unknown> = {}) =>
  JSON.stringify({ actions, ...extra });

describe("parsePlan", () => {
  it("parses plain JSON and applies defaults", () => {
    const p = parsePlan(plan([{ name: "candidates", args: {} }]), { isAdmin: false });
    expect(p.ok).toBe(true);
    expect(p.actions).toEqual([{ name: "candidates", args: { n: 40 } }]);
  });

  it("unwraps the CLI envelope and ```json fences", () => {
    const inner = `\`\`\`json\n${plan([{ name: "acca", args: { n: 12, book: true } }])}\n\`\`\``;
    const env = JSON.stringify({ type: "result", result: inner });
    const p = parsePlan(env, { isAdmin: false });
    expect(p.actions).toEqual([{ name: "acca", args: { n: 12, book: true } }]);
  });

  it("rejects bad JSON and empty output", () => {
    expect(parsePlan("sure, here you go", { isAdmin: true }).ok).toBe(false);
    expect(parsePlan("", { isAdmin: true }).ok).toBe(false);
    expect(parsePlan('{"actions": [', { isAdmin: true }).ok).toBe(false);
  });

  it("clamps n and drops invalid optional args", () => {
    const p = parsePlan(
      plan([{ name: "candidates", args: { n: 500, minOdds: "abc", maxOdds: 2.5 } }]),
      { isAdmin: false }
    );
    expect(p.actions[0]?.args).toEqual({ n: 60, maxOdds: 2.5 });
    const a = parsePlan(plan([{ name: "acca", args: { n: 99 } }]), { isAdmin: false });
    expect(a.actions[0]?.args).toEqual({ n: 40, book: false });
  });

  it("drops unknown actions and invalid required args", () => {
    const p = parsePlan(
      plan([
        { name: "rm_rf", args: {} },
        { name: "punt", args: { code: "bad code!" } },
        { name: "keys", args: {} },
        { name: "keys", args: { fixture: "Man City v Brighton" } },
      ]),
      { isAdmin: true }
    );
    expect(p.actions.map((a) => a.name)).toEqual(["keys"]);
    expect(p.dropped.length).toBe(3);
  });

  it("refuses admin-only actions for non-admins and records a note", () => {
    const raw = plan([
      { name: "run", args: {} },
      { name: "config", args: { k: "BANKROLL", v: "2000" } },
      { name: "status", args: {} },
    ]);
    const user = parsePlan(raw, { isAdmin: false });
    expect(user.actions.map((a) => a.name)).toEqual(["status"]);
    expect(user.refusals).toHaveLength(2);
    const admin = parsePlan(raw, { isAdmin: true });
    expect(admin.actions.map((a) => a.name)).toEqual(["run", "config", "status"]);
    expect(admin.refusals).toHaveLength(0);
  });

  it("keeps clarify and validates config values", () => {
    const p = parsePlan(
      plan([{ name: "config", args: { k: "A B", v: "1" } }], { clarify: "Which day?" }),
      {
        isAdmin: true,
      }
    );
    expect(p.actions).toHaveLength(0);
    expect(p.clarify).toBe("Which day?");
  });

  it("requires picks for adjudicate", () => {
    const bad = parsePlan(plan([{ name: "adjudicate", args: { picks: [] } }]), { isAdmin: false });
    expect(bad.actions).toHaveLength(0);
    const ok = parsePlan(
      plan([
        {
          name: "adjudicate",
          args: {
            picks: [
              { home: "A", away: "B", market: "Over/Under", selection: "Over 2.5", odds: 1.5 },
            ],
          },
        },
      ]),
      { isAdmin: false }
    );
    expect(ok.actions).toHaveLength(1);
  });
});

describe("buildPlanPrompt", () => {
  it("lists the registry, the contract and hides admin actions from users", () => {
    const user = buildPlanPrompt({
      text: "hi",
      isAdmin: false,
      today: "2026-10-28",
      snapshotAgeHours: 2,
    });
    expect(user).toContain("candidates{");
    expect(user).toContain("bet candidates / best picks");
    expect(user).toContain(
      '{"actions":[{"name":"...","args":{...}}],"clarify":"optional question"}'
    );
    expect(user).toContain("never include shell commands");
    expect(user).not.toContain("goals_run");
    const admin = buildPlanPrompt({ text: "hi", isAdmin: true, today: "2026-10-28" });
    expect(admin).toContain("goals_run");
  });
});

describe("keywordFallback", () => {
  const names = (t: string, admin = false) => keywordFallback(t, admin)?.actions.map((a) => a.name);
  const first = (t: string, admin = false) => keywordFallback(t, admin)?.actions[0];

  it.each([
    ["give me the bet candidates", "candidates"],
    ["best picks please", "candidates"],
    ["any banker for tonight?", "candidates"],
    ["show me value from the fixtures file", "candidates"],
    ["top signals", "candidates"],
    ["selections from the snapshot folder", "candidates"],
    ["an acca of 12", "acca"],
    ["build me an accumulator", "acca"],
    ["top 15 legs", "acca"],
    ["a slip for tonight", "acca"],
    ["give me a multiple", "acca"],
    ["picks", "picks"],
    ["what's the status", "status"],
    ["how did yesterday go", "yesterday"],
    ["send me the report", "report"],
  ])("%s -> %s", (text, name) => {
    expect(names(text)?.[0]).toBe(name);
  });

  it("extracts N", () => {
    expect(first("top 15 legs")?.args.n).toBe(15);
    expect(first("acca of 12")?.args.n).toBe(12);
    expect(first("give me the best 25 picks")?.args.n).toBe(25);
    expect(first("an acca")?.args.n).toBe(10);
    expect(first("best picks")?.args.n).toBe(40);
    expect(first("acca of 400")?.args.n).toBe(40);
  });

  it("extracts odds bounds and the book flag", () => {
    expect(first("best picks between 1.3 and 2.0")?.args).toMatchObject({
      minOdds: 1.3,
      maxOdds: 2,
    });
    expect(first("acca of 8 and book it")?.args.book).toBe(true);
    expect(first("acca of 8")?.args.book).toBe(false);
  });

  it("parses pasted picks for adjudication", () => {
    const text = [
      "check my picks",
      "Yes / Man City v Brighton / Home Team to Win Either Half / 1.38",
      "Away (-1.0) / Venezia v Inter / Asian Handicap / 1.56",
    ].join("\n");
    const a = first(text);
    expect(a?.name).toBe("adjudicate");
    expect((a?.args.picks as unknown[]).length).toBe(2);
  });

  it("asks for the picks when none are pasted", () => {
    const r = keywordFallback("keep modify remove?", false);
    expect(r?.actions).toHaveLength(0);
    expect(r?.clarify).toContain("Paste your picks");
  });

  it("handles keys, punt, analyse, dated report", () => {
    expect(first("keys for Man City v Brighton")).toEqual({
      name: "keys",
      args: { fixture: "Man City v Brighton" },
    });
    expect(first("punt A1B2C3D4")).toEqual({ name: "punt", args: { code: "A1B2C3D4" } });
    expect(first("analyse Chelsea vs Arsenal")?.args).toMatchObject({
      home: "Chelsea",
      away: "Arsenal",
    });
    expect(first("report for 2026-10-20")?.args).toEqual({ date: "2026-10-20" });
  });

  it("gates admin phrases and returns null on nonsense", () => {
    expect(keywordFallback("please scrape now", false)?.refusals).toHaveLength(1);
    expect(keywordFallback("please scrape now", false)?.actions).toHaveLength(0);
    expect(first("please scrape now", true)?.name).toBe("scrape");
    expect(first("set BANKROLL to 2000", true)).toEqual({
      name: "config",
      args: { k: "BANKROLL", v: "2000" },
    });
    expect(keywordFallback("lorem ipsum", true)).toBeNull();
    expect(keywordFallback("   ", true)).toBeNull();
  });
});

describe("parsePastedPicks", () => {
  it("parses the slash layout (selection / fixture / market / odds)", () => {
    const r = parsePastedPicks(
      "Yes / Man City v Brighton / Home Team to Win Either Half / 1.38\nAway (-1.0) / Venezia v Inter / Asian Handicap / 1.56"
    );
    expect(r.unparsed).toEqual([]);
    expect(r.picks[0]).toEqual({
      home: "Man City",
      away: "Brighton",
      market: "Home Team to Win Either Half",
      selection: "Yes",
      odds: 1.38,
    });
    expect(r.picks[1]).toMatchObject({
      home: "Venezia",
      away: "Inter",
      selection: "Away (-1.0)",
      odds: 1.56,
    });
  });

  it("parses the inline layout and reports unparsed lines", () => {
    const r = parsePastedPicks(
      "1. Liverpool v Chelsea - Over/Under - Over 3 @1.75\nsome chatter\n\n"
    );
    expect(r.picks).toEqual([
      { home: "Liverpool", away: "Chelsea", market: "Over/Under", selection: "Over 3", odds: 1.75 },
    ]);
    expect(r.unparsed).toEqual(["some chatter"]);
  });
});

describe("marketToKey", () => {
  const p = (market: string, selection: string, home = "Venezia", away = "Inter") => ({
    home,
    away,
    market,
    selection,
  });
  it.each([
    [p("Home Team to Win Either Half", "Yes"), "50|Yes"],
    [p("Away Team to Win Either Half", "Yes"), "51|Yes"],
    [p("Asian Handicap", "Away (-1.0)"), "16|away|-1"],
    [p("Asian Handicap", "Venezia (+1.5)"), "16|home|1.5"],
    [p("Over/Under", "Over 2.5"), "18|O|2.5"],
    [p("Over/Under", "Under 3.5"), "18|U|3.5"],
    [p("GG/NG", "Yes"), "29|Yes"],
    [p("GG/NG", "No"), "29|No"],
    [p("Double Chance", "Home or Away"), "10|12"],
    [p("Double Chance", "Draw or Away"), "10|X2"],
    [p("Draw No Bet", "Inter"), "11|away"],
    [p("Home Team Over/Under", "Over 1.5"), "19|O|1.5"],
    [p("Away Team Over/Under", "Under 0.5"), "20|U|0.5"],
    [p("Corners Over/Under", "Over 8.5"), null],
  ])("%j -> %s", (pick, key) => {
    expect(marketToKey(pick)).toBe(key);
  });
});

describe("resolvePicks", () => {
  it("uses the table, then Sonnet over the keys list, else REVIEW", async () => {
    const picks = [
      { home: "A", away: "B", market: "GG/NG", selection: "Yes", odds: 1.8 },
      { home: "C", away: "D", market: "Weird Market", selection: "X", odds: 2 },
      { home: "E", away: "F", market: "Other Weird", selection: "Y", odds: 2 },
    ];
    let calls = 0;
    const r = await resolvePicks({
      picks,
      keysFor: async (f) => (f.startsWith("C") ? "999|X  weird market" : "no keys here"),
      callCli: async () => {
        calls++;
        return { ok: true, text: JSON.stringify({ result: '{"key":"999|X"}' }) };
      },
    });
    expect(calls).toBe(2);
    expect(r.mapped.map((m) => m.key)).toEqual(["29|Yes", "999|X"]);
    expect(r.review).toHaveLength(1);
    expect(r.review[0]).toContain("E v F");
  });
});

describe("numbersGrounded", () => {
  const out =
    "7. 20:45 | Celtic v Dundee | Celtic Corners Under 10.5 @1.28 | stats 90% vs odds 73% | 11 of 14\nfirst 10 legs: P(all win) 10.58% | combined odds 9.8";
  it("accepts numbers present in the outputs, with rounding and percent forms", () => {
    expect(numbersGrounded("Celtic corners Under 10.5 @1.28, 90% vs 73%, 11 of 14.", out)).toBe(
      true
    );
    expect(numbersGrounded("Top 10 lands about 10.6% at ~10x", out)).toBe(true);
    expect(numbersGrounded("The hit rate is 0.9", out)).toBe(true);
    expect(numbersGrounded("1. Celtic Under 10.5\n2. nothing", out)).toBe(true);
  });
  it("rejects invented numbers", () => {
    expect(numbersGrounded("Celtic won 13 of 14", out)).toBe(false);
    expect(numbersGrounded("odds 1.55", out)).toBe(false);
    expect(numbersGrounded("a 66% chance", out)).toBe(false);
  });
  it("accepts a reply with no numbers", () => {
    expect(numbersGrounded("No picks today.", out)).toBe(true);
  });
});

describe("isBareBookingCode", () => {
  it.each(["A1B2C3D4", "ABCDEFGH", "a1b2c3d4", "12345678"])("%s is a code", (t) => {
    expect(isBareBookingCode(t)).toBe(true);
  });
  it.each([
    "picks",
    "acca",
    "value",
    "Picks",
    "hello",
    "abc",
    "toolongtoolongtoolong1",
    "A1 B2",
    "PICKS",
  ])("%s is not a code", (t) => {
    expect(isBareBookingCode(t)).toBe(false);
  });
});

describe("formatChunks", () => {
  it("splits on line boundaries within the limit", () => {
    const lines = Array.from({ length: 50 }, (_, i) => `line ${i} ${"x".repeat(80)}`);
    const chunks = formatChunks(lines.join("\n"), 1000);
    expect(chunks.length).toBeGreaterThan(1);
    for (const c of chunks) expect(c.length).toBeLessThanOrEqual(1000);
    expect(chunks.join("\n")).toBe(lines.join("\n"));
  });
  it("hard-splits a single oversized line and handles short text", () => {
    expect(formatChunks("a".repeat(2500), 1000).map((c) => c.length)).toEqual([1000, 1000, 500]);
    expect(formatChunks("hello")).toEqual(["hello"]);
  });
});

describe("callClaudeCli", () => {
  it("reports not-installed without throwing", async () => {
    const prev = process.env.CLAUDE_BIN;
    process.env.CLAUDE_BIN = "definitely-not-a-real-binary-xyz";
    try {
      const r = await callClaudeCli("hi", { timeoutMs: 5000 });
      expect(r.ok).toBe(false);
      expect(r.error).toContain("not installed");
    } finally {
      if (prev === undefined) delete process.env.CLAUDE_BIN;
      else process.env.CLAUDE_BIN = prev;
    }
  });
});

describe("runSfptChat", () => {
  const okCli = (responses: string[]) => {
    const seen: string[] = [];
    let i = 0;
    const fn = async (prompt: string): Promise<CliResult> => {
      seen.push(prompt);
      return { ok: true, text: responses[Math.min(i++, responses.length - 1)] as string };
    };
    return { fn, seen };
  };

  it("happy path: plan -> execute -> grounded answer", async () => {
    const execOut = "1. 20:45 | Celtic v Dundee | Under 10.5 @1.28 | stats 90% vs odds 73%";
    const cli = okCli([
      plan([{ name: "candidates", args: { n: 5 } }]),
      "Celtic Under 10.5 @1.28 looks good: 90% vs 73%.",
    ]);
    const audit: unknown[] = [];
    const calls: unknown[] = [];
    const r = await runSfptChat({
      text: "best picks",
      isAdmin: false,
      callCli: cli.fn,
      deps: {
        chatId: "42",
        exec: {
          candidates: async (a) => {
            calls.push(a);
            return execOut;
          },
        },
        audit: (e) => {
          audit.push(e);
        },
      },
    });
    expect(calls).toEqual([{ n: 5 }]);
    expect(r.replies.join("\n")).toContain("looks good");
    expect(cli.seen[1]).toContain("EXECUTOR OUTPUTS");
    expect(audit).toHaveLength(1);
    expect(audit[0]).toMatchObject({
      chatId: "42",
      text: "best picks",
      ok: true,
      usedFallback: false,
    });
  });

  it("falls back to the raw template when Sonnet invents a number", async () => {
    const execOut = "1. Celtic Under 10.5 @1.28";
    const cli = okCli([plan([{ name: "acca", args: {} }]), "Celtic Under 10.5 @1.99 is a lock."]);
    const r = await runSfptChat({
      text: "acca",
      isAdmin: false,
      callCli: cli.fn,
      deps: { exec: { acca: async () => execOut } },
    });
    const text = r.replies.join("\n");
    expect(text).toContain(execOut);
    expect(text).not.toContain("1.99");
  });

  it("CLI-down path uses keywordFallback and says so", async () => {
    const r = await runSfptChat({
      text: "top 15 legs",
      isAdmin: false,
      callCli: async () => ({ ok: false, text: "", error: "timeout after 60s" }),
      deps: { exec: { acca: async (a) => `acca n=${String(a.n)}` } },
    });
    expect(r.usedFallback).toBe(true);
    const text = r.replies.join("\n");
    expect(text).toContain("Sonnet unavailable");
    expect(text).toContain("acca n=15");
  });

  it("CLI-down and nothing matches -> guidance, no crash", async () => {
    const r = await runSfptChat({
      text: "lorem ipsum",
      isAdmin: false,
      callCli: async () => ({ ok: false, text: "", error: "usage limit" }),
      deps: { exec: {} },
    });
    expect(r.replies.join("\n")).toContain("could not tell");
  });

  it("truncates to 3 actions", async () => {
    const ran: string[] = [];
    const mkExec = (n: string) => async () => {
      ran.push(n);
      return `${n} done`;
    };
    const cli = okCli([
      plan([
        { name: "status", args: {} },
        { name: "today", args: {} },
        { name: "picks", args: {} },
        { name: "yesterday", args: {} },
      ]),
    ]);
    const r = await runSfptChat({
      text: "everything",
      isAdmin: false,
      callCli: cli.fn,
      deps: {
        exec: {
          status: mkExec("status"),
          today: mkExec("today"),
          picks: mkExec("picks"),
          yesterday: mkExec("yesterday"),
        },
      },
    });
    expect(ran).toEqual(["status", "today", "picks"]);
    expect(r.replies.join("\n")).toContain("first 3 of 4");
  });

  it("refuses admin actions for users and reports executor failures", async () => {
    const cli = okCli([
      plan([
        { name: "run", args: {} },
        { name: "status", args: {} },
      ]),
    ]);
    const r = await runSfptChat({
      text: "run it and status",
      isAdmin: false,
      callCli: cli.fn,
      deps: {
        exec: {
          run: async () => "SHOULD NOT RUN",
          status: async () => {
            throw new Error("boom");
          },
        },
      },
    });
    const text = r.replies.join("\n");
    expect(text).toContain("admin-only");
    expect(text).not.toContain("SHOULD NOT RUN");
    expect(text).toContain("status failed: boom");
  });

  it("maps pasted picks to keys before calling the adjudicate executor", async () => {
    const cli = okCli([
      plan([
        {
          name: "adjudicate",
          args: {
            picks: [
              {
                home: "Man City",
                away: "Brighton",
                market: "Home Team to Win Either Half",
                selection: "Yes",
                odds: 1.38,
              },
              { home: "X", away: "Y", market: "Mystery", selection: "Z", odds: 2 },
            ],
          },
        },
      ]),
      "Man City v Brighton @1.38 KEEP.",
    ]);
    let got: unknown;
    const r = await runSfptChat({
      text: "check my picks",
      isAdmin: false,
      callCli: cli.fn,
      deps: {
        exec: {
          adjudicate: async (a) => {
            got = a;
            return "KEEP (1)\n- Man City v Brighton @1.38 KEEP";
          },
        },
      },
    });
    expect(got).toEqual({
      picks: [{ home: "Man City", away: "Brighton", key: "50|Yes", odds: 1.38 }],
    });
    expect(r.replies.join("\n")).toContain("REVIEW: X v Y");
  });

  it("returns the clarify question when no actions are planned", async () => {
    const cli = okCli([plan([], { clarify: "Which league?" })]);
    const r = await runSfptChat({
      text: "picks?",
      isAdmin: false,
      callCli: cli.fn,
      deps: { exec: {} },
    });
    expect(r.replies.join("\n")).toContain("Which league?");
  });
});

describe("buildAnswerPrompt", () => {
  it("carries the grounding rules and the outputs", () => {
    const p = buildAnswerPrompt({
      userText: "best picks",
      results: [{ name: "candidates", ok: true, text: "LINE ONE" }],
    });
    expect(p).toContain("ONLY from the executor outputs");
    expect(p).toContain("LINE ONE");
    expect(ACTIONS.candidates.adminOnly).toBe(false);
  });
});

describe("runSfptChat: self-sending handlers", () => {
  it("returns no replies when every executor already messaged the user", async () => {
    const r = await runSfptChat({
      text: "status",
      isAdmin: false,
      callCli: async () => ({ ok: true, text: plan([{ name: "status", args: {} }]) }),
      deps: { exec: { status: async () => "" } },
    });
    expect(r.replies).toEqual([]);
  });
});
