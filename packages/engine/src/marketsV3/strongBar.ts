/** [v2-P8 F-09] The STRONGLY bar is a conjunction (overall AND prob), not one
 *  number — and it is data-derived, not hard-coded.
 *
 *  `parseStrongBar` is pure (takes the JSON text + env record, returns the
 *  bar) so `oracleBetMarketEngine.ts` keeps its no-I/O contract: the caller
 *  (runtime/worker, which owns the filesystem) reads
 *  `docs/strong_bar_calibration.json` and hands the text here. Absent/invalid
 *  file ⇒ the long-standing 85 / 0.65 fallback, so behaviour can never
 *  regress silently. `rankMarket` defaults to the active bar; `setStrongBar`
 *  is called once at pipeline entry.
 */
export interface StrongBar {
  overallGt: number;
  probGt: number;
}

export const STRONG_BAR_FALLBACK: StrongBar = { overallGt: 85, probGt: 0.65 };

function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/** JSON (`{overall_gt, prob_gt}`) wins; then env ORACLE_STRONG_BAR "o,p";
 *  then the fallback. Never throws. */
export function parseStrongBar(
  jsonText: string | undefined,
  env: Record<string, string | undefined> = process.env as Record<string, string | undefined>
): StrongBar {
  try {
    if (jsonText) {
      const p = JSON.parse(jsonText) as { overall_gt?: unknown; prob_gt?: unknown };
      const o = num(p.overall_gt);
      const q = num(p.prob_gt);
      if (o !== null && q !== null && o > 0 && o < 100 && q > 0 && q < 1) {
        return { overallGt: o, probGt: q };
      }
    }
  } catch {
    /* fall through */
  }
  const raw = env.ORACLE_STRONG_BAR?.trim();
  if (raw) {
    const [o, q] = raw.split(",").map((s) => Number(s.trim()));
    if (Number.isFinite(o) && Number.isFinite(q) && o > 0 && o < 100 && q > 0 && q < 1) {
      return { overallGt: o as number, probGt: q as number };
    }
  }
  return { ...STRONG_BAR_FALLBACK };
}

let activeBar: StrongBar = { ...STRONG_BAR_FALLBACK };

export function setStrongBar(bar: StrongBar): void {
  activeBar = { ...bar };
}

export function resetStrongBar(): void {
  activeBar = { ...STRONG_BAR_FALLBACK };
}

export function getStrongBar(): StrongBar {
  return { ...activeBar };
}
