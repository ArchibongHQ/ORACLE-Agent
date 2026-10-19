/** [2026-09-14 E8 — v3 W] Web-gate status + deviation-risk list.
 *
 *  v3 W (frozen prompt): the independent analysis must try every provider
 *  (direct match URLs → search APIs); if ALL fail (402/403/network) the
 *  audit header reads `WEB-GATE: BLOCKED` and the card carries the
 *  deviation-risk rows (away handicaps, AH-pivots, corner-overs, integer-line
 *  overs) for the owner's manual check — external predictions are NEVER
 *  synthesised and web opinion NEVER overrides captured data.
 *
 *  This module is the deterministic status + risk derivation:
 *    - webGateStatus(sidecarEntries, selectedWithMatch): no sidecar entries
 *      at all ⇒ BLOCKED (what an all-providers-fail fetch yields today — the
 *      scraper's fetch either writes the .tmp/platform_preds sidecar or
 *      nothing); every selected row backed ⇒ VERIFIED; otherwise PARTIAL
 *      (n/m rows covered). Provider-level (n/8) telemetry is a scraper-side
 *      gap — the honest denominator here is per-selected-fixture coverage;
 *      the v3 provider list is pinned for the label.
 *    - deviationRiskRows(rows): the v3 W-3 risk families a BLOCKED gate leaves
 *      unverified — away side handicaps/insurance, Under→AH pivots, corner
 *      overs, integer-line overs. Pure, deterministic, never throws.
 */
import type { OracleBetCandidateLike } from "./webGateTypes.js";

/** The v3 P-1 attempt-set (pinned; the fetch layer is scraper-side). */
export const WEB_GATE_PROVIDERS = [
  "forebet",
  "footystats",
  "winrawwin",
  "oddslot",
  "thedatabetics",
  "sofascore",
  "bookieboost",
  "houdinipredictions",
] as const;

export type WebGateStatus = "VERIFIED" | "PARTIAL" | "BLOCKED";

export interface WebGateResult {
  status: WebGateStatus;
  /** Inline audit label: `VERIFIED` / `PARTIAL(n/m)` / `BLOCKED`. */
  label: string;
  /** Why (verbatim — the audit header's evidence). */
  reason: string;
}

/**
 * @param sidecarEntries fixtures in the loaded `.tmp/platform_preds/<date>.json` cache. Only used
 *   to word a zero-coverage BLOCKED truthfully: 0 (or omitted) = nothing was loaded; >0 = a cache
 *   exists but matched none of the selected fixtures (a key mismatch, not an empty cache).
 */
export function webGateStatus(
  sidecarFixturesCovered: number,
  selectedCount: number,
  sidecarEntries?: number
): WebGateResult {
  if (selectedCount === 0) {
    return { status: "BLOCKED", label: "BLOCKED", reason: "No selected rows need a check." };
  }
  if (sidecarFixturesCovered === 0) {
    const reason =
      sidecarEntries != null && sidecarEntries > 0
        ? `The platform-prediction cache holds ${sidecarEntries} fixture(s) but none matches the ${selectedCount} selected fixtures (team-slug keys differ).`
        : `No platform predictions were loaded: .tmp/platform_preds/<date>.json is absent or empty (only tools/scrape_platform_predictions.py writes it; this run does not query the ${WEB_GATE_PROVIDERS.length} pinned providers itself).`;
    return {
      status: "BLOCKED",
      label: "BLOCKED",
      reason: `${reason} ORACLE does not create data.`,
    };
  }
  if (sidecarFixturesCovered >= selectedCount) {
    return {
      status: "VERIFIED",
      label: "VERIFIED",
      reason: `Every selected fixture has data from an external source (${sidecarFixturesCovered}/${selectedCount}).`,
    };
  }
  return {
    status: "PARTIAL",
    label: `PARTIAL(${sidecarFixturesCovered}/${selectedCount})`,
    reason: `${sidecarFixturesCovered}/${selectedCount} selected fixtures have data from an external source.`,
  };
}

/** v3 W-3 deviation-risk families. Structural — reads only the shipped
 *  market type / provenance, never prices (fabrication ban untouched). */
export interface DeviationRiskRow {
  home: string;
  away: string;
  market: string;
  risk: "away-handicap" | "ah-pivot" | "corner-over" | "integer-line-over";
  basis: string;
}

export function deviationRiskRows(rows: OracleBetCandidateLike[]): DeviationRiskRow[] {
  const out: DeviationRiskRow[] = [];
  for (const c of rows) {
    const s = String(c.marketType ?? "");
    const m = String(c.market ?? "");
    // AH-pivots first: a pivoted leg is BOTH an away-handicap and a pivot —
    // report the more specific family (v3 W-3 lists them separately).
    if (c.pivotedFrom != null && s.startsWith("ah_")) {
      out.push({ home: c.home, away: c.away, market: m, risk: "ah-pivot", basis: c.pivotedFrom });
      continue;
    }
    if (s.startsWith("corners") && /over/i.test(m)) {
      out.push({ home: c.home, away: c.away, market: m, risk: "corner-over", basis: s });
      continue;
    }
    const isAwaySide =
      String(
        c.side ??
          (s.startsWith("ah_away") || s.startsWith("dnb_away") || s.startsWith("dc_x2")
            ? "away"
            : "")
      ).toLowerCase() === "away";
    if (isAwaySide && (s.startsWith("ah_") || s.startsWith("dnb_") || s.startsWith("dc_"))) {
      out.push({ home: c.home, away: c.away, market: m, risk: "away-handicap", basis: s });
      continue;
    }
    if (/^over[1234]$/.test(s)) {
      out.push({ home: c.home, away: c.away, market: m, risk: "integer-line-over", basis: s });
    }
  }
  return out;
}
