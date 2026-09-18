import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  ENGINE_STATS_CONSUMPTION,
  SPORTYBET_STATS_UNIVERSE,
} from "../src/marketsV3/statsConsumption.js";

/**
 * [Step-6 endpoint-matrix parity lock — 2026-09-18]
 *
 * The committed docs/step6_endpoint_matrix.json snapshot is the frozen record
 * of the 93 captured SportyBet endpoint templates, each carrying a Step-6
 * decision (consumed / shell / acquisition / deliberate-unused /
 * external-config). The python side (tools/test_endpoint_matrix.py) proves
 * the tool agrees with the LIVE repo; THIS test proves the frozen record
 * agrees with the engine's own stats manifest — the lake keys claimed by
 * "consumed"/"shell" rows must exist in ENGINE_STATS_CONSUMPTION with the
 * tiers the decision implies, and SPORTYBET_STATS_UNIVERSE must cover them.
 * The two locks together mean a scraper rename or a manifest tier change
 * that invalidates the record FAILS a suite instead of silently re-opening
 * the endpoint gap.
 */

const here = dirname(fileURLToPath(import.meta.url));
const snapshotPath = resolve(here, "../../../docs/step6_endpoint_matrix.json");

interface LakeKeyDetail {
  key: string;
  tier: string;
}

interface MatrixRow {
  i: number;
  urlTemplate: string;
  status: string;
  decision: string;
  decisionReason: string;
  lakeKeys: LakeKeyDetail[];
}

interface MatrixDoc {
  templates: number;
  summary: Record<string, number>;
  decisionSummary: Record<string, number>;
  rows: MatrixRow[];
}

const doc: MatrixDoc = JSON.parse(readFileSync(snapshotPath, "utf-8"));

describe("step6 endpoint matrix parity", () => {
  it("snapshot is decision-complete: 93 templates, zero unexplained", () => {
    expect(doc.templates).toBe(93);
    expect(doc.rows.length).toBe(93);
    const counts: Record<string, number> = {};
    for (const row of doc.rows) {
      counts[row.decision] = (counts[row.decision] ?? 0) + 1;
      expect(row.decision).not.toBe("unexplained");
    }
    expect(counts).toEqual(doc.decisionSummary);
    expect(doc.decisionSummary.unexplained ?? 0).toBe(0);
  });

  it("every claimed lake key exists in the engine manifest + universe with the tier the decision implies", () => {
    const claimed = new Map<string, LakeKeyDetail>();
    for (const row of doc.rows) {
      for (const detail of row.lakeKeys) {
        const prev = claimed.get(detail.key);
        expect(
          prev === undefined || prev.tier === detail.tier,
          `row #${row.i} claims ${detail.key} tier ${detail.tier}; another row claimed ${prev?.tier}`
        ).toBe(true);
        claimed.set(detail.key, detail);
      }
    }
    expect(claimed.size).toBeGreaterThan(0);
    for (const [key, detail] of claimed) {
      expect(
        (SPORTYBET_STATS_UNIVERSE as readonly string[]).includes(key),
        `lake key ${key} missing from SPORTYBET_STATS_UNIVERSE`
      ).toBe(true);
      const manifestTier = ENGINE_STATS_CONSUMPTION[key];
      expect(manifestTier, `lake key ${key} missing from ENGINE_STATS_CONSUMPTION`).toBeDefined();
      expect(manifestTier).toBe(detail.tier);
      if (detail.tier === "none") {
        // The only tier-none keys the matrix may claim are the P8 SIR-token
        // capture shells — anything else means a dormant key got mislabeled.
        expect(["goalMinutes", "injuries"]).toContain(key);
      }
    }
  });

  it("consumed rows always carry lakeKeys; decided rows always carry a reason", () => {
    for (const row of doc.rows) {
      if (row.decision === "consumed") {
        expect(row.lakeKeys.length, `row #${row.i} consumed without lakeKeys`).toBeGreaterThan(0);
      }
      if (row.decision === "shell") {
        expect(row.decisionReason, `row #${row.i} shell without reason`).toContain("SIR-token");
      }
      if (
        row.decision === "deliberate-unused" ||
        row.decision === "acquisition" ||
        row.decision === "external-config"
      ) {
        expect(
          row.decisionReason.length,
          `row #${row.i} decided without a substantive reason`
        ).toBeGreaterThanOrEqual(30);
      }
    }
  });

  it("the slate source and odds feed are recorded as acquisition inputs", () => {
    const byUrl = new Map(doc.rows.map((r) => [r.urlTemplate, r]));
    const pc = [...byUrl.entries()].find(([url]) => url.includes("pcUpcomingEvents"));
    expect(pc).toBeDefined();
    expect(pc?.[1].decision).toBe("acquisition");
    const event = [...byUrl.entries()].find(
      ([url]) => url.includes("factsCenter/event") && !url.includes("banned")
    );
    expect(event).toBeDefined();
    expect(event?.[1].decision).toBe("acquisition");
  });
});
