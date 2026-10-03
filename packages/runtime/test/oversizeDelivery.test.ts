import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { gunzipSync } from "node:zlib";
import { describe, expect, it } from "vitest";
import { TELEGRAM_HTML_BUDGET_BYTES } from "../src/fixtureWorkbook.js";
import { gzipOversizePart, TELEGRAM_SEND_CAP_BYTES } from "../src/top39Pipeline.js";

/** [2026-10-03 owner ruling] The HTML allowance IS the 50MB Telegram cap, and
 *  anything still over it after the <details>-boundary split is gzipped by
 *  the sender — never silently skipped (the 2026-09-12 81.6MB → 413 shape). */

describe("oversize delivery budget", () => {
  it("pins the send cap at 50MB on both layers", () => {
    expect(TELEGRAM_SEND_CAP_BYTES).toBe(50 * 1024 * 1024);
    // The split budget and the send cap must agree: a part that fits the
    // split must also fit the sender, or the pipeline promises what the
    // transport refuses.
    expect(TELEGRAM_HTML_BUDGET_BYTES).toBe(TELEGRAM_SEND_CAP_BYTES);
  });

  it("passes a small part through untouched", () => {
    const dir = mkdtempSync(join(tmpdir(), "oversize-"));
    const p = join(dir, "oracle-top39-bets-2026-10-03.html");
    writeFileSync(p, "<html>small</html>");
    expect(gzipOversizePart(p)).toBe(p);
  });

  it("passes a missing path through (never throws)", () => {
    expect(gzipOversizePart(join(tmpdir(), "does-not-exist-12345.html"))).toBe(
      join(tmpdir(), "does-not-exist-12345.html")
    );
  });

  it("gzips an oversize part and round-trips the bytes", () => {
    const dir = mkdtempSync(join(tmpdir(), "oversize-"));
    const p = join(dir, "oracle-top39-bets-2026-10-03-part1of1.html");
    // 51MB of zeros: writes in ~50ms, gzips to ~50KB (HTML-like ratio).
    writeFileSync(p, Buffer.alloc(51 * 1024 * 1024, 0x30));
    const out = gzipOversizePart(p);
    expect(out).toBe(`${p}.gz`);
    expect(gunzipSync(readFileSync(out)).length).toBe(51 * 1024 * 1024);
  });
});
