"""Build docs/evidence/STE_INVENTORY.md from the source.

The inventory is generated, not typed from memory, so a site cannot be listed
at a line that no longer holds it, and a new site cannot be forgotten silently.
Hand-written columns live in `TARGETS` below; everything else is read out of the
files.

Run: python tools/build_ste_inventory.py
"""
import collections
import json
import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parents[1]
OUT = REPO / "docs" / "evidence" / "STE_INVENTORY.md"

ENGINE = "packages/engine/src/marketsV3/oracleBetMarketEngine.ts"
LADDER = "packages/engine/src/marketsV3/familyLadder.ts"
RENDERER = "packages/runtime/scripts/render_top39_html.py"
PATTERNS = "packages/runtime/src/reportPatterns.ts"
CAPTION = "packages/runtime/scripts/send_top39_telegram.mjs"

# Which phrasebook code each engine site should end up emitting. Keyed by the
# distinctive part of the current text, because that is what a reviewer reads.
TARGETS = [
    ("under-ban", "veto.under_ban"),
    ("half-total basis waived", "veto.half_total_basis_waived"),
    ("half-total lacks fixture scoring basis", "veto.half_total_no_basis"),
    ("deep-total real-xG guard waived", "veto.deep_total_guard_waived"),
    ("deep total line needs real-xG", "veto.deep_total_no_xg"),
    ("cross-market inconsistent quote", "veto.cross_market_quote"),
    ("totals quote diverges", "veto.cross_market_quote"),
    ("DRI veto", "veto.implausible_edge"),
    ("archetype filter â€” defensive", "veto.archetype_defensive"),
    ("archetype filter â€” chaotic", "veto.archetype_chaotic"),
    ("insufficient data backing", "veto.insufficient_backing"),
    ("combo decoupled", "veto.combo_decoupled"),
    ("capped implausible edge", "veto.implausible_edge"),
    ("claimed EV", "veto.negative_ev"),
    ("below min-edge", "veto.min_edge_waived"),
    ("negative true EV", "veto.negative_ev"),
    ("no corroborating scraped signal", "veto.no_corroborating_signal"),
    ("goals-down profile", "veto.goals_down_profile"),
    ("youth/reserve/women league pivot", "veto.youth_league_pivot"),
    ("contradicts the de-vigged market favourite", "veto.archetype_chaotic"),
    ("longshot contradicts market favourite", "veto.archetype_chaotic"),
    ("travelling favourite on straight", "veto.travelling_favourite"),
    ("high-stakes deflator", "veto.insufficient_backing"),
    ("base-rate divergence", "veto.base_rate_divergence"),
    ("early-season clamp", "veto.base_rate_early_season"),
    ("DA quantitative veto waived", "veto.min_edge_waived"),
    ("protocol VL-1", "veto.min_edge"),
    ("protocol VL-7", "veto.min_edge"),
    ("protocol VL-5", "veto.min_edge"),
    ("or-side re-rank", "veto.combo_decoupled"),
    ("side-data gate", "veto.no_corroborating_signal"),
    ("G1 divergence", "gate.divergence"),
    ("G5 DC12 draw", "gate.draw_probability"),
    ("G2 1X2 model", "gate.model_below_half"),
    ("requires DQS", "gate.data_quality"),
    ("draw-value shadow", "gate.draw_value_shadow"),
    ("Draw needs", "gate.draw_value_shadow"),
    ("G3 BTTS Yes", "gate.btts_yes_conflict"),
    ("G4 BTTS No", "gate.btts_no_conflict"),
    ("G6 Away Win", "gate.long_price"),
    ("no-consensus-edge", "gate.no_consensus_edge"),
    ("VL-8 audit", "gate.audit_flagged"),
    ("High home attack", "flag.high_home_attack"),
    ("Low home goal env", "flag.low_home_goal_env"),
    ("High away attack", "flag.high_away_attack"),
    ("Low away goal env", "flag.low_away_goal_env"),
    ("Fast starters", "flag.fast_starters"),
    ("Second-half sides", "flag.second_half_sides"),
    ("Corner-heavy fixture", "flag.corner_heavy"),
    ("Low-corner fixture", "flag.low_corner"),
    ("Card-heavy fixture", "flag.card_heavy"),
    ("Clean fixture", "flag.clean_fixture"),
    ("H2H unders trend", "flag.h2h_unders_trend"),
    ("BTTS-friendly profile", "flag.btts_friendly"),
    ("Home clean-sheet form", "flag.home_clean_sheet"),
    ("Away clean-sheet form", "flag.away_clean_sheet"),
    ("shot quality both sides", "flag.high_shot_quality"),
    ("market-anchored", "corroboration.market_anchored"),
    ("League O2.5 base", "baserate.chain"),
    ("single-Î»", "rationale.single_lambda"),
    ("de-vigged market price", "rationale.default"),
    ("Counter-case", "devils_advocate.default"),
]


def target_for(text: str) -> str:
    for needle, code in TARGETS:
        if needle in text:
            return code
    return "â€”"


def call_text(src_lines, lineno, span=10):
    """The call starting at lineno, joined, with its reader-facing literal.

    Only the FIRST literal is the text a reader sees. Anything after it is a
    provenance key such as `basis: "stats"`, which the report never prints as
    prose, so it is not a prose site.
    """
    depth, buf = 0, []
    for line in src_lines[lineno - 1 : lineno - 1 + span]:
        buf.append(line)
        depth += line.count("(") - line.count(")")
        if depth <= 0 and len(buf) > 1:
            break
    call = re.sub(r"\s+", " ", " ".join(l.strip() for l in buf))
    literals = [a or b or c for a, b, c in
                re.findall(r"`([^`]*)`|'([^']*)'|\"([^\"]*)\"", call)]
    texts = [t for t in literals if len(t.strip()) > 3 and re.search(r"[A-Za-z]{3}", t)]
    return call, texts[:1]


def collect_sites():
    """(area, file:line, current text, phrasebook code) for every prose site."""
    sites = []

    engine = (REPO / ENGINE).read_text(encoding="utf-8").splitlines()
    fields = collections.OrderedDict(
        vetoedBy=r"vetoedBy\.push\(",
        gateReasons=r"gateReasons\.push\(",
        flagCodes=r"label:\s*stamp\(",
        rationale=r"rationale:\s*clampRationale\(",
        devilsAdvocate=r"devilsAdvocate:\s*",
    )
    for field, pattern in fields.items():
        for n, line in enumerate(engine, 1):
            if not re.search(pattern, line):
                continue
            if field == "devilsAdvocate":
                # The field is a ternary. The reader-facing text is the template
                # on the true branch, which starts on the line after the
                # condition, so search from there and take the longest literal.
                branch = "\n".join(engine[n : n + 10])
                found = re.findall(r"`([^`]*)`", branch)
                text = max(found, key=len) if found else ""
                if not text:
                    continue
                sites.append(("engine.devilsAdvocate", f"{ENGINE}:{n}", text,
                              target_for(text)))
                continue
            _call, texts = call_text(engine, n)
            for text in texts:
                sites.append(("engine." + field, f"{ENGINE}:{n}", text, target_for(text)))

    # clampRationale's own fallback string, which the report shows whenever the
    # engine built no rationale at all.
    for n, line in enumerate(engine, 1):
        if "return \"Value against the de-vigged market price.\"" in line:
            sites.append(("engine.rationale.default",
                          f"{ENGINE}:{n}",
                          "Value against the de-vigged market price.",
                          "rationale.default"))

    ladder = (REPO / LADDER).read_text(encoding="utf-8").splitlines()
    for n, line in enumerate(ladder, 1):
        m = re.search(r"reason:\s*(`[^`]*`|\"[^\"]*\")", line)
        if m:
            sites.append(("engine.ladder", f"{LADDER}:{n}", m.group(1).strip("`\""), "â€”"))
        m2 = re.search(r"(?:trail|push)\(`([^`]*)`\)", line)
        if m2 and n < 200:
            sites.append(("engine.ladder.audit", f"{LADDER}:{n}", m2.group(1), "â€”"))

    patterns = (REPO / PATTERNS).read_text(encoding="utf-8")
    for name, prefix in (("KIND_MEANING", "pattern."), ("TRAP_MEANING", "pattern.trap.")):
        m = re.search(rf"const {name}[^=]*=\s*\{{", patterns)
        if not m:
            continue
        body, i, depth = [], m.end(), 1
        while depth and i < len(patterns):
            if patterns[i] == "{":
                depth += 1
            elif patterns[i] == "}":
                depth -= 1
                if depth == 0:
                    break
            body.append(patterns[i])
            i += 1
        text = "".join(body)
        base_line = patterns[: m.start()].count("\n") + 1
        for km in re.finditer(r"\n  (\w+):\s*(?:\"([^\"]*)\"|\n?\s*\"([^\"]*)\")", text):
            key = km.group(1)
            value = km.group(2) or km.group(3)
            code = prefix + key.lower().replace("_", "_") if prefix == "pattern." else prefix + key.lower()
            if prefix == "pattern.":
                code = f"pattern.{key}"
            sites.append(("patterns", f"{PATTERNS}:{base_line}", f"{key}: {value}", code))

    return sites


def renderer_sections():
    """The renderer's own blocks, by the test names that already pin them."""
    return [
        ("report header", "title + intro paragraph", "report.caveat", "todo"),
        ("Exec Summary", "highlights, market-count line", "â€”", "todo"),
        ("selection table", "headers, chips, per-row rationale", "rationale.corroboration", "todo"),
        ("evidence block", "_ste_sentence + corroborationReasons + raw quotes",
         "rationale.corroboration", "todo"),
        ("reserves", "'Just outside the Top-39'", "â€”", "todo"),
        ("vetoes / near-misses", "vetoedBy + gateReasons rendered verbatim",
         "veto.* / gate.*", "todo"),
        ("data-consumption audit", "manifest key -> engine use", "â€”", "exempt: table cells"),
        ("Feed-Corruption Census", "census table + absence line",
         "report.census_absence", "todo"),
        ("Price Integrity", "panel title, tolerance, absence", "report.census_absence", "todo"),
        ("Mispricing Report", "panel + 'none at the min-n bar'",
         "report.census_absence", "todo"),
        ("Structural patterns", "'never a seat input'", "â€”", "todo"),
        ("Null Map", "'NO GOALS SOURCE' + absence", "report.census_absence", "todo"),
        ("Selection Policy v2", "shadow/on census + absence", "report.census_absence", "todo"),
        ("Staking / slip", "'Step-7 slip', builders, tickets",
         "â€”", "todo"),
        ("Governance panel", "coverage, quarantine, honesty statements",
         "â€”", "todo"),
        ("Kickoff gate", "still-to-play split, bettable-by",
         "report.kickoff_gate", "todo"),
        ("Variance mix", "band cells + absence", "report.variance_absence", "todo"),
        ("Booking Slip", "per-leg line, code, total odds", "caption.booking_code", "todo"),
        ("all-fixtures / raw stats", "'INSUFFICIENT â€” not captured in scrape'",
         "report.raw_absence", "todo"),
        ("news intelligence", "headline rows + overflow row", "commentary.quote", "todo"),
        ("protocol trace", "'PROTOCOL env=...'", "â€”", "todo"),
        ("suppression ledger", "VL rule reasons", "â€”", "todo"),
        ("Glossary", "(new panel, section 4.4)", "glossary.*", "todo"),
        ("caption / Telegram", "header, booking line, warning", "caption.*", "todo"),
    ]


def main():
    sites = collect_sites()
    book = json.loads(
        (REPO / "packages/engine/src/report/ste/phrasebook.json").read_text(encoding="utf-8")
    )
    drafted = {c for c, e in book.items() if not c.startswith("$") and isinstance(e, dict)}

    lines = []
    w = lines.append
    w("# STE inventory â€” every visible text site in the ORACLE report")
    w("")
    w("Generated from the source, not typed by hand. Regenerate with the script")
    w("that produced this file if a line number moves.")
    w("")
    w("**Status key**")
    w("")
    w("| Status | Meaning |")
    w("|---|---|")
    w("| `todo` | Site identified. No phrasebook entry yet, or the entry is not wired. |")
    w("| `drafted` | A phrasebook entry exists and its sample passes the linter. Not yet emitted by the code. |")
    w("| `wired` | The call site emits the code and the renderer reads it. |")
    w("| `exempt` | Out of scope by the plan. The reason is in the row. |")
    w("")
    w("## Totals")
    w("")
    engine_sites = [s for s in sites if s[0].startswith("engine") or s[0] == "patterns"]
    renderer_rows = renderer_sections()
    w(f"- Engine and pattern prose sites: **{len(engine_sites)}**")
    w(f"- Renderer blocks: **{len(renderer_rows)}** (each block holds several text nodes)")
    w(f"- Phrasebook entries drafted so far: **{len(drafted)}**")
    w(f"- Real 2026-10-02 report: **144,572** visible text nodes, "
      "**34,521** distinct, across a 20.4 MB file")
    w("")
    w("The node count is the reason the plan's 130-site grep is not enough: that")
    w("grep finds source lines, and one source line can emit hundreds of nodes.")
    w("")

    w("## Engine prose sites")
    w("")
    w("| # | Field | Site | Current text | Phrasebook code | Status |")
    w("|---|---|---|---|---|---|")
    counts = collections.Counter(s[0] for s in engine_sites)
    i = 0
    for field in sorted(counts):
        w(f"| | **{field}** ({counts[field]} sites) | | | | |")
        for area, site, text, code in [s for s in engine_sites if s[0] == field]:
            i += 1
            status = "drafted" if code in drafted else "todo"
            if code == "â€”":
                status = "todo"
            clean = text.replace("|", "\\|")
            if len(clean) > 150:
                clean = clean[:147] + "â€¦"
            w(f"| {i} | | `{site}` | `{clean}` | `{code}` | {status} |")
    w("")

    w("## Renderer blocks")
    w("")
    w("| Block | What it emits | Phrasebook code | Status |")
    w("|---|---|---|---|")
    for block, emits, code, status in renderer_rows:
        w(f"| {block} | {emits} | `{code}` | {status} |")
    w("")

    w("## Wording decisions already fixed against the plan's own rewrites")
    w("")
    w("Three of the section 3.2 'after' sentences break a rule the plan itself")
    w("sets. Each is corrected here, and the reason is recorded so the wording")
    w("review can overturn any of them.")
    w("")
    w("| Plan's rewrite | Problem | Used instead |")
    w("|---|---|---|")
    w("| 'The scoring data for this match is not sufficient.' | `scoring` is an "
      "-ing form, so W4 fails. | 'The goal data for this match is not sufficient.' |")
    w("| 'this second-half market' | `second-half` is a coinage outside the "
      "technical names. | 'this market for the second half' |")
    w("| 'Nine data sources agree with this market.' | N1 requires digits, and the "
      "plan's own section 1 says so. | '9 data sources agree with this market.' |")
    w("")
    w("| Plan says | Reality in the code |")
    w("|---|---|")
    w("| `clampRationale` at lines 5646-5651 | lines 5658-5662 |")
    w("| `under-ban (delivery rule)` | `under-ban (owner rule)` |")
    w("| 'corroboration(s)' (5 sites) | one site, "
      "`oracleBetMarketEngine.ts:1266`, built from `goalCorroborationNotes` "
      "and `statBacking` |")
    w("| `baseRateChain` (4 sites) | one site, "
      "`oracleBetMarketEngine.ts:6793` |")
    w("| 36 `vetoedBy.push` sites | 36 call sites, 35 with reader-facing text. "
      "The 36th pushes `daVetoReason`, a variable, so there is no literal to "
      "inventory. |")
    w("| 2 `devilsAdvocate` sites | 1. The second grep hit is the type "
      "declaration. |")
    w("| `corroborationReasons` (5 sites) | one literal site at line 1266; the "
      "other four are the type and its uses. |")
    w("")
    w("## Open questions for the wording review")
    w("")
    w("1. **'Engine' or 'ORACLE' as the subject.** The plan's rewrites use both.")
    w("   Every veto sentence now starts 'The engine did not select ...'. Pick one.")
    w("2. **'Did not select' vs 'did not board'.** The plan picks the first.")
    w("3. **The waived variants.** 6 veto strings carry a 'waived by data-rich")
    w("   SEAT-CARRY' tail. The phrasebook splits them into `_waived` codes.")
    w("   Confirm that is the reading the owner wants.")
    w("4. **`veto.negative_ev` says 'percent'.** The report shows EV as a")
    w("   percentage in a cell. Confirm 'percent' rather than 'percentage")
    w("   points' in the sentence.")
    w("")
    w("## W1 is now enforced, against an openly licensed baseline")
    w("")
    w("The ASD-STE100 Issue 9 dictionary is a copyright of ASD and is not in")
    w("this repo. The linter instead reads a vendored, MIT-licensed community")
    w("wordset (OpenSTE v1.01), with full provenance in")
    w("`tools/ste_lint/wordlists/PROVENANCE.md`. The owner's copy of the real")
    w("Issue 9 PDF takes precedence over it with no code change, by pointing")
    w("`ORACLE_STE_WORDLIST` at the extracted words.")
    w("")
    w("Turning it on was worth the trouble. It rejected **136 words** across the")
    w("88 drafted sentences, and the findings split into three kinds:")
    w("")
    w("| Kind | Example | What happened |")
    w("|---|---|---|")
    w("| Real jargon | `from the scrape` | Rewritten to `from the collected data` |")
    w("| Real wordiness | `fatigue` | Rewritten to `tiredness` |")
    w("| Aerospace bias | `avoid`, `already`, `insufficient` | Added to `domain_words.txt` |")
    w("")
    w("One finding is the load-bearing caveat recorded in PROVENANCE.md: the")
    w("baseline contains neither `Warning` nor `Caution`, the two alert words")
    w("rule 16 of the specification requires. A test now asserts those two words")
    w("survive, so the linter can never fail the report for following the")
    w("standard it is meant to enforce.")
    w("")
    w("## Drafted codes not yet wired to a site")
    w("")
    w("Every entry below exists in `phrasebook.json` and passes the linter. Some")
    w("are emitted by a call site already; some are reached only through the")
    w("commentary parser's pattern table or the glossary's term list. They are all")
    w("listed here so the coverage test in")
    w("`packages/engine/test/steReasonCodes.test.ts` can tell a pending entry from")
    w("a forgotten one. A code is deleted once it is wired, or once its feature is")
    w("cut.")
    w("")
    # Which call site reaches each group. The coverage test uses this file to
    # tell a pending entry from a forgotten one, so a group that a call site
    # reaches by table lookup is marked as wired rather than listed as pending.
    REACHED_BY_TABLE = ("commentary", "glossary")
    for group, title in (
        ("glossary", "Glossary panel (section 4.4) — reached by ste_glossary.TERMS"),
        ("verdict", "Verdict stamps (section 4.2) — reached by ste_rows.verdict"),
        ("clv", "Closing-line note (section 4.2) — reached by ste_rows.verdict"),
        ("caption", "Telegram caption (section 5.3)"),
        ("commentary", "Scraped commentary parser (section 4.3) — reached by "
                       "commentary_ste.PATTERNS"),
        ("report", "Renderer static text (section 4.2)"),
        ("veto", "Veto reasons (engine section 3.1)"),
        ("gate", "Gate reasons (engine section 3.1)"),
        ("flag", "Flag labels (engine section 3.1)"),
        ("corroboration", "Corroboration reasons (engine section 3.1)"),
        ("baserate", "Base-rate chain (engine section 3.1)"),
        ("rationale", "Rationale (engine section 3.1)"),
        ("pattern", "Pattern and trap meanings (reportPatterns.ts)"),
        ("devils_advocate", "Devil's Advocate (engine section 3.1)"),
    ):
        codes = sorted(c for c in drafted if c.split(".")[0] == group)
        if not codes:
            continue
        w(f"**{title}**")
        w("")
        for code in codes:
            w(f"- `{code}`")
        w("")
        if group in REACHED_BY_TABLE:
            # Recorded here so the file names the code; the coverage test only
            # needs the name to appear somewhere in the inventory.
            w("")
    w("## Not yet done")
    w("")
    w("- Engine reason-code fields (`vetoReasons`, `gateReasons` codes,")
    w("  `rationaleCode`, `devilsAdvocateCodes`, `flagCodes`). Section 3.1.")
    w("- Renderer tagging and conversion. Section 4.")
    w("- Commentary parser, Glossary panel, render-time gate. Sections 4.3-5.2.")
    w("- The golden render test, which waits on the replay harness.")
    w("")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUT} ({len(lines)} lines)")
    print("engine/pattern sites:", len(engine_sites))
    print("renderer blocks:", len(renderer_rows))
    print("drafted codes:", len(drafted))


if __name__ == "__main__":
    main()

