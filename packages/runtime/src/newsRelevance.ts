/** [2026-11-23 Issue 10, owner: STRICT title-only] A news story is attached to team T only when
 *  T's name appears in the story's TITLE as whole words (case- and diacritics-insensitive; a
 *  leading/trailing generic club token such as "FC" is ignored). The teaser is ignored on purpose:
 *  news is context only, so a wrongly attached story costs more than a missed one. Items whose
 *  text still holds U+FFFD (a decoding failure upstream) are dropped and counted.
 *  Mirrors tools/enrich_news.py `title_names_team`. Flag ORACLE_NEWS_RELEVANCE=off = unchanged rows. */
import { resolveAlias } from "./teamNames.js";

const CLUB_AFFIXES = new Set(["fc", "afc", "cf", "sc", "ac"]);
const FFFD = "�";

/** [review P2, 23 Nov] Headlines use short club names SportyBet never does. Key = the folded name
 *  without a generic club token. MIRRORED in tools/enrich_news.py (_CLUB_SHORT_NAMES). */
const CLUB_SHORT_NAMES: Record<string, string[]> = {
  "wolverhampton wanderers": ["wolves"],
  "tottenham hotspur": ["tottenham", "spurs"],
  "manchester united": ["man utd", "man united"],
  "manchester city": ["man city"],
  "brighton hove albion": ["brighton"],
  "newcastle united": ["newcastle"],
  "west ham united": ["west ham"],
  "leeds united": ["leeds"],
  "paris saint germain": ["psg"],
  "bayern munchen": ["bayern munich", "bayern"],
  "bayern munich": ["bayern"],
  internazionale: ["inter milan"],
  inter: ["inter milan"],
  "atletico madrid": ["atletico"],
};
/** A one-word core that names more than one club ("AC Milan" -> "milan" would match "Inter Milan
 *  sign striker") is never used on its own; only the full name is. */
const AMBIGUOUS_CORES = new Set([
  "milan",
  "united",
  "city",
  "real",
  "sporting",
  "athletic",
  "inter",
  "rovers",
  "town",
]);

function fold(text: string): string {
  const s = text
    .toLowerCase()
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
  return ` ${s} `;
}

export function teamNameForms(team: string): string[] {
  const words = fold(team).trim().split(" ").filter(Boolean);
  const forms = new Set([words.join(" ")]);
  let core = words;
  while (core.length && CLUB_AFFIXES.has(core[0] as string)) core = core.slice(1);
  while (core.length && CLUB_AFFIXES.has(core[core.length - 1] as string)) core = core.slice(0, -1);
  if (core.length && !(core.length === 1 && AMBIGUOUS_CORES.has(core[0] as string)))
    forms.add(core.join(" "));
  for (const f of CLUB_SHORT_NAMES[core.join(" ")] ?? []) forms.add(f);
  // The existing alias table (teamNames.ts TEAM_ALIASES, mostly national teams).
  const alias = fold(resolveAlias(team)).trim();
  if (alias && !AMBIGUOUS_CORES.has(alias)) forms.add(alias);
  return [...forms].filter(Boolean);
}

export function titleNamesTeam(title: string, team: string): boolean {
  const hay = fold(title ?? "");
  return teamNameForms(team).some((form) => hay.includes(` ${form} `));
}

export function newsRelevanceOn(env: Record<string, string | undefined> = process.env): boolean {
  return (env.ORACLE_NEWS_RELEVANCE ?? "on").trim().toLowerCase() !== "off";
}

interface NewsRowLike {
  summary: string;
  rawJson: string;
}

/** Filters one lake row for `team`. RSS-shaped rows (rawJson = array of items with a `title`) keep
 *  only items whose title names the team; the summary is rebuilt from the kept titles; no kept item
 *  = null. Any other row is dropped only when its summary holds U+FFFD. */
export function filterNewsRowForTeam<T extends NewsRowLike>(
  row: T,
  team: string
): { row: T | null; fffdDropped: number } {
  let items: unknown;
  try {
    items = JSON.parse(row.rawJson);
  } catch {
    items = null;
  }
  const isRss =
    Array.isArray(items) &&
    items.length > 0 &&
    items.every(
      (i) => i && typeof i === "object" && typeof (i as { title?: unknown }).title === "string"
    );
  if (!isRss) {
    return row.summary?.includes(FFFD) ? { row: null, fffdDropped: 1 } : { row, fffdDropped: 0 };
  }
  let fffdDropped = 0;
  const kept = (items as Array<{ title: string; description?: unknown }>).filter((i) => {
    if (`${i.title}${typeof i.description === "string" ? i.description : ""}`.includes(FFFD)) {
      fffdDropped += 1;
      return false;
    }
    return titleNamesTeam(i.title, team);
  });
  if (kept.length === 0) return { row: null, fffdDropped };
  return {
    row: {
      ...row,
      summary: kept
        .map((i) => i.title)
        .join(" | ")
        .slice(0, 1000),
      rawJson: JSON.stringify(kept),
    },
    fffdDropped,
  };
}

/** All of one team's rows through filterNewsRowForTeam; returns the kept rows + U+FFFD count. */
export function filterNewsRowsForTeam<T extends NewsRowLike>(
  rows: T[],
  team: string
): { rows: T[]; fffdDropped: number } {
  const out: T[] = [];
  let fffdDropped = 0;
  for (const r of rows) {
    const f = filterNewsRowForTeam(r, team);
    fffdDropped += f.fffdDropped;
    if (f.row) out.push(f.row);
  }
  return { rows: out, fffdDropped };
}
