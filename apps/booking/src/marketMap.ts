/** Maps ORACLE market category + side labels to SportyBet search terms and selection text.
 *  Update selectors here when SportyBet changes their UI — isolated by design. */

import { FAMILY_LABEL, MARKET_CATALOG, type MarketFamily } from "@oracle/engine";

export interface MarketMapping {
  /** Text to type into SportyBet's market filter / tab */
  sportyMarket: string;
  /** Text to match against the selection button label on SportyBet */
  sportySelection: string;
  /** Numeric goal/handicap line parsed from the selection text, when this
   *  market has one (e.g. "Over 1.5" -> 1.5, "Home -0.5" -> -0.5). Absent for
   *  line-free markets (1X2, BTTS, Double Chance, ...) — resolveSelection.ts
   *  uses its presence/absence to reject a candidate whose specifier doesn't
   *  line up (or, for a line-free pick, carries a line at all). */
  line?: number;
  /** Canonical ORACLE market family, when known (same FAMILY_LABEL/
   *  MARKET_CATALOG value space as @oracle/engine). Absent for the one
   *  hand-rolled branch (Asian 2 Goals / "Asian Total Goals") whose market
   *  has never been confirmed to exist live — see resolvePageTarget's
   *  "NOT FOUND live" note below; left unclassified rather than guessed. */
  family?: MarketFamily;
  /** [2026-10-03 — exact-bind] Overrides what resolveSelection binds when the
   *  legacy sportyMarket/sportySelection pair is only meaningful to the DOM
   *  page path (resolvePageTarget) and does NOT name a real API market:
   *  e.g. "Win Either Half"/"Home" vs the real "Home Team to Win Either Half"
   *  /"Yes", or "Goal Bounds"/"Away 1-3+" vs the real "Goal Bounds - Away"
   *  with a band outcome. `band` = team-goals band (lo-hi); the live outcome
   *  is "lo-hi" OR "lo-hi+" (the top band carries "+") — read from the live
   *  outcomes, never hard-coded. */
  exact?: {
    market: string;
    outcome?: string;
    band?: { lo: number; hi: number };
    /** [2026-11-02] Required live specifier for a non-line key (Next Goal "goalnr=1"). */
    specifier?: string;
  };
  /** [2026-10-03] True when the mapping came from catalogFallback's name
   *  search, i.e. identity is NOT proven by an exact market/outcome name. Only
   *  such legs keep the ODDS_MISMATCH_TOLERANCE identity guard; every other
   *  leg is bound by exact name and is priced at the live odds (EV rule). */
  loose?: boolean;
}

/** Normalise a string for fuzzy comparison (lowercase, strip punctuation). */
export function normalise(s: string): string {
  return s
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, "")
    .trim();
}

/** Return true if `candidate` contains all words in `query` (order-independent). */
export function fuzzyMatch(query: string, candidate: string): boolean {
  const words = normalise(query).split(/\s+/);
  const norm = normalise(candidate);
  return words.every((w) => norm.includes(w));
}

/** [2026-09-06 — rawOutcome fix (owner booking complaint, live-verified)]
 *  The UNIFIED engine rows carry the outcome INSIDE the market display label
 *  ("DNB Away", "AH Away +1.5", "Over 2.5 Goals", "Double Chance 1X",
 *  "Draw/Away & Over 2.5") and have no separate side field. The runner/runtime
 *  pick for such a row is { market: <combined label>, side: null } — and with
 *  side null, mapMarket's hand-rolled families all fell through and returned
 *  null → "Booking: unavailable (no picks could be mapped)". This splits a
 *  combined label into the (cat, side) pair mapMarket's existing branches
 *  already understand. Operates on the RAW label (before normalise strips the
 *  decimal point) so AH/goal lines survive. Combo labels are kept UNSHARED:
 *  the caller's isCombo branch must still see them so it binds the EXACT
 *  combined catalogue market (owner decision 2), never a decomposed pair.
 *  Returns null when the label isn't a recognized combined form — the caller
 *  then falls through to the pre-existing behavior. */
export function splitUnifiedLabel(raw: string): { cat: string; side: string } | null {
  const m = (raw ?? "").trim();
  if (!m) return null;
  // Combo/or-side first — must NOT be split (decision 2 exact-combo bind).
  if (/&.*over/i.test(m) || /\bor\s+over\s*\d/i.test(m) || /\b(and|or)\s+under/i.test(m)) {
    return { cat: "Double Chance & Over/Under", side: m };
  }
  if (/^DNB\s+/i.test(m)) return { cat: "Draw No Bet", side: m.replace(/^DNB\s+/i, "") };
  if (/^Draw No Bet\s+/i.test(m))
    return { cat: "Draw No Bet", side: m.replace(/^Draw No Bet\s+/i, "") };
  if (/^Double Chance\s+/i.test(m))
    return { cat: "Double Chance", side: m.replace(/^Double Chance\s+/i, "") };
  // [2026-09-19] Short DC code: the same pick reaches us as both "Double
  // Chance 12" and the shorthand "DC 12" (mirrors the "DNB"/"AH" shorthands
  // above). Before this rule the shorthand fell through EVERY rule and
  // returned null, so the pick was reported unbookable before the resolver
  // ever saw it — the exact "--no-mapping" dead end.
  if (/^DC\s+/i.test(m)) return { cat: "Double Chance", side: m.replace(/^DC\s+/i, "") };
  if (/^AH\s+/i.test(m)) return { cat: "Asian Handicap", side: m.replace(/^AH\s+/i, "") };
  if (/^Asian Handicap\s+/i.test(m))
    return { cat: "Asian Handicap", side: m.replace(/^Asian Handicap\s+/i, "") };
  // [2026-11-02] "1X2 - 1UP Home" must split BEFORE the plain 1X2 rule below.
  const up = /^1X2\s*-\s*1UP\s*-?\s*(Home|Away)$/i.exec(m);
  if (up) return { cat: "1X2 - 1UP", side: up[1] ?? "" };
  if (/^1X2\s+/i.test(m) || /^Match Result\s+/i.test(m))
    return { cat: "1X2", side: m.replace(/^(1X2|Match Result)\s+/i, "") };
  if (/^Over\s+\d/i.test(m) || /^Under\s+\d/i.test(m))
    return {
      cat: "Goals Over/Under",
      side: `${m.startsWith("U") ? "Under" : "Over"} ${m.match(/\d+(?:\.\d+)?/)?.[0] ?? ""}`.trim(),
    };
  if (/^BTTS\s+/i.test(m))
    return { cat: "Both Teams to Score", side: /yes|gg/i.test(m) ? "Yes" : "No" };
  if (/^Home\s+(Over|Under)\s*\d/i.test(m)) return { cat: "Home Team Total", side: m };
  if (/^Away\s+(Over|Under)\s*\d/i.test(m)) return { cat: "Away Team Total", side: m };
  // [2026-09-07 — HT seat] Engine FH-overs labels: "FH Over 0.5"/"FH Under
  // 1.5" (MARKET_LABELS fh_*) → (First Half, "Over 0.5") so the existing
  // c.includes("first half") branch routes to "1st Half Goals" — which
  // resolves to the live "1st Half - Over/Under" catalogue block with
  // outcome "Over 0.5"/"Under 0.5" (specifier total=X.5).
  if (/^(?:FH|First Half)\s+/i.test(m))
    return { cat: "First Half", side: m.replace(/^(?:FH|First Half)\s+/i, "") };
  // [2026-09-07 — P1.5] Corner totals: "Total Corners Over 7.5" →
  // (Total Corners, "Over 7.5"). Must precede nothing that would swallow it —
  // the generic Over/Under rule only fires on labels STARTING with Over/Under.
  if (/^Total Corners\s+/i.test(m))
    return { cat: "Total Corners", side: m.replace(/^Total Corners\s+/i, "") };
  // [2026-10-12 — Corners Only slip] The slate's own match-corners label and the
  // team-corner labels, split EXACTLY ("<market> Over|Under <line>") so the
  // corner branch of mapMarket sees (market, side). Half / handicap / range /
  // odd-even / 1X2 corner labels never match these shapes.
  const matchCorners = /^Corners\s*-\s*Over\/Under\s+((?:Over|Under)\s+\d+(?:\.\d+)?)$/i.exec(m);
  if (matchCorners) return { cat: "Corners - Over/Under", side: matchCorners[1] ?? "" };
  const teamCorners =
    /^(Home|Away)\s+Team\s+(?:Total\s+)?Corners\s+((?:Over|Under)\s+\d+(?:\.\d+)?)$/i.exec(m);
  if (teamCorners) {
    const who = (teamCorners[1] ?? "").toLowerCase() === "home" ? "Home" : "Away";
    return { cat: `${who} Team Total Corners`, side: teamCorners[2] ?? "" };
  }
  // [2026-09-07 — B6] Shots-on-target totals: "Shots on Target Over 7.5" →
  // (Shots on Target, "Over 7.5") so the mapMarket family branch routes it.
  if (/^Shots on Target\s+/i.test(m))
    return { cat: "Shots on Target", side: m.replace(/^Shots on Target\s+/i, "") };
  // [2026-09-08 — owner allowed-markets] "Goal Bounds - Away 1-3" →
  // (Goal Bounds, "Away 1-3") — side + band ride together.
  if (/^Goal Bounds\s+/i.test(m))
    return { cat: "Goal Bounds", side: m.replace(/^Goal Bounds\s*-\s*/i, "") };
  // [2026-11-02] "Excluded Goals 0", "1X2 - 1UP Home", "Next Goal Away"/"First Goal Home".
  const eg = /^Excluded Goals\s*-?\s*(\d)$/i.exec(m);
  if (eg) return { cat: "Excluded Goals", side: eg[1] ?? "" };
  const ng = /^(?:Next|First) Goal\s*-?\s*(Home|Away)$/i.exec(m);
  if (ng) return { cat: "Next Goal", side: ng[1] ?? "" };
  // "Both Halves Under 1.5 - No" → (Both Halves Under 1.5, "No").
  if (/^Both Halves\s+/i.test(m))
    return { cat: "Both Halves Under 1.5", side: /\bno\b/i.test(m) ? "No" : "Yes" };
  // [2026-09-09 — Phase C booking fix] 2nd-half engine labels. The 2026-09-08
  // run booked only 7/31 legs; "2nd Half DC Home or Away" and "SH Over 0.5"
  // were "no market mapping" (no branch at all). Live-verified on a rendered
  // detail page (Aston Villa v Nottingham Forest, sr:match:72221252):
  // headers "2nd Half - Double Chance" (outcomes "Home or Draw"/"Home or
  // Away"/"Draw or Away") and "2nd Half - Over/Under" (outcomes "Over 1",
  // "Over 0.5" — integer lines render WITHOUT ".0").
  if (/^2nd Half DC\s+/i.test(m) || /^2nd Half Double Chance\s+/i.test(m))
    return {
      cat: "2nd Half Double Chance",
      side: m.replace(/^2nd Half (?:DC|Double Chance)\s+/i, ""),
    };
  if (/^(?:SH|2nd Half)\s+(?:Over|Under)\s*\d/i.test(m))
    return { cat: "2nd Half Over/Under", side: m.replace(/^(?:SH|2nd Half)\s+/i, "") };
  return null;
}

/** Map an ORACLE (cat, side) pair to a SportyBet market+selection string.
 *  Returns null when no mapping exists — caller adds pick to unmatched[]. */
export function mapMarket(cat: string, side: string | null): MarketMapping | null {
  // [2026-09-06 — rawOutcome fix] Unified engine rows carry the outcome inside
  // the label with side:null — split the combined label into (cat, side) so
  // every hand-rolled family + the PR-15 catalog fallback below can parse it.
  // Live-verified roots: "DNB Away"→(Draw No Bet, Away), "AH Away +1.5"→(Asian
  // Handicap, Away +1.5), "Over 2.5 Goals"→(Goals Over/Under, Over 2.5),
  // "Double Chance 1X"→(Double Chance, 1X). Combos ("Draw/Away & Over 2.5")
  // stay intact for the isCombo exact-bind path (decision 2).
  if (!(side ?? "").trim() && cat?.trim()) {
    const split = splitUnifiedLabel(cat);
    if (split) {
      cat = split.cat;
      side = split.side;
    }
  }
  const c = normalise(cat);
  const s = normalise(side ?? "");
  // Goal/handicap LINES must come from the RAW side — normalise() strips the
  // decimal point, so "Over 0.5" → "over 05" and a line regex on `s` yields
  // "05" instead of "0.5", producing a SportyBet selection that never matches.
  const lineFrom = (raw: string | null): string | null =>
    raw?.match(/(\d+(?:\.\d+)?)/)?.[1] ?? null;

  // ── DC&OU / or-side combos [2026-09-05 Phase 5, owner decision 2] ─────────
  // MUST precede the 1x2/DC branches: "Home/Draw & Over 2.5" contains "draw"
  // and "Double Chance & Over 2.5" contains "double chance", and either would
  // misroute into the plain-DC branch — a wrong-market bind (booking DC when
  // the pick is DC&O2.5). Per decision 2, a combo books the EXACT combined
  // market when the catalogue carries it (real scraped SportyBet names via
  // catalogFallback — "Double Chance & Over/Under 2.5" with outcome
  // "Home/Draw & Over 2.5"); the fallback is the strongest GOAL leg (the
  // Over component) as ONE selection — NEVER decomposed into two legs.
  // [2026-10-09] Slate-shaped "X or Over N": the label sits in `cat` and `side`
  // is the outcome ("Yes"/"No"). isCombo below only reads `side`, so bind this
  // shape first — exact market (854/856/858, total=N), outcome as given. Any
  // other side value falls through (never guessed onto a different market).
  const catOrOver =
    /^\s*(home(?:\s+team)?|away(?:\s+team)?|draw)\s+or\s+over\s*(\d+(?:\.\d+)?)\s*$/i.exec(
      cat ?? ""
    );
  const yesNo = /^\s*(yes|no)\s*$/i.exec(side ?? "");
  if (catOrOver && yesNo) {
    const who = (catOrOver[1] ?? "").toLowerCase();
    const name = who.startsWith("home") ? "Home Team" : who.startsWith("away") ? "Away" : "Draw";
    return {
      sportyMarket: `${name} or Over ${catOrOver[2]}`,
      sportySelection: (yesNo[1] ?? "").toLowerCase() === "no" ? "No" : "Yes",
      line: parseFloat(catOrOver[2] ?? "0"),
      family: "combo",
    };
  }

  const isCombo =
    /&\s*over/i.test(side ?? "") ||
    /\bor\s+over\s*\d/i.test(side ?? "") ||
    (c.includes("combo") && /over\s*\d/.test(s));
  if (isCombo) {
    // EXACT combined market first: resolve through the canonical "Combo"
    // FamilyLabel (NOT the raw cat — a verbose cat like "Double Chance &
    // Over/Under 2.5" isn't a FamilyLabel and its loose name search can bind
    // a PLAIN Double Chance entry, the exact wrong-market bind decision 2
    // forbids). The family-narrowed search matches the verbatim scraped
    // outcome ("Home/Draw & Over 2.5") on the real "Double Chance & Total"
    // catalog entry when the book carries it.
    // [2026-10-03 — exact "X or Over N" bind] SportyBet sells these as their
    // OWN markets — "Home Team or Over 2.5" (854), "Draw or Over 2.5" (856),
    // "Away or Over 2.5" (858), specifier total=N, outcomes Yes/No. The old
    // path searched for an OUTCOME literally named "Away or Over 2.5" (real
    // outcome is "Yes"), missed, then substituted plain Over/Under — a
    // DIFFERENT bet that got booked at the wrong price. Bind market+Yes.
    const orOver =
      /^\s*(home(?:\s+team)?|away(?:\s+team)?|draw)\s+or\s+over\s*(\d+(?:\.\d+)?)\s*$/i.exec(
        side ?? ""
      );
    if (orOver) {
      const who = (orOver[1] ?? "").toLowerCase();
      const name = who.startsWith("home") ? "Home Team" : who.startsWith("away") ? "Away" : "Draw";
      return {
        sportyMarket: `${name} or Over ${orOver[2]}`,
        sportySelection: "Yes",
        line: parseFloat(orOver[2] ?? "0"),
        family: "combo",
      };
    }
    // EXACT combined market via the canonical "Combo" FamilyLabel (NOT the raw
    // cat — a verbose cat like "Double Chance & Over/Under 2.5" isn't a
    // FamilyLabel and its loose name search can bind a PLAIN Double Chance
    // entry, the wrong-market bind decision 2 forbids).
    const exact = catalogFallback("Combo", side);
    if (exact && exact.family === "combo") return exact;
    // [2026-10-03] The old fallback to plain "Over/Under Over N" is DELETED: a
    // combo that cannot be bound exactly is unmatched, never a different bet.
    return null;
  }

  // ── §23.13 WS9 shadow/live markets [2026-10-18.1 — PR D] ──────────────────
  // Every market PR D (WS9) adds or re-enables, mapped to its REAL SportyBet
  // market name + specifier. Validated against the 2026-10-17 captured feed
  // (.tmp/fixtures/sportybet_today.json: market name → id → outcomes). This
  // block MUST precede the generic goals / first-half / both-halves branches
  // below: these engine cats carry "over under" (or "both halves") inside them
  // and used to bind the WRONG market — the full-match goals total, the
  // full-match team total, or nothing at all.
  //
  // `cq` is the normalised cat with runs of whitespace collapsed, so the " - "
  // separator becomes ONE space ("1st Half - Home O/U" → "1st half home ou").
  // `ouDir` reads the direction + line off the RAW side ("Over 0.5" →
  // {Over, "0.5"}) — raw because normalise() strips the decimal point.
  const cq = c.replace(/\s+/g, " ");
  const ouDir = (raw: string | null): { dir: "Over" | "Under"; line: string } | null => {
    const m = /^\s*(over|under)\s+(\d+(?:\.\d+)?)\s*$/i.exec(raw ?? "");
    if (!m) return null;
    return { dir: /under/i.test(m[1] ?? "") ? "Under" : "Over", line: m[2] ?? "" };
  };
  const yesSide = /^\s*yes\s*$/i.test(side ?? "");

  // (1) 1st-half goals total — "1st Half - Over/Under" (fh_o05 · ou_1h_o15 ·
  //     ou_1h_u15; id 68, specifier total=N, outcomes "Over N"/"Under N").
  if (cq === "1st half overunder") {
    const ou = ouDir(side);
    if (!ou) return null;
    return {
      sportyMarket: "1st Half - Over/Under",
      sportySelection: `${ou.dir} ${ou.line}`,
      line: parseFloat(ou.line),
      family: "half",
    };
  }

  // (2) 1st-half team totals — "1st Half - Home O/U" (tth_1h_o05, id 69) ·
  //     "1st Half - Away O/U" (tta_1h_o05, id 70).
  if (cq === "1st half home ou" || cq === "1st half away ou") {
    const ou = ouDir(side);
    if (!ou) return null;
    const who = cq.endsWith("home ou") ? "Home" : "Away";
    return {
      sportyMarket: `1st Half - ${who} O/U`,
      sportySelection: `${ou.dir} ${ou.line}`,
      line: parseFloat(ou.line),
      family: "half",
    };
  }

  // (3) full-match team totals — "Home O/U" (id 19) · "Away O/U" (id 20)
  //     (tth_o05/15/25/35, tta_*). Previously reached only the loose catalog
  //     fallback; bind by exact name here.
  if (cq === "home ou" || cq === "away ou") {
    const ou = ouDir(side);
    if (!ou) return null;
    const who = cq === "home ou" ? "Home" : "Away";
    return {
      sportyMarket: `${who} O/U`,
      sportySelection: `${ou.dir} ${ou.line}`,
      line: parseFloat(ou.line),
      family: "team_total",
    };
  }

  // (4) full-match goals total — "Over/Under" (id 18) (ou_o05/o15/o2/o25/o3/
  //     o35, ou_u15/u25/u35/u45). The cat normalises to "overunder" (no space)
  //     so the generic goals branch below never saw it — it only ever bound
  //     loosely through the catalog fallback.
  if (cq === "overunder") {
    const ou = ouDir(side);
    if (!ou) return null;
    return {
      sportyMarket: "Over/Under",
      sportySelection: `${ou.dir} ${ou.line}`,
      line: parseFloat(ou.line),
      family: "goals_ou",
    };
  }

  // (5) Both Halves Over X.5 (bh_o05 · bh_o15) — real market "Both Halves Over
  //     X.5" (id 58, total=N, outcomes Yes/No). The line rides the CAT, so it
  //     is read from the RAW cat (normalise strips the decimal point). Sits
  //     before the "both halves" branch below, which is Under-only.
  const bhOver = /^\s*both halves over (\d+(?:\.\d+)?)\s*$/i.exec(cat ?? "");
  if (bhOver) {
    const line = bhOver[1] ?? "";
    if (!yesSide) return null;
    return {
      sportyMarket: `Both Halves Over ${line}`,
      sportySelection: "Yes",
      line: parseFloat(line),
      family: "half",
      exact: { market: "Both Halves Over X.5", outcome: "Yes" },
    };
  }

  // (6) team scores in both halves — "Home To Score Both Halves" ·
  //     "Away To Score Both Halves" (wtn_both_h / wtn_both_a). Real markets
  //     "Home To Score In Both Halves" (id 56) / "Away …" (id 57).
  if (cq === "home to score both halves" || cq === "away to score both halves") {
    if (!yesSide) return null;
    const who = cq.startsWith("home") ? "Home" : "Away";
    return {
      sportyMarket: `${who} To Score In Both Halves`,
      sportySelection: "Yes",
      family: "half",
      exact: { market: `${who} To Score In Both Halves`, outcome: "Yes" },
    };
  }

  // (7) win both halves — "Home To Win Both Halves" · "Away To Win Both Halves"
  //     (wbh_h / wbh_a; ids 48 / 49). Before the "both halves" branch below.
  if (cq === "home to win both halves" || cq === "away to win both halves") {
    if (!yesSide) return null;
    const who = cq.startsWith("home") ? "Home" : "Away";
    return {
      sportyMarket: `${who} To Win Both Halves`,
      sportySelection: "Yes",
      family: "half",
    };
  }

  // (8) highest scoring half — 3-way (hsh_1h / hsh_2h / hsh_eq). Real market
  //     "Highest Scoring Half" (id 52), outcomes "1st half"/"2nd half"/"Equal".
  if (cq.startsWith("highest scoring half ")) {
    const s3 = (side ?? "").trim().toLowerCase();
    const label =
      s3 === "1st half"
        ? "1st half"
        : s3 === "2nd half"
          ? "2nd half"
          : s3 === "equal"
            ? "Equal"
            : null;
    if (!label) return null;
    return {
      sportyMarket: "Highest Scoring Half",
      sportySelection: label,
      family: "highest_scoring_half",
    };
  }

  // (9) half BTTS — "1st Half - GG/NG" · "2nd Half - GG/NG" (btts_1h / btts_2h;
  //     ids 75 / 95, outcomes Yes/No). Before the 2nd-half branch below.
  if (cq === "1st half ggng" || cq === "2nd half ggng") {
    if (!yesSide) return null;
    return {
      sportyMarket: `${cq.startsWith("1st") ? "1st" : "2nd"} Half - GG/NG`,
      sportySelection: "Yes",
      family: "half",
    };
  }

  // (10) clean sheet — "Clean Sheet - Home" · "Clean Sheet - Away" (cs_h / cs_a).
  //      Real markets "Home Team Clean Sheet" (31) / "Away …" (32).
  if (cq === "clean sheet home" || cq === "clean sheet away") {
    if (!yesSide) return null;
    const who = cq.endsWith("home") ? "Home" : "Away";
    return {
      sportyMarket: `${who} Team Clean Sheet`,
      sportySelection: "Yes",
      family: "clean_sheet",
    };
  }

  // (11) win to nil — "Win To Nil - Home" · "Win To Nil - Away" (wtn_h / wtn_a).
  //      Real markets "Home Team Win To Nil" (33) / "Away …" (34). (The engine
  //      feed label spells it "Team to Win to Nil"; the live book spells the
  //      same market "Team Win To Nil".)
  if (cq === "win to nil home" || cq === "win to nil away") {
    if (!yesSide) return null;
    const who = cq.endsWith("home") ? "Home" : "Away";
    return {
      sportyMarket: `${who} Team Win To Nil`,
      sportySelection: "Yes",
      family: "win_to_nil",
    };
  }

  // (12) count ladders — the WS9 specials (cards · offsides · fouls · shots).
  //      Their engine rows are NOT built yet (only the count pricers exist —
  //      tools/oracle_engine/specials.py), so the (cat, side) shape is keyed off
  //      the REAL feed names: cat = the market name, side = "<Over|Under> <line>".
  //      Real ids: Bookings 139 · Offsides 900396 · Fouls 900342 · Shots 900394.
  //      ("Shots on Target Over/Under", id 900393, keeps its own branch below,
  //      which now takes the Under direction too.)
  const countMarket =
    cq === "bookings overunder" || cq === "cards overunder"
      ? "Bookings - Over/Under"
      : cq === "offsides overunder"
        ? "Offsides Over/Under"
        : cq === "fouls overunder"
          ? "Fouls Over/Under"
          : cq === "shots overunder"
            ? "Shots Over/Under"
            : null;
  if (countMarket) {
    const ou = ouDir(side);
    if (!ou) return null;
    const family: MarketFamily =
      countMarket === "Bookings - Over/Under"
        ? "cards"
        : countMarket === "Shots Over/Under"
          ? "shots"
          : "specials";
    return {
      sportyMarket: countMarket,
      sportySelection: `${ou.dir} ${ou.line}`,
      line: parseFloat(ou.line),
      family,
    };
  }

  // ── Total Corners [2026-09-07 — P1.5] ────────────────────────────────────
  // MUST precede the generic goals/total branches: normalised cat "total
  // corners" contains "total" and would otherwise misroute into the
  // match-total market — booking goals, not corners (wrong-market bind).
  // [2026-10-18.1 — WS9] Overs AND unders: the corner Unders (cor_t_u / cor_h_u
  // / cor_a_u) are shadow markets now, so the direction is read off the side.
  // [2026-10-09] Also the slate's "Corners - Over/Under N" / "Corners …" label
  // (match-total corners, market 166). Corner half / handicap / 1X2 / range /
  // odd-even / team markets never take this branch (wrong-market bind guard).
  // [2026-10-12 — Corners Only slip] Team corners: the real markets are "Home Team
  // Total Corners" / "Away Team Total Corners" (ids 900300 / 900301, specifier
  // total=N, outcomes "Over N"/"Under N" - read from the 2026-10-09 and today's
  // sidecars). Checked inside the ONE corner gate below: the name contains
  // "total corners" and used to fall into the match-total branch (a team-corner
  // pick booked as match corners). Only an exact "(Home|Away) Team [Total]
  // Corners" name or an exact match-total name, with an "Over N"/"Under N"
  // outcome, binds.
  // Every other corner label (1st-half, handicap, range, odd/even, 1X2, exact)
  // returns null here - it must never fall through to a goals market
  // (they used to: "Corner Handicap" mapped to the goals Asian handicap).
  if (/corner/i.test(cat ?? "")) {
    // [2026-10-18.1 — WS9] Corner UNDERS ship too now (cor_t_u / cor_h_u /
    // cor_a_u), so the direction is no longer Over-only. Only the two count
    // shapes below qualify; every other corner label (1st-half, handicap,
    // range, odd/even, 1X2, exact, team-range) is still refused — never
    // re-routed to a goals market (a wrong-market bind).
    const dirM = /^\s*(over|under)\s+\d+(?:\.\d+)?\s*$/i.exec(side ?? "");
    const line = dirM ? lineFrom(side) : null;
    if (!dirM || !line) return null;
    const dir = (dirM[1] ?? "").toLowerCase() === "under" ? "Under" : "Over";
    const team = /^\s*(home|away)\s+team\s+(?:total\s+)?corners\s*$/i.exec(cat ?? "");
    if (team) {
      const who = (team[1] ?? "").toLowerCase() === "home" ? "Home" : "Away";
      return {
        sportyMarket: `${who} Team Total Corners`,
        sportySelection: `${dir} ${line}`,
        line: parseFloat(line),
        family: "corners",
      };
    }
    const matchTotal =
      /^\s*(?:total\s+corners|corners(?:\s*-\s*over\/under(?:\s+\d+(?:\.\d+)?)?)?)\s*$/i.test(
        cat ?? ""
      );
    if (!matchTotal) return null;
    return {
      sportyMarket: "Corners Over/Under",
      sportySelection: `${dir} ${line}`,
      line: parseFloat(line),
      family: "corners",
    };
  }

  // ── Shots on Target [2026-09-07 — B6] ───────────────────────────────────
  // Same defensive placement as Total Corners (before the generic goals
  // branches). [2026-10-18.1 — WS9] Overs AND unders: the Under direction
  // (sot_ou) is a shadow market now, so direction is read off the raw side.
  if (c.includes("shots on target")) {
    const line = lineFrom(side);
    const dm = /^\s*(over|under)\s+\d/i.exec(side ?? "");
    if (dm && line) {
      const dir = /under/i.test(dm[1] ?? "") ? "Under" : "Over";
      return {
        sportyMarket: "Shots on Target Over/Under",
        sportySelection: `${dir} ${line}`,
        line: parseFloat(line),
        family: "shots",
      };
    }
    return null;
  }

  // ── Excluded Goals / 1X2 - 1UP / Next Goal [2026-11-02 owner directive] ───
  // Only the outcomes the engine emits are mapped; everything else is refused
  // (null), never re-routed. MUST precede the plain 1X2 branch below, whose
  // c.includes("1x2") test would otherwise swallow "1X2 - 1UP".
  // Excluded Goals (450004, no specifier): outcomes "0" / "1" only ("2".."5+" unused).
  if (c === "excluded goals") {
    const eg = (side ?? "").trim();
    if (eg !== "0" && eg !== "1") return null;
    return {
      sportyMarket: "Excluded Goals",
      sportySelection: eg,
      family: "exact_goals",
      exact: { market: "Excluded Goals", outcome: eg },
    };
  }
  // 1X2 - 1UP (60200, no specifier): Home / Away only (Draw settlement not certain).
  if (/^1x2\s+1up$/.test(c)) {
    const w = s === "home" ? "Home" : s === "away" ? "Away" : null;
    if (!w) return null;
    return {
      sportyMarket: "1X2 - 1UP",
      sportySelection: w,
      family: "match_result",
      exact: { market: "1X2 - 1UP", outcome: w },
    };
  }
  // First Goal = Next Goal with specifier goalnr=1 (8): Home / Away only.
  if (c === "next goal" || c === "first goal") {
    const w = s === "home" ? "Home" : s === "away" ? "Away" : null;
    if (!w) return null;
    return {
      sportyMarket: "Next Goal",
      sportySelection: w,
      family: "exotic",
      exact: { market: "Next Goal", outcome: w, specifier: "goalnr=1" },
    };
  }

  // ── Goal Bounds [2026-09-08 — owner allowed-markets] ─────────────────────
  // Team-goals bands: "Goal Bounds - Away 1-3" → SportyBet "Goal Bounds"
  // block, outcome "Away 1-3+". Placed before the generic goals branches;
  // the strict resolver refuses a wrong bind fail-closed.
  if (c.includes("goal bounds")) {
    const sm = (side ?? "").match(/(home|away)\s+(\d+)\s*-\s*(\d+)/i);
    if (sm) {
      const sideWord = `${sm[1]?.[0]?.toUpperCase()}${sm[1]?.slice(1).toLowerCase()}`;
      return {
        sportyMarket: "Goal Bounds",
        sportySelection: `${sideWord} ${sm[2]}-${sm[3]}+`,
        line: Number(sm[3]),
        family: "multigoals", // SportyBet's family for goals-band markets (0-1/2-3/1-3+…)
        // [2026-10-03] Real API market is "Goal Bounds - Home|Away" (450002/
        // 450003) with a bare band outcome ("1-3+"/"1-2"); "Goal Bounds"
        // alone (450001) is the match-TOTAL bands and must never bind.
        exact: {
          market: `Goal Bounds - ${sideWord}`,
          band: { lo: Number(sm[2]), hi: Number(sm[3]) },
        },
      };
    }
    // [2026-10-09] Match-TOTAL band ("3-5+" = 3 or more goals, "2-5+"): the real
    // API market is plain "Goal Bounds" (450001); team bands never reach here.
    const fm = (side ?? "").trim().match(/^(\d+)\s*-\s*(\d+)\s*\+?$/);
    if (fm) {
      return {
        sportyMarket: "Goal Bounds",
        sportySelection: `${fm[1]}-${fm[2]}+`,
        line: Number(fm[2]),
        family: "multigoals",
        exact: { market: "Goal Bounds", band: { lo: Number(fm[1]), hi: Number(fm[2]) } },
      };
    }
    return null;
  }

  // ── Both Halves Under 1.5 [2026-09-08 — owner allowed-markets] ───────────
  // Only the NO leg ships (goals-side: at least one half with 2+ goals); a
  // Yes/under label here is refused, not re-routed.
  if (c.includes("both halves")) {
    if (/\bno\b/i.test(s))
      return {
        sportyMarket: "Both Halves Under 1.5",
        sportySelection: "No",
        family: "half",
        // [2026-10-09] Real API market is "Both Halves Under X.5" (59) with a
        // total=1.5 specifier and Yes/No outcomes.
        line: 1.5,
        exact: { market: "Both Halves Under X.5", outcome: "No" },
      };
    return null;
  }

  // ── Count-market refusal guard [2026-10-18 audit] ─────────────────────────
  // Bookings / cards / offsides / fouls / shots labels that were not bound
  // exactly above (count ladders, Shots on Target, corners) must NEVER fall
  // through to the match 1X2 or goals Over/Under branches below: "Bookings 1X2"
  // would book the match result and "1st Half - Total Bookings" would book goals.
  if (/\b(bookings?|cards?|offsides?|fouls?|shots?)\b/.test(c)) return null;

  // ── 1x2 / Match Result ───────────────────────────────────────────────────
  if (
    !c.includes("2nd half") &&
    (c.includes("1x2") || c.includes("match result") || c.includes("full time result"))
  ) {
    if (s.includes("home") || s.includes("1"))
      return { sportyMarket: "1X2", sportySelection: "Home", family: "match_result" };
    if (s.includes("draw") || s === "x")
      return { sportyMarket: "1X2", sportySelection: "Draw", family: "match_result" };
    if (s.includes("away") || s.includes("2"))
      return { sportyMarket: "1X2", sportySelection: "Away", family: "match_result" };
  }

  // ── Team Total (e.g. "Home Total Over 0.5", engine unified "Home Over 1.5")
  // ──────────────────
  // Must precede the generic goals/total branch below — cat "team total"
  // contains "total" and would otherwise misroute to the match-total market.
  // [2026-09-19 — team-total misroute fix, dry-run revealed] The engine emits
  // team-total rows as BARE unified labels ("Home Over 1.5"/"Away Over 1.5",
  // side:null) — after splitUnifiedLabel strips the "Home"/"Away" prefix the
  // SIDE ONLY CARRIES "Over 1.5", so the branch's old `s.includes("home")`
  // gate saw nothing and the row fell through to the match Over/Under market
  // — a WRONG-MARKET bind at the engine's team price (today: 5/37 legs killed
  // by the odds-mismatch sanity gate instead). Resolve the side from the cat
  // (which still carries it) as well as the side.
  if (c.includes("team total") || c.includes("home over") || c.includes("away over")) {
    const line = lineFrom(side);
    if (line && (s.includes("over") || s.includes("under"))) {
      const dir = s.includes("under") ? "Under" : "Over";
      const isHome = s.includes("home") || c.includes("home") || c.includes("team home");
      const isAway = s.includes("away") || c.includes("away") || c.includes("team away");
      if (isHome && !isAway)
        return {
          sportyMarket: "Home Team Total",
          sportySelection: `${dir} ${line}`,
          line: parseFloat(line),
          family: "team_total",
        };
      if (isAway && !isHome)
        return {
          sportyMarket: "Away Team Total",
          sportySelection: `${dir} ${line}`,
          line: parseFloat(line),
          family: "team_total",
        };
    }
  }

  // ── Asian 2 Goals (e.g. "Asian Over 2 Goals" / "Asian Under 2 Goals") ────
  // Must precede both the generic Goals Over/Under branch below (cat "Asian 2
  // Goals" contains "goal" and would otherwise be misrouted to the match-total
  // market) and the Asian Handicap branch (which only recognises home/away
  // sides and would silently drop this market).
  // NOTE: sportyMarket/sportySelection labels are best-effort, unverified live
  // against sportybet.com — confirm against the actual market tab text before
  // relying on this in production (see apps/booking/test/marketMap.test.ts).
  if (c.includes("asian") && c.includes("goal")) {
    const line = lineFrom(side);
    if (line && s.includes("over"))
      return {
        sportyMarket: "Asian Total Goals",
        sportySelection: `Over ${line}`,
        line: parseFloat(line),
      };
    if (line && s.includes("under"))
      return {
        sportyMarket: "Asian Total Goals",
        sportySelection: `Under ${line}`,
        line: parseFloat(line),
      };
  }

  // ── 2nd Half markets [2026-09-09 Phase C — live-verified] ─────────────────
  // Must precede the generic Goals Over/Under branch below: normalised
  // "2nd Half Over/Under" contains "over under" and would be misrouted to the
  // match-total market. Headers/labels live-verified (sr:match:72221252).
  if (c.includes("2nd half")) {
    if (c.includes("double chance") || c.includes("dc")) {
      if (s.includes("1x") || (s.includes("home") && s.includes("draw")))
        return {
          sportyMarket: "2nd Half - Double Chance",
          sportySelection: "Home or Draw",
          family: "half",
        };
      if (s.includes("x2") || (s.includes("draw") && s.includes("away")))
        return {
          sportyMarket: "2nd Half - Double Chance",
          sportySelection: "Draw or Away",
          family: "half",
        };
      if (s.includes("12") || (s.includes("home") && s.includes("away")))
        return {
          sportyMarket: "2nd Half - Double Chance",
          sportySelection: "Home or Away",
          family: "half",
        };
    }
    // [2026-10-09] These fell through to the FULL-TIME markets (a 2nd Half DNB
    // leg booked as FT Draw No Bet). Bind the 2nd-half markets by exact name.
    if (c.includes("draw no bet") || c.includes("dnb")) {
      if (s.includes("home") || s.includes("away"))
        return {
          sportyMarket: "2nd Half - Draw No Bet",
          sportySelection: s.includes("home") ? "Home" : "Away",
          family: "half",
        };
    }
    if (c.includes("1x2") || c.includes("result")) {
      const pick =
        s.includes("draw") || s === "x"
          ? "Draw"
          : s.includes("home")
            ? "Home"
            : s.includes("away")
              ? "Away"
              : null;
      if (pick) return { sportyMarket: "2nd Half - 1X2", sportySelection: pick, family: "half" };
    }
    const shLine = lineFrom(side);
    if (shLine && (s.includes("over") || s.includes("under"))) {
      const dir = s.includes("under") ? "Under" : "Over";
      return {
        sportyMarket: "2nd Half - Over/Under",
        sportySelection: `${dir} ${shLine}`,
        line: parseFloat(shLine),
        family: "half",
        // [2026-10-18.1 — WS9] The real feed market is "2nd Half - Total"
        // (id 90, specifier total=N, outcomes "Over N"/"Under N"); "2nd Half -
        // Over/Under" is the internal / rendered-detail-page header only.
        exact: { market: "2nd Half - Total" },
      };
    }
  }

  // ── Goals Over/Under ─────────────────────────────────────────────────────
  if (c.includes("goal") || c.includes("o/u") || c.includes("over under") || c.includes("total")) {
    const line = lineFrom(side);
    if (line) {
      if (s.includes("over") || s.startsWith("o"))
        return {
          sportyMarket: "Over/Under",
          sportySelection: `Over ${line}`,
          line: parseFloat(line),
          family: "goals_ou",
        };
      if (s.includes("under") || s.startsWith("u"))
        return {
          sportyMarket: "Over/Under",
          sportySelection: `Under ${line}`,
          line: parseFloat(line),
          family: "goals_ou",
        };
    }
  }

  // ── Both Teams to Score ───────────────────────────────────────────────────
  if (c.includes("btts") || c.includes("both teams") || c.includes("gg")) {
    if (s.includes("yes") || s.includes("gg"))
      return { sportyMarket: "Both Teams to Score", sportySelection: "Yes", family: "btts" };
    if (s.includes("no") || s.includes("ng"))
      return { sportyMarket: "Both Teams to Score", sportySelection: "No", family: "btts" };
  }

  // ── Asian Handicap ────────────────────────────────────────────────────────
  if (c.includes("asian") || c.includes("handicap") || c.includes("ah")) {
    // [2026-11-23 issue 3] A 3-way handicap label ("Home (1:0)", hcp=1:0) is a
    // goal head start, not an Asian line: never turn it into a signed AH bind.
    // Unbookable by label; the exact book_as path binds it.
    if (/\d+\s*:\s*\d+/.test(`${cat} ${side ?? ""}`)) return null;
    // [2026-09-06 rawOutcome-fix hardening] The line MUST come from the RAW
    // side (lineFrom preserves the decimal point) like the team-total/goals
    // branches already do — the old code regex'd normalise(side), so
    // "Away +1.5" → s "away 15" → line 15 (not 1.5), producing a selection
    // that could never bind. This is exactly what made the late-listing AH
    // legs fail intermittently.
    // [2026-09-09 Phase C] lineFrom() still drops the SIGN — the engine emits
    // signed AH lines ("AH Away +1.0" AND "AH Home +0.5"; a home-side line may
    // be negative), and dropping the sign silently flipped a "Home -0.5" pick
    // into a "Home 0.5" bind (wrong line, wrong market). Preserve it.
    const line = side?.match(/(-?\d+(?:\.\d+)?)/)?.[1] ?? "0";
    if (s.includes("home") || s.includes("ah home"))
      return {
        sportyMarket: "Asian Handicap",
        sportySelection: `Home ${line}`,
        line: parseFloat(line),
        family: "asian_handicap",
      };
    if (s.includes("away") || s.includes("ah away"))
      return {
        sportyMarket: "Asian Handicap",
        sportySelection: `Away ${line}`,
        line: parseFloat(line),
        family: "asian_handicap",
      };
  }

  // ── Double Chance ─────────────────────────────────────────────────────────
  // [2026-09-19 — DC bookability fix, live-verified] The factsCenter event API
  // carries WORD outcomes ("Home or Draw"/"Draw or Away"/"Home or Away") —
  // the compact codes ("1X"/"X2"/"12") never appear in any outcome desc, so a
  // code-shaped sportySelection can NEVER reach resolveSelection's exact-match
  // direction gate (no_outcome on every DC leg, owner-reported as "Oracle
  // cannot book DC 12"). Emit the spoken labels here on the API path — the
  // Playwright page targets already translate codes→words at THEIR boundary
  // (resolvePageTarget), so nothing downstream is affected.
  if (c.includes("double chance") || c.includes("dc")) {
    if (s.includes("1x") || (s.includes("home") && s.includes("draw")))
      return {
        sportyMarket: "Double Chance",
        sportySelection: "Home or Draw",
        family: "double_chance",
      };
    if (s.includes("x2") || (s.includes("away") && s.includes("draw")))
      return {
        sportyMarket: "Double Chance",
        sportySelection: "Draw or Away",
        family: "double_chance",
      };
    if (s.includes("12") || (s.includes("home") && s.includes("away")))
      return {
        sportyMarket: "Double Chance",
        sportySelection: "Home or Away",
        family: "double_chance",
      };
  }

  // ── Draw No Bet ───────────────────────────────────────────────────────────
  if (c.includes("draw no bet") || c.includes("dnb")) {
    if (s.includes("home"))
      return { sportyMarket: "Draw No Bet", sportySelection: "Home", family: "dnb" };
    if (s.includes("away"))
      return { sportyMarket: "Draw No Bet", sportySelection: "Away", family: "dnb" };
  }

  // ── Win Either Half (e.g. "Win Either Half (H)" / "Win Either Half (A)") ──
  // NOTE: label unverified live — see Asian 2 Goals note above.
  if (c.includes("win either half")) {
    // normalise() strips parens, so "Win Either Half (H)" → "win either half h"
    // [2026-10-03] Engine labels are "Home Win Either Half"/"Away Win Either
    // Half" (cat prefix, side null) — those previously fell through to null.
    // The real API markets are "Home Team to Win Either Half" (50) / "Away
    // Team to Win Either Half" (51), outcomes Yes/No → `exact` binds those.
    const home = s.endsWith(" h") || s.includes("home") || /^home\b/.test(c);
    const away = s.endsWith(" a") || s.includes("away") || /^away\b/.test(c);
    if (home && !away)
      return {
        sportyMarket: "Win Either Half",
        sportySelection: "Home",
        family: "half",
        exact: { market: "Home Team to Win Either Half", outcome: "Yes" },
      };
    if (away && !home)
      return {
        sportyMarket: "Win Either Half",
        sportySelection: "Away",
        family: "half",
        exact: { market: "Away Team to Win Either Half", outcome: "Yes" },
      };
  }

  // ── First Half (e.g. "FH Under 1.5 Goals" / "FH Draw") ───────────────────
  // [2026-09-12 — no_market_header fix, live-verified on the 09-12 card: every
  // "FH Over 0.5" leg failed with no_market_header] The live SportyBet headers
  // for this family are "1st Half - Over/Under" (goals ladder, specifier
  // total=X, outcomes "Over 0.5"/"Under 0.5") and "1st Half - 1X2" (result).
  // The OLD strings ("1st Half Goals"/"1st Half Result") never appear on the
  // event API, so the strict anchored matcher could never bind → the strict
  // header rule correctly refused a wrong bind, but the map was wrong. Family
  // stays "half".
  if (c.includes("first half")) {
    if (s.includes("draw"))
      return { sportyMarket: "1st Half - 1X2", sportySelection: "X", family: "half" };
    const line = lineFrom(side);
    if (line && (s.includes("over") || s.includes("under"))) {
      const dir = s.includes("under") ? "Under" : "Over";
      return {
        sportyMarket: "1st Half - Over/Under",
        sportySelection: `${dir} ${line}`,
        line: parseFloat(line),
        family: "half",
      };
    }
  }

  // [PR-15] Catalog fallback: none of the ~10 hand-rolled families above
  // matched. MARKET_CATALOG (@oracle/engine, tools/build_market_catalog.py)
  // is the canonical index of every SportyBet market ORACLE has actually
  // observed live — id, real modal display name, and every distinct outcome
  // description seen for it — across all 25 MarketFamily values, not just the
  // ~10 this file hand-maps. Before giving up, look the raw (cat, side) up
  // there: if `cat` matches a catalogued market's real name and `side`
  // matches one of its observed outcome strings verbatim, use those directly
  // as sportyMarket/sportySelection. This is real, scraped SportyBet UI text
  // (not a guess), so it's safe to hand to resolveSelection's live fuzzy
  // match (apps/booking/src/index.ts) even for a family this file has never
  // special-cased — that's what "closes the unmatched gap by construction"
  // means here. It does NOT help page.ts's Playwright DOM path (resolvePageTarget
  // below only has switch-case branches for the families already hand-mapped
  // above) — a brand-new family still needs its own hand-verified DOM
  // selectors there; this only widens the API-based booking path.
  return catalogFallback(cat, side);
}

/** cat -> MarketFamily, keyed off the SAME FAMILY_LABEL table @oracle/engine
 *  itself uses as "the real value space of PickRef.market/EVMarket.market" —
 *  ORACLE's own cat values ARE these exact display labels for any market its
 *  engine produced. Built once at module load, not per call. */
const FAMILY_BY_LABEL: ReadonlyMap<string, MarketFamily> = new Map(
  (Object.entries(FAMILY_LABEL) as Array<[MarketFamily, string]>).map(([family, label]) => [
    normalise(label),
    family,
  ])
);

/** Review fix (PR-15 follow-up): the original version fuzzy-matched `cat`
 *  against every catalog entry's `name` by substring containment — unsafe,
 *  since many real catalog names contain each other (e.g. "Half" alone
 *  substring-contains into 100+ unrelated entries like "Halftime/fulltime
 *  correct score", and `Array.find` has no exact-match priority, so the
 *  FIRST array-position collision wins regardless of relevance). Family-first
 *  narrows to only the entries actually classified under the SAME
 *  MarketFamily as `cat` before ever comparing names/outcomes, eliminating
 *  cross-family collisions by construction. Only falls back to the looser
 *  substring-name search when `cat` isn't one of ORACLE's own known
 *  FamilyLabel strings at all (an already-unusual input). */
function catalogFallback(cat: string, side: string | null): MarketMapping | null {
  if (!side) return null;
  const normCat = normalise(cat);
  const sideTrimmed = side.trim().toLowerCase();
  const findOutcome = (entry: (typeof MARKET_CATALOG)[number]): MarketMapping | null => {
    const matchedOutcome = entry.outcomes.find((o) => o.trim().toLowerCase() === sideTrimmed);
    if (!matchedOutcome) return null;
    // Best-effort trailing-line extraction ("Over 1.5" -> 1.5, "Home (-0.5)"
    // -> -0.5). Most catalog outcomes (Yes/No, Odd/Even, Home/Draw/Away) have
    // no trailing digit and correctly come back line-free.
    const lineMatch = matchedOutcome.trim().match(/([+-]?\d+(?:\.\d+)?)\s*\)?\s*$/);
    const line = lineMatch?.[1] !== undefined ? parseFloat(lineMatch[1]) : undefined;
    return {
      sportyMarket: entry.name,
      sportySelection: matchedOutcome,
      family: entry.family,
      loose: true,
      ...(line !== undefined ? { line } : {}),
    };
  };

  const family = FAMILY_BY_LABEL.get(normCat);
  if (family) {
    for (const entry of MARKET_CATALOG) {
      if (entry.family !== family) continue;
      const mapped = findOutcome(entry);
      if (mapped) return mapped;
    }
    return null; // known family, but no catalogued entry has this exact outcome
  }

  // cat isn't a recognised FamilyLabel — last-resort loose name match.
  for (const entry of MARKET_CATALOG) {
    const normName = normalise(entry.name);
    if (normName !== normCat && !normCat.includes(normName) && !normName.includes(normCat)) {
      continue;
    }
    const mapped = findOutcome(entry);
    if (mapped) return mapped;
  }
  return null;
}

/** How to find a market's outcome on the SportyBet fixture detail page.
 *  Bridges `MarketMapping` (ORACLE's internal convention, exercised by
 *  marketMap.test.ts) to the page's real header text and selection labels —
 *  several diverge from the internal sportyMarket/sportySelection strings
 *  (e.g. "Both Teams to Score" → "GG/NG"), so the translation happens here,
 *  at the page.ts boundary, rather than by changing mapMarket()'s output. */
export interface PageTarget {
  /** Returns true if a detail-page block's header text is this market. */
  headerMatches: (headerText: string) => boolean;
  /** Returns true if an outcome's first .m-table-cell-item label is the target selection. */
  labelMatches: (labelText: string) => boolean;
  /** Optional: when a market repeats across multiple same-header blocks (lines),
   *  filter to the block containing this specific line. */
  lineFilter?: (blockText: string) => boolean;
}

const exact = (want: string) => (text: string) => text.trim() === want;

/** Resolve a MarketMapping + pick into real page header/selection predicates.
 *  Returns null when the market has no confirmed live mapping (see Asian Total
 *  Goals note below) — callers must treat that as "leg cannot be booked", not retry. */
export function resolvePageTarget(
  mapping: MarketMapping,
  pick: { home: string; away: string }
): PageTarget | null {
  const { sportyMarket, sportySelection } = mapping;
  const sel = sportySelection.toLowerCase();

  switch (sportyMarket) {
    case "1X2": {
      // Detail-page 1X2 block (decoys "1X2 - 1UP"/"1X2 - 2UP"/"1X2 - Never Down"
      // share the prefix, so match the header exactly). The 1UP block is booked
      // only via its own "1X2 - 1UP" case below (2026-11-02 owner directive).
      // [2026-10-09] API path now carries the spoken labels (Home/Draw/Away),
      // matching the DC fix; the page may still render the compact 1/X/2.
      const compact = { home: "1", draw: "X", away: "2" }[sel] ?? sportySelection;
      return {
        headerMatches: exact("1X2"),
        labelMatches: (t) => t.trim() === sportySelection || t.trim() === compact,
      };
    }

    case "Over/Under": {
      // sportySelection is "Over {line}" / "Under {line}" — the header
      // "Over/Under" repeats per line, so the caller must scan all matching
      // blocks for the one with this label. [2026-09-09 Phase C] Integer lines
      // render on the page WITHOUT ".0" ("Over 3", not "Over 3.0" — the exact
      // match made "Over 3.0 Goals" legs fail no_outcome), so compare the line
      // NUMERICALLY and the direction case-insensitively.
      const om = sportySelection.match(/^(Over|Under)\s+(\d+(?:\.\d+)?)$/i);
      if (!om) return { headerMatches: exact("Over/Under"), labelMatches: exact(sportySelection) };
      const line = parseFloat(om[2] ?? "0");
      const dir = (om[1] ?? "").toLowerCase();
      return {
        headerMatches: exact("Over/Under"),
        labelMatches: (labelText) => {
          const lm = labelText.match(/^(Over|Under)\s+(\d+(?:\.\d+)?)$/i);
          return (
            !!lm &&
            (lm[1] ?? "").toLowerCase() === dir &&
            Math.abs(parseFloat(lm[2] ?? "0") - line) < 1e-6
          );
        },
      };
    }

    case "Both Teams to Score":
      // Real header is "GG/NG", not "Both Teams to Score" (decoy: "GG/NG 2+").
      return { headerMatches: exact("GG/NG"), labelMatches: exact(sportySelection) };

    case "Asian Handicap": {
      // sportySelection is "Home {signedLine}" / "Away {signedLine}". The header
      // embeds the HOME-relative signed line (e.g. "Asian Handicap -0.5" pairs
      // "Home (-0.5)" with "Away (+0.5)"); an Away-side pick's line is mirrored
      // (negated) to find the matching header.
      const m = sportySelection.match(/^(Home|Away)\s+([+-]?\d+(?:\.\d+)?)/i);
      if (!m) return null;
      const side = (m[1] ?? "").toLowerCase();
      const lineNum = parseFloat(m[2] ?? "0");
      const homeLine = side === "home" ? lineNum : -lineNum;
      // [2026-09-09 Phase C] Numeric header match, not byte-exact: the page
      // renders integer lines as "-1"/"1" (no ".0" — live-verified:
      // "Asian Handicap -1" pairs "Home (-1.0)"/"Away (+1.0)"), and any
      // formatting drift (unicode minus, stray spaces) made the old
      // exact("Asian Handicap ${homeLine}") fail no_market_header on ~20 legs
      // of the 2026-09-08 card. Compare the parsed header line to homeLine.
      return {
        headerMatches: (headerText) => {
          const hm = headerText.match(/^Asian\s+Handicap\s+([+\-−–]?\d+(?:\.\d+)?)\s*$/i);
          if (!hm) return false;
          const v = parseFloat((hm[1] ?? "0").replace(/[−–]/g, "-"));
          return Math.abs(v - homeLine) < 1e-6;
        },
        // Cell label is "Home (-0.5)" / "Away (+0.5)" — match by side + numeric line,
        // tolerant of the page's fixed one-decimal formatting (e.g. "(-1.0)" vs "-1").
        labelMatches: (labelText) => {
          const lm = labelText.match(/^(Home|Away)\s*\(([+\-−–]?\d+(?:\.\d+)?)\)/i);
          if (!lm) return false;
          const lSide = (lm[1] ?? "").toLowerCase();
          const lLine = parseFloat((lm[2] ?? "0").replace(/[−–]/g, "-"));
          return lSide === side && Math.abs(lLine - lineNum) < 1e-6;
        },
      };
    }

    case "Home Team Total":
    case "Away Team Total": {
      // Real header is "{ActualTeamName} Over/Under" — built dynamically from the
      // pick's own team name (fuzzy, since ORACLE's name may not byte-match
      // SportyBet's), not the literal "Home Team Total"/"Away Team Total".
      const teamName = sportyMarket === "Home Team Total" ? pick.home : pick.away;
      const teamWords = normalise(teamName)
        .split(" ")
        .filter((w) => w.length > 2);
      return {
        headerMatches: (headerText) => {
          if (!/ Over\/Under$/.test(headerText.trim())) return false;
          const headerNorm = normalise(headerText.replace(/Over\/Under$/, ""));
          return teamWords.length > 0 && teamWords.some((w) => headerNorm.includes(w));
        },
        labelMatches: exact(sportySelection),
      };
    }

    case "Double Chance": {
      // Real labels are NOT "1X"/"X2"/"12" — translate to the page's actual text.
      const labelBySelection: Record<string, string> = {
        "1x": "Home or Draw",
        x2: "Draw or Away",
        "12": "Home or Away",
      };
      const realLabel = labelBySelection[sel];
      if (!realLabel) return null;
      // Decoy "Double Chance - 1UP" shares the prefix — match header exactly.
      return { headerMatches: exact("Double Chance"), labelMatches: exact(realLabel) };
    }

    case "2nd Half - Double Chance": {
      // [2026-09-09 Phase C — live-verified] Header "2nd Half - Double Chance",
      // outcomes "Home or Draw"/"Home or Away"/"Draw or Away" (same label set
      // as the full-match Double Chance blocks).
      const labelBySelection: Record<string, string> = {
        "1x": "Home or Draw",
        x2: "Draw or Away",
        "12": "Home or Away",
        "home or draw": "Home or Draw",
        "draw or away": "Draw or Away",
        "home or away": "Home or Away",
      };
      const realLabel = labelBySelection[sel];
      if (!realLabel) return null;
      return {
        headerMatches: exact("2nd Half - Double Chance"),
        labelMatches: exact(realLabel),
      };
    }

    case "2nd Half - Over/Under": {
      // [2026-09-09 Phase C — live-verified] Header "2nd Half - Over/Under"
      // repeats per line; integer lines render as "Over 1"/"Under 3" (no ".0").
      const om = sportySelection.match(/^(Over|Under)\s+(\d+(?:\.\d+)?)$/i);
      if (!om) return null;
      const line = parseFloat(om[2] ?? "0");
      const dir = (om[1] ?? "").toLowerCase();
      return {
        headerMatches: exact("2nd Half - Over/Under"),
        labelMatches: (labelText) => {
          const lm = labelText.match(/^(Over|Under)\s+(\d+(?:\.\d+)?)$/i);
          return (
            !!lm &&
            (lm[1] ?? "").toLowerCase() === dir &&
            Math.abs(parseFloat(lm[2] ?? "0") - line) < 1e-6
          );
        },
      };
    }

    case "Draw No Bet":
      // Decoys "1st Half - Draw No Bet"/"2nd Half - Draw No Bet" are full separate
      // strings, not substrings of "Draw No Bet" — exact match is safe.
      return { headerMatches: exact("Draw No Bet"), labelMatches: exact(sportySelection) };

    case "Win Either Half": {
      // Two separate blocks (one per team), each with Yes/No — not one block with
      // Home/Away outcomes as the internal mapping's "Home"/"Away" selection implies.
      const header =
        sel === "home" ? "Home Team to Win Either Half" : "Away Team to Win Either Half";
      return { headerMatches: exact(header), labelMatches: exact("Yes") };
    }

    case "1st Half Result":
      // Follows the confirmed "1st Half - {market}" prefix pattern; outcomes are
      // presumably Home/Draw/Away like match 1X2 (not independently re-probed).
      return { headerMatches: exact("1st Half - 1X2"), labelMatches: exact(sportySelection) };

    case "1st Half Goals": // [2026-09-09 Phase C] Same integer-line tolerance as the match-total
      // Over/Under case — the live detail page renders "Over 1"/"Under 3"
      // (no ".0") across the half blocks too (live-verified, sr:match:72221252).
      {
        const om = sportySelection.match(/^(Over|Under)\s+(\d+(?:\.\d+)?)$/i);
        if (!om) return null;
        const line = parseFloat(om[2] ?? "0");
        const dir = (om[1] ?? "").toLowerCase();
        return {
          headerMatches: exact("1st Half - Over/Under"),
          labelMatches: (labelText) => {
            const lm = labelText.match(/^(Over|Under)\s+(\d+(?:\.\d+)?)$/i);
            return (
              !!lm &&
              (lm[1] ?? "").toLowerCase() === dir &&
              Math.abs(parseFloat(lm[2] ?? "0") - line) < 1e-6
            );
          },
        };
      }

    case "Corners Over/Under": {
      // [2026-09-07 — P1.5] Header NOT yet live-verified on a rendered detail
      // page: the mapping is built from the catalogue scraper's observed
      // SportyBet structure ("Corners - Over/Under", specifier total=X.5,
      // outcomes "Over X.5"/"Under X.5" — the line rides the OUTCOME desc).
      // Tolerant header match on any corners Over/Under block; the outcome
      // label carries the line, and lineFilter disambiguates repeated blocks.
      const lineTxt =
        mapping.line != null && Number.isFinite(mapping.line) ? mapping.line.toFixed(1) : null;
      return {
        headerMatches: (headerText) =>
          /corner/i.test(headerText) && /over\s*\/\s*under/i.test(headerText),
        labelMatches: exact(sportySelection),
        lineFilter: lineTxt ? (blockText) => blockText.includes(lineTxt) : undefined,
      };
    }

    case "Home Team Total Corners":
    case "Away Team Total Corners": {
      // [2026-10-12 — Corners Only slip] Real market names (sidecar-verified;
      // not yet re-probed on a rendered detail page). The header is matched
      // EXACTLY so "1st Half - Home Total Corners" and the team corner range
      // can never take it; the outcome label carries the line and lineFilter
      // picks the right total= block.
      const lineTxt =
        mapping.line != null && Number.isFinite(mapping.line) ? mapping.line.toFixed(1) : null;
      return {
        headerMatches: exact(sportyMarket),
        labelMatches: exact(sportySelection),
        lineFilter: lineTxt ? (blockText) => blockText.includes(lineTxt) : undefined,
      };
    }

    case "Shots on Target Over/Under": {
      // [2026-09-07 — B6] Header NOT yet live-verified on a rendered detail
      // page (same basis as Corners Over/Under: catalogue scraper's observed
      // SportyBet structure, catalog id 900393). Tolerant header match on any
      // shots Over/Under block; the outcome label carries the line, and
      // lineFilter disambiguates repeated blocks.
      const lineTxt =
        mapping.line != null && Number.isFinite(mapping.line) ? mapping.line.toFixed(1) : null;
      return {
        headerMatches: (headerText) =>
          /shots?\s+on\s+target/i.test(headerText) && /over\s*\/\s*under/i.test(headerText),
        labelMatches: exact(sportySelection),
        lineFilter: lineTxt ? (blockText) => blockText.includes(lineTxt) : undefined,
      };
    }

    // [2026-11-02 owner directive] DOM labels for these three are NOT live-verified
    // (the API/bookAs path is). Header EXACT match so "1X2" / "1X2 - 2UP" / "Next
    // Goal 2"-style decoys never bind.
    case "Excluded Goals":
      return { headerMatches: exact("Excluded Goals"), labelMatches: exact(sportySelection) };

    case "1X2 - 1UP":
      return { headerMatches: exact("1X2 - 1UP"), labelMatches: exact(sportySelection) };

    case "Next Goal":
      // SportyBet may render goalnr=1 as "Next Goal" or "First Goal".
      return {
        headerMatches: (h) => h.trim() === "Next Goal" || h.trim() === "First Goal",
        labelMatches: exact(sportySelection),
      };

    case "Goal Bounds": {
      // [2026-09-17 TODO-1b — LIVE-VERIFIED, Brentford v Chelsea
      // (sr:match:72221274), full header+outcome capture in .tmp/_gbbh.txt]
      // Rendered headers: "Goal Bounds" (BARE = the total-goals band market) ·
      // "Goal Bounds - Home" · "Goal Bounds - Away" · "Goal Bounds - 1st Half".
      // The SIDE rides the HEADER; the outcome label is the BARE band:
      //   Goal Bounds        → 0-1 0-2 0-3 0-4 1-2 1-3 1-4 1-5+ 2-3 2-4 2-5+ 3-4 3-5+ 4-5+
      //   Goal Bounds - Home → 0-1 0-2 1-2 1-3+ 2-3+ 3+
      //   Goal Bounds - Away → 0-1 0-2 1-2 1-3+ 2-3+ 3+
      //   Goal Bounds - 1st Half → 0-1 0-2 1-2 1-3+ 2-3+ 3+
      // sportySelection is "Away 1-3+" (side + band + open-end "+"), so the side
      // must move OFF the label matcher and onto the HEADER: the previous
      // /Away\s*1-3\+/ label regex could never match the rendered "1-3+", so
      // every band leg fail-closed to no_outcome (the gb_* legs never bound),
      // and the unqualified /goal\s+bounds/i header could bind an AWAY band to
      // the HOME block. Both are fixed here; the capture is pinned in the test.
      const gbm = sportySelection.match(/^\s*(Home|Away)\s+(\d+)\s*-\s*(\d+)\s*\+?\s*$/i);
      if (!gbm) return null;
      const gbSide = (gbm[1] ?? "").toLowerCase();
      const gbLo = gbm[2] ?? "";
      const gbHi = gbm[3] ?? "";
      // Side-qualified header. The bare "Goal Bounds" block is NOT a side market
      // and is deliberately not matched (its bands mean total goals, not team goals).
      const sideHeader = new RegExp(`goal\\s+bounds\\s*-\\s*${gbSide}\\b`, "i");
      // Band label: "1-3+" / "1-3", plus the open-ended top band form ("3+").
      const bandLabel = new RegExp(`^\\s*${gbLo}\\s*-\\s*${gbHi}\\s*\\+?\\s*$`, "i");
      const topBandLabel = new RegExp(`^\\s*${gbLo}\\s*\\+\\s*$`, "i");
      return {
        headerMatches: (headerText) => sideHeader.test(headerText),
        labelMatches: (labelText) => bandLabel.test(labelText) || topBandLabel.test(labelText),
      };
    }

    case "Both Halves Under 1.5":
      // [2026-09-17 TODO-1b — LIVE-VERIFIED, same capture] Header renders as
      // "Both Halves Under 1.5" with outcomes "Yes" / "No" (the No leg is the
      // pick). The over/under pair shares vocabulary, so the "under" test is
      // load-bearing: "Both Halves Over 1.5" must NOT match. Decoys carrying
      // "both halves" without "under" are excluded by the same test:
      // "Home/Away Team to Win Both Halves" · "Home/Away Team to Score In Both
      // Halves" · "Both Teams to Score in Both Halves Yes/No" · "Player to score
      // in both halves".
      return {
        headerMatches: (headerText) =>
          /both\s+halves/i.test(headerText) && /under/i.test(headerText),
        labelMatches: exact(sportySelection),
      };

    case "Asian Total Goals":
      // NOT FOUND live: probed Premier League (Arsenal v Coventry City) + two World
      // Cup fixtures (Portugal v Uzbekistan, Switzerland v Canada) on 2026-06-23 —
      // no "Asian Total Goals"/"Asian 2 Goals"-shaped header exists on any of them.
      // Leaving unmapped rather than guessing a header string that might silently
      // match the wrong market.
      return null;

    default:
      return null;
  }
}
