/** [2026-11-23 Issue 4] Input-health preflight: checklist states, rebuild-once, the one Telegram
 *  line and the record. Fake file system + recording Python runner; nothing real is run. */
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  checkInputs,
  formatInputHealthLine,
  type InputHealthDeps,
  runInputPreflight,
  sidecarCoverage,
} from "../src/inputHealth.js";
import type { PythonResult } from "../src/learningLoop.js";

const ROOT = "/repo";
const DATE = "2026-11-23";
const NOW = new Date("2026-11-23T05:30:00.000Z");
const DAY = 86_400_000;
const tmp = (...p: string[]) => join(ROOT, ".tmp", ...p);
const P = {
  features: tmp("football_data_uk", `features_${DATE}.json`),
  cs: tmp("cs_model.json"),
  preds: tmp("platform_preds", `${DATE}.json`),
  gapfill: tmp("stats", `${DATE}_gapfill_summary.json`),
  cal: tmp("stats_calibration.json"),
  sidecar: tmp("fixtures", "sportybet_today.json"),
  record: tmp("input_health", `${DATE}.json`),
  referee: tmp("oracle-store", "referee_cards.json"),
};

interface FakeFile {
  size: number;
  ageDays: number;
  json?: unknown;
}

function fakes(
  files: Record<string, FakeFile>,
  opts: { creates?: Record<string, string>; failing?: string[]; env?: Record<string, string> } = {}
) {
  const fs = new Map(Object.entries(files));
  const calls: string[][] = [];
  const sent: string[] = [];
  const written = new Map<string, unknown>();
  const deps: InputHealthDeps = {
    root: ROOT,
    python: "python",
    env: opts.env ?? {},
    now: () => NOW,
    log: () => undefined,
    stat: (p) => {
      const f = fs.get(p);
      return f ? { size: f.size, mtimeMs: NOW.getTime() - f.ageDays * DAY } : null;
    },
    readJson: (p) => fs.get(p)?.json ?? null,
    writeJson: (p, v) => {
      written.set(p, v);
    },
    runPython: async (_py, script, args): Promise<PythonResult> => {
      calls.push([script, ...args]);
      const key = Object.keys(opts.creates ?? {}).find((k) => [script, ...args].includes(k));
      if (opts.failing?.some((f) => [script, ...args].includes(f)))
        return { err: new Error("boom"), stdout: "", stderr: "" };
      if (key) fs.set(opts.creates?.[key] as string, { size: 100, ageDays: 0, json: { a: 1 } });
      return { err: null, stdout: "done\n", stderr: "" };
    },
    send: async (t) => {
      sent.push(t);
    },
  };
  return { deps, calls, sent, written };
}

const ALL_OK: Record<string, FakeFile> = {
  [P.features]: { size: 500, ageDays: 0 },
  [P.cs]: { size: 500, ageDays: 2 },
  [P.preds]: { size: 500, ageDays: 0, json: { "a|b": [] } },
  [P.gapfill]: { size: 500, ageDays: 0 },
  [P.cal]: { size: 500, ageDays: 1 },
  [P.referee]: { size: 500, ageDays: 3 },
  [P.sidecar]: {
    size: 9,
    ageDays: 0,
    json: { date: DATE, coverage: { apiTotalNum: 115, eventsForDate: 111 } },
  },
};

describe("checkInputs", () => {
  it("reports ok, missing, stale and empty from the fake file system", () => {
    const files = {
      ...ALL_OK,
      [P.cs]: { size: 500, ageDays: 9 }, // older than the default 7-day refit age
      [P.preds]: { size: 50, ageDays: 0, json: {} }, // valid JSON, no fixtures
      [P.cal]: { size: 500, ageDays: 5 },
    };
    delete files[P.gapfill];
    const { deps } = fakes(files);
    const byName = Object.fromEntries(checkInputs(DATE, deps).map((c) => [c.name, c.status]));
    expect(byName).toEqual({
      referee_cards: "ok",
      fd_features: "ok",
      cs_model: "stale",
      platform_preds: "empty",
      stats_gapfill: "missing",
      calibration_maps: "stale",
    });
  });

  it("the platform fallback is the Google AI Mode tier, one 120 s budget", () => {
    const { deps } = fakes({});
    const preds = checkInputs(DATE, deps).find((c) => c.name === "platform_preds");
    expect(preds?.rebuildable).toBe(true);
    expect(preds?.rebuildCmd?.slice(-4)).toEqual(["--via", "google-ai-mode", "--budget-s", "120"]);
  });
});

describe("runInputPreflight", () => {
  it("rebuilds a deleted cs_model once and the line lists only what is still missing", async () => {
    const files = { ...ALL_OK };
    delete files[P.cs];
    delete files[P.preds];
    const { deps, calls, sent, written } = fakes(files, {
      creates: { "tools.hfpts_cs_model": P.cs },
    });
    const r = await runInputPreflight(DATE, deps);
    expect(calls.map((c) => (c[0] === "-m" ? c[1] : c[0]))).toEqual([
      "tools.hfpts_cs_model",
      join(ROOT, "tools", "scrape_platform_predictions.py"),
    ]);
    expect(r?.rebuilt).toEqual(["cs_model"]);
    expect(r?.degraded).toEqual(["platform_preds"]);
    expect(sent).toEqual([
      "INPUT HEALTH 2026-11-23: rebuilt: cs_model; missing after rebuild: platform_preds (missing, done); SportyBet listed 115, captured 111",
    ]);
    expect((written.get(P.record) as { degraded: string[] }).degraded).toEqual(["platform_preds"]);
  });

  it("sends nothing when every input is ok", async () => {
    const { deps, calls, sent, written } = fakes(ALL_OK);
    const r = await runInputPreflight(DATE, deps);
    expect(calls).toEqual([]);
    expect(sent).toEqual([]);
    expect(r?.message).toBeNull();
    expect(written.has(P.record)).toBe(true);
  });

  it("a routine features rebuild alone does not message the owner", async () => {
    const files = { ...ALL_OK };
    delete files[P.features];
    const { deps, sent } = fakes(files, {
      creates: { "tools.football_data_features": P.features },
    });
    const r = await runInputPreflight(DATE, deps);
    expect(r?.rebuilt).toEqual(["fd_features"]);
    expect(sent).toEqual([]);
  });

  it("[2026-11-30] a missing or week-old referee table is rebuilt before the features, silently", async () => {
    for (const referee of [undefined, { size: 500, ageDays: 8 }]) {
      const files: Record<string, FakeFile> = { ...ALL_OK };
      delete files[P.features];
      if (referee) files[P.referee] = referee;
      else delete files[P.referee];
      const { deps, calls, sent } = fakes(files, {
        creates: {
          "tools.compute_referee_cards": P.referee,
          "tools.football_data_features": P.features,
        },
      });
      const r = await runInputPreflight(DATE, deps);
      expect(calls.map((c) => c[1])).toEqual([
        "tools.compute_referee_cards",
        "tools.football_data_features",
      ]);
      expect(r?.rebuilt).toEqual(["referee_cards", "fd_features"]);
      expect(sent).toEqual([]);
    }
  });

  it("a referee table under a week old is left alone", async () => {
    const { deps, calls } = fakes({ ...ALL_OK, [P.referee]: { size: 500, ageDays: 6.9 } });
    await runInputPreflight(DATE, deps);
    expect(calls).toEqual([]);
  });

  it("a failed rebuild is fail-open and named in the line", async () => {
    const files = { ...ALL_OK };
    delete files[P.cs];
    const { deps, sent } = fakes(files, { failing: ["tools.hfpts_cs_model"] });
    const r = await runInputPreflight(DATE, deps);
    expect(r?.degraded).toEqual(["cs_model"]);
    expect(sent[0]).toContain("cs_model (missing, rebuild failed: boom)");
  });

  it("flag off = no checks, no record, no message", async () => {
    const { deps, calls, sent, written } = fakes({}, { env: { ORACLE_INPUT_PREFLIGHT: "off" } });
    expect(await runInputPreflight(DATE, deps)).toBeNull();
    expect(calls.length + sent.length + written.size).toBe(0);
  });
});

describe("message helpers", () => {
  it("sidecar coverage only counts today's sidecar", () => {
    expect(
      sidecarCoverage({ date: DATE, coverage: { apiTotalNum: 115, eventsForDate: 111 } }, DATE)
    ).toEqual({ listed: 115, captured: 111 });
    expect(sidecarCoverage({ date: "2026-11-22", coverage: { apiTotalNum: 1 } }, DATE)).toEqual({
      listed: null,
      captured: null,
    });
  });

  it("all inputs OK after a non-routine rebuild", () => {
    const line = formatInputHealthLine(
      DATE,
      [
        {
          name: "cs_model",
          path: "x",
          status: "ok",
          rebuildable: true,
          rebuildCmd: [],
          rebuilt: true,
        },
      ],
      { listed: null, captured: null }
    );
    expect(line).toBe("INPUT HEALTH 2026-11-23: rebuilt: cs_model; all inputs OK");
  });
});
