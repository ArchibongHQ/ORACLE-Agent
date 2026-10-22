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
REF_FIXTURES = REPO / "packages" / "runtime" / "test" / "fixtures" / "directive_render"
#: METHOD_VERSION 2026-10-11.1 (Shin fair, EV gate, evidence groups, logit recalibration)
FIXTURES = REF_FIXTURES / "normative"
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
    from ste_tag import tag_document  # the shipped page has no data-ste tags: tag it as run() does
    from tools.ste_lint import lint_html

    rep = lint_html(tag_document(html))
    found = [(v.rule, v.message, v.sentence[:80]) for v in rep.errors + rep.warnings]
    assert rep.nodes_untagged == 0 and not found, found[:5]


def _picks(method):
    return [r for r in method["records"] if r["status"] == "PICK"]


def _board_booking(board):
    """The booking file the board fixture's render picked up.

    `_render` passes no --booking flag, so run() takes booking_<DATE>.json beside
    the slate or under .tmp (the renderer's own sibling lookup). None when no such
    file exists, in which case the board is on a planned basis.
    """
    path = rd.find_sibling(f"booking_{DATE}.json", str(board["dir"] / f"slate_{DATE}.json"))
    if not path:
        return None
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def _board_model(board):
    """build_model over the fixture inputs with the booking the renderer used, so
    expectations are on the booked legs when a code exists (audited §18.4)."""
    return rd.build_model(
        _load(f"slate_{DATE}.json"),
        _load(f"method_{DATE}.json"),
        _load(f"verify_{DATE}.json"),
        _board_booking(board),
        rd.load_params(),
        DATE,
    )


# ───────────────────────────── detection and wiring ───────────────────────


def test_directive_board_is_stamped_and_qc_passes(board):
    assert rd.RENDERER_VERSION == "directive-5"
    assert '<meta name="oracle-renderer-version" content="directive-5">' in board["html"]
    assert board["qc"]["rendererVersion"] == "directive-5"
    assert board["qc"]["qcPass"] is True, board["qc"]["assertions"]
    assert "directive board" in board["stdout"]


def test_renderer_exposes_version_constant():
    sys.path.insert(0, str(SCRIPTS))
    import importlib

    mod = importlib.import_module("render_top39_html")
    assert mod.RENDERER_VERSION == "directive-5"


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
    assert "directive-5" in out.read_text(encoding="utf-8")


def test_missing_method_records_of_a_directive_slate_stop_the_render(tmp_path, capsys):
    # [WS4/H8] a directive slate with no method file is an error, never the legacy renderer
    d = _stage(tmp_path, method=False)
    slate = json.loads((d / f"slate_{DATE}.json").read_text(encoding="utf-8"))
    rc = rd.run(slate, DATE, str(d / f"slate_{DATE}.json"), str(tmp_path / "x.html"), {})
    assert rc == 2
    err = capsys.readouterr().err
    assert "ERROR" in err and "--method" in err
    assert not (tmp_path / "x.html").exists()


# ───────────────────────────── sections and counts ────────────────────────


def test_all_sections_present(board):
    for sid in ("codes", "summary", "odds", "cards", "calibration", "pivots", "nobet", "audit", "verifier", "glossary"):
        assert f'id="{sid}"' in board["html"], sid


def test_title_counts_come_from_the_data(board):
    slate = _load(f"slate_{DATE}.json")
    n = slate["boardCounts"]["selectedRows"]
    assert f"ORACLE Daily Picks ({n}/39)" in board["html"]


def test_summary_table_has_eight_columns_and_one_row_per_pick(board):
    method = _load(f"method_{DATE}.json")
    picks = _picks(method)
    html = board["html"]
    head = re.search(r'<table[^>]*id="summary-table"[^>]*>.*?</thead>', html, re.S).group(0)
    assert len(re.findall(r"<th\b", head)) == 8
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
    # [audit 2026-10-12] NO BET after analysis and "not analysed" are separate tiles
    # (10-11 printed 731 "NO BET" against a census NO_BET of 176).
    pre = ("BETTING_CLOSED", "INSUFFICIENT_DATA")
    nob = [r for r in method["records"] if r["status"] == "NO_BET"]
    assert _kpi(text, "matches with NO BET after analysis") == sum(1 for r in nob if r["no_bet"]["reason"] not in pre)
    assert _kpi(text, "matches not analysed") == sum(1 for r in nob if r["no_bet"]["reason"] in pre)
    assert _kpi(text, "moved to Asian Handicap") == sum(1 for r in picks if r["pick"]["pivot"])


def test_codes_card_has_one_row_per_slip_with_legs_and_total_odds(board):
    # [§18.4] booked basis: when a code exists the total odds is the booked total,
    # and the legs cell names the booked count when it differs from the plan.
    m = _board_model(board)
    html = board["html"]
    assert len(re.findall(r"<tr data-slip=", html)) == 5
    for s in m["slip_rows"]:
        row = re.search(rf'<tr data-slip="{s["key"]}".*?</tr>', html, re.S).group(0)
        cells = re.findall(r'<td[^>]*data-label="(?:Legs|Total odds)"[^>]*>(.*?)</td>', row, re.S)
        legs_txt = str(s["legs"])
        if s["booked_legs"] is not None and s["booked_legs"] != s["legs"]:
            legs_txt += f" (booked {s['booked_legs']})"
        assert _text(cells[0]).strip() == legs_txt
        total = s["booked_total"] if s["booked_total"] is not None else s["total_odds"]
        assert cells[1].strip() == rd._total(total)
        assert s["label"] in _text(row)
        if s["code"]:
            assert s["code"] in row


def test_booking_codes_are_shown_when_a_booking_file_exists(tmp_path):
    d = _stage(tmp_path)
    (d / f"booking_{DATE}.json").write_text(
        json.dumps({"codes": {"BANKERS": "ABC123", "ACCA39": {"code": "XYZ789", "legs": 7, "totalOdds": 12.5}}}),
        encoding="utf-8",
    )
    res, out = _render(tmp_path, d, ["--booking", str(d / f"booking_{DATE}.json")])
    assert res.returncode == 0, res.stdout + res.stderr
    html = out.read_text(encoding="utf-8")
    assert "ABC123" in html and "XYZ789" in html
    assert "booked 7" in html


def test_summary_rows_carry_the_pick_values(board):
    method = _load(f"method_{DATE}.json")
    html = board["html"]
    for r in _picks(method):
        p = r["pick"]
        pos = p["rank"]["position"]
        row = re.search(rf'<tr class="pick-row"[^>]*>(?:(?!</tr>).)*?#{pos} .*?</tr>', html, re.S).group(0)
        assert f'{p["odds"]:.2f}' in row
        assert f'{p["edge"] * 100:+.1f} pts' in row
        g, o, a, by_group = rd.flag_counts(p)
        assert by_group and f'{g}/{a} groups green' in row
        assert f'{p["ev_gate"] * 100:+.1f}%' in row and f'{p["ev"] * 100:+.1f}%' in row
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
    rc = p["recal"]
    assert f'a {rc["a"]:.3f}, b {rc["b"]:.3f}' in text
    assert f'{p["c"] * 100:.1f}%' in text and f'{p["fair_prop"] * 100:.1f}%' in text
    assert f'{p["ev_gate"] * 100:+.1f}%' in text and "EV gate" in text
    assert "Do the groups of sources agree?" in text
    for g in p["groups"]:
        assert g in text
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


def test_calibration_panel_shows_dials_recalibration_and_every_market_type(board):
    method = _load(f"method_{DATE}.json")
    cal = method["calibration"]
    text = _text(board["html"])
    assert f'{cal["H"]:.2f}' in text and f'{cal["rho"]:.2f}' in text and f'{cal["S"]:.2f}' in text
    for k in method["offsets"]:
        assert k in text
    assert f'Matches for {len(method["offsets"])} market types' in text
    # the normative profile has no per-type offsets: the table must not claim any
    assert "Corrections for" not in text
    # recalibration (a, b, source, n) per class, as the engine wrote it
    for k, v in method["recalibration"].items():
        row = re.search(rf"<tr><td[^>]*>{k}<div.*?</tr>", board["html"], re.S).group(0)
        cells = _text(row)
        assert f'{v["a"]:.3f}' in cells and f'{v["b"]:.3f}' in cells and str(v["n"]) in cells
    bt = method["benter"]
    assert f'alpha {bt["alpha"]:.2f}, beta {bt["beta"]:.2f}' in text
    assert method["method_state_sha256"] is None and "Learned state file not learned yet" in text


def test_calibration_panel_shows_the_state_file_stamp_when_learned(tmp_path):
    sha = "ab12" * 16
    d = _stage(tmp_path, method_edit=lambda m: m.update(method_state_sha256=sha))
    res, out = _render(tmp_path, d)
    assert res.returncode == 0, res.stdout + res.stderr
    text = _text(out.read_text(encoding="utf-8"))
    assert sha[:16] in text and "not learned yet" not in text.split("Learned state file")[1][:40]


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
    r["pick"]["cat"], r["pick"]["side"] = "Over/Under", "Under 2.5"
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
    p[0]["pick"]["opposing_groups"] = ["Recent5"]
    p[1]["pick"]["edge"] = 0.2
    p[2]["kickoff_utc"] = "2026-10-09T14:30:00Z"
    ids = _fail_ids(_model(method))
    assert {"flags", "value_gates", "kickoff"} <= ids


def test_self_audit_flags_rule_falls_back_to_families_without_groups():
    method = _load(f"method_{DATE}.json")
    p = _picks(method)[0]["pick"]
    for k in ("groups", "green_groups", "opposing_groups"):
        p.pop(k, None)
    p["opposing"] = ["Season"]
    assert "flags" in _fail_ids(_model(method))


def test_self_audit_catches_a_negative_ev_gate():
    method = _load(f"method_{DATE}.json")
    _picks(method)[0]["pick"]["ev_gate"] = -0.01
    assert "ev_gate" in _fail_ids(_model(method))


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
        assert "directive-5" in out.read_text(encoding="utf-8")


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
    from ste_tag import tag_document  # the shipped page has no data-ste tags: tag it as run() does
    from tools.ste_lint import lint_html

    rep = lint_html(tag_document(board["html"]))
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
            # METHOD 16.7: full time is the convolution of the two half grids
            g = rd.score_grid_ft(f["lh"], f["la"], rho, r["fh_share"], method["method"]["halves_coherent"])
            ph = sum(g[i][j] for i in range(len(g)) for j in range(len(g)) if i > j)
            sw += f["w"]
            acc += f["w"] * ph
        assert abs(acc / sw - cand["p_raw"]) < 1e-6, r["home"]
        checked += 1
    assert checked >= 3


def test_top_scorelines_are_sorted_and_sum_below_one():
    method = _load(f"method_{DATE}.json")
    r = _picks(method)[0]
    s = rd.top_scorelines(r, coherent=method["method"]["halves_coherent"])
    assert len(s) == 3
    assert s[0]["p"] >= s[1]["p"] >= s[2]["p"] > 0
    assert sum(x["p"] for x in s) < 1


# ───────────────────────────── [§16.11] honest report ─────────────────────


def test_bankers_display_name_everywhere_and_no_word_safe(board):
    name = "Shortest-priced, all sources agree"
    assert rd.SLIP_LABELS["BANKERS"] == name and rd.BANKERS_LABEL == name
    html = board["html"]
    text = _text(html)
    assert name in text
    assert not re.search(r"\bBankers?\b", text), re.findall(r".{30}\bBankers?\b.{30}", text)[:3]
    assert not re.search(r"\bsafe\b", text, re.I)
    # the data key is unchanged
    assert 'data-slip="BANKERS"' in html and '<option value="BANKERS"' in html
    assert "safe" not in " ".join(rd.slip_notes(rd.load_params()).values()).lower().split()


def test_elite_line_counts_the_opus_actions_instead_of_claiming_none():
    #: [2026-10-22 audit finding a2 §4 / WP-3] "The Opus review did not lower it" was printed
    #: whenever `reviewed > 0`, which only proves the review READ the legs: the x0.5 lives in
    #: analyst.apply_verdicts, which the method path never enters (run.py:680-684). The line is
    #: now counted from `analyst.verdicts`, so it states what happened and nothing more.
    P = {}
    keys = ["e1|Over/Under Over 2.5"]
    # no verdict recorded on this leg -> the review did not run here
    note = rd.slip_notes_seven(P, {"reviewed": 12}, keys)["ELITE_BANKERS"]
    assert "did not run on these legs" in note
    # read, kept -> says "lowered none", not "did not lower it"
    note = rd.slip_notes_seven(P, {"reviewed": 1, "verdicts": {keys[0]: {"action": "KEEP"}}}, keys)["ELITE_BANKERS"]
    assert "read 1 of the 1 legs here and lowered none" in note
    # an actual downgrade is named with its count
    note = rd.slip_notes_seven(P, {"reviewed": 1, "verdicts": {keys[0]: {"action": "DOWNGRADE"}}}, keys)["ELITE_BANKERS"]
    assert "lowered 1 of them" in note
    for a in ({"reviewed": 12}, {"reviewed": 1, "verdicts": {keys[0]: {"action": "KEEP"}}},
              {"reviewed": 1, "verdicts": {keys[0]: {"action": "DOWNGRADE"}}}):
        assert "did not lower it" not in rd.slip_notes_seven(P, a, keys)["ELITE_BANKERS"]


def test_elite_keys_come_from_the_slip_the_table_renders():
    method = {"slips": {"ELITE_BANKERS": [
        {"eventId": "e1", "type_key": "Corners - Over/Under Over 9.5"},
        {"eventId": "e2", "type_key": "Over/Under Over 2.5"},
        {"eventId": "e3"},  # no type_key: cannot be matched to a verdict, so it is skipped
    ]}}
    assert rd.elite_keys_here(method) == ["e1|Corners - Over/Under Over 9.5", "e2|Over/Under Over 2.5"]
    assert rd.elite_keys_here({}) == []


def test_slip_value_is_computed_from_the_legs():
    # hand numbers: p 0.8 and 0.5 -> 0.40; fair 0.7 and 0.6 -> 0.42; odds 1.4 x 2.0 = 2.8
    cands = {"a": {"p": 0.8, "fair": 0.7}, "b": {"p": 0.5, "fair": 0.6}}
    legs = [{"eventId": "a"}, {"eventId": "b"}]
    v = rd.slip_value(legs, lambda l: cands[l["eventId"]], 2.8)
    assert v["p_model"] == pytest.approx(0.40) and v["p_market"] == pytest.approx(0.42)
    assert v["one_in_market"] == pytest.approx(1 / 0.42) and v["one_in_model"] == pytest.approx(2.5)
    # [§17.3] no return multiple is computed any more
    assert not [k for k in v if k.startswith("er_")]
    # a missing number makes that side unknown, never a guess
    cands["b"]["fair"] = None
    v = rd.slip_value(legs, lambda l: cands[l["eventId"]], 2.8)
    assert v["p_market"] is None and v["one_in_market"] is None and v["p_model"] == pytest.approx(0.40)
    # ... unless the method wrote its own joint chance for the slip
    v = rd.slip_value(legs, lambda l: cands[l["eventId"]], 2.8, {"fair_joint": 0.25, "p_joint": 0.9})
    assert v["p_market"] == 0.25 and v["one_in_market"] == pytest.approx(4.0)
    assert v["p_model"] == pytest.approx(0.40)  # complete legs win over the meta
    assert rd.slip_value([], lambda l: {}, None, {"fair_joint": 0.25})["p_market"] is None


def test_each_slip_shows_market_chance_model_chance_and_total_odds_and_no_return(board):
    # [§18.4] booked basis: chances use the booked legs and the total is the booked
    # total when a code exists, else the planned legs and their product.
    m = _board_model(board)
    by_key = {s["key"]: s for s in m["slip_rows"]}
    html = board["html"]
    for key in rd.SLIP_ORDER:
        s = by_key[key]
        total = s["booked_total"] if s["booked_total"] is not None else s["total_odds"]
        row = re.search(rf'<tr data-slipvalue="{key}".*?</tr>', html, re.S).group(0)
        cells = [_text(c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        assert cells[1:] == [rd._chance(s["p_market"]), rd._chance(s["p_model"]), rd._total(total)], (key, cells)
        if rd._is_num(s["p_market"]):
            assert f"about 1 in {rd._one_in(s['one_in_market'])}" in cells[0]
    assert html.count("<tr data-slipvalue=") == 5
    text = _text(html)
    assert "Chance of each slip" in text
    for gone in ("Return if our chance is right", "Return at the market chance", "Chance and return of each slip"):
        assert gone not in text
    table = re.search(r'<table[^>]*id="slip-value-table".*?</table>', html, re.S).group(0)
    assert not re.search(r"[+-][\d,]+\.\d%", _text(table)), "no +45,678%-style return figures"


def test_one_in_and_chance_are_readable_for_slips_that_almost_never_win():
    assert rd._one_in(14.2) == "14" and rd._one_in(5.31) == "5.3" and rd._one_in(7101441721568.0) == "7,101,441,721,568"
    assert rd._one_in(1e21) == "more than 1,000,000,000,000,000" and rd._one_in(None) == "—"
    assert rd._chance(0.19012) == "19.01%" and rd._chance(1e-9) == "less than 0.01%" and rd._chance(None) == "—"


def test_ev_column_shows_ev_and_ev_gate_and_no_badge_on_a_clean_board(board):
    method = _load(f"method_{DATE}.json")
    html = board["html"]
    head = re.search(r'<table[^>]*id="summary-table"[^>]*>.*?</thead>', html, re.S).group(0)
    assert ">EV</button>" in head
    assert "negative value at these odds" not in html
    for r in _picks(method):
        p = r["pick"]
        row = re.search(rf'<tr class="pick-row"[^>]*>(?:(?!</tr>).)*?#{p["rank"]["position"]} .*?</tr>', html, re.S).group(0)
        assert f'{p["ev_gate"] * 100:+.1f}%' in row and f'{p["ev"] * 100:+.1f}%' in row


def test_red_badge_when_ev_gate_is_negative(tmp_path):
    def edit(m):
        _picks(m)[0]["pick"]["ev_gate"] = -0.0123

    d = _stage(tmp_path, method_edit=edit)
    res, out = _render(tmp_path, d)
    assert res.returncode == 0, res.stdout + res.stderr
    html = out.read_text(encoding="utf-8")
    pos = _picks(_load(f"method_{DATE}.json"))[0]["pick"]["rank"]["position"]
    row = re.search(rf'<tr class="pick-row"[^>]*>(?:(?!</tr>).)*?#{pos} .*?</tr>', html, re.S).group(0)
    assert "negative value at these odds" in row and "chip bad" in row and "-1.2%" in row
    card = re.search(rf'<details class="pick-card" id="pick-{pos}".*?</details>', html, re.S).group(0)
    assert "negative value at these odds" in card and "✗ not met" in card
    assert html.count("negative value at these odds") == 2


def test_badge_falls_back_to_ev_when_there_is_no_ev_gate():
    assert "negative value" in rd._neg_badge({"ev": -0.02})
    assert rd._neg_badge({"ev": 0.02}) == "" and rd._neg_badge({}) == ""
    # ev_gate decides when present, even if ev is negative
    assert rd._neg_badge({"ev": -0.02, "ev_gate": 0.01}) == ""
    assert "negative value" in rd._neg_badge({"ev": 0.5, "ev_gate": -0.01})


def test_flags_are_counted_in_evidence_groups_not_families(board):
    method = _load(f"method_{DATE}.json")
    html = board["html"]
    text = _text(html)
    assert not re.search(r"\d+/\d+ green(?!\s*groups)", re.sub(r"\d+/\d+ groups green", "", text))
    for r in _picks(method):
        p = r["pick"]
        assert f'{len(p["green_groups"])}/{len(p["groups"])} groups green' in text
    # the family table stays as detail
    assert "Do the sources agree?" in html and "Do the groups of sources agree?" in html


def test_reference_profile_records_without_groups_keep_the_family_phrase():
    p = {"green": ["Season", "Recent5"], "applicable": ["Season", "Recent5", "H2H"], "opposing": ["H2H"]}
    assert rd._flag_text(p) == "2/3 green, 1 against"
    assert rd._flag_text({**p, "groups": {"SeasonTable": "green", "H2H": "opposing"}}) == "1/2 groups green, 1 against"
    assert rd.flag_counts({"groups": {"A": "green"}})[3] is True and rd.flag_counts(p)[3] is False


def test_closest_market_reason_explains_ev_negative():
    assert "value test is negative" in rd.why_plain("EV_NEGATIVE", rd.load_params())


def test_reference_profile_fixture_still_renders_with_family_phrases(tmp_path):
    """Boards written before the groups / EV gate existed (no `groups`, no `ev_gate`)
    render with the family wording, a plain EV and the per-type correction table."""
    d = tmp_path / "ref"
    d.mkdir()
    for n in ("slate", "method", "verify"):
        shutil.copy(REF_FIXTURES / f"{n}_{DATE}.json", d / f"{n}_{DATE}.json")
    res, out = _render(tmp_path, d)
    assert res.returncode == 0, res.stdout + res.stderr
    html = out.read_text(encoding="utf-8")
    text = _text(html)
    method = json.loads((REF_FIXTURES / f"method_{DATE}.json").read_text(encoding="utf-8"))
    p = _picks(method)[0]["pick"]
    assert f'{len(p["green"])}/{len(p["applicable"])} green' in text and "groups green" not in text
    # no EV gate on these boards: the badge follows plain EV (and it does fire here)
    negative = sum(1 for r in _picks(method) if r["pick"]["ev"] < 0)
    assert negative >= 1
    assert html.count("negative value at these odds") == 2 * negative  # summary row + card
    assert "Do the groups of sources agree?" not in html
    assert "Corrections for" in text and "Recalibration for each kind of market" not in text
    qc = json.loads((out.parent / f"oracle-top39-qc-{DATE}.json").read_text(encoding="utf-8"))
    assert qc["qcPass"] and qc["informational"]["selfAuditAllPass"]
    _assert_ste_clean(html)


# ───────────────────────────── stake plan for singles ─────────────────────


def _stake_plan(d):
    """A real plan from the staged method file (same code the daily pipeline runs)."""
    from tools.staking import plan as sp

    method = json.loads((d / f"method_{DATE}.json").read_text(encoding="utf-8"))
    #: [2026-10-22 WP-5] No bankroll argument: the flat stake is naira and the balance is gone.
    plan = sp.build_plan(method, sp.load_params(), date=DATE)
    (d / f"stakes_{DATE}.json").write_text(json.dumps(plan), encoding="utf-8")
    return plan


def test_stake_plan_absent_says_not_generated(board):
    text = _text(board["html"])
    assert 'id="staking"' in board["html"] and "Stake plan for singles" in text
    assert "The stake plan is not generated for this day" in text
    assert 'id="stakes-table"' not in board["html"]


def test_only_the_two_long_shots_are_labelled_optional(board):
    m = _board_model(board)
    by_key = {s["key"]: s for s in m["slip_rows"]}
    html = board["html"]
    for key in rd.SLIP_ORDER:
        row = re.search(rf'<tr data-slip="{key}".*?</tr>', html, re.S).group(0)
        assert ("optional long shot" in row) == (key in ("ACCA39", "FULL")), key
    for key in ("ACCA39", "FULL"):
        row = re.search(rf'<tr data-slip="{key}".*?</tr>', html, re.S).group(0)
        if by_key[key]["code"]:
            # booked (a code file exists): the code shows instead of "not booked"
            assert by_key[key]["code"] in row and "not booked" not in _text(row)
        else:
            assert "not booked" in _text(row)
    text = _text(html)
    assert "optional long shots: ORACLE books them only when you switch them on" in text
    assert "Every slip is an optional ticket" not in text


def test_stake_plan_numbers_equal_the_stakes_file(tmp_path):
    d = _stage(tmp_path)
    plan = _stake_plan(d)
    assert plan["stakes"], "fixture must hold at least 1 STRONG single"
    res, out = _render(tmp_path, d)
    assert res.returncode == 0, res.stdout + res.stderr
    html = out.read_text(encoding="utf-8")
    text = _text(html)
    assert "not generated" not in text
    assert html.count("<tr data-stake=") == len(plan["stakes"])
    t = plan["totals"]
    assert _kpi(text, "singles staked") == t["n_staked"]
    #: [2026-10-22 owner ruling] Flat naira, not units, and no percentage of a balance:
    #: on a 100-unit balance "0.50 units" and "0.50 per cent" were the same number twice.
    assert f'{t["total_stake_naira"]:,} naira staked in all' in text
    assert "of the balance at risk today" not in text
    assert "units staked in all" not in text
    assert f'{t["expected_gain_naira"]:,.2f} naira expected gain' in text
    first = plan["stakes"][0]
    assert f'{first["stake_naira"]:,}' in html and first["type_key"] in html
    _assert_ste_clean(html)


def test_stake_plan_explicit_flag_and_staking_subdir(tmp_path):
    d = _stage(tmp_path)
    plan = _stake_plan(d)
    sub = d / "staking"
    sub.mkdir()
    (d / f"stakes_{DATE}.json").replace(sub / f"stakes_{DATE}.json")
    res, out = _render(tmp_path, d)
    assert res.returncode == 0, res.stdout + res.stderr
    assert out.read_text(encoding="utf-8").count("<tr data-stake=") == len(plan["stakes"])
    # explicit --stakes path wins and a missing path means "not generated"
    res2, out2 = _render(tmp_path, d, extra=("--stakes", str(d / "nope.json")))
    assert res2.returncode == 0, res2.stdout + res2.stderr
    assert "The stake plan is not generated" in _text(out2.read_text(encoding="utf-8"))


def test_stake_plan_daily_cap_note_and_halved_chip():
    #: [2026-10-22 owner ruling] The limit is a COUNT of staked singles (16) and the stake is
    #: flat naira, so the cap note counts and the chip compares against flat_naira. The kelly
    #: block is gone from the plan file, so the page no longer shows a "settled so far" line.
    plan = {
        "params": {"flat_naira": 1000, "max_daily_stakes": 16,
                   "same_league_full_max": 3, "same_league_extra_naira": 500},
        "totals": {"n_staked": 1, "total_stake_naira": 500, "n_skipped_daily_cap": 3,
                   "uncapped_stake_naira": 1750, "max_daily_stakes": 16},
        "stakes": [{"eventId": "e1", "home": "A", "away": "B", "league": "L", "rank": 1,
                    "type_key": "Over/Under Over 2.5", "odds": 2.1, "stake_naira": 500,
                    "expected_gain_naira": 112.91, "factor": 0.5,
                    "factor_reason": "SAME_LEAGUE_EXTRA",
                    "kickoff_utc": "2026-10-11T15:00:00Z"}],
    }
    html = rd.render_stakes({"stakes": plan})
    text = _text(html)
    assert "half stake: same league" in text
    assert "3 more selections qualify" in text and "add 1,250 naira" in text
    assert "limit of 16 staked singles" in text
    assert "Settled selections so far" not in text and "Kelly stakes are on" not in text
    assert "No selection qualifies" in _text(rd.render_stakes({"stakes": {**plan, "stakes": []}}))


# ───────────────────────────── odds profile (audit 2026-10-12) ────────────


def _band(o):
    return "below 1.60" if o < 1.6 else "1.60 to 1.99" if o < 2.0 else "2.00 to 2.99" if o < 3.0 else "3.00 or more"


def test_odds_band_table_counts_every_pick_and_slip_leg(board):
    method = _load(f"method_{DATE}.json")
    html = board["html"]
    picks = _picks(method)
    assert sum(1 for p in picks if p["pick"]["odds"] >= 2.0) > 0, "fixture must contain a long-odds pick"
    for label in ("below 1.60", "1.60 to 1.99", "2.00 to 2.99", "3.00 or more"):
        row = re.search(r'<tr data-band="' + re.escape(label) + r'">(.*?)</tr>', html, re.S).group(1)
        n = int(re.search(r'data-label="Selections"[^>]*>(\d+)<', row).group(1))
        assert n == sum(1 for p in picks if _band(p["pick"]["odds"]) == label), label
        for key, name in rd.SLIP_LABELS.items():
            legs = int(re.search(r'data-label="' + re.escape(name) + r'"[^>]*>(\d+)<', row).group(1))
            assert legs == sum(1 for leg in method["slips"][key] if _band(leg["odds"]) == label), (label, key)
    long_n = sum(1 for p in picks if p["pick"]["odds"] >= 2.0)
    assert f"{long_n} of {len(picks)} selections have odds of 2.00 or more." in _text(html)


def _with_alternatives(m):
    """Give the first pick 4 extra candidates: 1 that qualifies, 1 with a group
    against, 1 restricted and 1 with higher odds (only the first may be shown)."""
    rec = next(r for r in m["records"] if r["status"] == "PICK")
    p = rec["pick"]
    base = {k: v for k, v in p.items() if k not in ("rank", "slips", "booking", "tier", "pivot", "eventId")}
    ok = dict(base, type_key="Asian Handicap Away (+2.5)", cat="Asian Handicap", side="Away (+2.5)",
              odds=round(p["odds"] - 0.2, 2), restricted=False, selectable=True)
    against = dict(ok, type_key="Double Chance Home or Draw", cat="Double Chance", side="Home or Draw",
                   odds=round(p["odds"] - 0.3, 2), opposing_groups=["Recent5"])
    restricted = dict(ok, type_key="Over/Under Under 2.5", cat="Over/Under", side="Under 2.5",
                      odds=round(p["odds"] - 0.25, 2), restricted=True)
    higher = dict(ok, type_key="1X2 Home", cat="1X2", side="Home", odds=round(p["odds"] + 0.5, 2))
    rec["candidates"] = list(rec.get("candidates") or []) + [ok, against, restricted, higher]


def test_lower_odds_alternative_follows_its_written_rule(tmp_path):
    """Same match, selectable, not restricted, lower odds, 0 groups against and at
    least the pick's green groups; most green groups first, then lowest odds."""
    d = _stage(tmp_path, method_edit=_with_alternatives)
    res, out = _render(tmp_path, d)
    assert res.returncode == 0, res.stdout + res.stderr
    board = {"html": out.read_text(encoding="utf-8")}
    method = json.loads((d / f"method_{DATE}.json").read_text(encoding="utf-8"))
    P = rd.load_params()
    want = {}
    for r in _picks(method):
        p = r["pick"]
        gp = len(p["green_groups"])
        best = None
        for c in r["candidates"]:
            if (c["type_key"] == p["type_key"] or not c["selectable"] or c.get("ah_blocked") or c["restricted"]
                    or rd._restricted(P, c["cat"], c["side"]) or c["odds"] >= p["odds"]
                    or c["opposing_groups"] or len(c["green_groups"]) < gp):
                continue
            if best is None or (len(c["green_groups"]), -c["odds"]) > (len(best["green_groups"]), -best["odds"]):
                best = c
        if best is not None:
            want[r["eventId"]] = best
    got = dict(re.findall(r'<tr data-alt="([^"]+)">(.*?)</tr>', board["html"], re.S))
    assert set(got) == set(want)
    assert want, "fixture must contain at least one lower-odds alternative"
    for eid, c in want.items():
        assert f'{c["type_key"]} at {c["odds"]:.2f}' in _text(got[eid])


def test_odds_history_table_reads_settled_outcomes(tmp_path):
    d = _stage(tmp_path)
    rows = [{"is_pick": True, "odds": 1.4, "fair": 0.7, "outcome": int(i < 15)} for i in range(25)]
    rows += [{"is_pick": True, "odds": 2.2, "fair": 0.44, "outcome": 1} for _ in range(5)]
    rows += [{"is_pick": True, "odds": 2.2, "fair": 0.44, "outcome": "push"}]
    rows += [{"is_pick": False, "odds": 1.4, "fair": 0.7, "outcome": 1, "restricted": True}]
    path = tmp_path / "outcomes.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    res, out = _render(tmp_path, d, ["--outcomes", str(path)])
    assert res.returncode == 0, res.stdout + res.stderr
    html = out.read_text(encoding="utf-8")
    low = _text(re.search(r'<tr data-histband="below 1.60">(.*?)</tr>', html, re.S).group(1))
    assert "60.0% (market 70.0%, 25 results)" in low
    mid = _text(re.search(r'<tr data-histband="2.00 to 2.99">(.*?)</tr>', html, re.S).group(1))
    assert "too few (5)" in mid
    _assert_ste_clean(html)


def test_odds_history_says_so_when_nothing_is_settled(tmp_path):
    d = _stage(tmp_path)
    res, out = _render(tmp_path, d, ["--outcomes", str(tmp_path / "absent.jsonl")])
    assert res.returncode == 0, res.stdout + res.stderr
    assert "There are no settled results yet." in _text(out.read_text(encoding="utf-8"))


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


# ───────────────────────────── §17: two probabilities, shrink, green groups ──


def _s17_edit(m):
    m["slips_meta"] = {
        k: {"max_legs": 6 if k == "BANKERS" else 39, "optional_long_shot": k in ("ACCA39", "FULL"), "book_by_default": k not in ("ACCA39", "FULL")}
        for k in m["slips"]
    }
    m["shrink"] = {
        "R": {"w_used": 0.15, "source": "interim", "n": 0},
        "A": {"w_used": 0.1, "source": "interim", "n": 0},
        "G": {"w_used": 0.42, "source": "outcomes", "n": 1800},
    }
    for r in m["records"]:
        if r.get("pick"):
            r["pick"]["p_vote"] = round(r["pick"]["p"] + 0.03, 4)
            r["pick"]["w"] = 0.15
            r["pick"]["shrink_class"] = "R"


def _outcome_rows(n_by_groups):
    rows = []
    for g, (n, wins) in n_by_groups.items():
        groups = {f"g{i}": ("green" if i < g else "neutral") for i in range(6)}
        for i in range(n):
            rows.append({"outcome": 1 if i < wins else 0, "fair": 0.5, "groups": groups})
    return rows


def _write_outcomes(path, rows):
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")


@pytest.fixture(scope="module")
def board17(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("s17")
    d = _stage(tmp, method_edit=_s17_edit)
    # 0 groups: 10 rows (too few); 1: 40 rows, 24 wins; 2: 20 rows, 14 wins; 5 (=4+): 25 rows, 20 wins
    op = d / "outcomes.jsonl"
    _write_outcomes(op, _outcome_rows({0: (10, 3), 1: (40, 24), 2: (20, 14), 5: (25, 20)}))
    res, out = _render(tmp, d, ("--outcomes", str(op)))
    assert res.returncode == 0, res.stdout + res.stderr
    return {"html": out.read_text(encoding="utf-8"), "dir": d}


def test_s17_page_is_ste_clean(board17):
    _assert_ste_clean(board17["html"])


def test_shrink_panel_shows_class_weight_source_and_matches_with_a_plain_gloss(board17):
    html = board17["html"]
    tbl = re.search(r'<table id="shrink-table".*?</table>', html, re.S).group(0)
    body = re.findall(r"<tr>.*?</tr>", tbl, re.S)[1:]
    rows = [[_text(c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)] for r in body]
    by = {r[0].split(" ")[0]: r for r in rows}
    assert by["R"][1:] == ["0.15", "default limit (not learned yet)", "0"]
    assert by["A"][1:3] == ["0.10", "default limit (not learned yet)"]
    assert by["G"][1:] == ["0.42", "learned from settled bets", "1800"]
    text = _text(html)
    assert "how much ORACLE trusts its own numbers over the price of the bookmaker: 0 means not at all, 1 means fully" in text


def test_shrink_panel_is_absent_without_the_key(board):
    assert 'id="shrink-table"' not in board["html"]


def test_card_shows_vote_and_value_probability_and_trust_weight(board17):
    text = _text(board17["html"])
    assert "sets the green flags and the rank" in text and "the expected value and the slips)" in text
    assert "sets the value test, the stakes" not in text and "the value test and the slips" not in text
    assert "Trust in our numbers" in text and "0 means the market price, 1 means our own number" in text
    assert "Veto gap |vote p − fair|" in text


def test_card_without_vote_probability_keeps_the_old_label(board):
    text = _text(board["html"])
    assert "sets the green flags and the rank" not in text and "Trust in our numbers" not in text


def test_green_group_section_reads_the_outcomes_file(board17):
    html = board17["html"]
    assert "Hit rate by number of green groups" in _text(html)
    rows = {}
    for row in re.findall(r"<tr data-groups=.*?</tr>", html, re.S):
        cells = [_text(c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        rows[cells[0]] = cells
    assert set(rows) == {"0", "1", "2", "3", "4+"}
    assert rows["0"][1:] == ["10", "too few", "—"]
    assert rows["1"][1:3] == ["40", "60.0%"] and rows["1"][3] == "+10.0 pts"  # 24/40 - 0.5
    assert rows["2"][1:3] == ["20", "70.0%"]
    assert rows["3"][1:3] == ["0", "too few"]
    assert rows["4+"][1:3] == ["25", "80.0%"]


def test_green_group_section_without_a_file_says_not_enough_results(tmp_path):
    d = _stage(tmp_path)
    res, out = _render(tmp_path, d, ("--outcomes", str(tmp_path / "missing.jsonl")))
    assert res.returncode == 0, res.stdout + res.stderr
    html = out.read_text(encoding="utf-8")
    assert "Hit rate by number of green groups" in _text(html)
    assert "There are not enough settled results yet" in _text(html)
    assert "data-groups=" not in html


def test_self_audit_exempts_goal_markets_from_the_per_type_cap():
    # [§17.3] caps.goal_markets_uncapped: 3 x 14 legs of one goal market type are fine ...
    # [2026-10-15.1] caps.max_same_market_per_slip / goal_markets_uncapped were deleted from the live
    # contract (only the retired eleven-slip files still use them), so this historical-file behaviour is
    # pinned with the frozen 2026-10-14.2 values instead of the live params.
    def build(contract):
        method = _load(f"method_{DATE}.json")
        for r in method["records"]:
            for c in [r.get("pick"), *(r.get("candidates") or [])]:
                if c:
                    c["contract_market_type"], c["cap_type"] = contract, "one-type"
        method["slips"]["FULL"] = method["slips"]["FULL"] * 3
        P = rd.load_params()
        P["caps"] = {**P.get("caps", {}), "max_same_market_per_slip": 12, "goal_markets_uncapped": True}
        return rd.build_model(_load(f"slate_{DATE}.json"), method, None, None, P, DATE)

    assert "cap_per_type" not in _fail_ids(build("over25"))
    assert "cap_per_type" not in _fail_ids(build("gb_match_3_5"))
    # ... but the same count of any other market type still fails
    assert "cap_per_type" in _fail_ids(build("dnb_home"))
    assert rd.is_goal_market({"contract_market_type": "bh_under15_no"})
    assert not rd.is_goal_market({"contract_market_type": "under25"})
