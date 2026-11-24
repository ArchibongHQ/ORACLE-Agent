/** [2026-11-23 Issue 4] engineMeta.inputHealth + the `PASS (degraded inputs: ...)` suffix. */
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  degradedInputsSuffix,
  inputHealthPath,
  readInputHealth,
  withInputHealth,
} from "../src/inputHealthMeta.js";

function tmpWith(date: string, body: unknown): string {
  const tmp = mkdtempSync(join(tmpdir(), "ih-"));
  mkdirSync(join(tmp, "input_health"), { recursive: true });
  writeFileSync(inputHealthPath(tmp, date), JSON.stringify(body), "utf8");
  return tmp;
}

describe("inputHealthMeta", () => {
  it("reads today's record and names the degraded inputs", () => {
    const tmp = tmpWith("2026-11-23", {
      date: "2026-11-23",
      degraded: ["platform_preds", "cs_model"],
      rebuilt: ["fd_features"],
    });
    const ih = readInputHealth(tmp, "2026-11-23");
    expect(ih?.degraded).toEqual(["platform_preds", "cs_model"]);
    expect(degradedInputsSuffix(ih)).toBe(" (degraded inputs: platform_preds, cs_model)");
    expect(withInputHealth({ engine: "python" }, ih)).toEqual({
      engine: "python",
      inputHealth: ih,
    });
  });

  it("absent, other-day or clean record adds nothing", () => {
    const tmp = tmpWith("2026-11-22", { date: "2026-11-22", degraded: ["x"], rebuilt: [] });
    expect(readInputHealth(tmp, "2026-11-23")).toBeNull();
    expect(degradedInputsSuffix(null)).toBe("");
    const clean = tmpWith("2026-11-23", { date: "2026-11-23", degraded: [], rebuilt: [] });
    expect(degradedInputsSuffix(readInputHealth(clean, "2026-11-23"))).toBe("");
    const meta = { engine: "python" };
    expect(withInputHealth(meta, null)).toBe(meta);
  });
});
