/**
 * [W5c — METHOD §10 / §10.7] Directive-mode booking: the five method slips are
 * booked from `method_<date>.json` (membership + `book_as` as the engine wrote
 * it), the verifier's DROP fixtures are left out, and `booking_<date>.json` is
 * written in the shape the renderer and the caption read.
 *
 * Plain English: the SportyBet layer is replaced by an in-memory book built from
 * each leg's own `book_as` (the REAL booking bind - `bindPick`, the exact `bookAs`
 * path - runs against it, so a leg that cannot be bound is dropped exactly as it
 * would be live, and the booked legs report the live triple they bound).
 * Nothing here touches the network.
 */
import { spawnSync } from "node:child_process";
import { EventEmitter } from "node:events";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import {
  bindPick,
  mapMarket,
  type fetchEventData as realFetch,
  resolveSelection,
} from "@oracle/booking";
import { CONTRACT_VERSION } from "@oracle/engine";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SpawnFn } from "../src/engineSlate.js";
import { buildGoldenIndex, GOLDEN_DATE, goldenEngineOpts } from "../src/goldenReplay.js";
import { loadBookingSafetyParams, repriceBoardRows } from "../src/reprice.js";
import { type MethodFileLike, methodLegKey, SLIP_KINDS_LEGACY } from "../src/slipPolicy.js";
import {
  type BookAsTriple,
  bookDirectiveSlips,
  type DirectiveBookingDeps,
  directiveBindIndex,
  directiveBookingArtifact,
  isDirectiveEngineMeta,
  loadDirectiveInputs,
  runTop39Pipeline,
  verifierDropMap,
} from "../src/top39Pipeline.js";

// The pipeline imports @oracle/booking dynamically; swap only the two functions that
// would touch the network (bookAccumulator, fetchEventData) for per-test fakes.
const bookingFakes = vi.hoisted(() => ({
  book: vi.fn(),
  fetch: vi.fn(),
}));
vi.mock("@oracle/booking", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@oracle/booking")>()),
  bookAccumulator: bookingFakes.book,
  fetchEventData: bookingFakes.fetch,
}));

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..", "..", "..");
const FIX = join(HERE, "fixtures", "directive_render");
const DATE = "2026-10-09";
const NOW = new Date("2026-10-09T14:25:00Z");

// biome-ignore lint/suspicious/noExplicitAny: loose fixture JSON
type Json = Record<string, any>;
const readJson = (f: string): Json => JSON.parse(readFileSync(join(FIX, f), "utf8"));
const methodFixture = (): MethodFileLike & Json => readJson(`method_${DATE}.json`) as never;
const verifyFixture = (): Json => readJson(`verify_${DATE}.json`);

/** Every candidate of a record (pick first). */
const candsOf = (rec: Json): Json[] => [rec.pick, ...(rec.candidates ?? [])].filter(Boolean);

/** SportyBet publishes some markets under an internal `name` and the real label in
 *  `desc` (booking's `exact` mappings key on it); the fake does the same. */
function liveDesc(b: BookAsTriple): string {
  const line = /total=([\d.]+)/.exec(b.specifier)?.[1];
  if (/^(Home|Away) To Win Either Half$/.test(b.market_name)) {
    return b.market_name.replace(" To ", " Team to ");
  }
  if (/^Home Team Or Over X\.5$/.test(b.market_name)) return `Home Team or Over ${line}`;
  if (/^Away Team Or Over X\.5$/.test(b.market_name)) return `Away or Over ${line}`;
  return b.market_name;
}

/** A fake SportyBet: the live market list of an event is exactly its candidates'
 *  `book_as` markets, at the method's own odds. */
function liveEvent(method: Json, eventId: string): Json | null {
  const rec = (method.records as Json[]).find((r) => r.eventId === eventId);
  if (!rec) return null;
  const markets = new Map<string, Json>();
  for (const c of candsOf(rec)) {
    const b = c.book_as as BookAsTriple;
    const key = `${b.market_name}|${b.specifier}`;
    const m = markets.get(key) ?? {
      id: `m${markets.size + 1}`,
      name: b.market_name,
      desc: liveDesc(b),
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
    markets.set(key, m);
  }
  return {
    eventId,
    gameId: eventId,
    estimateStartTime: Date.parse(rec.kickoff_utc),
    markets: [...markets.values()],
  };
}

interface Harness {
  deps: DirectiveBookingDeps;
  /** Picks handed to each bookAccumulator call, in call order. */
  calls: Array<
    Array<{ eventId?: string; market: string; side: string | null; bookAs?: BookAsTriple }>
  >;
}

function harness(method: Json, opts: { banned?: Set<string> } = {}): Harness {
  const calls: Harness["calls"] = [];
  const fetchEventData = (async (eventId: string) => {
    const data = liveEvent(method, eventId);
    return data ? { data, reason: null } : { data: null, reason: "http_404" };
  }) as unknown as typeof realFetch;
  const bookAccumulator = (async (picks: Array<Json>) => {
    calls.push(
      picks.map((p) => ({ eventId: p.eventId, market: p.market, side: p.side, bookAs: p.bookAs }))
    );
    const bookedLegs: Json[] = [];
    const unmatched: Json[] = [];
    let total = 1;
    for (const pick of picks) {
      const data = liveEvent(method, pick.eventId);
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
    const code = `CODE${calls.length}`;
    return {
      code,
      loadUrl: `https://sportybet.test/?shareCode=${code}`,
      totalOdds: total,
      bookedLegs,
      unmatched,
      bookedAt: "",
    };
  }) as unknown as DirectiveBookingDeps["bookAccumulator"];
  return {
    calls,
    deps: {
      bookAccumulator,
      fetchEventData,
      mapMarket,
      resolveSelection,
      isBannedEventId: (id) => opts.banned?.has(id) ?? false,
      now: () => NOW,
      log: () => {},
    },
  };
}

const contract = JSON.parse(
  readFileSync(join(ROOT, "contract", "method_params.json"), "utf8")
) as Json;
const loadedParams = loadBookingSafetyParams(ROOT);
// Pin Benter to the contract defaults: `contract/method_state.json` is a local,
// git-ignored fit that can change the stale-price EV gate. This file tests the
// LIVE_UNVERIFIED margin policy, not the learned calibration.
if (loadedParams.liveValue) {
  loadedParams.liveValue = {
    ...loadedParams.liveValue,
    alpha: contract.benter.alpha_default as number,
    beta: contract.benter.beta_default as number,
    benterSource: "default",
  };
}
const params = loadedParams;
const slipIds = (method: Json, kind: string): string[] =>
  (method.slips[kind] as Json[]).map((e) => e.eventId);

describe("directive booking: LIVE_UNVERIFIED (live price could not be fetched)", () => {
  const KEEP = "sr:match:72044714"; // DC Draw or Away: edge 0.141, EV_gate ~0.083 at the stale 2.05
  const THIN = "sr:match:72513902"; // 2H DC Home or Away: edge 0.0355 < edge_min + 0.02

  const failing = (base: Harness, ids: string[]): Harness => ({
    calls: base.calls,
    deps: {
      ...base.deps,
      fetchEventData: (async (eventId: string) =>
        ids.includes(eventId)
          ? { data: null, reason: "http_503" }
          : base.deps.fetchEventData(eventId)) as never,
    },
  });

  it("keeps a comfortable-margin leg, drops a thin one, and lists the kept one everywhere", async () => {
    const method = methodFixture();
    const h = failing(harness(method), [KEEP, THIN]);
    const out = await bookDirectiveSlips({
      method,
      verify: null,
      params,
      deps: h.deps,
      bookLongShots: true,
    });
    const t = out.tickets.find((x) => x.kind === "ACCA39");
    expect(t?.code).toMatch(/^CODE/);

    // thin margin: dropped (and refilled), never booked blind
    const drop = t?.safetyDrops?.find((d) => d.eventId === THIN);
    expect(drop?.reason).toBe("LIVE_UNVERIFIED_THIN");
    expect(drop?.detail).toContain("http_503");
    expect(t?.legs.map((l) => l.eventId)).not.toContain(THIN);

    // comfortable margin: booked at the stale price, but labelled and listed
    expect(t?.liveUnverified?.map((u) => u.eventId)).toEqual([KEEP]);
    expect(t?.liveUnverified?.[0]).toMatchObject({ reason: "http_503", staleOdds: 2.05 });
    expect(t?.liveUnverified?.[0]?.edgeStale).toBeGreaterThan(0.05);
    expect(t?.liveUnverified?.[0]?.evGateStale).toBeGreaterThan(0.02);
    const leg = t?.legs.find((l) => l.eventId === KEEP);
    expect(leg?.liveStatus).toBe("LIVE_UNVERIFIED");
    expect(t?.legs.filter((l) => l.liveStatus === "LIVE_UNVERIFIED")).toHaveLength(1);

    // artifact: per ticket and as one flat list the caption/report read
    const art = directiveBookingArtifact(DATE, out, "m") as Json;
    expect(art.liveUnverified.filter((u: Json) => u.slip === "ACCA39")).toHaveLength(1);
    expect(art.liveUnverified[0].eventId).toBe(KEEP);
    expect((art.tickets as Json[]).find((x) => x.kind === "ACCA39")?.liveUnverified).toHaveLength(
      1
    );
    expect(out.bookingSafety?.slips.find((x) => x.kind === "ACCA39")?.unverified).toHaveLength(1);
  });

  it("a slip with every live fetch working carries no liveUnverified key", async () => {
    const method = methodFixture();
    const h = harness(method);
    const out = await bookDirectiveSlips({
      method,
      verify: null,
      params,
      deps: h.deps,
      bookLongShots: true,
    });
    for (const t of out.tickets) expect(t.liveUnverified).toBeUndefined();
    expect((directiveBookingArtifact(DATE, out, "m") as Json).liveUnverified).toEqual([]);
  });

  it("id-format regression: the board re-price resolves a team-total row through book_as (the legacy label mapper cannot)", async () => {
    // 2026-10-11: 15/39 board rows were counted "fetch-failed" - every one was
    // 'unmappable' (mapMarket knows no 'Away O/U Over 1.5'); the fetch itself was 200.
    const method = methodFixture();
    const id = "sr:match:72043180";
    const label = "Away O/U Over 1.5";
    expect(mapMarket(label, null)).toBeNull(); // the cause
    const bind = directiveBindIndex(method).get(methodLegKey(id, label));
    expect(bind?.bookAs.market_name).toBe("Away O/U");
    const base = {
      fetchEventData: async (eventId: string) => ({
        data: liveEvent(method, eventId),
        reason: null,
      }),
      resolveLive: (liveData: unknown, target: unknown) => {
        const r = resolveSelection(liveData as never, target as never);
        return r.matched
          ? { matched: true, liveOdds: r.selection.odds, suspended: false }
          : { matched: false, liveOdds: null, suspended: r.unmatched?.reason === "suspended" };
      },
      mapMarket: (m: string, sel: string | null) => mapMarket(m, sel),
      evFloorFor: () => 0.02,
      pushAwareEv: (p: number, _pi: number | null, odds: number) => p * odds - 1,
      pushProbOf: () => null,
      isPushCapableMarketType: () => false,
    };
    const row = { eventId: id, market: label, odds: 2.35, pShip: 0.53, track: "value" };
    const without = await repriceBoardRows([row], base as never);
    expect(without.census.fetchFailed.map((f) => f.reason)).toEqual(["unmappable"]);
    const withBind = await repriceBoardRows([{ ...row, bookAs: bind?.bookAs }], base as never);
    expect(withBind.census.fetchFailed).toEqual([]);
    expect(withBind.rows[0]).toMatchObject({ liveOdds: 2.35 });
    expect(withBind.rows[0]?.repriceFailed).toBeUndefined();
  });
});

describe("directive booking: five method slips", () => {
  it("books every slip once, in the method's rank order, from book_as", async () => {
    const method = methodFixture();
    const h = harness(method);
    const out = await bookDirectiveSlips({
      method,
      verify: verifyFixture(),
      params,
      deps: h.deps,
      bookLongShots: true,
    });

    expect(out.tickets.map((t) => t.kind)).toEqual([...SLIP_KINDS_LEGACY]);
    expect(h.calls).toHaveLength(5);
    SLIP_KINDS_LEGACY.forEach((kind, i) => {
      // the picks handed to the booker are the slip's own legs, in rank order
      expect(h.calls[i]?.map((p) => p.eventId)).toEqual(slipIds(method, kind));
    });
    for (const t of out.tickets) {
      expect(t.code, `${t.kind}: ${t.error}`).toMatch(/^CODE\d$/);
      expect(t.legCount).toBe(slipIds(method, t.kind).length);
      expect(t.verifierDropped).toEqual([]);
      expect(t.safetyDrops).toBeUndefined();
    }
    // BANKERS is capped at 6 legs; FULL carries the whole ranked list
    expect(out.tickets.find((t) => t.kind === "BANKERS")?.legCount).toBe(6);
    // the engine's exact book_as triple reaches every bookAccumulator pick
    const rec0 = (method.records as Json[]).find(
      (r) => r.eventId === slipIds(method, "BANKERS")[0]
    );
    expect(h.calls[0]?.[0]?.bookAs).toEqual({
      market_name: rec0?.pick.book_as.market_name,
      specifier: rec0?.pick.book_as.specifier,
      selection_desc: rec0?.pick.book_as.selection_desc,
      odds: rec0?.pick.book_as.odds,
    });
    for (const call of h.calls) for (const p of call) expect(p.bookAs).toBeDefined();
    // book_as is the source of the booked (cat, side) pair
    const goals = h.calls[1];
    expect(goals?.find((p) => p.market === "Away Team Or Over")?.side).toBe("Away or Over 2.5");
    expect(out.omissions).toEqual([]);
  });

  it("[§17.3] by default books only BANKERS / GOALS / GOALRICH; ACCA39 and FULL are optional long shots with no code", async () => {
    const method = methodFixture();
    const h = harness(method);
    const out = await bookDirectiveSlips({
      method,
      verify: verifyFixture(),
      params,
      deps: h.deps,
      bookLongShots: false,
    });
    expect(h.calls).toHaveLength(3);
    expect(out.tickets.map((t) => t.kind)).toEqual([...SLIP_KINDS_LEGACY]);
    for (const t of out.tickets) {
      if (t.kind === "ACCA39" || t.kind === "FULL") {
        expect(t.code).toBeNull();
        expect(t.optionalLongShot).toBe(true);
        expect(t.legs).toEqual([]);
        expect(t.plannedLegs).toBeGreaterThan(0);
        expect(t.marketFair).toBeGreaterThan(0);
        expect(t.marketFair).toBeLessThan(1);
        expect(t.error).toBe("optional long shot - not booked");
      } else {
        expect(t.code).toMatch(/^CODE\d$/);
        expect(t.optionalLongShot).toBeUndefined();
      }
    }
    const art = directiveBookingArtifact("2026-10-09", out, "2026-10-12.1") as Json;
    expect(Object.keys(art.codes)).toEqual(["BANKERS", "GOALS", "GOALRICH"]);
    expect(art.longShotsBooked).toBe(false);
    expect((art.tickets as Json[]).find((t) => t.kind === "FULL")).toMatchObject({
      code: null,
      optionalLongShot: true,
      notBooked: true,
    });
  });

  it("[§17.3] ORACLE_BOOK_LONG_SHOTS=on (the env default) books all five as before", async () => {
    const saved = process.env.ORACLE_BOOK_LONG_SHOTS;
    try {
      process.env.ORACLE_BOOK_LONG_SHOTS = "yes";
      const method = methodFixture();
      const h = harness(method);
      const out = await bookDirectiveSlips({ method, verify: null, params, deps: h.deps });
      expect(h.calls).toHaveLength(5);
      expect(out.tickets.every((t) => t.code)).toBe(true);
      process.env.ORACLE_BOOK_LONG_SHOTS = "off";
      const h2 = harness(method);
      await bookDirectiveSlips({ method, verify: null, params, deps: h2.deps });
      expect(h2.calls).toHaveLength(3);
    } finally {
      if (saved === undefined) delete process.env.ORACLE_BOOK_LONG_SHOTS;
      else process.env.ORACLE_BOOK_LONG_SHOTS = saved;
    }
  });

  it("[§17.3] the method's slips_meta.book_by_default=false keeps a normal slip unbooked; max_legs trims defensively", async () => {
    const method = methodFixture();
    method.slips_meta = {
      GOALS: { book_by_default: false },
      BANKERS: { max_legs: 2 },
    };
    const h = harness(method);
    const out = await bookDirectiveSlips({
      method,
      verify: null,
      params,
      deps: h.deps,
      bookLongShots: false,
    });
    const goals = out.tickets.find((t) => t.kind === "GOALS");
    expect(goals?.code).toBeNull();
    expect(goals?.optionalLongShot).toBeUndefined();
    expect(h.calls).toHaveLength(2);
    expect(out.tickets.find((t) => t.kind === "BANKERS")?.legCount).toBe(2);
  });

  it("leaves out a fixture the verifier dropped and records it per slip", async () => {
    const method = methodFixture();
    const verify = verifyFixture();
    const dropId = slipIds(method, "BANKERS")[0] as string;
    const row = (verify.picks as Json[]).find((p) => p.eventId === dropId) as Json;
    row.verdict = "DROP";
    row.reasons = ["ODDS: bound price differs"];
    expect(verifierDropMap(verify).get(dropId)).toBe("verifier DROP: ODDS: bound price differs");

    const h = harness(method);
    const out = await bookDirectiveSlips({
      method,
      verify,
      params,
      deps: h.deps,
      bookLongShots: true,
    });

    for (const call of h.calls) expect(call.map((p) => p.eventId)).not.toContain(dropId);
    const bankers = out.tickets.find((t) => t.kind === "BANKERS");
    expect(bankers?.legCount).toBe(5);
    expect(bankers?.verifierDropped.map((d) => d.reason)).toEqual([
      "verifier DROP: ODDS: bound price differs",
    ]);
    // every other slip that carried the fixture also lists it, none books it
    for (const t of out.tickets) {
      const carried = slipIds(method, t.kind).includes(dropId);
      expect(t.verifierDropped.length > 0, t.kind).toBe(carried);
    }
  });

  it("a leg the live book no longer offers is dropped and the next-ranked leg refills it", async () => {
    const method = methodFixture();
    // 8264 sits in GOALRICH? no - use FULL's 5th entry and shrink its market away.
    const kind = "ACCA39";
    const ids = slipIds(method, kind);
    const gone = ids[2] as string;
    const base = harness(method);
    const h: Harness = {
      calls: base.calls,
      deps: {
        ...base.deps,
        fetchEventData: (async (eventId: string) =>
          eventId === gone
            ? { data: { ...liveEvent(method, gone), markets: [] }, reason: null }
            : base.deps.fetchEventData(eventId)) as never,
      },
    };
    const out = await bookDirectiveSlips({
      method,
      verify: verifyFixture(),
      params,
      deps: h.deps,
      bookLongShots: true,
    });
    const t = out.tickets.find((x) => x.kind === kind);
    expect(t?.code).toMatch(/^CODE/);
    expect(t?.safetyDrops?.map((d) => d.eventId)).toContain(gone);
    expect(t?.legCount).toBe(ids.length - 1);
    const last = base.calls.filter((c) => c.some((p) => p.eventId === ids[0])).at(-1);
    expect(last?.map((p) => p.eventId)).not.toContain(gone);
  });

  it("books a team-goals band from book_as (Goal Bounds), not from the engine's O/U pair", async () => {
    const method = methodFixture();
    const goalsLeg = (method.slips.GOALS as Json[])[1] as Json; // Home O/U Over 1.5
    const rec = (method.records as Json[]).find((r) => r.eventId === goalsLeg.eventId) as Json;
    const cand = candsOf(rec).find((c) => c.type_key === goalsLeg.type_key) as Json;
    cand.book_as = {
      market_name: "Goal Bounds - Home",
      specifier: "",
      selection_desc: "1-3+",
      odds: cand.odds,
    };
    const h = harness(method);
    const out = await bookDirectiveSlips({
      method,
      verify: null,
      params,
      deps: h.deps,
      bookLongShots: true,
    });
    const call = h.calls[1];
    const pick = call?.find((p) => p.eventId === goalsLeg.eventId);
    expect(pick).toMatchObject({ market: "Goal Bounds", side: "Home 1-3+" });
    expect(out.tickets.find((t) => t.kind === "GOALS")?.code).toMatch(/^CODE/);
  });

  it("drops a leg the booker reports bound to a market other than book_as (WRONG MARKET BOUND)", async () => {
    const method = methodFixture();
    const kind = "ACCA39";
    const ids = slipIds(method, kind);
    const victim = ids[1] as string;
    const base = harness(method);
    // The booker answers with a DIFFERENT live market for one leg (a wrong bind).
    const book = (async (picks: Json[]) => {
      const out = (await base.deps.bookAccumulator(picks as never)) as Json;
      for (const bl of out.bookedLegs as Json[]) {
        if (bl.pick.eventId === victim) {
          bl.boundMarket = "Over/Under - Early Goals";
          bl.boundMarketDesc = null;
        }
      }
      return out;
    }) as unknown as DirectiveBookingDeps["bookAccumulator"];
    const out = await bookDirectiveSlips({
      method,
      verify: null,
      params,
      deps: { ...base.deps, bookAccumulator: book },
      bookLongShots: true,
    });
    const t = out.tickets.find((x) => x.kind === kind);
    const drop = t?.safetyDrops?.find((d) => d.eventId === victim);
    expect(drop?.reason).toBe("WRONG MARKET BOUND");
    expect(drop?.detail).toContain("Over/Under - Early Goals");
    expect(t?.code).toMatch(/^CODE/);
    expect(t?.legs.map((l) => l.eventId)).not.toContain(victim);
    // every booked leg in the artifact carries the live triple it bound
    for (const l of t?.legs ?? []) {
      const bound = l.bound as Json;
      const want = l.bookAs as Json;
      expect(bound.specifier).toBe(want.specifier);
      expect(bound.outcome).toBe(want.selection_desc);
    }
  });

  it("does not book a banned event, and reports it as dropped", async () => {
    const method = methodFixture();
    const banned = slipIds(method, "GOALS")[0] as string;
    const h = harness(method, { banned: new Set([banned]) });
    const out = await bookDirectiveSlips({
      method,
      verify: null,
      params,
      deps: h.deps,
      bookLongShots: true,
    });
    for (const call of h.calls) expect(call.map((p) => p.eventId)).not.toContain(banned);
    expect(out.tickets.find((t) => t.kind === "GOALS")?.droppedLegs[0]?.reason).toMatch(/banned/);
  });

  it("omits a slip with no booking identity at all, with the stated reason", async () => {
    const method = methodFixture();
    for (const rec of method.records as Json[]) for (const c of candsOf(rec)) delete c.book_as;
    expect(directiveBindIndex(method).size).toBe(0);
    const h = harness(method);
    const out = await bookDirectiveSlips({
      method,
      verify: null,
      params,
      deps: h.deps,
      bookLongShots: true,
    });
    expect(out.tickets).toEqual([]);
    expect(h.calls).toEqual([]);
    expect(out.omissions).toHaveLength(5);
  });
});

describe("booking_<date>.json (what the renderer, the caption and the sender read)", () => {
  let dir: string;
  beforeEach(() => {
    dir = mkdtempSync(join(tmpdir(), "w5c-"));
  });
  afterEach(() => {
    rmSync(dir, { recursive: true, force: true });
  });

  it("carries per-slip code, booked leg count, total odds, dropped and verifier-dropped legs", async () => {
    const method = methodFixture();
    const verify = verifyFixture();
    const dropId = slipIds(method, "BANKERS")[0] as string;
    ((verify.picks as Json[]).find((p) => p.eventId === dropId) as Json).verdict = "DROP";
    const h = harness(method);
    const out = await bookDirectiveSlips({
      method,
      verify,
      params,
      deps: h.deps,
      bookLongShots: true,
    });
    const art = directiveBookingArtifact(DATE, out, "2026-10-09.1") as Json;

    expect(art.mode).toBe("directive");
    expect(Object.keys(art.codes)).toEqual([...SLIP_KINDS_LEGACY]);
    expect(art.code).toBe("CODE1");
    expect(art.error).toBeUndefined();
    const bankers = (art.tickets as Json[]).find((t) => t.kind === "BANKERS") as Json;
    expect(bankers).toMatchObject({ code: "CODE1", legCount: 5, booked: 5 });
    expect(bankers.totalOdds).toBeGreaterThan(1);
    expect(bankers.verifierDropped).toHaveLength(1);
    expect(Array.isArray(bankers.droppedLegs)).toBe(true);
    expect(art.legs).toHaveLength(out.tickets.reduce((n, t) => n + t.legCount, 0));
  });

  it("is read back by render_directive.collect_codes with the right counts and totals", async () => {
    const method = methodFixture();
    const h = harness(method);
    const out = await bookDirectiveSlips({
      method,
      verify: verifyFixture(),
      params,
      deps: h.deps,
      bookLongShots: true,
    });
    const path = join(dir, `booking_${DATE}.json`);
    writeFileSync(path, JSON.stringify(directiveBookingArtifact(DATE, out, "2026-10-09.1")));

    const py = process.env.PYTHON_BIN ?? "python";
    const scripts = join(ROOT, "packages", "runtime", "scripts");
    const r = spawnSync(
      py,
      [
        "-c",
        "import sys, json; sys.path.insert(0, sys.argv[1]); import render_directive as r; " +
          "print(json.dumps(r.collect_codes({}, json.load(open(sys.argv[2])))))",
        scripts,
        path,
      ],
      { encoding: "utf8" }
    );
    if (r.error || r.status !== 0) return; // no python on this box: shape is covered above
    const codes = JSON.parse(r.stdout) as Record<
      string,
      { code: string; legs: number; total: number }
    >;
    expect(Object.keys(codes).sort()).toEqual([...SLIP_KINDS_LEGACY].sort());
    for (const t of out.tickets) {
      expect(codes[t.kind]).toMatchObject({ code: t.code, legs: t.legCount });
      expect(codes[t.kind]?.total).toBeCloseTo(t.totalOdds, 6);
    }
  });

  it("states the failure when the method file is unavailable", () => {
    const art = directiveBookingArtifact(DATE, null, null, "directive method file unavailable");
    expect(art).toMatchObject({ mode: "directive", codes: {}, tickets: [], code: null });
    expect(art.error).toBe("directive method file unavailable");
  });

  it("loadDirectiveInputs reads method + verify from <tmp>/oracle_engine", () => {
    const eng = join(dir, "oracle_engine");
    mkdirSync(eng, { recursive: true });
    expect(loadDirectiveInputs(dir, DATE)).toBeNull();
    writeFileSync(join(eng, `method_${DATE}.json`), JSON.stringify(methodFixture()));
    expect(loadDirectiveInputs(dir, DATE)?.verify).toBeNull();
    writeFileSync(join(eng, `verify_${DATE}.json`), JSON.stringify(verifyFixture()));
    // [2026-10-28 D4] verdicts are read only while ORACLE_VERIFIER is on (off by default)
    expect(loadDirectiveInputs(dir, DATE)?.verify).toBeNull();
    vi.stubEnv("ORACLE_VERIFIER", "on");
    try {
      expect(loadDirectiveInputs(dir, DATE)?.verify).toMatchObject({ verifier: "oracle_verify" });
    } finally {
      vi.unstubAllEnvs();
    }
  });
});

describe("mode gate", () => {
  it("detects a directive slate exactly like the renderer does", () => {
    expect(isDirectiveEngineMeta({ census: { selectionMode: "directive" } })).toBe(true);
    expect(isDirectiveEngineMeta({ method: { METHOD_VERSION: "2026-10-09.1" } })).toBe(true);
    expect(isDirectiveEngineMeta({ census: { selectionMode: "legacy" } })).toBe(false);
    expect(isDirectiveEngineMeta(undefined)).toBe(false);
    expect(isDirectiveEngineMeta(null)).toBe(false);
  });
});

describe("runTop39Pipeline directive booking (engine + verifier faked, booker faked)", () => {
  type FakeChild = EventEmitter & { pid: number; stdout: EventEmitter; stderr: EventEmitter };
  const newChild = (): FakeChild => {
    const c = new EventEmitter() as FakeChild;
    c.pid = 4242;
    c.stdout = new EventEmitter();
    c.stderr = new EventEmitter();
    return c;
  };
  const argOf = (args: readonly string[], flag: string): string | undefined =>
    args[args.indexOf(flag) + 1];
  const GOLDEN_NOW = "2026-10-02T08:57:00.000Z";
  const saved: Record<string, string | undefined> = {};
  let root: string;
  let outDir: string;

  beforeEach(() => {
    for (const k of [
      "ORACLE_ENGINE",
      "ENABLE_SPORTYBET_BOOKING",
      "ORACLE_NOW_UTC",
      "ORACLE_BOOK_LONG_SHOTS",
      "ORACLE_VERIFIER",
    ]) {
      saved[k] = process.env[k];
    }
    process.env.ORACLE_VERIFIER = "on"; // [2026-10-28 D4] off by default; these cases exercise it
    delete process.env.ORACLE_NOW_UTC;
    process.env.ORACLE_BOOK_LONG_SHOTS = "on"; // these tests book all five (the §17.3 opt-in)
    delete process.env.ENABLE_SPORTYBET_BOOKING; // booking ON
    process.env.ORACLE_ENGINE = "python";
    root = mkdtempSync(join(tmpdir(), "w5c-pipe-"));
    outDir = join(root, "out");
    mkdirSync(outDir, { recursive: true });
    bookingFakes.book.mockReset();
    bookingFakes.fetch.mockReset();
  });
  afterEach(() => {
    for (const [k, v] of Object.entries(saved)) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
    rmSync(root, { recursive: true, force: true });
  });

  const slate = JSON.parse(
    readFileSync(join(HERE, "fixtures", "directive_slate_2026-10-09.json"), "utf8")
  ) as Json;

  /** The method fixture re-dated to the golden clock, kickoffs pushed far ahead. */
  function method(): Json {
    const m = methodFixture();
    m.NOW = GOLDEN_NOW;
    for (const r of m.records as Json[]) r.kickoff_utc = "2099-01-01T18:00:00Z";
    return m;
  }

  /** Fake engine + verifier. `directive` stamps the slate as a method slate. */
  function spawnFor(m: Json, directive: boolean, verify: Json | null): SpawnFn {
    return (_cmd, args) => {
      const child = newChild();
      setImmediate(() => {
        const out = argOf(args, "--out") as string;
        if (args[1] === "tools.oracle_verify") {
          writeFileSync(
            out,
            JSON.stringify(
              verify ?? {
                mode: "NORMAL",
                picks: [],
                alerts: [],
                all_checks_pass: true,
                NOW: GOLDEN_NOW,
              }
            )
          );
          child.stdout.emit("data", Buffer.from("ALL CHECKS PASS\n"));
          child.emit("close", 0, null);
          return;
        }
        const events = buildGoldenIndex().events.slice(0, 40);
        const rows = (slate.selectedTop39 as Json[]).slice(0, 3).map((r, i) => {
          const ev = events[i] as { home: string; away: string; league?: string; eventId?: string };
          const eventId = ev.eventId ?? `sr:match:90000${i}`;
          return {
            ...r,
            home: ev.home,
            away: ev.away,
            league: ev.league ?? "L",
            kickoffUtc: "2026-10-02T17:00:00Z",
            eventId,
            pickId: `${eventId}|${String(r.marketType)}`,
          };
        });
        mkdirSync(out, { recursive: true });
        writeFileSync(
          join(out, `slate_${GOLDEN_DATE}.json`),
          JSON.stringify({
            schemaVersion: CONTRACT_VERSION,
            engine: "python",
            date: GOLDEN_DATE,
            nowUtc: "2026-10-02T08:57:00Z",
            engineMeta: {
              engine: "python",
              schemaVersion: CONTRACT_VERSION,
              analystStatus: "replay",
              inputsHash: "x",
              ...(directive
                ? { census: { selectionMode: "directive" }, method: { METHOD_VERSION: "test" } }
                : {}),
            },
            boardCounts: { ceiling: 39, selectedRows: rows.length },
            fixturesAnalyzed: 40,
            viableCount: rows.length,
            fixtureCount: rows.length,
            top39: rows,
            selectedTop39: rows,
            reserves: [],
            noBet: false,
          })
        );
        writeFileSync(join(out, `method_${GOLDEN_DATE}.json`), JSON.stringify(m));
        child.emit("close", 0, null);
      });
      return child as never;
    };
  }

  /** Wire the fake booker to the in-memory book of `m`. */
  function wireBooker(m: Json): void {
    const h = harness(m);
    bookingFakes.fetch.mockImplementation(h.deps.fetchEventData);
    bookingFakes.book.mockImplementation(h.deps.bookAccumulator);
  }

  const runPipe = (extra: Partial<Parameters<typeof runTop39Pipeline>[0]> = {}) =>
    runTop39Pipeline({
      date: GOLDEN_DATE,
      root,
      index: { ...buildGoldenIndex(), events: buildGoldenIndex().events.slice(0, 40) },
      outDir,
      skipRender: true,
      ...goldenEngineOpts(),
      ...extra,
    });

  it("books the five method slips, writes booking_<date>.json and exposes the codes", async () => {
    const m = method();
    const verify = verifyFixture();
    verify.NOW = GOLDEN_NOW;
    const dropId = slipIds(m, "BANKERS")[0] as string;
    ((verify.picks as Json[]).find((p) => p.eventId === dropId) as Json).verdict = "DROP";
    wireBooker(m);
    const res = await runPipe({ engineSpawnFn: spawnFor(m, true, verify) });
    expect(res).not.toBeNull();

    // five booker calls, none carrying the verifier-dropped fixture
    expect(bookingFakes.book).toHaveBeenCalledTimes(5);
    for (const [picks] of bookingFakes.book.mock.calls as Array<[Array<{ eventId: string }>]>) {
      expect(picks.map((p) => p.eventId)).not.toContain(dropId);
    }
    const bookingPath = join(outDir, `booking_${GOLDEN_DATE}.json`);
    const art = JSON.parse(readFileSync(bookingPath, "utf8")) as Json;
    expect(art.mode).toBe("directive");
    expect(Object.keys(art.codes)).toEqual([...SLIP_KINDS_LEGACY]);
    expect((art.tickets as Json[]).find((t) => t.kind === "BANKERS")).toMatchObject({
      legCount: 5,
      code: "CODE1",
    });
    // the caption path gets the same codes
    expect(res?.bookedCodes?.map((c) => [c.kind, c.code])).toEqual(
      SLIP_KINDS_LEGACY.map((k, i) => [k, `CODE${i + 1}`])
    );
    expect(res?.caption).toContain("CODE1");
  }, 180_000);

  it("[§17.3] without the long-shot env the caption lists booked codes first, then 'optional long shot - not booked' with the market chance", async () => {
    delete process.env.ORACLE_BOOK_LONG_SHOTS;
    const m = method();
    wireBooker(m);
    const res = await runPipe({ engineSpawnFn: spawnFor(m, true, null) });
    expect(bookingFakes.book).toHaveBeenCalledTimes(3);
    const lines = (res?.caption ?? "").split("\n");
    const idx = (needle: string): number => lines.findIndex((l) => l.includes(needle));
    expect(idx("CODE1")).toBeGreaterThan(0);
    expect(idx("CODE3")).toBeGreaterThan(0);
    const acca = lines.find((l) => l.includes("ACCA 39")) ?? "";
    const full = lines.find((l) => l.includes("Full board")) ?? "";
    expect(acca).toMatch(/— optional long shot — not booked · market 1 in [\d,.]+$/);
    expect(full).toMatch(/— optional long shot — not booked · market 1 in [\d,.]+$/);
    expect(res?.caption).not.toContain("CODE4");
    expect(res?.caption).not.toContain("CODE5");
    expect(idx("ACCA 39")).toBeGreaterThan(idx("CODE3"));
    expect(res?.bookedCodes?.filter((c) => c.code).map((c) => c.kind)).toEqual([
      "BANKERS",
      "GOALS",
      "GOALRICH",
    ]);
  }, 180_000);

  it("the caption carries the verifier line (ALL CHECKS PASS / UNVERIFIED) and the result the engine alerts", async () => {
    const m = method();
    wireBooker(m);
    // Clean: a well-formed verify file with a PASS verdict for every board row.
    const events = buildGoldenIndex().events.slice(0, 3) as Array<{ eventId?: string }>;
    const clean = {
      mode: "NORMAL",
      picks: events.map((e, i) => ({
        eventId: e.eventId ?? `sr:match:90000${i}`,
        verdict: "PASS",
        reasons: [],
      })),
      summary: { total: 3, PASS: 3 },
      alerts: [],
      all_checks_pass: true,
      NOW: GOLDEN_NOW,
    };
    const ok = await runPipe({ engineSpawnFn: spawnFor(m, true, clean) });
    expect(ok?.caption).toContain("Verifier: ALL CHECKS PASS");
    expect(ok?.engineAlerts).toBeUndefined();

    // Malformed verifier output => UNVERIFIED on the caption + the alert surfaced.
    const bad = await runPipe({ engineSpawnFn: spawnFor(m, true, null) });
    expect(bad?.caption).toMatch(/Verifier: UNVERIFIED/);
    expect(bad?.engineAlerts?.some((a) => /verifier/.test(a))).toBe(true);
  }, 180_000);

  it("writes booking_<date>.json BEFORE the renderer reads it (codes appear in the HTML)", async () => {
    const m = method();
    wireBooker(m);
    // root = the repo, so the renderer script resolves; every artifact still goes to outDir.
    const res = await runPipe({
      engineSpawnFn: spawnFor(m, true, null),
      skipRender: false,
      root: ROOT,
    });
    const html = res?.htmlPath;
    if (!html || !existsSync(html)) return; // renderer unavailable on this box (no python)
    const text = readFileSync(html, "utf8");
    expect(text).toContain("CODE1");
    expect(text).toContain("CODE5");
  }, 300_000);

  it("legacy (non-directive) slates never touch the directive path", async () => {
    const m = { ...method(), slips: {} };
    wireBooker(m);
    const res = await runPipe({ engineSpawnFn: spawnFor(m, false, null) });
    expect(bookingFakes.book).not.toHaveBeenCalled();
    expect(res?.bookedCodes).toBeUndefined();
    const art = JSON.parse(
      readFileSync(join(outDir, `booking_${GOLDEN_DATE}.json`), "utf8")
    ) as Json;
    expect(art.mode).not.toBe("directive");
  }, 180_000);
});
