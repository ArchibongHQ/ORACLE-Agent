/**
 * [stats-v1] The stats-v1 layout in the TS runtime (live since 2026-11-22, owner). Covers the thirteen
 * stats kinds (Stats Best + one slip per statistical story), the meta-maths gate, the 40-leg ceiling, the
 * guard's kind list, one in-memory booking walk and the caption, including a day where most stories are empty.
 */
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { bindPick, mapMarket, resolveSelection } from "@oracle/booking";
import { describe, expect, it } from "vitest";
import {
  CAPTION_MAX_CHARS,
  CAPTION_SHORT_NAMES,
  formatCompactSlipLines,
  formatDeliveryCaption,
  STATS_V1_SHORT_NAMES,
} from "../src/deliveryCaption.js";
import {
  checkDirectiveContract,
  SLIP_LAYOUTS,
  STATS_V1_SLIP_KINDS,
} from "../src/directiveGuard.js";
import { loadBookingSafetyParams } from "../src/reprice.js";
import {
  bookingMaxPicks,
  derivedBaseOf,
  isEvidenceLayout,
  isStatsLayout,
  isTypeCapExempt,
  isV6Kind,
  type MethodFileLike,
  SLIP_KINDS_STATS,
  SLIP_NAMES,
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
const CONTRACT = JSON.parse(readFileSync(join(ROOT, "contract", "method_params.json"), "utf8"));

/** Legs per base slip on the test day: five stories picked, seven empty (never padded). */
const SIZE: Record<string, number> = {
  STATS_BEST: 40,
  STATS_GOALS: 14,
  STATS_BTTS: 8,
  STATS_TEAM_GOALS: 9,
  STATS_RESULT_HANDICAP: 6,
  STATS_CORNERS: 3,
  MORNING_KO: 20,
  EVENING_KO: 20,
  TOP39: 40,
};

/** A stats-v1 method file built on the ladder fixture's records (every leg books Over 1.5). */
function statsMethod(): Json {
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
      p_joint: legs.length ? pj : null,
      fair_joint: legs.length ? 0.7 ** legs.length : null,
      total_odds: legs.length ? total : null,
      avg_return: legs.length ? pj * total : null,
      maths_source: "engine-v6",
    };
  };
  const labels = CONTRACT.slips.stats.labels as Record<string, string>;
  const slips: Json = {};
  const meta: Json = {};
  const order: string[] = [];
  for (const k of STATS_V1_SLIP_KINDS) {
    const full = Array.from({ length: SIZE[k] ?? 0 }, (_, j) => entry((j % 40) + 1));
    const booked = k !== "TOP39";
    slips[k] = full;
    meta[k] = {
      label: labels[k],
      max_legs: 40,
      ...maths(full),
      reason: full.length ? null : `${k}: no fixture picked this story today`,
      book_by_default: booked,
      booked,
    };
    if (booked) order.push(k);
    if (k === "STATS_BEST")
      for (const n of [5, 10]) {
        const key = `${k}_TOP${n}`;
        slips[key] = full.slice(0, n);
        meta[key] = {
          label: `${labels[k]} (Top ${n})`,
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
    METHOD_VERSION: "2026-11-22.stats",
    method: { seven: true, slip_layout: "stats-v1" },
    slip_layout: "stats-v1",
    slip_order: order,
    slip_policy: { extra_kinds: [...SLIP_KINDS_STATS, "NONSENIOR"] }, // as the engine writes it (STATS_EXTRA_KINDS)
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
    now: () => new Date("2026-11-20T05:50:00Z"),
    log: () => {},
    clockMs: () => 0,
  };
}

describe("[stats-v1] kinds and gates", () => {
  it("the nineteen stats kinds (13 + 3 ladders: Over 1.5, Over 2.5, Either team to win a half + 3 standing) are v6 kinds with names and a 40-leg ceiling", () => {
    expect(SLIP_KINDS_STATS).toHaveLength(19);
    for (const k of SLIP_KINDS_STATS) {
      expect(isV6Kind(k)).toBe(true);
      expect(SLIP_NAMES[k]).toBe(CONTRACT.slips.stats.labels[k]);
      expect(CAPTION_SHORT_NAMES[k]).toBeTruthy();
      expect(bookingMaxPicks(k, 39, 40)).toBe(40);
      expect(bookingMaxPicks(k, 39, 99)).toBe(50);
      expect(isTypeCapExempt(k, { marketType: "ou_15", marketId: "ou_15" })).toBe(true);
    }
  });
  it("Stats Best rungs resolve to their base with and without meta", () => {
    expect(derivedBaseOf("STATS_BEST_TOP10")).toBe("STATS_BEST");
    expect(
      derivedBaseOf("STATS_BEST_TOP5", { STATS_BEST_TOP5: { derived_of: "STATS_BEST" } })
    ).toBe("STATS_BEST");
  });
  it("stats-v1 uses the engine's slip maths and is not the evidence layout", () => {
    const f = { slip_layout: "stats-v1" };
    expect(usesMetaSlipMaths(f)).toBe(true);
    expect(isStatsLayout(f)).toBe(true);
    expect(isStatsLayout({ method: { slip_layout: "stats-v2" } })).toBe(true);
    expect(isEvidenceLayout(f)).toBe(false);
    expect(isStatsLayout({ slip_layout: "evidence-v1" })).toBe(false);
  });
});

describe("[stats-v1] directive guard", () => {
  it("the live contract is stats-v1 with the twenty-three kinds, TOP39 last", () => {
    expect(SLIP_LAYOUTS).toContain("stats-v1");
    expect(CONTRACT.slips.layout).toBe("stats-v1");
    expect(CONTRACT.slips.kinds_by_layout["stats-v1"]).toEqual([...STATS_V1_SLIP_KINDS]);
    expect(STATS_V1_SLIP_KINDS).toHaveLength(23);
    // owner 2026-11-30: women's, youth & reserve picks book on their own slip, up to 50 legs
    expect(STATS_V1_SLIP_KINDS).toContain("NONSENIOR");
    expect(CONTRACT.slips.booked.NONSENIOR).toBe(true);
    expect(CONTRACT.slips.stats.labels.NONSENIOR).toBe(SLIP_NAMES.NONSENIOR);
    expect(CONTRACT.slips.stats.nonsenior_max).toBe(50);
    expect(isV6Kind("NONSENIOR")).toBe(true);
    expect(bookingMaxPicks("NONSENIOR", 39, 50)).toBe(50);
    // fix plan issue 13 + owner 2026-11-29: the goals-ladder and standing kinds are in every kind list (contract,
    // guard, policy, caption) and booked
    for (const k of [
      "LADDER_OVER15",
      "LADDER_OVER25",
      "LADDER_WEH",
      "STATS_TOP20",
      "STATS_ODDS100",
      "STATS_ODDS1000",
    ]) {
      expect(CONTRACT.slips.booked[k]).toBe(true);
      expect(STATS_V1_SLIP_KINDS).toContain(k);
      expect(SLIP_KINDS_STATS as readonly string[]).toContain(k);
      expect(CONTRACT.slips.stats.labels[k]).toBe(SLIP_NAMES[k as keyof typeof SLIP_NAMES]);
      expect(CAPTION_SHORT_NAMES[k as keyof typeof CAPTION_SHORT_NAMES]).toBeTruthy();
    }
    expect(CONTRACT.slips.stats.ladder_max).toBe(20);
    expect(STATS_V1_SLIP_KINDS.at(-1)).toBe("TOP39");
    expect(checkDirectiveContract(CONTRACT)).toEqual([]);
  });
  it("rejects a wrong stats-v1 kind list", () => {
    const bad = {
      ...CONTRACT,
      slips: {
        ...CONTRACT.slips,
        kinds_by_layout: {
          ...CONTRACT.slips.kinds_by_layout,
          "stats-v1": [...STATS_V1_SLIP_KINDS, "EVIDENCE40"],
        },
      },
    };
    expect(checkDirectiveContract(bad).join(" ")).toMatch(/kinds_by_layout\["stats-v1"\]/);
  });
});

describe("[stats-v1] slip walk, booking and caption", () => {
  const m = statsMethod();
  const order = m.slip_order as string[];
  it("walk = slip_order, Stats Best first with its rungs; TOP39 built but never walked", () => {
    const keys = slipKeysOf(m);
    expect(keys).toEqual(order);
    expect(keys.slice(0, 3)).toEqual(["STATS_BEST", "STATS_BEST_TOP5", "STATS_BEST_TOP10"]);
    expect(keys).not.toContain("TOP39");
  });
  it("books every key with legs; Stats Best carries 40 legs", async () => {
    const out = await bookDirectiveSlips({
      method: m as MethodFileLike,
      verify: null,
      params: PARAMS,
      deps: deps(m),
      allowUnder: true,
      budgetMs: 1e9,
    });
    // an empty story slip (never padded) gets no ticket at all
    const withLegs = order.filter((k) => m.slips[k].length > 0);
    expect(out.tickets.map((t) => t.kind)).toEqual(withLegs);
    expect(
      out.tickets
        .filter((t) => withLegs.includes(t.kind) && !t.code)
        .map((t) => `${t.kind}: ${t.error}`)
    ).toEqual([]);
    expect(out.tickets.find((t) => t.kind === "STATS_BEST")?.legCount).toBe(40);
    expect(out.tickets.find((t) => t.kind === "STATS_BEST_TOP10")?.legCount).toBe(10);
    expect(out.tickets.find((t) => t.kind === "TOP39")).toBeUndefined();
  });
  it("the caption fits 1,024 characters with every story line and names the booked codes", () => {
    expect(STATS_V1_SHORT_NAMES.TOP39).toBe("Top 40 (price only)");
    const tickets = order
      .filter((k) => m.slips[k].length > 0)
      .map((k, i) => ({
        kind: k,
        label: `${m.slips_meta[k].label} (${m.slips[k].length})`,
        code: `C${String(i).padStart(4, "0")}X`,
        loadUrl: null,
        totalOdds: 1234.56,
        legCount: m.slips[k].length,
      }));
    const rows = ladderCaptionSlips(order, tickets, []);
    const lines = formatCompactSlipLines(rows, order, STATS_V1_SHORT_NAMES);
    expect(lines[0]).toBe("📊 Stats Best: C0000X @1235 | T5 C0001X T10 C0002X");
    const text = formatDeliveryCaption({
      date: "2026-11-22",
      picks: 40,
      maxPicks: 40,
      valueCount: 0,
      bankerCount: 0,
      pivotCount: 0,
      slips: rows,
      bestValue: null,
      dataHealth: "xg 30/40 · goals 40/40",
      coverageAlerts: 0,
      verifierStatus: "ALL CHECKS PASS",
      layout: "stats-v1",
      slipOrder: order,
      oddsAsAt: oddsAsAtOf(m),
    });
    expect(text.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    expect(text).toContain("📊 Stats Best:");
    for (const t of tickets) expect(text).toContain(t.code);
  });
});
