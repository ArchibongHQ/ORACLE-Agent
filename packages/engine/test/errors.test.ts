/** P0-1 (audit 2026-08) — OracleError / toAgentError contract tests:
 *  code+retriability round-trip, catch-site normalisation of unknown throws,
 *  and fixtureId threading. */

import { describe, expect, it } from "vitest";
import { OracleError, toAgentError } from "../src/errors.js";

describe("OracleError", () => {
  it("carries code, message, and retriability", () => {
    const e = new OracleError("RATE_LIMITED", "prov: quota exhausted", { retriable: true });
    expect(e.code).toBe("RATE_LIMITED");
    expect(e.message).toBe("prov: quota exhausted");
    expect(e.retriable).toBe(true);
    expect(e.name).toBe("OracleError");
    expect(e instanceof Error).toBe(true);
  });

  it("defaults retriable to false", () => {
    const e = new OracleError("ODDS_UNAVAILABLE", "Odds API: invalid key (401)");
    expect(e.retriable).toBe(false);
  });

  it("projects onto the plain AgentError shape with optional fields omitted", () => {
    const bare = new OracleError("INTERNAL", "boom").toAgentError();
    expect(bare).toEqual({ code: "INTERNAL", message: "boom", retriable: false });
    expect("fixtureId" in bare).toBe(false);
    expect("detail" in bare).toBe(false);

    const full = new OracleError("NO_DATA", "missing", {
      fixtureId: "fx1",
      detail: { status: 404 },
    }).toAgentError();
    expect(full.fixtureId).toBe("fx1");
    expect(full.detail).toEqual({ status: 404 });
  });
});

describe("toAgentError (catch-site mapper)", () => {
  it("passes OracleError code/retriability through untouched", () => {
    const out = toAgentError(
      new OracleError("RATE_LIMITED", "oddspapi: quota exhausted", { retriable: true })
    );
    expect(out).toEqual({
      code: "RATE_LIMITED",
      message: "oddspapi: quota exhausted",
      retriable: true,
    });
  });

  it("maps unknown Error throws to INTERNAL / non-retriable, preserving the message", () => {
    const out = toAgentError(new TypeError("cannot read properties of undefined"));
    expect(out.code).toBe("INTERNAL");
    expect(out.retriable).toBe(false);
    expect(out.message).toBe("cannot read properties of undefined");
  });

  it("maps non-Error throws via String()", () => {
    expect(toAgentError("plain string failure").message).toBe("plain string failure");
    expect(toAgentError(42).message).toBe("42");
  });

  it("threads fixtureId without clobbering an OracleError's own fixtureId", () => {
    const own = toAgentError(new OracleError("NO_DATA", "x", { fixtureId: "own" }), "caller");
    expect(own.fixtureId).toBe("own");

    const borrowed = toAgentError(new Error("y"), "caller-fx");
    expect(borrowed.fixtureId).toBe("caller-fx");
  });
});
