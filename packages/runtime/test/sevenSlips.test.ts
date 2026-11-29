/**
 * [§23, METHOD_VERSION 2026-10-15.1] The seven slips, booked with no price gates.
 *
 * Plain English: the method now writes seven slips (Elite / Bankers, Top best 39,
 * BTTS/GG, Goals, Corners, Morning, Evening) and the booking step must not refuse
 * a leg because of its PRICE: a leg whose price fell 30% still books, a leg whose
 * live price cannot be fetched is kept, and Under 3.5 / Under 4.5 (allowed markets)
 * ship while Under 2.5 (not allowed) is dropped. Everything that is not about the
 * price (kickoff too close, market not offered, wrong market bound) still drops a
 * leg. Older (eleven / legacy) method files keep their exact old behaviour; that is
 * pinned in elevenSlips.test.ts and slipPolicy.test.ts.
 * No network: the live book is built in memory from each leg's own `book_as`.
 */
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import {
  bindPick,
  mapMarket,
  type fetchEventData as realFetch,
  resolveSelection,
} from "@oracle/booking";
import { afterEach, describe, expect, it } from "vitest";
import {
  CAPTION_MAX_CHARS,
  CAPTION_SHORT_NAMES,
  CAPTION_SLIP_NAMES,
  type CaptionSlip,
  formatDeliveryCaption,
} from "../src/deliveryCaption.js";
import { contractViolations } from "../src/engineSlate.js";
import {
  type BookingSafetyParams,
  bookSlipWithSafety,
  loadBookingSafetyParams,
  marketFloorKey,
  priceBandDrop,
  type RepriceDeps,
  repriceBoardRows,
  type SafetyBookOutcome,
  type SafetyLeg,
  type SlipSafetyDeps,
} from "../src/reprice.js";
import {
  ALL_SLIP_KINDS,
  BOOKING_CODE_MAX_LEGS,
  baseKindOf,
  buildMethodSlipCodes,
  buildSlipTicketPicks,
  CONTRACT_SLIP_KINDS,
  derivedBaseOf,
  isCoreKind,
  isDerivedKind,
  isSevenKind,
  isTypeCapExempt,
  legBookingRules,
  type MethodFileLike,
  methodLegIndex,
  methodSlipMetaOf,
  methodSlipsOf,
  SLIP_KINDS,
  SLIP_KINDS_ELEVEN,
  SLIP_KINDS_LEGACY,
  SLIP_KINDS_SEVEN,
  SLIP_KINDS_THEMED,
  SLIP_MAX_LEGS,
  SLIP_NAMES,
  slipCeiling,
  slipKeysOf,
  slipKindsOf,
} from "../src/slipPolicy.js";
import {
  boardRepriceRow,
  bookDirectiveSlips,
  type DirectiveBookingDeps,
  directiveBoardIndex,
} from "../src/top39Pipeline.js";
import { ELEVEN_ROOT } from "./fixtures/elevenRoot.js";

// biome-ignore lint/suspicious/noExplicitAny: loose fixture JSON
type Json = Record<string, any>;
const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const PARAMS: BookingSafetyParams = loadBookingSafetyParams(ROOT);
// The floor MECHANISM is tested on the 2026-11-23 band (1.26 base, 1.20 for match Over 1.5 / team Over 0.5). The live
// contract has since lowered every floor to 1.01 (owner 2026-11-28: no price guard may veto a story pick); that is
// pinned separately below, so these tests keep proving the floor works whatever value the contract carries.
const FLOOR_PARAMS: BookingSafetyParams = {
  ...PARAMS,
  priceBand: {
    min: 1.26,
    max: 5.0,
    csMax: 15.0,
    marketFloors: { goals_over_1_5: 1.2, team_over_0_5: 1.2 },
  },
};
const NOW = new Date("2026-10-15T08:30:00Z");
const KO = "2026-10-15T18:00:00Z";

/* ── fixture: a seven-slip method file ───────────────────────────────────────── */

type Kind = "over25" | "under35" | "under25" | "btts" | "over15" | "dnb";
interface Spec {
  n: number;
  kind: Kind;
  slips: string[];
  odds: number;
  /** the price the live book shows (default = odds) */
  live?: number;
  ko?: string;
}

function candidate(s: Spec): Json {
  const book = (name: string, spec: string, sel: string, other: string): Json => ({
    market_name: name,
    specifier: spec,
    selection_desc: sel,
    odds: s.live ?? s.odds,
    _other: { desc: other, odds: 2.2 },
  });
  const base = {
    odds: s.odds,
    fair: 0.5,
    p: 0.6,
    p_vote: 0.62,
    edge_vote: 0.12,
    tier: "STRONG",
    green: ["Season", "Recent5"],
    push: 0,
  };
  switch (s.kind) {
    case "over25":
      return {
        ...base,
        type_key: "Over/Under Over 2.5",
        cat: "Over/Under",
        side: "Over 2.5",
        market_id: "ou_o25",
        cap_type: "Over/Under|total=2.5",
        contract_market_type: "over25",
        book_as: book("Over/Under", "total=2.5", "Over 2.5", "Under 2.5"),
      };
    case "dnb":
      return {
        ...base,
        type_key: "Draw No Bet Home",
        cat: "Draw No Bet",
        side: "Home",
        market_id: "dnb_home",
        cap_type: "Draw No Bet|",
        contract_market_type: "dnb_home",
        book_as: book("Draw No Bet", "", "Home", "Away"),
      };
    case "over15":
      return {
        ...base,
        type_key: "Over/Under Over 1.5",
        cat: "Over/Under",
        side: "Over 1.5",
        market_id: "ou_o15",
        cap_type: "Over/Under|total=1.5",
        contract_market_type: "over15",
        book_as: book("Over/Under", "total=1.5", "Over 1.5", "Under 1.5"),
      };
    case "under35":
      return {
        ...base,
        type_key: "Over/Under Under 3.5",
        cat: "Over/Under",
        side: "Under 3.5",
        market_id: "ou_u35",
        cap_type: "Over/Under|total=3.5",
        contract_market_type: "under35",
        book_as: book("Over/Under", "total=3.5", "Under 3.5", "Over 3.5"),
      };
    case "under25":
      return {
        ...base,
        type_key: "Over/Under Under 2.5",
        cat: "Over/Under",
        side: "Under 2.5",
        market_id: "ou_u25",
        cap_type: "Over/Under|total=2.5",
        contract_market_type: "under25",
        book_as: book("Over/Under", "total=2.5", "Under 2.5", "Over 2.5"),
      };
    case "btts":
      return {
        ...base,
        type_key: "GG/NG Yes",
        cat: "GG/NG",
        side: "Yes",
        market_id: "btts_yes",
        cap_type: "GG/NG|",
        contract_market_type: "btts_yes",
        book_as: book("GG/NG", "", "Yes", "No"),
      };
  }
}

function sevenMethod(
  specs: Spec[],
  metaOverride: Record<string, Json> = {}
): MethodFileLike & Json {
  const recs = new Map<number, Json>();
  const slips: Record<string, Json[]> = Object.fromEntries(SLIP_KINDS_SEVEN.map((k) => [k, []]));
  for (const s of specs) {
    const c = candidate(s);
    const rec =
      recs.get(s.n) ??
      ({
        eventId: `sr:match:${s.n}`,
        home: `Home${s.n}`,
        away: `Away${s.n}`,
        league: "Eredivisie",
        kickoff_utc: s.ko ?? KO,
        labels: { goal_rich: false, senior: true },
        status: "PICK",
        pick: c,
        candidates: [] as Json[],
      } as Json);
    rec.candidates.push(c);
    recs.set(s.n, rec);
    for (const k of s.slips) {
      slips[k]?.push({
        eventId: `sr:match:${s.n}`,
        type_key: c.type_key,
        market_id: c.market_id,
        cap_type: c.cap_type,
        tier: "STRONG",
        odds: c.odds,
        fair: c.fair,
        p: c.p,
        p_vote: c.p_vote,
        g: c.edge_vote,
        kickoff_utc: s.ko ?? KO,
      });
    }
  }
  const meta: Json = {};
  for (const [k, legs] of Object.entries(slips)) {
    meta[k] = {
      max_legs: k === "ELITE_BANKERS" ? 15 : 39,
      legs: legs.length,
      book_by_default: true,
      ...(metaOverride[k] ?? {}),
    };
  }
  return {
    METHOD_VERSION: "2026-10-15.1",
    method: { seven: true },
    records: [...recs.values()],
    slips,
    slips_meta: meta,
  };
}

/* ── an in-memory SportyBet book from `book_as` ──────────────────────────────── */

function liveEvent(method: Json, eventId: string, ko?: Record<string, string>): Json | null {
  const rec = (method.records as Json[]).find((r) => r.eventId === eventId);
  if (!rec) return null;
  const markets = new Map<string, Json>();
  for (const c of rec.candidates as Json[]) {
    const b = c.book_as as Json;
    const key = `${b.market_name}|${b.specifier}`;
    const m = markets.get(key) ?? {
      id: `m${markets.size + 1}`,
      name: b.market_name,
      desc: b.market_name,
      specifier: b.specifier,
      outcomes: [],
    };
    if (!m.outcomes.some((o: Json) => o.desc === b.selection_desc)) {
      m.outcomes.push({
        id: `o${m.outcomes.length + 1}`,
        desc: b.selection_desc,
        odds: String(b.odds),
      });
    }
    if (!m.outcomes.some((o: Json) => o.desc === b._other.desc)) {
      m.outcomes.push({
        id: `o${m.outcomes.length + 1}`,
        desc: b._other.desc,
        odds: String(b._other.odds),
      });
    }
    markets.set(key, m);
  }
  return {
    eventId,
    gameId: eventId,
    estimateStartTime: Date.parse(ko?.[eventId] ?? rec.kickoff_utc),
    markets: [...markets.values()],
  };
}

function harness(
  method: Json,
  opts: { ko?: Record<string, string>; failFetch?: Set<string> } = {}
) {
  const booked: Array<Array<Json>> = [];
  const fetchEventData = (async (eventId: string) => {
    if (opts.failFetch?.has(eventId)) return { data: null, reason: "http_500" };
    const data = liveEvent(method, eventId, opts.ko);
    return data ? { data, reason: null } : { data: null, reason: "http_404" };
  }) as unknown as typeof realFetch;
  const bookAccumulator = (async (picks: Array<Json>) => {
    booked.push(picks);
    const bookedLegs: Json[] = [];
    const unmatched: Json[] = [];
    let total = 1;
    for (const pick of picks) {
      const data = liveEvent(method, pick.eventId, opts.ko);
      const res = data ? bindPick(data as never, pick as never) : null;
      if (!res?.ok) {
        unmatched.push({ ...pick, unmatchedReason: res?.reason ?? "no_event" });
        continue;
      }
      total *= res.selection.odds;
      bookedLegs.push(res.leg);
    }
    if (bookedLegs.length === 0) {
      return {
        code: null,
        loadUrl: null,
        totalOdds: 0,
        bookedLegs,
        unmatched,
        bookedAt: "",
        error: "none",
      };
    }
    const code = `CODE${booked.length}`;
    return {
      code,
      loadUrl: `https://sportybet.test/?c=${code}`,
      totalOdds: total,
      bookedLegs,
      unmatched,
      bookedAt: "",
    };
  }) as unknown as DirectiveBookingDeps["bookAccumulator"];
  const deps: DirectiveBookingDeps = {
    bookAccumulator,
    fetchEventData,
    mapMarket,
    resolveSelection,
    isBannedEventId: () => false,
    now: () => NOW,
    log: () => {},
  };
  return { deps, booked };
}

const SPECS: Spec[] = [
  { n: 1, kind: "over25", slips: ["TOP39", "GOALS_ONLY"], odds: 1.8 },
  { n: 2, kind: "under35", slips: ["TOP39", "GOALS_ONLY"], odds: 1.4 },
  { n: 3, kind: "under25", slips: ["TOP39"], odds: 2.0 },
  { n: 4, kind: "btts", slips: ["TOP39", "BTTS_GG"], odds: 1.9 },
];

/* ═══════════════════════ kinds, names, ceilings, flags ═════════════════════════ */

describe("§23.5/§23.13 the eleven kinds", () => {
  it("SLIP_KINDS is the seven plus the four themed slips in owner order, first in ALL_SLIP_KINDS", () => {
    expect([...SLIP_KINDS]).toEqual([
      "ELITE_BANKERS",
      "TOP39",
      "BTTS_GG",
      "GOALS_ONLY",
      "CORNERS_OVER",
      "MORNING_KO",
      "EVENING_KO",
      "HALVES",
      "RESULTS",
      "RANDOM_25",
      "LOWCONF",
    ]);
    expect([...ALL_SLIP_KINDS].slice(0, 7)).toEqual([...SLIP_KINDS_SEVEN]);
    expect([...ALL_SLIP_KINDS].slice(7, 11)).toEqual(["HALVES", "RESULTS", "RANDOM_25", "LOWCONF"]);
    expect(SLIP_NAMES.LOWCONF).toBe("Lower confidence");
    expect(ALL_SLIP_KINDS).toHaveLength(
      SLIP_KINDS.length + SLIP_KINDS_ELEVEN.length + SLIP_KINDS_LEGACY.length
    );
    expect(SLIP_NAMES).toMatchObject({
      ELITE_BANKERS: "Elite / Bankers",
      TOP39: "Top best 40",
      BTTS_GG: "BTTS/GG",
      GOALS_ONLY: "Goals",
      CORNERS_OVER: "Corners",
      MORNING_KO: "Morning kickoffs",
      EVENING_KO: "Evening kickoffs",
    });
    expect(CAPTION_SLIP_NAMES).toEqual(SLIP_NAMES);
    expect(SLIP_NAMES.ELITE).toBe("Elite Gate"); // the old labels survive for history
    expect(isSevenKind("TOP39")).toBe(true);
    expect(isSevenKind("ELITE")).toBe(false);
  });

  it("ceilings: Elite 15, TOP39 alone 40, the others 39; the method's own slips_meta.max_legs is preferred (never above the kind's ceiling)", () => {
    expect(SLIP_MAX_LEGS.ELITE_BANKERS).toBe(15);
    expect(SLIP_MAX_LEGS.TOP39).toBe(40);
    expect(SLIP_MAX_LEGS).toMatchObject({
      BTTS_GG: 40,
      GOALS_ONLY: 50,
      CORNERS_OVER: 40,
      MORNING_KO: 40,
      EVENING_KO: 40,
      HALVES: 40,
      RESULTS: 40,
      RANDOM_25: 25,
      LOWCONF: 40,
    });
    expect(BOOKING_CODE_MAX_LEGS).toBe(50);
    expect(slipCeiling("TOP39", { max_legs: 40 })).toBe(40);
    expect(slipCeiling("TOP39", undefined)).toBe(40);
    expect(slipCeiling("BTTS_GG", { max_legs: 45 })).toBe(40);
    expect(slipCeiling("GOALS_ONLY", { max_legs: 500 })).toBe(50);
    expect(slipCeiling("ELITE_BANKERS", undefined)).toBe(15);
    expect(slipCeiling("ELITE_BANKERS", { max_legs: 12 })).toBe(12);
    // preferred over the fixed value (the eleven would take min(15, 20) = 15)
    expect(slipCeiling("ELITE_BANKERS", { max_legs: 20 })).toBe(20);
    expect(slipCeiling("TOP39", { max_legs: 25 })).toBe(25);
    expect(slipCeiling("TOP39", { max_legs: 500 })).toBe(40);
    // older kinds keep "never looser than the fixed one"
    expect(slipCeiling("BANKERS", { max_legs: 9 })).toBe(6);
  });

  it("slipKindsOf returns the current eleven for a new file (keys, meta or method.seven) and the retired eleven for an old file", () => {
    expect(slipKindsOf({ slips: { TOP39: [] } })).toEqual(SLIP_KINDS);
    expect(slipKindsOf({ slips: {}, slips_meta: { CORNERS_OVER: {} } })).toEqual(SLIP_KINDS);
    expect(slipKindsOf({ slips: {}, method: { seven: true } })).toEqual(SLIP_KINDS);
    expect(slipKindsOf(sevenMethod(SPECS))).toEqual(SLIP_KINDS);
    expect(slipKindsOf({ slips: { ELITE: [], DC12: [] } })).toEqual(SLIP_KINDS_ELEVEN);
    expect(slipKindsOf({ slips: { BANKERS: [], FULL: [] } })).toEqual(SLIP_KINDS_LEGACY);
    expect(Object.keys(methodSlipsOf(sevenMethod(SPECS)))).toEqual([...SLIP_KINDS_SEVEN]);
  });

  it("no per-market-type cap in any seven slip, and no odds rule of any kind (constants not needed)", () => {
    for (const k of SLIP_KINDS_SEVEN) {
      expect(isTypeCapExempt(k, { marketType: "match_result", marketId: "x12_h" })).toBe(true);
      const r = legBookingRules(k, { marketType: "over15", marketId: "ou_o15", goalRich: true });
      expect(r).toEqual({ typeCapExempt: true });
      expect(r.oddsFloor).toBeUndefined();
      expect(r.oddsCeil).toBeUndefined();
      expect(r.gateMin).toBeUndefined();
    }
    // an eleven kind still gets its own floor from the (frozen pre-2026-10-15) constants
    const ELEVEN = loadBookingSafetyParams(ELEVEN_ROOT);
    expect(
      legBookingRules("OVER15", { marketType: "over15" }, ELEVEN.slipRules as never).oddsFloor
    ).toBeDefined();
  });
});

describe("§23.8 price guard flag", () => {
  it("every leg of a seven file carries skipPriceGuard and keeps its modelProb for display", () => {
    const idx = methodLegIndex(sevenMethod(SPECS));
    expect(idx.size).toBeGreaterThan(0);
    for (const leg of idx.values()) {
      expect(leg.skipPriceGuard).toBe(true);
      expect(leg.modelProb).toBe(0.6);
    }
  });

  it("the ticket pick forwarded to the binder carries no modelProb for a seven leg (binder price rule off)", () => {
    const idx = methodLegIndex(sevenMethod(SPECS));
    const legs = [...idx.values()];
    const { picks } = buildSlipTicketPicks(legs, new Map(), () => false);
    expect(picks).toHaveLength(legs.length);
    for (const p of picks) expect(p.modelProb).toBeUndefined();
  });

  it("an eleven file leg is unchanged: no skipPriceGuard, modelProb forwarded", () => {
    const eleven: MethodFileLike = {
      slips: { ELITE: [] },
      records: [
        {
          eventId: "sr:match:1",
          home: "A",
          away: "B",
          league: "L",
          kickoff_utc: KO,
          pick: candidate({ n: 1, kind: "over25", slips: [], odds: 1.8 }),
          candidates: [],
        } as never,
      ],
    };
    const leg = [...methodLegIndex(eleven).values()][0];
    expect(leg?.skipPriceGuard).toBeUndefined();
    expect(leg?.modelProb).toBe(0.6);
    const { picks } = buildSlipTicketPicks(leg ? [leg] : [], new Map(), () => false);
    expect(picks[0]?.modelProb).toBe(0.6);
  });

  it("a seven board row has no goal-rich odds floor even when the constants are loaded", () => {
    const m = sevenMethod([{ n: 1, kind: "over15", slips: ["TOP39"], odds: 1.1 }]);
    // mark the candidate goal-rich: on an eleven file this would set the 1.10 floor
    (m.records as Json[])[0]!.labels.goal_rich = true;
    const hit = directiveBoardIndex(m).get("sr:match:1|Over/Under Over 1.5");
    expect(hit).toBeDefined();
    const row = boardRepriceRow(
      { market: "Over/Under Over 1.5", home: "Home1", away: "Away1" },
      hit,
      PARAMS.slipRules
    );
    expect(row.oddsFloor).toBeUndefined();
  });
});

describe("§23 / B12 Under 3.5 and Under 4.5 ship, Under 2.5 does not", () => {
  it("buildMethodSlipCodes keeps Under 3.5 and drops Under 2.5 with the owner-rule reason", () => {
    const m = sevenMethod(SPECS);
    const built = buildMethodSlipCodes({
      slips: methodSlipsOf(m),
      legs: methodLegIndex(m),
      kinds: ["TOP39"],
    });
    const top = built.codes.find((c) => c.kind === "TOP39");
    const markets = (top?.legs ?? []).map((l) => l.market);
    expect(markets).toContain("Under 3.5");
    expect(markets).not.toContain("Under 2.5");
    expect(top?.dropped?.map((d) => d.market)).toContain("Under 2.5");
    expect(top?.dropped?.find((d) => d.market === "Under 2.5")?.reason).toContain("Under leg");
  });
});

/* ═══════════════════════ booking without price checks ══════════════════════════ */

describe("§23.8 bookDirectiveSlips on a seven-slip file", () => {
  it("books the seven kinds in owner order; Under 3.5 is booked and Under 2.5 is dropped", async () => {
    const m = sevenMethod(SPECS);
    const h = harness(m);
    const out = await bookDirectiveSlips({ method: m, verify: null, params: PARAMS, deps: h.deps });
    // only the slips that have legs ship; the order is the owner's
    expect(out.tickets.map((t) => t.kind)).toEqual(["TOP39", "BTTS_GG", "GOALS_ONLY"]);
    const top = out.tickets.find((t) => t.kind === "TOP39");
    expect(top?.code).toBe("CODE1");
    const sel = (top?.legs ?? []).map((l) => l.selection);
    expect(sel.some((s) => /Under 3\.5/.test(String(s)))).toBe(true);
    expect(sel.some((s) => /Under 2\.5/.test(String(s)))).toBe(false);
    expect(top?.droppedLegs.map((d) => d.market)).toContain("Under 2.5");
    // the empty slips are stated as omissions, never padded
    expect(out.omissions.some((o) => o.startsWith("ELITE_BANKERS"))).toBe(true);
    expect(out.omissions.some((o) => o.startsWith("CORNERS_OVER"))).toBe(true);
  });

  it("a leg whose price fell 30% still books, and the ticket records analysed / live / drift", async () => {
    const m = sevenMethod([
      { n: 1, kind: "over25", slips: ["TOP39"], odds: 2.0, live: 1.4 }, // -30%
      { n: 2, kind: "btts", slips: ["TOP39"], odds: 1.9 },
    ]);
    const h = harness(m);
    const out = await bookDirectiveSlips({ method: m, verify: null, params: PARAMS, deps: h.deps });
    const top = out.tickets.find((t) => t.kind === "TOP39");
    expect(top?.code).toBe("CODE1");
    expect(top?.legCount).toBe(2);
    expect(top?.safetyDrops ?? []).toEqual([]);
    const leg = (top?.legs ?? []).find((l) => l.eventId === "sr:match:1") as Json;
    expect(leg.oddsAnalysed).toBe(2.0);
    expect(leg.oddsLive).toBeCloseTo(1.4, 9);
    expect(leg.drift).toBeCloseTo(-0.3, 9);
    // owner 2026-11-21: a live price under the band floor (1.26 since 2026-11-22) is NOT booked (no 1.01/1.02 legs)
    const m2 = sevenMethod([{ n: 1, kind: "over15", slips: ["TOP39"], odds: 1.3, live: 1.02 }]);
    const out2 = await bookDirectiveSlips({
      method: m2,
      verify: null,
      params: FLOOR_PARAMS,
      deps: harness(m2).deps,
    });
    expect(out2.tickets.find((t) => t.kind === "TOP39")?.legCount ?? 0).toBe(0);
  });

  it("REAL contract: 14 legs of one market type keep 14 (no per-type cap), an in-band leg under 1.25 x drift and Under 3.5 legs are kept", async () => {
    const specs: Spec[] = Array.from({ length: 14 }, (_, i) => ({
      n: i + 1,
      kind: "over25" as const,
      slips: ["TOP39", "GOALS_ONLY"],
      odds: 1.9,
    }));
    specs.push({ n: 15, kind: "under35", slips: ["TOP39"], odds: 1.5, live: 1.32 });
    const m = sevenMethod(specs);
    const out = await bookDirectiveSlips({
      method: m,
      verify: null,
      params: loadBookingSafetyParams(ROOT),
      deps: harness(m).deps,
    });
    const top = out.tickets.find((t) => t.kind === "TOP39");
    expect(top?.code).toBeTruthy();
    expect(top?.legCount).toBe(15);
    expect(top?.safetyDrops ?? []).toEqual([]);
    expect(top?.droppedLegs ?? []).toEqual([]);
    expect(out.tickets.find((t) => t.kind === "GOALS_ONLY")?.legCount).toBe(14);
  });

  it("a themed slip books 14 legs of one non-goal market type (no 12-per-type SLIP_CAP in Defence & Results)", async () => {
    const specs: Spec[] = Array.from({ length: 14 }, (_, i) => ({
      n: i + 1,
      kind: "dnb" as const,
      slips: ["TOP39"],
      odds: 1.4,
    }));
    const m = sevenMethod(specs);
    m.slips.RESULTS = [...m.slips.TOP39]; // the helper only seeds the seven keys; Defence & Results is a themed kind
    const out = await bookDirectiveSlips({
      method: m,
      verify: null,
      params: loadBookingSafetyParams(ROOT),
      deps: harness(m).deps,
    });
    const res = out.tickets.find((t) => t.kind === "RESULTS");
    expect(res?.legCount).toBe(14);
    expect((res?.safetyDrops ?? []).filter((d) => d.reason === "SLIP_CAP")).toEqual([]);
  });

  it("a leg whose live fetch fails is KEPT (listed as unverified), not dropped as thin", async () => {
    const m = sevenMethod([
      { n: 1, kind: "over25", slips: ["TOP39"], odds: 1.8 },
      { n: 2, kind: "btts", slips: ["TOP39"], odds: 1.9 },
    ]);
    const h = harness(m, { failFetch: new Set(["sr:match:1"]) });
    const out = await bookDirectiveSlips({ method: m, verify: null, params: PARAMS, deps: h.deps });
    const top = out.tickets.find((t) => t.kind === "TOP39");
    expect(top?.code).toBeTruthy();
    expect(top?.safetyDrops ?? []).toEqual([]);
    expect(top?.liveUnverified?.map((u) => u.eventId)).toEqual(["sr:match:1"]);
    expect(top?.legs.map((l) => l.eventId).sort()).toEqual(["sr:match:1", "sr:match:2"]);
  });

  it("the non-price drops stay: a kickoff inside 10 minutes is dropped", async () => {
    const m = sevenMethod([
      { n: 1, kind: "over25", slips: ["TOP39"], odds: 1.8 },
      { n: 2, kind: "btts", slips: ["TOP39"], odds: 1.9 },
    ]);
    const soon = new Date(NOW.getTime() + 5 * 60_000).toISOString();
    const h = harness(m, { ko: { "sr:match:1": soon } });
    const out = await bookDirectiveSlips({ method: m, verify: null, params: PARAMS, deps: h.deps });
    const top = out.tickets.find((t) => t.kind === "TOP39");
    expect(top?.safetyDrops?.map((d) => d.reason)).toEqual(["KICKOFF_TOO_CLOSE"]);
    expect(top?.legs.map((l) => l.eventId)).toEqual(["sr:match:2"]);
  });
});

/* ═══════════════════ the safety loop, leg by leg ═══════════════════════════════ */

describe("§23.8 bookSlipWithSafety honours skipPriceGuard", () => {
  interface L extends SafetyLeg {
    eventId: string;
  }
  const BOOK_AS = { market_name: "Over/Under", specifier: "total=2.5", selection_desc: "Over 2.5" };
  const mk = (id: string, over: Partial<L> = {}): L => ({
    fixture: `Home ${id} v Away ${id}`,
    eventId: `sr:match:${id}`,
    market: "Over 2.5",
    marketType: "over25",
    odds: 1.8,
    kickoffUtc: KO,
    bookAs: BOOK_AS,
    modelProb: 0.62,
    marketFair: 0.5,
    pVote: 0.62,
    ...over,
  });
  const deps = (opts: {
    live?: number;
    bound?: number;
    fetchFails?: boolean;
    offered?: boolean;
  }): { d: SlipSafetyDeps<L, string>; booked: L[][] } => {
    const booked: L[][] = [];
    const d: SlipSafetyDeps<L, string> = {
      now: () => NOW,
      log: () => {},
      fetchEventData: async () =>
        opts.fetchFails ? { data: null, reason: "http_500" } : { data: { ok: true }, reason: null },
      resolveLive: (_data, target) =>
        opts.offered === false
          ? { matched: false, liveOdds: null, suspended: false }
          : { matched: true, liveOdds: opts.live ?? target.odds, suspended: false },
      mapMarket: () => ({ sportyMarket: "Over/Under", sportySelection: "Over 2.5" }),
      book: async (legs): Promise<SafetyBookOutcome<string>> => {
        booked.push([...legs]);
        return {
          raw: "ok",
          code: "C1",
          bookedLegs: legs.map((l) => ({
            pick: {
              home: `Home ${l.eventId.slice(-1)}`,
              away: `Away ${l.eventId.slice(-1)}`,
              market: l.market,
              eventId: l.eventId,
            },
            selectionLabel: BOOK_AS.selection_desc,
            sportyMarket: BOOK_AS.market_name,
            boundMarket: BOOK_AS.market_name,
            boundSpecifier: BOOK_AS.specifier,
            boundOutcome: BOOK_AS.selection_desc,
            boundOdds: opts.bound ?? l.odds,
          })),
          unmatched: [],
        } as unknown as SafetyBookOutcome<string>;
      },
      rebuild: () => [],
    };
    return { d, booked };
  };

  it("a seven leg survives a 30% live fall and a 30% fall at the bind while inside the price band", async () => {
    const leg = mk("1", { skipPriceGuard: true, typeCapExempt: true, odds: 2.0 });
    const { d, booked } = deps({ live: 1.4, bound: 1.4 });
    const res = await bookSlipWithSafety([leg], d, PARAMS);
    expect(res.drops).toEqual([]);
    expect(booked).toHaveLength(1);
  });

  it("owner 2026-11-28: the live contract floor is 1.01 (any bookable price) for every market", () => {
    expect(PARAMS.priceBand).toEqual({
      min: 1.01,
      max: 5.0,
      csMax: 15.0,
      marketFloors: { goals_over_1_5: 1.01, team_over_0_5: 1.01 },
    });
    expect(priceBandDrop({ market: "Over 2.5" }, 1.01, PARAMS.priceBand)).toBeNull();
    expect(priceBandDrop({ market: "Over 2.5" }, 1.0, PARAMS.priceBand)?.reason).toBe(
      "ODDS_BELOW_MIN"
    );
  });

  it("owner 2026-11-22: a seven leg whose live price is not above 1.25 (band floor 1.26) is dropped (no 1.01 legs)", async () => {
    for (const live of [1.01, 1.1, 1.25]) {
      const leg = mk("1", { skipPriceGuard: true, typeCapExempt: true });
      const { d } = deps({ live, bound: live });
      const res = await bookSlipWithSafety([leg], d, FLOOR_PARAMS);
      expect(res.drops[0]?.reason).toBe("ODDS_BELOW_MIN");
    }
    const ok = mk("1", { skipPriceGuard: true, typeCapExempt: true });
    const { d: d2, booked } = deps({ live: 1.26, bound: 1.26 });
    expect((await bookSlipWithSafety([ok], d2, FLOOR_PARAMS)).drops).toEqual([]);
    expect(booked).toHaveLength(1);
  });

  it("owner 2026-11-21: the band cap is 5.00, and 15.00 for Correct Score / Multiscore", () => {
    const band = PARAMS.priceBand;
    expect(priceBandDrop({ market: "Over 2.5" }, 5.0, band)).toBeNull();
    expect(priceBandDrop({ market: "Over 2.5" }, 5.01, band)?.reason).toBe("ODDS_ABOVE_MAX");
    expect(priceBandDrop({ market: "Multiscore 2-3 goals" }, 9.0, band)).toBeNull();
    expect(
      priceBandDrop(
        {
          market: "x",
          bookAs: { market_name: "Correct Score", specifier: "", selection_desc: "1:0" },
        },
        14.0,
        band
      )
    ).toBeNull();
    expect(priceBandDrop({ market: "Multiscore 2-3 goals" }, 15.5, band)?.reason).toBe(
      "ODDS_ABOVE_MAX"
    );
    expect(priceBandDrop({ market: "Over 2.5" }, 1.01, undefined)).toBeNull();
  });

  it("owner 2026-11-23 (fix plan issue 14): match Over 1.5 and team Over 0.5 keep 1.20, every other market 1.26", () => {
    const band = FLOOR_PARAMS.priceBand;
    const ba = (market_name: string, specifier: string, selection_desc: string) => ({
      market: "x",
      bookAs: { market_name, specifier, selection_desc },
    });
    const o15 = ba("Over/Under", "total=1.5", "Over 1.5");
    expect(marketFloorKey(o15.bookAs)).toBe("goals_over_1_5");
    expect(priceBandDrop(o15, 1.22, band)).toBeNull();
    expect(priceBandDrop(o15, 1.2, band)).toBeNull();
    expect(priceBandDrop(o15, 1.19, band)?.reason).toBe("ODDS_BELOW_MIN");
    expect(priceBandDrop(ba("Home O/U", "total=0.5", "Over 0.5"), 1.2, band)).toBeNull();
    expect(priceBandDrop(ba("Away O/U", "total=0.5", "Over 0.5"), 1.2, band)).toBeNull();
    expect(priceBandDrop(ba("Over/Under", "total=2.5", "Over 2.5"), 1.22, band)?.reason).toBe(
      "ODDS_BELOW_MIN"
    );
    expect(priceBandDrop(ba("Over/Under", "total=1.5", "Under 1.5"), 1.22, band)?.reason).toBe(
      "ODDS_BELOW_MIN"
    );
    expect(priceBandDrop({ market: "Over 1.5" }, 1.22, band)?.reason).toBe("ODDS_BELOW_MIN"); // no book_as: base floor
  });

  it("a 1.22 Over 1.5 leg survives the live re-price; a 1.22 Over 2.5 leg is dropped", async () => {
    const withBa = (selection_desc: string, specifier: string) =>
      mk("1", {
        skipPriceGuard: true,
        typeCapExempt: true,
        bookAs: { market_name: "Over/Under", specifier, selection_desc },
      });
    const { d, booked } = deps({ live: 1.22, bound: 1.22 });
    // (this stub binds every leg as Over 2.5, so only the price checks are asserted here)
    const ok = await bookSlipWithSafety([withBa("Over 1.5", "total=1.5")], d, FLOOR_PARAMS);
    expect(ok.drops.filter((x) => x.reason === "ODDS_BELOW_MIN")).toEqual([]);
    expect(booked).toHaveLength(1); // passed the live re-price and reached the booker
    const { d: d2 } = deps({ live: 1.22, bound: 1.22 });
    const res = await bookSlipWithSafety([withBa("Over 2.5", "total=2.5")], d2, FLOOR_PARAMS);
    expect(res.drops[0]?.reason).toBe("ODDS_BELOW_MIN");
  });

  it("the same fall DOES drop a leg without the flag (eleven / legacy behaviour unchanged)", async () => {
    const leg = mk("1");
    const { d } = deps({ live: 1.26, bound: 1.26 });
    const res = await bookSlipWithSafety([leg], d, PARAMS);
    expect(res.drops.length).toBeGreaterThan(0);
    expect(res.drops[0]?.reason).toBeTruthy();
  });

  it("an unverifiable seven leg is kept even with no p / fair evidence at all", async () => {
    const leg = mk("1", { skipPriceGuard: true, modelProb: null, marketFair: null, pVote: null });
    const { d, booked } = deps({ fetchFails: true });
    const res = await bookSlipWithSafety([leg], d, PARAMS);
    expect(res.drops).toEqual([]);
    expect(res.unverified.map((u) => u.eventId)).toEqual(["sr:match:1"]);
    expect(booked).toHaveLength(1);
  });

  it("a seven leg still drops when the market is not offered, or the kickoff is too close", async () => {
    const gone = await bookSlipWithSafety(
      [mk("1", { skipPriceGuard: true })],
      deps({ offered: false }).d,
      PARAMS
    );
    expect(gone.drops[0]?.reason).toBe("BOOK_AS_NOT_OFFERED");
    const near = mk("2", {
      skipPriceGuard: true,
      kickoffUtc: new Date(NOW.getTime() + 3 * 60_000).toISOString(),
    });
    const res = await bookSlipWithSafety([near], deps({}).d, PARAMS);
    expect(res.drops[0]?.reason).toBe("KICKOFF_TOO_CLOSE");
  });
});

/* ═══════════════════ the board re-price skips every price gate ═════════════════ */

describe("§23.2 board re-price of a seven-file row", () => {
  const deps = (live: Json, seven: boolean): RepriceDeps => ({
    fetchEventData: async () => ({ data: live, reason: null }),
    resolveLive: (data, target) => {
      const res = resolveSelection(data as never, target as never);
      return res.matched
        ? { matched: true, liveOdds: res.selection.odds, suspended: false }
        : { matched: false, liveOdds: null, suspended: res.unmatched?.reason === "suspended" };
    },
    mapMarket: (m, s) => mapMarket(m, s),
    evFloorFor: () => 0.02,
    pushAwareEv: (p, pi, odds) => (pi == null ? p * odds - 1 : (p - pi) * odds + pi - 1),
    pushProbOf: () => null,
    isPushCapableMarketType: () => false,
    directive: { ...PARAMS, ...(seven ? { seven: true as const } : {}) },
    now: () => NOW,
  });
  const row = () => {
    const m = sevenMethod([{ n: 1, kind: "over25", slips: ["TOP39"], odds: 1.8 }]);
    const hit = directiveBoardIndex(m).get("sr:match:1|Over/Under Over 2.5");
    return {
      m,
      row: {
        ...boardRepriceRow(
          { market: "Over/Under Over 2.5", home: "Home1", away: "Away1" },
          hit,
          PARAMS.slipRules
        ),
        eventId: "sr:match:1",
        odds: 1.8,
        track: "value",
        staked: true,
        kickoffUtc: KO,
      },
    };
  };

  it("keeps a staked row whose live price fell 30% to under 1.25 (drift, floor, EV floor, value gate all off)", async () => {
    const { row: r } = row();
    const cheap = sevenMethod([{ n: 1, kind: "over25", slips: ["TOP39"], odds: 1.8, live: 1.2 }]);
    const live = liveEvent(cheap, "sr:match:1") as Json;
    expect(live).toBeTruthy();
    const out = await repriceBoardRows([r], deps(live, true));
    expect(out.census.dropped).toEqual([]);
    expect(out.rows).toHaveLength(1);
    expect(out.rows[0]?.liveOdds).toBeCloseTo(1.2, 9);
  });

  it("the same move DOES drop the row when the board is not a seven board (legacy unchanged)", async () => {
    const { row: r } = row();
    const cheap = sevenMethod([{ n: 1, kind: "over25", slips: ["TOP39"], odds: 1.8, live: 1.2 }]);
    const out = await repriceBoardRows([r], deps(liveEvent(cheap, "sr:match:1") as Json, false));
    expect(out.census.dropped.length).toBe(1);
  });

  it("still drops a row that kicks off in under 10 minutes", async () => {
    const { row: r } = row();
    const cheap = sevenMethod([{ n: 1, kind: "over25", slips: ["TOP39"], odds: 1.8 }]);
    const out = await repriceBoardRows(
      [{ ...r, kickoffUtc: new Date(NOW.getTime() + 4 * 60_000).toISOString() }],
      deps(liveEvent(cheap, "sr:match:1") as Json, true)
    );
    expect(out.census.dropped[0]?.reason).toMatch(/kickoff in/);
  });
});

/* ═══════════ contract tolerance: retired price keys are deleted ═══════════════ */

describe("§23 loadBookingSafetyParams on the real seven contract", () => {
  const dirs: string[] = [];
  afterEach(() => {
    for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true });
  });
  /** A repo root whose contract is the real one with `mutate` applied. */
  const withContract = (mutate: (c: Json) => void): string => {
    const dir = mkdtempSync(join(tmpdir(), "oracle-contract-"));
    dirs.push(dir);
    mkdirSync(join(dir, "contract"), { recursive: true });
    const c = JSON.parse(
      readFileSync(join(ROOT, "contract", "method_params.json"), "utf8")
    ) as Json;
    mutate(c);
    writeFileSync(join(dir, "contract", "method_params.json"), JSON.stringify(c));
    return dir;
  };

  it("the real contract is the seven and the price keys are really gone", () => {
    const c = JSON.parse(
      readFileSync(join(ROOT, "contract", "method_params.json"), "utf8")
    ) as Json;
    expect(c.seven).toBe(true);
    // [2026-11-01] `slips.kinds` is the CONTRACT's list; there is no display-only slip any more.
    expect(c.slips.kinds).toEqual([...CONTRACT_SLIP_KINDS]);
    expect([...CONTRACT_SLIP_KINDS]).toEqual([...SLIP_KINDS]);
    expect(c.slips7).toBeUndefined();
    expect(c.booking.odds_min).toBeUndefined();
    expect(c.booking.reprice_min_ratio).toBeUndefined();
    expect(c.caps.max_same_market_per_slip).toBeUndefined();
    expect(c.gates.odds_min).toBeUndefined();
    expect(c.gates.odds_max).toBeUndefined();
  });

  it("the real contract loads as seven without throwing: no eleven rules, the kept keys still read", () => {
    expect(() => loadBookingSafetyParams(ROOT)).not.toThrow();
    expect(PARAMS.slipRules).toBeUndefined();
    expect(PARAMS.maxRounds).toBe(8);
    expect(PARAMS.maxPicks).toBe(39);
    expect(PARAMS.bookingMinMinutes).toBe(10);
    expect(Number.isFinite(PARAMS.maxSameMarketPerSlip)).toBe(true);
  });

  it("treats `slips.kinds` naming the seven as the seven signal even without `seven: true`", () => {
    const root = withContract((c) => {
      delete c.seven;
    });
    expect(() => loadBookingSafetyParams(root)).not.toThrow();
    expect(loadBookingSafetyParams(root).slipRules).toBeUndefined();
  });

  it("a contract that is not a seven contract still throws on a missing price key (strictness kept)", () => {
    const root = withContract((c) => {
      delete c.seven;
      delete c.slips.kinds;
    });
    expect(() => loadBookingSafetyParams(root)).toThrow(/booking\.reprice_min_ratio/);
  });

  it("the frozen pre-2026-10-15 contract (fixtures/eleven_root) still loads the eleven constants", () => {
    const eleven = loadBookingSafetyParams(ELEVEN_ROOT);
    expect(eleven.slipRules).toBeDefined();
    expect(eleven.oddsMin).toBe(1.25);
    expect(eleven.repriceMinRatio).toBe(0.96);
  });
});

/* ═══════════════════ engine seam: contractViolations ═══════════════════════════ */

describe("§23 / B12 contractViolations on the board", () => {
  const row = (marketType: string, n = 1): Json => ({
    eventId: `sr:match:${n}`,
    home: `H${n}`,
    away: `A${n}`,
    marketType,
  });
  it("accepts every Under board row now (2026-10-28 D5: the Under rule is relaxed)", () => {
    expect(
      contractViolations({ selectedTop39: [row("under35", 1), row("under45", 2)], top39: [] })
    ).toEqual([]);
    const v = contractViolations({
      selectedTop39: [row("under25", 1), row("under15", 2)],
      top39: [],
    });
    expect(v.filter((x) => x.includes("Under leg"))).toHaveLength(0);
    expect(v).toEqual([]);
  });
});

/* ═══════════════════ 2026-10-28 D6: <KIND>_CORE codes ═══════════════════════════ */

describe("D6 Core codes: <KIND>_CORE books next to <KIND> (Full), deduped by leg set", () => {
  const entryFor = (m: Json, n: number): Json =>
    (m.slips.TOP39 as Json[]).find((e) => e.eventId === `sr:match:${n}`) as Json;
  const withCore = (m: Json, kind: string, ns: number[]): Json => {
    m.slips[`${kind}_CORE`] = ns.map((n) => entryFor(m, n));
    m.slips_meta[`${kind}_CORE`] = { legs: ns.length, core_of: kind, book_by_default: true };
    return m;
  };
  const specs: Spec[] = [
    { n: 1, kind: "over25", slips: ["TOP39"], odds: 1.8 },
    { n: 2, kind: "btts", slips: ["TOP39"], odds: 1.9 },
    { n: 3, kind: "over15", slips: ["TOP39"], odds: 1.5 },
  ];

  it("methodSlipsOf / slipKeysOf carry the Core key only when it is non-empty AND differs from the Full", () => {
    const m = withCore(sevenMethod(specs), "TOP39", [1, 2]);
    expect(Object.keys(methodSlipsOf(m))).toContain("TOP39_CORE");
    expect(slipKeysOf(m)).toEqual(expect.arrayContaining(["TOP39", "TOP39_CORE"]));
    const same = withCore(sevenMethod(specs), "TOP39", [3, 2, 1]); // same leg set, other order
    expect(slipKeysOf(same)).not.toContain("TOP39_CORE");
    const empty = withCore(sevenMethod(specs), "TOP39", []);
    expect(slipKeysOf(empty)).not.toContain("TOP39_CORE");
    // an old-engine file (no *_CORE) is untouched
    expect(slipKeysOf(sevenMethod(specs))).toEqual([...SLIP_KINDS]);
  });

  it("buildMethodSlipCodes labels them 'Top best 40 (Full)' / 'Top best 40 (Core)'", () => {
    const m = withCore(sevenMethod(specs), "TOP39", [1, 2]);
    const { codes } = buildMethodSlipCodes({
      slips: methodSlipsOf(m),
      slipMeta: {},
      legs: methodLegIndex(m),
    });
    expect(codes.find((c) => c.kind === "TOP39")?.label).toBe("Top best 40 (Full) (3)");
    const core = codes.find((c) => c.kind === "TOP39_CORE");
    expect(core?.label).toBe("Top best 40 (Core) (2)");
    expect(core?.legs).toHaveLength(2);
  });

  it("bookDirectiveSlips books Core AND Full as two tickets with their own codes", async () => {
    const m = withCore(sevenMethod(specs), "TOP39", [1, 2]);
    const out = await bookDirectiveSlips({
      method: m,
      verify: null,
      params: PARAMS,
      deps: harness(m).deps,
    });
    expect(out.tickets.map((t) => t.kind)).toEqual(["TOP39", "TOP39_CORE"]);
    const [full, core] = out.tickets;
    expect(full?.legCount).toBe(3);
    expect(core?.legCount).toBe(2);
    expect(core?.label).toBe("Top best 40 (Core) (2)");
    expect(full?.code).not.toBe(core?.code);
  });

  it("a Core identical to its Full is booked once", async () => {
    const m = withCore(sevenMethod(specs), "TOP39", [1, 2, 3]);
    const out = await bookDirectiveSlips({
      method: m,
      verify: null,
      params: PARAMS,
      deps: harness(m).deps,
    });
    expect(out.tickets.map((t) => t.kind)).toEqual(["TOP39"]);
    expect(out.tickets[0]?.label).toBe("Top best 40 (3)");
  });

  it("a verifier-dropped fixture leaves the Core too (methodSlips stamping)", () => {
    const m = withCore(sevenMethod(specs), "TOP39", [1, 2]);
    const dropped = new Map([["sr:match:1", "verifier DROP"]]);
    const codes = buildMethodSlipCodes({
      slips: methodSlipsOf(m),
      legs: methodLegIndex(m),
      exclude: dropped,
    }).codes;
    expect(codes.find((c) => c.kind === "TOP39_CORE")?.legs.map((l) => l.eventId)).toEqual([
      "sr:match:2",
    ]);
  });

  it("TOP39 may carry 40 legs; BTTS_GG stops at 40; allowUnder keeps an Under 2.5 leg", () => {
    const many: Spec[] = Array.from({ length: 41 }, (_, i) => ({
      n: i + 1,
      kind: "over25" as const,
      slips: ["TOP39", "BTTS_GG"],
      odds: 1.9,
    }));
    const m = sevenMethod(many);
    const { codes } = buildMethodSlipCodes({
      slips: methodSlipsOf(m),
      slipMeta: {},
      legs: methodLegIndex(m),
    });
    expect(codes.find((c) => c.kind === "TOP39")?.legs).toHaveLength(40);
    expect(codes.find((c) => c.kind === "BTTS_GG")?.legs).toHaveLength(40);
    const u = sevenMethod([{ n: 1, kind: "under25", slips: ["TOP39"], odds: 2 }]);
    const run = (allowUnder: boolean) =>
      buildMethodSlipCodes({
        slips: methodSlipsOf(u),
        legs: methodLegIndex(u),
        ...(allowUnder ? { allowUnder } : {}),
      }).codes.find((c) => c.kind === "TOP39")?.legs.length ?? 0;
    expect(run(false)).toBe(0);
    expect(run(true)).toBe(1);
  });
});

/* ═══════════════ v6 phase 1: slip_order, derived keys, slip_layout ═════════════ */

describe("v6 phase 1: slip_order and derived slip keys", () => {
  const specs: Spec[] = Array.from({ length: 14 }, (_, i) => ({
    n: i + 1,
    kind: "btts" as const,
    slips: ["TOP39", "BTTS_GG"],
    odds: 1.5,
  }));
  const entries = (m: Json, ns: number[]): Json[] =>
    ns.map((n) => (m.slips.TOP39 as Json[]).find((e) => e.eventId === `sr:match:${n}`) as Json);
  const range = (a: number, b: number): number[] =>
    Array.from({ length: b - a + 1 }, (_, i) => a + i);
  /** Today's walk over the keys the method file actually holds. */
  const todayOrder = (m: Json): string[] =>
    SLIP_KINDS.flatMap((k) => [k, `${k}_CORE`]).filter((k) => k in m.slips);
  const withCore = (m: Json): Json => {
    m.slips.TOP39_CORE = entries(m, [1, 2]);
    m.slips_meta.TOP39_CORE = { legs: 2, core_of: "TOP39", book_by_default: true };
    return m;
  };
  const withLadder = (m: Json, key: string, ns: number[]): Json => {
    m.slips[key] = entries(m, ns);
    m.slips_meta[key] = {
      legs: ns.length,
      derived_of: "TOP39",
      derived_rule: { first: ns.length },
      label: `Top best 40 (Top ${ns.length})`,
      book_by_default: true,
    };
    m.slip_order = [...todayOrder(m), key];
    return m;
  };
  const kindsOf = async (m: Json, verify: unknown = null): Promise<string[]> =>
    (
      await bookDirectiveSlips({ method: m, verify, params: PARAMS, deps: harness(m).deps })
    ).tickets.map((t) => t.kind);

  it("key order is unchanged for today's files, with and without a slip_order equal to today's order", async () => {
    for (const make of [() => sevenMethod(SPECS), () => withCore(sevenMethod(specs))]) {
      const plain = make();
      const ordered = { ...make(), slip_order: todayOrder(make()) };
      expect(slipKeysOf(ordered)).toEqual(slipKeysOf(plain));
      expect(Object.keys(methodSlipsOf(ordered))).toEqual(Object.keys(methodSlipsOf(plain)));
      expect(Object.keys(methodSlipMetaOf(ordered))).toEqual(Object.keys(methodSlipMetaOf(plain)));
      expect(await kindsOf(ordered)).toEqual(await kindsOf(plain));
    }
    expect(
      slipKeysOf({ ...sevenMethod(SPECS), slip_order: todayOrder(sevenMethod(SPECS)) })
    ).toEqual([...SLIP_KINDS]);
  });

  it("derivedBaseOf / isCoreKind: today's keys unchanged; TOP<N> resolves; meta derived_of wins", () => {
    expect(isCoreKind("TOP39_CORE")).toBe(true);
    expect(isCoreKind("BANKERS_CORE")).toBe(false);
    expect(isCoreKind("TOP39_TOP3")).toBe(false);
    expect(derivedBaseOf("TOP39_TOP3")).toBe("TOP39");
    expect(derivedBaseOf("EVENING_KO_CORE")).toBe("EVENING_KO");
    expect(derivedBaseOf("ELITE_BANKERS")).toBeNull();
    expect(derivedBaseOf("RANDOM_25")).toBeNull();
    expect(derivedBaseOf("MULTISCORE_TOP2")).toBeNull();
    expect(
      derivedBaseOf("MULTISCORE_TOP2", {
        MULTISCORE: {},
        MULTISCORE_TOP2: { derived_of: "MULTISCORE" },
      })
    ).toBe("MULTISCORE");
    expect(isDerivedKind("TOP39_TOP3")).toBe(true);
    expect(baseKindOf("TOP39_TOP3")).toBe("TOP39");
    expect(baseKindOf("TOP39")).toBe("TOP39");
  });

  it("TOP39_TOP3 in slip_order books under TOP39's ceiling, verifier drops and booking rules", async () => {
    const m = withLadder(sevenMethod(specs), "TOP39_TOP13", range(1, 13));
    m.slips_meta.TOP39.max_legs = 39;
    expect(slipKeysOf(m)).toEqual([...todayOrder(m), "TOP39_TOP13", ...SLIP_KINDS_THEMED]);
    // booking rules: TOP39 is cap-exempt, so 13 legs of one cap_type all stay (12 otherwise)
    const codes = buildMethodSlipCodes({
      slips: methodSlipsOf(m),
      slipMeta: methodSlipMetaOf(m),
      legs: methodLegIndex(m),
      kinds: ["TOP39_TOP13"],
    }).codes;
    expect(codes[0]?.legs).toHaveLength(13);
    expect(codes[0]?.label).toBe("Top best 40 (Top 13) (13)");
    // ceiling: TOP39's own meta max_legs applies to the rung
    m.slips_meta.TOP39.max_legs = 3;
    const capped = buildMethodSlipCodes({
      slips: methodSlipsOf(m),
      slipMeta: methodSlipMetaOf(m),
      legs: methodLegIndex(m),
      kinds: ["TOP39_TOP13"],
    }).codes[0];
    expect(capped?.legs).toHaveLength(3);
    expect(capped?.dropped?.[0]?.reason).toBe("over the 3-leg ceiling for TOP39");
    // verifier: a TOP39 slip-leg DROP also leaves the rung
    const t = withLadder(sevenMethod(specs), "TOP39_TOP3", [1, 2, 3]);
    const verify = {
      slip_legs: [
        {
          slip: "TOP39",
          eventId: "sr:match:1",
          type_key: "GG/NG Yes",
          verdict: "DROP",
          reasons: ["x"],
        },
      ],
    };
    const out = await bookDirectiveSlips({
      method: t,
      verify,
      params: PARAMS,
      deps: harness(t).deps,
    });
    const rung = out.tickets.find((x) => x.kind === "TOP39_TOP3");
    expect(rung?.legCount).toBe(2);
    expect(rung?.label).toBe("Top best 40 (Top 3) (2)");
    expect(rung?.verifierDropped.map((d) => d.reason)).toEqual(["verifier DROP (slip leg): x"]);
  });

  it("a rung equal to the Full or to an earlier rung is booked once; an empty rung is skipped", () => {
    const m = withLadder(sevenMethod(specs), "TOP39_TOP3", [1, 2, 3]);
    m.slips.TOP39_TOP5 = entries(m, [3, 2, 1]); // same leg set as TOP39_TOP3
    m.slips.TOP39_TOP20 = entries(m, range(1, 14)); // same as the Full
    m.slips.TOP39_TOP10 = [];
    m.slip_order = [...todayOrder(m), "TOP39_TOP3", "TOP39_TOP5", "TOP39_TOP10", "TOP39_TOP20"];
    expect(slipKeysOf(m).filter((k) => k.startsWith("TOP39"))).toEqual(["TOP39", "TOP39_TOP3"]);
  });

  it("MULTISCORE_TOP2 is accepted when slip_order lists it and its meta names the base", () => {
    const m = sevenMethod(specs);
    m.slips.MULTISCORE = entries(m, [1, 2, 3]);
    m.slips.MULTISCORE_TOP2 = entries(m, [1, 2]);
    m.slips_meta.MULTISCORE = { label: "Multiscore", max_legs: 5, book_by_default: true };
    m.slips_meta.MULTISCORE_TOP2 = {
      derived_of: "MULTISCORE",
      derived_rule: { first: 2 },
      label: "Multiscore (Top 2)",
      max_legs: 2,
    };
    m.slips.FOO_TOP3 = entries(m, [1]); // unknown base, no meta: ignored
    m.slip_order = [...todayOrder(m), "MULTISCORE", "MULTISCORE_TOP2", "FOO_TOP3"];
    expect(slipKeysOf(m).slice(-6)).toEqual([
      "MULTISCORE",
      "MULTISCORE_TOP2",
      ...SLIP_KINDS_THEMED,
    ]);
    expect(Object.keys(methodSlipsOf(m))).toEqual([
      ...todayOrder(m),
      "MULTISCORE",
      "MULTISCORE_TOP2",
    ]);
    const codes = buildMethodSlipCodes({
      slips: methodSlipsOf(m),
      slipMeta: methodSlipMetaOf(m),
      legs: methodLegIndex(m),
      kinds: ["MULTISCORE", "MULTISCORE_TOP2"],
    }).codes;
    expect(codes.map((c) => c.label)).toEqual(["Multiscore (3)", "Multiscore (Top 2) (2)"]);
    expect(slipCeiling("MULTISCORE" as never, m.slips_meta.MULTISCORE)).toBe(5);
    expect(slipCeiling("MULTISCORE" as never, undefined)).toBe(BOOKING_CODE_MAX_LEGS);
  });

  it("ORACLE_SLIP_ORDER=off restores today's walk", () => {
    const m = withLadder(withCore(sevenMethod(specs)), "TOP39_TOP3", [1, 2, 3]);
    const prior = process.env.ORACLE_SLIP_ORDER;
    process.env.ORACLE_SLIP_ORDER = "off";
    try {
      expect(slipKeysOf(m)).toEqual(slipKeysOf({ ...m, slip_order: undefined }));
      expect(slipKeysOf(m)).not.toContain("TOP39_TOP3");
      expect(Object.keys(methodSlipsOf(m))).not.toContain("TOP39_TOP3");
    } finally {
      if (prior === undefined) delete process.env.ORACLE_SLIP_ORDER;
      else process.env.ORACLE_SLIP_ORDER = prior;
    }
    expect(slipKeysOf(m)).toContain("TOP39_TOP3");
  });

  it("a slip_order missing a key today's walk would build is ignored (no silent drop)", () => {
    const m = withCore(sevenMethod(specs));
    const today = slipKeysOf(m);
    expect(today).toContain("TOP39_CORE");
    for (const order of [[], ["BTTS_GG", "TOP39"], ["TOP39", "TOP39_TOP3"]]) {
      const o = { ...m, slip_order: order };
      expect(slipKeysOf(o)).toEqual(today);
      expect(Object.keys(methodSlipsOf(o))).toEqual(Object.keys(methodSlipsOf(m)));
      expect(Object.keys(methodSlipMetaOf(o))).toEqual(Object.keys(methodSlipMetaOf(m)));
    }
  });

  it("engine slip maths are used only from slip_layout ladder-v1 on", async () => {
    const hit = async (layout: string | undefined, verify: unknown = null) => {
      const m = sevenMethod(specs);
      m.slips_meta.TOP39.p_joint = 0.0123;
      m.slips_meta.TOP39.fair_joint = 0.0045;
      if (layout) m.slip_layout = layout;
      const out = await bookDirectiveSlips({
        method: m,
        verify,
        params: PARAMS,
        deps: harness(m).deps,
      });
      return out.tickets.find((t) => t.kind === "TOP39");
    };
    const core = await hit("core-v1");
    expect(core?.hitProbModel).toBe((await hit(undefined))?.hitProbModel);
    expect(core?.hitProbModel).not.toBe(0.0123);
    const ladder = await hit("ladder-v1");
    expect(ladder?.hitProbModel).toBe(0.0123);
    expect(ladder?.hitProbFair).toBe(0.0045);
    // a verifier DROP changes the ticket: its own maths, not the planned slip's
    const drop = {
      slip_legs: [
        {
          slip: "TOP39",
          eventId: "sr:match:1",
          type_key: "GG/NG Yes",
          verdict: "DROP",
          reasons: ["x"],
        },
      ],
    };
    const dropped = await hit("ladder-v1", drop);
    expect(dropped?.legCount).toBe(13);
    expect(dropped?.hitProbModel).not.toBe(0.0123);
    expect(dropped?.hitProbModel).toBe((await hit("core-v1", drop))?.hitProbModel);
    expect(dropped?.hitProbFair).not.toBe(0.0045);
  });
});

/* ═══════════════════ delivery caption with seven codes ═════════════════════════ */

describe("§23 caption with the seven slips", () => {
  const slip = (kind: CaptionSlip["kind"], i: number): CaptionSlip => ({
    kind,
    label: `${SLIP_NAMES[kind]} (${i + 3})`,
    legs: i + 3,
    combinedOdds: 12.34 + i,
    code: `CODE${i}XYZ`,
    reason: null,
    hitProbModel: 0.05,
  });
  const base = (slips: CaptionSlip[]) => ({
    date: "2026-10-15",
    picks: 39,
    maxPicks: 39,
    valueCount: 20,
    bankerCount: 5,
    pivotCount: 0,
    slips,
    verifierStatus: "ALL CHECKS PASS",
    dataHealth: "xG 80% · odds fresh",
    coverageAlerts: 0,
    analystStatus: "opus-5.5 reviewed 39 legs",
    bestValue: { fixture: "A v B", market: "Over 2.5", odds: 1.8, ev: 0.07 },
    yesterday: { wins: 20, losses: 10, pushes: 1, roi: 0.12 },
  });

  it("prints all seven in owner order with their names and codes, within 1024 characters", () => {
    const slips = SLIP_KINDS_SEVEN.map((k, i) => slip(k, i));
    const caption = formatDeliveryCaption(base(slips) as never);
    expect(caption.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    const at = SLIP_KINDS_SEVEN.map((k) => caption.indexOf(`${SLIP_NAMES[k]} (`));
    for (const i of at) expect(i).toBeGreaterThan(-1);
    expect([...at].sort((a, b) => a - b)).toEqual(at); // owner order
    for (let i = 0; i < 7; i++) expect(caption).toContain(`CODE${i}XYZ`);
  });

  it("still fits with the long reasons of a bad day (short names, then shed tail), codes never shed", () => {
    const slips = SLIP_KINDS_SEVEN.map((k, i) => ({
      ...slip(k, i),
      code: null,
      reason: "booking safety: 12 legs dropped, max_rounds (8) exhausted - no code shipped",
    })) as CaptionSlip[];
    slips[1] = slip("TOP39", 1);
    const caption = formatDeliveryCaption(base(slips) as never);
    expect(caption.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    expect(caption).toContain("CODE1XYZ");
  });

  it("has a short name for every seven kind", () => {
    for (const k of SLIP_KINDS_SEVEN) expect(CAPTION_SHORT_NAMES[k]).toBeTruthy();
  });

  it("[v6 phase 1] a TOP39_TOP5 line takes TOP39's emoji and its meta label; a Core line is unchanged", () => {
    const rung = {
      ...slip("TOP39", 0),
      kind: "TOP39_TOP5" as CaptionSlip["kind"],
      label: "Top best 40 (Top 5)",
      legs: 5,
      code: "RUNG5X",
    };
    const core = {
      ...slip("TOP39", 1),
      kind: "TOP39_CORE" as CaptionSlip["kind"],
      label: "Top best 40 (Core)",
    };
    const lines = formatDeliveryCaption(base([rung, core]) as never).split("\n");
    expect(lines).toContain("🎟 Top best 40 (Top 5) (5) — RUNG5X · @12.34");
    expect(lines).toContain("• Top best 40 (Core) (4) — CODE1XYZ · @13.34");
    // an omission row labelled with the raw key is named from the suffix
    const omitted = { ...rung, label: "TOP39_TOP5", code: null, omitted: "no qualifying legs" };
    expect(formatDeliveryCaption(base([omitted]) as never)).toContain(
      "🎟 Top best 40 (Top 5) (5) — no qualifying legs today"
    );
  });
});

describe("[2026-10-29 D11] bookingMaxPicks: only Top best 40 may pass the contract's 39-pick cap", () => {
  it("TOP39 gets 40, every other kind keeps the contract value, a larger contract value is never lowered", async () => {
    const { bookingMaxPicks, TOP_BEST_MAX_LEGS } = await import("../src/slipPolicy.js");
    expect(TOP_BEST_MAX_LEGS).toBe(40);
    expect(bookingMaxPicks("TOP39", 39)).toBe(40);
    expect(bookingMaxPicks("TOP39", 45)).toBe(45);
    // [2026-11-01] every kind may pass the contract cap up to its own SLIP_MAX_LEGS ceiling
    expect(bookingMaxPicks("ELITE_BANKERS", 39)).toBe(39);
    expect(bookingMaxPicks("GOALS_ONLY", 39)).toBe(50);
    expect(bookingMaxPicks("RANDOM_25", 39)).toBe(39);
    for (const kind of [
      "BTTS_GG",
      "CORNERS_OVER",
      "MORNING_KO",
      "EVENING_KO",
      "HALVES",
      "RESULTS",
    ]) {
      expect(bookingMaxPicks(kind, 39)).toBe(40);
    }
  });
});

describe("[2026-11-04 owner decision Q5] LOWCONF, the Lower confidence code", () => {
  it("is a booked themed kind: in SLIP_KINDS and the contract set, named, 40 legs, type-cap exempt, short caption name", () => {
    expect(SLIP_KINDS).toContain("LOWCONF");
    expect(CONTRACT_SLIP_KINDS).toContain("LOWCONF");
    expect(SLIP_KINDS).toHaveLength(11);
    expect(SLIP_NAMES.LOWCONF).toBe("Lower confidence");
    expect(CAPTION_SLIP_NAMES.LOWCONF).toBe("Lower confidence");
    expect(CAPTION_SHORT_NAMES.LOWCONF).toBe("Lower conf.");
    expect(SLIP_MAX_LEGS.LOWCONF).toBe(40);
    expect(slipCeiling("LOWCONF", { max_legs: 45 })).toBe(40);
    expect(isTypeCapExempt("LOWCONF", { marketType: "match_result" })).toBe(true);
    expect(isSevenKind("LOWCONF")).toBe(false);
  });

  it("a method file's LOWCONF slip is read like any other slip (an empty LOWCONF_CORE is not a code)", () => {
    const leg = { eventId: "sr:match:9", type_key: "Over/Under Over 1.5", odds: 1.4 };
    const file: MethodFileLike = {
      method: { seven: true },
      slips: { TOP39: [], LOWCONF: [leg], LOWCONF_CORE: [] },
    } as unknown as MethodFileLike;
    expect(slipKindsOf(file)).toContain("LOWCONF");
    expect(methodSlipsOf(file).LOWCONF).toHaveLength(1);
  });

  it("the contract lists LOWCONF as a booked kind with its label and 40-leg maximum", () => {
    const P = JSON.parse(readFileSync(join(ROOT, "contract", "method_params.json"), "utf-8"));
    expect(P.slips.kinds).toContain("LOWCONF");
    expect(P.slips.labels.LOWCONF).toBe("Lower confidence");
    expect(P.slips.max_legs.LOWCONF).toBe(40);
    expect(P.slips.booked.LOWCONF).toBe(true);
  });
});
