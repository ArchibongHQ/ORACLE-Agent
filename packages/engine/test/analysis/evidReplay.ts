/** [2026-09-17 E11 — B2 acceptance] Pure re-derivation of the corpus's own
 *  tally grammar.
 *
 *  WHY THIS EXISTS: the E11 replay must not trust the stamped `G | H | C`
 *  columns — it re-derives them from the RAW detail cells in a SECOND code path,
 *  then asserts equality. That is the corpus-scale version of the E10 V-1 check
 *  (independent re-count, exact match), and it is what makes the replay a real
 *  test rather than a restatement of the artifact.
 *
 *  The grammar, read off the frozen artifacts (09-13 corpus):
 *
 *  GOALS detail — one token per indicator, `G<n>=...` / `G<n>(h/a)`:
 *    `G1=season(1.9815)NO` · `G2=recent(2.4)NO` · `G3(h0.407/a0.185)NO`
 *    `G1=MF` (missing feed) · `G3=NA` (not applicable)
 *    `G3(h0.75/a0.5)HALF`  → HALF-credit rung (0.5, not 1)
 *    `G6=xG(1.8568625)NO G6=recent(3.6)` → ONE indicator carrying TWO tokens
 *  RULES: an indicator is MET when ANY of its tokens is non-`NO` and not
 *  `NA`/`MF`; a `HALF` token contributes 0.5; `NO`/`NA`/`MF` contribute 0.
 *  (The any-token rule is load-bearing: brest-v-psg stamps G=6 with the xG token
 *  `NO` but the recent token clean.)
 *
 *  HT detail — `H1(1/1)` · `H2(1/0)NO` · `H-INEL` (rates "—" ⇒ INELIGIBLE)
 *  CORNERS detail — `C1(5/7.6)` · `C2(5.74/6.78)NO` · `C3(shots25.8)` · `C1-NA`
 *  SUPPRESSION — `2:bothO25<=0.45,bothO35<=0.35` (count, then the rule names)
 */

export interface IndicatorTally {
  /** Re-derived count (fractional for GOALS HALF-credit rungs). */
  count: number;
  /** Indicator numbers met at FULL credit (1, 2, 3, …). */
  met: number[];
  /** Indicator numbers met at HALF credit (GOALS only). */
  half: number[];
  /** Indicator numbers whose only tokens are `NA` / `MF` (no evidence). */
  unevidenced: number[];
  /** Indicator numbers carrying only the `INEL` marker (HT rates "—").
   *  Ineligibility is NOT evidence of failure and NOT a met indicator. */
  inel: number[];
  /** Indicator numbers carrying only the thin-sample form (`=n1(0)`, flagged
   *  `G<n>-n1`): n is too small to evidence the bar, so it is NOT met — but it
   *  is not a failure either, and must stay distinguishable from one. */
  thinSample: number[];
  /** Indicator numbers explicitly marked `NO` on every token. */
  failed: number[];
  /** `H-INEL` present — the rates were "—" and HT is INELIGIBLE, not zero. */
  ineligible: boolean;
}

const EMPTY: IndicatorTally = {
  count: 0,
  met: [],
  half: [],
  unevidenced: [],
  inel: [],
  thinSample: [],
  failed: [],
  ineligible: false,
};

/** One parsed indicator token, with its own markers (never accumulated across
 *  sibling tokens — a `G6=...NO` must not mask a clean `G6=recent(...)`). */
interface IndicatorToken {
  id: number;
  no: boolean;
  half: boolean;
  na: boolean;
  mf: boolean;
  inel: boolean;
  /** Thin-sample form `=n1(0)` — too few observations to evidence the bar. */
  thin: boolean;
}

/** Tokenise a detail cell into per-token markers. */
function tokens(detail: string, letter: "G" | "H" | "C"): IndicatorToken[] {
  const out: IndicatorToken[] = [];
  for (const raw of detail.trim().split(/\s+/)) {
    const m = raw.match(new RegExp(`^${letter}(\\d+)(.*)$`));
    if (!m) continue;
    const id = Number.parseInt(m[1] ?? "", 10);
    if (!Number.isFinite(id)) continue;
    const tail = m[2] ?? "";
    out.push({
      id,
      no: /\bNO\b/.test(tail),
      half: /\bHALF\b/.test(tail),
      na: /\bNA\b/.test(tail),
      mf: /\bMF\b/.test(tail),
      inel: /\bINEL\b/.test(tail),
      thin: /^=n\d+\(/.test(tail),
    });
  }
  return out;
}

/** Re-derive a G/H/C indicator count from its detail cell.
 *
 *  RULES (each one is load-bearing on a real corpus row):
 *   · an indicator is MET when ANY of its tokens is clean (no `NO`/`NA`/`MF`) —
 *     `G6=xG(...)NO G6=recent(3.6)` is G6 MET (brest-v-psg stamps G=6).
 *   · a `HALF` token contributes 0.5, not 1 (`G3(h1/a0.5)HALF` → G3 half-credit).
 *   · `NA` / `MF` are no-evidence, contributing 0 and never counting as met.
 *   · `INEL` is an ineligibility MARKER: it never counts as met and is never
 *     read as a zero-credit failure (niger-tornadoes `H1-INEL` ⇒ H=0 ineligible).
 */
export function rederiveIndicators(
  detail: string,
  letter: "G" | "H" | "C",
  opts: { halfCredit: boolean } = { halfCredit: false }
): IndicatorTally {
  if (!detail || detail.trim() === "") return { ...EMPTY };
  const ineligible = /\bINEL\b/.test(detail);
  const byId = new Map<number, IndicatorToken[]>();
  for (const t of tokens(detail, letter)) {
    byId.set(t.id, [...(byId.get(t.id) ?? []), t]);
  }
  const res: IndicatorTally = { ...EMPTY, ineligible };
  for (const [id, ts] of [...byId.entries()].sort((a, b) => a[0] - b[0])) {
    const active = ts.filter((t) => !t.inel);
    if (active.length === 0) {
      res.inel.push(id);
      continue;
    }
    if (active.every((t) => t.na || t.mf)) {
      res.unevidenced.push(id);
      continue;
    }
    if (active.every((t) => t.thin)) {
      res.thinSample.push(id);
      continue;
    }
    const clean = active.filter((t) => !t.no && !t.na && !t.mf && !t.thin);
    if (clean.length === 0) {
      res.failed.push(id);
      continue;
    }
    if (opts.halfCredit && clean.some((t) => t.half)) {
      res.half.push(id);
      res.count += 0.5;
      continue;
    }
    res.met.push(id);
    res.count += 1;
  }
  res.count = round1(res.count);
  return res;
}

/** Re-derive the GOALS count (fractional HALF-credit rungs). */
export function rederiveGoals(detail: string): IndicatorTally {
  return rederiveIndicators(detail, "G", { halfCredit: true });
}

/** Re-derive the HT count. `H-INEL` yields count 0 AND `ineligible: true` — the
 *  marker is never silently read as a zero-credit indicator. */
export function rederiveHt(detail: string): IndicatorTally {
  return rederiveIndicators(detail, "H");
}

/** Re-derive the CORNERS count. */
export function rederiveCorners(detail: string): IndicatorTally {
  return rederiveIndicators(detail, "C");
}

export interface SuppressionTally {
  count: number;
  /** The named rules, in corpus order (`bothO25<=0.45`, `FTS1`, `1H<=0.3`, …). */
  rules: string[];
}

/** Re-derive suppression from `2:bothO25<=0.45,bothO35<=0.35` — the leading
 *  integer is the count and must equal the number of named rules. */
export function rederiveSuppression(detail: string): SuppressionTally {
  const m = (detail ?? "").match(/^\s*(\d+)\s*:(.*)$/);
  if (!m) return { count: 0, rules: [] };
  const count = Number.parseInt(m[1] ?? "0", 10);
  const rest = (m[2] ?? "").trim();
  const rules =
    rest === ""
      ? []
      : rest
          .split(",")
          .map((r) => r.trim())
          .filter((r) => r !== "");
  return { count, rules };
}

/** One decimal, matching the corpus's own G column formatting (3.5, not 3.5000001). */
function round1(n: number): number {
  return Math.round(n * 10) / 10;
}
