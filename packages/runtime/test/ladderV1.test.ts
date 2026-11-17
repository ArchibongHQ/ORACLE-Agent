/**
 * [v6 phase 2, Set 4] The ladder-v1 layout in the TS runtime: guard, booking order and budget, leg
 * ceilings, type-cap exemption, the slip walks (F2), and the compact caption. Every behaviour here is
 * gated on `slip_layout: "ladder-v1"`; the core-v1 pins live unchanged in sevenSlips/elevenSlips.
 * No network: the live book is built in memory from each leg's own `book_as`.
 */
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { bindPick, mapMarket, resolveSelection } from "@oracle/booking";
import { describe, expect, it } from "vitest";
import {
  CAPTION_MAX_CHARS,
  type CaptionSlip,
  formatCompactSlipLines,
  formatDeliveryCaption,
} from "../src/deliveryCaption.js";
import {
  checkDirectiveContract,
  DIRECTIVE_GUARD_VERSION,
  LADDER_V1_SLIP_KINDS,
} from "../src/directiveGuard.js";
import { loadBookingSafetyParams } from "../src/reprice.js";
import {
  BOOKING_CODE_MAX_LEGS,
  bookingBudgetMs,
  bookingMaxPicks,
  bookingPriorityOf,
  derivedBaseOf,
  isTypeCapExempt,
  isV6Kind,
  legBookingRules,
  type MethodFileLike,
  methodSlipMetaOf,
  methodSlipsOf,
  SLIP_KINDS_V6,
  SLIP_MAX_LEGS,
  SLIP_NAMES,
  slipCeiling,
  slipKeysOf,
} from "../src/slipPolicy.js";
import {
  bookDirectiveSlips,
  type DirectiveBookingDeps,
  directiveBookingArtifact,
  ladderCaptionSlips,
  oddsAsAtOf,
} from "../src/top39Pipeline.js";
import { contractSlipsFragment, LIVE_LADDER_KINDS, ladderMethod } from "./fixtures/ladderV1.js";

// biome-ignore lint/suspicious/noExplicitAny: loose fixture JSON
type Json = Record<string, any>;
const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const PARAMS = loadBookingSafetyParams(ROOT);
const DROPPED = ["ELITE_BANKERS", "RANDOM_25", "LOWCONF"];

function deps(method: Json, clockStep = 0, priceFactor = 1): DirectiveBookingDeps {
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
          outcomes: [
            { id: "o1", desc: b.selection_desc, odds: String(+(b.odds * priceFactor).toFixed(4)) },
          ],
        },
      ],
    };
  };
  let n = 0;
  let t = 0;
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
    clockMs: () => {
      t += clockStep;
      return t;
    },
  };
}

describe("[v6 phase 2] directive guard: both layouts", () => {
  const real = JSON.parse(readFileSync(join(ROOT, "contract", "method_params.json"), "utf8"));
  it("accepts today's contract and a contract with both kinds_by_layout lists", () => {
    expect(DIRECTIVE_GUARD_VERSION).toBe("seven-slips+ladder-v1");
    expect([...LADDER_V1_SLIP_KINDS]).toEqual([...LIVE_LADDER_KINDS]);
    expect(checkDirectiveContract(real)).toEqual([]);
    const both = { ...real, slips: { ...real.slips, ...contractSlipsFragment() } };
    expect(checkDirectiveContract(both)).toEqual([]);
    const core = { ...both, slips: { ...both.slips, layout: "core-v1" } };
    expect(checkDirectiveContract(core)).toEqual([]);
  });
  it("rejects a mismatched kinds_by_layout or an unknown layout", () => {
    const frag = contractSlipsFragment();
    const bad = {
      ...real,
      slips: {
        ...real.slips,
        ...frag,
        kinds_by_layout: {
          ...frag.kinds_by_layout,
          "ladder-v1": [...LIVE_LADDER_KINDS, "ELITE_BANKERS"],
        },
      },
    };
    expect(checkDirectiveContract(bad).join(" ")).toMatch(/kinds_by_layout\["ladder-v1"\]/);
    const badCore = {
      ...real,
      slips: {
        ...real.slips,
        ...frag,
        kinds_by_layout: { ...frag.kinds_by_layout, "core-v1": ["TOP39"] },
      },
    };
    expect(checkDirectiveContract(badCore).join(" ")).toMatch(/kinds_by_layout\["core-v1"\]/);
    const badLayout = { ...real, slips: { ...real.slips, layout: "ladder-v9x" } };
    expect(checkDirectiveContract(badLayout).join(" ")).toMatch(/slips\.layout/);
  });
});

describe("[v6 phase 2] kinds, ceilings, cap exemption", () => {
  it("names the four new kinds, with their ceilings and cap exemption", () => {
    expect([...SLIP_KINDS_V6]).toEqual([
      "PATTERN40",
      "MULTISCORE",
      "LOTTERY",
      "ODDS3",
      "NONSENIOR",
    ]);
    expect(SLIP_NAMES.LOTTERY).toBe("Lottery — 40 legs");
    expect(SLIP_NAMES.PATTERN40).toBe("Pattern 40");
    // no fixed ceiling (the Phase 1 pin: an unlisted kind takes the method's max_legs, else 50)
    for (const k of SLIP_KINDS_V6) expect(Object.hasOwn(SLIP_MAX_LEGS, k)).toBe(false);
    expect(slipCeiling("LOTTERY", { max_legs: 40 })).toBe(40);
    for (const k of SLIP_KINDS_V6) {
      expect(isV6Kind(k)).toBe(true);
      expect(isTypeCapExempt(k, { marketType: "match_result" })).toBe(true);
      expect(legBookingRules(k, { marketType: "match_result" }, PARAMS.slipRules)).toEqual({
        typeCapExempt: true,
      });
    }
    expect(slipCeiling("ODDS3", { max_legs: 5 })).toBe(5);
    // a v6 rung resolves through its meta `derived_of`, even when the base's own meta is absent
    expect(
      derivedBaseOf("MULTISCORE_TOP2", { MULTISCORE_TOP2: { derived_of: "MULTISCORE" } })
    ).toBe("MULTISCORE");
    expect(derivedBaseOf("NONSENIOR_TOP5", { NONSENIOR_TOP5: { derived_of: "NONSENIOR" } })).toBe(
      "NONSENIOR"
    );
  });
  it("bookingMaxPicks: two-argument call unchanged; base kind + meta max_legs, never above 50", () => {
    expect(bookingMaxPicks("TOP39_TOP3", 39)).toBe(39); // core-v1 call shape: unchanged
    expect(bookingMaxPicks("TOP39", 39, 3)).toBe(40);
    expect(bookingMaxPicks("NONSENIOR", 39, 40)).toBe(40);
    expect(bookingMaxPicks("MULTISCORE", 39, null)).toBe(39);
    expect(bookingMaxPicks("PATTERN40", 39, 40)).toBe(40);
    expect(bookingMaxPicks("GOALS_ONLY", 39, 60)).toBe(BOOKING_CODE_MAX_LEGS);
    expect(bookingMaxPicks("ODDS3", 39, 5)).toBe(39);
  });
  it("bookingBudgetMs reads ORACLE_BOOKING_BUDGET_S (positive finite), default 600 s", () => {
    expect(bookingBudgetMs({})).toBe(600_000);
    expect(bookingBudgetMs({ ORACLE_BOOKING_BUDGET_S: "120" })).toBe(120_000);
    expect(bookingBudgetMs({ ORACLE_BOOKING_BUDGET_S: "-1" })).toBe(600_000);
    expect(bookingBudgetMs({ ORACLE_BOOKING_BUDGET_S: "abc" })).toBe(600_000);
  });
});

describe("[v6 phase 2, F2] slip walks of a ladder-v1 file", () => {
  const m = ladderMethod();
  it("walk = slip_order: no Elite / Random 25 / Lower confidence, MULTISCORE full not booked", () => {
    const keys = slipKeysOf(m);
    expect(keys).toEqual(m.slip_order);
    expect(keys).toHaveLength(53);
    for (const k of DROPPED) expect(keys).not.toContain(k);
    expect(keys).not.toContain("MULTISCORE");
    expect(Object.keys(methodSlipsOf(m as MethodFileLike))).toEqual(m.slip_order);
    expect(Object.keys(methodSlipMetaOf(m as MethodFileLike))).toEqual(m.slip_order);
  });
  it("a ladder order that leaves out a present slip keeps the given order and warns (never today's walk)", () => {
    const short = {
      ...m,
      slip_order: (m.slip_order as string[]).filter((k) => !k.startsWith("BTTS_GG")),
    };
    const writes: string[] = [];
    const orig = process.stderr.write.bind(process.stderr);
    process.stderr.write = ((s: string) => {
      writes.push(String(s));
      return true;
    }) as typeof process.stderr.write;
    let keys: string[];
    try {
      keys = slipKeysOf(short);
    } finally {
      process.stderr.write = orig;
    }
    expect(keys).toEqual(short.slip_order);
    for (const k of DROPPED) expect(keys).not.toContain(k);
    expect(writes.join("")).toMatch(/slip_order leaves out present slips: BTTS_GG/);
    expect(writes.join("")).not.toMatch(/MULTISCORE(,|\n)/); // shown-only slips are expected to be absent
  });
  it("a core-v1 marked file still appends a missing delivery kind (today's behaviour)", () => {
    const core = { ...m, slip_layout: "core-v1", method: { seven: true } };
    expect(slipKeysOf(core)).toEqual(expect.arrayContaining(DROPPED));
  });
  it("bookingPriorityOf: full slips, then TOP20, TOP10, TOP5, TOP3, then Multiscore rungs", () => {
    const pri = bookingPriorityOf(slipKeysOf(m), m.slips_meta);
    const fulls = (m.slip_order as string[]).filter((k) => !/_TOP\d+$/.test(k));
    expect(pri.slice(0, fulls.length)).toEqual(fulls);
    expect(fulls).toEqual([
      "TOP39",
      "PATTERN40",
      "BTTS_GG",
      "GOALS_ONLY",
      "CORNERS_OVER",
      "MORNING_KO",
      "EVENING_KO",
      "HALVES",
      "RESULTS",
      "LOTTERY",
      "ODDS3",
      "NONSENIOR",
    ]);
    const rest = pri.slice(fulls.length);
    const tag = (k: string): string =>
      k.startsWith("MULTISCORE_") ? "MS" : (k.match(/_(TOP\d+)$/)?.[1] ?? "");
    const tags = rest.map(tag);
    const firstIdx = (t: string): number => tags.indexOf(t);
    const lastIdx = (t: string): number => tags.lastIndexOf(t);
    expect(lastIdx("TOP20")).toBeLessThan(firstIdx("TOP10"));
    expect(lastIdx("TOP10")).toBeLessThan(firstIdx("TOP5"));
    expect(lastIdx("TOP5")).toBeLessThan(firstIdx("TOP3"));
    expect(lastIdx("TOP3")).toBeLessThan(firstIdx("MS"));
    expect(rest.filter((k) => k.startsWith("MULTISCORE_"))).toEqual([
      "MULTISCORE_TOP2",
      "MULTISCORE_TOP3",
      "MULTISCORE_TOP5",
    ]);
    expect(new Set(pri)).toEqual(new Set(m.slip_order));
  });
});

describe("[v6 phase 2] booking: budget cut-off and final order", () => {
  it("books every code in budget; tickets come back in slip_order; Lottery is shown, not booked", async () => {
    const m = ladderMethod();
    const out = await bookDirectiveSlips({
      method: m as MethodFileLike,
      verify: null,
      params: PARAMS,
      deps: deps(m),
      allowUnder: true,
      budgetMs: 1e9,
    });
    expect(out.tickets.map((t) => t.kind)).toEqual(m.slip_order);
    const lottery = out.tickets.find((t) => t.kind === "LOTTERY");
    expect(lottery?.code).toBeNull();
    expect(lottery?.notDelivered).toBe(true);
    const booked = out.tickets.filter((t) => t.code);
    expect(booked).toHaveLength(52); // 53 codes, Lottery held back (decision 38)
    expect(out.tickets.find((t) => t.kind === "PATTERN40_TOP20")?.legCount).toBe(20);
    // a rung books under its base kind's rules, with its own ticket and leg count
    expect(out.tickets.find((t) => t.kind === "TOP39_TOP3")?.legCount).toBe(3);
    expect(out.tickets.find((t) => t.kind === "MULTISCORE_TOP5")?.legCount).toBe(5);
    expect(out.tickets.find((t) => t.kind === "TOP39")?.legCount).toBe(40);
    // ladder-v1: the engine's slip maths are reported
    expect(out.tickets.find((t) => t.kind === "ODDS3")?.hitProbModel).toBeCloseTo(0.74 ** 4, 12);
  });
  it("past the budget, the remaining keys get 'not booked: time budget'; rungs go first", async () => {
    const m = ladderMethod();
    // each clock read advances 1 s: started=1, and the check before the k-th key reads k+1
    const out = await bookDirectiveSlips({
      method: m as MethodFileLike,
      verify: null,
      params: PARAMS,
      deps: deps(m, 1000),
      allowUnder: true,
      budgetMs: 12_500,
    });
    expect(out.tickets.map((t) => t.kind)).toEqual(m.slip_order);
    const cut = out.tickets.filter((t) => t.error === "not booked: time budget");
    expect(cut.length).toBeGreaterThan(0);
    for (const t of cut) {
      expect(t.code).toBeNull();
      expect(/_TOP\d+$/.test(t.kind)).toBe(true); // the twelve full slips came first
    }
    expect(cut.map((t) => t.kind)).toContain("MULTISCORE_TOP2");
    expect(out.tickets.find((t) => t.kind === "TOP39")?.code).toBeTruthy();
    expect(cut.find((t) => t.kind === "TOP39_TOP3")?.label).toBe("Top best 40 (Top 3)");
  });
  it("the booking artifact carries slipLayout / slipOrder only when given", () => {
    const m = ladderMethod();
    const a = directiveBookingArtifact("2026-11-20", null, "v", undefined, {
      slipLayout: "ladder-v1",
      slipOrder: m.slip_order,
    });
    expect(a.slipLayout).toBe("ladder-v1");
    expect(a.slipOrder).toEqual(m.slip_order);
    const b = directiveBookingArtifact("2026-11-20", null, "v");
    expect("slipLayout" in b || "slipOrder" in b).toBe(false);
  });
});

describe("[v6 phase 2] compact caption", () => {
  const m = ladderMethod();
  const order = m.slip_order as string[];
  const tickets = order.map((k, i) => ({
    kind: k,
    label: `${m.slips_meta[k].label} (${m.slips[k].length})`,
    code: `C${String(i).padStart(4, "0")}X`,
    loadUrl: null,
    totalOdds: 1234.56,
    legCount: m.slips[k].length,
  }));
  const caption = (slips: CaptionSlip[]): string =>
    formatDeliveryCaption({
      date: "2026-11-20",
      picks: 40,
      maxPicks: 40,
      valueCount: 30,
      bankerCount: 0,
      pivotCount: 0,
      slips,
      bestValue: { fixture: "A v B", market: "Over 1.5", odds: 1.3, ev: 0.05 },
      dataHealth: "xg 30/40 · goals 40/40",
      coverageAlerts: 0,
      verifierStatus: "ALL CHECKS PASS",
      layout: "ladder-v1",
      slipOrder: order,
      oddsAsAt: oddsAsAtOf(m),
    });

  it("fits 1,024 characters with all 53 codes, one line per base in slip_order", () => {
    const rows = ladderCaptionSlips(order, tickets, []);
    const text = caption(rows);
    expect(text.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    for (const t of tickets) expect(text).toContain(t.code);
    const lines = formatCompactSlipLines(rows, order);
    expect(lines).toHaveLength(13);
    expect(lines[1]).toMatch(/^📈 Pattern 40: \S+ @1235 \| T3 \S+ T5 \S+ T10 \S+ T20 \S+$/);
    expect(lines[0]).toBe("🎟 Top 40: C0000X @1235 | T3 C0001X T5 C0002X T10 C0003X T20 C0004X");
    expect(lines.find((l) => l.includes("Multiscore"))).toMatch(
      /^🎯 Multiscore: T2 \S+ T3 \S+ T5 \S+$/
    );
    expect(lines.find((l) => l.includes("3-odds"))).toMatch(/^💰 3-odds: \S+ @1235$/);
    expect(text).toContain("Odds as at 05:49 UTC — booking codes load at current prices");
    expect(text).not.toContain("Best value");
    for (const n of ["Elite", "Random 25", "Lower conf"]) expect(text).not.toContain(n);
  });
  it("a missing rung prints 'T5 –'; a kind with no code prints 'not booked (reason)'; unknown kinds last", () => {
    const some = tickets.filter((t) => t.kind !== "TOP39_TOP5");
    const odds3 = some.find((t) => t.kind === "ODDS3");
    if (odds3) Object.assign(odds3, { code: null, error: "no 3-odds combination today" });
    const rows = ladderCaptionSlips(
      order,
      [{ ...tickets[0], kind: "ZZZ_NEW", label: "New" }, ...some],
      ["ELITE_BANKERS: the method listed no qualifying legs today"]
    );
    expect(rows.at(-1)?.kind).toBe("ZZZ_NEW");
    expect(rows.map((r) => r.kind)).not.toContain("ELITE_BANKERS");
    const lines = formatCompactSlipLines(rows, order);
    expect(lines[0]).toContain("T5 –");
    expect(lines).toContain("💰 3-odds: not booked (no 3-odds combination today)");
    expect(lines.at(-1)).toMatch(/^• New: /);
  });
  it("a budget-cut slip says 'not booked (time budget)' once", () => {
    const cut = tickets.map((t) =>
      t.kind.startsWith("MULTISCORE") ? { ...t, code: null, error: "not booked: time budget" } : t
    );
    const lines = formatCompactSlipLines(ladderCaptionSlips(order, cut, []), order);
    expect(lines).toContain("🎯 Multiscore: not booked (time budget)");
    expect(lines.join("\n")).not.toContain("not booked (not booked");
  });
  it("a ticket held back on purpose (Lottery, book_by_default false) gets no line", () => {
    const rows = ladderCaptionSlips(
      order,
      tickets.map((t) => (t.kind === "LOTTERY" ? { ...t, code: null, notDelivered: true } : t)),
      []
    );
    expect(formatCompactSlipLines(rows, order).join("\n")).not.toContain("Lottery");
  });
});

describe("[v7 phase 1] v6 file legs carry the drift guard", () => {
  // Every leg of a seven-flagged file skips the price window; only a v6 file also drops a leg
  // whose live price fell below 0.96 x the analysed price (a fall of 5%).
  const run = async (m: Json, factor: number) =>
    bookDirectiveSlips({
      method: m as MethodFileLike,
      verify: null,
      params: PARAMS,
      deps: deps(m, 0, factor),
      allowUnder: true,
      budgetMs: 1e9,
      onlyKinds: ["TOP39"],
    });
  const driftDrops = (o: Awaited<ReturnType<typeof run>>) =>
    (o.tickets.find((t) => t.kind === "TOP39")?.safetyDrops ?? []).filter(
      (d) => d.reason === "ODDS_DRIFT"
    );
  it("ladder-v1: a leg live at 0.95x is dropped ODDS_DRIFT, at 0.97x it is kept", async () => {
    expect(driftDrops(await run(ladderMethod(), 0.95)).length).toBeGreaterThan(0);
    expect(driftDrops(await run(ladderMethod(), 0.97))).toEqual([]);
  });
  it("selection v6 alone (no ladder layout) also arms the guard", async () => {
    const m = ladderMethod();
    delete m.slip_layout;
    m.method = { seven: true, selection: "v6" };
    expect(driftDrops(await run(m, 0.95)).length).toBeGreaterThan(0);
  });
  it("a seven file that is not v6 keeps every leg at 0.90x (legacy behaviour)", async () => {
    const m = ladderMethod();
    delete m.slip_layout;
    m.method = { seven: true };
    expect(driftDrops(await run(m, 0.9))).toEqual([]);
  });
});
