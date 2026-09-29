/** [C7] Unit tests for the audit worker slot: tri-state parsing only — the
 *  runner itself shells to Python (fail-open) and is proven by live runs. */
import { describe, expect, it } from "vitest";

import { parseAuditMode } from "../src/auditSlot.js";

describe("auditSlot", () => {
  it("parses off/shadow/on; unset and garbage fall safe to shadow", () => {
    expect(parseAuditMode(undefined)).toBe("shadow");
    expect(parseAuditMode("")).toBe("shadow");
    expect(parseAuditMode("bogus")).toBe("shadow");
    expect(parseAuditMode("OFF")).toBe("off");
    expect(parseAuditMode("Shadow")).toBe("shadow");
    expect(parseAuditMode("ON")).toBe("on");
  });
});
