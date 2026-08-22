import { afterEach, describe, expect, it, vi } from "vitest";
import { logInfo, logWarn, splitTag } from "../src/logger.js";

// Literal newline built at runtime so the source never embeds escape sequences
// that editors/formatters might normalize.
const NL = String.fromCodePoint(10);

describe("logger", () => {
  const stdoutSpy = vi.spyOn(process.stdout, "write").mockImplementation(() => true);
  const stderrSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);

  afterEach(() => {
    stdoutSpy.mockClear();
    stderrSpy.mockClear();
  });

  it("text mode is a byte-identical passthrough with newline normalization", () => {
    logInfo(`[batch] hello${NL}`);
    expect(stdoutSpy).toHaveBeenCalledWith(`[batch] hello${NL}`);
    logInfo("[batch] no trailing newline");
    expect(stdoutSpy).toHaveBeenLastCalledWith(`[batch] no trailing newline${NL}`);
  });

  it("warn goes to stderr", () => {
    logWarn("[worker] WARN something");
    expect(stderrSpy).toHaveBeenCalledWith(`[worker] WARN something${NL}`);
    expect(stdoutSpy).not.toHaveBeenCalled();
  });

  it("splitTag parses the leading [tag] convention", () => {
    expect(splitTag("[kaggle-refresh] weekly refresh start")).toEqual([
      "kaggle-refresh",
      "weekly refresh start",
    ]);
    expect(splitTag("no tag here")).toEqual([null, "no tag here"]);
  });
});
