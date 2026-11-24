"""[2026-08-29 C4] Regression tests for the daily-picks HTML renderer
(packages/runtime/scripts/render_top39_html.py).

Locks the delivery-surface behaviours the owner depends on so they cannot
silently break. The newest group (2026-10-02 overhaul R5) pins the redesigned
architecture: exactly four slip cards, a de-vigged "Fair p" column, ONE
selection order across table/slips/highlights, the NO-BET variant and the size
gate.

Runs the real script as a subprocess against a seeded .tmp/top39_final_*.json
inside pytest tmp_path, so nothing here touches the repo's real .tmp/ state.
"""
import base64
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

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
        "marketType": market.lower().replace(" ", "_"),
        "kickoffUtc": "2026-01-15T15:00:00Z",
        "odds": 2.0,
        "modelProb": 0.55,
        "bookProb": 0.5,
        # [2026-10-02 R1] marketFair is the DE-VIGGED probability. It is
        # deliberately different from 1/odds (0.5), so a renderer that falls back
        # to the raw implied fails the Fair-p assertion instead of passing by
        # accident. This is the whole of defect 8.
        "marketFair": 0.47,
        "marketMargin": 0.0638,
        "ev": ev,
        "edge": 0.08,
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
        # [2026-10-02 S1/S6] the track badge and the stake, both of which the
        # redesigned table prints as named columns.
        "track": "value",
        "stakePct": 2,
        "stakeCapPct": 2,
        "conf": "B",
    }


def _slip_leg(row):
    return {
        "fixture": f"{row['home']} v {row['away']}",
        "league": row.get("league"),
        "market": row["market"],
        "marketType": row["marketType"],
        "modelProb": row["modelProb"],
        "marketFair": row["marketFair"],
        "odds": row["odds"],
        "stakePct": row.get("stakePct"),
        "track": row.get("track"),
    }


def _slip_policy(rows, omissions=None):
    """A slipPolicy block with the four R2 codes, built from real board rows."""
    full = [_slip_leg(r) for r in rows]
    goals = [
        _slip_leg(r) for r in rows
        if re.search(r"over|under|goals|btts", r["market"], re.I)
    ]
    dc = [
        _slip_leg(r) for r in rows
        if re.search(r"double chance|\bdc\b", r["market"], re.I)
    ]
    return {
        "mode": "on",
        "codes": [
            {
                "kind": "full-board",
                "label": f"Full Board ({len(full)})",
                "legs": full,
                "combinedOdds": 8.0,
                "hitProbModel": 0.0123,
                "hitProbFair": 0.0071,
                "evModel": 0.18,
            },
            {
                "kind": "goals-only",
                "label": "Goals Only",
                "legs": goals,
                "combinedOdds": 4.0,
                "hitProbModel": 0.11,
                "hitProbFair": 0.09,
                "evModel": 0.21,
            },
            {
                "kind": "dc-only",
                "label": "DC Only (1X/12/X2)",
                "legs": dc,
                "combinedOdds": 2.1,
                "hitProbModel": 0.55,
                "hitProbFair": 0.50,
                "evModel": 0.15,
            },
        ],
        "legs": full,
        "omissions": omissions or [],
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
        "slipPolicy": _slip_policy(
            [
                _candidate("Arsenal", "Chelsea", "Over 2.5"),
                _candidate("Arsenal", "Chelsea", "Double Chance 1X"),
                _candidate("Barcelona", "Real Madrid", "Over 1.5"),
            ]
        ),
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
    # …and the table still spans the group with ONE fixture cell per fixture,
    # scoped to the picks table so the reserves table cannot inflate the count.
    block = re.search(r'<table class="pick-table">(.*?)</tbody>', html, re.DOTALL).group(1)
    assert block.count('class="tp-fx"') == 2  # Arsenal v Chelsea, Barcelona v RM
    assert block.count('class="tp-multi"') == 1  # only the grouped fixture


def test_pick_rows_cross_link_to_fixture_report_anchors(tmp_path):
    html = _render(tmp_path)
    # D4: the pick-row href and the report block id are the same slug
    assert 'href="#fxr-arsenal-v-chelsea"' in html
    assert 'id="fxr-arsenal-v-chelsea"' in html
    assert 'href="#fxr-barcelona-v-real-madrid"' in html
    assert 'id="fxr-barcelona-v-real-madrid"' in html


def test_reserves_section_renders_when_present(tmp_path):
    html = _render(tmp_path)
    # [2026-10-02 R3] "Top 50" is retired everywhere; the reserves section is
    # named against the board, not a ceiling that no longer exists.
    assert "Just outside the board" in html
    assert "Top 50" not in html
    assert "Top-50" not in html
    assert "Ajax v PSV" in html
    # Reserve ranks continue after the board (3 picks here ⇒ the reserve is #4)
    assert "#4" in html


def test_reserves_section_omitted_when_empty(tmp_path):
    payload = _payload()
    payload["reserves"] = []
    html = _render(tmp_path, payload)
    assert "Just outside the board" not in html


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
                        # [2026-10-02 R2] id "1" is in EVALUATED_MARKET_IDS (1X2),
                        # so this market is one the engine actually evaluates and
                        # therefore one the card still embeds.
                        "id": "1",
                        "desc": "Full Time Result",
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
    # [2026-10-02 R1 §10] the section is "All fixtures" (one row each with
    # status + reason, then the collapsed full payloads).
    assert "All matches (2)" in html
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
# [2026-10-02 R2] the block now says what it embeds: the markets the
        # ENGINE evaluated, with the count and the sibling-catalogue pointer.
        # The branch's STE wording is carried into main's shape.
        "Markets the engine evaluated",
        "Scrape data. Every market the engine evaluated",
        "Additional scraped fields (catch-all)",
    ):
        assert label in html, label
    # every scraped fixture gets its own dropdown, engine-analyzed or not
    assert html.count('class="fr"') >= 2
    assert "Everton v Brighton" in html
    # R1 §10: one row per fixture with its status, before the collapsibles.
    assert '<th>The single bar it failed</th>' not in html  # near-miss table only
    assert "<td>ANALYZED</td>" in html or ">ANALYZED<" in html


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
    assert "All matches (2)" in html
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
    # [2026-10-03 P6 Task 1] CHANGED FORMAT. Every scraped fixture's dump is one
    # payload element, a <pre> carrying base64(gzip) rather than an inlined
    # <script type="application/json"> JSON blob: the 224 scrape-JSON islands were
    # 39.7% of the card, and they ship compressed now. The old assertion counted
    # `type="application/json"` script tags; the equivalent invariant is one
    # payload element per fixture, which is what the count below pins.
    assert html.count('class="fr-rawjson-compact fr-rawjson-pre"') >= 2
    assert html.count('data-oracle-payload=') >= 2
    # And no fixture is left holding an inlined JSON island.
    assert 'type="application/json"' not in html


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
    # [2026-10-02 R1] the half-time confluence chip reads "1H" (the other two
    # counters are "goals" and "corners"), so all three labels are comparable.
    assert "⏱ 1H 3/3" in html
    assert "FH share ≥55%" in html  # tooltip evidence, verbatim
    assert "📰 news ×4 ✓" in html
    assert "📰 news ×3 CONFLICT" in html


def test_news_chips_omitted_when_news_absent(tmp_path):
    # No newsEvidence → no candidate news chip; the fixture-report section has
    # its own "News intelligence" block (pre-existing), so scope to the card.
    html = _render(tmp_path)
    assert "📰 news ×" not in html
    assert "⏱ 1H" not in html


def test_raw_dump_compact_no_pretty_print(tmp_path):
    html, qc = _render_with_qc(tmp_path, _payload_with_raw())
    # the 5×-quote-inflating HTML-escaped <pre> form is GONE
    assert '<div class="fr-rawjson"><pre>' not in html
    # [2026-10-03 P6 Task 1] The embedded payload is now base64(gzip). "No
    # pretty-print line breaks" is implied by the alphabet: base64 carries no
    # newline at all, so this is now a stronger statement than it was.
    for block in re.findall(
        r'<pre class="fr-rawjson-compact fr-rawjson-pre"[^>]*>(.*?)</pre>', html, re.DOTALL
    ):
        assert "\n" not in block and "\r" not in block
        assert set(block) <= set(
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/="
        )
    assert qc["assertions"]["rawDumpCompact"] is True


def test_raw_dump_payloads_are_compressed_and_measure_smaller(tmp_path):
    """[2026-10-03 P6 Task 1] The compression is a MEASUREMENT, not a claim.

    The QC artifact reports the plain bytes the payloads replace against the
    bytes actually embedded, and the build fails if the encoded form is not
    materially smaller. That is what stops "compressed" from quietly becoming
    "the same size with extra steps".
    """
    html, qc = _render_with_qc(tmp_path, _payload_with_raw())
    info = qc["informational"]
    raw = info["embeddedPayloadRawBytes"]
    enc = info["embeddedPayloadEncodedBytes"]
    assert raw > 0, "no payload was measured at all"
    assert info["embeddedPayloads"] >= 2
    assert enc < raw, f"encoded {enc} B is not smaller than the {raw} B it replaces"
    assert info["embeddedPayloadRatio"] <= 0.75
    # The measurement walk must have matched every payload the document
    # declares — otherwise "compressed" was measured over nothing.
    assert info["embeddedPayloads"] == html.count('data-oracle-payload="')
    # And the build asserts the same thing, independently of the report.
    assert qc["assertions"]["rawDumpCompact"] is True
    assert qc["assertions"]["payloadEncodingIsBreakoutSafe"] is True


def test_raw_dump_round_trip_is_lossless_for_real_fixtures(tmp_path):
    """[2026-10-03 P6 Task 1] Decompression must be byte-identical.

    Built on a REAL fixture payload, not a toy: the golden sidecar's own
    per-fixture detail (421 catalogue markets, nested stats maps, unicode) so
    the round-trip is proven on the shape the card actually ships.
    """
    golden = (
        pathlib.Path(__file__).resolve().parents[1]
        / "docs"
        / "evidence"
        / "golden"
        / "2026-10-02"
        / "sportybet_sidecar_2026-10-02.trimmed.json.gz"
    )
    if not golden.exists():
        pytest.skip("frozen golden sidecar absent - cannot prove the round trip on real data")
    import gzip as _gzip

    with _gzip.open(golden, "rt", encoding="utf-8") as fh:
        sidecar = json.load(fh)
    events = sidecar.get("events") or []
    if not events:
        pytest.skip("frozen sidecar carries no events")
    detail = {
        "eventId": events[0].get("id"),
        "odds": {"allMarkets": (events[0].get("odds") or {}).get("allMarkets") or []},
        "stats": events[0].get("stats") or {},
        # A non-ASCII value and a `</script>` attempt in the same payload: the
        # round-trip has to survive both.
        "unicodeNote": "Bã☕©— 漢字 \\ \" ' </script> <!--",
    }
    payload = _payload_with_raw()
    payload["rawFixtures"] = [
        {
            "key": "sr:match:real",
            "eventId": detail["eventId"],
            "home": "Real",
            "away": "Fixture",
            "league": "Real League",
            "leagueId": None,
            "kickoff_utc": "2026-01-15T19:00:00Z",
            "marketCount": len(detail["odds"]["allMarkets"]),
            "detail": detail,
        }
    ]
    html, _qc = _render_with_qc(tmp_path, payload)

    blocks = re.findall(
        r'<pre class="fr-rawjson-compact fr-rawjson-pre"[^>]*>(.*?)</pre>',
        html,
        re.DOTALL,
    )
    assert len(blocks) == 1
    packed = base64.b64decode(blocks[0].strip())
    decoded = _gzip.decompress(packed).decode("utf-8")
    # The decode must be valid JSON carrying every market the engine evaluated…
    got = json.loads(decoded)
    assert got["eventId"] == detail["eventId"]
    assert got["unicodeNote"] == detail["unicodeNote"]
    kept = got["odds"]["allMarkets"]
    assert kept, "a real fixture must contribute evaluated markets"
    # …and it must equal what the renderer itself packed, byte for byte. This is
    # the losslessness claim: nothing was dropped, reordered or re-encoded.
    import importlib.util as _ilu

    spec = _ilu.spec_from_file_location("_renderer_under_test", SCRIPT)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    slim = dict(detail)
    slim_odds = {k: v for k, v in detail["odds"].items() if k != "allMarkets"}
    slim_odds["allMarkets"] = [
        m
        for m in detail["odds"]["allMarkets"]
        if isinstance(m, dict) and str(m.get("id")) in mod.EVALUATED_MARKET_IDS
    ]
    slim_odds["allMarketsOmitted"] = len(detail["odds"]["allMarkets"]) - len(slim_odds["allMarkets"])
    slim = {**slim, "odds": slim_odds}
    expected = json.dumps(slim, ensure_ascii=False, separators=(",", ":"), default=str)
    assert decoded == expected, "gzip round-trip is not byte-identical"


def test_raw_dump_is_valid_json_immune_to_script_breakout(tmp_path):
    payload = _payload_with_raw()
    # a scraped payload that literally contains a </script> sequence must not
    # break the embedding.
    #
    # [2026-10-03 P6 Task 1] CHANGED MECHANISM, STRONGER GUARANTEE. The old
    # defence was to rewrite `</` as a JSON solidus escape inside the inlined
    # JSON, which only worked because the payload was escaped in the right
    # places. The payload now travels as base64(gzip), and the base64 alphabet
    # contains no '<', '>' or '&' at all — so `</script>` cannot be EXPRESSED
    # in an encoded payload. This test now proves that (a) the hostile string
    # survives the round trip intact, and (b) no encoded payload contains a
    # character that could close an element. Same intent, no reliance on
    # escaping.
    payload["rawFixtures"][0]["detail"]["odds"]["allMarkets"][0]["desc"] = (
        "Evil </script> market"
    )
    payload["rawFixtures"][0]["detail"]["stats"]["hostile"] = (
        "</script><script>alert(1)</script><!--"
    )
    html, qc = _render_with_qc(tmp_path, payload)

    import gzip as _gzip

    decoded = [
        _gzip.decompress(base64.b64decode(b.strip())).decode("utf-8")
        for b in re.findall(
            r'<pre class="fr-rawjson-compact fr-rawjson-pre"[^>]*>(.*?)</pre>',
            html,
            re.DOTALL,
        )
    ]
    assert decoded, "no payload island found"
    assert any("Evil </script> market" in d for d in decoded), (
        "the hostile string did not survive the round trip"
    )
    assert any("</script><script>alert(1)</script><!--" in d for d in decoded)
    # …and no encoded payload contains anything that could close an element.
    for block in re.findall(
        r'<pre class="fr-rawjson-compact fr-rawjson-pre"[^>]*>(.*?)</pre>',
        html,
        re.DOTALL,
    ):
        assert not (set(block) & set("<>&\"'"))
    # The whole document now has exactly ONE script element: the card's own
    # tap-to-copy + island hydrator. Two fixtures' payloads injected none. The
    # old assertion (one </script> per embedded island) no longer describes the
    # format — the islands are not scripts — so it is stated as the stronger
    # invariant it was reaching for: payload content adds no script tags at all.
    assert html.count("<script") == 1
    assert html.count("</script>") == 1
    assert html.count('class="fr-rawjson-compact') == 2
    assert "<script>alert(1)" not in html
    assert qc["assertions"]["rawDumpCompact"] is True
    assert qc["assertions"]["payloadEncodingIsBreakoutSafe"] is True


# ── [2026-10-03 P6 Task 1] the PAGE side, executed for real ───────────────────
#
# The compression is only safe if the page really can decompress it, and only
# honest if it really degrades. Both claims are about JAVASCRIPT, so they are
# tested by EXTRACTING THE SHIPPED SCRIPT OUT OF THE RENDERED CARD and running
# it under Node against a minimal DOM stub — not by re-implementing the same
# logic in Python, which would prove nothing about what ships.
#
# DecompressionStream is handed to the sandbox only in the "supported" run, so
# the fallback branch is exercised for real rather than asserted by reading it.

_DOM_HARNESS = r"""
'use strict';
const vm = require('vm');
// __ORACLE_TEST_INPUTS__

// Minimal DOM: just the surface the card's script touches.
function makeEl(attrs, text) {
  const el = {
    _attrs: Object.assign({}, attrs),
    _text: text,
    parentNode: null,
    closest: null,
    insertBefore(node) { this.parentNode.children.push(node); },
  };
  el.getAttribute = (n) => (n in el._attrs ? el._attrs[n] : null);
  el.setAttribute = (n, v) => { el._attrs[n] = String(v); };
  el.addEventListener = () => {};
  Object.defineProperty(el, 'textContent', {
    get() { return el._text; },
    set(v) { el._text = v; },
  });
  return el;
}

const islands = payloadElements.map((p) => {
  const el = makeEl(p.attrs, p.body);
  el.parentNode = {
    children: [],
    insertBefore(node) { this.children.push(node); },
  };
  if (p.inClosedDetails) {
    const box = {
      open: false,
      handlers: {},
      addEventListener(type, fn) { this.handlers[type] = fn; },
    };
    el.closest = (sel) => (sel === 'details' ? box : null);
    el._box = box;
  }
  return el;
});

const document = {
  querySelectorAll: () => islands,
  addEventListener: () => {},
  createElement: () => makeEl({}, ''),
};

const sandbox = {
  document, console, setTimeout, atob, Blob, Response, TextDecoder,
  Uint8Array, Error, Number, Object, Array, String, RegExp, JSON, Math,
};
if (withDecompressionStream) sandbox.DecompressionStream = DecompressionStream;
vm.createContext(sandbox);
vm.runInContext(scriptSource, sandbox);

const snap = (island) => ({
  text: island.textContent,
  done: island.getAttribute('data-oracle-done'),
  warnings: island.parentNode.children.map((n) => n.textContent),
});

// Snapshot 1: script has run, nothing has been opened.
const atLoad = islands.map(snap);
// Open every closed <details>, exactly as a click would.
islands.forEach((el) => {
  if (!el._box) return;
  el._box.open = true;
  if (el._box.handlers.toggle) el._box.handlers.toggle();
});

// Let the DecompressionStream promise chains settle.
setTimeout(() => {
  process.stdout.write(JSON.stringify({
    atLoad: atLoad,
    afterOpen: islands.map(snap),
  }));
}, 400);
"""


def _payload_elements(html):
    """Every payload element in the card, as {attrs, body} for the DOM stub."""
    return [
        {
            "attrs": {
                "data-oracle-payload": m.group(2),
                "data-oracle-bytes": m.group(3),
                "class": m.group(1),
            },
            "body": m.group(4),
        }
        for m in re.finditer(
            r'<pre class="([^"]*)" data-oracle-payload="([^"]*)" '
            r'data-oracle-bytes="(\d+)">(.*?)</pre>',
            html,
            re.DOTALL,
        )
    ]


def _run_card_script(tmp_path, html, payloads, with_decompression_stream):
    """Extract the card's <script> and run it under Node against a DOM stub.

    `payloads` is a list of {attrs, body} for the `pre[data-oracle-payload]`
    elements. Returns the post-run state of each island.
    """
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH - cannot execute the card's own script")
    sources = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
    assert len(sources) == 1, f"expected exactly one inline script, got {len(sources)}"
    runner = tmp_path / f"run_card_script_{int(bool(with_decompression_stream))}.cjs"
    inputs = (
        f"const payloadElements = {json.dumps(payloads)};\n"
        f"const scriptSource = {json.dumps(sources[0])};\n"
        f"const withDecompressionStream = {json.dumps(bool(with_decompression_stream))};\n"
    )
    runner.write_text(
        _DOM_HARNESS.replace("// __ORACLE_TEST_INPUTS__\n", inputs),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [node, str(runner)], capture_output=True, text=True, timeout=60
    )
    assert proc.returncode == 0, f"card script failed: {proc.stderr}"
    return json.loads(proc.stdout)


def _payload_fixture_payload():
    payload = _payload_with_raw()
    payload["rawFixtures"][0]["detail"]["stats"]["someNewField"] = {
        "rows": ["abcdefghij"] * 12
    }
    return payload


def test_card_script_inflates_every_payload_it_can(tmp_path):
    """[2026-10-03 P6 Task 1] The supported path, run for real.

    Node exposes the same DecompressionStream the browser does, so this is the
    production code path rather than a simulation: the island's visible text must
    become the original compact JSON.
    """
    html = _render(tmp_path, _payload_fixture_payload())
    elements = _payload_elements(html)
    run = _run_card_script(tmp_path, html, elements, True)
    compressed = [
        (i, e)
        for i, e in zip(run["afterOpen"], elements)
        if e["attrs"]["data-oracle-payload"] == "gzip+b64"
    ]
    assert compressed, "no compressed payload in the card - the test is vacuous"
    assert all(i["done"] == "1" for i, _ in compressed), "an island was never hydrated"
    for island, element in compressed:
        # Every island now shows real JSON, not the base64 the file shipped.
        assert island["text"] != element["body"].strip(), "island still shows base64"
        json.loads(island["text"])
        assert not island["warnings"], island["warnings"]
    # …including a catch-all block, decompressed whole. The value legitimately
    # appears TWICE per fixture (once in the raw-JSON island, which carries the
    # whole detail map, once in the catch-all block), so the invariant is
    # per-island: whichever island holds the field holds all 12 rows.
    holders = [
        i["text"] for i, _ in compressed if '"someNewField"' in i["text"]
    ]
    assert holders, "the added field is missing from every island"
    for text in holders:
        assert text.count("abcdefghij") == 12


def test_card_script_degrades_loudly_without_decompressionstream(tmp_path):
    """[2026-10-03 P6 Task 1] The fallback, run for real.

    A browser with no DecompressionStream must still SHOW the payload and must
    SAY it could not be shown. The requirement that makes this safe is that the
    encoded bytes are never removed or blanked: a payload that silently vanished
    would be worse than a large one, because the reader would conclude the
    evidence had been dropped.
    """
    html = _render(tmp_path, _payload_fixture_payload())
    elements = _payload_elements(html)
    degraded = _run_card_script(tmp_path, html, elements, False)["afterOpen"]

    assert degraded
    compressed = [
        (i, e)
        for i, e in zip(degraded, elements)
        if e["attrs"]["data-oracle-payload"] == "gzip+b64"
    ]
    assert compressed, "no compressed payload in the card - the test is vacuous"
    for island, element in compressed:
        # 1. NOTHING DISAPPEARED: the payload is on screen byte for byte as the
        #    renderer wrote it — not removed, not emptied, not mangled.
        assert island["text"] == element["body"]
        assert island["text"].strip()
        # 2. the reader is TOLD, per island, with the byte count and the command.
        assert island["warnings"], "the fallback was silent"
        note = island["warnings"][0]
        assert "DecompressionStream" in note
        assert "nothing has been dropped" in note
        assert "base64 -d | gunzip" in note
        assert str(element["attrs"]["data-oracle-bytes"]) in note.replace(",", "")
        assert island["done"] == "1"


def test_card_script_hydrates_lazily_so_load_does_not_inflate_the_slate(tmp_path):
    """[2026-10-03 P6 Task 1] 224 islands must not all inflate on page load.

    Every payload on this card sits inside a collapsed <details>. The hydrator
    waits for the block to be opened, so opening the card costs nothing and the
    work is spread across the reader's actual clicks.
    """
    html = _render(tmp_path, _payload_fixture_payload())
    elements = _payload_elements(html)
    for element in elements:
        element["inClosedDetails"] = True
    run = _run_card_script(tmp_path, html, elements, True)
    assert run["atLoad"], "no islands observed"
    for island in run["atLoad"]:
        assert island["done"] is None, "an island was inflated before it was opened"
        assert island["text"] == next(
            e["body"] for e in elements if e["body"] == island["text"]
        ), "a closed island's payload was modified at load"
    # Opening them hydrates every one of them.
    assert all(i["done"] == "1" for i in run["afterOpen"]), run["afterOpen"]


def test_card_script_leaves_uncompressed_payloads_alone(tmp_path):
    payload = _payload_fixture_payload()
    payload["rawFixtures"][0]["detail"]["stats"]["tiny"] = {"v": "x" * 3}
    html = _render(tmp_path, payload)
    elements = _payload_elements(html)
    plains = [e for e in elements if e["attrs"]["data-oracle-payload"] == "plain"]
    assert plains, "expected at least one plain (uncompressed) payload"
    islands = _run_card_script(tmp_path, html, elements, True)["afterOpen"]
    for island in islands:
        assert not island["warnings"]
    for island, element in zip(islands, elements):
        if element["attrs"]["data-oracle-payload"] == "plain":
            assert island["text"] == element["body"]


def test_payload_plain_fallback_is_also_breakout_safe(tmp_path):
    """The `plain` branch of pack_payload is reachable — a few hundred bytes of
    JSON is smaller escaped than gzipped. It must be escaped just as hard, or a
    hostile short value would be the one payload that could break the document.
    """
    payload = _payload_with_raw()
    # 60 bytes of JSON: below the size where gzip wins, so this takes the plain
    # branch, and it contains a breakout attempt.
    payload["rawFixtures"][0]["detail"]["stats"]["tiny"] = {
        "v": "</script><!--",
    }
    html, _qc = _render_with_qc(tmp_path, payload)
    plains = re.findall(
        r'<pre class="fr-extra-pre" data-oracle-payload="plain"[^>]*>(.*?)</pre>',
        html,
        re.DOTALL,
    )
    assert plains, "expected the tiny payload to take the plain (uncompressed) branch"
    for body in plains:
        assert "<" not in body and ">" not in body
    # The value is still present, just escaped.
    assert "&lt;/script&gt;&lt;!--" in plains[0] or "&lt;/script&gt;" in html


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
    # stake warning inside the Stake column. [2026-10-02 R4] a sub-1% stake
    # keeps two decimals, because that is the number an owner mistypes.
    assert "LOW-TIER" in html
    assert "T3 FILLER" not in html
    assert "0.25%" in html
    assert "late single only" not in html
    # A row stamped lateSingleOnly says so inline in the same column.
    payload["selectedTop39"][1]["lateSingleOnly"] = True
    html2 = _render(tmp_path, payload)
    assert "late single only" in html2


def test_fh_under25_settlement_note_matches_grading_semantics(tmp_path):
    # fh_under25 is a HALF line (2.5): 3+ first-half goals LOSE, nothing is
    # refunded (tools/settlement/grading.py grades it as a plain under 2.5).
    payload = _payload()
    payload["selectedTop39"][0]["marketType"] = "fh_under25"
    html = _render(tmp_path, payload)
    assert "Settlement: First-half line: wins with ≤2 first-half goals" in html
    assert "3 refunds" not in html
    assert "no refund" in html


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
    # G3 — Model–market divergence  [2026-10-03 P6 X6: was "Mispricing Report"]
    assert "Model–market divergence (shadow)" in html
    assert "<b>107</b> priced" in html
    # [2026-10-04 STE] This panel's lead paragraph was one run of abbreviations
    # ("mean|edge| 4.2pp · bars blind over 10pp, minN=3") and fired W1 nine
    # times and J1 twice. The numbers are unchanged; the words are now sentences
    # with the unit spelled out, and the bars are named.
    assert "The mean edge is <b>4.2</b> percentage points" in html
    assert "Over/Under 2.5" in html  # ranked group row quoted verbatim
    assert "No group met the smallest number of matches" in html  # empty blind-spot list stated
    # X6: the section states it has no realised rate for any group, and the
    # table says so per group rather than inventing a rate.
    assert "ORACLE did not record a realised rate for any group" in html
    assert "not measured" in html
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
    assert "Model–market divergence" in html
    assert "Null Map" in html
    # 4 census panels + EP2-6 shadow-census + EP2-11 governance = 6 stated
    # absences. [2026-10-02 B1] the EP2-8 staking layer is NOT among them on a
    # post-B1 payload: it renders the "Superseded by R2" note instead (pinned by
    # test_staking_section_states_supersession_on_a_post_b1_payload).
    assert html.count("Not computed this run") == 6


def test_harness_line_names_degraded_inputs(tmp_path):
    # [2026-11-23 Issue 4] engineMeta.inputHealth.degraded turns a plain PASS
    # into "PASS (degraded inputs: ...)"; a clean record leaves it untouched.
    payload = _payload_with_censuses()
    payload["engineMeta"] = {"inputHealth": {"degraded": ["platform_preds", "cs_model"]}}
    html = _render(tmp_path, payload)
    assert "PASS (degraded inputs: platform_preds, cs_model)" in html
    payload["engineMeta"] = {"inputHealth": {"degraded": []}}
    html = _render(tmp_path / "clean", payload)
    assert "degraded inputs" not in html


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
    assert "Model–market divergence (shadow)" in html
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
    # per-row bettable-by deadline. [2026-10-02 R1] the deadline moved out of
    # its own table column (the column set is now fixed at 14 named columns)
    # and into the per-row Evidence receipt, which is where the rest of the
    # row's provenance lives.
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
    assert "ORACLE accepts this selection until:" in html
    assert "2026-01-15 14:15 UTC" in html
    # the KO column is WAT, not UTC — 15:00Z is 16:00 WAT
    assert '<td class="tp-ko">Thu 16:00</td>' in html


def test_kickoff_gate_states_absence_when_unstamped(tmp_path):
    # [EP2-7] A pre-EP2-7 payload (no kickoffGate key, no row stamps) states
    # the absence — header line present, per-row cells state the gap.
    html = _render(tmp_path)
    assert "Kickoff gate" in html
    assert "Not stamped this run" in html
    assert "ORACLE accepts this selection until: not stamped" in html


def test_variance_column_and_mix_render_when_stamped(tmp_path):
    # [EP2-9] Stamped rows render the band; the mix line counts them. [R1] the
    # band rides the Evidence receipt rather than a 15th table column.
    payload = _payload()
    payload["selectedTop39"][0]["varianceBand"] = "low"
    payload["selectedTop39"][1]["varianceBand"] = "med"
    payload["selectedTop39"][2]["varianceBand"] = "high"
    html = _render(tmp_path, payload)
    assert "Variance by band" in html
    assert "Variance band: low" in html
    assert "Variance band: med" in html
    assert "Variance band: high" in html
    assert "low <b>1</b>" in html
    assert "med <b>1</b>" in html
    assert "high <b>1</b>" in html


def test_variance_states_absence_when_unstamped(tmp_path):
    # [EP2-9] ORACLE_VARIANCE_BAND off ⇒ no row carries the key: the mix
    # line states the absence and no per-row band line renders.
    html = _render(tmp_path)
    assert "Variance by band" in html
    assert "Not stamped this run (ORACLE_VARIANCE_BAND off)" in html
    assert "Variance band:" not in html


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
    # [2026-10-02 R1] the Evidence cell is a short human string PLUS the full
    # receipt behind it: the corroboration tally leads, the reason strings
    # follow, and nothing on the row is synthesised.
    assert '<span class="tp-corr">3/7</span>' in html
    assert '<details class="tp-evidence">' in html
    assert "3/7 corroborated" in html
    assert "H2H overs trend" in html
    assert "venue scoring rates" in html


def test_corr_states_absence_when_unstamped(tmp_path):
    # [EP2-5a] A pre-EP2-5a payload states the absence in the receipt — never a
    # guessed count. The row still shows what it does carry (the tally), so the
    # Evidence column is not blank.
    #
    # [2026-10-02 STE] The evidence line was "no reason strings stamped
    # (pre-EP2-5a row)". The parenthetical is a build tag a reader cannot
    # resolve, and "stamped" is not a word the report uses. It is now a sentence
    # that says what is missing.
    html = _render(tmp_path)
    assert '<span class="tp-corr">—</span>' in html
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
    payload = _payload()
    payload.pop("slipPolicy")
    html = _render(tmp_path, payload)
    assert "Staking — the Step-7 card" in html
    assert "Not computed this run (ORACLE_SLIP_POLICY off)" in html


def test_staking_section_states_supersession_on_a_post_b1_payload(tmp_path):
    # [2026-10-02 R2/B1] the four codes replaced the singles + builders. A
    # payload that carries only the new shape says so instead of rendering the
    # old tables empty.
    html = _render(tmp_path, _payload())
    assert "Step-7 singles/builders layer" in html
    assert "Superseded by owner ruling R2" in html
    assert "Singles volume layer" not in html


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
    # Per-field collapsed <details> carrying the FULL value — the old
    # json.dumps(...)[:600] slice would have kept only ~2 of the 12 elements.
    #
    # [2026-10-03 P6 Task 1] The value now travels compressed, so the assertion
    # has to inflate it before counting. The INTENT is unchanged and not
    # weakened: all 12 elements must survive, and no ellipsis may appear.
    import gzip as _gzip

    m = re.search(
        r'<details class="fr-raw-details fr-extra"><summary>someNewField</summary>'
        r'<pre class="fr-extra-pre" data-oracle-payload="([^"]*)"[^>]*>(.*?)</pre>'
        r'</details>',
        html,
        re.DOTALL,
    )
    assert m, "extras field did not render as a collapsed details block"
    encoding, body = m.group(1), m.group(2)
    if encoding == "gzip+b64":
        value = _gzip.decompress(base64.b64decode(body.strip())).decode("utf-8")
    else:
        value = body
    assert value.count('"abcdefghij"') == 12
    assert "…" not in value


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


def test_top5_highlights_are_the_head_of_the_selection_order(tmp_path):
    # [2026-10-02 R4] The old highlight list re-sorted by classification, so it
    # put the positionally-6th pick at position 1 while the table's #1 was a
    # different row — four orders on one page. Now there is ONE order and the
    # highlights are its head, in board order, whatever the classification says.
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
    hl = html.split('<section id="highlights"')[1].split("</section>")[0]
    listed = re.findall(r"<li>#(\d+) ", hl)
    assert listed == ["1", "2", "3", "4", "5"]  # the head of the ONE order
    assert "#1 Alpha v A2" in hl
    # Zeta (positionally 6th, merit 1st) is NOT promoted into the top 5.
    assert "Zeta" not in hl


def test_bar_threshold_is_withheld_below_100_settled_rows(tmp_path):
    # [2026-10-02 R4] A threshold derived from 36 settled rows is not a finding.
    # The verdict text is replaced by the size of its own basis.
    (tmp_path / "docs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "docs" / "strong_bar_calibration.json").write_text(
        json.dumps({"overall_gt": 85, "prob_gt": 0.65, "ledgerRows": 36, "confidence": "low"}),
        encoding="utf-8",
    )
    html = _render(tmp_path)
    assert "calibrating — n = 36 settled rows" in html
    assert "below the 100 needed to publish a threshold" in html
    assert "bar: score &gt; 85 AND prob &gt; 65%" not in html
    assert "Strongly Rec" not in html
    # The legacy verdict-table column is relabelled on the same basis.
    assert "Model p claimed (calibrating — n = 36)" in html
    assert "Prob Score" not in html


def test_bar_threshold_publishes_at_100_settled_rows_and_above(tmp_path):
    # Past the 100-row basis the threshold is a real measurement and prints.
    (tmp_path / "docs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "docs" / "strong_bar_calibration.json").write_text(
        json.dumps({"overall_gt": 85, "prob_gt": 0.65, "ledgerRows": 140, "confidence": "high"}),
        encoding="utf-8",
    )
    html = _render(tmp_path)
    assert "bar: score &gt; 85 AND prob &gt; 65%" in html
    assert "140 settled rows, high confidence" in html
    assert "Strongly Rec" in html
    assert "calibrating — n = 36" not in html


def _write_calibration(tmp_path, ledger_rows):
    (tmp_path / "docs").mkdir(parents=True, exist_ok=True)
    body = {"overall_gt": 85, "prob_gt": 0.65, "confidence": "low"}
    if ledger_rows is not ...:
        body["ledgerRows"] = ledger_rows
    (tmp_path / "docs" / "strong_bar_calibration.json").write_text(
        json.dumps(body), encoding="utf-8"
    )


def _verdict_payload(classification):
    payload = _payload()
    payload["verdictTable"] = [
        {
            "rank": 1,
            "market": "Alpha v A2 | Over 2.5",
            "probabilityScore": "54.7%",
            "classification": classification,
            "modelMarketDiff": 4.65,
            "why": "single-lambda; DQS 85",
        }
    ]
    return payload


def test_bar_verdict_labels_are_withheld_below_100_settled_rows(tmp_path):
    # [2026-10-03 P6 X18] The leak R4 left. R4 hid the bar TEXT but the verdict
    # table still quoted each row's `classification` verbatim — so a
    # "STRONGLY Recommended" label still reached the reader on a 36-row basis. A
    # label that says the bar was cleared IS the bar, so it is withheld too.
    for label in ("STRONGLY Recommended", "Recommended"):
        _write_calibration(tmp_path, 36)
        html = _render(tmp_path, _verdict_payload(label))
        cells = re.findall(r'<td class="vt-cls">(.*?)</td>', html, re.DOTALL)
        assert cells, "the verdict table did not render at all"
        for cell in cells:
            assert label not in cell, f"{label!r} leaked below the bar: {cell}"
            assert "bar withheld" in cell
            assert "n = 36 of 100" in cell
        # A descriptive tier claims nothing about a bar, so it stays visible.
        _write_calibration(tmp_path, 36)
        html = _render(tmp_path, _verdict_payload("Viable / Conservative"))
        assert "Viable / Conservative" in re.findall(
            r'<td class="vt-cls">(.*?)</td>', html, re.DOTALL
        )[0]


def test_bar_verdict_labels_publish_at_100_settled_rows(tmp_path):
    # Above the bar's own basis the label is a real verdict and prints.
    _write_calibration(tmp_path, 140)
    html = _render(tmp_path, _verdict_payload("STRONGLY Recommended"))
    cells = re.findall(r'<td class="vt-cls">(.*?)</td>', html, re.DOTALL)
    assert "STRONGLY Recommended" in cells[0]


def test_bar_is_hidden_whenever_the_settled_count_is_unusable(tmp_path):
    # [2026-10-03 P6 X18] Never fabricate the count to get past the threshold.
    # A missing, null, non-integer or negative ledgerRows all count as ZERO
    # settled rows, which is the safe direction: the bar stays hidden.
    for bad in (..., None, "140", 140.0, -5, True):
        _write_calibration(tmp_path, bad)
        html = _render(tmp_path, _verdict_payload("STRONGLY Recommended"))
        assert "bar: score &gt; 85 AND prob &gt; 65%" not in html, (
            f"the bar published on an unusable settled count: {bad!r}"
        )
        assert "Strongly Rec" not in html
        cells = re.findall(r'<td class="vt-cls">(.*?)</td>', html, re.DOTALL)
        assert cells and "STRONGLY Recommended" not in cells[0]


def test_divergence_section_never_calls_a_price_exploitable(tmp_path):
    # [2026-10-03 P6 X6] The panel used to be "Mispricing Report" and ranked
    # "Most exploitable groups" over a column headed "Exploit.". `exploitability`
    # is n x meanAbsEdgePp — a size statistic for ordering a table, not a
    # realised return — so presenting it as exploitability was a claim about
    # someone else's pricing with no settled evidence behind it.
    html = _render(tmp_path, _payload_with_censuses())
    panel = html.split('<div class="summary"><h2>Model–market divergence')[1]
    panel = panel.split("</div>")[0]
    assert "Model–market divergence (shadow)" in html
    for banned in ("Mispricing", "Exploit.", "Most exploitable"):
        assert banned not in panel, f"the divergence panel still says {banned!r}"
    assert "Largest divergences (top 20)" in panel
    assert "<th>Divergence</th>" in panel
    assert "is not evidence that" in panel
    # "exploitable" may appear ONLY inside the sentence that DENIES it. The word
    # is allowed on the page, in a negation — what is forbidden is the panel
    # presenting a divergence as someone else's exploitable error.
    for m in re.finditer("exploitable", panel):
        window = panel[max(0, m.start() - 160):m.end()]
        assert "not evidence that" in window, (
            f"the panel asserts exploitability here: ...{window[-120:]}"
        )


def test_divergence_hit_rate_is_refused_below_n30(tmp_path):
    # [2026-10-03 P6 X6] A realised hit-rate computed from three rows is a
    # number, not a finding. The column must refuse it rather than print it with
    # a small n bolted on.
    payload = _payload_with_censuses()
    payload["divergenceReport"]["settledHitRate"] = [
        {
            "marketClass": "Total O/U",
            "leagueFamily": "Ettan",
            "market": "Over/Under 2.5",
            "n": 3,
            "hitRate": 0.67,
        },
        {
            "marketClass": "Total O/U",
            "leagueFamily": "Ettan",
            "market": "Over/Under 2.5",
            "n": 29,
            "hitRate": 0.62,
        },
    ]
    html = _render(tmp_path, payload)
    assert "62.0%" not in html and "67.0%" not in html
    assert "not measured" in html
    # …and the section says why, rather than showing a thin number.
    assert "ORACLE did not record a realised rate for any group" in html
    assert "needs at least 30 settled rows" in html


def test_divergence_hit_rate_publishes_at_n30_and_above(tmp_path):
    # The positive half: where a settled rate genuinely exists at n >= 30 it is
    # reported, with its own n, and the section says how many groups have one.
    payload = _payload_with_censuses()
    payload["divergenceReport"]["settledHitRate"] = [
        {
            "marketClass": "Total O/U",
            "leagueFamily": "Ettan",
            "market": "Over/Under 2.5",
            "n": 34,
            "hitRate": 0.618,
        }
    ]
    html = _render(tmp_path, payload)
    assert "61.8%" in html
    assert "n = 34" in html
    assert "ORACLE reports the realised rate for 1 of these groups." in html
    assert "not evidence that a price is exploitable" in html


def test_divergence_hit_rate_needs_a_real_integer_n(tmp_path):
    # A rate with no usable n is not published. Only a genuine integer n >= 30
    # opens the column.
    payload = _payload_with_censuses()
    payload["divergenceReport"]["settledHitRate"] = [
        {
            "marketClass": "Total O/U",
            "leagueFamily": "Ettan",
            "market": "Over/Under 2.5",
            "n": "40",
            "hitRate": 0.618,
        },
        {
            "marketClass": "Total O/U",
            "leagueFamily": "Ettan",
            "market": "Over/Under 2.5",
            "n": 40,
            "hitRate": "0.618",
        },
    ]
    html = _render(tmp_path, payload)
    assert "61.8%" not in html
    assert "ORACLE did not record a realised rate for any group" in html


def test_fr_answer_retained_inside_audit_expander(tmp_path):
    html = _render(tmp_path)
    assert '<details class="fr-audit"><summary>Audit</summary>' in html
    # [2026-10-02 STE] The receipt label was the all-caps run "DATA SUPPORT:",
    # which rule N1 reads as an abbreviation and a reader cannot resolve. The
    # branch rewrote the whole answer line in sentences; the expander and the
    # facts it carries are unchanged.
    assert "Data support:" in html


def _render_with_booking(tmp_path, payload, booking):
    base = tmp_path / ".tmp"
    base.mkdir(parents=True, exist_ok=True)
    (base / f"booking_{DATE}.json").write_text(
        json.dumps(booking), encoding="utf-8"
    )
    return _render(tmp_path, payload)


def test_slip_card_uses_booked_totals_with_booked_legs_note(tmp_path):
    # [2026-10-03] The policy card prices ALL board legs for the kind while
    # the book only books the matched legs (2026-10-03 Full Board: policy
    # 8.2B over 39 legs vs booked 797k over 24 legs). KPIs must show the
    # BOOKED numbers with a booked n/m note.
    payload = _payload()
    booking = {
        "tickets": [
            {
                "label": "Full Board (3)",
                "code": "K04EHS",
                "loadUrl": "http://www.sportybet.com/ng/?shareCode=K04EHS",
                "totalOdds": 797818.43,
                "hitProbModel": 0.000001,
                "booked": 24,
                "unmatched": 15,
            }
        ]
    }
    html = _render_with_booking(tmp_path, payload, booking)
    assert "797818.43" in html  # booked total, not the policy 8.00 product
    assert "Booked <b>24/39</b> legs" in html
    assert "K04EHS" in html


def test_slip_card_without_booking_states_not_booked(tmp_path):
    # No booking artifact: the card must say so instead of silently showing
    # policy numbers as if they were booked.
    html = _render(tmp_path)
    assert "not booked yet" in html


def test_long_combo_card_carries_illustrative_note(tmp_path):
    # [2026-10-03] A >10-leg combo's product odds/EV are honest arithmetic
    # but not a betting proposition — the card says so.
    rows = [_candidate(f"Home{i}", f"Away{i}", "Over 2.5") for i in range(11)]
    payload = _payload()
    payload["slipPolicy"] = _slip_policy(rows)
    html = _render(tmp_path, payload)
    assert "illustrative, not a staking proposition" in html


# ── [2026-10-04 §4.3a / §4.4] Supported tier + analyst column ───────────────

def _supported_row(home, away, market, ev=-0.021):
    c = _candidate(home, away, market, ev=ev)
    c["track"] = "supported"
    c["tier"] = "supported"
    c["stakePct"] = 0
    c["c"] = 6
    c["x"] = 0
    return c


def _supported_payload(analyst=False):
    payload = _payload()
    sup = _supported_row("Lyon", "Nice", "Away or Draw")
    payload["selectedTop39"].append(sup)
    codes = payload["slipPolicy"]["codes"]
    codes.append(
        {
            "kind": "supported",
            "label": "Supported (1)",
            "legs": [_slip_leg(sup)],
            "combinedOdds": 2.0,
            "hitProbModel": 0.55,
            "hitProbFair": 0.47,
            "evModel": 0.1,
        }
    )
    if analyst:
        payload["engineMeta"] = {"engine": "python", "analystStatus": "partial"}
        rows = payload["selectedTop39"]
        rows[0]["analyst"] = {"action": "KEEP", "note": "stats agree"}
        rows[1]["analyst"] = {"action": "DOWNGRADE", "note": "<script>alert(1)</script>"}
        sup["analyst"] = {"action": "VETO", "note": "draw-heavy profile"}
    return payload


def _supported_section(html):
    return html.split('<section id="supported"')[1].split("</section>")[0]


def test_old_shape_slate_renders_without_supported_or_analyst(tmp_path):
    # The renderer runs unchanged on slates from before the Supported tier and
    # the analyst stage: four cards, no new section, column or badge.
    html = _render(tmp_path)
    assert html.count('class="slip-card') == 4
    assert "exactly four codes" in html
    assert 'id="supported"' not in html
    assert "Green-flag supported" not in html
    assert "<th>Analyst</th>" not in html
    assert "analyst:" not in html


def test_supported_rows_get_their_own_section_not_the_board(tmp_path):
    html = _render(tmp_path, _supported_payload())
    sec = _supported_section(html)
    assert "Green-flag supported — no price edge (1)" in html
    assert "Lyon v Nice" in sec and "Away or Draw" in sec
    assert "0% (not staked)" in sec
    assert "-2.1%" in sec  # real, negative EV is shown, not hidden
    assert re.search(r'<td class="tp-corr">6</td><td class="tp-corr">0</td>', sec)
    # Value rows never appear in the Supported section ...
    for name in ("Arsenal", "Barcelona", "BTTS Yes"):
        assert name not in sec
    # ... and the Supported row is not a pick: not in the table, not in the count.
    board = re.search(r'<table class="pick-table">(.*?)</tbody>', html, re.DOTALL).group(1)
    assert "Lyon" not in board
    assert "ORACLE Daily Picks (3/39)" in html
    assert "1 supported" in html


def test_fifth_slip_card_is_supported_and_stays_off_the_full_board(tmp_path):
    html = _render(tmp_path, _supported_payload())
    assert html.count('class="slip-card') == 5
    assert "four codes plus the Supported slip" in html
    cards = re.findall(r'<article class="slip-card".*?</article>', html, re.DOTALL)
    by_kind = {re.search(r'data-kind="([^"]+)"', c).group(1): c for c in cards}
    assert "<h3>Supported (1)</h3>" in by_kind["supported"]
    assert "Lyon v Nice" in by_kind["supported"]
    for kind in ("full-board", "goals-only", "dc-only"):
        assert "Lyon" not in by_kind[kind]


def test_supported_leg_leaking_into_full_board_is_stripped_and_repriced(tmp_path):
    payload = _supported_payload()
    codes = {c["kind"]: c for c in payload["slipPolicy"]["codes"]}
    codes["full-board"]["legs"].append(codes["supported"]["legs"][0])
    html = _render(tmp_path, payload)
    full = re.search(r'<article class="slip-card" data-kind="full-board">.*?</article>', html, re.DOTALL).group(0)
    assert "Lyon" not in full
    # EV re-priced from the 3 remaining legs (odds 2.0, p 0.55): 0.55^3*8-1
    assert "Slip EV 33.10%" in full
    assert "Slip EV 18.00%" not in full


def test_supported_slip_without_legs_is_omitted_with_a_reason_never_padded(tmp_path):
    payload = _supported_payload()
    payload["slipPolicy"]["codes"] = [
        c for c in payload["slipPolicy"]["codes"] if c["kind"] != "supported"
    ]
    payload["slipPolicy"]["omissions"] = ["supported: no bookable legs (all unmatched)"]
    html = _render(tmp_path, payload)
    card = re.search(r'<article class="slip-card omitted" data-kind="supported">.*?</article>', html, re.DOTALL).group(0)
    assert "no bookable legs (all unmatched)" in card
    assert html.count('class="slip-card') == 5
    # an empty code is also an omission, not an empty card
    payload["slipPolicy"]["omissions"] = []
    payload["slipPolicy"]["codes"].append({"kind": "supported", "legs": []})
    html2 = _render(tmp_path, payload)
    assert "no bookable Supported legs today" in html2
    assert html2.count('class="slip-card') == 5


def test_analyst_column_badge_and_escaping(tmp_path):
    html = _render(tmp_path, _supported_payload(analyst=True))
    assert html.count("<th>Analyst</th>") == 2  # picks table + supported table
    assert "analyst: partial" in html
    # [2026-10-21 owner ruling] plain words, machine value on hover
    assert '<span class="an an-keep">Kept</span>' in html
    assert '<span class="an an-downgrade">Stake halved</span>' in html
    assert '<span class="an an-veto">Removed</span>' in html
    assert 'title="Opus review: KEEP"' in html
    assert "draw-heavy profile" in html
    # analyst notes are model output: never raw HTML
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def _switch_payload(to=None, note="the model prefers the rung", verdict_to=None):
    """The analyst payload with row 0 switched. `to` is the engine row's target."""
    payload = _supported_payload(analyst=True)
    analyst = {"action": "SWITCH", "note": note}
    if to is not None:
        analyst["to"] = to
    payload["selectedTop39"][0]["analyst"] = analyst
    if verdict_to is not None:
        payload["selectedTop39"][0]["analystVerdict"] = {"action": "SWITCH", "to": verdict_to}
    return payload


def test_switch_row_names_the_target_market(tmp_path):
    """[2026-10-21 owner ruling — Option C] A SWITCH must say where it moved to.

    The badge alone ("Market moved") leaves the reader asking "to what?"; the
    target is the one thing the review adds to the row's own numbers, so it goes
    in the cell, and the raw action + target stay on hover.
    """
    html = _render(tmp_path, _switch_payload(to="Asian Handicap Home (-0.5)"))
    assert '<span class="an an-switch">Market moved: Asian Handicap Home (-0.5)</span>' in html
    assert 'title="Opus review: SWITCH -&gt; Asian Handicap Home (-0.5)"' in html
    # the destination-less badge never appears on a switch that names its target
    assert '<span class="an an-switch">Market moved</span>' not in html
    assert "the model prefers the rung" in html


def test_switch_reads_the_target_from_the_verdict_when_the_row_has_none(tmp_path):
    # [2026-10-21] The engine threads the target either on the row's `analyst`
    # or on `analystVerdict`; the cell must find either one.
    html = _render(tmp_path, _switch_payload(verdict_to="Draw No Bet"))
    assert '<span class="an an-switch">Market moved: Draw No Bet</span>' in html
    assert 'title="Opus review: SWITCH -&gt; Draw No Bet"' in html


def test_switch_without_a_target_says_so_plainly(tmp_path):
    # A move with no destination cannot be acted on, so the cell says that
    # rather than falling back to the bare badge.
    html = _render(tmp_path, _switch_payload(to=None))
    assert '<span class="an an-switch">Market moved: target unavailable</span>' in html
    assert '<span class="an an-switch">Market moved</span>' not in html
    # the raw action is still on hover for the machine reader
    assert 'title="Opus review: SWITCH"' in html
    # whitespace is not a target
    html2 = _render(tmp_path, _switch_payload(to="   "))
    assert '<span class="an an-switch">Market moved: target unavailable</span>' in html2


def test_switch_target_is_escaped(tmp_path):
    html = _render(tmp_path, _switch_payload(to='<script>alert(1)</script>'))
    assert "<script>alert(1)</script>" not in html
    assert "Market moved: &lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_non_switch_rows_are_unchanged_by_the_switch_wording(tmp_path):
    # KEEP / DOWNGRADE / VETO keep their single plain word — no colon, no target.
    html = _render(tmp_path, _supported_payload(analyst=True))
    assert '<span class="an an-keep">Kept</span>' in html
    assert '<span class="an an-downgrade">Stake halved</span>' in html
    assert '<span class="an an-veto">Removed</span>' in html
    assert "Market moved" not in html
    assert "target unavailable" not in html


def test_analyst_absent_or_malformed_does_not_crash(tmp_path):
    payload = _payload()
    payload["engineMeta"] = {"analystStatus": "unavailable"}
    html = _render(tmp_path, payload)
    assert "<th>Analyst</th>" not in html  # nothing carries a verdict
    assert "analyst: off" in html
    payload["selectedTop39"][0]["analyst"] = {"action": "bogus", "note": None}
    payload["selectedTop39"][1]["analyst"] = "KEEP"
    html2 = _render(tmp_path, payload)
    assert "<th>Analyst</th>" in html2
    assert 'class="tp-analyst muted">—</td>' in html2


def test_slip_ev_is_priced_on_booked_odds_and_hit_probability(tmp_path):
    # [2026-10-04 latent fix] Slip EV used to be the policy's full-board EV
    # (+18.00%) printed beside BOOKED odds and BOOKED hit probability.
    booking = {
        "tickets": [
            {"label": "Full Board (3)", "code": "ABC123", "totalOdds": 10.0,
             "hitProbModel": 0.2, "booked": 2, "unmatched": 1}
        ]
    }
    html = _render_with_booking(tmp_path, _payload(), booking)
    full = re.search(r'<article class="slip-card" data-kind="full-board">.*?</article>', html, re.DOTALL).group(0)
    assert "Slip EV 100.00%" in full  # 0.2 x 10 - 1
    assert "Slip EV 18.00%" not in full
    # booked odds with no booked hit probability: no honest EV, so a dash
    booking["tickets"][0].pop("hitProbModel")
    html2 = _render_with_booking(tmp_path, _payload(), booking)
    full2 = re.search(r'<article class="slip-card" data-kind="full-board">.*?</article>', html2, re.DOTALL).group(0)
    assert "Slip EV —" in full2
