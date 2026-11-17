/**
 * [v7 phase 4] The evidence-v1 layout in the TS runtime. Ships inert: the contract layout stays
 * ladder-v1 and nothing here changes unless a method file declares `slip_layout: "evidence-v1"`.
 * Covers the new EVIDENCE40 kind, the meta-maths gate, the leg ceiling, the caption names, the
 * guard's kind list, and one in-memory booking walk of an evidence-v1 method file.
 */
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { bindPick, mapMarket, resolveSelection } from "@oracle/booking";
import { describe, expect, it } from "vitest";
import {
  CAPTION_MAX_CHARS,
  CAPTION_SHORT_NAMES,
  EVIDENCE_V1_SHORT_NAMES,
  formatCompactSlipLines,
  formatDeliveryCaption,
} from "../src/deliveryCaption.js";
import {
  checkDirectiveContract,
  EVIDENCE_V1_SLIP_KINDS,
  LADDER_V1_SLIP_KINDS,
  SLIP_LAYOUTS,
} from "../src/directiveGuard.js";
import { loadBookingSafetyParams } from "../src/reprice.js";
import {
  bookingMaxPicks,
  bookingPriorityOf,
  derivedBaseOf,
  isEvidenceLayout,
  isTypeCapExempt,
  isV6Kind,
  type MethodFileLike,
  SLIP_KINDS_V6,
  SLIP_MAX_LEGS,
  SLIP_NAMES,
  slipCeiling,
  slipKeysOf,
  usesMetaSlipMaths,
} from "../src/slipPolicy.js";
import {
  bookDirectiveSlips,
  type DirectiveBookingDeps,
  ladderCaptionSlips,
  oddsAsAtOf,
} from "../src/top39Pipeline.js";
import { ladderMethod } from "./fixtures/ladderV1.js";

// biome-ignore lint/suspicious/noExplicitAny: loose fixture JSON
type Json = Record<string, any>;
const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const PARAMS = loadBookingSafetyParams(ROOT);

const LABELS: Record<string, string> = {
  EVIDENCE40: "Evidence Top 40",
  TOP39: "Top best 40 (price only)",
  GOALS_ONLY: "Goals",
  BTTS_GG: "BTTS/GG",
  RESULTS: "Defence & Results",
  CORNERS_OVER: "Corners & match stats",
  HALVES: "Halves",
  ODDS3: "3-odds",
  MORNING_KO: "Morning kickoffs",
  EVENING_KO: "Evening kickoffs",
  NONSENIOR: "Women's, youth & reserve",
  MULTISCORE: "Multiscore",
};
const SIZE: Record<string, number> = {
  EVIDENCE40: 40,
  TOP39: 40,
  ODDS3: 4,
  MULTISCORE: 10,
  NONSENIOR: 12,
};
const RUNGS: Record<string, number[]> = { EVIDENCE40: [10, 5], MULTISCORE: [3] };

/** An evidence-v1 method file built on the ladder fixture's records (every leg books Over 1.5). */
function evidenceMethod(): Json {
  const base = ladderMethod();
  const entry = (i: number): Json => ({
    eventId: `sr:match:${i}`,
    type_key: "Over/Under Over 1.5",
    odds: base.records[i - 1].pick.odds,
  });
  const maths = (legs: Json[]): Json => {
    const total = legs.reduce((a, l) => a * l.odds, 1);
    const pj = 0.74 ** legs.length;
    return {
      legs: legs.length,
      n_legs: legs.length,
      p_joint: pj,
      fair_joint: 0.7 ** legs.length,
      total_odds: total,
      avg_return: pj * total,
      maths_source: "engine-v7",
    };
  };
  const slips: Json = {};
  const meta: Json = {};
  const order: string[] = [];
  for (const k of EVIDENCE_V1_SLIP_KINDS) {
    const offset = k === "NONSENIOR" ? 20 : 0;
    const full = Array.from({ length: SIZE[k] ?? 20 }, (_, j) => entry(((j + offset) % 40) + 1));
    const booked = k !== "MULTISCORE";
    slips[k] = full;
    meta[k] = {
      label: LABELS[k],
      max_legs: k === "ODDS3" ? 5 : 40,
      ...maths(full),
      book_by_default: booked,
      booked,
    };
    if (booked) order.push(k);
    for (const n of RUNGS[k] ?? []) {
      const key = `${k}_TOP${n}`;
      slips[key] = full.slice(0, n);
      meta[key] = {
        label: `${LABELS[k]} (Top ${n})`,
        max_legs: n,
        ...maths(full.slice(0, n)),
        book_by_default: true,
        booked: true,
        derived_of: k,
        derived_rule: { first: n },
      };
      order.push(key);
    }
  }
  return {
    ...base,
    METHOD_VERSION: "2026-11-21.v7",
    method: { seven: true, slip_layout: "evidence-v1" },
    slip_layout: "evidence-v1",
    slip_order: order,
    slip_policy: { extra_kinds: ["EVIDENCE40", "MULTISCORE", "ODDS3", "NONSENIOR"] },
    slips,
    slips_meta: meta,
  };
}

function deps(method: Json): DirectiveBookingDeps {
  const live = (eventId: string): Json | null => {
    const rec = (method.records as Json[]).find((r) => r.eventId === eventId);
    if (!rec) return null;
    const b = rec.pick.book_as;
    return {
      eventId,
      gameId: eventId,
      estimateStartTime: Date.parse(rec.kickoff_utc),
      markets: [
        {
          id: "m1",
          name: b.market_name,
          desc: b.market_name,
          specifier: b.specifier,
          outcomes: [{ id: "o1", desc: b.selection_desc, odds: String(b.odds) }],
        },
      ],
    };
  };
  let n = 0;
  return {
    bookAccumulator: (async (picks: Json[]) => {
      n++;
      const bookedLegs: Json[] = [];
      let total = 1;
      for (const p of picks) {
        const data = live(p.eventId);
        const res = data ? (bindPick(data as never, p as never) as Json) : null;
        if (res?.ok) {
          bookedLegs.push(res.leg);
          total *= res.selection.odds;
        }
      }
      const code = bookedLegs.length ? `CODE${n}` : null;
      return { code, loadUrl: null, totalOdds: total, bookedLegs, unmatched: [], bookedAt: "" };
    }) as never,
    fetchEventData: (async (id: string) => ({ data: live(id), reason: null })) as never,
    mapMarket,
    resolveSelection,
    isBannedEventId: () => false,
    now: () => new Date("2026-11-20T05:50:00Z"), // before the fixture's kickoffs (2026-11-20 10:00+)
    log: () => {},
    clockMs: () => 0,
  };
}

describe("[v7 phase 4] evidence-v1 kinds and gates", () => {
  it("EVIDENCE40 is a v6 kind; the ladder-v1 kind list is untouched", () => {
    expect(isV6Kind("EVIDENCE40")).toBe(true);
    expect(isV6Kind("TOP39")).toBe(false);
    expect(SLIP_KINDS_V6).not.toContain("EVIDENCE40");
    expect(SLIP_NAMES.EVIDENCE40).toBe("Evidence Top 40");
    expect(isTypeCapExempt("EVIDENCE40", { marketType: "match_result" })).toBe(true);
  });
  it("derivedBaseOf resolves EVIDENCE40 rungs, with and without the method's meta", () => {
    expect(derivedBaseOf("EVIDENCE40_TOP10")).toBe("EVIDENCE40");
    expect(derivedBaseOf("EVIDENCE40_TOP5")).toBe("EVIDENCE40");
    const meta = { EVIDENCE40_TOP10: { derived_of: "EVIDENCE40" } };
    expect(derivedBaseOf("EVIDENCE40_TOP10", meta)).toBe("EVIDENCE40");
    expect(derivedBaseOf("EVIDENCE40")).toBeNull();
    expect(derivedBaseOf("TOP39_TOP3")).toBe("TOP39");
  });
  it("usesMetaSlipMaths accepts evidence-v1 and ladder-v1, never core-v1", () => {
    expect(usesMetaSlipMaths({ slip_layout: "evidence-v1" })).toBe(true);
    expect(usesMetaSlipMaths({ method: { slip_layout: "evidence-v1" } })).toBe(true);
    expect(usesMetaSlipMaths({ slip_layout: "ladder-v1" })).toBe(true);
    expect(usesMetaSlipMaths({ slip_layout: "core-v1" })).toBe(false);
    expect(usesMetaSlipMaths({})).toBe(false);
    expect(usesMetaSlipMaths({ slip_layout: "evidence-vX" })).toBe(false);
    expect(isEvidenceLayout({ slip_layout: "evidence-v1" })).toBe(true);
    expect(isEvidenceLayout({ slip_layout: "ladder-v1" })).toBe(false);
  });
  it("EVIDENCE40 may carry 40 legs (and never passes the 50-leg limit)", () => {
    expect(bookingMaxPicks("EVIDENCE40", 39)).toBe(40);
    expect(bookingMaxPicks("EVIDENCE40", 39, 40)).toBe(40);
    expect(bookingMaxPicks("EVIDENCE40", 39, 10)).toBe(40);
    expect(bookingMaxPicks("EVIDENCE40", 60)).toBe(60);
    expect(bookingMaxPicks("EVIDENCE40", 39, 99)).toBe(50);
    // the ladder-v1 pin: v6 kinds have no SLIP_MAX_LEGS entry; the ceiling comes from meta
    expect(Object.hasOwn(SLIP_MAX_LEGS, "EVIDENCE40")).toBe(false);
    expect(slipCeiling("EVIDENCE40", { max_legs: 40 })).toBe(40);
    expect(slipCeiling("EVIDENCE40", { max_legs: 10 })).toBe(10);
  });
});

describe("[v7 phase 4] directive guard accepts the evidence-v1 kind list", () => {
  const real = JSON.parse(readFileSync(join(ROOT, "contract", "method_params.json"), "utf8"));
  it("lists the twelve kinds in order; PATTERN40 and LOTTERY are not in it", () => {
    expect([...EVIDENCE_V1_SLIP_KINDS]).toEqual([
      "EVIDENCE40",
      "TOP39",
      "GOALS_ONLY",
      "BTTS_GG",
      "RESULTS",
      "CORNERS_OVER",
      "HALVES",
      "ODDS3",
      "MORNING_KO",
      "EVENING_KO",
      "NONSENIOR",
      "MULTISCORE",
    ]);
    expect(EVIDENCE_V1_SLIP_KINDS).not.toContain("PATTERN40");
    expect(EVIDENCE_V1_SLIP_KINDS).not.toContain("LOTTERY");
    expect(SLIP_LAYOUTS).toContain("evidence-v1");
  });
  it("accepts a contract carrying the evidence-v1 list or layout; rejects a wrong list", () => {
    expect(checkDirectiveContract(real)).toEqual([]);
    const withEvidence = {
      ...real,
      slips: {
        ...real.slips,
        layout: "evidence-v1",
        kinds_by_layout: {
          "core-v1": real.slips.kinds,
          "ladder-v1": [...LADDER_V1_SLIP_KINDS],
          "evidence-v1": [...EVIDENCE_V1_SLIP_KINDS],
        },
      },
    };
    expect(checkDirectiveContract(withEvidence)).toEqual([]);
    const bad = {
      ...withEvidence,
      slips: {
        ...withEvidence.slips,
        kinds_by_layout: {
          ...withEvidence.slips.kinds_by_layout,
          "evidence-v1": [...EVIDENCE_V1_SLIP_KINDS, "PATTERN40"],
        },
      },
    };
    expect(checkDirectiveContract(bad).join(" ")).toMatch(/kinds_by_layout\["evidence-v1"\]/);
  });
});

describe("[v7 phase 4] evidence-v1 slip walk, booking and caption", () => {
  const m = evidenceMethod();
  const order = m.slip_order as string[];
  it("walk = slip_order, EVIDENCE40 first with its two rungs; Multiscore full shown, not booked", () => {
    const keys = slipKeysOf(m);
    expect(keys).toEqual(order);
    expect(keys.slice(0, 4)).toEqual([
      "EVIDENCE40",
      "EVIDENCE40_TOP10",
      "EVIDENCE40_TOP5",
      "TOP39",
    ]);
    expect(keys).not.toContain("MULTISCORE");
    expect(keys).toContain("MULTISCORE_TOP3");
    for (const k of ["PATTERN40", "LOTTERY", "ELITE_BANKERS", "RANDOM_25", "LOWCONF"])
      expect(keys).not.toContain(k);
    const pri = bookingPriorityOf(order, m.slips_meta);
    expect(pri.indexOf("EVIDENCE40_TOP10")).toBeGreaterThan(pri.indexOf("NONSENIOR"));
    expect(pri.at(-1)).toBe("MULTISCORE_TOP3");
  });
  it("books every key with the engine's maths; the full Evidence slip carries 40 legs", async () => {
    const out = await bookDirectiveSlips({
      method: m as MethodFileLike,
      verify: null,
      params: PARAMS,
      deps: deps(m),
      allowUnder: true,
      budgetMs: 1e9,
    });
    expect(out.tickets.map((t) => t.kind)).toEqual(order);
    expect(out.tickets.filter((t) => !t.code).map((t) => `${t.kind}: ${t.error}`)).toEqual([]);
    expect(out.tickets.find((t) => t.kind === "EVIDENCE40")?.legCount).toBe(40);
    expect(out.tickets.find((t) => t.kind === "EVIDENCE40_TOP10")?.legCount).toBe(10);
    expect(out.tickets.find((t) => t.kind === "EVIDENCE40_TOP5")?.legCount).toBe(5);
    expect(out.tickets.find((t) => t.kind === "TOP39")?.legCount).toBe(40);
    expect(out.tickets.find((t) => t.kind === "ODDS3")?.hitProbModel).toBeCloseTo(0.74 ** 4, 12);
  });
  it("the caption names Evidence Top 40 and the price-only reference, within 1,024 characters", () => {
    expect(CAPTION_SHORT_NAMES.EVIDENCE40).toBe("Evidence Top 40");
    expect(EVIDENCE_V1_SHORT_NAMES.TOP39).toBe("Top 40 (price only)");
    const tickets = order.map((k, i) => ({
      kind: k,
      label: `${m.slips_meta[k].label} (${m.slips[k].length})`,
      code: `C${String(i).padStart(4, "0")}X`,
      loadUrl: null,
      totalOdds: 1234.56,
      legCount: m.slips[k].length,
    }));
    const rows = ladderCaptionSlips(order, tickets, []);
    const lines = formatCompactSlipLines(rows, order, EVIDENCE_V1_SHORT_NAMES);
    expect(lines).toHaveLength(12); // one line per base: the 12 evidence-v1 kinds
    expect(lines[0]).toBe("🧭 Evidence Top 40: C0000X @1235 | T10 C0001X T5 C0002X");
    expect(lines[1]).toMatch(/^🎟 Top 40 \(price only\): C0003X /);
    expect(lines.find((l) => l.includes("Corners & match stats"))).toBeTruthy();
    // without overrides (ladder-v1) the old short names stand
    expect(formatCompactSlipLines(rows, order)[1]).toMatch(/^🎟 Top 40: /);
    const text = formatDeliveryCaption({
      date: "2026-11-21",
      picks: 40,
      maxPicks: 40,
      valueCount: 30,
      bankerCount: 0,
      pivotCount: 0,
      slips: rows,
      bestValue: null,
      dataHealth: "xg 30/40 · goals 40/40",
      coverageAlerts: 0,
      verifierStatus: "ALL CHECKS PASS",
      layout: "evidence-v1",
      slipOrder: order,
      oddsAsAt: oddsAsAtOf(m),
    });
    expect(text.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    expect(text).toContain("🧭 Evidence Top 40:");
    expect(text).toContain("Top 40 (price only)");
    expect(text).toContain("Odds as at 05:49 UTC");
    for (const t of tickets) expect(text).toContain(t.code);
  });
});
