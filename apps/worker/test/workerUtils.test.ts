/** [regression test, 2026-07-16 silent-failure-logging fix] runPythonScript
 *  used to have no timeout — execFile's default is unbounded (0). Confirmed
 *  in production: a weekly kaggle-refresh step (fetch_squad_availability.py)
 *  logged its own internal error and then never produced a completion line —
 *  the caller's sequential await chain just stalled on it forever, with zero
 *  visible failure signal. This proves a hung subprocess is killed and
 *  resolves as a synthesized timeout error within the given bound, instead
 *  of hanging the caller (and this test) forever.
 *
 *  Uses `node -e "<code>"` as a fast, dependency-free stand-in for a hung/
 *  fast Python script — no real Python interpreter required in the test
 *  environment, and each test passes a short custom timeoutMs override so
 *  the suite runs in milliseconds rather than waiting out the real 15-minute
 *  DEFAULT_PYTHON_TIMEOUT_MS.
 *
 *  ./workerContext.js is mocked (same reasoning as dailyAcquisition.test.ts):
 *  the real module runs loadEnv()/buildConfig() at import time, which this
 *  unit test must not depend on. workerUtils.ts only imports ROOT from it. */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/workerContext.js", () => ({ ROOT: "." }));

const {
  allowPicksText,
  HEARTBEAT_FILE,
  isLakeFreshForToday,
  isLakePopulatedForToday,
  runPythonScript,
  shouldRecoverLake,
} = await import("../src/workerUtils.js");
// Leaf module (no imports of its own) — the rule the two recovery nets share.
const { dayProvenEmpty } = await import("../src/acquisitionStatus.js");

describe("runPythonScript — timeout bound", () => {
  it("kills a hung subprocess and resolves a timeout error instead of hanging forever", async () => {
    // 800ms timeoutMs against a 30s hang: generous margin over a real `node`
    // process spawn's startup latency (this box's own local notes document
    // multi-minute AV-induced I/O stalls historically) so this doesn't flake
    // under load, while still keeping the test itself fast.
    const result = await runPythonScript(process.execPath, "-e", ["setTimeout(() => {}, 30_000)"], {
      cwd: ".",
      timeoutMs: 800,
    });

    expect(result.err).not.toBeNull();
    expect(result.err?.message).toMatch(/timed out after 800ms/);
    expect(result.err?.killed).toBe(true);
  }, 10_000);

  it("resolves normally when the subprocess finishes well within the timeout", async () => {
    const result = await runPythonScript(process.execPath, "-e", ["process.stdout.write('ok')"], {
      cwd: ".",
      timeoutMs: 5_000,
    });

    expect(result.err).toBeNull();
    expect(result.stdout).toBe("ok");
  });

  it("falls back to the 15-minute default when timeoutMs is not passed", async () => {
    // Doesn't wait out the real 15 minutes — just proves a fast script still
    // resolves normally (err: null) when no explicit timeoutMs is supplied,
    // i.e. the new default doesn't regress the existing no-timeout call sites.
    const result = await runPythonScript(process.execPath, "-e", ["process.stdout.write('ok')"], {
      cwd: ".",
    });

    expect(result.err).toBeNull();
    expect(result.stdout).toBe("ok");
  });
});

describe("allowPicksText — SINGLE-DELIVERY LAW gate", () => {
  const OLD_ENV = process.env;

  beforeEach(() => {
    process.env = { ...OLD_ENV };
    delete process.env.ORACLE_ALLOW_PICKS_TEXT;
  });

  afterEach(() => {
    process.env = OLD_ENV;
  });

  it("is OFF by default — the HTML report document is the one daily picks delivery", () => {
    expect(allowPicksText()).toBe(false);
  });

  it("is ON only for the exact value 'on'", () => {
    process.env.ORACLE_ALLOW_PICKS_TEXT = "on";
    expect(allowPicksText()).toBe(true);
  });

  it("treats any other value (including empty) as OFF", () => {
    process.env.ORACLE_ALLOW_PICKS_TEXT = "";
    expect(allowPicksText()).toBe(false);
    process.env.ORACLE_ALLOW_PICKS_TEXT = "1";
    expect(allowPicksText()).toBe(false);
    process.env.ORACLE_ALLOW_PICKS_TEXT = "true";
    expect(allowPicksText()).toBe(false);
  });
});

/** [2026-09-24 test/production heartbeat-path leak] GUARD. workerUtils resolves
 *  HEARTBEAT_FILE once, at module load, from ORACLE_HEARTBEAT_FILE (set by
 *  vitest.config.ts). These tests pin that contract: if the env is ever dropped
 *  (or the suite runs under a config without it), the worker end-to-end suites
 *  would silently start stamping the LIVE .tmp/worker_heartbeat.json with
 *  fixture values again — exactly the leak this closed. Fail loudly instead. */
describe("HEARTBEAT_FILE — production-path isolation", () => {
  it("resolves to the test-scoped path, never the production heartbeat", async () => {
    const { HEARTBEAT_FILE } = await import("../src/workerUtils.js");
    expect(HEARTBEAT_FILE).toMatch(/worker_heartbeat\.test\.json$/);
    expect(HEARTBEAT_FILE).not.toMatch(/[\\/]\.tmp[\\/]worker_heartbeat\.json$/);
  });

  it("writeHeartbeat lands in the test-scoped file, not the production one", async () => {
    const { HEARTBEAT_FILE, writeHeartbeat } = await import("../src/workerUtils.js");
    mkdirSync(dirname(HEARTBEAT_FILE), { recursive: true });
    writeHeartbeat("leakProbe", { probe: true });
    const written = JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as Record<string, unknown>;
    expect(written.leakProbe).toBeTruthy();
  });
});

/** [2026-09-24 incident] ARTIFACT-FIRST FRESHNESS. Live failure that day: the
 *  heartbeat carried NO `lastAcquire` key, the dt=2026-09-24 lake partition
 *  never existed (newest was dt=2026-09-23), the 09:30 WAT acquire cron never
 *  fired, and the day shipped a "no SportyBet fixtures" notice instead of a
 *  card. The old predicate's behaviour depended entirely on that mutable key.
 *  New contract pinned here: the on-disk partition decides; the heartbeat can
 *  only ever add a RECENCY guard. */
describe("isLakeFreshForToday — artifact-first freshness", () => {
  const NOW = new Date("2026-09-24T09:00:00.000Z"); // WAT date 2026-09-24

  function setLastAcquire(v: Record<string, unknown> | null): void {
    let cur: Record<string, unknown> = {};
    try {
      cur = JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as Record<string, unknown>;
    } catch {
      /* no heartbeat yet */
    }
    if (v === null) delete cur.lastAcquire;
    else cur.lastAcquire = v;
    mkdirSync(dirname(HEARTBEAT_FILE), { recursive: true });
    writeFileSync(HEARTBEAT_FILE, JSON.stringify(cur, null, 2), "utf8");
  }

  afterEach(() => {
    setLastAcquire(null);
  });

  it("is NOT fresh when today's partition is missing — even with a today-dated stamp", () => {
    setLastAcquire({ date: "2026-09-24", at: NOW.toISOString() });
    expect(isLakeFreshForToday({ partitionExists: () => false, now: NOW })).toBe(false);
  });

  it("IS fresh when today's partition exists and the stamp is MISSING (the live 09-24 shape)", () => {
    setLastAcquire(null);
    expect(isLakeFreshForToday({ partitionExists: () => true, now: NOW })).toBe(true);
  });

  it("probes the WAT date, not the UTC date", () => {
    const seen: string[] = [];
    const probe = (dt: string): boolean => {
      seen.push(dt);
      return true;
    };
    // 2026-09-24T23:30Z is 2026-09-25 00:30 WAT — must probe the 25th.
    isLakeFreshForToday({ partitionExists: probe, now: new Date("2026-09-24T23:30:00.000Z") });
    expect(seen).toEqual(["2026-09-25"]);
  });

  it("IS fresh with a today-dated stamp inside the 20h window", () => {
    setLastAcquire({ date: "2026-09-24", at: "2026-09-24T06:00:00.000Z" });
    expect(isLakeFreshForToday({ partitionExists: () => true, now: NOW })).toBe(true);
  });

  it("is NOT fresh when the today-dated stamp is older than the 20h window", () => {
    setLastAcquire({ date: "2026-09-24", at: "2026-09-23T10:00:00.000Z" });
    expect(isLakeFreshForToday({ partitionExists: () => true, now: NOW })).toBe(false);
  });
});

describe("isLakePopulatedForToday — 2026-09-29 empty-partition incident", () => {
  const NOW = new Date("2026-09-29T10:00:00.000Z");
  const many = [{}, {}];
  it("true when today's partition holds fixtures", async () => {
    await expect(
      isLakePopulatedForToday({ loadFixtures: async () => ({ events: many }), now: NOW })
    ).resolves.toBe(true);
  });
  it("false on an empty partition (the incident: schema-only parquet passed the existence gate)", async () => {
    await expect(
      isLakePopulatedForToday({ loadFixtures: async () => ({ events: [] }), now: NOW })
    ).resolves.toBe(false);
  });
  it("false on null (missing/corrupt) and on throw (fail-closed toward re-scrape)", async () => {
    await expect(
      isLakePopulatedForToday({ loadFixtures: async () => null, now: NOW })
    ).resolves.toBe(false);
    await expect(
      isLakePopulatedForToday({
        loadFixtures: async () => {
          throw new Error("duckdb down");
        },
        now: NOW,
      })
    ).resolves.toBe(false);
  });
});

/** [2026-11-03 zero-fixture outage] The recovery gate. Live failure that day:
 *  the 06:12 WAT scrape could not reach anything (DNS + ERR_INTERNET_DISCONNECTED,
 *  0 listing pages), wrote an EMPTY dt=2026-11-03 partition, and the existence
 *  gate reported "fresh" — so the back-online trigger never fired at 06:52 when
 *  the network healed, the 09:00 heartbeat said "confirmed", and no card shipped
 *  until a manual one-shot at 09:07. The same scrape four hours later returned
 *  172 events / 4 listing pages / apiTotalNum=181.
 *
 *  The gate now asks "is there a card we could analyse?", not "does a partition
 *  exist". These cases pin all four verdicts, including the one that must stay
 *  quiet (a genuinely empty match day). */
describe("shouldRecoverLake — 'could not look' is not 'nothing to deliver'", () => {
  it("recovers when today's partition is missing, whatever the verdict says", () => {
    expect(shouldRecoverLake(false, false, "unreachable")).toBe(true);
    expect(shouldRecoverLake(false, false, "empty")).toBe(true);
    expect(shouldRecoverLake(false, false, "unknown")).toBe(true);
  });

  it("leaves a POPULATED lake alone even if a stale sidecar says unreachable", () => {
    expect(shouldRecoverLake(true, true, "unreachable")).toBe(false);
    expect(shouldRecoverLake(true, true, "ok")).toBe(false);
  });

  it("recovers an EMPTY partition the scrape could not look at (the 2026-11-03 case)", () => {
    expect(shouldRecoverLake(true, false, "unreachable")).toBe(true);
  });

  it("stays quiet on a genuinely empty day (scrape walked pages, SportyBet had 0 fixtures)", () => {
    expect(shouldRecoverLake(true, false, "empty")).toBe(false);
  });

  it("errs toward recovery when no verdict exists (missing sidecar / old producer)", () => {
    expect(shouldRecoverLake(true, false, "unknown")).toBe(true);
  });
});

/** [2026-11-03 zero-fixture outage] The rule both recovery nets share:
 *  `unknown` (missing / stale / pre-fix sidecar) proves nothing, so it can
 *  neither settle a day (shouldRecoverLake) nor confirm one (the heartbeat).
 *  Pinned here because the first draft had them disagree on it. */
describe("dayProvenEmpty — 'we could not tell' never counts as proof", () => {
  it("counts only a source that answered with zero fixtures", () => {
    expect(dayProvenEmpty("empty")).toBe(true);
  });

  it("refuses every other verdict", () => {
    expect(dayProvenEmpty("ok")).toBe(false);
    expect(dayProvenEmpty("unreachable")).toBe(false);
    expect(dayProvenEmpty("unknown")).toBe(false);
  });

  it("is the exact complement of shouldRecoverLake on an empty lake", () => {
    for (const status of ["ok", "empty", "unreachable", "unknown"] as const) {
      expect(shouldRecoverLake(true, false, status)).toBe(!dayProvenEmpty(status));
    }
  });
});

/** [v2-P5 F-14] The heartbeat file grew unbounded (35KB live). writeHeartbeat
 *  retains at most HEARTBEAT_MAX_KEYS (60) event keys, keeping the most
 *  recent by `.at`. */
describe("writeHeartbeat — bounded retention", () => {
  it(`retains at most HEARTBEAT_MAX_KEYS keys, newest first`, async () => {
    const { HEARTBEAT_FILE, writeHeartbeat, HEARTBEAT_MAX_KEYS } = await import(
      "../src/workerUtils.js"
    );
    mkdirSync(dirname(HEARTBEAT_FILE), { recursive: true });
    writeFileSync(HEARTBEAT_FILE, JSON.stringify({}, null, 2), "utf8");
    for (let i = 0; i < HEARTBEAT_MAX_KEYS + 5; i++) {
      writeHeartbeat(`probe-${i}`, { at: new Date(Date.UTC(2026, 8, 30, 0, 0, i)).toISOString() });
    }
    const written = JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as Record<string, unknown>;
    const keys = Object.keys(written);
    expect(keys.length).toBeLessThanOrEqual(HEARTBEAT_MAX_KEYS);
    expect(written["probe-0"]).toBeUndefined();
    expect(written[`probe-${HEARTBEAT_MAX_KEYS + 4}`]).toBeTruthy();
  });
});
