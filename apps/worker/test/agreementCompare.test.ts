/** [fix plan issue 8] agreement-compare job: flag, the Python call, the Telegram text and fail-open paths.
 *  No Python is run: `runPython` is a recording fake. */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import cron from "node-cron";
import { describe, expect, it } from "vitest";
import {
  AGREEMENT_COMPARE_CRON,
  AGREEMENT_COMPARE_FLAG,
  type AgreementCompareDeps,
  runAgreementCompare,
} from "../src/agreementCompare.js";
import type { PythonResult } from "../src/learningLoop.js";

const ROOT = "/repo";
const LINE =
  "AGREEMENT vs ENGINE d3: 61/80 76.3% vs 58/80 72.5%, diff +3.8 (90% CI -4.1..+11.7), arm=engine";

function fakes(over: Partial<AgreementCompareDeps> & { result?: Partial<PythonResult> } = {}) {
  const calls: Array<{ script: string; args: string[] }> = [];
  const sent: string[] = [];
  const deps: AgreementCompareDeps = {
    root: ROOT,
    python: "python",
    env: {},
    log: () => undefined,
    now: () => new Date("2026-11-24T09:55:00.000Z"),
    runPython: async (_py, script, args): Promise<PythonResult> => {
      calls.push({ script, args });
      return { err: null, stdout: `${LINE}\n`, stderr: "", ...over.result };
    },
    send: async (text) => {
      sent.push(text);
    },
    ...over,
  };
  return { deps, calls, sent };
}

describe("runAgreementCompare", () => {
  it("runs the compare for the WAT date and sends its one line", async () => {
    const { deps, calls, sent } = fakes();
    expect(await runAgreementCompare(deps)).toBe("sent");
    expect(calls).toHaveLength(1);
    expect(calls[0]?.script).toBe("-m");
    const args = calls[0]?.args ?? [];
    expect(args[0]).toBe("tools.agreement_compare");
    expect(args.slice(-2)).toEqual(["--as-of", "2026-11-24"]);
    expect(args[2]?.split(String.fromCharCode(92)).join("/")).toBe("/repo/.tmp");
    expect(sent).toEqual([LINE]);
  });

  it("passes a switch notice or the owner question through unchanged", async () => {
    const text = `${LINE}\nORACLE question: ... reply with ONE word: SWITCH ...`;
    const { deps, sent } = fakes({ result: { stdout: text } });
    expect(await runAgreementCompare(deps)).toBe("sent");
    expect(sent).toEqual([text]);
  });

  it("is off only when ORACLE_AGREEMENT_COMPARE is switched off", async () => {
    const { deps, calls } = fakes({ env: { [AGREEMENT_COMPARE_FLAG]: "off" } });
    expect(await runAgreementCompare(deps)).toBe("disabled");
    expect(calls).toHaveLength(0);
    const on = fakes({ env: { [AGREEMENT_COMPARE_FLAG]: "on" } });
    expect(await runAgreementCompare(on.deps)).toBe("sent");
  });

  it("fails open: a Python failure or an empty summary sends nothing", async () => {
    const a = fakes({ result: { err: new Error("boom"), stdout: "" } });
    expect(await runAgreementCompare(a.deps)).toBe("failed");
    expect(a.sent).toHaveLength(0);
    const b = fakes({ result: { stdout: "  \n" } });
    expect(await runAgreementCompare(b.deps)).toBe("failed");
    const c = fakes({
      runPython: async () => {
        throw new Error("spawn ENOENT");
      },
    });
    expect(await runAgreementCompare(c.deps)).toBe("failed");
  });

  it("no credentials or a send error still reports ok", async () => {
    const { deps } = fakes({ send: undefined });
    expect(await runAgreementCompare(deps)).toBe("ok");
    const t = fakes({
      send: async () => {
        throw new Error("429");
      },
    });
    expect(await runAgreementCompare(t.deps)).toBe("ok");
  });

  it("the cron expression is valid and index.ts registers the job", () => {
    expect(cron.validate(AGREEMENT_COMPARE_CRON)).toBe(true);
    const index = readFileSync(
      join(dirname(fileURLToPath(import.meta.url)), "..", "src", "index.ts"),
      "utf8"
    );
    expect(index).toContain("cron.schedule(AGREEMENT_COMPARE_CRON");
    expect(index).toContain("agreementCompareJob");
  });
});
