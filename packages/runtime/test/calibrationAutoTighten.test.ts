import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { BetRecord } from "@oracle/engine";
import type { StoragePort } from "@oracle/storage";
import { STORAGE_KEYS } from "@oracle/storage";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import {
  autoTightenCalibration,
  autoTightenModeFromEnv,
  computeCalibrationTighten,
  formatAutoTighten,
} from "../src/calibrationAutoTighten.js";

// ── Fixtures ──────────────────────────────────────────────────────────────────
// Expected constants were computed with a Python replication of
// tools/compute_calibration.py's arithmetic (same estimator, same rounding)
// so this suite is a genuine cross-language parity lock, not a tautology.
const NOW = new Date("2026-09-17T12:00:00Z");

function bet(win: boolean, mp: number, over: Partial<BetRecord> = {}): BetRecord {
  return {
    mp,
    odds: 2.0,
    outcome: win ? "win" : "loss",
    family: "match_result",
    loggedAt: "2026-09-10T12:00:00Z",
    ...over,
  } as BetRecord;
}

/** Dataset A: 40 usable rows (20 win / 20 loss, mp=0.6) → factor 0.9259. */
const setA = (): BetRecord[] => [
  ...Array.from({ length: 20 }, () => bet(true, 0.6)),
  ...Array.from({ length: 20 }, () => bet(false, 0.6)),
];

// ── Pure estimator (computeCalibrationTighten) ───────────────────────────────
describe("computeCalibrationTighten — D3-parity estimator", () => {
  it("dataset A: overconfident ledger tightens to factor 0.9259 (python-verified)", () => {
    const r = computeCalibrationTighten(setA(), { now: NOW });
    expect(r).toMatchObject({
      ledgerN: 40,
      n: 40,
      rawFactor: 0.8333,
      shrinkage: 0.4444,
      factor: 0.9259,
      brierBefore: 0.26,
      brierAfter: 0.25309,
      accepted: true,
      reason: "accepted",
    });
  });

  it("dataset A per-family breakdown: bins + ECE match the D3 job", () => {
    const r = computeCalibrationTighten(setA(), { now: NOW });
    expect(r.perFamily.all).toMatchObject({
      n: 40,
      wins: 20,
      baseRate: 0.5,
      brier: 0.26,
      ece: 0.1,
    });
    expect(r.perFamily.match_result).toMatchObject({ n: 40, wins: 20, brier: 0.26 });
    expect(r.perFamily.all?.note).toBeUndefined(); // n>=5 → no small-sample tag
  });

  it("pushes, out-of-range mp and odds<=1 rows are excluded (same as D3)", () => {
    const polluted: BetRecord[] = [
      ...setA(),
      bet(true, 0.6, { outcome: "push", family: "dnb" }), // push — no prob signal
      bet(true, 0.0), // mp must be in (0,1)
      bet(true, 1.5), // mp must be in (0,1)
      bet(true, 0.6, { odds: 1.0 }), // odds must be > 1
    ];
    const r = computeCalibrationTighten(polluted, { now: NOW });
    expect(r.n).toBe(40);
    expect(r.factor).toBe(0.9259);
    expect(r.accepted).toBe(true);
  });

  it("dataset B: 29 usable rows < minN → honest rejection, no fabricated factor", () => {
    const r = computeCalibrationTighten(
      [
        ...Array.from({ length: 15 }, () => bet(true, 0.6)),
        ...Array.from({ length: 14 }, () => bet(false, 0.6)),
      ],
      { now: NOW }
    );
    expect(r).toMatchObject({
      n: 29,
      accepted: false,
      reason: "insufficient-sample",
      factor: null,
    });
  });

  it("dataset C: systematically UNDER-confident ledger → factor > 1 reported honestly, rejected", () => {
    const r = computeCalibrationTighten(
      [
        ...Array.from({ length: 30 }, () => bet(true, 0.4)),
        ...Array.from({ length: 10 }, () => bet(false, 0.4)),
      ],
      { now: NOW }
    );
    // Over-confidence correction only — a factor > 1 is capped downstream anyway.
    expect(r).toMatchObject({
      n: 40,
      rawFactor: 1.875,
      factor: 1.3889,
      accepted: false,
      reason: "factor-out-of-range",
    });
  });

  it("dataset D: perfectly calibrated ledger → factor 1.0, Brier equal → rejected (no-op is not acceptance)", () => {
    const r = computeCalibrationTighten(
      [
        ...Array.from({ length: 20 }, () => bet(true, 0.5)),
        ...Array.from({ length: 20 }, () => bet(false, 0.5)),
      ],
      { now: NOW }
    );
    expect(r).toMatchObject({
      factor: 1.0,
      brierBefore: 0.25,
      brierAfter: 0.25,
      accepted: false,
      reason: "brier-not-improved",
    });
  });

  it("window: rows decided outside windowDays are excluded; undecidable dates are KEPT", () => {
    const stale = setA().map((b) => ({ ...b, loggedAt: "2026-01-01T00:00:00Z" }));
    expect(computeCalibrationTighten(stale, { now: NOW })).toMatchObject({
      n: 0,
      reason: "insufficient-sample",
    });
    const undecidable = setA().map((b) => ({ ...b, loggedAt: undefined }));
    expect(computeCalibrationTighten(undecidable, { now: NOW })).toMatchObject({
      n: 40,
      factor: 0.9259,
    });
  });

  it("mixed families: n<5 groups carry the D3 small-sample note, factor unaffected", () => {
    const mixed: BetRecord[] = [
      ...Array.from({ length: 20 }, () => bet(true, 0.6, { family: "match_result" })),
      ...Array.from({ length: 20 }, () => bet(false, 0.6, { family: "match_result" })),
      ...Array.from({ length: 20 }, () => bet(true, 0.6, { family: "goals_ou" })),
      ...Array.from({ length: 20 }, () => bet(false, 0.6, { family: "goals_ou" })),
      ...Array.from({ length: 2 }, () => bet(true, 0.6, { family: "btts" })),
      ...Array.from({ length: 1 }, () => bet(false, 0.6, { family: "btts" })),
    ];
    const r = computeCalibrationTighten(mixed, { now: NOW });
    // Python-verified: n=83, rawFactor 0.8434, shrinkage 0.6241, factor 0.9023,
    // Brier 0.2588 -> 0.25121 → accepted.
    expect(r.perFamily.btts?.note).toContain("n<5");
    expect(r.perFamily.btts?.n).toBe(3);
    expect(r.perFamily.goals_ou?.note).toBeUndefined();
    expect(r.perFamily.all?.n).toBe(83);
    expect(r).toMatchObject({
      n: 83,
      rawFactor: 0.8434,
      shrinkage: 0.6241,
      factor: 0.9023,
      brierBefore: 0.2588,
      brierAfter: 0.25121,
      accepted: true,
      reason: "accepted",
    });
  });
});

// ── Env parse (single parse point) ───────────────────────────────────────────
describe("autoTightenModeFromEnv", () => {
  it("unset/garbage ⇒ shadow (report, never mutate)", () => {
    expect(autoTightenModeFromEnv(undefined)).toBe("shadow");
    expect(autoTightenModeFromEnv("")).toBe("shadow");
    expect(autoTightenModeFromEnv("garbage")).toBe("shadow");
  });
  it("explicit on/off are honored", () => {
    expect(autoTightenModeFromEnv("on")).toBe("on");
    expect(autoTightenModeFromEnv("off")).toBe("off");
  });
});

// ── Write side (autoTightenCalibration) ──────────────────────────────────────
class MockStore {
  private map = new Map<string, unknown>();
  async get<T>(key: string): Promise<T | null> {
    return (this.map.get(key) as T) ?? null;
  }
  async set(key: string, value: unknown): Promise<void> {
    this.map.set(key, value);
  }
  seed(key: string, value: unknown): void {
    this.map.set(key, value);
  }
}

describe("autoTightenCalibration — mode write semantics", () => {
  let root: string;
  beforeAll(async () => {
    root = await mkdtemp(join(tmpdir(), "oracle-tighten-"));
  });
  afterAll(async () => {
    await rm(root, { recursive: true, force: true });
  });

  const store = (bets: BetRecord[]) => {
    const m = new MockStore();
    m.seed(STORAGE_KEYS.calibrationLedger, bets);
    return m as unknown as StoragePort;
  };
  const factorFile = () => join(root, ".tmp/oracle-store/calibration_factor.json");
  const reportFile = () => join(root, ".tmp/oracle-store/calibration_auto_tighten.json");

  it("off: nothing computed, nothing written", async () => {
    const out = await autoTightenCalibration(store(setA()), {
      mode: "off",
      root,
      now: NOW,
    });
    expect(out.result).toBeNull();
    expect(out.factorWritten).toBe(false);
    await expect(readFile(reportFile())).rejects.toThrow();
    await expect(readFile(factorFile())).rejects.toThrow();
  });

  it("shadow (default): sidecar report written; engine-consumed factor file NEVER touched", async () => {
    const out = await autoTightenCalibration(store(setA()), {
      mode: "shadow",
      root,
      now: NOW,
    });
    expect(out.factorWritten).toBe(false);
    expect(out.result?.accepted).toBe(true);
    const report = JSON.parse(await readFile(reportFile(), "utf8"));
    expect(report).toMatchObject({ mode: "shadow", factor: 0.9259, n: 40 });
    await expect(readFile(factorFile())).rejects.toThrow();
  });

  it("on + accepted: factor file written with accepted:true + source tag", async () => {
    const out = await autoTightenCalibration(store(setA()), { mode: "on", root, now: NOW });
    expect(out.factorWritten).toBe(true);
    const factor = JSON.parse(await readFile(factorFile(), "utf8"));
    expect(factor).toMatchObject({
      factor: 0.9259,
      n: 40,
      accepted: true,
      rawFactor: 0.8333,
      shrinkage: 0.4444,
      method: "brier-optimal-multiplicative-shrunk",
      source: "auto-tighten (A7)",
    });
  });

  it("on + rejected: TIGHTEN-ONLY — a pre-existing live factor file is left byte-identical", async () => {
    const live = JSON.stringify({ factor: 0.9, accepted: true, n: 999 }, null, 2);
    await writeFile(factorFile(), live, "utf8");
    const out = await autoTightenCalibration(
      store([
        ...Array.from({ length: 15 }, () => bet(true, 0.6)),
        ...Array.from({ length: 14 }, () => bet(false, 0.6)),
      ]),
      { mode: "on", root, now: NOW }
    );
    expect(out.factorWritten).toBe(false);
    expect(out.result?.accepted).toBe(false);
    expect(out.result?.reason).toBe("insufficient-sample");
    expect(out.note).toContain("tighten-only");
    expect(await readFile(factorFile(), "utf8")).toBe(live); // byte-identical
  });

  it("corrupt ledger read → honest rejected result, no throw, no factor write", async () => {
    const out = await autoTightenCalibration(store([]), { mode: "on", root, now: NOW });
    expect(out.factorWritten).toBe(false);
    expect(out.result?.reason).toBe("insufficient-sample");
  });
});

// ── formatAutoTighten ─────────────────────────────────────────────────────────
describe("formatAutoTighten", () => {
  it("null/undefined when off — saying nothing IS the report", () => {
    expect(formatAutoTighten(null)).toBeNull();
    expect(formatAutoTighten(undefined)).toBeNull();
  });
  it("one-line accepted block", () => {
    const r = computeCalibrationTighten(setA(), { now: NOW });
    expect(formatAutoTighten(r)).toBe(
      "auto-tighten: factor 0.9259 (n=40, accepted, Brier 0.26000 -> 0.25309)"
    );
  });
});
