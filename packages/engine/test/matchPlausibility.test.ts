/** [E1 — 2026-09-27] Regression tests for the ingestion plausibility gate
 *  (marketsV3/matchPlausibility.ts).
 *
 *  Locks the behaviours the whole E1/E1b change rests on:
 *    1. impossible boxes (the audit's 19/25/41-total signatures) are excluded
 *       under "on" and reported in the ledger;
 *    2. "off" and "shadow" are INERT — they never change the numbers the engine
 *       consumes, so either mode is a safe rollback;
 *    3. the soft band (>= 8) is reported but NOT enforced until ORACLE_MD_SOFT=on;
 *    4. HT/FT order violations and malformed boxes are caught;
 *    5. R4 backfills absent HT splits, never overwriting a scraped value and
 *       never producing a box that violates R2;
 *    6. R5 clusters only impossibility-class rows across >= 3 fixtures (a lone
 *       freak result is never reported as feed corruption).
 *
 *  Every fixture below uses real shapes observed in the 2026-09-27 sidecar.
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import {
  backfillHalfSplits,
  detectFeedCorruptionClusters,
  formatMdLedgerRow,
  MD_HARD_MAX_ENV,
  MD_SCREEN_ENV,
  MD_SOFT_ENV,
  type MdScreenConfig,
  parseMdScreenMode,
  resolveMdScreenConfig,
  screenMatchDetails,
} from "../src/marketsV3/matchPlausibility.js";

const ON: MdScreenConfig = {
  mode: "on",
  hardMaxTotal: 12,
  softMaxTotal: 8,
  softEnforce: false,
};
const SHADOW: MdScreenConfig = { ...ON, mode: "shadow" };
const OFF: MdScreenConfig = { ...ON, mode: "off" };

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("[E1] mode parsing", () => {
  it("accepts the three legal modes and rejects everything else to the default", () => {
    expect(parseMdScreenMode("on", "shadow")).toBe("on");
    expect(parseMdScreenMode("SHADOW", "on")).toBe("shadow");
    expect(parseMdScreenMode(" off ", "on")).toBe("off");
    // Unrecognised or absent => the caller's default, never a silent "on".
    expect(parseMdScreenMode("live", "shadow")).toBe("shadow");
    expect(parseMdScreenMode(undefined, "shadow")).toBe("shadow");
    expect(parseMdScreenMode("", "shadow")).toBe("shadow");
  });

  it("defaults to ENFORCED (owner decision 2026-09-27) and keeps the soft band report-only", () => {
    const cfg = resolveMdScreenConfig();
    expect(cfg.mode).toBe("on");
    expect(cfg.hardMaxTotal).toBe(12);
    expect(cfg.softMaxTotal).toBe(8);
    expect(cfg.softEnforce).toBe(false);
  });

  it("honours env overrides and clamps an out-of-range one back to the frozen default", () => {
    vi.stubEnv(MD_SCREEN_ENV, "shadow");
    vi.stubEnv(MD_HARD_MAX_ENV, "15");
    vi.stubEnv(MD_SOFT_ENV, "on");
    const cfg = resolveMdScreenConfig();
    expect(cfg.mode).toBe("shadow");
    expect(cfg.hardMaxTotal).toBe(15);
    expect(cfg.softEnforce).toBe(true);

    vi.stubEnv(MD_HARD_MAX_ENV, "999");
    expect(resolveMdScreenConfig().hardMaxTotal).toBe(12);
  });
});

describe("[E1] the impossible-box screen", () => {
  it("excludes the audit's 41-goal artifact and records it verbatim", () => {
    const r = screenMatchDetails(
      {
        home: [
          { venue: "home", gf: 20, ga: 21, htGf: 3, htGa: 2, date: "2026-08-23" },
          { venue: "home", gf: 2, ga: 1, htGf: 1, htGa: 0, date: "2026-09-06" },
        ],
        away: [{ venue: "away", gf: 22, ga: 1, htGf: 5, htGa: 0, date: "2026-08-23" }],
      },
      ON
    );
    expect(r.summary.excluded).toBe(2);
    expect(r.summary.homeKept).toBe(1);
    expect(r.summary.awayKept).toBe(0);
    expect(r.summary.rules).toEqual(["MD-TOTAL-HARD"]);
    expect(r.summary.ledger.map((l) => l.rule)).toEqual(["MD-TOTAL-HARD", "MD-TOTAL-HARD"]);
    const first = r.summary.ledger[0];
    expect(first).toMatchObject({
      side: "home",
      index: 0,
      gf: 20,
      ga: 21,
      date: "2026-08-23",
      excluded: true,
    });
    // The kept box is untouched, verbatim.
    expect(r.home[0]).toMatchObject({ gf: 2, ga: 1, htGf: 1, htGa: 0 });
    // R7 — a side that lost every box is flagged so the report can say so.
    expect(r.summary.allLost).toBe(true);
  });

  it("is INERT in shadow mode (report-only) and in off mode (byte-identical)", () => {
    const input = {
      home: [{ venue: "home" as const, gf: 20, ga: 21, htGf: 3, htGa: 2, date: "2026-08-23" }],
      away: [{ venue: "away" as const, gf: 1, ga: 1, htGf: 0, htGa: 1, date: "2026-09-06" }],
    };
    const shadow = screenMatchDetails(input, SHADOW);
    // Shadow reports the box but keeps it, with its real numbers.
    expect(shadow.summary.excluded).toBe(0);
    expect(shadow.summary.flaggedOnly).toBe(1);
    expect(shadow.home).toHaveLength(1);
    expect(shadow.home[0]).toMatchObject({ gf: 20, ga: 21 });

    const off = screenMatchDetails(input, OFF);
    expect(off.home).toHaveLength(1);
    expect(off.summary.ledger).toEqual([]);
    expect(off.summary.rules).toEqual([]);
    // off must equal the pre-E1 adapter's verbatim mapping.
    expect(off.home[0]).toEqual({
      venue: "home",
      gf: 20,
      ga: 21,
      htGf: 3,
      htGa: 2,
      date: "2026-08-23",
    });
  });

  it("does not enforce the >=8 soft band until the soft flag is promoted", () => {
    const input = {
      home: [{ venue: "home" as const, gf: 5, ga: 4, htGf: 2, htGa: 3, date: "2026-09-09" }],
    };
    const soft = screenMatchDetails(input, ON);
    expect(soft.summary.rules).toEqual(["MD-TOTAL-SOFT"]);
    expect(soft.summary.excluded).toBe(0);
    expect(soft.summary.flaggedOnly).toBe(1);
    expect(soft.summary.reportedOnly).toEqual(["MD-TOTAL-SOFT"]);
    expect(soft.home).toHaveLength(1);

    const promoted = screenMatchDetails(input, { ...ON, softEnforce: true });
    expect(promoted.summary.excluded).toBe(1);
    expect(promoted.summary.homeKept).toBe(0);
  });

  it("catches HT/FT order violations and malformed boxes, first rule winning", () => {
    const r = screenMatchDetails(
      {
        home: [
          { gf: 1, ga: 0, htGf: 3, htGa: 0, date: "2026-09-01" }, // HT > FT
          { gf: -1, ga: 2, htGf: 0, htGa: 1, date: "2026-09-02" }, // negative
          { gf: "x", ga: 2, date: "2026-09-03" }, // unparseable
          { gf: 2, ga: 1, htGf: 1, htGa: 1, date: "2026-09-04" }, // clean
        ],
      },
      ON
    );
    expect(r.summary.excluded).toBe(3);
    expect(r.summary.homeKept).toBe(1);
    expect(r.summary.rules).toEqual(["MD-SHAPE", "MD-HT-ORDER"]);
    expect(r.home[0]).toMatchObject({ gf: 2, ga: 1 });
  });

  it("formats a ledger row with the verbatim numbers and the enforce state", () => {
    const r = screenMatchDetails(
      { home: [{ gf: 20, ga: 21, htGf: 3, htGa: 2, date: "2026-08-23" }] },
      ON
    );
    const line = formatMdLedgerRow(r.summary.ledger[0]);
    expect(line).toContain("home[0] 20-21");
    expect(line).toContain("2026-08-23");
    expect(line).toContain("MD-TOTAL-HARD");
    expect(line).toContain("EXCLUDED");
  });

  it("never throws on absent or malformed input", () => {
    expect(screenMatchDetails(null, ON).summary.excluded).toBe(0);
    expect(screenMatchDetails(undefined, ON).home).toEqual([]);
    expect(screenMatchDetails({ home: null, away: undefined }, ON).summary.homeScraped).toBe(0);
  });

  it("distinguishes an ABSENT cell from an invalid one (the V-1 parity incident)", () => {
    // The runtime harness fixtures carry gf without ga. That is a partial box,
    // NOT a corrupt one: excluding it silently killed the SH-goals indicator and
    // made the engine's count (9) disagree with V-1's re-derivation (8).
    const r = screenMatchDetails(
      {
        home: [
          { gf: 3, htGf: 1 },
          { gf: 2, htGf: 1 },
          { gf: 4, htGf: 2 },
        ],
        away: [{ gf: 1, htGf: 1 }],
      },
      ON
    );
    expect(r.summary.excluded).toBe(0);
    expect(r.summary.homeKept).toBe(3);
    expect(r.summary.awayKept).toBe(1);
    expect(r.summary.rules).toEqual(["MD-NULL"]);
    expect(r.summary.reportedOnly).toEqual(["MD-NULL"]);
    // The box keeps the pre-E1 `?? 0` semantics for the absent cell.
    expect(r.home[0]).toMatchObject({ gf: 3, ga: 0, htGf: 1 });
    // ...and an MD-NULL row can never be reported as a corrupt feed.
    const clusters = detectFeedCorruptionClusters(
      [
        { key: "A|B", league: "L", ledger: [] },
        { key: "C|D", league: "L", ledger: [] },
        { key: "E|F", league: "L", ledger: [] },
      ],
      3
    );
    expect(clusters).toEqual([]);
  });
});

describe("[E1] R4 — HT-split backfill", () => {
  it("infers an absent HT split from the fixture's own pooled share", () => {
    const r = backfillHalfSplits([
      { venue: "home", gf: 2, ga: 1, htGf: 1, htGa: 0 },
      { venue: "home", gf: 1, ga: 1, htGf: null, htGa: null },
    ]);
    // Pooled observed share = 1/5 = 0.2, clamped up to the 0.35 floor.
    expect(r.share).toBe(0.35);
    expect(r.inferred).toBe(1);
    expect(r.boxes[1]).toMatchObject({ htGf: 0, htGa: 0, htInferred: true });
    // The scraped box is untouched (and not tagged).
    expect(r.boxes[0].htInferred).toBeUndefined();
  });

  it("falls back to the engine's own half-share default when no HT exists at all", () => {
    const r = backfillHalfSplits([{ venue: "home", gf: 2, ga: 2, htGf: null, htGa: null }]);
    expect(r.share).toBe(0.44);
    expect(r.boxes[0]).toMatchObject({ htGf: 1, htGa: 1, htInferred: true });
  });

  it("clamps the share into [0.35, 0.62] and can never produce an R2 violation", () => {
    const hi = backfillHalfSplits([{ venue: "home", gf: 10, ga: 0, htGf: null, htGa: null }], 0.9);
    expect(hi.share).toBe(0.62);
    expect(hi.boxes[0].htGf).toBeLessThanOrEqual(10);
    expect(hi.boxes[0].htGa).toBeLessThanOrEqual(0);

    const lo = backfillHalfSplits([{ venue: "home", gf: 3, ga: 3, htGf: null, htGa: null }], 0.1);
    expect(lo.share).toBe(0.35);
    expect(lo.boxes[0].htGf).toBe(1);
  });

  it("keeps an already-scraped htGf when only htGa is missing", () => {
    const r = backfillHalfSplits([{ venue: "home", gf: 3, ga: 2, htGf: 2, htGa: null }], 0.5);
    expect(r.boxes[0]).toMatchObject({ htGf: 2, htInferred: true });
    expect(r.boxes[0].htGa).toBe(1);
  });

  it("marks per-field HT provenance so half-time evidence can never be faked", () => {
    // The anti-fabrication contract: a consumer deriving half-time EVIDENCE from
    // htGf (SH goals = gf − htGf; 1H share = htGf/gf) requires
    // htGfInferred !== true. Provenance is PER FIELD because only the side's own
    // htGf carries that evidence — an absent htGa does not invalidate it.
    const r = screenMatchDetails(
      {
        home: [
          { gf: 2, ga: 1, htGf: 1, htGa: 0 }, // fully observed
          { gf: 4, ga: 2 }, // fully absent -> both cells inferred
          { gf: 3, ga: 1, htGf: 2 }, // real htGf, absent htGa
        ],
      },
      ON
    );
    expect(r.home[0].htInferred).toBeUndefined();
    expect(r.home[1].htGfInferred).toBe(true);
    expect(r.home[1].htGaInferred).toBe(true);
    // REAL htGf survives as evidence; only htGa is flagged.
    expect(r.home[2].htGf).toBe(2);
    expect(r.home[2].htGfInferred).toBeUndefined();
    expect(r.home[2].htGaInferred).toBe(true);
    expect(r.summary.htInferred).toBe(2);
  });
});

describe("[E1b] R5 — feed-corruption census", () => {
  const row = (gf: number, ga: number, date: string) => ({
    side: "home" as const,
    index: 0,
    gf,
    ga,
    htGf: null,
    htGa: null,
    date,
    rule: "MD-TOTAL-HARD" as const,
    detail: "",
    excluded: true,
  });

  it("clusters a shape repeated across >= 3 fixtures on one league+date", () => {
    const clusters = detectFeedCorruptionClusters(
      [
        { key: "A|B", league: "Tercera Federacion", ledger: [row(20, 21, "2026-08-23")] },
        { key: "C|D", league: "Tercera Federacion", ledger: [row(20, 21, "2026-08-23")] },
        { key: "E|F", league: "Tercera Federacion", ledger: [row(20, 21, "2026-08-23")] },
      ],
      3
    );
    // Two scopes are reported for the same evidence: the narrow league+date one
    // and the cross-slate date one.
    expect(clusters).toHaveLength(2);
    const narrow = clusters.find((c) => c.scope === "league-date");
    expect(narrow).toMatchObject({
      league: "Tercera Federacion",
      date: "2026-08-23",
      modalShape: "20-21",
      fixtures: 3,
      modalTotal: 41,
    });
    expect(narrow.samples).toEqual(["A|B", "C|D", "E|F"]);
    expect(clusters.find((c) => c.scope === "date")).toMatchObject({
      league: null,
      date: "2026-08-23",
      fixtures: 3,
    });
  });

  it("clusters on the DATE when shapes differ — the live-data signature", () => {
    // The 2026-09-27 slate had 22 excluded boxes with DIFFERENT shapes
    // (7-8, 8-7, 10-9, 13-12, 20-21) recurring on the same dates. An
    // identical-shape key found zero clusters on that data, so the date (not the
    // shape) must be the key.
    const clusters = detectFeedCorruptionClusters(
      [
        { key: "A|B", league: "Serie D, Group F", ledger: [row(8, 7, "2026-08-30")] },
        { key: "C|D", league: "Serie D, Group A", ledger: [row(7, 8, "2026-08-30")] },
        { key: "E|F", league: "Serie D, Group E", ledger: [row(7, 8, "2026-08-30")] },
      ],
      3
    );
    // Only the date-scope cluster fires (each league has a single fixture).
    expect(clusters).toHaveLength(1);
    expect(clusters[0]).toMatchObject({
      scope: "date",
      league: null,
      date: "2026-08-30",
      fixtures: 3,
      modalShape: "7-8",
      modalTotal: 15,
    });
  });

  it("never over-claims: 2 fixtures is a coincidence, not a feed bug", () => {
    const clusters = detectFeedCorruptionClusters(
      [
        { key: "A|B", league: "Serie D", ledger: [row(12, 0, "2026-09-09")] },
        { key: "C|D", league: "Serie D", ledger: [row(12, 0, "2026-09-09")] },
      ],
      3
    );
    expect(clusters).toEqual([]);
  });

  it("excludes the soft band and undated rows from the census entirely", () => {
    const soft = { ...row(5, 4, "2026-09-09"), rule: "MD-TOTAL-SOFT" as const };
    const clusters = detectFeedCorruptionClusters(
      [
        { key: "A|B", league: "L", ledger: [soft] },
        { key: "C|D", league: "L", ledger: [soft] },
        { key: "E|F", league: "L", ledger: [soft] },
      ],
      3
    );
    expect(clusters).toEqual([]);
  });
});
