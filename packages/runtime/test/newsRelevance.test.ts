/** [2026-11-23 Issue 10] STRICT title-only news relevance + the U+FFFD guard. */
import { describe, expect, it } from "vitest";
import {
  filterNewsRowForTeam,
  filterNewsRowsForTeam,
  titleNamesTeam,
} from "../src/newsRelevance.js";

const GUARDIAN = {
  title: "Thomas Frank’s to-do list: lift mood, fix defence and fire up Sarr and Mateta",
  link: "https://www.theguardian.com/football/2026/nov/17/thomas-frank-crystal-palace",
  description: "<p>newly installed Crystal Palace manager … Brentford’s training ground</p>",
};

function rssRow(items: unknown[]) {
  return {
    source: "rss_news",
    summary: (items as Array<{ title: string }>).map((i) => i.title).join(" | "),
    rawJson: JSON.stringify(items),
    scrapedAt: "2026-11-23T06:20:00Z",
  };
}

describe("titleNamesTeam", () => {
  it("short club names match, and a one-word ambiguous core never does (review P2)", () => {
    expect(titleNamesTeam("Wolves sign midfielder", "Wolverhampton Wanderers")).toBe(true);
    expect(titleNamesTeam("Spurs eye new keeper", "Tottenham Hotspur")).toBe(true);
    expect(titleNamesTeam("Man Utd confirm injury", "Manchester United")).toBe(true);
    expect(titleNamesTeam("Brighton boss on Welbeck", "Brighton & Hove Albion")).toBe(true);
    // "AC Milan" must not become "milan": an Inter Milan story is not AC Milan news
    expect(titleNamesTeam("Inter Milan sign striker", "AC Milan")).toBe(false);
    expect(titleNamesTeam("AC Milan sign striker", "AC Milan")).toBe(true);
    // the senior short name is not given to a youth side
    expect(titleNamesTeam("Wolves sign midfielder", "Wolverhampton Wanderers U21")).toBe(false);
  });

  it("whole words only, case- and diacritics-insensitive, club token ignored", () => {
    expect(titleNamesTeam("Atlético Madrid sign striker", "Atletico Madrid")).toBe(true);
    expect(titleNamesTeam("BRENTFORD sweat on Mbeumo", "Brentford FC")).toBe(true);
    expect(titleNamesTeam("Brentfordshire derby", "Brentford")).toBe(false);
  });

  it("UTF-8 U+2019 survives in the title text it matches against", () => {
    const bytes = new TextEncoder().encode("Brentford’s new signing");
    const decoded = new TextDecoder("utf-8").decode(bytes);
    expect(decoded).toContain("’");
    expect(titleNamesTeam(decoded, "Brentford")).toBe(true);
  });
});

describe("filterNewsRowForTeam", () => {
  it("the Guardian Thomas Frank story is rejected for Brentford AND Crystal Palace", () => {
    expect(filterNewsRowForTeam(rssRow([GUARDIAN]), "Brentford").row).toBeNull();
    expect(filterNewsRowForTeam(rssRow([GUARDIAN]), "Crystal Palace").row).toBeNull();
  });

  it("keeps only the matching items and rebuilds the summary from them", () => {
    const hit = { title: "Brentford beat Fulham", link: "a" };
    const f = filterNewsRowForTeam(rssRow([GUARDIAN, hit]), "Brentford");
    expect(f.row?.summary).toBe("Brentford beat Fulham");
    expect(JSON.parse(f.row?.rawJson ?? "[]")).toEqual([hit]);
  });

  it("drops and counts items still holding U+FFFD; non-RSS rows pass unless corrupted", () => {
    const bad = { title: "Brentford�s new signing", link: "x" };
    const r = filterNewsRowsForTeam(
      [
        rssRow([bad]),
        { source: "perplexity", summary: "ok", rawJson: "{}", scrapedAt: "" },
        { source: "google_ai", summary: "Frank�s", rawJson: "{}", scrapedAt: "" },
      ],
      "Brentford"
    );
    expect(r.rows.map((x) => x.source)).toEqual(["perplexity"]);
    expect(r.fffdDropped).toBe(2);
  });
});
