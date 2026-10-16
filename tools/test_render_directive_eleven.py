"""[§18] Tests for the report of the daily slips (the eleven plus CORNERS) (METHOD_VERSION 2026-10-12.2).

The report must render without an engine run of the new method, so these tests build an
eleven-slip method file from the frozen normative fixture: the picks of the fixture are
sorted into the eleven slips with simple, deterministic rules, and two Double Chance Home
or Away candidates (one that passes the draw-risk screen, one that fails) are added.
The slips are written in the shape of `tools/oracle_engine/directive_slips.py`. A second
check reads the real engine output when it exists under `.tmp/e18_*` and is skipped when
it does not.

Run: python -m pytest tools/test_render_directive_eleven.py -q --basetemp=.tmp/pytest_tmp_rt18 -p no:cacheprovider
"""
import copy
import json
import math
import pathlib
import re
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "packages" / "runtime" / "scripts"
RENDERER = SCRIPTS / "render_top39_html.py"
FIXTURES = REPO / "packages" / "runtime" / "test" / "fixtures" / "directive_render" / "normative"
DATE = "2026-10-09"

sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(REPO))
import render_directive as rd  # noqa: E402

ELEVEN = rd.SLIP_ORDER_ELEVEN


def _load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _leg(rec, c, g):
    return {
        "eventId": rec["eventId"],
        "type_key": c["type_key"],
        "market_id": c.get("market_id"),
        "cap_type": c.get("cap_type"),
        "tier": c.get("tier"),
        "odds": c["odds"],
        "fair": c["fair"],
        "p": c["p"],
        "p_vote": c.get("p_vote", c["p"]),
        "g": g,
        "kickoff_utc": rec.get("kickoff_utc"),
    }


def _dc12_candidate(rec, passed):
    base = copy.deepcopy(rec["pick"])
    for k in ("rank", "slips", "booking", "tier", "pivot", "eventId", "ah"):
        base.pop(k, None)
    checks = (
        {"C1": "pass", "C2": "pass", "C3": "na", "C4": "pass", "C5": "pass"}
        if passed
        else {"C1": "fail", "C2": "pass", "C3": "pass", "C4": "na", "C5": "pass"}
    )
    base.update(
        market_id="dc_12",
        cat="Double Chance",
        side="Home or Away",
        type_key="Double Chance Home or Away",
        cap_type="Double Chance|",
        market_name="Double Chance",
        specifier="",
        selection_desc="Home or Away",
        odds=1.32,
        fair=0.74,
        p=0.77,
        p_vote=0.78,
        edge=0.03,
        edge_vote=0.04,
        contract_market_type="dc_12",
        book_as={"market_name": "Double Chance", "specifier": "", "selection_desc": "Home or Away", "odds": 1.32},
        dc12_screen={
            "checks": checks,
            "score": sum(v == "pass" for v in checks.values()),
            "evaluable": sum(v != "na" for v in checks.values()),
            "passed": passed,
            "fair_draw": 0.2 if passed else 0.31,
        },
        groups={"Season": "green", "Recent5": "green", "Draw": "green" if passed else "opposing"},
        green_groups=["Season", "Recent5"] + (["Draw"] if passed else []),
        opposing_groups=[] if passed else ["Draw"],
    )
    return base


def make_eleven(m):
    """Turn the five-slip fixture into an eleven-slip method file (in place)."""
    picks = [r for r in m["records"] if r["status"] == "PICK"]
    # two DC12 candidates on records that are not the first pick
    m["_dc12_events"] = []
    for rec, ok in ((picks[3], True), (picks[4], False)):
        rec.setdefault("candidates", []).append(_dc12_candidate(rec, ok))
        m["_dc12_events"].append(rec["eventId"])

    def goal_rich(r):
        return bool((r.get("labels") or {}).get("goal_rich"))

    def hour(r):
        return int(r["kickoff_utc"][11:13])

    rules = {
        "ELITE": lambda r, c: len(c.get("groups") or {}) >= 2
        and len(c.get("green_groups") or []) == len(c["groups"])
        and not c.get("opposing_groups")
        and c["p"] >= 0.7
        and c["odds"] <= 1.65,
        "GOALS_RICH": lambda r, c: goal_rich(r) and c["cat"] in ("Over/Under", "Home O/U", "Away O/U"),
        # WP1: OVER15 = Over 1.5 (+ Asian Over 2.0) only, at 1.20-1.50; BHU-No has its own slip.
        "OVER15": lambda r, c: goal_rich(r) and c.get("market_id") in ("ou_o15", "ou_o2")
        and 1.20 <= c["odds"] <= 1.50,
        "AH": lambda r, c: c["cat"] == "Asian Handicap",
        "INSURANCE": lambda r, c: c["cat"] in ("Double Chance", "Draw No Bet", "1X2", "2nd Half - Double Chance"),
        "MORNING": lambda r, c: 10 <= hour(r) < 14,
        "EVENING": lambda r, c: hour(r) >= 14,
        "LONGSHOTS": lambda r, c: c["odds"] >= 1.6,
        "RANDOM": lambda r, c: True,
        "GOALS_FAV": lambda r, c: False,
        "CORNERS": lambda r, c: False,
        "BHU15_NO": lambda r, c: False,
        "DC12": lambda r, c: c.get("market_id") == "dc_12" and (c.get("dc12_screen") or {}).get("passed"),
    }
    need = {"ELITE": 0.05, "OVER15": 0.0, "RANDOM": 0.0, "GOALS_FAV": 0.0, "DC12": 0.0}
    slips = {}
    for kind in ELEVEN:
        legs = []
        for r in m["records"]:
            cands = [r["pick"]] if r.get("pick") else []
            cands += r.get("candidates") or []
            for c in cands:
                g = c.get("edge_vote", c["edge"])
                if rules[kind](r, c) and not c.get("restricted") and g >= need.get(kind, 0.03):
                    legs.append(_leg(r, c, g))
                    break
        slips[kind] = legs[:39]
    m["slips"] = slips
    m["slips_meta"] = {
        k: {
            "max_legs": 39,
            "legs": len(v),
            "n_legs": len(v),
            "fair_joint": math.prod(x["fair"] for x in v) if v else None,
            "p_joint": math.prod(x["p"] for x in v) if v else None,
            "total_odds": math.prod(x["odds"] for x in v) if v else None,
            "description": "test",
            "book_by_default": True,
        }
        for k, v in slips.items()
    }
    m["METHOD_VERSION"] = "2026-10-12.2"
    m.setdefault("method", {}).update(eleven_slips=True, dc12=True, ev_gate_picks=False)
    m.pop("_dc12_events")
    return m


def _stage(tmp_path, booking=None, mutate=None):
    d = tmp_path / "in"
    d.mkdir(exist_ok=True)
    m = make_eleven(_load(f"method_{DATE}.json"))
    if mutate:
        mutate(m)
    (d / f"slate_{DATE}.json").write_text(json.dumps(_load(f"slate_{DATE}.json")), encoding="utf-8")
    (d / f"method_{DATE}.json").write_text(json.dumps(m), encoding="utf-8")
    (d / f"verify_{DATE}.json").write_text(json.dumps(_load(f"verify_{DATE}.json")), encoding="utf-8")
    if booking is not None:
        (d / f"booking_{DATE}.json").write_text(json.dumps(booking(m)), encoding="utf-8")
    return d, m


def _render(tmp_path, d):
    out = tmp_path / "out" / f"oracle-top39-bets-{DATE}.html"
    res = subprocess.run(
        [sys.executable, str(RENDERER), DATE, str(d / f"slate_{DATE}.json"), str(out)],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    qc = json.loads((out.parent / f"oracle-top39-qc-{DATE}.json").read_text(encoding="utf-8"))
    return out.read_text(encoding="utf-8"), qc


def _text(html):
    return re.sub(r"\s+", " ", rd.visible_text(html))


def _booking(m):
    """A booking file: ELITE/AH booked with all legs, INSURANCE with one leg fewer than planned."""
    tickets = []
    for i, kind in enumerate(("AH", "INSURANCE", "EVENING")):
        legs = m["slips"][kind]
        if not legs:
            continue
        booked = legs[:-1] if kind == "INSURANCE" and len(legs) > 1 else legs
        tickets.append(
            {
                "kind": kind,
                "label": f"{rd.SLIP_LABELS_ELEVEN[kind]} ({len(booked)})",
                "code": f"CODE{i}{kind[:2]}",
                "legCount": len(booked),
                "totalOdds": math.prod(x["odds"] for x in booked),
                "legs": [{"eventId": x["eventId"]} for x in booked],
            }
        )
    return {
        "date": DATE,
        "codes": {t["kind"]: {"code": t["code"], "legCount": t["legCount"], "totalOdds": t["totalOdds"]} for t in tickets},
        "tickets": tickets,
    }


@pytest.fixture(scope="module")
def board(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("eleven")
    d, m = _stage(tmp, booking=_booking)
    html, qc = _render(tmp, d)
    return {"html": html, "qc": qc, "m": m, "text": _text(html)}


def test_slip_detection_prefers_the_eleven_keys():
    assert rd.slip_kinds({"slips": {k: [] for k in ELEVEN}}) == ELEVEN
    assert rd.slip_kinds({"slips": {}, "slips_meta": {"DC12": {}}}) == ELEVEN
    assert rd.slip_kinds({"slips": {k: [] for k in rd.SLIP_ORDER}}) == rd.SLIP_ORDER
    assert rd.slip_kinds(None) == rd.SLIP_ORDER


def test_corners_is_the_twelfth_slip_and_old_files_without_it_still_detect():
    assert len(ELEVEN) == 13 and ELEVEN[-1] == "BHU15_NO"
    assert rd.SLIP_LABELS_ELEVEN["CORNERS"] == "Corners Only"
    assert rd.slip_key("Corners Only (3)") == "CORNERS"
    old = {k: [] for k in ELEVEN if k != "CORNERS"}
    assert rd.slip_kinds({"slips": old}) == ELEVEN


def test_slip_key_reads_every_name_of_the_eleven():
    for k in ELEVEN:
        assert rd.slip_key(k) == k
        assert rd.slip_key(f"{rd.SLIP_LABELS_ELEVEN[k]} (12)") == k
    assert rd.slip_key("Goal-rich (3)") == "GOALRICH"  # the old name is unchanged
    assert rd.slip_key("BANKERS") == "BANKERS"


def test_eleven_report_passes_qc_and_has_one_code_row_per_slip(board):
    assert board["qc"]["qcPass"] is True, board["qc"]["assertions"]
    html = board["html"]
    assert len(re.findall(r"<tr data-slip=", html)) == 13
    assert [re.search(r'data-slip="(\w+)"', r).group(1) for r in re.findall(r"<tr data-slip=[^>]*>", html)] == list(ELEVEN)
    for k in ELEVEN:
        assert rd.SLIP_LABELS_ELEVEN[k] in board["text"]


def test_old_five_slip_wording_is_gone(board):
    text, html = board["text"], board["html"]
    assert "Shortest-priced" not in text
    # The old five-slip slip was named "Bankers" (plural); the WP1 "Banker selection"
    # glossary term (singular) is the new banker-gate vocabulary, not the old slip.
    assert not re.search(r"\bBankers\b", text)
    assert "39-acca" not in text and "Full board" not in text and "optional long shot" not in text.lower()
    assert 'data-slip="BANKERS"' not in html and 'data-slip="ACCA39"' not in html
    assert "Return if our chance is right" not in text


def test_empty_slips_say_no_qualifying_legs_and_have_no_code(board):
    m = board["m"]
    empty = [k for k in ELEVEN if not m["slips"][k]]
    assert empty, "the fixture must leave at least one slip empty"
    for k in empty:
        row = re.search(rf'<tr data-slip="{k}".*?</tr>', board["html"], re.S).group(0)
        assert "no qualifying legs today" in _text(row)
        assert 'class="code"' not in row
        assert f'id="slip-{k}"' not in board["html"]  # no leg list for an empty slip


def test_codes_show_legs_total_odds_and_chances_of_the_booked_legs(board):
    m, html = board["m"], board["html"]
    tickets = {t["kind"]: t for t in _booking(m)["tickets"]}
    assert "AH" in tickets and "INSURANCE" in tickets
    for kind, t in tickets.items():
        row = re.search(rf'<tr data-slip="{kind}".*?</tr>', html, re.S).group(0)
        cells = {
            re.search(r'data-label="([^"]+)"', c).group(1): _text(re.sub(r"<[^>]+>", " ", c)).strip()
            for c in re.findall(r"<td[^>]*>.*?</td>", row, re.S)
        }
        assert t["code"] in cells["Code"]
        planned = m["slips"][kind]
        booked_ids = {x["eventId"] for x in t["legs"]}
        booked = [x for x in planned if x["eventId"] in booked_ids]
        # the booked total; "(planned X)" follows it when the plan's own total differs by more than 1%
        assert cells["Total odds (booked)"].split(" (planned")[0] == rd._total(t["totalOdds"])
        # the chances are those of the BOOKED legs
        assert cells["Market chance to win"] == rd._chance(math.prod(x["fair"] for x in booked))
        assert cells["Value chance to win"] == rd._chance(math.prod(x["p"] for x in booked))
        assert f"about 1 in {rd._one_in(1 / math.prod(x['fair'] for x in booked))}" in cells["Slip"]
        if len(booked) != len(planned):
            assert len(booked) < len(planned)
            assert cells["Legs"].startswith(str(len(planned)))
            assert f"(booked {len(booked)})" in cells["Legs"]
            assert f"use the {len(booked)} legs in the code" in cells["Slip"]
            # ... and NOT the planned legs
            assert f"about 1 in {rd._one_in(1 / math.prod(x['fair'] for x in planned))}" not in cells["Slip"]


def test_a_slip_without_a_code_uses_its_planned_legs(board):
    m = board["m"]
    kind = next(k for k in ("LONGSHOTS", "RANDOM", "GOALS_RICH") if m["slips"][k])
    row = re.search(rf'<tr data-slip="{kind}".*?</tr>', board["html"], re.S).group(0)
    legs = m["slips"][kind]
    assert "no code yet" in _text(row)
    assert rd._chance(math.prod(x["fair"] for x in legs)) in _text(row)
    assert rd._total(math.prod(x["odds"] for x in legs)) in _text(row)


def test_no_absurd_return_figures(board):
    table = re.search(r'<table[^>]*id="codes-table".*?</table>', board["html"], re.S).group(0)
    assert not re.search(r"[+-][\d,]+(\.\d)?\s*%", _text(table)), "no +29,364%-style return figures"
    assert not re.search(r"\breturn\b", _text(table), re.I) or "shows no return" in _text(board["html"])


def test_dc12_legs_show_the_draw_risk_screen(board):
    m, html = board["m"], board["html"]
    legs = m["slips"]["DC12"]
    assert len(legs) == 1, "only the leg that passes the screen is on the slip"
    block = re.search(r'<details class="slip-legs" id="slip-DC12">.*?</details>', html, re.S).group(0)
    assert "Draw-risk screen" in block
    for ck, want in {"C1": "pass", "C2": "pass", "C3": "na", "C4": "pass", "C5": "pass"}.items():
        assert f">{ck} {want}<" in block
    assert "group Draw" in _text(block) and "green" in _text(block)
    # the single-pick card of a DC12 pick that carries the screen
    assert "Draw-risk screen" in _text(html)


def test_over15_slip_shows_the_narrow_window(board):
    """WP1: OVER15 legs are Over 1.5 / Asian Over 2.0 at 1.20-1.50; the note says so, BHU stays out."""
    notes = rd.slip_notes_eleven(rd.load_params())
    assert "1.20" in notes["OVER15"] and "1.50" in notes["OVER15"]
    assert "Both Halves" not in notes["OVER15"]
    assert "Over 1.5" in notes["OVER15"] and "Over 2.0" in notes["OVER15"]
    # every staged OVER15 leg obeys the window (helper mirrors the engine rule)
    for leg in board["m"]["slips"]["OVER15"]:
        assert 1.20 <= leg["odds"] <= 1.50
        assert leg.get("market_id") in ("ou_o15", "ou_o2")


def test_glossary_has_the_new_terms_and_not_the_old_ones(board):
    text = board["text"]
    terms = [_text(t) for t in re.findall(r"<dt[^>]*>(.*?)</dt>", board["html"], re.S)]
    for term in ("Elite Gate", "Double Chance Home or Away", "Draw-risk screen", "Strength-gap factor", "Identity votes", "Goal-rich"):
        assert any(term in t for t in terms), term
    assert "Optional long shot" not in text
    assert "fills empty places in the 39-acca" not in text


def test_every_leg_list_row_matches_its_slip(board):
    m, html = board["m"], board["html"]
    for k in ELEVEN:
        legs = m["slips"][k]
        if not legs:
            continue
        block = re.search(rf'<details class="slip-legs" id="slip-{k}">.*?</details>', html, re.S).group(0)
        assert block.count('data-label="#"') == len(legs), k
        assert f"{len(legs)} legs" in _text(block)


def test_the_eleven_report_is_ste_clean(board):
    from ste_tag import tag_document  # the shipped page has no data-ste tags: tag it as run() does
    from tools.ste_lint import lint_html

    rep = lint_html(tag_document(board["html"]))
    found = [(v.rule, v.message, v.sentence[:80]) for v in rep.errors + rep.warnings]
    assert rep.nodes_untagged == 0 and not found, found[:8]


def test_self_audit_checks_the_slip_rules(board):
    # the self audit holds the new items and every item passes on a well-formed file
    sys.path.insert(0, str(REPO))
    html = board["html"]
    assert "Each leg of each slip meets the rules of its slip." in board["text"]
    assert re.search(r"All \d+ slip legs pass\.", board["text"])
    assert "All 1 legs of that slip pass." in board["text"]
    assert "Each Double Chance Home or Away leg passes the draw-risk screen." in board["text"]
    assert "Each slip has 39 legs or fewer." in board["text"]
    assert "Only the 39-acca" not in board["text"] and "board on the slate is the 39-acca" not in board["text"]
    assert 'id="audit"' in html


def test_a_leg_below_its_slip_gate_fails_the_audit(tmp_path):
    def spoil(m):
        m["slips"]["ELITE"] = m["slips"]["ELITE"] or [dict(m["slips"]["AH"][0])]
        m["slips"]["ELITE"][0]["g"] = 0.01  # the Elite Gate needs 0.05

    d, _m = _stage(tmp_path, mutate=spoil)
    html, _qc = _render(tmp_path, d)
    text = _text(html)
    assert re.search(r"1 failure: Elite Gate", text), re.findall(r".{40}slip.{40}", text)[:3]


def test_a_legacy_five_slip_file_still_renders_the_old_report(tmp_path):
    d = tmp_path / "in"
    d.mkdir()
    for n in (f"slate_{DATE}.json", f"method_{DATE}.json", f"verify_{DATE}.json"):
        (d / n).write_text((FIXTURES / n).read_text(encoding="utf-8"), encoding="utf-8")
    html, qc = _render(tmp_path, d)
    assert qc["qcPass"] is True
    assert len(re.findall(r"<tr data-slip=", html)) == 5 and 'data-slip="BANKERS"' in html
    assert "Shortest-priced, all sources agree" in _text(html)


@pytest.mark.parametrize("day", ["e18_1009", "e18_1011"])
def test_real_engine_output_renders_when_it_exists(day, tmp_path):
    src = REPO / ".tmp" / day
    method = next(iter(src.glob("method_*.json")), None) if src.is_dir() else None
    if method is None:
        pytest.skip(f"no engine output under .tmp/{day} yet")
    date = re.search(r"method_(\d{4}-\d{2}-\d{2})", method.name).group(1)
    m = json.loads(method.read_text(encoding="utf-8"))
    if rd.slip_kinds(m) != ELEVEN:
        pytest.skip("the engine output is not an eleven-slip file")
    d = tmp_path / "in"
    d.mkdir()
    (d / method.name).write_text(method.read_text(encoding="utf-8"), encoding="utf-8")
    slate = next(iter(src.glob("slate_*.json")), None)
    (d / f"slate_{date}.json").write_text(
        slate.read_text(encoding="utf-8")
        if slate
        else json.dumps({"schemaVersion": "1", "engine": "python", "date": date, "engineMeta": {"census": {"selectionMode": "directive"}}, "selectedTop39": []}),
        encoding="utf-8",
    )
    out = tmp_path / "out" / f"oracle-top39-bets-{date}.html"
    res = subprocess.run(
        [sys.executable, str(RENDERER), date, str(d / f"slate_{date}.json"), str(out), "--method", str(d / method.name)],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=600,
    )
    assert res.returncode == 0, res.stdout[-2000:] + res.stderr[-2000:]
    html = out.read_text(encoding="utf-8")
    assert len(re.findall(r"<tr data-slip=", html)) == 13
    assert "Shortest-priced" not in _text(html)


def test_the_ah_slip_is_exempt_from_the_cap_for_each_market_type(tmp_path):
    """slips.ah.uncapped: 14 Asian Handicap legs in the AH slip pass the cap item; another slip would fail."""

    def many(m):
        leg = m["slips"]["AH"][0]
        m["slips"]["AH"] = [dict(leg, eventId=f"sr:match:9{i:02d}") for i in range(14)]

    d, _m = _stage(tmp_path, mutate=many)
    html, _qc = _render(tmp_path, d)
    text = _text(html)
    i = text.index("A slip has 12 legs or fewer of each market type.")
    block = text[i : i + 600]
    assert "Asian Handicap: Asian Handicap x" not in block, block   # the AH slip is not listed
    assert "Evening kickoffs 14:00+ UTC: Asian Handicap x13" in block  # a capped slip still is


def test_an_old_slate_without_the_corners_key_shows_the_slip_empty(tmp_path):
    def old(m):
        m["slips"].pop("CORNERS")
        m["slips_meta"].pop("CORNERS")

    d, _m = _stage(tmp_path, mutate=old)
    html, qc = _render(tmp_path, d)
    row = re.search(r'<tr data-slip="CORNERS".*?</tr>', html, re.S).group(0)
    assert "no qualifying legs today" in _text(row) and 'class="code"' not in row
    assert qc["qcPass"] is True, qc["assertions"]


def test_the_corners_slip_shows_its_legs_and_is_exempt_from_the_cap_for_each_market_type(tmp_path):
    def corners(m):
        rec = next(r for r in m["records"] if r["status"] == "PICK")
        c = copy.deepcopy(rec["pick"])
        for k in ("rank", "slips", "booking", "tier", "pivot", "eventId", "ah"):
            c.pop(k, None)
        c.update(
            market_id="corners_total",
            cat="Corners",
            type_key="Total Corners Over 6.5",
            cap_type="Corners|",
            contract_market_type="corners_over_6_5",
            odds=1.5,
            fair=0.6,
            p=0.66,
            p_vote=0.66,
            edge=0.06,
            edge_vote=0.06,
        )
        rec.setdefault("candidates", []).append(c)
        leg = _leg(rec, c, 0.06)
        m["slips"]["CORNERS"] = [dict(leg, eventId=f"sr:match:8{i:02d}") for i in range(14)]
        m["slips"]["CORNERS"][0]["eventId"] = rec["eventId"]
        m["slips_meta"]["CORNERS"]["legs"] = 14

    d, _m = _stage(tmp_path, mutate=corners)
    html, _qc = _render(tmp_path, d)
    text = _text(html)
    assert "Corners Only" in text and "Total Corners Over 6.5" in text
    block = re.search(r'<details class="slip-legs" id="slip-CORNERS">.*?</details>', html, re.S).group(0)
    assert block.count('data-label="#"') == 14
    i = text.index("A slip has 12 legs or fewer of each market type.")
    assert "Corners Only: Total Corners Over 6.5 x" not in text[i : i + 800]   # 14 corner legs are not listed


def _vote_gated(m):
    """§19.7: edge = p_vote - fair on the pick; edge_val = p_val - fair is separate; p_val may be < 0.5."""
    pk = next(r for r in m["records"] if r["status"] == "PICK")["pick"]
    pk.update(fair=0.50, p_vote=0.55, p=0.48, edge=0.05, edge_val=-0.02, gate_on="p_vote")


def test_pick_gates_read_the_vote_probability_when_the_engine_says_so(tmp_path):
    d, _m = _stage(tmp_path, mutate=_vote_gated)
    html, qc = _render(tmp_path, d)
    text = _text(html)
    i = text.index("probability is 50% or more.")
    assert re.search(r"All \d+ picks pass\.", text[i : i + 300]), text[i - 200 : i + 300]
    assert "our vote probability (sets the green flags, the edge, the probability test and the rank)" in text
    assert "edge at our value probability" in text
    assert qc["qcPass"] is True
    from ste_tag import tag_document  # the shipped page has no data-ste tags: tag it as run() does
    from tools.ste_lint import lint_html

    rep = lint_html(tag_document(html))
    found = [(v.rule, v.message, v.sentence[:80]) for v in rep.errors + rep.warnings]
    assert rep.nodes_untagged == 0 and not found, found[:8]

    # without `gate_on` the old reading applies: p_val 0.48 < 0.50 fails the probability floor
    def old(m):
        _vote_gated(m)
        next(r for r in m["records"] if r["status"] == "PICK")["pick"].pop("gate_on")

    (tmp_path / "b").mkdir()
    d2, _ = _stage(tmp_path / "b", mutate=old)
    html2, _ = _render(tmp_path / "b", d2)
    t2 = _text(html2)
    j = t2.index("probability is 50% or more.")
    assert "failure" in t2[j : j + 300]
