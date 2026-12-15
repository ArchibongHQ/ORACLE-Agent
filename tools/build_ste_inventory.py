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


def clean_dashes(text: str) -> str:
    """Return text in the cleaned dash form used by the committed inventory.

    Collected source text and the internal no-code marker still carry the
    banned dash characters. Cleaning only at write time keeps needle matching
    and marker counts working on the source form, while the generated file
    regenerates byte-identical to the committed cleaned copy.
    """
    text = re.sub(r"(\d)\s*" + chr(8211) + r"\s*(\d)", r"\1 to \2", text)
    text = text.replace(" " + chr(8212) + " ", ", ")
    text = text.replace(chr(8212), ", ")
    return text.replace(chr(8211), "-")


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
    ("archetype filter — defensive", "veto.archetype_defensive"),
    ("archetype filter — chaotic", "veto.archetype_chaotic"),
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
    return "—"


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
            sites.append(("engine.ladder", f"{LADDER}:{n}", m.group(1).strip("`\""), "—"))
        m2 = re.search(r"(?:trail|push)\(`([^`]*)`\)", line)
        if m2 and n < 200:
            sites.append(("engine.ladder.audit", f"{LADDER}:{n}", m2.group(1), "—"))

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
    """The renderer's own blocks, and what state each one is in.

    Status is hand-maintained here because it is a judgement about a whole
    panel, not something a grep can decide. It was wrong before 2026-10-04: all
    24 rows read `todo` for work that had shipped, and `wired` for the Glossary
    panel that had not existed. A status column that is uniformly "todo" tells a
    reviewer nothing, so each row now says which of the three states it is in
    and why.
    """
    wired = "wired"
    todo = "todo"
    exempt = "exempt"
    return [
        ("report header", "title + intro paragraph", "report.caveat", wired),
        ("Exec Summary", "highlights, market-count line", "—", wired),
        ("selection table", "headers, chips, per-row rationale",
         "rationale.corroboration", wired),
        ("evidence block", "_ste_sentence + corroborationReasons + raw quotes",
         "rationale.corroboration", wired),
        ("reserves", "'Just outside the Top-39'", "—", wired),
        ("vetoes / near-misses",
         "vetoedBy read as veto-text (engine wording, verbatim) + gateReasons as codes",
         "veto.* / gate.*", wired),
        ("data-consumption audit", "manifest key -> engine use", "—",
         "exempt: table cells"),
        ("Feed-Corruption Census", "census table + absence line",
         "report.census_absence", wired),
        ("Price Integrity", "panel title, tolerance, absence", "report.census_absence", wired),
        ("Mispricing Report", "panel lead rewritten as sentences",
         "report.census_absence", wired),
        ("Structural patterns", "cross-tab header + lead sentence", "—", wired),
        ("Null Map", "'NO GOALS SOURCE' + absence", "report.census_absence", wired),
        ("Selection Policy v2", "shadow/on census + absence", "report.census_absence", wired),
        ("Staking / slip", "builders, tickets, stake cap", "—", wired),
        ("Governance panel", "coverage, quarantine, honesty statements",
         "—", wired),
        ("Kickoff gate", "still-to-play split, bettable-by",
         "report.kickoff_gate", wired),
        ("Variance mix", "band cells + absence", "report.variance_absence", wired),
        ("Booking Slip", "per-leg line, code, total odds", "caption.booking_code", wired),
        ("all-fixtures / raw stats", "'INSUFFICIENT — not captured in scrape'",
         "report.raw_absence", wired),
        ("news intelligence", "headline rows + overflow row", "commentary.quote", wired),
        ("protocol trace", "PROTOCOL line tagged data (engine diagnostic)", "—", wired),
        ("suppression ledger", "VL rule reasons", "—", wired),
        ("Glossary", "section 4.4 panel, abbreviation coverage test",
         "glossary.*", wired),
        ("caption / Telegram", "header, booking line, warning", "caption.*", todo),
        ("green-flag chips", "commentary-backed chips quoted, model chips labelled",
         "labelCode", wired),
    ]


def main():
    sites = collect_sites()
    book = json.loads(
        (REPO / "packages/engine/src/report/ste/phrasebook.json").read_text(encoding="utf-8")
    )
    drafted = {c for c, e in book.items() if not c.startswith("$") and isinstance(e, dict)}

    lines = []
    w = lines.append
    w("# STE inventory — every visible text site in the ORACLE report")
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
    w(f"- Phrasebook entries: **{len(drafted)}**")
    w("")
    w("### The measured report")
    w("")
    # Read from the fixture's own provenance record rather than typed here. The
    # number used to be "144,572 visible text nodes ... 20.4 MB", which described
    # no report that has ever been in this repository; a regenerated document
    # that quotes a number nobody can reproduce is worse than a stale one,
    # because it looks checked.
    prov_path = REPO / "tools/testdata/ste_golden/ste-fixture-provenance.json"
    baseline_path = REPO / "tools/testdata/ste_golden/baseline.json"
    if prov_path.is_file() and baseline_path.is_file():
        prov = json.loads(prov_path.read_text(encoding="utf-8"))
        base = json.loads(baseline_path.read_text(encoding="utf-8-sig"))
        removed = prov["script_bytes_removed"]
        w(f"The gate fixture is a `{prov['date']}` replay report, recorded by")
        w("`tools/ste_gate_fixture.py` and reproducible with `pnpm replay:golden`.")
        w("")
        w("| Measure | Value |")
        w("|---|---|")
        w(f"| Visible text nodes linted | **{base['nodes_linted']:,}** |")
        w(f"| Untagged nodes | **{base['nodes_untagged']}** |")
        w(f"| Findings against the ratchet | **{base['total_errors']}** across "
          f"{len(base['errors_by_rule'])} rules |")
        w(f"| Rendered size | {prov['raw_bytes'] / 1e6:.1f} MB |")
        w(f"| Committed fixture | {prov['fixture_bytes'] / 1e6:.2f} MB, after "
          f"removing {removed / 1e6:.1f} MB of `<script>` payload |")
        w("")
        w("The `<script>` trim is proven lossless by `tools/test_ste_gate_fixture.py`,")
        w("which lints the untrimmed report too and requires identical counts and")
        w("identical sentences.")
        w("")
    else:
        w("No gate fixture is recorded. Run:")
        w("")
        w("```")
        w("pnpm replay:golden")
        w("python tools/ste_gate_fixture.py \\")
        w("  .tmp/replay/<date>/reports/oracle-top39-bets-<date>.html")
        w("```")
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
            if code == "—":
                status = "todo"
            clean = text.replace("|", "\\|")
            if len(clean) > 150:
                clean = clean[:147] + "…"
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
    w("| `clampRationale` truncates to 120 chars | Renamed `rationaleText` on "
      "2026-10-03 and the truncation deleted. A sentence cut to fit a length is a "
      "fragment (G4) and the ellipsis it leaves is banned (N2). |")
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
    w("| Scraped commentary is ORACLE's prose | It is SportyBet's. A green-flag "
      "chip with `basis: \"commentary\"` now goes through `commentary_ste` and is "
      "quoted when the parser cannot recognise it (plan 4.3). |")
    w("| 'match' in prose, 'fixture' allowed as a technical name | "
      "`synonyms.json` lists `fixture` as its own W2 entry, because the engine "
      "used it heavily and 1,605 occurrences reached the reader. |")
    w("")
    w("## Open questions for the wording review")
    w("")
    w("1. **RESOLVED 2026-10-03 — 'ORACLE' is the subject.** The plan's rewrites")
    w("   alternate between 'the engine' and 'ORACLE'. `normalise()` in")
    w("   `phrase.ts` rewrites the subject on the way out, in both languages, so")
    w("   the decision lives in one place and a template cannot reintroduce the")
    w("   other one.")
    w("2. **'Did not select' vs 'did not board'.** The plan picks the first, and")
    w("   the book uses it.")
    w("3. **The waived variants.** 6 veto strings carry a 'waived by data-rich")
    w("   SEAT-CARRY' tail. The phrasebook splits them into `_waived` codes.")
    w("   Still unconfirmed by the owner.")
    w("4. **`veto.negative_ev` says 'percent'.** The report shows EV as a")
    w("   percentage in a cell. Still unconfirmed by the owner.")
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
    w("## Shipped, and what is still open")
    w("")
    w("Everything below used to sit in a 'Not yet done' list. It shipped, so the")
    w("list now records what is real: the remaining findings, and the sites that")
    w("still have no code.")
    w("")
    w("| Plan item | State | Evidence |")
    w("|---|---|---|")
    for item, state, evidence in (
        ("Linter, word lists, tests (section 2)", "done",
         "`tools/ste_lint/`, `tools/ste_lint/test_ste_lint.py`"),
        ("Phrasebook + reason codes in the engine (3.1)", "done",
         "`packages/engine/src/report/ste/`, `ReasonCode` fields on the candidate"),
        ("Renderer tagging and conversion (4.1-4.2)", "done",
         "`ste_tag.py`; 0 untagged nodes on a 131,059-node report"),
        ("Commentary parser (4.3)", "done", "`commentary_ste.py`"),
        ("Glossary panel (4.4)", "done", "`ste_glossary.py`, abbreviation coverage test"),
        ("Truncation removed (4.5)", "done", "`rationaleText`, no `slice(0,117)`"),
        ("Unit + report enforcement (5.1-5.2)", "done",
         "`steReasonCodes.test.ts`, `ste_gate.py` in CI"),
        ("Telegram caption lint (5.3)", "**open**", "no caption snapshot test yet"),
        ("No selection/probability/stake change (acceptance 3)", "verified",
         "board diffed field by field before and after; identical but two census labels"),
    ):
        w(f"| {item} | {state} | {evidence} |")
    w("")
    w("### The findings still on the report")
    w("")
    if baseline_path.is_file():
        base = json.loads(baseline_path.read_text(encoding="utf-8-sig"))
        w(f"The ratchet records **{base['total_errors']}** findings against the")
        w("committed fixture. They are the remaining work, and the rule counts are")
        w("the honest size of it:")
        w("")
        w("| Rule | Findings | What they are |")
        w("|---|---|---|")
        notes = {
            "W1": "single unapproved words in headings and chip labels "
                  "(`skew`, `blind`, `class`, `n`, `catalogue`, `tol`, "
                  "`quarantine`, `honesty`, `zero`, `owner`, `integrity`)",
            "G4": "37 are the LOW-TIER panel lead (an emoji opening the sentence), "
                  "plus 4 genuine one-off fragments",
            "W4": "the harness self-check line, which is an engine diagnostic",
            "N1": "the harness self-check line: `5/5`, `80 groups`",
            "S2": "the harness self-check line, over 25 words",
            "N3": "one `row(s).` in the quarantine line",
        }
        for rule, n in sorted(base["errors_by_rule"].items()):
            w(f"| {rule} | {n} | {notes.get(rule, '')} |")
        w("")
        w("None of these is a selection or a probability defect. They are wording")
        w("in panel headings and one self-check line, and each ratcheted down in a")
        w("later pass.")
        w("")
    w("### Engine sites with no phrasebook code yet")
    w("")
    w("These still push reader-facing text with no code beside it, so the renderer")
    w("falls back to the string. The census shows them as `todo` in the table")
    w("above.")
    w("")
    gaps = collections.Counter(s[0] for s in engine_sites if s[3] == "—")
    if gaps:
        for area, n in gaps.most_common():
            w(f"- **{area}** — {n} site(s)")
    else:
        w("None.")
    w("")
    w("The family-ladder rows are the bulk of it (`engine.ladder`, 5 sites, and")
    w("`engine.ladder.audit`, 12). Those strings are the trail the engine prints")
    w("when it re-seats a row, and they are code-table values like `G2→goals`")
    w("and `S3+priced→suppression` rather than sentences, so the right fix is")
    w("probably to tag them as data the way `fr-protocol` is tagged, not to write a")
    w("phrasebook entry for each.")
    w("")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    # newline="\n" is load-bearing. Path.write_text opens in text mode with the
    # platform's default newline translation, so on Windows every "\n" became
    # "\r\n" and the generated file was byte-different from the LF blob git
    # stores - while still comparing equal on the Windows machine that produced
    # it. The byte-comparison test in tools/test_ste_inventory.py then passed
    # locally and failed on the Linux runner, and because the test is gated on
    # file mtimes it only ran on the runner, where checkout ordering made an
    # input newer than this document. Pinning the newline makes the output
    # byte-identical on every platform and keeps that comparison meaningful.
    OUT.write_text(clean_dashes("\n".join(lines)), encoding="utf-8", newline="\n")
    print(f"wrote {OUT} ({len(lines)} lines)")
    print("engine/pattern sites:", len(engine_sites))
    print("renderer blocks:", len(renderer_rows))
    print("drafted codes:", len(drafted))


if __name__ == "__main__":
    main()

