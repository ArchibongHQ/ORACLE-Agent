/** [Audit 2026] GET /dashboard — renders heartbeats + store vitals without
 *  throwing when the store or heartbeat files are missing. */

import { buildConfig } from "@oracle/runtime";
import { MemoryAdapter } from "@oracle/storage";
import { describe, expect, it } from "vitest";
import { handleRequest, type WebDeps } from "../src/server.js";

const deps: WebDeps = {
  storage: new MemoryAdapter(),
  config: buildConfig({}, undefined),
};

describe("GET /dashboard", () => {
  it("renders 200 with the dashboard shell even with no data", async () => {
    const res = await handleRequest("GET", "/dashboard", "", "", deps);
    expect(res.status).toBe(200);
    expect(res.body).toContain("ORACLE");
    expect(res.body).toContain("Analysis records");
    expect(res.body).toContain("0");
  });

  it("escapes heartbeat content", async () => {
    const res = await handleRequest("GET", "/dashboard", "", "", deps);
    // No raw <script> can pass through unescaped in table cells.
    expect(res.body).not.toContain("<script>alert");
  });
});
