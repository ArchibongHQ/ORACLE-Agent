/**
 * Frozen pre-2026-10-15 contract for the eleven/thirteen-slip code path.
 *
 * Plain English: the real `contract/method_params.json` no longer carries the
 * eleven-slip price constants (booking.odds_min, reprice_min_ratio, per-kind
 * gates, caps). Older method files are still booked by the same code, so the
 * tests that pin that behaviour load the constants from this byte-for-byte copy
 * of the contract as of commit c124fe8 instead of the live one.
 */
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/** A repo-root-shaped dir: `<ELEVEN_ROOT>/contract/method_params.json`. */
export const ELEVEN_ROOT = join(resolve(dirname(fileURLToPath(import.meta.url))), "eleven_root");
