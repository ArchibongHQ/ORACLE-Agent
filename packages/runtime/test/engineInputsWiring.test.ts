import { createHash } from "node:crypto";
import { EventEmitter } from "node:events";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { gunzipSync } from "node:zlib";
import { CONTRACT_VERSION } from "@oracle/engine";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  archiveSidecar,
  buildEngineInputs,
  engineBannedEventIds,
  readLedgerN,
  sidecarSha256,
} from "../src/engineSeam.js";
import type { SpawnFn } from "../src/engineSlate.js";
import { buildGoldenIndex, GOLDEN_DATE, goldenEngineOpts } from "../src/goldenReplay.js";
import { runTop39Pipeline } from "../src/top39Pipeline.js";

/** [2026-10-04 F] The Python engine's inputs file carried no `ledgerN`,
 *  `bannedEventIds` or `sidecarSha256` (top39Pipeline buildEngineInputs call),
 *  so Python staked every pivot as if the ledger were empty, could not drop a
 *  banned fixture TS drops, and could not prove which capture it read. */

let root: string;
beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "engineInputs-"));
});
afterEach(() => {
  rmSync(root, { recursive: true, force: true });
});

function writeLedger(dir: string, records: unknown): void {
  const store = join(dir, ".tmp", "oracle-store");
  mkdirSync(store, { recursive: true });
  writeFileSync(join(store, "oracle_v2026_ledger.json"), JSON.stringify(records));
}

describe("engine inputs helpers", () => {
  it("readLedgerN counts settled PIVOT records only, fail-open to undefined", () => {
    expect(readLedgerN(root)).toBeUndefined();
    writeLedger(root, [
      { status: "resolved", outcome: "win", pivotedFrom: "Under 2.5" },
      { status: "resolved", outcome: "loss", pivotedFrom: "Under 3.5" },
      { status: "resolved", outcome: "push", pivotedFrom: "Under 2.5" },
      { status: "pending", pivotedFrom: "Under 2.5" },
      { status: "resolved", outcome: "void", pivotedFrom: "Under 2.5" },
      { status: "resolved", outcome: "win", pivotedFrom: "" },
    ]);
    expect(readLedgerN(root)).toBe(3);
    writeLedger(root, { not: "an array" });
    expect(readLedgerN(root)).toBeUndefined();
  });

  /** [2026-10-05 B] S6: "a pivot ships at 0.25% until the shadow ledger carries
   *  n ≥ 50" — n is the measured PIVOT population (plan S3 records each pivot so
   *  its real hit-rate is measured). Counting every settled calibration record
   *  (DNB, Over 1.5, …) would lift pivots to full quarter-Kelly once 50 unrelated
   *  bets settle, with zero pivots ever measured. */
  it("readLedgerN does not count non-pivot settlements toward the S6 pivot gate", () => {
    writeLedger(
      root,
      Array.from({ length: 60 }, () => ({ status: "resolved", outcome: "win", family: "dnb" }))
    );
    expect(readLedgerN(root)).toBe(0);
  });

  it("sidecarSha256 hashes the file bytes, undefined when unreadable", () => {
    const p = join(root, "s.json");
    writeFileSync(p, "abc");
    expect(sidecarSha256(p, root)).toBe(createHash("sha256").update("abc").digest("hex"));
    expect(sidecarSha256("s.json", root)).toBe(createHash("sha256").update("abc").digest("hex"));
    expect(sidecarSha256(join(root, "missing.json"), root)).toBeUndefined();
  });

  it("archiveSidecar keeps a gzipped copy + sha of the bytes the engine reads, prunes old ones", () => {
    const p = join(root, "s.json");
    writeFileSync(p, '{"events":[1,2,3]}');
    const dir = join(root, ".tmp", "fixtures", "archive");
    mkdirSync(dir, { recursive: true });
    writeFileSync(join(dir, "sportybet_2026-08-01.json.gz"), "old");
    writeFileSync(join(dir, "sportybet_2026-08-01.sha256"), "old");
    writeFileSync(join(dir, "sportybet_2026-10-10.json.gz"), "recent");
    const r = archiveSidecar(p, root, "2026-10-17", 45, new Date("2026-10-17T10:00:00Z"));
    expect(r.ok).toBe(true);
    const sha = createHash("sha256").update('{"events":[1,2,3]}').digest("hex");
    expect(r.ok && r.sha256).toBe(sha);
    expect(gunzipSync(readFileSync(join(dir, "sportybet_2026-10-17.json.gz"))).toString()).toBe(
      '{"events":[1,2,3]}'
    );
    expect(readFileSync(join(dir, "sportybet_2026-10-17.sha256"), "utf8").trim()).toBe(sha);
    expect(existsSync(join(dir, "sportybet_2026-08-01.json.gz"))).toBe(false); // > 45 days
    expect(existsSync(join(dir, "sportybet_2026-08-01.sha256"))).toBe(false);
    expect(existsSync(join(dir, "sportybet_2026-10-10.json.gz"))).toBe(true);
    const bad = archiveSidecar(join(root, "missing.json"), root, "2026-10-17");
    expect(bad.ok).toBe(false);
  });

  it("archiveSidecar: a second run of the same day cannot destroy the first capture", () => {
    // 2026-10-21: three board revisions, one delivery, and the 12:24 re-run overwrote the
    // bytes the 10:00 verify pinned — the delivered card stopped being reproducible.
    const dir = join(root, ".tmp", "fixtures", "archive");
    const p = join(root, "s.json");
    writeFileSync(p, '{"events":["first"]}');
    const first = archiveSidecar(p, root, "2026-10-21", 45, new Date("2026-10-21T10:34:00Z"));
    writeFileSync(p, '{"events":["second"]}');
    const second = archiveSidecar(p, root, "2026-10-21", 45, new Date("2026-10-21T11:24:38Z"));
    expect(first.ok && second.ok).toBe(true);
    if (!first.ok || !second.ok) return;
    // distinct, immutable snapshots…
    expect(first.runGz).not.toBe(second.runGz);
    expect(gunzipSync(readFileSync(first.runGz)).toString()).toBe('{"events":["first"]}');
    expect(gunzipSync(readFileSync(second.runGz)).toString()).toBe('{"events":["second"]}');
    // …each named with its UTC stamp and its own content prefix, so a sha recorded in
    // `inputs_<date>.json` can be resolved back to bytes by glob.
    expect(basename(first.runGz)).toBe(
      `sportybet_2026-10-21_20261021T103400Z_${first.sha256.slice(0, 12)}.json.gz`
    );
    expect(readFileSync(first.runGz.replace(/\.json\.gz$/, ".sha256"), "utf8").trim()).toBe(
      first.sha256
    );
    // …while the dated file stays the "newest capture of the day" pointer.
    expect(gunzipSync(readFileSync(join(dir, "sportybet_2026-10-21.json.gz"))).toString()).toBe(
      '{"events":["second"]}'
    );
    expect(readFileSync(join(dir, "sportybet_2026-10-21.sha256"), "utf8").trim()).toBe(
      second.sha256
    );
  });

  it("engineBannedEventIds mirrors the TS adapter: own flag OR the daily list", () => {
    const ids = engineBannedEventIds(
      [
        { eventId: "a", banned: true },
        { eventId: "b" },
        { eventId: "c" },
        { home: "no id", banned: true },
      ],
      (id) => id === "c"
    );
    expect(ids).toEqual(["a", "c"]);
  });

  it("buildEngineInputs carries ledgerN (0 is a value, absent is omitted)", () => {
    const base = {
      date: "2026-10-02",
      sidecarPath: "x.json.gz",
      nowUtc: new Date("2026-10-02T08:57:00Z"),
      webGateBlocked: false,
    };
    expect(buildEngineInputs({ ...base, ledgerN: 0 }, CONTRACT_VERSION).ledgerN).toBe(0);
    expect("ledgerN" in buildEngineInputs(base, CONTRACT_VERSION)).toBe(false);
  });
});

describe("runTop39Pipeline writes the three inputs", () => {
  it("ledgerN, bannedEventIds and sidecarSha256 reach the inputs file python reads", async () => {
    const saved = { e: process.env.ORACLE_ENGINE, b: process.env.ENABLE_SPORTYBET_BOOKING };
    process.env.ORACLE_ENGINE = "shadow";
    process.env.ENABLE_SPORTYBET_BOOKING = "false";
    try {
      writeLedger(root, [
        { status: "resolved", outcome: "win", pivotedFrom: "Under 2.5" },
        { status: "resolved", outcome: "loss", pivotedFrom: "Under 2.5" },
        { status: "resolved", outcome: "win" },
      ]);
      const full = buildGoldenIndex();
      const events = full.events.slice(0, 20).map((e, i) => (i === 0 ? { ...e, banned: true } : e));
      const bannedId = String((events[0] as { eventId?: string }).eventId);
      const outDir = join(root, "out");
      mkdirSync(outDir, { recursive: true });
      const spawnFn: SpawnFn = () => {
        const child = new EventEmitter() as EventEmitter & {
          pid: number;
          stdout: EventEmitter;
          stderr: EventEmitter;
        };
        child.pid = 1;
        child.stdout = new EventEmitter();
        child.stderr = new EventEmitter();
        setImmediate(() => child.emit("close", 4, null));
        return child as never;
      };
      const g = goldenEngineOpts();
      await runTop39Pipeline({
        date: GOLDEN_DATE,
        root,
        index: { ...full, events },
        outDir,
        skipRender: true,
        engineSpawnFn: spawnFn,
        ...g,
      });
      const inputs = JSON.parse(
        readFileSync(join(outDir, "oracle_engine", `inputs_${GOLDEN_DATE}.json`), "utf8")
      ) as Record<string, unknown>;
      expect(inputs.ledgerN).toBe(2);
      expect(inputs.bannedEventIds).toEqual([bannedId]);
      expect(inputs.sidecarSha256).toBe(
        createHash("sha256").update(readFileSync(g.sidecarPath)).digest("hex")
      );
    } finally {
      if (saved.e === undefined) delete process.env.ORACLE_ENGINE;
      else process.env.ORACLE_ENGINE = saved.e;
      if (saved.b === undefined) delete process.env.ENABLE_SPORTYBET_BOOKING;
      else process.env.ENABLE_SPORTYBET_BOOKING = saved.b;
    }
  }, 180_000);
});
