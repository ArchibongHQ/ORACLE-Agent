/** [v6 phase 2, F2] A ladder-v1 booking artifact: the pipeline's compact caption already carries every
 *  code, so the worker merge leaves it unchanged and adds no line for the dropped kinds. A core-v1
 *  artifact (no `slipLayout`) is merged exactly as before (captionCodes.test.ts). */
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { slipKindLines, withBookingCodes } from "../src/captionCodes.js";

const dirs: string[] = [];
afterEach(() => {
  for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true });
});

function rootWith(artifact: unknown): string {
  const root = mkdtempSync(join(tmpdir(), "s4-ladder-"));
  dirs.push(root);
  mkdirSync(join(root, ".tmp"), { recursive: true });
  writeFileSync(join(root, ".tmp", "booking_2026-11-20.json"), JSON.stringify(artifact));
  return root;
}

const tickets = [
  { kind: "TOP39", label: "Top best 40 (40)", code: "AAA111", totalOdds: 900, booked: 40 },
  {
    kind: "TOP39_TOP3",
    label: "Top best 40 (Top 3) (3)",
    code: "BBB222",
    totalOdds: 2.1,
    booked: 3,
  },
];
const caption = [
  "ORACLE · Fri 20 Nov 2026 · 40 picks (max 40) · 30 value · 0 banker selection",
  "🎟 Top 40: AAA111 @900.00 · T3 BBB222",
  "Verifier: ALL CHECKS PASS",
  "Odds as at 05:49 UTC — booking codes load at current prices",
].join("\n");

describe("[v6 phase 2] worker caption merge, ladder-v1", () => {
  it("returns the pipeline caption unchanged for a ladder-v1 artifact", () => {
    const root = rootWith({
      tickets,
      omissions: [],
      slipLayout: "ladder-v1",
      slipOrder: ["TOP39", "TOP39_TOP3"],
    });
    const out = withBookingCodes(caption, "2026-11-20", root);
    expect(out).toBe(caption);
    for (const n of ["Elite", "Random 25", "Lower confidence"]) expect(out).not.toContain(n);
  });
  it("slipKindLines adds no delivery-set kind for a ladder-v1 artifact, but does for core-v1", () => {
    const ladder = slipKindLines({ tickets, omissions: [], slipLayout: "ladder-v1" }).map(
      (l) => l.kind
    );
    expect(ladder).toEqual(["TOP39", "TOP39_TOP3"]);
    const core = slipKindLines({ tickets, omissions: [] }).map((l) => l.kind);
    expect(core).toEqual(expect.arrayContaining(["ELITE_BANKERS", "RANDOM_25", "LOWCONF"]));
  });
});
