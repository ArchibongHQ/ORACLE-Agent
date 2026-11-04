/**
 * [§18, METHOD_VERSION 2026-10-12.2] The daily slips (the ELEVEN plus CORNERS): kinds, booking rules,
 * live re-price, per-slip artifact and delivery caption.
 *
 * Plain English: the Python method writes eleven slips (ELITE ... DC12), every one
 * booked by default with at most 39 legs. These tests build an eleven-slip method
 * file in memory and check what the runtime does with it: which odds floor and
 * gate each leg is held to, which legs skip the per-market-type cap, what the live
 * re-price drops, what the booking artifact says about the legs that were really
 * booked, and what the caption prints. No network: the SportyBet layer is an
 * in-memory book built from each leg's own `book_as`.
 */
import {
  bindPick,
  mapMarket,
  type fetchEventData as realFetch,
  resolveSelection,
} from "@oracle/booking";
import { describe, expect, it } from "vitest";
import {
  CAPTION_MAX_CHARS,
  CAPTION_SLIP_NAMES,
  type CaptionSlip,
  formatDeliveryCaption,
} from "../src/deliveryCaption.js";
import {
  type BookingSafetyParams,
  loadBookingSafetyParams,
  type SafetyLeg,
  slipGateVerdict,
} from "../src/reprice.js";
import {
  ALL_SLIP_KINDS,
  BOOKING_CODE_MAX_LEGS,
  buildMethodSlipCodes,
  isElevenKind,
  isTypeCapExempt,
  legBookingRules,
  type MethodFileLike,
  methodLegIndex,
  methodSlipMetaOf,
  methodSlipsOf,
  SLIP_KINDS_ELEVEN,
  SLIP_KINDS_LEGACY,
  SLIP_MAX_LEGS,
  SLIP_NAMES,
  shouldBookSlip,
  slipCeiling,
  slipKindsOf,
} from "../src/slipPolicy.js";
import {
  bookDirectiveSlips,
  type DirectiveBookingDeps,
  directiveBookingArtifact,
} from "../src/top39Pipeline.js";
import { ELEVEN_ROOT } from "./fixtures/elevenRoot.js";

// biome-ignore lint/suspicious/noExplicitAny: loose fixture JSON
type Json = Record<string, any>;
const params: BookingSafetyParams = loadBookingSafetyParams(ELEVEN_ROOT); // frozen pre-2026-10-15 constants
const NOW = new Date("2026-10-12T09:25:00Z");
const KO = "2026-10-12T18:00:00Z";

/* ── fixture: an eleven-slip method file ─────────────────────────────────────── */

interface CandSpec {
  n: number; // fixture number
  slip: string[]; // slips this candidate is a leg of
  kind:
    | "over15"
    | "over25"
    | "over05"
    | "home"
    | "dc12"
    | "ah"
    | "draw"
    | "bhu"
    | "corners_total"
    | "corners_home";
  odds: number;
  fair: number;
  pVote: number;
  goalRich?: boolean;
  ko?: string;
  /** the live two-way book: complement odds, so `fair_live` can be computed */
  live?: { odds: number; other: number };
  /** optional cap_type suffix (BHU legs share one cap_type by default) */
  capSuffix?: string;
}

function candidate(s: CandSpec): Json {
  const base = {
    odds: s.odds,
    fair: s.fair,
    p: s.pVote - 0.01,
    p_vote: s.pVote,
    edge_vote: +(s.pVote - s.fair).toFixed(6),
    edge: +(s.pVote - 0.01 - s.fair).toFixed(6),
    tier: "STRONG",
    green: ["Season", "Recent5"],
    push: 0,
  };
  const book = (market_name: string, specifier: string, selection_desc: string, other: string) => ({
    market_name,
    specifier,
    selection_desc,
    odds: s.live?.odds ?? s.odds,
    ...(s.live ? { _other: { desc: other, odds: s.live.other } } : {}),
  });
  switch (s.kind) {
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
    case "over05":
      return {
        ...base,
        type_key: "Over/Under Over 0.5",
        cat: "Over/Under",
        side: "Over 0.5",
        market_id: "ou_o05",
        cap_type: "Over/Under|total=0.5",
        contract_market_type: "over05",
        book_as: book("Over/Under", "total=0.5", "Over 0.5", "Under 0.5"),
      };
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
    case "home":
      return {
        ...base,
        type_key: "1X2 Home",
        cat: "1X2",
        side: "Home",
        market_id: "x12_h",
        cap_type: "1X2|",
        contract_market_type: "match_result",
        book_as: book("1X2", "", "Home", "Away"),
      };
    case "draw":
      return {
        ...base,
        type_key: "1X2 Draw",
        cat: "1X2",
        side: "Draw",
        market_id: "x12_d",
        cap_type: "1X2|",
        contract_market_type: "match_result_draw",
        book_as: book("1X2", "", "Draw", "Home"),
      };
    case "dc12":
      return {
        ...base,
        type_key: "Double Chance Home or Away",
        cat: "Double Chance",
        side: "Home or Away",
        market_id: "dc_12",
        cap_type: "Double Chance|",
        contract_market_type: "dc_12",
        book_as: book("Double Chance", "", "Home or Away", "Home or Draw"),
        dc12_screen: {
          checks: { C1: "pass", C2: "pass", C3: "na", C4: "pass", C5: "pass" },
          score: 4,
          evaluable: 4,
          passed: true,
          fair_draw: 0.2,
        },
      };
    // [review F2] The REAL §20.10 corner candidate shape (method_2026-10-12.json,
    // record sr:match:67126802): no contract_market_type / tier / push / green;
    // cat = the SportyBet market name, type_key = name + " Over L". These live
    // ONLY under `record.corners.candidates` (see `elevenMethod`).
    case "corners_total":
    case "corners_home": {
      const [name, subject, line, id] =
        s.kind === "corners_total"
          ? ["Corners - Over/Under", "T", 6.5, "cor_t_o65"]
          : ["Home Team Total Corners", "H", 3.5, "cor_h_o35"];
      return {
        market_id: id,
        cat: name,
        side: `Over ${line}`,
        subject,
        line,
        type_key: `${name} Over ${line}`,
        cap_type: `${name}|total=${line}`,
        market_name: name,
        specifier: `total=${line}`,
        selection_desc: `Over ${line}`,
        book_as: book(name, `total=${line}`, `Over ${line}`, `Under ${line}`),
        odds: s.odds,
        fair: s.fair,
        fair_prop: s.fair,
        p_raw: s.pVote,
        p_vote: s.pVote,
        p: s.pVote - 0.01,
        g: +(s.pVote - s.fair).toFixed(6),
        ev: +((s.pVote - 0.01) * s.odds - 1).toFixed(6),
        green_groups: ["Recent5", "SeasonTable"],
        opposing_groups: [],
        group_share: 1,
        why_not: null,
        qualifies: true,
      };
    }
    case "ah":
      return {
        ...base,
        type_key: "Asian Handicap Home (-0.5)",
        cat: "Asian Handicap",
        side: "Home (-0.5)",
        market_id: "ah_h_m05",
        cap_type: "Asian Handicap|",
        contract_market_type: "ah_home_minus05",
        book_as: book("Asian Handicap", "hcp=-0.5", "Home (-0.5)", "Away (+0.5)"),
      };
    case "bhu":
      return {
        ...base,
        type_key: "Both Halves Under 1.5 No",
        cat: "Both Halves Under 1.5",
        side: "No",
        market_id: "bhu15_no",
        cap_type: `Both Halves Under 1.5|${s.capSuffix ?? ""}`,
        contract_market_type: "bh_under15_no",
        book_as: book("Both Halves Under X.5", "total=1.5", "No", "Yes"),
      };
  }
}

/** Build the eleven-slip method file from candidate specs (records keyed by fixture number). */
function elevenMethod(
  specs: CandSpec[],
  slipOverrides: Record<string, Json[]> = {}
): MethodFileLike & Json {
  const recs = new Map<number, Json>();
  const slips: Record<string, Json[]> = Object.fromEntries(SLIP_KINDS_ELEVEN.map((k) => [k, []]));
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
        labels: { goal_rich: !!s.goalRich, senior: true },
        status: "PICK",
        pick: null,
        candidates: [] as Json[],
        corners: { eligible: true, reason: null, candidates: [] as Json[] },
      } as Json);
    // [§20.10] corner candidates are written ONLY under `corners.candidates`;
    // a corners-only record has no pick (the real 10-12 shape).
    const isCorner = s.kind === "corners_total" || s.kind === "corners_home";
    const list: Json[] = isCorner ? rec.corners.candidates : rec.candidates;
    if (!isCorner && !rec.pick) rec.pick = c;
    if (!list.some((x: Json) => x.type_key === c.type_key)) list.push(c);
    recs.set(s.n, rec);
    for (const k of s.slip) {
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
  Object.assign(slips, slipOverrides);
  const meta: Json = {};
  for (const [k, legs] of Object.entries(slips)) {
    meta[k] = {
      max_legs: 39,
      legs: legs.length,
      fair_joint: legs.length ? legs.reduce((a, l) => a * l.fair, 1) : null,
      p_joint: legs.length ? legs.reduce((a, l) => a * l.p, 1) : null,
      total_odds: legs.length ? legs.reduce((a, l) => a * l.odds, 1) : null,
      book_by_default: true,
    };
  }
  return { METHOD_VERSION: "2026-10-12.2", records: [...recs.values()], slips, slips_meta: meta };
}

/** One candidate per slip with sensible numbers, so every one of the thirteen books. */
const BASE_SPECS: CandSpec[] = [
  {
    n: 1,
    slip: ["ELITE", "MORNING", "RANDOM"],
    kind: "home",
    odds: 1.5,
    fair: 0.64,
    pVote: 0.75,
    ko: "2026-10-12T11:00:00Z",
  },
  {
    n: 2,
    slip: ["GOALS_RICH", "EVENING", "RANDOM"],
    kind: "over25",
    odds: 1.7,
    fair: 0.55,
    pVote: 0.62,
    goalRich: true,
  },
  { n: 3, slip: ["OVER15"], kind: "over15", odds: 1.05, fair: 0.93, pVote: 0.94, goalRich: true },
  { n: 4, slip: ["AH", "EVENING"], kind: "ah", odds: 1.9, fair: 0.5, pVote: 0.58 },
  { n: 5, slip: ["INSURANCE"], kind: "home", odds: 1.4, fair: 0.68, pVote: 0.75 },
  { n: 6, slip: ["LONGSHOTS", "EVENING"], kind: "draw", odds: 2.4, fair: 0.38, pVote: 0.46 },
  { n: 7, slip: ["GOALS_FAV"], kind: "over05", odds: 1.08, fair: 0.9, pVote: 0.93, goalRich: true },
  { n: 8, slip: ["DC12"], kind: "dc12", odds: 1.3, fair: 0.74, pVote: 0.78 },
  { n: 9, slip: ["CORNERS"], kind: "corners_total", odds: 1.5, fair: 0.62, pVote: 0.7 },
  {
    n: 10,
    slip: ["BHU15_NO"],
    kind: "bhu",
    odds: 1.3,
    fair: 0.7,
    pVote: 0.78,
    live: { odds: 1.3, other: 3.5 },
  },
];

/* ── an in-memory SportyBet book from `book_as` ──────────────────────────────── */

function liveEvent(
  method: Json,
  eventId: string,
  koOverride?: Record<string, string>
): Json | null {
  const rec = (method.records as Json[]).find((r) => r.eventId === eventId);
  if (!rec) return null;
  const markets = new Map<string, Json>();
  for (const c of [rec.pick, ...rec.candidates, ...(rec.corners?.candidates ?? [])].filter(
    Boolean
  )) {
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
        odds: String(b.odds ?? c.odds),
      });
    }
    if (b._other && !m.outcomes.some((o: Json) => o.desc === b._other.desc)) {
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
    estimateStartTime: Date.parse(koOverride?.[eventId] ?? rec.kickoff_utc),
    markets: [...markets.values()],
  };
}

function harness(method: Json, opts: { ko?: Record<string, string>; failBind?: Set<string> } = {}) {
  const calls: Array<Array<{ eventId?: string }>> = [];
  const fetchEventData = (async (eventId: string) => {
    const data = liveEvent(method, eventId, opts.ko);
    return data ? { data, reason: null } : { data: null, reason: "http_404" };
  }) as unknown as typeof realFetch;
  const bookAccumulator = (async (picks: Array<Json>) => {
    calls.push(picks.map((p) => ({ eventId: p.eventId })));
    const bookedLegs: Json[] = [];
    const unmatched: Json[] = [];
    let total = 1;
    for (const pick of picks) {
      const data = liveEvent(method, pick.eventId, opts.ko);
      const res =
        data && !opts.failBind?.has(pick.eventId) ? bindPick(data as never, pick as never) : null;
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
    const code = `CODE${calls.length}`;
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
  return { deps, calls };
}

const ticket = (out: Awaited<ReturnType<typeof bookDirectiveSlips>>, kind: string) =>
  out.tickets.find((t) => t.kind === kind);

/* ═══════════════════════════ slipPolicy ═══════════════════════════════════════ */

describe("§18 kinds, names, ceilings", () => {
  it("the thirteen slips, in delivery order, each with a plain-English name and a 39-leg ceiling", () => {
    // [§23] `SLIP_KINDS` (the current delivery set) is now the seven; the thirteen of
    // 2026-10-14.2 stay as `SLIP_KINDS_ELEVEN` for historical method files.
    expect([...SLIP_KINDS_ELEVEN]).toEqual([
      "ELITE",
      "GOALS_RICH",
      "OVER15",
      "AH",
      "INSURANCE",
      "MORNING",
      "EVENING",
      "LONGSHOTS",
      "RANDOM",
      "GOALS_FAV",
      "DC12",
      "CORNERS",
      "BHU15_NO",
    ]);
    expect(SLIP_NAMES.ELITE).toBe("Elite Gate");
    expect(SLIP_NAMES.GOALS_RICH).toBe("Goals rich");
    expect(SLIP_NAMES.OVER15).toBe("Over 1.5");
    expect(SLIP_NAMES.AH).toBe("Asian Handicap");
    expect(SLIP_NAMES.INSURANCE).toBe("Insurance");
    expect(SLIP_NAMES.MORNING).toBe("Morning kickoffs 10:00-14:00 UTC");
    expect(SLIP_NAMES.EVENING).toBe("Evening kickoffs 14:00+ UTC");
    expect(SLIP_NAMES.LONGSHOTS).toBe("Long shots, odds 1.60+");
    expect(SLIP_NAMES.RANDOM).toBe("Random draw");
    expect(SLIP_NAMES.GOALS_FAV).toBe("Goals favourites, odds under 1.20");
    expect(SLIP_NAMES.DC12).toBe("Double Chance Home or Away");
    expect(SLIP_NAMES.CORNERS).toBe("Corners Only");
    expect(SLIP_NAMES.BHU15_NO).toBe("Both Halves Under 1.5 No");
    expect(CAPTION_SLIP_NAMES).toEqual(SLIP_NAMES);
    for (const k of SLIP_KINDS_ELEVEN) expect(SLIP_MAX_LEGS[k]).toBe(BOOKING_CODE_MAX_LEGS);
    expect(BOOKING_CODE_MAX_LEGS).toBe(50);
    expect(ALL_SLIP_KINDS).toHaveLength(29); // seven + four themed (LOWCONF 2026-11-04) + thirteen + legacy five
  });

  it("a method file is read as eleven-slip by its keys, else as the legacy five", () => {
    expect(slipKindsOf({ slips: { ELITE: [] } })).toEqual(SLIP_KINDS_ELEVEN);
    expect(slipKindsOf({ slips: {}, slips_meta: { DC12: {} } })).toEqual(SLIP_KINDS_ELEVEN);
    expect(slipKindsOf({ slips: { BANKERS: [], FULL: [] } })).toEqual(SLIP_KINDS_LEGACY);
    expect(slipKindsOf({})).toEqual(SLIP_KINDS_LEGACY);
    const m = elevenMethod(BASE_SPECS);
    expect(Object.keys(methodSlipsOf(m))).toEqual([...SLIP_KINDS_ELEVEN]);
    expect(Object.keys(methodSlipMetaOf(m))).toEqual([...SLIP_KINDS_ELEVEN]);
    expect(isElevenKind("DC12")).toBe(true);
    expect(isElevenKind("CORNERS")).toBe(true);
    expect(isElevenKind("FULL")).toBe(false);
  });

  it("every one of the thirteen is booked by default, whatever ORACLE_BOOK_LONG_SHOTS says", () => {
    for (const k of SLIP_KINDS_ELEVEN) {
      expect(shouldBookSlip(k, undefined, false)).toBe(true);
      expect(shouldBookSlip(k, { book_by_default: true }, false)).toBe(true);
    }
    // the legacy long shots are unchanged
    expect(shouldBookSlip("ACCA39", { book_by_default: true }, false)).toBe(false);
    expect(shouldBookSlip("FULL", undefined, true)).toBe(true);
    expect(slipCeiling("ELITE", undefined)).toBe(50);
    expect(slipCeiling("DC12", { max_legs: 20 })).toBe(20);
  });
});

describe("§18.1 / §18.3 / §19.5 per-leg booking rules", () => {
  const k = params.slipRules;
  it("the contract supplies the floors and the gate of each slip", () => {
    expect(k).toBeDefined();
    expect(k?.lowOddsFloor).toBe(1.01);
    expect(k?.goalrichOverFloor).toBe(1.1);
    expect(k?.gateByKind).toMatchObject({
      ELITE: 0.05,
      GOALS_RICH: 0.03,
      OVER15: 0,
      AH: 0.03,
      INSURANCE: 0.03,
      MORNING: 0.03,
      EVENING: 0.03,
      LONGSHOTS: 0.03,
      RANDOM: 0,
      GOALS_FAV: 0,
      DC12: 0,
      CORNERS: 0.03, // corners.slip.g_min
    });
  });

  it("CORNERS keeps booking.odds_min (1.25): no low-odds floor, no goal-rich Over floor", () => {
    const leg = { marketType: null, marketId: "cor_t_o65", goalRich: true }; // real corner leg
    const r = legBookingRules("CORNERS", leg, k as never);
    expect(r.oddsFloor).toBeUndefined();
    expect(r.gateMin).toBe(0.03);
  });

  it("OVER15 and GOALS_FAV may book at odds >= 1.01; every other slip keeps booking.odds_min", () => {
    const leg = { marketType: "over15", marketId: "ou_o15", goalRich: false };
    expect(legBookingRules("OVER15", leg, k as never).oddsFloor).toBe(1.01);
    expect(legBookingRules("GOALS_FAV", leg, k as never).oddsFloor).toBe(1.01);
    expect(legBookingRules("GOALS_RICH", leg, k as never).oddsFloor).toBeUndefined();
    expect(
      legBookingRules("MORNING", { marketType: "match_result" }, k as never).oddsFloor
    ).toBeUndefined();
  });

  it("a goal-rich Over 1.5 / Over 0.5 leg of another slip books at >= 1.10 (§19.5); other markets do not", () => {
    for (const mt of ["over15", "over05", "team_home_over05", "team_away_over05"]) {
      expect(
        legBookingRules("EVENING", { marketType: mt, goalRich: true }, k as never).oddsFloor
      ).toBe(1.1);
      expect(
        legBookingRules("EVENING", { marketType: mt, goalRich: false }, k as never).oddsFloor
      ).toBeUndefined();
    }
    expect(
      legBookingRules("EVENING", { marketType: "over25", goalRich: true }, k as never).oddsFloor
    ).toBeUndefined();
    // the lower of the two floors wins on OVER15 (1.01 < 1.10)
    expect(
      legBookingRules("OVER15", { marketType: "over15", goalRich: true }, k as never).oddsFloor
    ).toBe(1.01);
  });

  it("each slip has its own gate: ELITE 0.05, RANDOM / OVER15 / GOALS_FAV / DC12 0, the rest 0.03", () => {
    const g = (kind: Parameters<typeof legBookingRules>[0]) =>
      legBookingRules(kind, { marketType: "x" }, k as never).gateMin;
    expect([
      g("ELITE"),
      g("RANDOM"),
      g("OVER15"),
      g("GOALS_FAV"),
      g("DC12"),
      g("AH"),
      g("MORNING"),
    ]).toEqual([0.05, 0, 0, 0, 0, 0.03, 0.03]);
    // legacy kinds carry no slip gate: they keep the EV-gate re-check
    expect(
      legBookingRules("BANKERS", { marketType: "over25" }, k as never).gateMin
    ).toBeUndefined();
  });

  it("DC12 (the market, in any slip), OVER15, GOALS_FAV and every goal market skip the per-type cap", () => {
    expect(isTypeCapExempt("DC12", { marketType: "dc_12" })).toBe(true);
    expect(isTypeCapExempt("MORNING", { marketType: "dc_12" })).toBe(true);
    expect(isTypeCapExempt("OVER15", { marketType: "match_result" })).toBe(true);
    expect(isTypeCapExempt("AH", { marketType: "ah_home_minus05" })).toBe(true); // slips.ah.uncapped
    // [2026-11-02] the themed slips (Halves, Defence & Results, Random 25) carry up to 40 legs of one family
    for (const k of ["HALVES", "RESULTS", "RANDOM_25", "LOWCONF"] as const)
      expect(isTypeCapExempt(k, { marketType: "match_result" })).toBe(true);
    expect(isTypeCapExempt("EVENING", { marketType: "ah_home_minus05" })).toBe(false);
    expect(isTypeCapExempt("GOALS_FAV", { marketType: "match_result" })).toBe(true);
    expect(isTypeCapExempt("CORNERS", { marketType: null, marketId: "cor_t_o65" })).toBe(true); // fills to 39
    expect(isTypeCapExempt("EVENING", { marketType: null, marketId: "cor_t_o65" })).toBe(false);
    expect(isTypeCapExempt("EVENING", { marketType: "over25" })).toBe(true);
    expect(isTypeCapExempt("EVENING", { marketType: "match_result" })).toBe(false);
    expect(isTypeCapExempt("FULL", { marketType: "dc_12" })).toBe(false); // legacy slips: unchanged
  });
});

describe("buildMethodSlipCodes for the eleven", () => {
  it("builds the codes in the delivery order with a stated omission for a slip with no legs", () => {
    const m = elevenMethod(BASE_SPECS.filter((s) => s.n !== 8)); // no DC12 leg
    const built = buildMethodSlipCodes({
      slips: methodSlipsOf(m),
      slipMeta: methodSlipMetaOf(m),
      legs: methodLegIndex(m),
    });
    expect(built.codes.map((c) => c.kind)).toEqual(SLIP_KINDS_ELEVEN.filter((x) => x !== "DC12"));
    expect(built.omissions).toEqual(["DC12: the method listed no qualifying legs today"]);
    expect(built.codes.find((c) => c.kind === "ELITE")?.label).toBe("Elite Gate (1)");
  });

  it("DC12 keeps all 14 legs (no per-type cap); a capped market in another slip stops at 12", () => {
    const dc = Array.from({ length: 14 }, (_, i) => ({
      n: 100 + i,
      slip: ["DC12", "MORNING"],
      kind: "dc12" as const,
      odds: 1.3,
      fair: 0.74,
      pVote: 0.78,
    }));
    const homes = Array.from({ length: 14 }, (_, i) => ({
      n: 200 + i,
      slip: ["INSURANCE"],
      kind: "home" as const,
      odds: 1.5,
      fair: 0.6,
      pVote: 0.7,
    }));
    const m = elevenMethod([...dc, ...homes]);
    const built = buildMethodSlipCodes({
      slips: methodSlipsOf(m),
      slipMeta: methodSlipMetaOf(m),
      legs: methodLegIndex(m),
    });
    expect(built.codes.find((c) => c.kind === "DC12")?.legs).toHaveLength(14);
    expect(built.codes.find((c) => c.kind === "MORNING")?.legs).toHaveLength(14); // dc_12 exempt in EVERY slip
    const ins = built.codes.find((c) => c.kind === "INSURANCE");
    expect(ins?.legs).toHaveLength(12);
    expect(ins?.dropped?.[0]?.reason).toContain("cap_type 1X2| already holds 12 legs");
  });

  it("AH keeps 14 legs of the one Asian Handicap type (slips.ah.uncapped), in the policy and the booking safety loop", async () => {
    const ah = Array.from({ length: 14 }, (_, i) => ({
      n: 400 + i,
      slip: ["AH", "EVENING"],
      kind: "ah" as const,
      odds: 1.9,
      fair: 0.5,
      pVote: 0.6,
    }));
    const m = elevenMethod(ah);
    const built = buildMethodSlipCodes({
      slips: methodSlipsOf(m),
      slipMeta: methodSlipMetaOf(m),
      legs: methodLegIndex(m),
    });
    expect(built.codes.find((c) => c.kind === "AH")?.legs).toHaveLength(14);
    expect(built.codes.find((c) => c.kind === "EVENING")?.legs).toHaveLength(12); // other slips stay capped
    const out = await bookDirectiveSlips({
      method: m,
      verify: null,
      params,
      deps: harness(m).deps,
    });
    expect(ticket(out, "AH")?.legCount).toBe(14);
    expect(ticket(out, "EVENING")?.legCount).toBe(12);
  });

  it("the 39-leg ceiling holds for every slip", () => {
    const many = Array.from({ length: 45 }, (_, i) => ({
      n: 300 + i,
      slip: ["GOALS_RICH"],
      kind: "over25" as const,
      odds: 1.7,
      fair: 0.55,
      pVote: 0.62,
      goalRich: true,
    }));
    const m = elevenMethod(many);
    const built = buildMethodSlipCodes({
      slips: methodSlipsOf(m),
      slipMeta: methodSlipMetaOf(m),
      legs: methodLegIndex(m),
    });
    const gr = built.codes.find((c) => c.kind === "GOALS_RICH");
    expect(gr?.legs).toHaveLength(39);
    expect(gr?.dropped?.[0]?.reason).toContain("39-leg ceiling");
  });

  it("[WP1] BHU15_NO books end to end with the thirteenth label", async () => {
    const m = elevenMethod(BASE_SPECS);
    const out = await bookDirectiveSlips({
      method: m,
      verify: null,
      params,
      deps: harness(m).deps,
    });
    const t = ticket(out, "BHU15_NO");
    expect(t?.code).toBeTruthy();
    expect(t?.legCount).toBe(1);
    expect(t?.label).toBe("Both Halves Under 1.5 No (1)");
  });
});

describe("[WP1] the thirteenth slip BHU15_NO", () => {
  const bhuSpecs = (n: number, from: number, spreadCap = false) =>
    Array.from({ length: n }, (_, i) => ({
      n: from + i,
      slip: ["BHU15_NO"],
      kind: "bhu" as const,
      odds: 1.3,
      fair: 0.7,
      pVote: 0.78,
      // the ceiling test needs headroom under the 12-per-type cap
      ...(spreadCap ? { capSuffix: String(i % 8) } : {}),
    }));
  const builtOf = (m: MethodFileLike) =>
    buildMethodSlipCodes({
      slips: methodSlipsOf(m),
      slipMeta: methodSlipMetaOf(m),
      legs: methodLegIndex(m),
    });

  it("is capped at 39 legs like every other slip", () => {
    const built = builtOf(elevenMethod(bhuSpecs(45, 500, true)));
    const bhu = built.codes.find((c) => c.kind === "BHU15_NO");
    expect(bhu?.legs).toHaveLength(39);
    expect(bhu?.dropped?.[0]?.reason).toContain("39-leg ceiling");
  });

  it("the 12-per-type cap applies to BHU legs (BHU is not a goal market)", () => {
    const built = builtOf(elevenMethod(bhuSpecs(14, 600)));
    const bhu = built.codes.find((c) => c.kind === "BHU15_NO");
    expect(bhu?.legs).toHaveLength(12);
    expect(bhu?.dropped?.[0]?.reason).toContain("already holds 12 legs");
  });

  it("BHU legs count the cap in the BHU slip; elsewhere the goal-market rule still applies", () => {
    const leg = { marketType: "bh_under15_no", marketId: "bhu15_no" };
    // [WP1] the BHU slip always counts the cap (same rule as the engine)
    expect(isTypeCapExempt("BHU15_NO", leg)).toBe(false);
    // goal market in a capped slip: still exempt, exactly as the engine counts it
    expect(isTypeCapExempt("EVENING", leg)).toBe(true);
    // kind-level exemption, unchanged: OVER15 is a single-market slip
    expect(isTypeCapExempt("OVER15", leg)).toBe(true);
  });

  it("BHU legs keep the default odds floor (booking.odds_min 1.25) and take the slip gate", () => {
    const k = params.slipRules;
    const r = legBookingRules(
      "BHU15_NO",
      { marketType: "bh_under15_no", marketId: "bhu15_no" },
      k as never
    );
    expect(r.oddsFloor).toBeUndefined(); // no own floor: the live check holds 1.25
    expect(r.oddsFloorExclusive).toBeUndefined();
    expect(r.typeCapExempt).toBe(false);
    expect(r.gateMin).toBe(0.03); // generic vote-edge gate until the contract names slips.bhu15_no.g_min
  });
});

/* ═══════════════════════════ live re-price ════════════════════════════════════ */

describe("§18.3 live re-price: the slip's own gate, not the EV gate", () => {
  const bookAs = { market_name: "Over/Under", specifier: "total=2.5", selection_desc: "Over 2.5" };
  const live = (over: number, under: number) => ({
    markets: [
      {
        name: "Over/Under",
        desc: "Over/Under",
        specifier: "total=2.5",
        outcomes: [
          { desc: "Over 2.5", odds: String(over) },
          { desc: "Under 2.5", odds: String(under) },
        ],
      },
    ],
  });
  const lv = params.liveValue as NonNullable<BookingSafetyParams["liveValue"]>;

  it("g_live = p_vote - fair_live must reach the gate of the slip", () => {
    // fair_live(Over) = 0.5 with 2.0 / 2.0 -> g = 0.62 - 0.5 = 0.12
    const ok = slipGateVerdict({ pVote: 0.62, gateMin: 0.03 }, live(2, 2), bookAs, lv);
    expect(ok.kind).toBe("ok");
    // fair_live ~0.60 (1.6 / 2.4 -> 0.6): g = 0.02 < 0.03 -> gone, but fine for a g >= 0 slip
    const gone = slipGateVerdict({ pVote: 0.62, gateMin: 0.03 }, live(1.6, 2.4), bookAs, lv);
    expect(gone.kind).toBe("gone");
    expect((gone as { detail: string }).detail).toContain("slip gate 0.03");
    expect(slipGateVerdict({ pVote: 0.62, gateMin: 0 }, live(1.6, 2.4), bookAs, lv).kind).toBe(
      "ok"
    );
    // ELITE needs 0.05
    expect(slipGateVerdict({ pVote: 0.62, gateMin: 0.05 }, live(1.7, 2.3), bookAs, lv).kind).toBe(
      "gone"
    );
  });

  it("no EV gate and no Benter c: a leg with a negative EV gate but g_live >= gate stays", () => {
    // odds 1.2 at fair 0.5 would fail any EV gate; the slip gate looks at g only
    const v = slipGateVerdict({ pVote: 0.85, gateMin: 0.03 }, live(1.2, 4), bookAs, lv);
    expect(v.kind).toBe("ok");
    if (v.kind === "ok") {
      expect(Number.isNaN(v.value.evGateLive)).toBe(true);
      expect(v.value.edgeLive).toBeGreaterThan(0.03);
    }
  });

  it("skips (keeps the leg) when p_vote or the live fair is missing", () => {
    expect(slipGateVerdict({ gateMin: 0.03 }, live(2, 2), bookAs, lv).kind).toBe("skip");
    expect(slipGateVerdict({ pVote: 0.6, gateMin: 0.03 }, { markets: [] }, bookAs, lv).kind).toBe(
      "skip"
    );
  });
});

describe("bookDirectiveSlips: the thirteen slips end to end", () => {
  it("books all thirteen slips, one code each, in order, with the booked-leg chances in the artifact", async () => {
    const m = elevenMethod(BASE_SPECS);
    const h = harness(m);
    const out = await bookDirectiveSlips({ method: m, verify: null, params, deps: h.deps });
    expect(out.tickets.map((t) => t.kind)).toEqual([...SLIP_KINDS_ELEVEN]);
    expect(out.omissions).toEqual([]);
    expect(out.tickets.every((t) => !!t.code)).toBe(true);
    expect(h.calls).toHaveLength(13);
    const elite = ticket(out, "ELITE");
    expect(elite?.legCount).toBe(1);
    expect(elite?.marketFair).toBeCloseTo(0.64, 9); // booked-leg Π fair
    expect(elite?.modelJoint).toBeCloseTo(0.74, 9); // booked-leg Π p (p_val = p_vote - 0.01)
    expect(elite?.plannedFairJoint).toBeCloseTo(0.64, 9);
    // low odds: OVER15 at 1.05 and GOALS_FAV at 1.08 are booked (floor 1.01)
    expect(ticket(out, "OVER15")?.code).toBeTruthy();
    expect(ticket(out, "GOALS_FAV")?.code).toBeTruthy();
    // artifact: per slip legs, booked legs, code, total odds, market-fair joint, model joint
    const art = directiveBookingArtifact("2026-10-12", out, "2026-10-12.2") as Json;
    expect(Object.keys(art.codes)).toEqual([...SLIP_KINDS_ELEVEN]);
    const t = (art.tickets as Json[]).find((x) => x.kind === "RANDOM") as Json;
    expect(t.code).toBe(ticket(out, "RANDOM")?.code);
    expect(t.legCount).toBe(2);
    expect(t.plannedLegs).toBe(2);
    expect(t.marketFair).toBeCloseTo(0.64 * 0.55, 9);
    expect(t.modelJoint).toBeCloseTo(0.74 * 0.61, 9);
    expect(t.plannedFairJoint).toBeCloseTo(0.64 * 0.55, 9);
    expect(t.plannedOdds).toBeCloseTo(1.5 * 1.7, 9);
    expect((t.legs as Json[]).map((l) => l.eventId)).toEqual(["sr:match:1", "sr:match:2"]);
    expect((t.legs as Json[])[0]).toMatchObject({ fair: 0.64, pVote: 0.75 });
    expect(art.longShotsBooked).toBe(false);
  });

  it("CORNERS books total- and team-corner Over legs (14 in one code, no per-type cap)", async () => {
    const legs = Array.from({ length: 14 }, (_, i) => ({
      n: 200 + i,
      slip: ["CORNERS"],
      kind: i % 2 === 0 ? ("corners_total" as const) : ("corners_home" as const),
      odds: 1.5,
      fair: 0.62,
      pVote: 0.7,
    }));
    const m = elevenMethod(legs);
    const out = await bookDirectiveSlips({
      method: m,
      verify: null,
      params,
      deps: harness(m).deps,
    });
    const t = ticket(out, "CORNERS");
    expect(t?.code).toBeTruthy();
    expect(t?.legCount).toBe(14);
    expect(t?.label).toBe("Corners Only (14)");
  });

  it("an old method file with no CORNERS key books the other slips and no corners ticket", async () => {
    const m = elevenMethod(BASE_SPECS.filter((s) => s.n !== 9));
    delete m.slips.CORNERS;
    delete m.slips_meta.CORNERS;
    const out = await bookDirectiveSlips({
      method: m,
      verify: null,
      params,
      deps: harness(m).deps,
    });
    expect(ticket(out, "CORNERS")).toBeUndefined();
    expect(out.tickets.map((t) => t.kind)).toEqual(
      SLIP_KINDS_ELEVEN.filter((x) => x !== "CORNERS")
    );
    expect(out.tickets.every((t) => !!t.code)).toBe(true);
  });

  it("DC12 books 14 legs in one code (no per-type cap), within the 39-leg limit", async () => {
    const dc = Array.from({ length: 14 }, (_, i) => ({
      n: 100 + i,
      slip: ["DC12"],
      kind: "dc12" as const,
      odds: 1.3,
      fair: 0.74,
      pVote: 0.78,
    }));
    const m = elevenMethod(dc);
    const out = await bookDirectiveSlips({
      method: m,
      verify: null,
      params,
      deps: harness(m).deps,
    });
    expect(ticket(out, "DC12")?.legCount).toBe(14);
  });

  it("drops a leg whose live odds fell below its floor: 1.25 normally, 1.01 on OVER15 / GOALS_FAV", async () => {
    // fixture 10 (MORNING) and fixture 11 (OVER15): both stale 1.30, live 1.20 (stale x 0.923 < 0.96 -> drift)
    // use a live price within 4% of stale so only the floor decides:
    const specs: CandSpec[] = [
      {
        n: 10,
        slip: ["MORNING"],
        kind: "home",
        odds: 1.27,
        fair: 0.6,
        pVote: 0.7,
        ko: "2026-10-12T11:00:00Z",
        live: { odds: 1.23, other: 3.5 },
      },
      {
        n: 11,
        slip: ["OVER15"],
        kind: "over15",
        odds: 1.04,
        fair: 0.9,
        pVote: 0.95,
        goalRich: true,
        live: { odds: 1.02, other: 9 },
      },
      {
        n: 12,
        slip: ["MORNING", "OVER15"],
        kind: "home",
        odds: 1.6,
        fair: 0.55,
        pVote: 0.65,
        ko: "2026-10-12T11:00:00Z",
      },
    ];
    const m = elevenMethod(specs);
    // stale odds of the leg are the slip's odds (1.27 / 1.04), live odds come from the book (1.23 / 1.02)
    m.records[0].pick.book_as.odds = 1.23;
    m.records[1].pick.book_as.odds = 1.02;
    const out = await bookDirectiveSlips({
      method: m,
      verify: null,
      params,
      deps: harness(m).deps,
    });
    const morning = ticket(out, "MORNING");
    const drop = morning?.safetyDrops?.find((d) => d.eventId === "sr:match:10");
    expect(drop?.reason).toBe("ODDS_BELOW_MIN"); // live 1.23 < booking.odds_min 1.25
    expect(morning?.legs.map((l) => l.eventId)).toEqual(["sr:match:12"]);
    const over = ticket(out, "OVER15");
    expect(over?.safetyDrops).toBeUndefined(); // live 1.02 >= 1.01: stays
    expect(over?.legs.map((l) => l.eventId)).toEqual(["sr:match:11", "sr:match:12"]);
    expect(over?.legCount).toBe(2);
  });

  it("a goal-rich Over 1.5 leg of EVENING books at live 1.12 (>= 1.10) but a plain 1X2 leg at 1.12 is dropped", async () => {
    const specs: CandSpec[] = [
      {
        n: 20,
        slip: ["EVENING"],
        kind: "over15",
        odds: 1.13,
        fair: 0.85,
        pVote: 0.9,
        goalRich: true,
        live: { odds: 1.12, other: 6 },
      },
      {
        n: 21,
        slip: ["EVENING"],
        kind: "home",
        odds: 1.13,
        fair: 0.85,
        pVote: 0.9,
        live: { odds: 1.12, other: 6 },
      },
      { n: 22, slip: ["EVENING"], kind: "home", odds: 1.6, fair: 0.55, pVote: 0.65 },
    ];
    const m = elevenMethod(specs);
    const out = await bookDirectiveSlips({
      method: m,
      verify: null,
      params,
      deps: harness(m).deps,
    });
    const ev = ticket(out, "EVENING");
    expect(ev?.legs.map((l) => l.eventId)).toEqual(["sr:match:20", "sr:match:22"]);
    expect(ev?.safetyDrops?.map((d) => [d.eventId, d.reason])).toEqual([
      ["sr:match:21", "ODDS_BELOW_MIN"],
    ]);
  });

  it("drops a leg when live < 0.96 x stale, and a leg that kicks off in under 10 minutes", async () => {
    const specs: CandSpec[] = [
      {
        n: 30,
        slip: ["AH"],
        kind: "ah",
        odds: 1.9,
        fair: 0.5,
        pVote: 0.6,
        live: { odds: 1.8, other: 2.1 },
      }, // 1.8 < 0.96 x 1.9
      {
        n: 31,
        slip: ["AH"],
        kind: "ah",
        odds: 1.9,
        fair: 0.5,
        pVote: 0.6,
        ko: "2026-10-12T09:34:00Z",
      }, // 9 min
      { n: 32, slip: ["AH"], kind: "ah", odds: 1.9, fair: 0.5, pVote: 0.6 },
    ];
    const m = elevenMethod(specs);
    const out = await bookDirectiveSlips({
      method: m,
      verify: null,
      params,
      deps: harness(m).deps,
    });
    const ah = ticket(out, "AH");
    expect(ah?.legs.map((l) => l.eventId)).toEqual(["sr:match:32"]);
    const reasons = Object.fromEntries((ah?.safetyDrops ?? []).map((d) => [d.eventId, d.reason]));
    expect(reasons).toEqual({ "sr:match:30": "ODDS_DRIFT", "sr:match:31": "KICKOFF_TOO_CLOSE" });
  });

  it("re-checks value on the slip's OWN gate: g_live ~0.016 drops a MORNING leg (0.03) but keeps a RANDOM leg (0)", async () => {
    // live two-way 1.6 / 2.4 -> fair_live(Over 2.5) = 0.6; p_vote 0.62 -> g_live = 0.02
    const spec = (n: number, slip: string): CandSpec => ({
      n,
      slip: [slip],
      kind: "over25",
      odds: 1.6,
      fair: 0.5,
      pVote: 0.62,
      ko: "2026-10-12T11:00:00Z",
      live: { odds: 1.6, other: 2.4 },
    });
    const m = elevenMethod([
      spec(40, "MORNING"),
      spec(41, "RANDOM"),
      { ...spec(42, "MORNING"), live: { odds: 2.0, other: 2.0 } },
    ]);
    const out = await bookDirectiveSlips({
      method: m,
      verify: null,
      params,
      deps: harness(m).deps,
    });
    const morning = ticket(out, "MORNING");
    const drop = morning?.safetyDrops?.find((d) => d.eventId === "sr:match:40");
    expect(drop?.reason).toBe("LIVE_VALUE_GONE");
    expect(drop?.detail).toMatch(/g_live 0\.01\d+ < slip gate 0\.03/);
    expect(morning?.legs.map((l) => l.eventId)).toEqual(["sr:match:42"]);
    expect(ticket(out, "RANDOM")?.legs.map((l) => l.eventId)).toEqual(["sr:match:41"]);
    expect(ticket(out, "RANDOM")?.safetyDrops).toBeUndefined();
  });

  it("the chances of a slip use the BOOKED legs after a drop, not the planned legs", async () => {
    const specs: CandSpec[] = [
      { n: 50, slip: ["INSURANCE"], kind: "home", odds: 1.5, fair: 0.6, pVote: 0.7 },
      {
        n: 51,
        slip: ["INSURANCE"],
        kind: "draw",
        odds: 1.8,
        fair: 0.5,
        pVote: 0.6,
        ko: "2026-10-12T09:30:00Z",
      }, // 5 min: dropped
      { n: 52, slip: ["INSURANCE"], kind: "draw", odds: 2.0, fair: 0.45, pVote: 0.55 },
    ];
    const m = elevenMethod(specs);
    const out = await bookDirectiveSlips({
      method: m,
      verify: null,
      params,
      deps: harness(m).deps,
    });
    const t = ticket(out, "INSURANCE");
    expect(t?.legCount).toBe(2);
    expect(t?.plannedLegs).toBe(3);
    expect(t?.marketFair).toBeCloseTo(0.6 * 0.45, 9); // booked legs 50 and 52
    expect(t?.modelJoint).toBeCloseTo(0.69 * 0.54, 9);
    expect(t?.plannedFairJoint).toBeCloseTo(0.6 * 0.5 * 0.45, 9); // the method's own figure for the plan
    const art = directiveBookingArtifact("2026-10-12", out, "2026-10-12.2") as Json;
    const row = (art.tickets as Json[]).find((x) => x.kind === "INSURANCE") as Json;
    expect(row).toMatchObject({ legCount: 2, plannedLegs: 3 });
    expect(row.marketFair).toBeCloseTo(0.6 * 0.45, 9);
    expect(row.plannedFairJoint).toBeCloseTo(0.6 * 0.5 * 0.45, 9);
  });

  it("a legacy five-slip file still books the old five, unchanged", async () => {
    const m = elevenMethod(BASE_SPECS);
    const legacy: Json = {
      ...m,
      slips: {
        BANKERS: m.slips.ELITE,
        GOALS: [],
        GOALRICH: [],
        ACCA39: m.slips.INSURANCE,
        FULL: [],
      },
      slips_meta: undefined,
    };
    const out = await bookDirectiveSlips({
      method: legacy,
      verify: null,
      params,
      deps: harness(m).deps,
    });
    expect(out.tickets.map((t) => t.kind)).toEqual(["BANKERS", "ACCA39"]);
    expect(out.tickets.find((t) => t.kind === "BANKERS")?.code).toBeTruthy();
    expect(ticket(out, "ACCA39")?.optionalLongShot).toBe(true); // long shot: not booked without the env
  });
});

/* ═══════════════════════════ caption ══════════════════════════════════════════ */

describe("the delivery caption for the thirteen", () => {
  const base = { date: "2026-10-12", picks: 20, valueCount: 11, bankerCount: 4, pivotCount: 2 };
  const slip = (
    kind: CaptionSlip["kind"],
    legs: number,
    code: string | null,
    odds: number | null,
    omitted?: string
  ): CaptionSlip => ({
    kind,
    label: `${SLIP_NAMES[kind]} (${legs})`,
    legs,
    code,
    combinedOdds: odds,
    ...(omitted ? { omitted } : {}),
  });

  it("lists all thirteen codes in order with leg count, total odds and the plain-English name", () => {
    const slips = SLIP_KINDS_ELEVEN.map((k, i) => slip(k, i + 1, `CODE${i}`, 2 + i));
    const caption = formatDeliveryCaption({ ...base, slips, verifierStatus: "ALL CHECKS PASS" });
    const lines = caption.split("\n");
    for (const [i, k] of SLIP_KINDS_ELEVEN.entries()) {
      const line = lines.find((l) => l.includes(`${SLIP_NAMES[k]} (${i + 1})`));
      expect(line, k).toBeDefined();
      expect(line).toContain(`CODE${i}`);
      expect(line).toContain(`@${(2 + i).toFixed(2)}`);
    }
    const order = SLIP_KINDS_ELEVEN.map((k) => caption.indexOf(SLIP_NAMES[k]));
    expect([...order].sort((a, b) => a - b)).toEqual(order); // delivery order
    expect(caption.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    expect(caption).toContain("Verifier: ALL CHECKS PASS");
  });

  it("a slip with no legs says 'no qualifying legs today' and carries no code", () => {
    const slips = [
      slip("ELITE", 3, "ABC123", 6.5),
      slip("MORNING", 0, null, null, "the method listed no qualifying legs today"),
    ];
    const caption = formatDeliveryCaption({ ...base, slips });
    expect(caption).toContain("Morning kickoffs 10:00-14:00 UTC (0) — no qualifying legs today");
    const line = caption.split("\n").find((l) => l.includes("Morning kickoffs")) ?? "";
    expect(line).not.toMatch(/[A-Z0-9]{6}/);
  });

  it("stays under 1024 characters with thirteen long lines, codes and verifier never shed", () => {
    const slips = SLIP_KINDS_ELEVEN.map((k, i) =>
      slip(k, 39, `ZZ${String(i).padStart(4, "0")}`, 12345.67)
    );
    const caption = formatDeliveryCaption({
      ...base,
      slips,
      verifierStatus: "ALL CHECKS PASS",
      dataHealth: "xg 172/224 · goals 151/224",
      coverageAlerts: 3,
      bestValue: {
        fixture: "A Very Long Team Name v Another Very Long Team Name",
        market: "Over 2.5",
        odds: 1.9,
        ev: 0.12,
      },
      yesterday: { wins: 3, losses: 1, pushes: 0, roi: 0.1 },
    });
    expect(caption.length).toBeLessThanOrEqual(CAPTION_MAX_CHARS);
    for (let i = 0; i < SLIP_KINDS_ELEVEN.length; i++)
      expect(caption).toContain(`ZZ${String(i).padStart(4, "0")}`);
    expect(caption).toContain("Verifier: ALL CHECKS PASS");
  });
});

// type-level guard: SafetyLeg carries the slip fields (a compile-time check, no runtime cost)
const _leg: SafetyLeg = {
  fixture: "a v b",
  market: "m",
  odds: 1.5,
  pVote: 0.6,
  gateMin: 0.03,
  oddsFloor: 1.01,
  typeCapExempt: true,
};
void _leg;
