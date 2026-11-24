/** [2026-11-23 fix plan, Issue 4 Change 5] Reads the worker's input-health
 *  preflight record (`.tmp/input_health/<date>.json`, written by
 *  apps/worker/src/inputHealth.ts before the engine runs) so the board can carry
 *  it as `engineMeta.inputHealth` and say `PASS (degraded inputs: ...)` instead
 *  of a plain PASS. Fail-open: absent or unreadable file = null = nothing added. */
import { readFileSync } from "node:fs";
import { join } from "node:path";

export interface InputHealthRecord {
  date: string;
  degraded: string[];
  rebuilt: string[];
  [k: string]: unknown;
}

export function inputHealthPath(tmp: string, date: string): string {
  return join(tmp, "input_health", `${date}.json`);
}

export function readInputHealth(tmp: string, date: string): InputHealthRecord | null {
  try {
    const raw = JSON.parse(readFileSync(inputHealthPath(tmp, date), "utf8")) as unknown;
    if (!raw || typeof raw !== "object") return null;
    const r = raw as Record<string, unknown>;
    if (r.date !== date) return null;
    const strings = (v: unknown) =>
      Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
    return { ...r, date, degraded: strings(r.degraded), rebuilt: strings(r.rebuilt) };
  } catch {
    return null;
  }
}

/** `meta` plus `inputHealth` when a record exists; `meta` unchanged otherwise. */
export function withInputHealth<T extends object>(meta: T, ih: InputHealthRecord | null): T {
  return ih ? { ...meta, inputHealth: ih } : meta;
}

/** `" (degraded inputs: a, b)"` when anything is still missing, else `""`. */
export function degradedInputsSuffix(ih: InputHealthRecord | null): string {
  return ih && ih.degraded.length > 0 ? ` (degraded inputs: ${ih.degraded.join(", ")})` : "";
}
