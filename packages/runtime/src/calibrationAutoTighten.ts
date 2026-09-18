/** [A7 — calibration auto-tighten] Closes the last manual gap in the Benter
 *  pillar-4 refinement loop. Until now the multiplicative calibration factor
 *  the engine consumes (top39Pipeline.ts loadCalibrationFactor -> engine
 *  `calibrationFactor` opt; clamp (0,1], applied pre-blend) was refreshed only
 *  by the weekly manual job tools/compute_calibration.py (D3). This module
 *  recomputes the SAME estimator from the SAME settled ledger after every
 *  resolve run, so the factor tracks settlements instead of waiting for the
 *  owner to remember the weekly job.
 *
 *  Math is byte-for-byte the D3 job's (Brier-optimal multiplicative, shrunk):
 *    f*     = sum(mp*o) / sum(mp^2)   over usable records
 *    shrink = n / (n + N0)            (N0 = 50 pseudo-count prior)
 *    factor = 1 + (f* - 1) * shrink
 *    usable = outcome in {win, loss} (pushes carry no probability signal),
 *             mp in (0,1), odds > 1, decided within the window (undecidable
 *             dates are KEPT — ledger discipline is upstream), where `mp` is
 *             the PRE-calibration model probability (BetRecord.mp's documented
 *             meaning) and o in {0,1}.
 *    accepted = n >= minN AND 0.7 <= factor <= 1.0 AND Brier strictly improves
 *    (a factor > 1 is capped downstream anyway; we report it honestly but
 *    mark accepted=false — over-confidence correction only, same as D3).
 *  Constants were cross-verified against a Python replication of
 *  compute_calibration.py's arithmetic (see test/calibrationAutoTighten.test.ts).
 *
 *  Modes (ORACLE_CALIB_AUTO_TIGHTEN, single parse point in this module):
 *    off     — skip entirely.
 *    shadow  — (default; house rule: report, don't mutate) compute + write the
 *              sidecar report .tmp/oracle-store/calibration_auto_tighten.json.
 *              The engine-consumed factor file is NEVER touched.
 *    on      — additionally write .tmp/oracle-store/calibration_factor.json,
 *              and ONLY when the result is accepted (see below).
 *
 *  Deliberate divergence from the D3 job's write semantics (documented, not
 *  accidental): the weekly job overwrites the factor file on EVERY run — with
 *  an inert factor 1.0 when the sample is thin, and with accepted=false rows
 *  otherwise. Safe weekly; wrong daily — a transiently thin ledger window
 *  would silently drop a live, accepted factor mid-week. The auto-tightener
 *  is therefore TIGHTEN-ONLY: it writes the factor file only on an accepted
 *  result and never overwrites a live factor with a rejection (the rejection
 *  still lands in the sidecar report + log, so nothing is hidden). */
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import type { BetRecord } from "@oracle/engine";
import type { StoragePort } from "@oracle/storage";
import { loadLedgerState } from "./calibrationFeed.js";

export type AutoTightenMode = "off" | "shadow" | "on";

/** Single parse point for the A7 env flag — never parse this env elsewhere. */
export const AUTO_TIGHTEN_ENV = "ORACLE_CALIB_AUTO_TIGHTEN";

export function autoTightenModeFromEnv(v: string | undefined): AutoTightenMode {
  if (v === "on") return "on";
  if (v === "off") return "off";
  return "shadow"; // unset or garbage => shadow (report, never mutate)
}

export const DEFAULT_TIGHTEN_MIN_N = 30;
export const DEFAULT_TIGHTEN_N0 = 50.0;
export const DEFAULT_TIGHTEN_WINDOW_DAYS = 28;

/** Per-family Brier/ECE row — same shape as compute_calibration.py's breakdown. */
export interface TightenFamilyRow {
  n: number;
  wins: number;
  baseRate: number | null;
  brier: number | null;
  ece: number | null;
  /** Present when n < 5: tiny groups are noted, never trusted (mirrors D3). */
  note?: string;
}

export type TightenReason =
  | "accepted"
  | "insufficient-sample"
  | "factor-out-of-range"
  | "brier-not-improved";

export interface TightenResult {
  /** Records read from the ledger before filtering. */
  ledgerN: number;
  /** Usable win/loss records after the mp/odds/window filters. */
  n: number;
  rawFactor: number | null;
  shrinkage: number | null;
  /** Rounded to 4dp exactly like the D3 job — this is the value the factor
   *  file carries and top39Pipeline.loadCalibrationFactor consumes. */
  factor: number | null;
  brierBefore: number | null;
  brierAfter: number | null;
  accepted: boolean;
  reason: TightenReason;
  /** Per-family breakdown (+ the "all" overall row), n<5 groups noted. */
  perFamily: Record<string, TightenFamilyRow>;
  minN: number;
  n0: number;
  windowDays: number;
  computedAt: string;
}

export interface TightenOpts {
  minN?: number;
  n0?: number;
  windowDays?: number;
  /** Injected clock for deterministic tests (defaults to now). */
  now?: Date;
}

const round4 = (x: number) => Math.round(x * 10000) / 10000;
const round5 = (x: number) => Math.round(x * 100000) / 100000;

function computeEce(rows: Array<[number, number]>, k = 10): number {
  if (!rows.length) return 0.0;
  k = Math.min(k, rows.length);
  if (k < 2) return 0.0;
  const width = 1.0 / k;
  let ece = 0.0;
  for (let i = 0; i < k; i++) {
    const lo = i * width;
    const hi = i < k - 1 ? (i + 1) * width : 1.0 + 1e-9;
    const bin = rows.filter(([mp]) => lo <= mp && mp < hi);
    if (!bin.length) continue;
    const conf = bin.reduce((s, [mp]) => s + mp, 0) / bin.length;
    const acc = bin.reduce((s, [, o]) => s + o, 0) / bin.length;
    ece += Math.abs(conf - acc) * (bin.length / rows.length);
  }
  return ece;
}

function groupMetrics(rows: Array<[number, number]>): TightenFamilyRow {
  if (!rows.length) return { n: 0, wins: 0, baseRate: null, brier: null, ece: null };
  const n = rows.length;
  const brier = rows.reduce((s, [mp, o]) => s + (mp - o) ** 2, 0) / n;
  const row: TightenFamilyRow = {
    n,
    wins: rows.reduce((s, [, o]) => s + (o === 1 ? 1 : 0), 0),
    baseRate: round4(rows.reduce((s, [, o]) => s + o, 0) / n),
    brier: round5(brier),
    ece: round5(computeEce(rows)),
  };
  if (n < 5) row.note = "n<5 — folded into overall, not trusted";
  return row;
}

/** Pure: the auto-tighten estimator over raw ledger bets. Never throws on data
 *  problems — unusable records are filtered, an unusable ledger yields an
 *  honest rejected result (never a fabricated factor). */
export function computeCalibrationTighten(
  bets: BetRecord[],
  opts: TightenOpts = {}
): TightenResult {
  const minN = opts.minN ?? DEFAULT_TIGHTEN_MIN_N;
  const n0 = opts.n0 ?? DEFAULT_TIGHTEN_N0;
  const windowDays = opts.windowDays ?? DEFAULT_TIGHTEN_WINDOW_DAYS;
  const computedAt = (opts.now ?? new Date()).toISOString();

  const usable: Array<[number, number, string]> = [];
  if (windowDays > 0) {
    const cutoff = new Date(opts.now ?? new Date());
    cutoff.setUTCDate(cutoff.getUTCDate() - windowDays);
    const cutoffDay = cutoff.toISOString().slice(0, 10);
    for (const b of bets) {
      if (b.outcome !== "win" && b.outcome !== "loss") continue; // pushes excluded
      if (typeof b.mp !== "number" || !(b.mp > 0) || !(b.mp < 1)) continue;
      if (typeof b.odds !== "number" || !(b.odds > 1)) continue;
      const decided = String(b.loggedAt ?? b.epoch ?? "").slice(0, 10);
      if (decided.length === 10 && decided < cutoffDay) continue; // outside window
      // Undecidable dates are kept (python: `except ValueError: pass`).
      usable.push([b.mp, b.outcome === "win" ? 1 : 0, b.family ?? "untyped"]);
    }
  }

  const base = { ledgerN: bets.length, minN, n0, windowDays, computedAt };
  const n = usable.length;
  if (n < minN) {
    return {
      ...base,
      n,
      rawFactor: null,
      shrinkage: null,
      factor: null,
      brierBefore: null,
      brierAfter: null,
      accepted: false,
      reason: "insufficient-sample",
      perFamily: {},
    };
  }

  const sumPo = usable.reduce((s, [mp, o]) => s + mp * o, 0);
  const sumP2 = usable.reduce((s, [mp]) => s + mp * mp, 0);
  const rawFactor = sumP2 > 0 ? sumPo / sumP2 : 1.0;
  const shrinkage = n / (n + n0);
  const factor = 1.0 + (rawFactor - 1.0) * shrinkage;

  const brier = (f: number) =>
    usable.reduce((s, [mp, o]) => s + (Math.min(1, Math.max(1e-6, mp * f)) - o) ** 2, 0) / n;
  const brierBefore = brier(1.0);
  const brierAfter = brier(factor);

  const inRange = 0.7 <= factor && factor <= 1.0;
  const improves = brierAfter < brierBefore;
  const accepted = inRange && improves;

  const perFamily: Record<string, TightenFamilyRow> = {};
  const groups = new Map<string, Array<[number, number]>>();
  for (const [mp, o, fam] of usable) {
    const g = groups.get(fam) ?? [];
    g.push([mp, o]);
    groups.set(fam, g);
  }
  for (const [fam, rows] of [...groups.entries()].sort(([a], [b]) => (a < b ? -1 : 1))) {
    perFamily[fam] = groupMetrics(rows);
  }
  perFamily.all = groupMetrics(usable.map(([mp, o]) => [mp, o] as [number, number]));

  return {
    ...base,
    n,
    rawFactor: round4(rawFactor),
    shrinkage: round4(shrinkage),
    factor: round4(factor),
    brierBefore: round5(brierBefore),
    brierAfter: round5(brierAfter),
    accepted,
    reason: accepted ? "accepted" : inRange ? "brier-not-improved" : "factor-out-of-range",
    perFamily,
  };
}

export interface AutoTightenOutcome {
  mode: AutoTightenMode;
  result: TightenResult | null;
  /** True only when the engine-consumed factor file was (re)written — on-mode
   *  + accepted result. Shadow NEVER writes the factor file. */
  factorWritten: boolean;
  reportPath: string | null;
  factorPath: string | null;
  /** Non-fatal failure note (fs error) or the tighten-only skip explanation. */
  note?: string;
}

export interface AutoTightenOpts extends TightenOpts {
  mode: AutoTightenMode;
  /** Repo/store root the factor + report files live under (default cwd —
   *  matches top39Pipeline.loadCalibrationFactor and compute_calibration.py). */
  root?: string;
  /** Threaded from OracleConfig.calibrationEpochStart (ledger read side). */
  epochStart?: string;
}

/** Read the settled ledger, recompute the factor, write per mode. Non-fatal by
 *  contract: every fs failure is captured into `note`, never thrown to the
 *  caller (a calibration bookkeeping failure must never abort a resolve run —
 *  same discipline as appendResolvedToLedger). */
export async function autoTightenCalibration(
  storage: StoragePort,
  opts: AutoTightenOpts
): Promise<AutoTightenOutcome> {
  const { mode } = opts;
  if (mode === "off") {
    return { mode, result: null, factorWritten: false, reportPath: null, factorPath: null };
  }
  const root = opts.root ?? process.cwd();
  const storeDir = join(root, ".tmp", "oracle-store");
  const reportPath = join(storeDir, "calibration_auto_tighten.json");
  const factorPath = join(storeDir, "calibration_factor.json");

  try {
    const state = await loadLedgerState(storage, opts.epochStart);
    const bets = state?.bets ?? [];
    const result = computeCalibrationTighten(bets, opts);

    // Shadow + on both write the sidecar report (the shadow deliverable IS the
    // report); only an ACCEPTED on-mode result touches the factor file.
    try {
      await mkdir(storeDir, { recursive: true });
      await writeFile(reportPath, JSON.stringify({ mode, ...result }, null, 2), "utf8");
    } catch (err) {
      return {
        mode,
        result,
        factorWritten: false,
        reportPath: null,
        factorPath: null,
        note: `report write failed (non-fatal): ${err instanceof Error ? err.message : String(err)}`,
      };
    }

    if (mode === "on" && result.accepted && typeof result.factor === "number") {
      try {
        await writeFile(
          factorPath,
          JSON.stringify(
            {
              factor: result.factor,
              n: result.n,
              accepted: true,
              rawFactor: result.rawFactor,
              shrinkage: result.shrinkage,
              brierBefore: result.brierBefore,
              brierAfter: result.brierAfter,
              minN: result.minN,
              windowDays: result.windowDays,
              method: "brier-optimal-multiplicative-shrunk",
              source: "auto-tighten (A7)",
              computedAt: result.computedAt,
            },
            null,
            2
          ),
          "utf8"
        );
        return { mode, result, factorWritten: true, reportPath, factorPath };
      } catch (err) {
        return {
          mode,
          result,
          factorWritten: false,
          reportPath,
          factorPath,
          note: `factor write failed (non-fatal): ${err instanceof Error ? err.message : String(err)}`,
        };
      }
    }

    return {
      mode,
      result,
      factorWritten: false,
      reportPath,
      factorPath,
      note:
        mode === "on"
          ? `tighten-only: rejected result (${result.reason}) — live factor file left untouched`
          : undefined,
    };
  } catch (err) {
    return {
      mode,
      result: null,
      factorWritten: false,
      reportPath: null,
      factorPath: null,
      note: `auto-tighten failed (non-fatal): ${err instanceof Error ? err.message : String(err)}`,
    };
  }
}

/** One-line human-readable auto-tighten block for the resolve log / report.
 *  Null when the tighten didn't run (mode off) — saying nothing IS the report. */
export function formatAutoTighten(t: TightenResult | null | undefined): string | null {
  if (!t) return null;
  const factor = t.factor != null ? t.factor.toFixed(4) : "n/a";
  const brier =
    t.brierBefore != null && t.brierAfter != null
      ? `Brier ${t.brierBefore.toFixed(5)} -> ${t.brierAfter.toFixed(5)}`
      : "Brier n/a";
  return `auto-tighten: factor ${factor} (n=${t.n}, ${t.reason}, ${brier})`;
}
