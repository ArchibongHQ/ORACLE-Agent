/** [2026-10-14 E11-panels] G2 group re-derivation over the frozen corpus.
 *
 *  WHAT THIS PROVES: every captured book line in the frozen `evid/` corpus maps
 *  to exactly one divergence group through the PRODUCTION classifiers
 *  (`leagueFamily` / `marketClass`), deterministically, and the assignments
 *  match the frozen contract (`fixtures/divergence_groups.json`) that the
 *  Python twin (`tools/oracle_engine/test_divergence_groups_corpus.py`)
 *  recomputes independently. A TS/Python disagreement is a bug in one of them.
 *
 *  SCOPE (honest): the corpus carries book prices + outcomes, NOT model fairs,
 *  so this re-derives the GROUPING (class x family x label) — the
 *  probability-dependent half (edges, blind spots) stays with live + synthetic
 *  coverage. marketType is absent from the corpus, so the label-driven half of
 *  `marketClass` is what gets exercised here; the token-driven half is pinned
 *  by `episode1ReportPanels.test.ts` on live-shaped rows.
 *
 *  REGENERATE the contract only from the TS side, and read the diff first:
 *  see the header of `divergence_groups.json`.
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { leagueFamily, marketClass } from "../src/marketsV3/divergenceReport.js";
import { loadEvidCorpus } from "./analysis/loadEvidCorpus.js";

const HERE = dirname(fileURLToPath(import.meta.url));

export interface CorpusGroupLine {
  fixtureId: string;
  market: string;
  league: string;
  marketClass: string;
  leagueFamily: string;
  label: string;
}

export function deriveCorpusGroups(): CorpusGroupLine[] {
  const corpus = loadEvidCorpus();
  const byId = new Map(corpus.index.map((r) => [r.id, r.league ?? ""]));
  return [...corpus.prices, ...corpus.ownerPrices].map((p) => {
    const league = byId.get(p.fixtureId) ?? "";
    const label = (p.market ?? "").trim();
    return {
      fixtureId: p.fixtureId,
      market: p.market,
      league,
      marketClass: marketClass("", p.market),
      leagueFamily: leagueFamily(league),
      label,
    };
  });
}

const lines = deriveCorpusGroups();
const contract = JSON.parse(
  readFileSync(join(HERE, "fixtures", "divergence_groups.json"), "utf8")
) as { lines: CorpusGroupLine[] };

describe("[E11-panels] G2 groups re-derived from the frozen corpus", () => {
  it("corpus is frozen (drift/missing fail loudly, never skip)", () => {
    const corpus = loadEvidCorpus();
    expect(corpus.drift).toEqual([]);
    expect(corpus.missing).toEqual([]);
  });

  it("every captured line lands in exactly one non-empty group", () => {
    expect(lines.length).toBeGreaterThan(0);
    for (const l of lines) {
      expect(l.marketClass, `empty class: ${l.fixtureId} ${l.market}`).not.toBe("");
      expect(l.leagueFamily, `empty family: ${l.fixtureId} ${l.market}`).not.toBe("");
      expect(l.label, `empty label: ${l.fixtureId}`).not.toBe("");
    }
    const keys = lines.map((l) => `${l.marketClass}|${l.leagueFamily}|${l.label}`);
    expect(new Set(keys).size).toBeLessThanOrEqual(lines.length);
  });

  it("derivation is deterministic", () => {
    expect(deriveCorpusGroups()).toEqual(lines);
  });

  it("holds the frozen shape (1511 lines / 468 groups)", () => {
    expect(lines.length).toBe(1511);
    expect(new Set(lines.map((l) => `${l.marketClass}|${l.leagueFamily}|${l.label}`)).size).toBe(
      468
    );
  });

  it("spot-checks: Corners, DC, AH, BTTS, Other land where the labels say", () => {
    const corner = lines.find((l) => l.market === "Corners");
    expect(corner?.marketClass).toBe("Corners");
    const dc = lines.find((l) => l.market === "Double Chance");
    expect(dc?.marketClass).toBe("DC");
    expect(lines.some((l) => l.marketClass === "AH")).toBe(true);
    expect(lines.some((l) => l.marketClass === "BTTS")).toBe(true);
    expect(lines.some((l) => l.marketClass === "Total O/U")).toBe(true);
    // "Excluded Number of Goals" is not a priced family — Other, never guessed.
    const exotic = lines.find((l) => l.market === "Excluded Number of Goals");
    expect(exotic?.marketClass).toBe("Other");
  });

  it("matches the frozen contract the Python twin recomputes", () => {
    expect(contract.lines).toEqual(lines);
  });
});
