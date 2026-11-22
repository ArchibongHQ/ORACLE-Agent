/**
 * [2026-11-11] `--recodes`: re-issue a delivered day's MISSING booking codes from
 * the artifacts on disk.
 *
 * The defect this exists for: a 4.5-minute DNS outage during the board re-price
 * left `.tmp/booking_2026-11-11.json` holding ONE code (LOWCONF: `GU5252`, made of
 * events the outage never touched) and thirteen "no picks could be mapped"
 * tickets. The board was fine and every leg was still pre-kickoff, so the day
 * needed its codes re-issued, not the engine re-run.
 *
 * The invariants pinned here:
 *   - a kind that already has a code is NEVER re-booked (no second code for a slip
 *     the owner already holds);
 *   - only the kinds with no code are passed to `bookDirectiveSlips` (`onlyKinds`);
 *   - the merged artifact keeps every old ticket byte-for-byte except the ones
 *     re-booked, keeps its order, derives `codes`/`code`/`error` from the merged
 *     tickets, drops the re-coded kinds' omissions and records when/why it changed;
 *   - a day where nothing is missing is a no-op (no booking, no render).
 */
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it, vi } from "vitest";
import {
  mergeRecodedArtifact,
  missingCodeKinds,
  type RecodesOpts,
  recodesDay,
} from "../src/recodes.js";
import type { DirectiveBookingOutcome } from "../src/top39Pipeline.js";

const t = (kind: string, code: string | null, extra: Record<string, unknown> = {}) => ({
  kind,
  label: `${kind} (3)`,
  code,
  loadUrl: code ? `https://www.sportybet.com/ng/?shareCode=${code}` : null,
  totalOdds: code ? 12.5 : 0,
  legCount: code ? 3 : 0,
  booked: code ? 3 : 0,
  unmatched: code ? 0 : 3,
  hitProbModel: 0.2,
  hitProbFair: 0.18,
  evModel: 0.05,
  droppedLegs: [],
  verifierDropped: [],
  legs: code ? [{ eventId: `ev-${kind}`, market: "Over/Under", odds: 1.9 }] : [],
  ...extra,
});

/** The 2026-11-11 shape: one booked slip, thirteen wire failures. */
const dayAfterOutage = () => ({
  date: "2026-11-11",
  mode: "directive",
  codes: { LOWCONF: { code: "GU5252" } },
  tickets: [
    t("LOWCONF", "GU5252"),
    t("TOP39", null, {
      error: "booking unavailable - SportyBet unreachable (TypeError:ENOTFOUND)",
    }),
    t("BTTS_GG", null, {
      error: "booking unavailable - SportyBet unreachable (TypeError:ENOTFOUND)",
    }),
    t("HALVES", null, { error: "the method sets book_by_default to false" }),
    t("ACCA39", null, { optionalLongShot: true }),
  ],
  omissions: ["TOP39: 0 of 12 legs matched", "CORNERS: no qualifying legs"],
  error: undefined,
});

describe("[2026-11-11] missingCodeKinds: who is actually owed a code", () => {
  it("lists the eligible failures and ignores held-back slips", () => {
    expect(missingCodeKinds(dayAfterOutage()).map((m) => m.kind)).toEqual(["TOP39", "BTTS_GG"]);
  });

  it("counts nothing when every eligible slip already has a code", () => {
    expect(missingCodeKinds({ tickets: [t("LOWCONF", "GU5252"), t("TOP39", "AB1234")] })).toEqual(
      []
    );
  });

  it("survives a malformed artifact", () => {
    expect(missingCodeKinds({})).toEqual([]);
    expect(missingCodeKinds({ tickets: "nope" })).toEqual([]);
  });
});

describe("[2026-11-11] mergeRecodedArtifact: never a second code, never a lost one", () => {
  it("keeps GU5252, adds the new code in the same slot, derives every field", () => {
    const merged = mergeRecodedArtifact(
      dayAfterOutage(),
      {
        tickets: [
          t("TOP39", "NEW111", {
            legs: [{ eventId: "ev-1" }],
            liveUnverified: [{ fixture: "A v B" }],
          }),
        ],
        omissions: [],
      },
      ["TOP39"],
      "codes missing: DNS outage during booking",
      "2026-11-11T09:00:00.000Z"
    );
    const tickets = merged.tickets as Array<Record<string, unknown>>;
    expect(tickets.map((x) => x.kind)).toEqual(["LOWCONF", "TOP39", "BTTS_GG", "HALVES", "ACCA39"]);
    expect(tickets[0]?.code).toBe("GU5252"); // untouched, still first
    expect(tickets[1]?.code).toBe("NEW111"); // the re-booked one, in its old slot
    expect(merged.codes).toMatchObject({
      LOWCONF: { code: "GU5252" },
      TOP39: { code: "NEW111", legCount: 3, totalOdds: 12.5 },
    });
    expect(merged.code).toBe("GU5252");
    expect(merged.error).toBeUndefined();
    expect(merged.liveUnverified).toEqual([{ slip: "TOP39", fixture: "A v B" }]);
    // TOP39 is no longer omitted; CORNERS' omission is untouched.
    expect(merged.omissions).toEqual(["CORNERS: no qualifying legs"]);
    expect(merged.recodes).toMatchObject({
      at: "2026-11-11T09:00:00.000Z",
      reason: "codes missing: DNS outage during booking",
      rebooked: ["TOP39"],
      issued: ["LOWCONF", "TOP39"],
    });
  });

  it("an existing code is never overwritten by a fresh ticket for a kind not re-booked", () => {
    const merged = mergeRecodedArtifact(
      dayAfterOutage(),
      { tickets: [t("LOWCONF", "SHOULD_NOT_WIN")], omissions: [] },
      ["TOP39"],
      "codes missing: DNS outage during booking",
      "2026-11-11T09:00:00.000Z"
    );
    expect((merged.codes as Record<string, { code: string }>).LOWCONF?.code).toBe("GU5252");
  });

  it("records an error only when nothing at all carries a code", () => {
    const merged = mergeRecodedArtifact(
      { date: "d", tickets: [t("TOP39", null, { error: "wire" })], omissions: [] },
      { tickets: [t("TOP39", null, { error: "wire" })] },
      ["TOP39"],
      "codes missing: DNS outage during booking"
    );
    expect(merged.code).toBeNull();
    expect(String(merged.error)).toMatch(/no ticket returned a code/);
  });
});

/* ── the tool itself, with the booking and the renderer injected ─────────────── */

function sandbox(): { root: string; tmpDir: string; date: string } {
  const root = mkdtempSync(join(tmpdir(), "oracle-recodes-"));
  const tmpDir = join(root, ".tmp");
  const date = "2026-11-11";
  mkdirSync(tmpDir, { recursive: true });
  writeFileSync(join(tmpDir, `booking_${date}.json`), JSON.stringify(dayAfterOutage(), null, 2));
  writeFileSync(
    join(tmpDir, `top39_final_${date}.json`),
    JSON.stringify(
      {
        date,
        engineMeta: { engine: "python", engineId: "hfpts" },
        delivery: { caption: "ORACLE 2026-11-11\nElite / Bankers (5) — not booked" },
      },
      null,
      2
    )
  );
  return { root, tmpDir, date };
}

const outcome = (tickets: DirectiveBookingOutcome["tickets"]): DirectiveBookingOutcome => ({
  tickets,
  omissions: [],
});

describe("[2026-11-11] recodesDay", () => {
  it("re-books ONLY the kinds with no code, merges, and re-renders", async () => {
    const { root, tmpDir, date } = sandbox();
    const book = vi.fn(async (_input: { onlyKinds?: readonly string[] }) =>
      outcome([t("TOP39", "NEW111"), t("BTTS_GG", "NEW222")] as never)
    );
    const render = vi.fn(async () => ({
      htmlPath: join(tmpDir, "reports", `oracle-top39-bets-${date}.html`),
      htmlPartPaths: [join(tmpDir, "reports", `oracle-top39-bets-${date}.html`)],
      error: null,
    }));
    const deps: RecodesOpts["deps"] = {
      loadDirectiveInputs: (() => ({
        method: { METHOD_VERSION: "2026-10-15.1", slips: {} },
        verify: null,
      })) as never,
      bookDirectiveSlips: book as never,
      renderTop39Html: render as never,
      loadBookingSafetyParams: (() => ({})) as never,
      booking: {} as never,
      isBannedEventId: () => false,
      now: () => new Date("2026-11-11T09:00:00.000Z"),
    };

    const res = await recodesDay({
      date,
      root,
      tmpDir,
      reason: "codes missing: DNS outage during booking",
      log: () => {},
      deps,
    });

    // only the missing kinds were booked — LOWCONF/HALVES/ACCA39 never touched
    expect(book.mock.calls[0]?.[0]?.onlyKinds).toEqual(["TOP39", "BTTS_GG"]);
    expect(res.issued).toEqual(["TOP39", "BTTS_GG"]);
    expect(res.stillMissing).toEqual([]);
    expect(res.changed).toBe(true);
    expect(res.caption).toContain("ORACLE 2026-11-11");

    const written = JSON.parse(readFileSync(res.artifactPath, "utf8")) as {
      codes: Record<string, { code: string }>;
      tickets: Array<{ kind: string; code: string | null }>;
      recodes: { reason: string };
    };
    expect(written.codes.LOWCONF?.code).toBe("GU5252"); // the owner's existing code
    expect(written.codes.TOP39?.code).toBe("NEW111");
    expect(written.codes.BTTS_GG?.code).toBe("NEW222");
    expect(written.tickets.map((x) => x.kind)).toEqual([
      "LOWCONF",
      "TOP39",
      "BTTS_GG",
      "HALVES",
      "ACCA39",
    ]);
    expect(written.recodes.reason).toBe("codes missing: DNS outage during booking");
    expect(render).toHaveBeenCalledOnce();
  });

  it("is a no-op when every eligible slip already has a code", async () => {
    const { root, tmpDir, date } = sandbox();
    writeFileSync(
      join(tmpDir, `booking_${date}.json`),
      JSON.stringify({
        ...dayAfterOutage(),
        tickets: [t("LOWCONF", "GU5252"), t("TOP39", "AB1234")],
      })
    );
    const book = vi.fn();
    const res = await recodesDay({
      date,
      root,
      tmpDir,
      reason: "codes missing: DNS outage during booking",
      log: () => {},
      deps: { bookDirectiveSlips: book as never },
    });
    expect(res.changed).toBe(false);
    expect(res.issued).toEqual([]);
    expect(book).not.toHaveBeenCalled();
  });

  it("a dry run books and reports, but never rewrites the day's only artifact", async () => {
    const { root, tmpDir, date } = sandbox();
    const before = readFileSync(join(tmpDir, `booking_${date}.json`), "utf8");
    const book = vi.fn(async (_input: { onlyKinds?: readonly string[] }) =>
      outcome([t("TOP39", "NEW111"), t("BTTS_GG", "NEW222")] as never)
    );
    const res = await recodesDay({
      date,
      root,
      tmpDir,
      reason: "codes missing: DNS outage during booking",
      dryRun: true,
      log: () => {},
      deps: {
        loadDirectiveInputs: (() => ({
          method: { METHOD_VERSION: "2026-10-15.1", slips: {} },
          verify: null,
        })) as never,
        bookDirectiveSlips: book as never,
        renderTop39Html: (async () => ({
          htmlPath: null,
          htmlPartPaths: [],
          error: "not rendered in this test",
        })) as never,
        loadBookingSafetyParams: (() => ({})) as never,
        booking: {} as never,
        isBannedEventId: () => false,
        now: () => new Date("2026-11-11T09:00:00.000Z"),
      },
    });
    // The rehearsal still tells the operator what a real run would issue…
    expect(res.issued).toEqual(["TOP39", "BTTS_GG"]);
    expect(res.log.join("\n")).toMatch(/dry run — artifact NOT rewritten/);
    // …and the artifact on disk is byte-for-byte what it was (GU5252 and all).
    expect(readFileSync(join(tmpDir, `booking_${date}.json`), "utf8")).toBe(before);
  });

  it("refuses when the day's method file is gone instead of half-booking", async () => {
    const { root, tmpDir, date } = sandbox();
    await expect(
      recodesDay({
        date,
        root,
        tmpDir,
        reason: "codes missing: DNS outage during booking",
        log: () => {},
        deps: { loadDirectiveInputs: (() => null) as never },
      })
    ).rejects.toThrow(/method file .* is not on disk/);
  });

  it("refuses a non-directive board", async () => {
    const { root, tmpDir, date } = sandbox();
    writeFileSync(
      join(tmpDir, `booking_${date}.json`),
      JSON.stringify({ ...dayAfterOutage(), mode: "slip-policy" })
    );
    writeFileSync(
      join(tmpDir, `top39_final_${date}.json`),
      JSON.stringify({ date, engineMeta: { engine: "python" }, delivery: { caption: "x" } })
    );
    await expect(
      recodesDay({
        date,
        root,
        tmpDir,
        reason: "codes missing: DNS outage during booking",
        log: () => {},
        deps: {},
      })
    ).rejects.toThrow(/not a directive-engine board/);
  });
});
