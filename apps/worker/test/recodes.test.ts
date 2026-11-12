/**
 * [2026-11-11] `--recodes` delivery half: the gates that keep a recovery from
 * becoming a second, unreasoned delivery.
 *
 * The booking half is pinned in `packages/runtime/test/recodes.test.ts`. What is
 * left here is the part that touches Telegram and the delivery ledger:
 *   - no written reason (>= 12 chars) ⇒ nothing happens at all;
 *   - a `--dry-run` rehearses and sends NOTHING (not even one part);
 *   - a day with no missing codes sends nothing;
 *   - a render that produced no page is refused instead of delivered.
 */
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  sendTelegramDocument: vi.fn(async () => true),
  recodesDay: vi.fn(),
  renderTop39Html: vi.fn(),
  writeHeartbeat: vi.fn(),
}));

// The real modules read `.env`, spawn python and build the engine config at import
// time; none of that is under test here.
vi.mock("../src/workerContext.js", () => ({ ROOT: ".", env: {}, PYTHON_BIN: "" }));
vi.mock("../src/workerUtils.js", () => ({
  watDateString: () => "2026-11-11",
  writeHeartbeat: mocks.writeHeartbeat,
}));
// `truncateCaption` drags in the whole acquisition graph; the captions in these
// tests are far under 1024 characters anyway.
vi.mock("../src/dailyAcquisition.js", () => ({
  truncateCaption: (caption: string) => caption,
}));
vi.mock("@oracle/notify", () => ({
  redeliveryReasonOk: (reason: unknown) => typeof reason === "string" && reason.trim().length >= 12,
  sendTelegramDocument: mocks.sendTelegramDocument,
}));
vi.mock("@oracle/runtime", () => ({
  recodesDay: mocks.recodesDay,
  renderTop39Html: mocks.renderTop39Html,
}));

const REASON = "codes missing: DNS outage during booking";

/** The shape `recodesDay` returns, with the parts the delivery half reads. */
function day(over: Record<string, unknown> = {}) {
  return {
    date: "2026-11-11",
    missing: [{ kind: "TOP39", reason: "booking unavailable" }],
    issued: ["TOP39"],
    stillMissing: [],
    artifactPath: ".tmp/booking_2026-11-11.json",
    render: {
      htmlPath: ".tmp/reports/oracle-top39-bets-2026-11-11.html",
      htmlPartPaths: [".tmp/reports/oracle-top39-bets-2026-11-11.html"],
      error: null,
    },
    caption: "ORACLE · Wed 11 Nov 2026",
    changed: true,
    log: ["[recodes] SLIP-BOOKED TOP39: code=HUU386 booked=32"],
    ...over,
  };
}

async function load() {
  const { runRecodesCli } = await import("../src/recodes.js");
  return runRecodesCli;
}

afterEach(() => {
  mocks.sendTelegramDocument.mockClear();
  mocks.recodesDay.mockReset();
  mocks.renderTop39Html.mockReset();
  mocks.writeHeartbeat.mockClear();
});

describe("[2026-11-11] --recodes: never a delivery without a reason", () => {
  it("refuses an empty or short reason before booking anything", async () => {
    const runRecodesCli = await load();
    await expect(runRecodesCli({ reason: "" })).rejects.toThrow(/needs a written reason/);
    await expect(runRecodesCli({ reason: "dns" })).rejects.toThrow(/needs a written reason/);
    expect(mocks.recodesDay).not.toHaveBeenCalled();
    expect(mocks.sendTelegramDocument).not.toHaveBeenCalled();
  });
});

describe("[2026-11-11] --recodes: what actually goes out", () => {
  it("re-sends the re-coded card with the reason recorded for the ledger", async () => {
    mocks.recodesDay.mockResolvedValue(day());
    const runRecodesCli = await load();
    const res = await runRecodesCli({ reason: REASON, root: "." });

    expect(res.delivered).toBe(true);
    expect(res.sent).toBe(1);
    const opts = mocks.sendTelegramDocument.mock.calls[0]?.[4] as {
      forceRedelivery?: boolean;
      redeliveryReason?: string;
      deliveryDate?: string;
      ledgerRoot?: string;
    };
    expect(opts).toMatchObject({
      deliveryDate: "2026-11-11",
      forceRedelivery: true,
      redeliveryReason: REASON,
      ledgerRoot: ".",
    });
    expect(mocks.writeHeartbeat).toHaveBeenCalledWith(
      "recodes",
      expect.objectContaining({ date: "2026-11-11", reason: REASON, parts: 1 })
    );
  });

  it("a dry run books and renders, and sends nothing", async () => {
    mocks.recodesDay.mockResolvedValue(day());
    const runRecodesCli = await load();
    const res = await runRecodesCli({ reason: REASON, root: ".", dryRun: true });

    expect(res.sent).toBe(0);
    expect(res.delivered).toBe(false);
    expect(mocks.sendTelegramDocument).not.toHaveBeenCalled();
    expect(mocks.writeHeartbeat).not.toHaveBeenCalled();
    // It still asked for the rehearsal (artifact untouched, pages rendered).
    expect(mocks.recodesDay.mock.calls[0]?.[0]).toMatchObject({
      date: "2026-11-11",
      dryRun: true,
    });
  });

  it("refuses to deliver when the renderer produced no page", async () => {
    mocks.recodesDay.mockResolvedValue(
      day({ render: { htmlPath: null, htmlPartPaths: [], error: "renderer exit 1" } })
    );
    const runRecodesCli = await load();
    await expect(runRecodesCli({ reason: REASON, root: "." })).rejects.toThrow(
      /renderer produced no page/
    );
    expect(mocks.sendTelegramDocument).not.toHaveBeenCalled();
  });

  it("sends nothing on a day where every eligible slip already has a code", async () => {
    mocks.recodesDay.mockResolvedValue(day({ missing: [], issued: [], changed: false }));
    const runRecodesCli = await load();
    const res = await runRecodesCli({ reason: REASON, root: "." });
    expect(res.delivered).toBe(false);
    expect(mocks.sendTelegramDocument).not.toHaveBeenCalled();
  });
});

/* ══ `--resend`: the same board, one more reasoned delivery ═══════════════════ */

describe("[2026-11-11] --resend: re-send the card, never rebuild it", () => {
  /** A sandbox with a board artifact (caption + engineMeta) and a booking artifact
   *  holding one code, so the caption merge is exercised for real. */
  function boardSandbox() {
    const root = mkdtempSync(join(tmpdir(), "oracle-resend-"));
    mkdirSync(join(root, ".tmp", "reports"), { recursive: true });
    const date = "2026-11-11";
    writeFileSync(
      join(root, ".tmp", `top39_final_${date}.json`),
      JSON.stringify({
        date,
        engineMeta: { engine: "python", engineId: "hfpts" },
        delivery: {
          caption: [
            "ORACLE · Wed 11 Nov 2026 · 32 picks",
            "🎟 Top 40 (32) — not booked (not booked yet)",
            "🏁 Def & Results (16) — not booked (not booked yet)",
          ].join("\n"),
        },
      })
    );
    writeFileSync(
      join(root, ".tmp", `booking_${date}.json`),
      JSON.stringify({
        date,
        tickets: [
          { kind: "TOP39", label: "Top best 40 (Full) (32)", code: "HUU386", totalOdds: 30.5 },
          {
            kind: "RESULTS",
            label: "Defence & Results (Full) (16)",
            code: "VZFDHR",
            totalOdds: 29.02,
          },
        ],
      })
    );
    return { root, date };
  }

  it("sends the same board again with the reason recorded, codes in the caption", async () => {
    const { root, date } = boardSandbox();
    mocks.renderTop39Html.mockResolvedValue({
      htmlPath: join(root, ".tmp", "reports", `oracle-top39-bets-${date}.html`),
      htmlPartPaths: [join(root, ".tmp", "reports", `oracle-top39-bets-${date}.html`)],
      error: null,
    });
    const { runResendCli } = await import("../src/recodes.js");
    const res = await runResendCli({ reason: REASON, root, date });

    expect(res.delivered).toBe(true);
    expect(res.caption).toContain("HUU386");
    expect(res.caption).toContain("VZFDHR"); // the short-name alias, on a real path
    const caption = mocks.sendTelegramDocument.mock.calls[0]?.[3] as string;
    expect(caption).toContain("VZFDHR");
    expect(caption.length).toBeLessThanOrEqual(1024);
    expect(mocks.sendTelegramDocument.mock.calls[0]?.[4]).toMatchObject({
      deliveryDate: date,
      forceRedelivery: true,
      redeliveryReason: REASON,
    });
    expect(mocks.writeHeartbeat).toHaveBeenCalledWith(
      "recodes",
      expect.objectContaining({ mode: "resend", date, reason: REASON })
    );
    // it never booked: the recovery path that only re-sends must not touch codes
    expect(mocks.recodesDay).not.toHaveBeenCalled();
  });

  it("refuses without a reason, and refuses when the renderer produces no page", async () => {
    const { root, date } = boardSandbox();
    const { runResendCli } = await import("../src/recodes.js");
    await expect(runResendCli({ reason: "too short", root, date })).rejects.toThrow(
      /needs a written reason/
    );
    mocks.renderTop39Html.mockResolvedValue({
      htmlPath: null,
      htmlPartPaths: [],
      error: "renderer exit 1",
    });
    await expect(runResendCli({ reason: REASON, root, date })).rejects.toThrow(/produced no page/);
    expect(mocks.sendTelegramDocument).not.toHaveBeenCalled();
  });

  it("a dry run renders and sends nothing", async () => {
    const { root, date } = boardSandbox();
    mocks.renderTop39Html.mockResolvedValue({
      htmlPath: join(root, ".tmp", "reports", `x-${date}.html`),
      htmlPartPaths: [join(root, ".tmp", "reports", `x-${date}.html`)],
      error: null,
    });
    const { runResendCli } = await import("../src/recodes.js");
    const res = await runResendCli({ reason: REASON, root, date, dryRun: true });
    expect(res.sent).toBe(0);
    expect(res.delivered).toBe(false);
    expect(mocks.sendTelegramDocument).not.toHaveBeenCalled();
  });

  it("refuses a date with no board on disk", async () => {
    const root = mkdtempSync(join(tmpdir(), "oracle-resend-empty-"));
    const { runResendCli } = await import("../src/recodes.js");
    await expect(runResendCli({ reason: REASON, root, date: "2026-11-11" })).rejects.toThrow(
      /no board artifact/
    );
  });
});
