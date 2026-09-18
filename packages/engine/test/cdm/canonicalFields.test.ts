/** [P5 Fabric A] computeDqs + reconcileField — per-field truth weights. */

import { describe, expect, it } from "vitest";
import {
  CANONICAL_FIELDS,
  computeDqs,
  type ReconciledField,
  reconcileField,
} from "../../src/cdm/canonicalFields.js";

describe("P5 canonicalFields appendix", () => {
  it("declares 100+ fields across all 12 domains", () => {
    expect(CANONICAL_FIELDS.length).toBeGreaterThanOrEqual(100);
    const domains = new Set(CANONICAL_FIELDS.map((f) => f.domain));
    expect(domains.size).toBe(12);
    // every field has at least one declared source
    expect(CANONICAL_FIELDS.every((f) => f.sources.length > 0)).toBe(true);
    // canonical names are unique
    expect(new Set(CANONICAL_FIELDS.map((f) => f.name)).size).toBe(CANONICAL_FIELDS.length);
  });
});

describe("P5 computeDqs", () => {
  const f = (status: ReconciledField["status"], required = false): ReconciledField => ({
    field: "x",
    value: null,
    source: null,
    retrievedUtc: null,
    status,
    required,
  });

  it("neutral 0.85 with no evidence (never a fabricated 1.0)", () => {
    const r = computeDqs([]);
    expect(r.dqs).toBe(0.85);
    expect(r.neutral).toBe(true);
  });

  it("all verified → 1.0", () => {
    const r = computeDqs([f("Verified"), f("Verified", true)]);
    expect(r.dqs).toBe(1);
    expect(r.verified).toBe(2);
  });

  it("conflicting halves credit; missing zero; required double-weight", () => {
    // required Verified (2) + optional Conflicting (0.5) + optional Missing (0)
    const r = computeDqs([f("Verified", true), f("Conflicting"), f("Missing")]);
    expect(r.dqs).toBeCloseTo(2.5 / 4, 5);
    expect(r.conflicting).toBe(1);
    expect(r.missing).toBe(1);
  });

  it("all missing → 0.0", () => {
    expect(computeDqs([f("Missing", true), f("Missing")]).dqs).toBe(0);
  });
});

describe("P5 reconcileField", () => {
  const c = (source: string, value: unknown) => ({ source, retrievedUtc: "t", value });

  it("primary wins on agreement → Verified", () => {
    const r = reconcileField("odds.home", true, [
      c("sportybet:factsCenter", 2.1),
      c("sharps", 2.1),
    ]);
    expect(r.status).toBe("Verified");
    expect(r.source).toBe("sportybet:factsCenter");
  });

  it("disagreement → Conflicting, primary value kept", () => {
    const r = reconcileField("odds.home", true, [
      c("sportybet:factsCenter", 2.1),
      c("sharps", 2.05),
    ]);
    expect(r.status).toBe("Conflicting");
    expect(r.value).toBe(2.1);
  });

  it("absent everywhere → Missing", () => {
    const r = reconcileField("odds.home", true, [null, null]);
    expect(r.status).toBe("Missing");
    expect(r.value).toBeNull();
  });

  it("null/undefined values do not count as present", () => {
    const r = reconcileField("odds.home", false, [c("sidecar", null), c("feed", 2.2)]);
    expect(r.status).toBe("Verified");
    expect(r.source).toBe("feed");
  });
});
