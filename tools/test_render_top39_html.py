"""[2026-08-29 C4] Regression tests for the Top-39 HTML renderer
(packages/runtime/scripts/render_top39_html.py).

Locks the delivery-surface behaviours the owner depends on so they cannot
silently break:
  1. grouped multi-pick rendering (same-fixture picks share the fixture cell)
  2. pick → fixture-analysis cross-links (D4: href matches the anchor id)
  3. #40-just-outside reserves section renders when present and is omitted
     when empty (C3)

Runs the real script as a subprocess against a seeded .tmp/top39_final_*.json
inside pytest tmp_path, so nothing here touches the repo's real .tmp/ state.
"""
import json
import os
import pathlib
import re
import subprocess
import sys

SCRIPT = (
    pathlib.Path(__file__).resolve().parents[1]
    / "packages"
    / "runtime"
    / "scripts"
    / "render_top39_html.py"
)
DATE = "2026-01-15"

# [2026-10-02 STE] The renderer now stamps every text-bearing element with a
# data-ste attribute, so an assertion that pins an exact tag no longer matches.
# These helpers assert the same behaviour the old literals did — this cell, this
# class, this value — without freezing the attribute order, which is not what any
# of these tests was ever checking.
STE_ATTR_RE = re.compile(r'\s+data-ste="(?:prose|label|data|quote)"')


def has_tag(html, tag, text, attrs=""):
    """True when <tag attrs>text</tag> appears, with any attributes in any order."""
    pattern = rf"<{tag}\b[^>]*\b{re.escape(attrs)}\b[^>]*>{re.escape(text)}</{tag}>"
    return re.search(pattern, html) is not None


def has_cell(html, classes, text):
    """True when a cell carrying `classes` holds `text`."""
    return has_tag(html, "td", text, f'class="{classes}"')


def untagged(html):
    """The document with its data-ste attributes removed.

    For the rare assertion that genuinely needs the bare markup. Prefer
    has_tag/has_cell, which do not depend on the attribute at all.
    """
    return STE_ATTR_RE.sub("", html)


def _candidate(home, away, market, ev=0.05):
    return {
        "home": home,
        "away": away,
        "league": "Test League",
        "market": market,
        "marketType": "over25",
        "odds": 2.0,
        "modelProb": 0.55,
        "bookProb": 0.5,
        "ev": ev,
        "edge": 0.05,
        "flagCount": 3,
        "flags": ["Flag A", "Flag B"],
        "dqs": 80,
        "tier": "B",
        "consensus": 5.0,
        "gatePass": True,
        # [2026-09-19 tally-supremacy] the shrink-weighted indicator tally the
        # engine stamped on every boarded candidate (Phase 5 receipt).
        "tallyScore": 3.4,
        "tallyIndicators": [
            {"id": "G2", "value": "O2.5 last5 4/5", "weight": 0.9},
            {"id": "BTTS", "value": "btts 4/5 both", "weight": 0.8},
            {"id": "G5", "value": "lambda 3.3 total", "weight": 0.7},
        ],
        # [2026-09-19 rationale contract] the engine's verdicts + the receipt
        # behind them (what the seat beat), rendered as the owner's two answers.
        "dataSupport": True,
        "methodologyApplied": True,
        "tallyContext": {
            "ranked": 3.4,
            "fixtureCandidates": 4,
            "runnerUpTally": 2.1,
            "lead": 1.3,
        },
    }


def _payload():
    return {
        "date": DATE,
        "generatedAt": "2026-01-15T09:00:00Z",
        "analysisVersion": "test",
        "fixturesAnalyzed": 2,
        "viableCount": 3,
        "selectedTop39": [
            _candidate("Arsenal", "Chelsea", "Over 2.5", ev=0.08),
            _candidate("Arsenal", "Chelsea", "BTTS Yes", ev=0.04),
            _candidate("Barcelona", "Real Madrid", "Over 1.5", ev=0.06),
        ],
        "verdictTable": [
            {
                "rank": 1,
                "market": "Over 2.5",
                "probabilityScore": "62%",
                "classification": "Recommended",
                "modelMarketDiff": 5.2,
                "why": "test fixture row",
            }
        ],
        "validationChecks": {
            "oddsJoinComplete": True,
            "groupingConsistent": True,
            "qcBudgetOk": True,
        },
        "fixtureReports": [
            {
                "key": "arsenal-chelsea",
                "fixture": "Arsenal v Chelsea",
                "tier": 2,
                "status": "ANALYZED",
                "greenFlags": {"flags": []},
            },
            {
                "key": "barcelona-real-madrid",
                "fixture": "Barcelona v Real Madrid",
                "tier": 3,
                "status": "ANALYZED",
                "greenFlags": {"flags": []},
            },
        ],
        "gapManifest": [],
        "reserves": [_candidate("Ajax", "PSV", "Over 2.5", ev=0.03)],
    }


def _render(tmp_path, payload=None, keep_ste_attrs=False):
    """Render the payload and return the HTML.

    The renderer now stamps every text-bearing element with a data-ste attribute
    ([2026-10-02 STE] section 4.2). The tests in this file assert renderer
    behaviour — that a cell renders a value, that a count matches a manifest,
    that a link resolves to an anchor — and none of them is about that
    attribute. So by default the attribute is stripped here and the assertions
    read exactly as they did before tagging landed.

    Pass keep_ste_attrs=True to inspect the tagged document. The tagging itself
    has its own tests in tools/test_render_ste.py, so neither suite depends on
    the other's concerns.
    """
    payload = payload if payload is not None else _payload()
    base = tmp_path / ".tmp"
    base.mkdir(parents=True, exist_ok=True)
    (base / f"top39_final_{DATE}.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), DATE],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        # Force UTF-8 in the child's stdout/stderr on Windows (PYTHONIOENCODING):
        # the renderer prints an em-dash in its QC summary, and the default
        # cp1252 child encoding produces bytes the UTF-8 reader can't decode.
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=60,
    )
    out = tmp_path / ".tmp" / "reports" / f"oracle-top39-bets-{DATE}.html"
    assert proc.returncode == 0, f"renderer failed: {proc.stdout}\n{proc.stderr}"
    html = out.read_text(encoding="utf-8")
    return html if keep_ste_attrs else untagged(html)


def _render_with_qc(tmp_path, payload=None):
    """Render and also return the machine-readable QC artifact."""


def test_tally_receipt_chip_renders_with_verbatim_tooltip(tmp_path):
    html = _render(tmp_path)
    # [2026-09-19 tally-supremacy] every boarded row carries the weighted-tally
    # receipt chip (the engine's primary selection key) + verbatim evidence.
    assert "☑ tally 3.4" in html
    assert "O2.5 last5 4/5 (0.9)" in html
    assert "btts 4/5 both (0.8)" in html
    # rows without a tally render no chip (legacy fail-open)
    payload = _payload()
    for cand in payload["selectedTop39"]:
        cand.pop("tallyScore", None)
        cand.pop("tallyIndicators", None)
    html2 = _render(tmp_path, payload)
    assert "☑ tally" not in html2


def test_rationale_line_states_the_ranking_law(tmp_path):
    # [2026-09-19 — owner correction] The rationale line is fixed text: the
    # verdict from the engine, then the law that ranked the row. Pinned verbatim
    # so neither half can silently drift.
    #
    # [2026-10-02 STE] Rewritten. "tally-supremacy argmax" was internal jargon
    # and "candidate(s)" is a plural in parentheses, which rule N3 forbids. The
    # method is unchanged: ORACLE ranks 12 priority markets above all other
    # priced markets on the slate.
    html = _render(tmp_path)
    assert (
        "Data support: all indicators agree. Method: ORACLE ranks 12 priority "
        "markets above all other priced markets on the slate" in html
    )
    # the receipt behind the verdict: what the winning row beat, from the engine.
    assert "ORACLE compared 4 priced markets." in html
    assert "The second count is 2.1." in html
    assert "The difference is 1.3." in html


def test_rationale_line_reports_no_and_legacy_fallback(tmp_path):
    # Verdicts are engine-supplied, never assumed: a row with no verified tally
    # reads the disagreement and the fallback instead of silently claiming the
    # law ran.
    payload = _payload()
    for cand in payload["selectedTop39"]:
        cand["dataSupport"] = False
        cand["methodologyApplied"] = False
        cand.pop("tallyContext", None)
    html = _render(tmp_path, payload)
    assert "Data support: the indicators do not all agree." in html
    assert "ORACLE uses the expected value fallback" in html


def test_the_comparison_count_is_singular_when_it_is_one(tmp_path):
    # [STE N3] A count of one must read "1 priced market", never
    # "1 priced markets" and never "priced candidate(s)".
    payload = _payload()
    payload["selectedTop39"][0]["tallyContext"]["fixtureCandidates"] = 1
    html = _render(tmp_path, payload)
    assert "ORACLE compared 1 priced market." in html
    assert "candidate(s)" not in html


def test_grouped_multi_pick_fixture_shares_one_fixture_cell(tmp_path):
    html = _render(tmp_path)
    # Arsenal v Chelsea carries two positive-EV markets → grouped rowspan cell
    assert 'rowspan="2"' in html
    # Both grouped markets render, adjacent, without a duplicated fixture cell
    assert "Over 2.5" in html and "BTTS Yes" in html
    assert html.count("Arsenal v Chelsea") <= 2  # fixture cell + report summary


def test_pick_rows_cross_link_to_fixture_report_anchors(tmp_path):
    html = _render(tmp_path)
    # D4: the pick-row href and the report block id are the same slug
    assert 'href="#fxr-arsenal-v-chelsea"' in html
    assert 'id="fxr-arsenal-v-chelsea"' in html
    assert 'href="#fxr-barcelona-v-real-madrid"' in html
    assert 'id="fxr-barcelona-v-real-madrid"' in html


def test_reserves_section_renders_when_present(tmp_path):
    html = _render(tmp_path)
    assert "Just outside the Top-50" in html
    assert "Ajax v PSV" in html
    # Reserve ranks continue after the Top-39 (#40 for a 39-row slate is
    # generic; here the payload has 3 picks so the reserve is #4)
    assert "#4" in html


def test_reserves_section_omitted_when_empty(tmp_path):
    payload = _payload()
    payload["reserves"] = []
    html = _render(tmp_path, payload)
    assert "Just outside the Top-39" not in html


# ── [2026-09-03 owner directive] Full raw scraped data per fixture ──────────────

def _raw_fixture(home, away, league="Test League", markets=100):
    key = f"sr:match:{home[:4].lower()}"
    return {
        "key": key,
        "eventId": key,
        "home": home,
        "away": away,
        "league": league,
        "leagueId": None,
        "kickoff_utc": "2026-01-15T19:00:00Z",
        "marketCount": markets,
        "detail": {
            "eventId": key,
            "odds": {
                "1x2": {"home": "1.92", "draw": "3.78", "away": "4.26"},
                "ou25": {"over": "1.90", "under": "1.95"},
                "btts": {"yes": None, "no": None},
                "allMarkets": [
                    {
                        "id": "m1",
                        "desc": "Both halves over 1.5",
                        "group": "g1",
                        "specifier": None,
                        "outcomes": [{"id": "o1", "desc": "Over", "odds": "5.5"}],
                    }
                ],
            },
            "stats": {
                "form": {"home": {"last5": "WWLWW", "streak": 2}, "away": {"last5": "DLLLL", "streak": 0}},
                "standings": {
                    "home": {"pos": 1, "points": 30, "w": 9, "d": 3, "l": 2, "gf": 20, "ga": 10, "diff": 10},
                    "away": {"pos": 5, "points": 18, "w": 5, "d": 3, "l": 6, "gf": 14, "ga": 16, "diff": -2},
                },
                "goals": {"homeScored": 2.0, "homeConceded": 1.0, "awayScored": 1.4, "awayConceded": 1.6},
                "overunder": {
                    "home": {"over15_pct": 0.8, "over25_pct": 0.6, "over35_pct": 0.0, "ht_over05_pct": 0.6, "ht_over15_pct": 0.2},
                    "away": {"over15_pct": 0.4, "over25_pct": 0.2, "over35_pct": 0.0, "ht_over05_pct": 0.4, "ht_over15_pct": 0.2},
                },
                "xg": {
                    "home": {"xgf": 1.3687, "xga": 1.4092, "src": "understat", "venueXgf": 1.4, "venueXga": 0.9, "venueN": 8},
                    "away": {"xgf": 1.8, "xga": 1.7, "src": "understat"},
                },
                "h2h": {"total": 10, "home_wins": 5, "away_wins": 3, "draws": 2, "recent": ["0-1", "1-0"]},
                "congestion": {"home": {"rest_days": 5.08, "next_days": 4.02}, "away": {"rest_days": 3.98, "next_days": 3.92}},
                "scoringConceding": {
                    "home": {"matches": 1, "scored_avg": 2.0, "conceded_avg": 1.0, "btts_rate": 1.0, "failed_to_score_rate": 0.0, "scoring_1h_rate": 1.0, "goals_1h_avg": 1.0, "clean_sheet_rate": 0.0},
                    "away": {"matches": 1, "scored_avg": 0.0, "conceded_avg": 0.0, "btts_rate": 0.0, "failed_to_score_rate": 1.0, "scoring_1h_rate": 0.0, "goals_1h_avg": 0.0, "clean_sheet_rate": 1.0},
                },
                "disciplinary": {"home": {"yellow_avg": 2.0, "red_avg": 0.0, "total_avg": 2.0}, "away": {"yellow_avg": 3.0, "red_avg": 0.0, "total_avg": 3.0}},
                "squadAverages": {"home": {"avg_age": 24.7, "avg_height_cm": 181.6, "avg_weight_kg": 74.7}, "away": {"avg_age": 26.2, "avg_height_cm": 181.4, "avg_weight_kg": 75.3}},
                "venue": {"name": "Reale Arena", "city": "San Sebastian", "country": "Spain", "capacity": 32000},
                "availability": {"home": {"idx": 0.47, "keyPlayerPresent": 1}, "away": {"idx": 0.34, "keyPlayerPresent": 1}},
                "weather": {"tempC": 21},
                "referee": {"name": "Ref R"},
                "liveInjuries": [{"team": "home"}],
                "commentary": ["Celta have lost none of their last 5 away matches."],
                "marketDepth": 1386,
                "venueSplitUsed": True,
                "topAssists": [{"player": "Play Er", "assists": 5}],
            },
            "statscoverage": {"complexstat": True, "livetable": False, "headtohead": True},
        },
    }


def _payload_with_raw():
    payload = _payload()
    payload["rawFixtures"] = [
        _raw_fixture("Arsenal", "Chelsea"),
        _raw_fixture("Everton", "Brighton"),
    ]
    return payload


def test_all_scraped_fixtures_render_full_raw_data(tmp_path):
    html = _render(tmp_path, _payload_with_raw())
    assert "All scraped fixtures (2)" in html
    assert "fr-rawstats" in html and "fr-rawodds" in html
    for label in (
        "Scoring/conceding",
        "Disciplinary",
        "Squad averages",
        "Venue",
        "Team sheet data",
        "Weather",
        "Referee",
        "Live injuries",
        # [2026-10-04 STE] Renamed from "O/U hit-rate": "hit-rate" is a compound
        # outside the dictionary and rule W1 fired on it once per fixture.
        # "Over/Under rate" is the report's own technical name plus the word the
        # same row already used.
        "Over/Under rate",
        "Rest days",
        "Which data came in",
        "All markets from the scrape",
        "Raw scrape data, nothing omitted",
        "Additional scraped fields (catch-all)",
    ):
        assert label in html
    # every scraped fixture gets its own dropdown, engine-analyzed or not
    assert html.count('class="fr"') >= 2
    assert "Everton v Brighton" in html


def test_raw_fixture_without_engine_report_still_renders(tmp_path):
    payload = _payload_with_raw()
    payload["rawFixtures"].append(_raw_fixture("Rouen", "Valenciennes", league="Ligue 3"))
    html = _render(tmp_path, payload)
    assert "Rouen v Valenciennes" in html
    assert "No engine analysis" in html
    assert "ORACLE found no news for this match" in html


# ── [2026-09-06 C10b/D16] audit-table parity with the engine manifest ──────────
# The renderer reads engine_stats_consumption.json (exported from the engine's
# ENGINE_STATS_CONSUMPTION by export_engine_stats.mjs) so the card's
# Data-Consumption Audit can never drift from the manifest again. This test
# asserts the rendered HTML actually mirrors every key/tier in that JSON.


def test_audit_table_mirrors_engine_manifest(tmp_path):
    import json as _json

    manifest_path = (
        pathlib.Path(__file__).resolve().parents[1]
        / "packages"
        / "runtime"
        / "scripts"
        / "engine_stats_consumption.json"
    )
    assert manifest_path.exists(), "engine_stats_consumption.json must be exported by export_engine_stats.mjs"
    manifest = _json.loads(manifest_path.read_text(encoding="utf-8"))

    html = _render(tmp_path, _payload_with_raw())
    # The audit table renders one row per manifest key
    for key in manifest:
        assert has_tag(html, "td", key), f"audit row missing for manifest field {key}"

    # Every price/gate field is marked computational ("YES — prices/gates")
    consumed = {k for k, t in manifest.items() if t in ("price", "gate")}
    yes_badges = html.count("class=\"audit-ok\"")
    assert yes_badges == len(consumed), (
        f"expected {len(consumed)} computational badges (price/gate), got {yes_badges}"
    )
    # And the honest dormant/report-only counts stay visible
    for key, tier in manifest.items():
        badge = {"price": "YES — prices markets", "gate": "YES — gates/vetoes/DQS",
                 "report": "report only", "none": "NO — dormant"}[tier]
        assert has_tag(html, "td", f" {badge}") or has_tag(html, "td", badge), (
            f"{key} badge {badge} missing"
        )


def test_audit_consumed_count_matches_manifest(tmp_path):
    import json as _json

    manifest_path = (
        pathlib.Path(__file__).resolve().parents[1]
        / "packages"
        / "runtime"
        / "scripts"
        / "engine_stats_consumption.json"
    )
    manifest = _json.loads(manifest_path.read_text(encoding="utf-8"))
    expected = sum(1 for _, t in manifest.items() if t in ("price", "gate"))
    html = _render(tmp_path, _payload_with_raw())
    # [2026-10-02 STE] The summary line was rewritten to "N/M acquired field
    # groups set a price or a gate." The count and the total are unchanged.
    import re as _re

    match = _re.search(
        r"<b>(\d+)/(\d+)</b> acquired field groups set a price or a gate", html
    )
    assert match, "consumed-count summary missing"
    got, total = int(match.group(1)), int(match.group(2))
    assert total == len(manifest)
    assert got == expected, f"card shows {got}/{total} but manifest consumption is {expected}/{total}"


def test_old_payload_without_raw_fixtures_degrades(tmp_path):
    html = _render(tmp_path)
    assert "All scraped fixtures (2)" in html
    # the CSS defines the class; the RENDERED raw-stats div must be absent
    assert '<div class="fr-rawstats">' not in html


# ── [2026-09-05 Phase 0 — size + delivery] compact script-tag raw dump ─────────

QC_PATH = f".tmp/reports/oracle-top39-qc-{DATE}.json"


def _render_with_qc(tmp_path, payload=None):
    """Render and also return the QC artifact and the language report."""
    payload = payload if payload is not None else _payload()
    base = tmp_path / ".tmp"
    base.mkdir(parents=True, exist_ok=True)
    (base / f"top39_final_{DATE}.json").write_text(json.dumps(payload), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), DATE],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=60,
    )
    assert proc.returncode == 0, f"renderer failed: {proc.stdout}\n{proc.stderr}"
    html = untagged(
        (tmp_path / ".tmp" / "reports" / f"oracle-top39-bets-{DATE}.html").read_text(
            encoding="utf-8"
        )
    )
    qc = json.loads((tmp_path / QC_PATH).read_text(encoding="utf-8"))
    return html, qc


def test_raw_dump_is_compact_script_tag_per_fixture(tmp_path):
    html, qc = _render_with_qc(tmp_path, _payload_with_raw())
    # every scraped fixture's dump is a compact <script type="application/json">
    assert html.count('type="application/json"') >= 2


def test_confluence_indicator_chips_render_with_evidence_tooltip(tmp_path):
    # [2026-09-07 — P4.1] The confluence counters ride on the candidate; the
    # card must show the evidence volume ("goals 5/6", "corners 4/5") with the
    # per-indicator evidence verbatim in the tooltip.
    payload = _payload()
    payload["selectedTop39"][0]["goalConfluence"] = {
        "count": 5,
        "detail": ["real xG", "FT 3.1 avg", "BTTS rates", "SOT attack", "O2.5 base"],
    }
    payload["selectedTop39"][0]["cornerConfluence"] = {
        "count": 4,
        "detail": ["total 10.2", "home 6.2", "away 5.4", "corner history"],
    }
    html = _render(tmp_path, payload)
    assert "🎯 goals 5/6" in html
    assert "⚑ corners 4/5" in html
    assert "real xG" in html  # tooltip evidence, verbatim
    assert "corner history" in html


def test_confluence_chips_omitted_when_counters_absent(tmp_path):
    # No confluence fields → no confluence chips (and no fabricated "0/6"
    # rows). The CSS class string exists in the stylesheet regardless — assert
    # on the rendered chip MARKUP, not the class name. The tally receipt chip
    # IS present here: the payload's candidates carry tallyScore (the engine's
    # primary selection key), so this test strips it to isolate the omission.
    payload = _payload()
    for cand in payload["selectedTop39"]:
        cand.pop("tallyScore", None)
        cand.pop("tallyIndicators", None)
    html = _render(tmp_path, payload)
    assert 'class="tp-conf' not in html
    assert "goals 0/6" not in html
    assert "corners 0/5" not in html


def test_ht_and_news_chips_render(tmp_path):
    # [2026-09-07 — P6] HT confluence chip (Batch 3 counter, max 3 indicators)
    # and news-evidence chips (P5 stamp): confirmed news shows the ✓ mark; a
    # conflicting source shows an explicit CONFLICT chip, never neutral.
    payload = _payload()
    payload["selectedTop39"][0]["fhConfluence"] = {
        "count": 3,
        "detail": ["FH share ≥55%", "FH both ≥45%", "home FT×FH"],
    }
    payload["selectedTop39"][0]["newsEvidence"] = {
        "count": 4,
        "conflicts": 0,
        "stale": 0,
        "unverified": 0,
        "supported": True,
    }
    payload["selectedTop39"][1]["newsEvidence"] = {
        "count": 3,
        "conflicts": 1,
        "stale": 0,
        "unverified": 0,
        "supported": False,
    }
    html = _render(tmp_path, payload)
    assert "⏱ HT 3/3" in html
    assert "FH share ≥55%" in html  # tooltip evidence, verbatim
    assert "📰 news ×4 ✓" in html
    assert "📰 news ×3 CONFLICT" in html


def test_news_chips_omitted_when_news_absent(tmp_path):
    # No newsEvidence → no candidate news chip; the fixture-report section has
    # its own "News intelligence" block (pre-existing), so scope to the card.
    html = _render(tmp_path)
    assert "📰 news ×" not in html
    assert "⏱ HT" not in html


def test_raw_dump_compact_no_pretty_print(tmp_path):
    html, qc = _render_with_qc(tmp_path, _payload_with_raw())
    # the 5×-quote-inflating HTML-escaped <pre> form is GONE
    assert '<div class="fr-rawjson"><pre>' not in html
    # compact separators: the embedded payload has no pretty-print line breaks
    for block in re.findall(
        r'<script type="application/json"[^>]*>(.*?)</script>', html, re.DOTALL
    ):
        assert "\n " not in block and "\n}" not in block
    assert qc["assertions"]["rawDumpCompact"] is True


def test_raw_dump_is_valid_json_immune_to_script_breakout(tmp_path):
    payload = _payload_with_raw()
    # a scraped payload that literally contains a </script> sequence must not
    # break the embedding — "<\/" is valid JSON and cannot close the element
    payload["rawFixtures"][0]["detail"]["odds"]["allMarkets"][0]["desc"] = (
        "Evil </script> market"
    )
    html, qc = _render_with_qc(tmp_path, payload)
    assert "<\\/script>" in html
    # exactly one REAL closing tag per embedded block (2 fixtures → 2 scripts,
    # none injected by payload content)
    assert html.count("</script>") <= html.count('<script type="application/json"')
    assert qc["assertions"]["rawDumpCompact"] is True


def test_qc_reports_html_bytes_under_50mb(tmp_path):
    _, qc = _render_with_qc(tmp_path, _payload_with_raw())
    # [2026-09-12 split-aware] the single-file size keys are INFORMATIONAL now —
    # the gating assertion is deliverablePartsUnder50Mb (every part must fit).
    assert qc["informational"]["htmlBytesUnder50Mb"] is True
    assert qc["informational"]["withinTelegramBudget"] is True
    assert qc["assertions"]["deliverablePartsUnder50Mb"] is True
    assert qc["qcPass"] is True
    # the full data is still embedded per fixture (nothing-omitted, owner rule)
    assert qc["assertions"]["rawJsonDumpRendered"] is True


# ── [2026-09-05 Phase 1 — owner decision 4] T3 fillers + stake caps ────────────

def test_t3_filler_flag_and_stake_render_inline(tmp_path):
    payload = _payload()
    payload["selectedTop39"][0]["fillerTier3"] = True
    payload["selectedTop39"][0]["stakePct"] = 0.25
    payload["selectedTop39"][0]["stakeCapPct"] = 0.25
    html = _render(tmp_path, payload)
    # [2026-09-19 re-scope] fillerTier3 is no longer "included to reach the 50
    # slate" (the slate pads with nothing) — it renders as an honest LOW-TIER
    # stake warning instead.
    assert "LOW-TIER" in html
    assert "T3 FILLER" not in html
    assert "stake 0.25%" in html and "(cap 0.25%)" in html


# ── [2026-09-05 Phase 3] renderer audit + INSUFFICIENT markers ─────────────────

def test_data_consumption_audit_renders_and_acquired_marks_present(tmp_path):
    payload = _payload_with_raw()  # 2 raw fixtures with goals/scoringConceding/etc
    html, _ = _render_with_qc(tmp_path, payload)
    assert "Data-Consumption Audit" in html
    # [2026-10-02 STE] The heading lost its arrow, which was internal notation.
    assert "scraped field and engine use" in html
    # the audit rows must contain the manifest markers + the acquired marks
    assert "prices markets" in html or "gates/vetoes/DQS" in html
    assert "✅" in html
    assert "NO — dormant" in html
    # the key pricing inputs appear
    assert "goals" in html and "corners" in html and "cards" in html


def test_thin_sample_round_trip_render_marks_insufficient(tmp_path):
    payload = _payload_with_raw()
    # force the raw fixture's scoringConceding to a 1-match sample
    st = payload["rawFixtures"][0]["detail"]["stats"]
    st["scoringConceding"]["home"]["matches"] = 1
    st["scoringConceding"]["away"]["matches"] = 1
    st["standings"] = {"home": {"played": 1}, "away": {"played": 1}}
    st["recentMatchDetails"] = {"home": [], "away": []}
    html = _render(tmp_path, payload)
    # [2026-09-19 tally-supremacy — owner directive] the INSUFFICIENT (n<3)
    # stamp is gone; thin samples render as plain evidence text instead.
    assert "INSUFFICIENT (n<3)" not in html
    assert "sample n=1 / 1" in html


# ── [2026-09-24 Q3-B4 — absent-data INSUFFICIENT markers] ─────────────────────
# The 09-23 external review named five scrape fields that are near-universally
# absent (xG, squad availability, weather, referee, live injuries) and were
# SILENTLY OMITTED from the report. Absent ≠ thin: thin-sample data counts at
# shrink weight per the 2026-09-19 directive (pinned above); a field the
# scrape never captured must say so on the card, not vanish.

def _strip_fixture_stats(payload, keep=()):
    """Remove every review-named absent field from rawFixtures[0] stats."""
    st = payload["rawFixtures"][0]["detail"]["stats"]
    for k in ("xg", "availability", "weather", "referee", "liveInjuries"):
        if k not in keep:
            st.pop(k, None)
    return st


def test_absent_scrape_fields_render_insufficient_markers(tmp_path):
    payload = _payload_with_raw()
    _strip_fixture_stats(payload)
    html = _render(tmp_path, payload)
    for label in (
        "xG (INSUFFICIENT)",
        "Team sheet data (INSUFFICIENT)",
        "Weather (INSUFFICIENT)",
        "Referee (INSUFFICIENT)",
        "Live injuries (INSUFFICIENT)",
    ):
        assert label in html
    assert "INSUFFICIENT — not captured in scrape" in html
    # the markers use their own row class (never the plain evidence rows)
    assert 'class="fr-rawstats-row fr-insufficient"' in html


def test_present_fields_never_carry_insufficient_marker(tmp_path):
    # the full _raw_fixture above DOES capture all five — no marker may fire.
    html = _render(tmp_path, _payload_with_raw())
    assert "(INSUFFICIENT)" not in html
    assert "INSUFFICIENT — not captured in scrape" not in html
    # marker ROWS are absent (assert on the row markup, not the bare class
    # stem — the stylesheet defines .fr-rawstats-row.fr-insufficient /
    # .fr-insufficient-stamp unconditionally, so those strings ship regardless).
    assert 'fr-rawstats-row fr-insufficient"' not in html
    assert "fr-insufficient-stamp" in html  # the CSS class ships regardless


def test_partially_absent_fixture_marks_only_missing(tmp_path):
    payload = _payload_with_raw()
    _strip_fixture_stats(payload, keep=("xg", "weather"))
    html = _render(tmp_path, payload)
    assert "xG (INSUFFICIENT)" not in html
    assert "Weather (INSUFFICIENT)" not in html
    for label in (
        "Team sheet data (INSUFFICIENT)",
        "Referee (INSUFFICIENT)",
        "Live injuries (INSUFFICIENT)",
    ):
        assert label in html


def test_absent_markers_never_touch_sample_evidence_line(tmp_path):
    # the markers must not resurrect the removed n<3 stamp on thin samples.
    payload = _payload_with_raw()
    st = _strip_fixture_stats(payload)
    st["scoringConceding"]["home"]["matches"] = 1
    st["scoringConceding"]["away"]["matches"] = 1
    html = _render(tmp_path, payload)
    assert "INSUFFICIENT (n<3)" not in html
    assert "sample n=1 / 1" in html
    assert "Live injuries (INSUFFICIENT)" in html


# ── [2026-09-05 Phase 6 — news cleanup] one headline per row ────────────────────

def _news_payload():
    """A 5-headline enrich_news-style joined summary (" | " separator) on the
    engine's fixtureReports[0].newsIntel.home row."""
    payload = _payload()
    payload["fixtureReports"][0]["newsIntel"] = {
        "home": [
            {
                "source": "rss-lake",
                "date": "2026-01-15T08:00:00Z",
                "polarity": "negative",
                "summary": (
                    "Arsenal star ruled out of Chelsea clash with hamstring injury"
                    " | Transfer wrap: Arsenal chase January signing"
                    " | Premier League: 10 talking points"
                    " | Arsenal boss confirms double injury boost"
                    " | Match preview: Arsenal v Chelsea"
                ),
            }
        ],
        "away": [],
    }
    return payload


def test_news_rows_render_one_headline_per_row_top3(tmp_path):
    html = _render(tmp_path, _news_payload())
    # 5 joined headlines → 5 rendered rows: 3 open (top-3 ranked) + 2 collapsed
    assert html.count('class="fr-news-row"') == 5
    # the most side-relevant headline (team name + availability keywords) leads
    assert "ruled out of Chelsea clash with hamstring injury" in html
    # the overflow is collapsed behind a single +N more row
    assert "+2 more headlines" in html
    assert "fr-news-more" in html
    # the joined blob never survives as one row
    assert "injury | Transfer wrap" not in html
    # the source badge is kept on every row
    assert "<b>rss-lake</b>" in html


def test_news_entity_decoded_once_no_double_escape(tmp_path):
    payload = _news_payload()
    payload["fixtureReports"][0]["newsIntel"]["home"][0]["summary"] = (
        "Chiesa &amp; Endo left out of the squad"
    )
    html = _render(tmp_path, payload)
    # the stored entity decodes exactly once — esc() re-escapes for HTML, so
    # the reader sees "&" and the markup never contains "&amp;amp;"
    assert "Chiesa &amp; Endo" in html
    assert "&amp;amp;" not in html


def test_news_long_headline_never_truncates_mid_word(tmp_path):
    payload = _news_payload()
    # 40 words of exactly 10 letters → any mid-word cut would leave a partial
    # token; the word-boundary clip must end on a whole word + ellipsis
    long_headline = " ".join(["abcdefghij"] * 40)
    payload["fixtureReports"][0]["newsIntel"]["home"][0]["summary"] = long_headline
    html = _render(tmp_path, payload)
    row = re.search(r'<div class="fr-news-row">(.*?)</div>', html, re.DOTALL)
    assert row, "no rendered news row found"
    text = re.sub(r"<[^>]+>", "", row.group(1))
    headline = text.split("— ", 1)[1].strip()
    assert headline.endswith("…")
    tokens = headline[:-1].strip().split()
    assert tokens, "clipped headline is empty"
    assert all(len(t) == 10 for t in tokens), f"mid-word cut: {tokens[-1]}"


# ── [2026-09-28 Episode-1 E1b/G1/G2/G3] Census panels in delivered HTML ──────
# The four report-only panels must QUOTE their artifact censuses verbatim when
# present, and render the stated "Not computed this run" absence (never an
# empty table) when the artifact key is missing — the same law as the
# mdScreenCensus passthrough in top39Pipeline.ts.

def _payload_with_censuses():
    payload = _payload()
    payload["mdScreenCensus"] = {
        "mode": "on",
        "fixturesScreened": 116,
        "excluded": 22,
        "flaggedOnly": 44,
        "htInferred": 832,
        "allLost": 0,
        "rules": {"MD-TOTAL-HARD": 22},
        "fixtures": [
            {
                "fixture": "Alpha v Beta",
                "excluded": 2,
                "htInferred": 1,
                "allLost": False,
            }
        ],
    }
    payload["priceIntegrityCensus"] = {
        "mode": "shadow",
        "tolPp": 5,
        "fixturesChecked": 10,
        "candidateLegsChecked": 107,
        "fixedKeyLegsChecked": 0,
        "matched": 107,
        "mismatched": 0,
        "unmirrored": 3,
        "quarantined": [],
        "mismatchByMarketType": {},
        "fixtures": [],
    }
    payload["divergenceReport"] = {
        "mode": "shadow",
        "candidatesExamined": 107,
        "blindSpotCount": 0,
        "strongBlindSpotCount": 0,
        "bars": {"blindSpotPp": 10, "strongPp": 15, "minN": 3},
        "summary": {"meanAbsEdgePp": 4.2},
        "marketGroupsRanked": [
            {
                "marketClass": "Total O/U",
                "leagueFamily": "Ettan",
                "group": ["Total O/U", "Ettan", "Over/Under 2.5"],
                "n": 5,
                "meanAbsEdgePp": 6.1,
                "exploitability": 30.5,
            }
        ],
        "blindSpots": [],
        "byFamilyMatrix": [
            {
                "leagueFamily": "Ettan",
                "marketClass": "Total O/U",
                "n": 5,
                "meanAbsEdgePp": 6.1,
                "exploitability": 30.5,
            }
        ],
    }
    payload["nullMapCensus"] = {
        "mode": "shadow",
        "fixturesAudited": 159,
        "meanCoverageShare": 0.308,
        "noGoalsSourceCount": 135,
        "missingByField": {"playerAvailability": 42},
        "fixtures": [
            {
                "fixture": "Gamma v Delta",
                "presentCount": 3,
                "fieldCount": 14,
                "noGoalsSource": True,
            }
        ],
    }
    payload["tailGuardedRows"] = 7
    payload["governance"] = {
        "coverage": {
            "sidecar": 478,
            "reported": 4,
            "analyzed": 2,
            "skipped": 474,
            "byStatus": {"ANALYZED": 2, "GATE_VETOED": 1, "INSUFFICIENT_DATA": 1},
        },
        "quarantine": {"enforced": False, "count": 0, "rows": []},
        "outlierRankEffect": {
            "screened": 116,
            "excluded": 22,
            "flaggedOnly": 44,
            "allLost": 0,
            "affectedBoardedRows": [
                {"fixture": "Alpha v Beta", "market": "Over 2.5 Goals", "excluded": 2, "htInferred": 1}
            ],
        },
        "priceIntegrity": {"mode": "shadow", "checked": 107, "matched": 107, "mismatched": 0},
        "harness": {
            "mode": "shadow",
            "verdict": "PASS",
            "v1": "5/5 matched · 0 skipped",
            "vPi": "PASS 5/5",
            "vDiv": "PASS 1 groups",
            "vNull": "PASS tail-guarded on board: 0",
            "v3": "PENDING",
        },
        "funnel": {"enumerated": 3155, "pricedEligible": 89, "viableDeduped": 84, "shipped": 28},
        "combosOnBoard": 3,
        "unavailability": ["player props unavailable — documented, never replaced by a prior"],
        "statements": {
            "precision": "Round only at display",
            "independence": "assumes leg independence",
            "antiDrift": "cross-reference only",
        },
    }
    return payload


def test_episode1_census_panels_quote_artifacts_verbatim(tmp_path):
    html = _render(tmp_path, _payload_with_censuses())
    # E1b — Feed-Corruption Census
    assert "Feed-Corruption Census" in html
    assert "<b>116</b> screened" in html
    assert "MD-TOTAL-HARD" in html
    assert "Alpha v Beta" in html
    # G1 — Price Integrity (shipped vs catalogue, incl. mode + tolerance)
    assert (
        "Price Integrity — shipped vs catalogue (shadow, tol 5pp)" in html
    )
    assert "<b>107</b> candidate legs" in html
    assert "<b>3</b> unmirrored" in html
    # G3 — Mispricing Report
    assert "Mispricing Report — model vs book (shadow)" in html
    assert "<b>107</b> priced" in html
    # [2026-10-04 STE] This panel's lead paragraph was one run of abbreviations
    # ("mean|edge| 4.2pp · bars blind over 10pp, minN=3") and fired W1 nine
    # times and J1 twice. The numbers are unchanged; the words are now sentences
    # with the unit spelled out, and the bars are named.
    assert "The mean edge is <b>4.2</b> percentage points" in html
    assert "Over/Under 2.5" in html  # ranked group row quoted verbatim
    assert "No group met the smallest number of matches" in html
    # EP2-10 — structural cross-tab quoted verbatim (family × class)
    assert "Structural patterns — family × class (top 10)" in html
    assert "The durable edge map uses only evidence about the book" in html
    # G2 — Null Map (+ tail-guard count from the top-level key)
    assert "Null Map — granular coverage (shadow)" in html
    assert "<b>159</b> audited" in html
    assert "tail-guarded rows: <b>7</b>" in html
    assert "playerAvailability" in html
    assert "NO GOALS SOURCE" in html
    # EP2-11 — Governance panel quotes the census verbatim
    assert "Governance — coverage, quarantine, honesty statements" in html
    assert "sidecar <b>478</b>" in html
    assert "reported <b>4</b>" in html
    assert "skipped <b>474</b>" in html
    assert "GATE_VETOED 1" in html
    assert "Alpha v Beta" in html
    assert "assumes leg independence" in html
    assert "player props unavailable" in html


def test_episode1_panels_state_absence_when_censuses_missing(tmp_path):
    # Flag-off run: none of the four artifact keys exist → each panel must
    # still render its title with the honest one-line absence (4 total),
    # never an empty table or a missing section.
    html = _render(tmp_path)  # default payload carries no census keys
    assert "Feed-Corruption Census" in html
    assert "Price Integrity" in html
    assert "Mispricing Report" in html
    assert "Null Map" in html
    # 4 census panels + EP2-6 shadow-census + EP2-8 staking + EP2-11 governance, absent.
    assert html.count("Not computed this run") == 7


def test_governance_panel_omits_details_on_pre_ep2_11_payload(tmp_path):
    # [EP2-11] Fail-open: an artifact without `governance` renders the title
    # with the honest one-line absence — never invented numbers.
    payload = _payload_with_censuses()
    del payload["governance"]
    html = _render(tmp_path, payload)
    assert "Governance" in html
    assert "governance census absent" in html
    assert "sidecar <b>" not in html


def test_mispricing_panel_omits_matrix_on_pre_ep2_10_payload(tmp_path):
    # [EP2-10] Fail-open: an artifact without `byFamilyMatrix` renders the
    # ranked table + stated blind-spot zero exactly as before — no empty
    # matrix table, no invented pattern.
    payload = _payload_with_censuses()
    del payload["divergenceReport"]["byFamilyMatrix"]
    html = _render(tmp_path, payload)
    assert "Mispricing Report — model vs book (shadow)" in html
    assert "Over/Under 2.5" in html
    assert "Structural patterns" not in html


def test_harness_badge_renders_vpi_vdiv_vnull_when_present(tmp_path):
    # [EP2-3] A payload carrying the harness verdict with the new rule
    # summaries renders each rule's line with live values.
    payload = _payload()
    payload["validationHarness"] = {
        "verdict": "PASS",
        "mode": "shadow",
        "quarantineEnforced": False,
        "quarantine": [],
        "checks": [],
        "v1": {"matched": 5, "sampled": 5, "skipped": 0},
        "v3": "PENDING",
        "vPi": {"status": "PASS", "matched": 5, "mismatched": 0, "skipped": 0},
        "vDiv": {"status": "PASS", "groupsChecked": 69},
        "vNull": {"status": "PASS", "tailGuardedOnBoard": 0},
    }
    html = _render(tmp_path, payload)
    # [2026-10-03 STE] The harness panel is now sentences rather than a machine
    # receipt. Each assertion below checks that a specific number from the
    # payload reaches the reader, which is the property the test always cared
    # about; only the wording around the number changed.
    assert "Self-check: passed" in html
    assert "ORACLE ran the count again on 2 paths." in html
    assert "5 of 5 rows matched exactly." in html
    assert "ORACLE checked the prices again." in html
    assert "5 prices matched." in html
    assert "0 prices did not match." in html
    assert "0 prices had no data to check." in html
    assert "ORACLE checked the league groups again." in html
    assert "The check covered 69 groups." in html
    assert "ORACLE checked the absent values again." in html
    assert "0 rows use the floor for low goal scores." in html


def test_harness_badge_degrades_when_new_summaries_absent(tmp_path):
    # [EP2-3] A pre-EP2-3 payload (no vPi/vDiv/vNull keys) still renders the
    # badge with SKIP defaults — never a crash, never a guessed PASS.
    #
    # [2026-10-03 STE] The all-caps SKIP is now written out, so the assertion
    # counts the sentence. What it protects is unchanged: a missing key must
    # read as "not checked", never as a silent pass.
    payload = _payload()
    payload["validationHarness"] = {
        "verdict": "PASS",
        "mode": "shadow",
        "quarantineEnforced": False,
        "quarantine": [],
        "checks": [],
        "v1": {"matched": 5, "sampled": 5, "skipped": 0},
        "v3": "PENDING",
    }
    html = _render(tmp_path, payload)
    assert "Self-check: passed" in html
    assert html.count("was not checked") >= 3


def test_kickoff_gate_header_and_column_render_when_stamped(tmp_path):
    # [EP2-7] A stamped payload renders the still-to-play split plus the
    # per-row bettable-by deadline.
    payload = _payload()
    payload["kickoffGate"] = {
        "nowUtc": "2026-01-15T09:00:00Z",
        "bufferMin": 45,
        "boarded": 3,
        "stillToPlay": 2,
        "skippedStarted": 1,
    }
    payload["selectedTop39"][0]["kickoffUtc"] = "2026-01-15T15:00:00Z"
    payload["selectedTop39"][0]["bettableByUtc"] = "2026-01-15T14:15:00Z"
    payload["selectedTop39"][0]["stillToPlay"] = True
    html = _render(tmp_path, payload)
    assert "Kickoff gate" in html
    assert "Still to play: <b>2/3</b>" in html
    assert "skipped started: <b>1</b>" in html
    assert "Bettable by" in html
    assert "by 2026-01-15 14:15" in html


def test_kickoff_gate_states_absence_when_unstamped(tmp_path):
    # [EP2-7] A pre-EP2-7 payload (no kickoffGate key, no row stamps) states
    # the absence — header line present, column cells em-dashes.
    html = _render(tmp_path)
    assert "Kickoff gate" in html
    assert "Not stamped this run" in html
    assert "Bettable by" in html


def test_variance_column_and_mix_render_when_stamped(tmp_path):
    # [EP2-9] Stamped rows render the band cell; the mix line counts them.
    payload = _payload()
    payload["selectedTop39"][0]["varianceBand"] = "low"
    payload["selectedTop39"][1]["varianceBand"] = "med"
    payload["selectedTop39"][2]["varianceBand"] = "high"
    html = _render(tmp_path, payload)
    assert "Variance" in html
    assert '<td class="tp-var">low</td>' in html
    assert '<td class="tp-var">med</td>' in html
    assert '<td class="tp-var">high</td>' in html
    assert "Variance by band" in html
    assert "low <b>1</b>" in html
    assert "med <b>1</b>" in html
    assert "high <b>1</b>" in html


def test_variance_states_absence_when_unstamped(tmp_path):
    # [EP2-9] ORACLE_VARIANCE_BAND off ⇒ no row carries the key: the mix
    # line states the absence and every cell is an em-dash.
    html = _render(tmp_path)
    assert "Variance by band" in html
    assert "Not stamped this run (ORACLE_VARIANCE_BAND off)" in html
    assert '<td class="tp-var">—</td>' in html


def test_corr_column_and_evidence_block_render_when_stamped(tmp_path):
    # [EP2-5a] A stamped row shows n/total in the Corr column and opens an
    # evidence block quoting its reason strings.
    payload = _payload()
    payload["selectedTop39"][0]["corroborationCount"] = 3
    payload["selectedTop39"][0]["corroborationTotal"] = 7
    payload["selectedTop39"][0]["corroborationReasons"] = [
        "H2H overs trend",
        "venue scoring rates",
        "real xG data",
    ]
    html = _render(tmp_path, payload)
    assert "Corr" in html
    assert '<td class="tp-corr">3/7</td>' in html
    assert '<details class="tp-evidence">' in html
    assert "H2H overs trend" in html


def test_corr_states_absence_when_unstamped(tmp_path):
    # A row with no corroboration count states the absence in both the column and
    # the evidence block, never a guessed count.
    #
    # [2026-10-02 STE] The evidence line was "no reason strings stamped
    # (pre-EP2-5a row)". The parenthetical is a build tag a reader cannot
    # resolve, and "stamped" is not a word the report uses. It is now a sentence
    # that says what is missing.
    html = _render(tmp_path)
    assert '<td class="tp-corr">—</td>' in html
    assert "ORACLE did not write a reason for this count." in html


def _policy_payload():
    payload = _payload()
    payload["boardPolicyCensus"] = {
        "mode": "shadow",
        "n": 39,
        "seen": 5,
        "boarded": 2,
        "byTier": {"A": 1, "B": 1, "C": 0},
        "byLeagueFamily": {"Premier League": 2},
        "droppedByReason": {"tier_bar": 2, "slate_full": 1},
        "droppedByCorr": 0,
        "goalsShare": 0.5,
        "rows": [
            {"key": "a|b", "market": "Over 2.5", "policyTier": "A", "boardSlot": 1},
            {"key": "c|d", "market": "Double Chance 1X", "policyTier": "B", "boardSlot": 2},
        ],
        "dropped": [],
    }
    return payload


def test_board_policy_panel_renders_shadow_census(tmp_path):
    # [EP2-6] The shadow census panel quotes the census: tier split, slots,
    # drop reasons, league families.
    html = _render(tmp_path, _policy_payload())
    assert "Selection Policy version 2 — shadow census" in html
    assert "would board <b>2</b>" in html
    assert "A: <b>1</b>" in html
    assert "Over 2.5" in html
    assert "the tier was not allowed" in html
    assert "Premier League 2" in html


def test_board_policy_panel_renders_on_census_with_boards_verb(tmp_path):
    # [EP2-6 S3] mode=on renders the same census with "boards" (it drove the board).
    payload = _policy_payload()
    payload["boardPolicyCensus"]["mode"] = "on"
    html = _render(tmp_path, payload)
    assert "Selection Policy version 2 — on census" in html
    assert "boards <b>2</b>" in html


def test_board_policy_panel_states_absence_when_off(tmp_path):
    # [EP2-6] ORACLE_SELECTION_V2 off ⇒ stated absence, never an empty table.
    html = _render(tmp_path)
    assert "Selection Policy version 2 (shadow census)" in html
    assert "Not computed this run (ORACLE_SELECTION_V2 off)" in html


def _slip_payload():
    payload = _payload()
    payload["slipPolicy"] = {
        "mode": "shadow",
        "singles": [
            {"fixture": "A v B", "market": "Over 1.5 Goals", "odds": 1.22, "corroborationCount": 5, "varianceBand": "low", "stakePct": 1.0},
            {"fixture": "C v D", "market": "Over 1.5 Goals", "odds": 1.25, "corroborationCount": 4, "varianceBand": "low", "stakePct": 1.0},
        ],
        "builders": [
            [
                {"fixture": "E v F", "market": "Over 2.5 Goals", "odds": 2.0, "corroborationCount": 4, "varianceBand": "med", "stakePct": 0.5},
                {"fixture": "G v H", "market": "BTTS Yes", "odds": 1.8, "corroborationCount": 3, "varianceBand": "med", "stakePct": 0.5},
            ]
        ],
        "builderOdds": [3.6],
        "flatFractionPct": 2,
        "extraTickets": [
            {
                "label": "Full board (2 legs, for reference — not a single selection)",
                "legs": [
                    {"fixture": "A v B", "market": "Over 1.5 Goals", "odds": 1.22},
                    {"fixture": "C v D", "market": "Over 1.5 Goals", "odds": 1.25},
                ],
                "combinedOdds": 1.525,
            },
            {
                "label": "Mega-combo (3 legs, for reference — not a single selection)",
                "legs": [
                    {"fixture": "A v B", "market": "Over 1.5 Goals", "odds": 1.22},
                ],
                "combinedOdds": 1.22,
            },
        ],
    }
    return payload


def test_staking_section_renders_shadow_slip(tmp_path):
    # [EP2-8] The shadow slip renders singles + builders with legs ≤ 4.
    html = _render(tmp_path, _slip_payload())
    assert "Staking — the Step-7 card" in html
    assert "Single selections, one at a time:" in html
    assert "Builder 1 (2 legs @ 3.60)" in html
    assert "Full board (2 legs" in html
    assert "Mega-combo (3 legs" in html
    assert "not a single selection" in html
    # [2026-10-03 STE] Was "bankroll_montecarlo.mjs". The assertion used to check
    # that the report named the script that set the stake, which is a fact about
    # this repo and not about the reader's stake. It now checks the two numbers a
    # reader needs: the stake, and the risk the stake was set against.
    assert "ORACLE stakes <b>2 percent</b> of the bank" in html
    assert "A check on 2026-09-29 found a risk of total loss of 0.00 percent." in html


def test_staking_section_states_absence_when_off(tmp_path):
    # [EP2-8] ORACLE_SLIP_POLICY off ⇒ stated absence.
    html = _render(tmp_path)
    assert "Staking — the Step-7 card" in html
    assert "Not computed this run (ORACLE_SLIP_POLICY off)" in html


# -- [2026-09-05 Phase 9 SS12.3] protocol trace line renders per fixture ----------

def test_protocol_trace_line_renders(tmp_path):
    payload = _payload()
    payload["fixtureReports"][0]["protocol"] = {
        "traceLine": "PROTOCOL env=2.87 · band=in · h2h=R2_VOLATILE · ship>=0.55",
        "h2hRung": "R2_VOLATILE",
        "envTotal": 2.87,
        "envInBand": True,
        "bttsBanned": False,
        "combosBanned": False,
        "step0Excluded": False,
    }
    html = _render(tmp_path, payload)
    assert "fr-protocol" in html
    assert "PROTOCOL env=2.87" in html
    assert "h2h=R2_VOLATILE" in html
    # fixtures WITHOUT a protocol block render nothing (graceful)
    html2 = _render(tmp_path, _payload())
    assert '<div class="fr-protocol">' not in html2


def test_protocol_suppression_ledger_renders(tmp_path):
    payload = _payload()
    payload["fixtureReports"][0]["suppressions"] = [
        "protocol VL-7 BTTS gate failed (capped)",
        "protocol VL-5/VL-8 candidate gates (2 dropped)",
    ]
    html = _render(tmp_path, payload)
    assert "Suppression ledger" in html
    assert "VL-7 BTTS gate failed" in html
    assert "VL-5/VL-8 candidate gates" in html
    # fixtures without suppressions render nothing (graceful)
    html2 = _render(tmp_path, _payload())
    assert '<div class="fr-gaps fr-suppressions">' not in html2

def test_raw_extras_render_full_value_in_collapsed_details(tmp_path):
    payload = _payload_with_raw()
    payload["rawFixtures"][0]["detail"]["stats"]["someNewField"] = {
        "rows": ["abcdefghij"] * 12
    }
    html = _render(tmp_path, payload)
    assert "someNewField" in html
    # per-field collapsed <details> carrying the FULL pretty value — the old
    # json.dumps(...)[:600] slice would have kept only ~2 of the 12 elements
    m = re.search(
        r'<details class="fr-raw-details fr-extra"><summary>someNewField</summary>'
        r'<pre class="fr-extra-pre">(.*?)</pre></details>',
        html,
        re.DOTALL,
    )
    assert m, "extras field did not render as a collapsed details block"
    assert m.group(1).count("&quot;abcdefghij&quot;") == 12
    assert "…" not in m.group(1)


# ── [2026-09-10 Phase E — booking slip] ───────────────────────────────────────
def _booking_artifact(legs, code="ABC123"):
    return {
        "date": DATE,
        "code": code,
        "loadUrl": f"http://www.sportybet.com/ng/?shareCode={code}",
        "totalOdds": 7.42,
        "bookedLegs": len(legs),
        "unmatched": 0,
        "error": None,
        "bookedAt": "2026-01-15T11:00:00Z",
        "legs": legs,
    }

def test_booking_slip_renders_selection_fixture_market_odds(tmp_path):
    # Seed the booking artifact in the same .tmp/ the renderer reads (cwd=tmp_path).
    base = tmp_path / ".tmp"
    base.mkdir(parents=True, exist_ok=True)
    (base / f"booking_{DATE}.json").write_text(
        json.dumps(
            _booking_artifact([
                {"selection": "Away (+1.0)", "fixture": "Getafe v Celta",
                 "market": "Asian Handicap -1", "odds": "1.20",
                 "league": "LaLiga", "kickoff": "2026-01-15T19:00:00Z"},
                {"selection": "Over 7.5", "fixture": "Elche CF v Real Sociedad",
                 "market": "Corners - Over/Under", "odds": "1.37",
                 "league": "LaLiga", "kickoff": "2026-01-15T20:00:00Z"},
            ])
        ),
        encoding="utf-8",
    )
    html = _render(tmp_path)
    assert "Booking Slip" in html
    assert "Booking code:" in html and "ABC123" in html
    # The owner's ONE-LINE per-leg format: fixture — selection — Odds: x.xx
    assert "Getafe v Celta &mdash; <span class=\"slip-selection\">Away (+1.0)</span><span class=\"slip-odds\">Odds: 1.20</span>" in html
    assert "Elche CF v Real Sociedad &mdash; <span class=\"slip-selection\">Over 7.5</span><span class=\"slip-odds\">Odds: 1.37</span>" in html
    # market accessible on hover (title), not a separate visual line
    assert 'title="Asian Handicap -1"' in html
    assert 'title="Corners - Over/Under"' in html
    # each leg is exactly one slip-leg div
    assert html.count('class="slip-leg"') == 2

def test_slip_tickets_render_per_ticket_codes(tmp_path):
    # [EP2-8 S3] A multi-ticket slip artifact renders each ticket's label +
    # code with its legs grouped beneath it.
    base = tmp_path / ".tmp"
    base.mkdir(parents=True, exist_ok=True)
    (base / f"booking_{DATE}.json").write_text(
        json.dumps(
            {
                "date": DATE,
                "mode": "slip",
                "flatFractionPct": 2,
                "tickets": [
                    {"label": "Single 1 (flat 2%)", "code": "AAA111", "loadUrl": "", "totalOdds": 1.2, "booked": 1, "unmatched": 0},
                    {"label": "Builder 1 (4 legs)", "code": None, "loadUrl": "", "totalOdds": 0, "booked": 0, "unmatched": 4, "error": "no code returned"},
                ],
                "legs": [
                    {"ticket": "Single 1 (flat 2%)", "selection": "Over 1.5", "fixture": "A v B", "market": "Over/Under 1.5", "odds": "1.20"},
                ],
                "code": "AAA111",
            }
        ),
        encoding="utf-8",
    )
    html = _render(tmp_path)
    assert "Booking codes — single selections first, combinations after" in html
    assert "Single 1 (flat 2%)" in html
    assert "AAA111" in html
    assert "Builder 1 (4 legs)" in html
    assert "no code returned" in html


def test_no_booking_artifact_renders_no_slip_section(tmp_path):
    # No .tmp/booking_<date>.json seeded — no slip section, no crash.
    html = _render(tmp_path)
    assert "Booking Slip" not in html
def _graded_candidate(home, away, market, classification, corr, ev=0.05):
    c = _candidate(home, away, market, ev=ev)
    c["classification"] = classification
    c["corroborationCount"] = corr
    return c


def test_ste_sentence_emitted_per_pick(tmp_path):
    html = _render(tmp_path)
    assert "Select Over 2.5 because 3 data points agree, most support of all markets on this fixture." in html


def test_top5_by_merit_not_position(tmp_path):
    payload = _payload()
    payload["selectedTop39"] = [
        _graded_candidate("Alpha", "A2", "Over 3.5", "Consider", 1, ev=0.01),
        _graded_candidate("Beta", "B2", "Over 2.5", "Viable / Conservative", 2, ev=0.02),
        _graded_candidate("Gamma", "G2", "Over 2.5", "Viable / Conservative", 3, ev=0.03),
        _graded_candidate("Delta", "D2", "Over 1.5", "Recommended", 4, ev=0.04),
        _graded_candidate("Eps", "E2", "Over 1.5", "Recommended", 5, ev=0.05),
        _graded_candidate("Zeta", "Z2", "DC 1X", "STRONGLY Recommended", 9, ev=0.09),
    ]
    html = _render(tmp_path, payload)
    hl = html.split('<div class="hl">')[1].split("</div>")[0]
    assert "Zeta" in hl  # positionally 6th, merit 1st — must be highlighted
    assert "Alpha" not in hl  # positionally 1st, merit last — must not be


def test_strong_bar_line_shows_both_numbers_and_confidence(tmp_path):
    (tmp_path / "docs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "docs" / "strong_bar_calibration.json").write_text(
        json.dumps({"overall_gt": 85, "prob_gt": 0.65, "ledgerRows": 36, "confidence": "low"}),
        encoding="utf-8",
    )
    html = _render(tmp_path)
    # [2026-10-02 STE] Rewritten. The old line packed three facts into one
    # parenthetical with an escaped "AND", which is not a sentence a reader can
    # parse. The numbers and the confidence are unchanged.
    assert "The minimum score is 85." in html
    assert "The minimum probability is 65 percent." in html
    assert "The rule uses 36 settled rows." in html
    assert "The confidence is low." in html


def test_fr_answer_retained_inside_audit_expander(tmp_path):
    html = _render(tmp_path)
    assert '<details class="fr-audit"><summary>Audit</summary>' in html
    assert "Data support:" in html
