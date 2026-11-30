/** [2026-10-11 L16] Learning data loop wiring: flag handling, closing-odds capture invocation,
 *  nightly settle -> fit chain, and that the schedule is actually registered in index.ts /
 *  dailyAcquisition.ts. No Python is run: `runPython` is a recording fake. */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import cron from "node-cron";
import { describe, expect, it } from "vitest";
import {
  CLOSING_ODDS_FLAG,
  CLOSING_WINDOW_MIN,
  flagEnabled,
  LEARNING_LOOP_CRON,
  LEARNING_LOOP_FLAG,
  type LoopDeps,
  methodFilePath,
  type PythonResult,
  parseSettleSummary,
  parseStatsClvAlerts,
  resultsFilePath,
  runLearningHealthCheck,
  runLearningLoop,
  runMethodClosingCapture,
  runStatsClvStep,
  V7_MODEL_FIT_FLAG,
  v7ModelFitEnabled,
} from "../src/learningLoop.js";

const ROOT = "/repo";
const fwd = (p: string): string => p.split(String.fromCharCode(92)).join("/");
const NOW = new Date("2026-10-09T18:50:00.000Z");

function fakes(
  over: Partial<LoopDeps> & { fail?: (script: string) => boolean; existing?: string[] } = {}
) {
  const calls: Array<{ script: string; args: string[] }> = [];
  const deps: LoopDeps = {
    root: ROOT,
    python: "python",
    env: {},
    exists: (p) =>
      (
        over.existing ?? [methodFilePath(ROOT, "2026-10-09"), methodFilePath(ROOT, "2026-10-08")]
      ).includes(p),
    log: () => undefined,
    mkdir: () => undefined,
    runPython: async (_py, script, args): Promise<PythonResult> => {
      calls.push({ script, args });
      return over.fail?.(script)
        ? { err: new Error("boom"), stdout: "", stderr: "" }
        : {
            err: null,
            stdout: script.endsWith("settle_daily.py")
              ? "[settle] 2026-10-09 graded=300 candidates=500 no_result=3"
              : "ok",
            stderr: "",
          };
    },
    ...over,
  };
  return { deps, calls };
}

describe("flagEnabled", () => {
  it("is ON by default and for any value but an explicit off", () => {
    expect(flagEnabled({}, CLOSING_ODDS_FLAG)).toBe(true);
    expect(flagEnabled({ [CLOSING_ODDS_FLAG]: "on" }, CLOSING_ODDS_FLAG)).toBe(true);
    expect(flagEnabled({ [CLOSING_ODDS_FLAG]: "1" }, CLOSING_ODDS_FLAG)).toBe(true);
  });
  it.each(["off", "OFF", "false", "0", "no"])("is OFF for %s", (v) => {
    expect(flagEnabled({ [CLOSING_ODDS_FLAG]: v }, CLOSING_ODDS_FLAG)).toBe(false);
  });
});

describe("runMethodClosingCapture", () => {
  it("runs closing_odds.py on today's method file with the 20-min window", async () => {
    const { deps, calls } = fakes();
    expect(await runMethodClosingCapture("2026-10-09", deps, NOW)).toBe("ok");
    expect(calls).toHaveLength(1);
    expect(fwd(calls[0].script)).toBe("/repo/tools/settlement/closing_odds.py");
    expect(calls[0].args).toEqual([
      "--method",
      methodFilePath(ROOT, "2026-10-09"),
      "--date",
      "2026-10-09",
      "--now",
      NOW.toISOString(),
      "--window-min",
      String(CLOSING_WINDOW_MIN),
    ]);
    expect(CLOSING_WINDOW_MIN).toBe(20);
  });
  it("does nothing when ORACLE_CLOSING_ODDS=off or there is no method file; failure is soft", async () => {
    const off = fakes({ env: { [CLOSING_ODDS_FLAG]: "off" } });
    expect(await runMethodClosingCapture("2026-10-09", off.deps, NOW)).toBe("disabled");
    expect(off.calls).toHaveLength(0);
    const none = fakes({ existing: [] });
    expect(await runMethodClosingCapture("2026-10-09", none.deps, NOW)).toBe("no-method");
    expect(none.calls).toHaveLength(0);
    const bad = fakes({ fail: () => true });
    expect(await runMethodClosingCapture("2026-10-09", bad.deps, NOW)).toBe("failed");
  });
});

describe("runStatsClvStep (stats-v1 PR 5)", () => {
  it("runs tools.stats_clv for the date and returns its ALERT lines", async () => {
    const calls: string[][] = [];
    const { deps } = fakes({
      runPython: async (_py, _script, args): Promise<PythonResult> => {
        calls.push(args);
        return {
          err: null,
          stdout: "stats CLV overall: legs 120\nALERT: stats-v1 CLV below 0: GOALS -1.20%\n",
          stderr: "",
        };
      },
    });
    expect(parseStatsClvAlerts("a\nALERT: x y\nb")).toEqual(["x y"]);
    expect(await runStatsClvStep("2026-10-09", deps)).toEqual([
      "stats-v1 CLV below 0: GOALS -1.20%",
    ]);
    expect(calls[0]).toEqual([
      "tools.stats_clv",
      "--data-root",
      join(ROOT, ".tmp"),
      "--as-of",
      "2026-10-09",
    ]);
  });
  it("is fail-open: a Python failure or throw logs a warning and returns no alerts", async () => {
    const logs: string[] = [];
    const bad = fakes({ fail: () => true, log: (l) => logs.push(l) });
    expect(await runStatsClvStep("2026-10-09", bad.deps)).toEqual([]);
    const thrown = fakes({
      log: (l) => logs.push(l),
      runPython: async () => {
        throw new Error("spawn");
      },
    });
    expect(await runStatsClvStep("2026-10-09", thrown.deps)).toEqual([]);
    expect(logs.filter((l) => l.includes("WARN stats CLV FAILED")).length).toBe(2);
  });
});

describe("runLearningLoop", () => {
  it("runs the scoreboard step (fail-open) with the 30-day window", async () => {
    const logs: string[] = [];
    const ok = fakes({ log: (l) => logs.push(l) });
    expect(await runLearningLoop(["2026-10-09", "2026-10-08"], ok.deps)).toBe("ok");
    const sb = ok.calls.find((c) => c.script === "-m" && c.args[0] === "tools.scoreboard");
    expect(sb?.args).toEqual([
      "tools.scoreboard",
      "--data-root",
      join(ROOT, ".tmp"),
      "--from",
      "2026-09-10",
      "--to",
      "2026-10-09",
      "--out",
      join(ROOT, ".tmp", "scoreboard", "scoreboard_2026-10-09.json"),
    ]);
    const bad = fakes({ fail: (s) => s === "-m", log: (l) => logs.push(l) });
    expect(await runLearningLoop(["2026-10-09"], bad.deps)).toBe("ok");
    expect(logs.some((l) => l.includes("WARN scoreboard FAILED"))).toBe(true);
    expect(bad.calls.map((c) => fwd(c.script).split("/").pop())).toContain("fit_method_state.py");
  });
  it("runs the v6 team-map, calibration-refit and shadow steps before the scoreboard, fail-open", async () => {
    const logs: string[] = [];
    const ok = fakes({ now: () => NOW, log: (l) => logs.push(l) });
    expect(await runLearningLoop(["2026-10-09"], ok.deps)).toBe("ok");
    const mods = ok.calls.filter((c) => c.script === "-m").map((c) => c.args);
    const d = join(ROOT, ".tmp");
    expect(mods.map((a) => a[0])).toEqual([
      "tools.football_data_team_map",
      "tools.hfpts_calibration",
      "tools.v6_shadow",
      "tools.d1_monitor",
      "tools.d6_monitor",
      "tools.scoreboard",
    ]);
    expect(mods[0]).toEqual([
      "tools.football_data_team_map",
      "--data-root",
      d,
      "--slates-root",
      join(d, "fixtures", "archive"),
      "--results-root",
      join(d, "results"),
      "--as-of",
      "2026-10-09",
    ]);
    expect(mods[1]).toEqual([
      "tools.hfpts_calibration",
      "fit",
      "--data-root",
      d,
      "--as-of",
      "2026-10-09",
      "--min-days",
      "7",
    ]);
    expect(mods[2]).toEqual(["tools.v6_shadow", "--data-root", d, "--dates", "D-1..D-8"]);
    expect(mods[3]).toEqual([
      "tools.d1_monitor",
      "--results-dir",
      join(d, "results"),
      "--store",
      join(d, "oracle-store"),
    ]);
    expect(mods[4]).toEqual([
      "tools.d6_monitor",
      "--results-dir",
      join(d, "results"),
      "--store",
      join(d, "oracle-store"),
    ]);
    const bad = fakes({ fail: (s) => s === "-m", log: (l) => logs.push(l) });
    expect(await runLearningLoop(["2026-10-09"], bad.deps)).toBe("ok");
    expect(logs.some((l) => l.includes("WARN team map FAILED"))).toBe(true);
    expect(logs.some((l) => l.includes("WARN v6 shadow FAILED"))).toBe(true);
    expect(logs.some((l) => l.includes("WARN d1 monitor FAILED"))).toBe(true);
    expect(logs.some((l) => l.includes("WARN d6 monitor FAILED"))).toBe(true);
  });
  it("runs the v7 model fit only when ORACLE_V7_MODEL_FIT=on, after the calibration refit, fail-open", async () => {
    expect(v7ModelFitEnabled({})).toBe(false);
    expect(v7ModelFitEnabled({ [V7_MODEL_FIT_FLAG]: "1" })).toBe(false);
    expect(v7ModelFitEnabled({ [V7_MODEL_FIT_FLAG]: " ON " })).toBe(true);
    const off = fakes({ now: () => NOW });
    await runLearningLoop(["2026-10-09"], off.deps);
    expect(off.calls.some((c) => c.args[0] === "tools.hfpts_model_v7")).toBe(false);
    const logs: string[] = [];
    const on = fakes({
      now: () => NOW,
      env: { [V7_MODEL_FIT_FLAG]: "on" },
      log: (l) => logs.push(l),
    });
    expect(await runLearningLoop(["2026-10-09"], on.deps)).toBe("ok");
    const mods = on.calls.filter((c) => c.script === "-m").map((c) => c.args);
    const d = join(ROOT, ".tmp");
    expect(mods.map((a) => a[0])).toEqual([
      "tools.football_data_team_map",
      "tools.hfpts_calibration",
      "tools.hfpts_model_v7",
      "tools.v6_shadow",
      "tools.d1_monitor",
      "tools.d6_monitor",
      "tools.scoreboard",
    ]);
    expect(mods[2]).toEqual([
      "tools.hfpts_model_v7",
      "fit",
      "--data-root",
      d,
      "--as-of",
      "2026-10-09",
      "--out",
      join(d, "hfpts_model_v7.json"),
      "--min-days",
      "7",
    ]);
    const bad = fakes({
      now: () => NOW,
      env: { [V7_MODEL_FIT_FLAG]: "on" },
      fail: (s) => s === "-m",
      log: (l) => logs.push(l),
    });
    expect(await runLearningLoop(["2026-10-09"], bad.deps)).toBe("ok");
    expect(logs.some((l) => l.includes("WARN v7 model fit FAILED"))).toBe(true);
  });
  it("settles each date that has a method file with --learning, then fits once", async () => {
    const { deps, calls } = fakes();
    expect(await runLearningLoop(["2026-10-09", "2026-10-08", "2026-10-07"], deps)).toBe("ok");
    const scripts = calls.map((c) => fwd(c.script).split("/").pop());
    // fetch_results.py runs before each date's settle; 10-07 has no method file
    expect(scripts).toEqual([
      "fetch_results.py",
      "settle_daily.py",
      "fetch_results.py",
      "settle_daily.py",
      "-m", // team map
      "-m", // calibration refit
      "-m", // v6 shadow
      "-m", // d1 monitor
      "-m", // d6 monitor
      "-m", // scoreboard
      "fit_method_state.py",
    ]);
    expect(calls[0].args).toEqual(["--date", "2026-10-09"]);
    expect(calls[1].args).toEqual(
      expect.arrayContaining(["--method", methodFilePath(ROOT, "2026-10-09"), "--learning"])
    );
    expect(calls[1].args).not.toContain("--sidecar-results"); // no next-day sidecar on disk in this fake
    expect(calls[1].args).not.toContain("--recorded-results"); // no results file on disk in this fake
  });
  it("passes --recorded-results when the fetched results file exists (sidecar kept too)", async () => {
    const rec = resultsFilePath(ROOT, "2026-10-09");
    const sidecar = join(ROOT, ".tmp", "fixtures", "sportybet_today.json");
    const { deps, calls } = fakes({
      exists: (p) => p === rec || p === sidecar || p === methodFilePath(ROOT, "2026-10-09"),
    });
    await runLearningLoop(["2026-10-09"], deps);
    const settle = calls.find((c) => fwd(c.script).endsWith("settle_daily.py"));
    expect(settle?.args).toEqual(expect.arrayContaining(["--recorded-results", rec]));
    expect(settle?.args).toEqual(expect.arrayContaining(["--sidecar-results", sidecar]));
  });
  it("is partial when nothing graded of many candidates, ok when graded", async () => {
    const run = async (stdout: string) => {
      const logs: string[] = [];
      const { deps } = fakes({ log: (l) => logs.push(l) });
      deps.runPython = async (_py, script) => ({
        err: null,
        stdout: script.endsWith("settle_daily.py") ? stdout : "ok",
        stderr: "",
      });
      return { status: await runLearningLoop(["2026-10-09"], deps), logs };
    };
    const empty = await run("[settle] 2026-10-09 graded=0 candidates=500 no_result=40");
    expect(empty.status).toBe("partial");
    expect(empty.logs.join("")).toContain(
      "[learning] 2026-10-09: 0 graded of 500 candidates — results source empty"
    );
    const good = await run("[settle] 2026-10-09 graded=300 candidates=500 no_result=3");
    expect(good.status).toBe("ok");
    expect(parseSettleSummary("nothing here")).toBeNull();
  });
  it("is partial (not ok) when settle prints no parseable summary line", async () => {
    for (const stdout of ["", "ok", "[settle] 2026-10-09 graded=x candidates=y"]) {
      const logs: string[] = [];
      const { deps } = fakes({ log: (l) => logs.push(l) });
      deps.runPython = async (_py, script) => ({
        err: null,
        stdout: script.endsWith("settle_daily.py") ? stdout : "ok",
        stderr: "",
      });
      expect(await runLearningLoop(["2026-10-09"], deps)).toBe("partial");
      expect(logs.join("")).toContain("no parseable summary line");
    }
  });
  it("parses the summary line with the trailing usable= field", () => {
    expect(
      parseSettleSummary("[settle] 2026-10-09 graded=40 candidates=50 no_result=3 usable=31")
    ).toEqual({ graded: 40, candidates: 50 });
  });
  it("is partial (not ok) when the results fetch itself fails, even if settle grades rows", async () => {
    const { deps } = fakes();
    deps.runPython = async (_py, script) =>
      script.endsWith("fetch_results.py")
        ? { err: new Error("timed out"), stdout: "", stderr: "" }
        : {
            err: null,
            stdout: "[settle] 2026-10-09 graded=300 candidates=500 no_result=3",
            stderr: "",
          };
    expect(await runLearningLoop(["2026-10-09"], deps)).toBe("partial");
  });
  it("passes the next-day sidecar when present, honours the flag, and reports failures", async () => {
    const sidecar = join(ROOT, ".tmp", "fixtures", "sportybet_today.json");
    const withSidecar = fakes({
      exists: (p) => p === sidecar || p === methodFilePath(ROOT, "2026-10-09"),
    });
    await runLearningLoop(["2026-10-09"], withSidecar.deps);
    const settleCall = withSidecar.calls.find((c) => fwd(c.script).endsWith("settle_daily.py"));
    expect(settleCall?.args).toEqual(expect.arrayContaining(["--sidecar-results", sidecar]));

    const off = fakes({ env: { [LEARNING_LOOP_FLAG]: "off" } });
    expect(await runLearningLoop(["2026-10-09"], off.deps)).toBe("disabled");
    expect(off.calls).toHaveLength(0);

    const settleFails = fakes({ fail: (s) => s.endsWith("settle_daily.py") });
    expect(await runLearningLoop(["2026-10-09"], settleFails.deps)).toBe("failed");
    const fitFails = fakes({ fail: (s) => s.endsWith("fit_method_state.py") });
    expect(await runLearningLoop(["2026-10-09"], fitFails.deps)).toBe("failed");
  });
});

describe("runLearningHealthCheck", () => {
  function healthDeps(stdout: string): LoopDeps {
    const { deps } = fakes();
    deps.runPython = async () => ({ err: null, stdout, stderr: "" });
    return deps;
  }
  it("reports every non-OK check in failing but only FAIL/ERROR in failed", async () => {
    // [2026-10-13] A FAIL alert must not name WARN checks (e.g. cold-start
    // panel_values) as if they failed.
    const deps = healthDeps(
      JSON.stringify({
        status: "FAIL",
        checks: [
          { name: "panel_values", status: "WARN" },
          { name: "learning_job_log", status: "FAIL" },
          { name: "closing_odds_capture", status: "OK" },
        ],
      })
    );
    const v = await runLearningHealthCheck("2026-10-12", deps);
    expect(v.status).toBe("FAIL");
    expect(v.failing).toEqual(["panel_values", "learning_job_log"]);
    expect(v.failed).toEqual(["learning_job_log"]);
  });
  it("is ERROR with empty lists when the verdict is unreadable", async () => {
    const v = await runLearningHealthCheck("2026-10-12", healthDeps("not json"));
    expect(v).toEqual({ status: "ERROR", failing: [], failed: [] });
  });
});

describe("schedule wiring", () => {
  const src = (f: string) =>
    readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "src", f), "utf8");
  it("the nightly cron expression is valid and is registered by index.ts", () => {
    expect(cron.validate(LEARNING_LOOP_CRON)).toBe(true);
    const index = src("index.ts");
    expect(index).toContain("cron.schedule(LEARNING_LOOP_CRON");
    expect(index).toContain("learningLoopJob");
  });
  it("the closing-odds capture rides the existing 5-minute closing-odds-sweep job", () => {
    const index = src("index.ts");
    expect(index).toContain(
      'cron.schedule("*/5 * * * *", () => logJob("closing-odds-sweep", closingOddsSweepJob)'
    );
    const acq = src("dailyAcquisition.ts");
    expect(acq).toContain("runMethodClosingCapture(watDateString()");
    expect(acq).toMatch(/export async function closingOddsSweepJob/);
  });
});
