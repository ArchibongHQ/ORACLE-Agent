/**
 * [2026-10-10 W3] A directive-mode (ORACLE method) slate must pass the TS side
 * of the seam: the closed JSON schema (incl. the optional `noBetFixtures`
 * census) and the harness V-1 tally re-count.
 *
 * Why: on 2026-10-09 an unregistered vote vocabulary made V-1 fail closed and
 * block the board. The fixture is a trimmed slate from the real command
 *   python -m tools.oracle_engine run --date 2026-10-09 --analyst off
 *     --sidecar docs/evidence/directive/2026-10-09/sportybet_sidecar_2026-10-09.json.gz
 *     --now 2026-10-09T14:25:00Z
 * so the row `tally.blocks` carry the engine's real family names
 * (Season, Recent5, xG(real), H2H, Table, Context). Plain English: this proves
 * the board the method writes is one the runtime will accept.
 */
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import { describe, expect, it } from "vitest";
import {
  type HarnessInput,
  pythonTallySample,
  runValidationHarness,
} from "../src/validationHarness.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..", "..", "..");
const schema = JSON.parse(readFileSync(join(ROOT, "contract", "slate.schema.json"), "utf8"));
const validate = new Ajv2020({ allErrors: true, strict: false }).compile(schema);
const fixture = (): Record<string, unknown> & {
  selectedTop39: Array<Record<string, unknown> & { tally: { blocks: Array<{ block: string }> } }>;
  noBetFixtures: Array<Record<string, unknown>>;
} => JSON.parse(readFileSync(join(HERE, "fixtures", "directive_slate_2026-10-09.json"), "utf8"));

const harnessInput = (slate: ReturnType<typeof fixture>): HarnessInput => ({
  date: "2026-10-09",
  cutoffUtc: "2026-10-09T14:25:00.000Z",
  samples: slate.selectedTop39.map((r) => pythonTallySample(r)),
  rows: [],
  fixtureReports: [{ status: "ANALYZED" }],
  fixturesScraped: 1,
  checklist: null,
  v3Blocking: false,
});

describe("directive-mode slate (method output) vs the TS seam", () => {
  it("validates against contract/slate.schema.json, noBetFixtures included", () => {
    const slate = fixture();
    expect(validate(slate), JSON.stringify(validate.errors)).toBe(true);
    expect(slate.noBetFixtures.length).toBeGreaterThan(0);
  });

  it("uses every method family name the harness must know", () => {
    const names = new Set(
      fixture().selectedTop39.flatMap((r) => r.tally.blocks.map((b) => b.block))
    );
    for (const n of ["Season", "Recent5", "xG(real)", "H2H", "Table", "Context"]) {
      expect(names.has(n), n).toBe(true);
    }
  });

  it("passes harness V-1 on every row (no V1-MISMATCH, no unknown block)", () => {
    const slate = fixture();
    const res = runValidationHarness(harnessInput(slate));
    expect(res.v1.mismatches).toEqual([]);
    expect(res.v1.matched).toBe(slate.selectedTop39.length);
    expect(res.checks.filter((c) => c.code === "V1-MISMATCH")).toEqual([]);
    expect(res.checks.find((c) => c.code === "V1-TALLY")?.ok).toBe(true);
  });

  it("still fails closed on a vote name outside every vocabulary, or a mixed vocabulary", () => {
    const unknown = fixture();
    unknown.selectedTop39[0]?.tally.blocks.push({ block: "Season2", vote: 0 } as never);
    expect(runValidationHarness(harnessInput(unknown)).v1.mismatches[0]).toContain(
      "unknown block Season2"
    );
    const mixed = fixture();
    mixed.selectedTop39[0]?.tally.blocks.push({ block: "F1", vote: 0 } as never);
    expect(runValidationHarness(harnessInput(mixed)).v1.mismatches[0]).toContain(
      "mixed tally vocabularies"
    );
  });

  it("a legacy slate without noBetFixtures still validates; a malformed entry does not", () => {
    const legacy = fixture();
    delete (legacy as Record<string, unknown>).noBetFixtures;
    expect(validate(legacy)).toBe(true);
    const badReason = fixture();
    (badReason.noBetFixtures[0] as Record<string, unknown>).reason = "AUDIT_FAIL";
    expect(validate(badReason)).toBe(false);
    const noClosest = fixture();
    delete (noClosest.noBetFixtures[0] as Record<string, unknown>).closest;
    expect(validate(noClosest)).toBe(false);
  });
});
