/** Shared daily punt-state file: .tmp/punt/<date>.json.
 *  Four booking-code slips per day — owner ruling R2 fixes exactly four:
 *  SLIP_LABELS[0] = "Full Board", [1] = "Goals Only", [2] = "DC Only",
 *  [3] = "ACCA Builder".
 *
 *  [2026-10-03] This list had only THREE entries and no ACCA Builder, while the
 *  slip policy built four codes and the daily caption carried all four. The
 *  10:00 WAT prompt loops `SLIP_LABELS`, so the ACCA Builder code was DELIVERED
 *  to the operator and then never asked for — a booking code that could not be
 *  actioned. The third label also read "DC12 Only" where the slip kind is
 *  `dc-only` and R2 calls it "DC Only", so the label did not match what the
 *  report prints.
 *
 *  The worker writes a prompted-at timestamp for each slip at 10:00 WAT in a
 *  single delivery (no retries). Matching is order-based: a code reply has no
 *  slip identifier of its own, so the bot/web/CLI call markFulfilled() and it
 *  closes out whichever slip is still pending, in slip order. Best-effort —
 *  failures never throw.
 *
 *  NOTE: a state file written by the three-label version has three slip entries
 *  and fails the `length === SLIP_LABELS.length` check below, so it resets to
 *  empty for that date rather than being misread. That is the safe direction: an
 *  un-actioned prompt is better than a mis-attributed code. */

import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

export const SLIP_LABELS = ["Full Board", "Goals Only", "DC Only", "ACCA Builder"] as const;

export interface PuntSlipState {
  promptedAt: string | null;
  fulfilled: boolean;
  lastCode?: string;
  lastResultAt?: string;
}

export interface PuntDayState {
  date: string;
  slips: PuntSlipState[];
}

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

function stateFile(root: string, date: string): string {
  return join(root, ".tmp", "punt", `${date}.json`);
}

function emptySlip(): PuntSlipState {
  return { promptedAt: null, fulfilled: false };
}

export function readPuntState(root: string, date = today()): PuntDayState {
  const file = stateFile(root, date);
  try {
    if (existsSync(file)) {
      const parsed = JSON.parse(readFileSync(file, "utf8")) as Partial<PuntDayState>;
      if (Array.isArray(parsed.slips) && parsed.slips.length === SLIP_LABELS.length) {
        return { date, slips: parsed.slips };
      }
    }
  } catch {
    /* fall through to default */
  }
  return { date, slips: SLIP_LABELS.map(() => emptySlip()) };
}

function writePuntState(root: string, state: PuntDayState): void {
  try {
    mkdirSync(join(root, ".tmp", "punt"), { recursive: true });
    writeFileSync(stateFile(root, state.date), JSON.stringify(state), "utf8");
  } catch {
    /* best-effort */
  }
}

/** Record that today's prompt for a given slip was sent. Idempotent on date+slip. */
export function markPrompted(root: string, slipIndex: number, date = today()): PuntDayState {
  const state = readPuntState(root, date);
  const slip = state.slips[slipIndex];
  if (slip && !slip.promptedAt) slip.promptedAt = new Date().toISOString();
  writePuntState(root, state);
  return state;
}

/** Closes out whichever slip is still pending today, in slip order (first
 *  code reply of the day fulfills slip 0, second fulfills slip 1, third
 *  fulfills slip 2). Returns the
 *  slip index that was fulfilled, or null if every slip for today is already
 *  fulfilled (extra code replies beyond the three expected slips are ignored). */
export function markFulfilled(root: string, code: string, date = today()): number | null {
  const state = readPuntState(root, date);
  const idx = state.slips.findIndex((s) => !s.fulfilled);
  if (idx === -1) return null;
  const slip = state.slips[idx]!;
  slip.fulfilled = true;
  slip.lastCode = code;
  slip.lastResultAt = new Date().toISOString();
  writePuntState(root, state);
  return idx;
}

/** True when a retry prompt should still fire for the given slip (prompted
 *  today but no code yet). */
export function shouldReprompt(root: string, slipIndex: number, date = today()): boolean {
  const slip = readPuntState(root, date).slips[slipIndex];
  return slip ? !slip.fulfilled : false;
}
