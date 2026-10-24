/** The fixture feed is wired, and it points where the readers point (2026-10-23).
 *
 *  `tools/build_fixture_feed.py` was complete for seven weeks with no caller:
 *  `.tmp/feeds` froze at 2026-09-04, and `packages/runtime/src/selectFixtures.ts`
 *  kept reading `.tmp/feeds/oracle-fixtures.json` as its API→feed→scraper
 *  middle tier, failing its own date check and falling through every day. These
 *  assertions are path-drift guards, not behaviour tests: they fail the day the
 *  worker, the builder and the runtime stop agreeing on ONE artifact. */
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import {
  feedsDir,
  fixtureFeedFiles,
  fixtureFeedScript,
  picksFeedFiles,
  verifyPicksArtefact,
} from "../src/fixtureFeed.js";

const ROOT = join(process.cwd(), "..", "..");

describe("fixture feed wiring", () => {
  it("runs the builder that exists", () => {
    expect(fixtureFeedScript().replace(/\\/g, "/")).toMatch(/\/tools\/build_fixture_feed\.py$/);
    expect(existsSync(fixtureFeedScript())).toBe(true);
  });

  it("publishes into `.tmp/feeds`, where the Python builder writes", () => {
    expect(feedsDir().replace(/\\/g, "/")).toMatch(/\/\.tmp\/feeds$/);
    const builder = readFileSync(fixtureFeedScript(), "utf8");
    expect(builder).toContain('os.path.join(TMP, "feeds")');
  });

  it("publishes the same file the runtime feed tier reads", () => {
    const runtimeSrc = readFileSync(
      join(ROOT, "packages", "runtime", "src", "selectFixtures.ts"),
      "utf8"
    );
    expect(runtimeSrc).toContain(".tmp/feeds/oracle-fixtures.json");
    expect(
      fixtureFeedFiles().some((p) => p.replace(/\\/g, "/").endsWith("/oracle-fixtures.json"))
    ).toBe(true);
  });

  it("verifies the picks stream the builder writes from the board", () => {
    const builder = readFileSync(fixtureFeedScript(), "utf8");
    expect(builder).toContain('"oracle-picks"');
    const paths = picksFeedFiles().map((p) => p.replace(/\\/g, "/"));
    expect(paths.some((p) => p.endsWith("/.tmp/feeds/oracle-picks.json"))).toBe(true);
    expect(paths.some((p) => p.endsWith("/.tmp/feeds/oracle-picks.rss"))).toBe(true);
  });
});

/** Phase 0.3. `oracle-fixtures.json` existing proves the full-slate stream ran;
 *  it does not prove the *card* published, because the builder writes that
 *  stream before it looks for `top39_final_<date>.json`. These tests pin the
 *  difference: absent, empty and truncated picks feeds must all fail. */
describe("picks artefact verification", () => {
  const dirs: string[] = [];
  const scratch = (): string => {
    const dir = mkdtempSync(join(tmpdir(), "oracle-picks-"));
    dirs.push(dir);
    return dir;
  };
  afterEach(() => {
    while (dirs.length) rmSync(dirs.pop() as string, { recursive: true, force: true });
  });

  it("fails when the picks feed is absent", () => {
    const check = verifyPicksArtefact(scratch());
    expect(check.ok).toBe(false);
    expect(check.reason).toBe("missing");
    expect(check.sha256).toBeNull();
  });

  it("passes when present, and the sha names the exact content", () => {
    const dir = scratch();
    writeFileSync(
      join(dir, "oracle-picks.json"),
      JSON.stringify({ version: "https://jsonfeed.org/version/1.1", items: [{ id: "1" }] })
    );
    const check = verifyPicksArtefact(dir);
    expect(check.ok).toBe(true);
    expect(check.items).toBe(1);
    expect(check.sha256).toMatch(/^[0-9a-f]{64}$/);

    // A different board must not verify to the same sha: that is the whole
    // point of the check (a frozen feed cannot pass as today's).
    writeFileSync(
      join(dir, "oracle-picks.json"),
      JSON.stringify({ version: "https://jsonfeed.org/version/1.1", items: [{ id: "2" }] })
    );
    expect(verifyPicksArtefact(dir).sha256).not.toBe(check.sha256);
  });

  it("treats an empty picks feed as a failure, not a quiet day", () => {
    const dir = scratch();
    writeFileSync(join(dir, "oracle-picks.json"), JSON.stringify({ items: [] }));
    const check = verifyPicksArtefact(dir);
    expect(check.ok).toBe(false);
    expect(check.reason).toBe("empty-items");
    expect(check.items).toBe(0);
  });

  it("treats a truncated feed as unparseable, never as published", () => {
    const dir = scratch();
    writeFileSync(join(dir, "oracle-picks.json"), '{"items": [');
    expect(verifyPicksArtefact(dir)).toMatchObject({ ok: false, reason: "unparseable" });
    writeFileSync(join(dir, "oracle-picks.json"), "{}");
    expect(verifyPicksArtefact(dir)).toMatchObject({ ok: false, reason: "no-items" });
    writeFileSync(join(dir, "oracle-picks.json"), "");
    expect(verifyPicksArtefact(dir)).toMatchObject({ ok: false, reason: "empty" });
  });
});
