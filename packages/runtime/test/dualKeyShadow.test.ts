/** [Phase 4 — dual-key second-key wiring, SHADOW ONLY]
 *
 *  Proves the pipeline call-site contract:
 *  1. agreement ships;
 *  2. a 5pp drift demotes in `on` but keeps the row in `shadow`;
 *  3. a missing Python board ⇒ `singleEngine` keeps every TS row;
 *  4. field-alias resolution works with the NEW slate shape
 *     (`report.py:_slate_row` writes `pShip`/`modelProb`/`evShip`/`ev` plus a
 *     contract-vocabulary `marketType` — no `modelProbShrunk`/`evShrunk`,
 *     no `marketId`/`specifier`/`selection`);
 *  5. the pipeline flag defaults to `shadow` (never withholds by default)
 *     and unrecognised values fall back to `shadow`;
 *  6. `DEFAULT_DUAL_KEY_OPTIONS` is byte-compatible (legacy defaults kept).
 */
import { describe, expect, it } from "vitest";
import {
  applyDualKey,
  DEFAULT_DUAL_KEY_OPTIONS,
  DEFAULT_PYTHON_EV_FIELD_ORDER,
  DEFAULT_PYTHON_PROB_FIELD_ORDER,
} from "../src/dualKey.js";
import { dualKeyPipelineWarning, resolveDualKeyMode } from "../src/top39Pipeline.js";

type Row = Record<string, unknown> & { home: string; away: string; market: string };

const tsRow = (over: Partial<Row> = {}): Row => ({
  home: "Andorra",
  away: "Moldova",
  eventId: "sr:match:1",
  market: "Over 2.5",
  marketType: "over25",
  pAdj: 0.6,
  ev: 0.32,
  odds: 2.2,
  ...over,
});

/** Legacy `oracle_indep` Python row: shrunk keys + marketId vocabulary. */
const pyOld = (over: Record<string, unknown> = {}): Record<string, unknown> => ({
  home: "Andorra",
  away: "Moldova",
  eventId: "sr:match:1",
  marketId: "18",
  specifier: "total=2.5",
  selection: "Over 2.5",
  family: "TOTAL GOALS OVER 2.5",
  modelProbShrunk: 0.58,
  evShrunk: 0.28,
  ...over,
});

/** NEW slate Python row (`report.py:_slate_row`): shipped keys + contract
 *  `marketType`, none of the legacy keys. */
const pyNew = (over: Record<string, unknown> = {}): Record<string, unknown> => ({
  home: "Andorra",
  away: "Moldova",
  eventId: "sr:match:1",
  league: "Nations League",
  market: "Over 2.5 Goals",
  marketType: "over25",
  bookOdds: 2.2,
  modelProb: 0.58,
  pShip: 0.58,
  ev: 0.28,
  evShip: 0.28,
  ...over,
});

describe("Phase 4 — agreement ships (both shapes)", () => {
  it("legacy shape ships in `on`", () => {
    const r = applyDualKey([tsRow()], [pyOld()], { mode: "on" });
    expect(r.rows).toHaveLength(1);
    expect(r.agreed).toBe(1);
    expect(r.demoted).toEqual([]);
    expect(r.singleEngine).toBe(false);
  });

  it("new slate shape ships in `on`", () => {
    const r = applyDualKey([tsRow()], [pyNew()], { mode: "on" });
    expect(r.rows).toHaveLength(1);
    expect(r.agreed).toBe(1);
    expect(r.demoted).toEqual([]);
    expect(r.singleEngine).toBe(false);
  });
});

describe("Phase 4 — 5pp drift demotes in `on` but keeps in `shadow`", () => {
  it("legacy shape: `on` withholds, `shadow` keeps + reports", () => {
    const on = applyDualKey([tsRow({ pAdj: 0.6 })], [pyOld({ modelProbShrunk: 0.65 })], {
      mode: "on",
    });
    expect(on.rows).toHaveLength(0);
    expect(on.demoted).toHaveLength(1);
    expect(on.demoted[0]!.reason).toContain("above the 4pp band");

    const shadow = applyDualKey([tsRow({ pAdj: 0.6 })], [pyOld({ modelProbShrunk: 0.65 })], {
      mode: "shadow",
    });
    expect(shadow.rows).toHaveLength(1);
    expect(shadow.demoted).toHaveLength(1);
    expect(shadow.demoted[0]!.reason).toContain("above the 4pp band");
  });

  it("new slate shape: `on` withholds, `shadow` keeps + reports", () => {
    const on = applyDualKey([tsRow({ pAdj: 0.6 })], [pyNew({ pShip: 0.65, modelProb: 0.65 })], {
      mode: "on",
    });
    expect(on.rows).toHaveLength(0);
    expect(on.demoted[0]!.reason).toContain("above the 4pp band");

    const shadow = applyDualKey([tsRow({ pAdj: 0.6 })], [pyNew({ pShip: 0.65, modelProb: 0.65 })], {
      mode: "shadow",
    });
    expect(shadow.rows).toHaveLength(1);
    expect(shadow.demoted).toHaveLength(1);
  });

  it("negative new-shape EV demotes in `on` (reason names it) and keeps in `shadow`", () => {
    const on = applyDualKey([tsRow()], [pyNew({ ev: -0.05, evShip: -0.05 })], { mode: "on" });
    expect(on.rows).toHaveLength(0);
    expect(on.demoted[0]!.reason).toContain("negative python EV");

    const shadow = applyDualKey([tsRow()], [pyNew({ ev: -0.05, evShip: -0.05 })], {
      mode: "shadow",
    });
    expect(shadow.rows).toHaveLength(1);
    expect(shadow.demoted).toHaveLength(1);
  });
});

describe("Phase 4 — missing Python ⇒ singleEngine keeps all TS rows", () => {
  it("null board in `on` keeps everything and stamps singleEngine", () => {
    const rows = [tsRow(), tsRow({ eventId: "sr:match:2" })];
    const r = applyDualKey(rows, null, { mode: "on" });
    expect(r.rows).toHaveLength(2);
    expect(r.singleEngine).toBe(true);
    expect(r.demoted).toEqual([]);
  });

  it("null board in `shadow` keeps everything and stamps singleEngine", () => {
    const rows = [tsRow(), tsRow({ eventId: "sr:match:2" })];
    const r = applyDualKey(rows, null, { mode: "shadow" });
    expect(r.rows).toHaveLength(2);
    expect(r.singleEngine).toBe(true);
    expect(r.demoted).toEqual([]);
  });

  it("empty board is the same fallback state", () => {
    const r = applyDualKey([tsRow()], [], { mode: "on" });
    expect(r.rows).toHaveLength(1);
    expect(r.singleEngine).toBe(true);
  });
});

describe("Phase 4 — field-alias resolution on the new slate shape", () => {
  it("default order is modelProbShrunk → pShip → modelProb / evShrunk → evShip → ev", () => {
    expect([...DEFAULT_PYTHON_PROB_FIELD_ORDER]).toEqual(["modelProbShrunk", "pShip", "modelProb"]);
    expect([...DEFAULT_PYTHON_EV_FIELD_ORDER]).toEqual(["evShrunk", "evShip", "ev"]);
  });

  it("a row carrying ONLY modelProb + ev (no pShip/evShip) still resolves", () => {
    const { pShip: _p, evShip: _e, ...bare } = pyNew();
    const r = applyDualKey([tsRow()], [bare], { mode: "on" });
    expect(r.rows).toHaveLength(1);
    expect(r.agreed).toBe(1);
  });

  it("the legacy primary wins when both shapes are present", () => {
    // modelProbShrunk agrees (0.58) while pShip disagrees (0.90): the legacy
    // key is the verdict, so the row ships.
    const r = applyDualKey(
      [tsRow({ pAdj: 0.6 })],
      [pyNew({ modelProbShrunk: 0.58, evShrunk: 0.28, pShip: 0.9, modelProb: 0.9 })],
      { mode: "on" }
    );
    expect(r.rows).toHaveLength(1);
  });

  it("new-shape marketType matches verbatim (no marketId translation needed)", () => {
    // Same claim, different market label spelling — the contract `marketType`
    // is what matches, not the human label.
    const r = applyDualKey(
      [tsRow({ market: "TOTAL GOALS OVER 2.5", marketType: "over25" })],
      [pyNew()],
      { mode: "on" }
    );
    expect(r.rows).toHaveLength(1);
  });

  it("an unpriced new-shape row is no-opinion: demoted in `on`, kept in `shadow`", () => {
    const other = pyNew({ home: "Suriname", away: "Guatemala", eventId: "sr:match:9" });
    const on = applyDualKey([tsRow()], [other], { mode: "on" });
    expect(on.rows).toHaveLength(0);
    expect(on.demoted[0]!.reason).toContain("prices neither this market nor this view");

    const shadow = applyDualKey([tsRow()], [other], { mode: "shadow" });
    expect(shadow.rows).toHaveLength(1);
    expect(shadow.demoted).toHaveLength(1);
  });
});

describe("Phase 4 — pipeline flag defaults to shadow (never withholds by default)", () => {
  it("unset / empty / unrecognised ⇒ shadow", () => {
    expect(resolveDualKeyMode(undefined)).toBe("shadow");
    expect(resolveDualKeyMode("")).toBe("shadow");
    expect(resolveDualKeyMode("banana")).toBe("shadow");
    expect(resolveDualKeyMode("ON ")).toBe("on");
  });

  it("accepts the three documented values", () => {
    expect(resolveDualKeyMode("off")).toBe("off");
    expect(resolveDualKeyMode("shadow")).toBe("shadow");
    expect(resolveDualKeyMode("on")).toBe("on");
  });

  it("warns only about an unrecognised value", () => {
    expect(dualKeyPipelineWarning(undefined)).toBe("");
    expect(dualKeyPipelineWarning("shadow")).toBe("");
    expect(dualKeyPipelineWarning("banana")).toContain("ORACLE_DUALKEY=banana");
    expect(dualKeyPipelineWarning("banana")).toContain('default "shadow" kept');
  });
});

describe("Phase 4 — DEFAULT_DUAL_KEY_OPTIONS stays byte-compatible", () => {
  it("legacy defaults are untouched", () => {
    expect(DEFAULT_DUAL_KEY_OPTIONS.mode).toBe("on");
    expect(DEFAULT_DUAL_KEY_OPTIONS.pythonProbField).toBe("modelProbShrunk");
    expect(DEFAULT_DUAL_KEY_OPTIONS.pythonEvField).toBe("evShrunk");
    expect(DEFAULT_DUAL_KEY_OPTIONS.tsProbField).toBe("pAdj");
    expect(DEFAULT_DUAL_KEY_OPTIONS.tsEvField).toBe("ev");
  });
});
