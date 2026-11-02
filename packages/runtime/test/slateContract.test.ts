import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { CONTRACT_VERSION, MARKET_TYPES } from "@oracle/engine";
import Ajv2020, { type ErrorObject } from "ajv/dist/2020.js";
import { describe, expect, it } from "vitest";
import {
  buildEngineInputs,
  engineInputsPath,
  parseEngineMode,
  resolveEngineMode,
  resolveEngineTimeoutMs,
  writeEngineInputs,
} from "../src/engineSeam.js";
import { SLATE_RUNTIME_OWNED_KEYS } from "../src/slateKeyMap.js";

/** [2026-10-03 P0 — engine-merge contract] `contract/slate.schema.json` must hold
 *  on the TS side of the seam.
 *
 *  WHAT THIS LOCKS. The Python engine is about to become the decider. It writes
 *  a slate; TS validates it before the board ships and falls back to its own on
 *  any violation. That safety net is worth exactly as much as the schema — and a
 *  schema only one language enforces is a schema one language can drift from, so
 *  `tools/oracle_engine/test_slate_contract.py` runs the same file through
 *  `jsonschema` on every pytest pass.
 *
 *  Plain English: this checks the agreed shape of the board, and that the agreed
 *  list of markets matches the list the engine actually knows. */
const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..", "..", "..");
const SCHEMA_PATH = join(ROOT, "contract", "slate.schema.json");
const MARKET_TYPES_PATH = join(ROOT, "contract", "market_types.json");

const schema = JSON.parse(readFileSync(SCHEMA_PATH, "utf8")) as Record<string, unknown>;
const marketTypes = JSON.parse(readFileSync(MARKET_TYPES_PATH, "utf8")) as {
  contractVersion: string;
  count: number;
  marketTypes: Array<{ type: string; label: string; side: string; underLeg: boolean }>;
};

const ajv = new Ajv2020({ allErrors: true, strict: false });
const validate = ajv.compile(schema);

const errText = (errs: ErrorObject[] | null | undefined): string =>
  (errs ?? []).map((e) => `${e.instancePath || "/"} ${e.message}`).join("; ");

/** A minimal VALID slate. Tests mutate one field at a time, so a failure names
 *  the rule that broke rather than "the fixture was wrong". */
function validSlate(): Record<string, unknown> {
  return {
    schemaVersion: CONTRACT_VERSION,
    engine: "python",
    date: "2026-10-02",
    nowUtc: "2026-10-02T08:57:00Z",
    engineMeta: {
      engine: "python",
      schemaVersion: CONTRACT_VERSION,
      analystStatus: "off",
      inputsHash: "abc123",
    },
    boardCounts: { ceiling: 39, selectedRows: 1 },
    fixturesAnalyzed: 224,
    viableCount: 8,
    fixtureCount: 1,
    top39: [
      {
        home: "Ranheim",
        away: "Egersunds IK",
        league: "1st Division",
        kickoffUtc: "2026-10-02T17:00:00Z",
        market: "Over 2.5 Goals",
        marketType: "over25",
        bookOdds: 1.29,
        modelProb: 0.82,
        marketFair: 0.77,
        pShip: 0.8,
        evShip: 0.06,
        ev: 0.06,
        edge: 0.05,
        track: "value",
        stakePct: 1.2,
      },
    ],
    selectedTop39: [],
    reserves: [],
    noBet: false,
  };
}

describe("contract/slate.schema.json", () => {
  it("compiles under ajv (a broken schema silently validates nothing)", () => {
    expect(typeof validate).toBe("function");
  });

  it("accepts a minimal valid slate", () => {
    const s = validSlate();
    s.selectedTop39 = s.top39;
    expect(validate(s), errText(validate.errors)).toBe(true);
  });

  it("rejects a slate missing a required key", () => {
    for (const key of ["schemaVersion", "engine", "engineMeta", "boardCounts", "noBet"]) {
      const s = validSlate();
      delete s[key];
      expect(validate(s), `${key} should be required`).toBe(false);
    }
  });

  it("rejects an unknown TOP-LEVEL key (a key the renderer may not read)", () => {
    // The failure this prevents: the Python engine ships a board with an extra
    // field nothing consumes, and the missing caption / slips surface as a
    // mystery at 09:35 instead of as a schema violation.
    const s = { ...validSlate(), surpriseField: true };
    expect(validate(s)).toBe(false);
  });

  it("rejects a row missing a field the slips and settlement read", () => {
    for (const key of ["home", "away", "market", "marketType", "bookOdds", "ev", "track"]) {
      const s = validSlate();
      s.selectedTop39 = s.top39;
      const row = { ...(s.top39 as Record<string, unknown>[])[0] };
      delete row[key];
      (s.top39 as unknown[])[0] = row;
      expect(validate(s), `row.${key} should be required`).toBe(false);
    }
  });

  it("enforces the 40 CEILING (Top best 40) but never a quota (0 is a legal board; an old 39-row board still validates)", () => {
    const mk = (n: number): Record<string, unknown> => {
      const s = validSlate();
      const row = (s.top39 as Record<string, unknown>[])[0];
      s.top39 = Array.from({ length: n }, (_, i) => ({ ...row, home: `H${i}`, away: `A${i}` }));
      s.selectedTop39 = s.top39;
      s.boardCounts = { ceiling: 40, selectedRows: n };
      return s;
    };
    expect(validate(mk(0), "0 rows is a NO-BET day, not a violation")).toBe(true);
    expect(validate(mk(39), "an older engine's 39-row board")).toBe(true);
    expect(validate(mk(40), "40 rows is the ceiling itself")).toBe(true);
    expect(validate(mk(41)), "41 rows must never validate").toBe(false);
  });

  it("requires a NO-BET board to state its cause", () => {
    const s = { ...validSlate(), noBet: true };
    expect(validate(s), "an unexplained empty board must not validate").toBe(false);
    expect(validate({ ...s, noBetCause: "no qualifying candidates" })).toBe(true);
  });

  it("caps stakePct at the owner 2% ceiling and floors it at 0", () => {
    const s = validSlate();
    const row = { ...(s.top39 as Record<string, unknown>[])[0] };
    (s.top39 as unknown[])[0] = { ...row, stakePct: 2 };
    expect(validate(s)).toBe(true);
    (s.top39 as unknown[])[0] = { ...row, stakePct: 2.5 };
    expect(validate(s), "a 2.5% stake breaches the owner cap").toBe(false);
    (s.top39 as unknown[])[0] = { ...row, stakePct: -1 };
    expect(validate(s), "a negative stake is never a valid row").toBe(false);
  });

  it("keeps pShip / marketFair inside [0,1] — a probability is a probability", () => {
    const s = validSlate();
    const row = { ...(s.top39 as Record<string, unknown>[])[0] };
    (s.top39 as unknown[])[0] = { ...row, pShip: 1.4, marketFair: 0.7 };
    expect(validate(s)).toBe(false);
  });

  it("accepts a numeric-STRING odds (the sidecar coerces at the boundary)", () => {
    const s = validSlate();
    const row = { ...(s.top39 as Record<string, unknown>[])[0] };
    (s.top39 as unknown[])[0] = { ...row, bookOdds: "1.29" };
    s.selectedTop39 = s.top39;
    expect(validate(s), errText(validate.errors)).toBe(true);
  });

  it("rejects an unknown track and an analyst action outside KEEP/DOWNGRADE/VETO", () => {
    const s = validSlate();
    const row = { ...(s.top39 as Record<string, unknown>[])[0] };
    (s.top39 as unknown[])[0] = { ...row, track: "vip" };
    expect(validate(s)).toBe(false);
    (s.top39 as unknown[])[0] = { ...row, analystVerdict: { action: "ADD" } };
    expect(validate(s), "the analyst may only KEEP/DOWNGRADE/VETO — it can never ADD a pick").toBe(
      false
    );
  });
});

describe("contract/market_types.json ↔ schema", () => {
  it("is the artifact the engine generated, at the same version", () => {
    expect(marketTypes.contractVersion).toBe(CONTRACT_VERSION);
    expect(marketTypes.count).toBe(MARKET_TYPES.length);
    expect(marketTypes.marketTypes.map((m) => m.type)).toEqual([...MARKET_TYPES]);
  });

  it("pins every row's marketType to the shared vocabulary", () => {
    // The schema takes marketType as a shaped string rather than an inline enum
    // (a JSON Schema file cannot import the generated list), so the enum is
    // pinned HERE instead. Without this, `marketType: "over_two_five"` would
    // validate and Python would ship a market no slip can parse.
    const known = new Set<string>(marketTypes.marketTypes.map((m) => m.type));
    const s = validSlate();
    s.selectedTop39 = s.top39;
    expect(validate(s)).toBe(true);
    for (const row of s.top39 as Record<string, unknown>[]) {
      expect(known.has(String(row.marketType))).toBe(true);
    }
    expect(known.has("over_two_five")).toBe(false);
  });

  it("every market type in the vocabulary satisfies the row schema", () => {
    for (const m of marketTypes.marketTypes) {
      const s = validSlate();
      const row = { ...(s.top39 as Record<string, unknown>[])[0], marketType: m.type };
      (s.top39 as unknown[])[0] = row;
      s.selectedTop39 = s.top39;
      expect(validate(s), `${m.type} failed the row schema`).toBe(true);
    }
  });
});

describe("golden TS slate snapshot ↔ schema", () => {
  const SNAPSHOT_PATH = join(
    ROOT,
    "docs",
    "evidence",
    "golden",
    "2026-10-02",
    "ts_slate_keys.json"
  );
  const snapshot = JSON.parse(readFileSync(SNAPSHOT_PATH, "utf8")) as {
    engine: string;
    contractVersion: string;
    topLevelKeyCount: number;
    topLevelKeys: string[];
    rowKeys: string[];
    rowCount: number;
  };

  it("is the committed reference for the TS board, at the current contract version", () => {
    expect(snapshot.contractVersion).toBe(CONTRACT_VERSION);
    expect(snapshot.topLevelKeyCount).toBe(snapshot.topLevelKeys.length);
    expect(new Set(snapshot.topLevelKeys).size).toBe(snapshot.topLevelKeys.length);
  });

  it("declares every real TS slate key in the schema (or as runtime-owned)", () => {
    // The snapshot records what the TS pipeline EMITS today. The schema decides
    // what a slate may CONTAIN. Any TS key the schema does not mention is a key
    // the Python side has never been told about — exactly the drift that makes a
    // cutover "lose a column nobody noticed until the report was read".
    const schemaTopLevel = new Set(Object.keys(schema.properties as Record<string, unknown>));
    const runtimeOwned = new Set<string>([
      ...SLATE_RUNTIME_OWNED_KEYS,
      // Provenance-only keys TS writes that no decision reads.
      "date",
      "generatedAt",
      "analysisVersion",
      "delivery",
      "quarantine",
      "kickoffGate",
      "governance",
      "indexSource",
      "feedHealth",
      "rawFixtures",
    ]);
    const undeclared = snapshot.topLevelKeys.filter(
      (k) => !schemaTopLevel.has(k) && !runtimeOwned.has(k)
    );
    expect(undeclared, `undeclared slate keys: ${undeclared.join(", ")}`).toEqual([]);
  });

  it("declares every delivered row field the schema requires", () => {
    const rowSchema = (schema.$defs as Record<string, Record<string, Record<string, unknown>>>).row;
    const required = rowSchema.required as string[];
    const present = new Set(snapshot.rowKeys);
    // A required row field the real TS slate never emits would be a contract
    // the current engine cannot satisfy — the P8 fallback would fire on every
    // single run. Checked here so that is caught in P0, not at cutover.
    const absent = required.filter((k) => !present.has(k));
    expect(absent, `required row fields absent from the TS slate: ${absent.join(", ")}`).toEqual(
      []
    );
  });

  it("the golden board had rows (an empty snapshot proves nothing)", () => {
    expect(snapshot.rowCount).toBeGreaterThan(0);
    expect(snapshot.rowKeys).toContain("marketType");
  });
});

describe("ORACLE_ENGINE flag", () => {
  it("defaults to hfpts (2026-10-28) when unset, python is the deprecated old engine, and a typo falls back to ts, never to hfpts", () => {
    // parseEngineMode is the RAW-string parser: an absent/garbage string is ts.
    // resolveEngineMode owns the unset-flag default, which P8 moved to shadow.
    expect(parseEngineMode(undefined)).toBe("ts");
    expect(parseEngineMode("")).toBe("ts");
    expect(parseEngineMode("on")).toBe("ts");
    expect(parseEngineMode("PYTHON ")).toBe("python");
    expect(parseEngineMode("hfpts")).toBe("hfpts");
    expect(resolveEngineMode({}).mode).toBe("hfpts");
    expect(resolveEngineMode({}).source).toContain("default hfpts");
    expect(resolveEngineMode({ ORACLE_ENGINE: "  " }).mode).toBe("hfpts");
    expect(resolveEngineMode({ ORACLE_ENGINE: "python" }).mode).toBe("python");
    expect(resolveEngineMode({ ORACLE_ENGINE: "pythno" }).mode).toBe("ts");
    expect(resolveEngineMode({ ORACLE_ENGINE: "pythno" }).source).toContain("unrecognised");
  });

  it("maps the retired ORACLE_PYTHON_ENGINE=on to shadow, never to python", () => {
    // The old "on" merged a Python board into TS by agreement-first ordering.
    // Under `shadow` the Python board reorders nothing, so the mapping is a
    // deliberate downgrade rather than an alias.
    expect(resolveEngineMode({ ORACLE_PYTHON_ENGINE: "on" }).mode).toBe("shadow");
    expect(resolveEngineMode({ ORACLE_PYTHON_ENGINE: "off" }).mode).toBe("ts");
  });

  it("resolveEngineTimeoutMs: env wins; shadow 5 min, python 15 min; junk ignored", () => {
    expect(resolveEngineTimeoutMs({}, "shadow")).toBe(5 * 60_000);
    expect(resolveEngineTimeoutMs({}, "python")).toBe(15 * 60_000);
    expect(resolveEngineTimeoutMs({}, "hfpts")).toBe(15 * 60_000);
    expect(resolveEngineTimeoutMs({}, "hfpts", 100_000)).toBe(45 * 60_000);
    expect(resolveEngineTimeoutMs({ ORACLE_ENGINE_TIMEOUT_MS: "90000" }, "python")).toBe(90_000);
    expect(resolveEngineTimeoutMs({ ORACLE_ENGINE_TIMEOUT_MS: "abc" }, "shadow")).toBe(5 * 60_000);
    expect(resolveEngineTimeoutMs({ ORACLE_ENGINE_TIMEOUT_MS: "-5" }, "shadow")).toBe(5 * 60_000);
  });

  // [2026-10-25] The fixed 15-minute python budget killed a healthy 819-fixture
  // run at 07:17 and the day shipped nothing. The budget now grows with the card
  // the engine was handed, floored at the old 15 min and capped at 45 min.
  it("engine budget scales with the fixture count (2026-10-25 timeout)", () => {
    // 819 fixtures — today's card — used to die at exactly 900_000ms.
    expect(resolveEngineTimeoutMs({}, "python", 819)).toBe(819 * 2_500);
    expect(resolveEngineTimeoutMs({}, "python", 819)).toBeGreaterThan(15 * 60_000);
    // The floor still protects a small card, the cap still bounds a huge one.
    expect(resolveEngineTimeoutMs({}, "python", 10)).toBe(15 * 60_000);
    expect(resolveEngineTimeoutMs({}, "python", 100_000)).toBe(45 * 60_000);
    // Unknown/zero counts and non-python modes are unchanged.
    expect(resolveEngineTimeoutMs({}, "python", 0)).toBe(15 * 60_000);
    expect(resolveEngineTimeoutMs({}, "shadow", 819)).toBe(5 * 60_000);
    // The owner override still wins over the scaling.
    expect(resolveEngineTimeoutMs({ ORACLE_ENGINE_TIMEOUT_MS: "90000" }, "python", 819)).toBe(
      90_000
    );
  });

  it("lets an explicit ORACLE_ENGINE win over the legacy flag", () => {
    expect(resolveEngineMode({ ORACLE_ENGINE: "ts", ORACLE_PYTHON_ENGINE: "on" }).mode).toBe("ts");
    expect(resolveEngineMode({ ORACLE_ENGINE: "shadow", ORACLE_PYTHON_ENGINE: "on" }).mode).toBe(
      "shadow"
    );
  });
});

describe("engine inputs file", () => {
  const args = {
    date: "2026-10-02",
    sidecarPath: "docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.trimmed.json.gz",
    nowUtc: new Date("2026-10-02T08:57:00Z"),
    webGateBlocked: true,
  };

  it("records the sidecar and clock the run actually used", () => {
    const f = buildEngineInputs(args, CONTRACT_VERSION);
    expect(f.sidecarPath).toBe(args.sidecarPath);
    expect(f.nowUtc).toBe("2026-10-02T08:57:00.000Z");
    expect(f.webGateBlocked).toBe(true);
    expect(f.contractVersion).toBe(CONTRACT_VERSION);
  });

  it("serialises Maps to objects (a Map would cross the boundary as {})", () => {
    const f = buildEngineInputs(
      {
        ...args,
        newsByTeam: new Map([["ranheim", [{ headline: "x" }]]]),
        consensusByEvent: new Map([["e1", { home: 1.9 }]]),
      },
      CONTRACT_VERSION
    );
    expect(JSON.parse(JSON.stringify(f)).newsByTeam).toEqual({ ranheim: [{ headline: "x" }] });
    expect(f.consensusByEvent).toEqual({ e1: { home: 1.9 } });
  });

  it("omits absent inputs rather than writing empty objects", () => {
    const f = buildEngineInputs(args, CONTRACT_VERSION);
    expect("newsByTeam" in f).toBe(false);
    expect("calibrationFactor" in f).toBe(false);
  });

  it("writes under the artifact root and refuses a non-date", () => {
    const tmp = join(ROOT, ".tmp", "engineSeamTest");
    const p = writeEngineInputs(tmp, buildEngineInputs(args, CONTRACT_VERSION));
    expect(p).toBe(engineInputsPath(tmp, args.date));
    expect(readFileSync(p as string, "utf8")).toContain("sportybet_sidecar");
    expect(
      writeEngineInputs(tmp, buildEngineInputs({ ...args, date: "../escape" }, "1.0.0"))
    ).toBeNull();
  });
});
