"""[W6] Tests for the directive-mode (green-flag-first) report.

The renderer is packages/runtime/scripts/render_top39_html.py. For a board
written by the Python method engine in directive mode it hands the drawing to
packages/runtime/scripts/render_directive.py. These tests render a real, trimmed
pair of files (slate + per-fixture method records + verifier verdicts, cut from
the frozen 2026-10-09 run by packages/runtime/test/fixtures/directive_render/
build_fixture.py) and check that every number on the page equals a number
computed from the JSON.

Run: python -m pytest tools/test_render_directive.py -q --basetemp=.tmp/pytest_tmp_w6 -p no:cacheprovider
"""
import copy
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "packages" / "runtime" / "scripts"
RENDERER = SCRIPTS / "render_top39_html.py"
FIXTURES = REPO / "packages" / "runtime" / "test" / "fixtures" / "directive_render"
DATE = "2026-10-09"
FULL_PAIR = REPO / ".tmp" / "w6"

sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(REPO))
import render_directive as rd  # noqa: E402


# ───────────────────────────── helpers ────────────────────────────────────


def _load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _stage(tmp_path, *, verify=True, method=True, slate_edit=None, method_edit=None, verify_obj=None):
    d = tmp_path / "in"
    d.mkdir(exist_ok=True)
    slate = _load(f"slate_{DATE}.json")
    if slate_edit:
        slate_edit(slate)
    (d / f"slate_{DATE}.json").write_text(json.dumps(slate), encoding="utf-8")
    if method:
        m = _load(f"method_{DATE}.json")
        if method_edit:
            method_edit(m)
        (d / f"method_{DATE}.json").write_text(json.dumps(m), encoding="utf-8")
    if verify:
        v = verify_obj if verify_obj is not None else _load(f"verify_{DATE}.json")
        (d / f"verify_{DATE}.json").write_text(json.dumps(v), encoding="utf-8")
    return d


def _render(tmp_path, d, extra=()):
    out = tmp_path / "out" / f"oracle-top39-bets-{DATE}.html"
    res = subprocess.run(
        [sys.executable, str(RENDERER), DATE, str(d / f"slate_{DATE}.json"), str(out), *extra],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
    )
    return res, out


@pytest.fixture(scope="module")
def board(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("directive")
    d = _stage(tmp)
    res, out = _render(tmp, d)
    assert res.returncode == 0, res.stdout + res.stderr
    html = out.read_text(encoding="utf-8")
    qc = json.loads((out.parent / f"oracle-top39-qc-{DATE}.json").read_text(encoding="utf-8"))
    return {"html": html, "qc": qc, "out": out, "stdout": res.stdout, "dir": d}


def _text(html):
    return re.sub(r"\s+", " ", rd.visible_text(html))


def _kpi(text, label):
    """The number printed beside `label` in the KPI tiles."""
    m = re.search(r"(\d+) " + re.escape(label), text)
    assert m, f"no KPI tile for {label!r}"
    return int(m.group(1))


def _assert_ste_clean(html):
    from tools.ste_lint import lint_html

    rep = lint_html(html)
    found = [(v.rule, v.message, v.sentence[:80]) for v in rep.errors + rep.warnings]
    assert rep.nodes_untagged == 0 and not found, found[:5]


def _picks(method):
    return [r for r in method["records"] if r["status"] == "PICK"]


# ───────────────────────────── detection and wiring ───────────────────────


def test_directive_board_is_stamped_and_qc_passes(board):
    assert rd.RENDERER_VERSION == "directive-2"
    assert '<meta name="oracle-renderer-version" content="directive-2">' in board["html"]
    assert board["qc"]["rendererVersion"] == "directive-2"
    assert board["qc"]["qcPass"] is True, board["qc"]["assertions"]
    assert "directive board" in board["stdout"]


def test_renderer_exposes_version_constant():
    sys.path.insert(0, str(SCRIPTS))
    import importlib

    mod = importlib.import_module("render_top39_html")
    assert mod.RENDERER_VERSION == "directive-2"


def test_is_directive_slate_detection():
    slate = _load(f"slate_{DATE}.json")
    assert rd.is_directive_slate(slate)
    legacy = {"top39": [], "engineMeta": {"engine": "ts"}}
    assert not rd.is_directive_slate(legacy)
    assert not rd.is_directive_slate({"top39": []})
    assert not rd.is_directive_slate(None)


def test_cli_flags_are_removed_before_positional_parsing():
    argv = ["render.py", "2026-10-09", "src.json", "--method", "m.json", "out.html", "--verify=v.json"]
    opts = rd.pop_cli_options(argv)
    assert opts == {"method": "m.json", "verify": "v.json"}
    assert argv == ["render.py", "2026-10-09", "src.json", "out.html"]


def test_method_flag_overrides_sibling_lookup(tmp_path):
    d = _stage(tmp_path, method=False)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    shutil.copy(FIXTURES / f"method_{DATE}.json", elsewhere / "m.json")
    res, out = _render(tmp_path, d, ["--method", str(elsewhere / "m.json")])
    assert res.returncode == 0, res.stdout + res.stderr
    assert "directive-2" in out.read_text(encoding="utf-8")


def test_missing_method_records_fall_back_to_legacy(tmp_path, capsys):
    d = _stage(tmp_path, method=False)
    slate = json.loads((d / f"slate_{DATE}.json").read_text(encoding="utf-8"))
    rc = rd.run(slate, DATE, str(d / f"slate_{DATE}.json"), str(tmp_path / "x.html"), {})
    assert rc is None
    assert "legacy renderer" in capsys.readouterr().out
    assert not (tmp_path / "x.html").exists()


# ───────────────────────────── sections and counts ────────────────────────


def test_all_sections_present(board):
    for sid in ("codes", "summary", "cards", "calibration", "pivots", "nobet", "audit", "verifier", "glossary"):
        assert f'id="{sid}"' in board["html"], sid


def test_title_counts_come_from_the_data(board):
    slate = _load(f"slate_{DATE}.json")
    n = slate["boardCounts"]["selectedRows"]
    assert f"ORACLE Daily Picks ({n}/39)" in board["html"]


def test_summary_table_has_seven_columns_and_one_row_per_pick(board):
    method = _load(f"method_{DATE}.json")
    picks = _picks(method)
    html = board["html"]
    head = re.search(r'<table[^>]*id="summary-table"[^>]*>.*?</thead>', html, re.S).group(0)
    assert len(re.findall(r"<th\b", head)) == 7
    assert html.count('class="pick-row"') == len(picks)
    assert html.count('<details class="pick-card"') == len(picks)


def test_each_fixture_is_drawn_once(board):
    method = _load(f"method_{DATE}.json")
    html = board["html"]
    ids = re.findall(r'<details class="pick-card" id="pick-(\d+)"', html)
    assert len(ids) == len(set(ids))
    rows = re.findall(r'<a href="#pick-(\d+)" data-open="1"', html)
    # One link per summary row, plus one per pivot row; none for any other section.
    pivots = sum(1 for r in _picks(method) if r["pick"]["pivot"])
    assert len(rows) == len(_picks(method)) + pivots
    for r in _picks(method):
        pos = str(r["pick"]["rank"]["position"])
        assert ids.count(pos) == 1


def test_header_kpis_equal_json_counts(board):
    method = _load(f"method_{DATE}.json")
    text = _text(board["html"])
    picks = _picks(method)
    assert _kpi(text, "matches on the list") == len(method["records"])
    assert _kpi(text, "selections in all") == len(picks)
    assert _kpi(text, "STRONG selections") == sum(1 for r in picks if r["pick"]["tier"] == "STRONG")
    assert _kpi(text, "SUPPORTED selections") == sum(1 for r in picks if r["pick"]["tier"] == "SUPPORTED")
    assert _kpi(text, "matches with NO BET") == sum(1 for r in method["records"] if r["status"] == "NO_BET")
    assert _kpi(text, "moved to Asian Handicap") == sum(1 for r in picks if r["pick"]["pivot"])


def test_codes_card_has_one_row_per_slip_with_legs_and_total_odds(board):
    method = _load(f"method_{DATE}.json")
    html = board["html"]
    assert len(re.findall(r"<tr data-slip=", html)) == 5
    for key, label in rd.SLIP_LABELS.items():
        legs = method["slips"][key]
        prod = 1.0
        for l in legs:
            prod *= l["odds"]
        row = re.search(rf'<tr data-slip="{key}".*?</tr>', html, re.S).group(0)
        cells = re.findall(r'<td[^>]*data-label="(?:Legs|Total odds)"[^>]*>(.*?)</td>', row, re.S)
        assert cells[0].strip() == str(len(legs))
        assert cells[1].strip() == (f"{prod:,.2f}" if prod < 1000 else f"{prod:,.0f}")
        assert label in row


def test_booking_codes_are_shown_when_a_booking_file_exists(tmp_path):
    d = _stage(tmp_path)
    (d / f"booking_{DATE}.json").write_text(
        json.dumps({"codes": {"BANKERS": "ABC123", "ACCA39": {"code": "XYZ789", "legs": 13, "totalOdds": 12.5}}}),
        encoding="utf-8",
    )
    res, out = _render(tmp_path, d, ["--booking", str(d / f"booking_{DATE}.json")])
    assert res.returncode == 0, res.stdout + res.stderr
    html = out.read_text(encoding="utf-8")
    assert "ABC123" in html and "XYZ789" in html
    assert "booked 13" in html


def test_summary_rows_carry_the_pick_values(board):
    method = _load(f"method_{DATE}.json")
    html = board["html"]
    for r in _picks(method):
        p = r["pick"]
        pos = p["rank"]["position"]
        row = re.search(rf'<tr class="pick-row"[^>]*>(?:(?!</tr>).)*?#{pos} .*?</tr>', html, re.S).group(0)
        assert f'{p["odds"]:.2f}' in row
        assert f'{p["edge"] * 100:+.1f} pts' in row
        assert f'{len(p["green"])}/{len(p["applicable"])} green' in row
        assert p["tier"] in row


def test_pick_card_shows_family_gate_lambda_and_booking_blocks(board):
    method = _load(f"method_{DATE}.json")
    html = board["html"]
    r = _picks(method)[0]
    p = r["pick"]
    card = re.search(rf'<details class="pick-card" id="pick-{p["rank"]["position"]}".*?</details>', html, re.S).group(0)
    text = _text(card)
    for fam, pf in p["per_family"].items():
        assert fam in text
        assert f'{pf["p_debiased"] * 100:.1f}%' in text
    assert f'{p["fair"] * 100:.1f}%' in text
    assert "Veto gap" in text and "met" in text
    assert "Combined" in text and "Top 3 scores" in text
    assert p["book_as"]["market_name"] in text
    assert f'{p["offset"] * 100:+.2f}' in text
    assert f'{r["dq"]["score"]:.3f}' in text
    assert "✓ green" in card


def test_pivot_note_names_the_restricted_market_and_the_replacement(board):
    method = _load(f"method_{DATE}.json")
    html = board["html"]
    pivots = [r for r in _picks(method) if r["pick"]["pivot"]]
    assert pivots, "fixture must contain a pivot"
    for r in pivots:
        frm = r["pick"]["pivot"]["from_type_key"].replace("Over/Under ", "")
        note = rd.pivot_note(r["pick"])
        assert frm in note and r["pick"]["type_key"] in note
        assert note.replace("&", "&amp;") in html or rd.esc(note) in html


def test_pivot_accounting_matches_the_records(board):
    method = _load(f"method_{DATE}.json")
    text = _text(board["html"])
    pivots = sum(1 for r in _picks(method) if r["pick"]["pivot"])
    fell = sum(1 for r in method["records"] if r["status"] == "NO_BET" and r["no_bet"]["reason"] == "RESTRICTED_NO_PIVOT")
    assert _kpi(text, "matches moved to another market") == pivots
    assert _kpi(text, "matches with no selection") == fell
    assert _kpi(text, "matches where the best market is restricted") == pivots + fell


def test_no_bet_census_counts_each_reason_and_explains_the_closest_failure(board):
    method = _load(f"method_{DATE}.json")
    text = _text(board["html"])
    for reason, plain in rd.NO_BET_PLAIN.items():
        n = sum(1 for r in method["records"] if r["status"] == "NO_BET" and r["no_bet"]["reason"] == reason)
        assert f"{n} {plain.replace('[[', '').replace(']]', '')}" in text, reason
    for r in method["records"]:
        cc = (r.get("no_bet") or {}).get("closest_candidate")
        if cc:
            assert cc["type_key"] in text
            assert rd.why_plain(cc["why_rejected"][0], rd.load_params()) in text


def test_calibration_panel_shows_dials_and_every_offset(board):
    method = _load(f"method_{DATE}.json")
    cal = method["calibration"]
    text = _text(board["html"])
    assert f'{cal["H"]:.2f}' in text and f'{cal["rho"]:.2f}' in text and f'{cal["S"]:.2f}' in text
    for k, v in method["offsets"].items():
        assert k in text
    assert f'Corrections for {len(method["offsets"])} market types' in text


# ───────────────────────────── self audit ─────────────────────────────────


def _model(method=None, slate=None, verify=None):
    method = method or _load(f"method_{DATE}.json")
    slate = slate or _load(f"slate_{DATE}.json")
    return rd.build_model(slate, method, verify, None, rd.load_params(), DATE)


def test_self_audit_passes_on_the_real_board_and_lists_every_check(board):
    items = rd.self_audit(_model())
    assert len(items) >= 10 and all(i["ok"] for i in items), [i for i in items if not i["ok"]]
    text = _text(board["html"])
    assert f"All {len(items)} checks pass" in text
    for i in items:
        assert i["title"] in text


def _fail_ids(m):
    return {i["id"] for i in rd.self_audit(m) if not i["ok"]}


def test_self_audit_catches_a_shipped_under_selection():
    method = _load(f"method_{DATE}.json")
    r = _picks(method)[0]
    r["pick"]["cat"], r["pick"]["side"] = "Over/Under", "Under 3.5"
    assert "restricted" in _fail_ids(_model(method))


def test_self_audit_catches_two_picks_for_one_fixture_and_oversized_slips():
    method = _load(f"method_{DATE}.json")
    method["records"].append(copy.deepcopy(_picks(method)[0]))
    method["slips"]["ACCA39"] = method["slips"]["ACCA39"] * 4
    ids = _fail_ids(_model(method))
    assert {"one_per_fixture", "slip_sizes", "cap_per_type"} <= ids


def test_self_audit_catches_weak_flags_bad_edge_and_late_kickoff():
    method = _load(f"method_{DATE}.json")
    p = _picks(method)
    p[0]["pick"]["opposing"] = ["Season"]
    p[1]["pick"]["edge"] = 0.2
    p[2]["kickoff_utc"] = "2026-10-09T14:30:00Z"
    ids = _fail_ids(_model(method))
    assert {"flags", "value_gates", "kickoff"} <= ids


def test_self_audit_catches_census_and_board_mismatch():
    method = _load(f"method_{DATE}.json")
    method["census"]["STRONG"] += 1
    slate = _load(f"slate_{DATE}.json")
    slate["selectedTop39"] = slate["selectedTop39"][:-1]
    ids = _fail_ids(_model(method, slate))
    assert {"census", "board_is_acca"} <= ids


def test_failed_audit_is_loud_in_the_html(tmp_path):
    d = _stage(tmp_path, method_edit=lambda m: _picks(m)[0]["pick"].update(edge=0.5))
    res, out = _render(tmp_path, d)
    assert res.returncode == 0, res.stdout + res.stderr
    text = _text(out.read_text(encoding="utf-8"))
    assert "checks fail" in text
    _assert_ste_clean(out.read_text(encoding="utf-8"))
    qc = json.loads((out.parent / f"oracle-top39-qc-{DATE}.json").read_text(encoding="utf-8"))
    assert qc["informational"]["selfAuditAllPass"] is False


# ───────────────────────────── verifier panel ─────────────────────────────


def test_verifier_panel_shows_the_verdict_counts(board):
    verify = _load(f"verify_{DATE}.json")
    text = _text(board["html"])
    assert "All checks pass" in text
    s = verify["summary"]
    assert _kpi(text, "selections checked") == s["total"]
    assert f'mode {verify["mode"]}' in text
    assert board["qc"]["informational"]["verifierAllPass"] is True


def test_verifier_not_run_note_when_no_verify_file(tmp_path):
    d = _stage(tmp_path, verify=False)
    res, out = _render(tmp_path, d)
    assert res.returncode == 0, res.stdout + res.stderr
    text = _text(out.read_text(encoding="utf-8"))
    assert "The Verifier did not run for this board" in text
    assert "All checks pass. The second engine" not in text
    _assert_ste_clean(out.read_text(encoding="utf-8"))


def test_verifier_alerts_and_drops_are_rendered(tmp_path):
    v = _load(f"verify_{DATE}.json")
    v["picks"][0]["verdict"] = "DROP"
    v["picks"][0]["reasons"] = ["SAFETY_CHECK_X"]
    v["summary"] = {"total": len(v["picks"]), "PASS": len(v["picks"]) - 1, "DROP": 1, "SAFETY_ONLY": 0}
    v["alerts"] = ["SAFETY_DROP: 1 selection failed"]
    v["all_checks_pass"] = False
    d = _stage(tmp_path, verify_obj=v)
    res, out = _render(tmp_path, d)
    assert res.returncode == 0, res.stdout + res.stderr
    html = out.read_text(encoding="utf-8")
    text = _text(html)
    assert "SAFETY_DROP: 1 selection failed" in text and "SAFETY_CHECK_X" in text
    assert "Not all checks pass" in text
    assert "Verifier DROP" in text
    _assert_ste_clean(html)


# ───────────────────────────── slate extras ───────────────────────────────


def test_no_bet_fixtures_list_in_slate_is_handled(tmp_path):
    extra = [{"eventId": "sr:match:0", "home": "Alpha FC", "away": "Beta FC", "reason": "NO_MARKET_PASSES"}]
    d = _stage(tmp_path, slate_edit=lambda s: s.update(noBetFixtures=extra))
    res, out = _render(tmp_path, d)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "Alpha FC v Beta FC" in out.read_text(encoding="utf-8")


def test_no_bet_fixtures_count_form_and_absent_form_are_fine(tmp_path):
    for i, edit in enumerate((lambda s: s.update(noBetFixtures=276), lambda s: s.pop("noBetFixtures", None))):
        sub = tmp_path / f"case{i}"
        sub.mkdir()
        d = _stage(sub, slate_edit=edit)
        res, out = _render(sub, d)
        assert res.returncode == 0, res.stdout + res.stderr
        assert "directive-2" in out.read_text(encoding="utf-8")


def test_empty_board_renders_a_no_bet_day(tmp_path):
    def empty(m):
        for r in m["records"]:
            if r["status"] == "PICK":
                r["status"], r["pick"] = "NO_BET", None
                r["no_bet"] = {"reason": "NO_MARKET_PASSES", "detail": "x", "closest_candidate": None}
        m["slips"] = {k: [] for k in m["slips"]}
        m["census"].update(STRONG=0, SUPPORTED=0, NO_BET=len(m["records"]), pivots=0)

    def slate_empty(s):
        s["selectedTop39"] = s["top39"] = []
        s["boardCounts"]["selectedRows"] = 0

    d = _stage(tmp_path, method_edit=empty, slate_edit=slate_empty)
    res, out = _render(tmp_path, d)
    assert res.returncode == 0, res.stdout + res.stderr
    text = _text(out.read_text(encoding="utf-8"))
    assert "No match met all rules today." in text
    _assert_ste_clean(out.read_text(encoding="utf-8"))
    assert "ORACLE Daily Picks (0/39)" in text


# ───────────────────────────── interactive layer and prose ────────────────


def test_page_is_self_contained_and_interactive(board):
    html = board["html"]
    assert not re.search(r"<script[^>]+src=", html)
    assert not re.search(r"<link[^>]+href=\"https?:", html)
    assert "http://" not in re.sub(r"<script.*?</script>", "", html, flags=re.S).replace("http://www.w3.org", "")
    for needle in ("f-slip", "f-tier", "f-gr", "c-expand", "c-collapse", "data-sort"):
        assert needle in html
    assert "max-width:640px" in html  # the narrow-screen layout


def test_no_placeholder_strings(board):
    text = rd.visible_text(board["html"])
    assert not re.search(r"\b(TBD|lorem|N/A|undefined|NaN|null)\b", text, re.I)
    assert not re.search(r"\bNone\b", text)


def test_prose_passes_the_ste_language_gate(board):
    from tools.ste_lint import lint_html

    rep = lint_html(board["html"])
    assert rep.nodes_untagged == 0
    assert len(rep.errors) == 0, [(v.rule, v.message, v.sentence[:80]) for v in rep.errors[:5]]
    assert len(rep.warnings) == 0, [(v.rule, v.message, v.sentence[:80]) for v in rep.warnings[:5]]


def test_glossary_and_rule_numbers_come_from_the_params_file():
    P = rd.load_params()
    text = " ".join(d for _, d in rd.glossary(P))
    assert f'{P["gates"]["edge_min"] * 100:.0f} points or more' in text
    assert f'{P["gates"]["veto_abs_gap"] * 100:.0f} points' in text
    P2 = rd.load_params()
    P2["gates"]["edge_min"] = 0.05
    assert "5 points or more" in " ".join(d for _, d in rd.glossary(P2))


# ───────────────────────────── scoreline fidelity ─────────────────────────


def test_scoreline_grid_reproduces_the_engines_1x2_probability():
    """The report's own grid must agree with the engine's p_raw (method spec 4.1, 4.7)."""
    method = _load(f"method_{DATE}.json")
    rho = method["calibration"]["rho"]
    checked = 0
    for r in method["records"]:
        cand = next((c for c in r.get("candidates") or [] if c["type_key"] == "1X2 Home"), None)
        if not cand or not r.get("families"):
            continue
        sw = acc = 0.0
        for fam in cand["per_family"]:
            f = r["families"][fam]
            if not (f["applicable"] and f["w"] and f["w"] > 0):
                continue
            g = rd.score_grid(f["lh"], f["la"], rho)
            ph = sum(g[i][j] for i in range(11) for j in range(11) if i > j)
            sw += f["w"]
            acc += f["w"] * ph
        assert abs(acc / sw - cand["p_raw"]) < 1e-6, r["home"]
        checked += 1
    assert checked >= 3


def test_top_scorelines_are_sorted_and_sum_below_one():
    method = _load(f"method_{DATE}.json")
    r = _picks(method)[0]
    s = rd.top_scorelines(r)
    assert len(s) == 3
    assert s[0]["p"] >= s[1]["p"] >= s[2]["p"] > 0
    assert sum(x["p"] for x in s) < 1


# ───────────────────────────── the full real pair (optional) ──────────────


@pytest.mark.skipif(
    not (FULL_PAIR / f"slate_{DATE}.json").exists() or not (FULL_PAIR / f"method_{DATE}.json").exists(),
    reason="full 2026-10-09 pair not generated (see build_fixture.py for the commands)",
)
def test_full_real_pair_renders_with_matching_counts(tmp_path):
    shutil.copy(FULL_PAIR / f"slate_{DATE}.json", tmp_path / f"slate_{DATE}.json")
    shutil.copy(FULL_PAIR / f"method_{DATE}.json", tmp_path / f"method_{DATE}.json")
    if (FULL_PAIR / f"verify_{DATE}.json").exists():
        shutil.copy(FULL_PAIR / f"verify_{DATE}.json", tmp_path / f"verify_{DATE}.json")
    res, out = _render(tmp_path, tmp_path)
    assert res.returncode == 0, res.stdout + res.stderr
    method = json.loads((tmp_path / f"method_{DATE}.json").read_text(encoding="utf-8"))
    html = out.read_text(encoding="utf-8")
    assert html.count('class="pick-row"') == len(_picks(method))
    text = _text(html)
    assert _kpi(text, "matches on the list") == len(method["records"])
    qc = json.loads((out.parent / f"oracle-top39-qc-{DATE}.json").read_text(encoding="utf-8"))
    assert qc["qcPass"] and qc["informational"]["selfAuditAllPass"]
