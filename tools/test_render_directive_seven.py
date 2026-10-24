"""[§23] Tests for the report of the seven slips (METHOD_VERSION 2026-10-15.1).

The report must draw a seven-slip method file: the seven slips in the owner's order, allowed
markets only, no odds-band text, no "Restricted markets and pivots" section, an Opus badge on
each reviewed leg, the booked price and its drift when a booking file names them, and the failed
rule checks of a closest market. An older (five or eleven slip) file must draw as it did.

The method file is built from the frozen normative fixture: the picks are re-pointed to allowed
markets, the seven slips are cut by simple, deterministic rules, in the shape of
`tools/oracle_engine/directive_slips.py`.

Run: python -m pytest tools/test_render_directive_seven.py -q --basetemp=.tmp/pytest_tmp_rt23 -p no:cacheprovider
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

SEVEN = rd.SLIP_ORDER_SEVEN
LABELS = ["Elite / Bankers", "Top best 39", "BTTS/GG", "Goals", "Corners", "Morning kickoffs", "Evening kickoffs",
          "Halves", "Defence", "Results", "Specials", "xG backed"]
MAX_LEGS = {"ELITE_BANKERS": 15, "HALVES": 15, "DEFENCE": 15, "RESULTS": 12, "SPECIALS": 15}

#: market id -> (cat, side, type_key, contract type, market_name, specifier, selection_desc)
TEMPLATES = {
    "ou_o25": ("Over/Under", "Over 2.5", "Over/Under Over 2.5", "over25", "Over/Under", "total=2.5", "Over 2.5"),
    "ou_u35": ("Over/Under", "Under 3.5", "Over/Under Under 3.5", "under35", "Over/Under", "total=3.5", "Under 3.5"),
    "btts_yes": ("GG/NG", "Yes", "GG/NG Yes", "btts_yes", "GG/NG", "", "Yes"),
    "ou_o2": ("Over/Under", "Over 2", "Over/Under Over 2", "over20", "Over/Under", "total=2", "Over 2"),
    "tth_o05": ("Home O/U", "Over 0.5", "Home O/U Over 0.5", "team_home_over05", "Home O/U", "total=0.5", "Over 0.5"),
    "bhu15_no": ("Both Halves Under 1.5", "No", "Both Halves Under 1.5 No", "bh_under15_no",
                 "Both Halves Under X.5", "total=1.5", "No"),
}
ROTATION = list(TEMPLATES)


def _load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _leg(rec, c, g=None):
    groups = c.get("groups") or {}
    return {
        "eventId": rec["eventId"],
        "type_key": c["type_key"],
        "market_id": c["market_id"],
        "cap_type": c.get("cap_type"),
        "tier": "STRONG",
        "odds": c["odds"],
        "fair": c["fair"],
        "p": c["p"],
        "p_vote": c.get("p_vote", c["p"]),
        "g": c.get("edge_vote", c["edge"]) if g is None else g,
        "kickoff_utc": rec.get("kickoff_utc"),
        "book_as": dict(c.get("book_as") or {}),
        "green_groups": list(c.get("green_groups") or []),
        "opposing_groups": list(c.get("opposing_groups") or []),
        "applicable_groups": list(groups.keys()),
        "analyst": dict(c.get("analyst") or {}),
    }


def _corner_candidate(rec):
    base = copy.deepcopy(rec["pick"])
    for k in ("rank", "slips", "booking", "tier", "pivot", "eventId", "ah"):
        base.pop(k, None)
    base.update(
        market_id="cor_h_o35", cat="Home Team Total Corners", side="Over 3.5",
        type_key="Home Team Total Corners Over 3.5", cap_type="Home Team Total Corners|total=3.5",
        market_name="Home Team Total Corners", specifier="total=3.5", selection_desc="Over 3.5",
        contract_market_type="corners_home_over_3_5", odds=1.62, fair=0.58, p=0.64, p_vote=0.7,
        edge=0.12, edge_vote=0.12, game_state_ok=True,
        book_as={"market_name": "Home Team Total Corners", "specifier": "total=3.5", "selection_desc": "Over 3.5", "odds": 1.62},
        groups={"Recent5": "green", "SeasonTable": "green"}, green_groups=["Recent5", "SeasonTable"],
        opposing_groups=[],
    )
    return base


def make_seven(m, with_stray=True):
    """Turn the five-slip fixture into a seven-slip method file (in place)."""
    picks = [r for r in m["records"] if r["status"] == "PICK"]
    # One pick stays a market the seven slips do not allow: the report must hide it and the audit must
    # say so. [2026-10-22 owner ruling] The fixture used to borrow `picks[-1]` as the stray, and that
    # pick is an Asian Handicap rung -- a live contract market (`allowed_markets.ids` 81 rows,
    # `ah_h_`/`ah_a_` prefixes). The stray is now the contract's own excluded family, half-time /
    # full-time (`htft`, `tools/oracle_engine/test_method_params.py:449`), and it is set here so this
    # fixture cannot drift with the real file again.
    stray = picks[-1] if with_stray else None
    if stray is not None:
        stray["pick"].update(
            market_id="htft_home_home", type_key="Half Time / Full Time Home or Home",
            contract_market_type="htft_home_home", market_name="Half Time / Full Time", specifier="",
            selection_desc="Home / Home", pivot=None, ah=None,
            book_as={"market_name": "Half Time / Full Time", "specifier": "", "selection_desc": "Home / Home",
                     "odds": stray["pick"].get("odds")},
        )
    body = picks[:-1] if with_stray else picks
    for i, rec in enumerate(body):
        mid = ROTATION[i % len(ROTATION)]
        cat, side, tk, ct, mname, spec, sel = TEMPLATES[mid]
        p = rec["pick"]
        p.update(
            market_id=mid, cat=cat, side=side, type_key=tk, contract_market_type=ct, cap_type=f"{cat}|{spec}",
            market_name=mname, specifier=spec, selection_desc=sel, pivot=None, ah=None,
            book_as={"market_name": mname, "specifier": spec, "selection_desc": sel, "odds": p["odds"]},
            ev_gate_applies=False, floor_ok=True, direction_ok=True,
        )
        p.update(sop_ok=True, sop_reasons=[], sop_detail={"verdicts": {"EMPIRICAL": "pass"}})
        rec.setdefault("candidates", []).append(copy.deepcopy(p))
    # a corner candidate on the first pick's record (in `candidates`, as the engine writes it)
    corner = _corner_candidate(picks[0])
    picks[0]["candidates"].append(corner)

    def hour(r):
        return int(r["kickoff_utc"][11:13])

    def green_all(c):
        g = c.get("groups") or {}
        return len(g) >= 2 and len(c.get("green_groups") or []) == len(g) and not c.get("opposing_groups")

    legs = {k: [] for k in SEVEN}
    for rec in body:
        c = rec["pick"]
        leg = _leg(rec, c)
        lab = rec.get("labels") or {}
        if green_all(c) and c["p"] >= 0.7 and leg["g"] >= 0.05 and lab.get("senior") and not lab.get("thin"):
            legs["ELITE_BANKERS"].append(leg)
        legs["TOP39"].append(leg)
        if c["market_id"] == "btts_yes":
            legs["BTTS_GG"].append(leg)
        if c["market_id"] != "btts_yes":
            legs["GOALS_ONLY"].append(leg)
        if 10 <= hour(rec) < 14:
            legs["MORNING_KO"].append(leg)
        if hour(rec) >= 14:
            legs["EVENING_KO"].append(leg)
    legs["CORNERS_OVER"].append(_leg(picks[0], corner))
    # the stray (not allowed) pick sits on the Top best 39 slip: the report must hide it
    if stray is not None:
        legs["TOP39"].append(_leg(stray, stray["pick"]))
    m["slips"] = legs
    m["slips_meta"] = {
        k: {"max_legs": MAX_LEGS.get(k, 39), "label": LABELS[i], "legs": len(v), "n_legs": len(v),
            "fair_joint": math.prod(x["fair"] for x in v) if v else None,
            "p_joint": math.prod(x["p"] for x in v) if v else None,
            "total_odds": math.prod(x["odds"] for x in v) if v else None, "description": "test",
            "book_by_default": True}
        for i, (k, v) in enumerate(legs.items())
    }
    m["METHOD_VERSION"] = "2026-10-15.1"
    m["seven"] = True
    m.setdefault("method", {}).update(seven=True, eleven_slips=False, dc12=False, ev_gate_picks=True)
    # NO_BET records: no pivot reason in a seven-slip file; two get a closest market
    nb = [r for r in m["records"] if r["status"] == "NO_BET" and r.get("no_bet", {}).get("closest_candidate")]
    for r in m["records"]:
        if r.get("no_bet", {}) and r["no_bet"].get("reason") == "RESTRICTED_NO_PIVOT":
            r["no_bet"]["reason"] = "NO_MARKET_PASSES"
    allowed, stray_nb = nb[0], nb[1]
    row = copy.deepcopy(picks[1]["pick"])
    for k in ("rank", "slips", "booking", "tier", "eventId"):
        row.pop(k, None)
    allowed["candidates"] = [row]
    allowed["no_bet"]["closest_candidate"] = {
        "cat": row["cat"], "side": row["side"], "type_key": row["type_key"], "odds": row["odds"],
        "fair": row["fair"], "p": row["p"], "edge": row["edge"], "green": [], "opposing": [], "applicable": [],
        "why_rejected": ["FLAGS(1 of 3)", "EMPIRICAL", "LOW_SCORING", "PICK_FLOOR(<=1.25)"],
        "groups": {"SeasonTable": "green", "Recent5": "neutral", "H2H": "neutral"},
        "green_groups": ["SeasonTable"],
    }
    # the other closest candidate names a market that the seven slips do not allow
    stray_nb["no_bet"]["closest_candidate"]["why_rejected"] = ["P(<0.50)"]
    m["analyst"] = {
        "status": "partial", "reviewed": 2,
        "verdicts": {
            f"{picks[1]['eventId']}|{picks[1]['pick']['type_key']}": {"action": "DOWNGRADE", "reason": "the home side keeps blanking", "evidence": ["stats.recent5.gf_home"]},
            f"{picks[2]['eventId']}|{picks[2]['pick']['type_key']}": {"action": "KEEP", "reason": "both attacks are live", "evidence": ["stats.recent5.ga_away"]},
        },
    }
    m["_stray"] = stray["eventId"] if stray is not None else None
    m["_closest_allowed"] = allowed["eventId"]
    m["_closest_stray"] = stray_nb["eventId"]
    m["_closest_stray_tk"] = stray_nb["no_bet"]["closest_candidate"]["type_key"]
    return m


def _verify(m):
    """A verifier verdict file for the seven-slip picks (all PASS)."""
    rows = [{"eventId": r["eventId"], "market": r["pick"]["type_key"], "verdict": "PASS", "reasons": []}
            for r in m["records"] if r["status"] == "PICK"]
    base = _load(f"verify_{DATE}.json")
    base.update(picks=rows, summary={"total": len(rows), "PASS": len(rows), "DROP": 0, "SAFETY_ONLY": 0},
                METHOD_VERSION=m["METHOD_VERSION"], engine_METHOD_VERSION=m["METHOD_VERSION"], alerts=[],
                all_checks_pass=True)
    return base


def _booking(m):
    """Elite / Bankers booked with every leg: the first leg moved from 1.50 to 1.425 (-5%)."""
    legs = m["slips"]["ELITE_BANKERS"] or m["slips"]["TOP39"][:2]
    out = []
    for i, x in enumerate(legs):
        live = round(x["odds"] * 0.95, 4) if i == 0 else x["odds"]
        out.append({"eventId": x["eventId"], "typeKey": x["type_key"], "odds": live, "oddsAnalysed": x["odds"],
                    "oddsLive": live, "drift": live / x["odds"] - 1})
    t = {"kind": "ELITE_BANKERS", "label": "Elite / Bankers", "code": "ELT777", "legCount": len(out),
         "totalOdds": math.prod(x["odds"] for x in out), "legs": out}
    return {"date": DATE, "codes": {"ELITE_BANKERS": {"code": "ELT777", "legCount": len(out), "totalOdds": t["totalOdds"]}},
            "tickets": [t]}


def _model(mutate=None, booking=None, with_stray=True):
    m = make_seven(_load(f"method_{DATE}.json"), with_stray=with_stray)
    if mutate:
        mutate(m)
    b = booking(m) if booking else None
    model = rd.build_model(_load(f"slate_{DATE}.json"), m, _verify(m), b, rd.load_params(), DATE)
    model["stakes"] = None
    model["outcomes"] = []
    return model, m


def _text(html):
    return re.sub(r"\s+", " ", rd.visible_text(html))


@pytest.fixture(scope="module")
def board():
    model, m = _model(booking=_booking)
    html = rd.render_page(model)
    return {"model": model, "m": m, "html": html, "text": _text(html)}


@pytest.fixture(scope="module")
def clean():
    """The same file without the stray (not allowed) pick: its page must name no other market."""
    model, m = _model(booking=_booking, with_stray=False)
    html = rd.render_page(model)
    return {"model": model, "m": m, "html": html, "text": _text(html)}


# ── detection, labels, keys ──────────────────────────────────────────────────

def test_the_seven_slips_are_detected_before_the_older_sets():
    assert len(SEVEN) == 12
    assert rd.slip_kinds({"slips": {k: [] for k in SEVEN}}) == SEVEN
    assert rd.slip_kinds({"slips": {}, "slips_meta": {"CORNERS_OVER": {}}}) == SEVEN
    assert rd.slip_kinds({"seven": True, "slips": {}}) == SEVEN
    assert rd.slip_kinds({"method": {"seven": True}, "slips": {}}) == SEVEN
    # older files keep their sets
    assert rd.slip_kinds({"slips": {k: [] for k in rd.SLIP_ORDER_ELEVEN}}) == rd.SLIP_ORDER_ELEVEN
    assert rd.slip_kinds({"slips": {k: [] for k in rd.SLIP_ORDER}}) == rd.SLIP_ORDER
    assert rd.slip_kinds(None) == rd.SLIP_ORDER


def test_labels_are_the_owners_names_in_the_owners_order():
    assert [rd.SLIP_LABELS_SEVEN[k] for k in SEVEN] == LABELS
    assert [rd.slip_labels_of(SEVEN)[k] for k in SEVEN] == LABELS
    # the older kind labels are kept for old reports
    assert rd.SLIP_LABELS_ELEVEN["CORNERS"] == "Corners Only" and rd.slip_labels_of(["GOALS"])["GOALS"] == "Goals"


def test_slip_key_reads_the_seven_names_and_labels():
    for k, lab in zip(SEVEN, LABELS):
        assert rd.slip_key(k, True) == k and rd.slip_key(k) == k
        assert rd.slip_key(f"{lab} (12)", True) == k
    # the old reading is unchanged without the flag
    assert rd.slip_key("Corners Only (3)") == "CORNERS" and rd.slip_key("Morning kickoffs 10:00-14:00 UTC") == "MORNING"


def test_market_labels_of_the_allowed_markets():
    ml = lambda tk: rd.market_label(tk, True)  # noqa: E731
    assert ml("GG/NG Yes") == "BTTS / GG"
    assert ml("Over/Under Over 2") == "Asian Over 2" and ml("Over/Under Over 3") == "Asian Over 3"
    assert ml("Over/Under Over 1.5") == "Over 1.5" and ml("Over/Under Under 3.5") == "Under 3.5"
    assert ml("Home O/U Over 0.5") == "Home Over 0.5" and ml("Away O/U Over 1.5") == "Away Over 1.5"
    assert ml("Home Team Or Over Home or Over 2.5") == "Home or Over 2.5"
    assert ml("Corners - Over/Under Over 9.5") == "Total Corners Over 9.5"
    assert ml("Home Team Total Corners Over 3.5") == "Home Corners Over 3.5"
    assert ml("Away Team Total Corners Over 6.5") == "Away Corners Over 6.5"
    # an older file keeps its labels
    assert rd.market_label("GG/NG Yes") == "GG/NG Yes" and rd.market_label("Over/Under Over 2") == "Over/Under Over 2"


# ── the page ─────────────────────────────────────────────────────────────────

def test_the_seven_slips_are_drawn_in_order_one_code_row_each(board):
    html = board["html"]
    assert [re.search(r'data-slip="(\w+)"', r).group(1) for r in re.findall(r"<tr data-slip=[^>]*>", html)] == list(SEVEN)
    codes = _text(re.search(r'<section class="panel" id="codes">.*?</section>', html, re.S).group(0))
    pos = [codes.index(lab) for lab in LABELS]
    assert pos == sorted(pos), "the labels appear in the owner's order"
    row = re.search(r'<tr data-slip="ELITE_BANKERS".*?</tr>', html, re.S).group(0)
    assert "ELT777" in row
    empty = re.search(r'<tr data-slip="MORNING_KO".*?</tr>', html, re.S).group(0)
    assert "no qualifying legs today" in _text(empty) or "no code yet" in _text(empty)


def test_no_old_slip_names_and_no_odds_band_text(clean):
    text, html = clean["text"], clean["html"]
    for old in ("Elite Gate", "Goals rich", "Over 1.5 and Asian Over 2.0", "Insurance", "Long shots", "Random draw",
                "Goals favourites", "Double Chance Home or Away", "Draw-risk screen", "Corners Only", "39-acca",
                "Full board", "Shortest-priced", "optional long shot", "Banker selection"):
        assert old not in text, old
    for old_key in ("ELITE", "GOALS_RICH", "OVER15", "AH", "INSURANCE", "MORNING", "EVENING", "LONGSHOTS", "RANDOM",
                    "GOALS_FAV", "DC12", "CORNERS", "BHU15_NO", "BANKERS", "ACCA39", "FULL"):
        assert f'data-slip="{old_key}"' not in html, old_key
    # no odds-band prose, no band table, no banker badge, no odds limit on any slip note
    assert 'id="odds"' not in html and "Odds of the selections" not in text and "odds band" not in text.lower()
    assert "Lower odds in the same match" not in text and "Settled results by odds" not in text
    assert ">banker<" not in html
    assert not re.search(r"odds (are )?(of )?[\d.]+ (or less|to [\d.]+)", text)
    assert "odds limit" not in text.replace("have no odds limit", "")


def test_the_restricted_and_pivot_section_is_hidden(clean):
    """The pivots section is gone, and with it the prose that sent a pick "to Asian Handicap".

    [2026-10-22 owner ruling] Asian Handicap is a live contract market -- `allowed_markets.ids`
    carries the 81 static rows and `ah_h_`/`ah_a_` admit every ladder rung -- so the page may
    NAME it, as a pick label and as a row of the market-type table. What must not come back is
    the restricted-market section itself, the pivot table and the odds profile.
    """
    html, text = clean["html"], clean["text"]
    assert 'id="pivots"' not in html and 'href="#pivots"' not in html
    assert "Restricted markets and pivots" not in text and "moved to Asian Handicap" not in text
    assert "Restricted" not in text
    assert rd.render_pivots(clean["model"]) == ""
    assert rd.render_odds_profile(clean["model"]) == ""
    # the RESTRICTED_NO_PIVOT tile is gone from the no-selection counts
    assert "No Asian Handicap line took its place" not in text
    # and the removed section's own wording is gone with it
    assert "Asian Handicap lines" not in text and "Restricted market" not in text
    # what remains of the words "Asian Handicap" are the market's own labels, never prose about it:
    # every occurrence is followed by Home/Away and a rung, and the bare word appears nowhere else
    shaped = len(re.findall(r"Asian Handicap (?:Home|Away) \([-+]?[0-9.]+\)", text))
    assert shaped > 0 and text.count("Asian Handicap") == shaped


def test_only_allowed_markets_are_shown_and_the_audit_names_the_hidden_row(board):
    m, model = board["m"], board["model"]
    stray = m["_stray"]
    assert [r["eventId"] for r in model["picks"] if r["eventId"] == stray] == []
    for k in SEVEN:
        assert all(l["eventId"] != stray for l in model["slips"][k])
    assert len(model["hidden_not_allowed"]) == 2          # the pick and its Top best 39 leg
    audit = {i["id"]: i for i in rd.self_audit(model)}
    assert audit["allowed_markets"]["ok"] is False and "2 failures" in audit["allowed_markets"]["detail"]
    # [2026-10-21] Double Chance and Draw No Bet went live with the 98-market contract, so
    # their picks render; the hidden row is the stray's own market, not a family-wide ban.
    assert "Double Chance" in board["text"] and "Draw No Bet" in board["text"]
    # [2026-10-22 owner ruling] Asian Handicap is a live contract market and renders as a pick
    # label and as a market-type row, so it is no longer the hidden row. The hidden row is the
    # contract's excluded half-time / full-time family, and only the self-audit names it.
    assert "Half Time / Full Time Home or Home" in audit["allowed_markets"]["detail"]
    assert audit["allowed_markets"]["detail"].count("htft_home_home") == 2   # the pick and its leg
    panel = re.search(r'<section class="panel" id="audit">.*?</section>', board["html"], re.S)
    assert panel and "htft_home_home" in panel.group(0)
    page_elsewhere = board["html"].replace(panel.group(0), "")
    assert "htft_home_home" not in page_elsewhere
    assert "Half Time / Full Time" not in rd.visible_text(page_elsewhere)
    # ...and neither does the verifier table: a verdict row for the hidden market would name it
    # and show a PASS chip beside a selection the reader cannot find on the page
    table = re.search(r'<details><summary><b>Verdict for each selection</b></summary>.*?</details>', board["html"], re.S)
    assert table and "Half Time / Full Time" not in _text(table.group(0))


def test_the_self_audit_has_the_seven_slip_items_and_no_odds_or_type_cap_item(clean):
    ids = [i["id"] for i in rd.self_audit(clean["model"])]
    for want in ("allowed_markets", "one_per_fixture", "slip_sizes", "flags", "value_gates", "kickoff",
                 "slip_rules", "board_is_top39", "direction", "census"):
        assert want in ids, want
    for gone in ("restricted", "cap_per_type", "ev_gate", "dc12_screen", "supported_scope", "bankers", "board_is_acca"):
        assert gone not in ids, gone
    audit = {i["id"]: i for i in rd.self_audit(clean["model"])}
    for ok in ("allowed_markets", "one_per_fixture", "slip_sizes", "flags", "value_gates", "slip_rules", "board_is_top39",
               "direction", "census"):
        assert audit[ok]["ok"], audit[ok]


def test_the_opus_badge_shows_on_the_leg_the_summary_row_and_the_card(board):
    html, text, m = board["html"], board["text"], board["m"]
    assert "Opus halved the stake — the home side keeps blanking" in text
    assert "Opus kept this pick — both attacks are live" in text
    assert "Opus review" in text and "Opus 5.5 review: reviewed 2 of" in text
    assert "The legs it did not read shipped without the Opus check" in text
    # the verdict key is "<eventId>|<type_key>"
    p1 = [r for r in board["model"]["picks"] if r["pick"]["type_key"] and f"{r['eventId']}|{r['pick']['type_key']}" in m["analyst"]["verdicts"]]
    assert p1
    summary = re.search(r'<section class="panel" id="summary">.*?</section>', html, re.S).group(0)
    assert "Opus halved the stake" in summary
    assert "Opus halved the stake" in re.search(r'<section class="panel" id="cards">.*?</section>', html, re.S).group(0)
    # a leg with no verdict shows a dash in the Opus column, never a badge
    assert rd.opus_chip(board["model"], "sr:match:none", "x") == ""


def test_an_engine_reason_code_never_reaches_the_card():
    """[2026-10-21 owner ruling] "KEEP — STAT_CONTRADICTION" is two verdicts at once.

    [2026-10-22 owner audit] The phrase is now attributed to the analyst and only
    printed when the verdict cites evidence: "the stats point the other way"
    asserted a fact the chip could not show, next to numbers that often said the
    opposite. A caution with no citable key prints only what happened.
    """
    model, _m = _model()
    code = rd.opus_chip(model, "e1", "t", {"analyst": {"action": "DOWNGRADE", "reason": "STAT_CONTRADICTION",
                                                       "evidence": ["stats.h2h.draws"]}})
    assert "the analyst read the stats against it" in code
    assert "STAT_CONTRADICTION" not in code
    bare = rd.opus_chip(model, "e1", "t", {"analyst": {"action": "DOWNGRADE", "reason": "STAT_CONTRADICTION"}})
    assert bare == '<span class="chip warn badge">Opus halved the stake</span>'
    unknown = rd.opus_chip(model, "e1", "t", {"analyst": {"action": "KEEP", "reason": "STAT_CONTRADICTION_2027",
                                                          "evidence": ["stats.h2h.draws"]}})
    assert "STAT_CONTRADICTION_2027" not in unknown


def test_the_opus_verdict_is_read_from_the_leg_when_the_map_has_none():
    model, m = _model(mutate=lambda x: x.update(analyst={"status": "on", "reviewed": 1, "verdicts": {}}))
    leg = {"analyst": {"action": "VETO", "reason": "dead rubber", "evidence": ["stats.table.position"]}}
    assert rd.opus_chip(model, "e1", "t", leg).count("Opus removed this pick — dead rubber") == 1
    assert rd.opus_chip(model, "e1", "t", {"analyst": {}}) == ""
    assert "Opus 5.5 review: reviewed 1 of" in _text(rd.render_codes(model))


def test_the_opus_line_says_off_and_unavailable():
    off, _ = _model(mutate=lambda x: x.update(analyst={"status": "off", "reviewed": 0, "verdicts": {}}))
    assert "The Opus review is off for this board." in _text(rd.render_codes(off))
    un, _ = _model(mutate=lambda x: x.update(analyst={"status": "unavailable", "reviewed": 0, "verdicts": {}}))
    t = _text(rd.render_codes(un))
    assert "Opus 5.5 review: not available." in t and "The legs it did not read shipped without the Opus check" in t


def test_the_opus_line_names_the_reason_it_was_unavailable():
    """[2026-10-21] The reason is named in the card's own words. The provider's
    sentence ("You've hit your session limit · resets 12:40pm (Africa/Lagos)")
    used to be pasted verbatim: a contraction (STE G3), an unapproved word (W1)
    and a moving timestamp — 3 language-gate errors on the 2026-10-21 board."""
    un, _ = _model(mutate=lambda x: x.update(analyst={
        "status": "unavailable", "reviewed": 0, "verdicts": {},
        "reason": "API Error 400 version 2.1.280 or newer is required <b>"}))
    t = _text(rd.render_codes(un))
    assert "Opus 5.5 review: not available (the review returned an error)." in t
    assert "API Error 400" not in t                    # the vendor text stays in the log
    assert "<b>)" not in rd.render_codes(un)          # escaped, never injected as markup
    assert "The legs it did not read shipped without the Opus check" in t


def test_the_opus_reason_reads_a_rate_limit_and_a_timeout_in_card_words():
    lim, _ = _model(mutate=lambda x: x.update(analyst={
        "status": "unavailable", "reviewed": 0, "verdicts": {},
        "reason": "You've hit your session limit · resets 12:40pm (Africa/Lagos)"}))
    t = _text(rd.render_codes(lim))
    assert "(the review reached its limit)." in t and "session limit" not in t
    to, _ = _model(mutate=lambda x: x.update(analyst={
        "status": "partial", "reviewed": 8, "shortlisted": 9, "verdicts": {},
        "reason": "claude CLI timed out after 90s"}))
    assert "(the review timed out)." in _text(rd.render_codes(to))


def test_the_opus_line_names_the_reason_for_a_partial_review():
    p, _ = _model(mutate=lambda x: x.update(analyst={
        "status": "partial", "reviewed": 8, "shortlisted": 9, "verdicts": {},
        "reason": "claude CLI timed out after 90s"}))
    t = _text(rd.render_codes(p))
    assert "reviewed 8 of 9 legs (the review timed out)." in t


def test_the_opus_line_does_not_claim_a_review_that_reviewed_nothing():
    z, _ = _model(mutate=lambda x: x.update(analyst={"status": "on", "reviewed": 0, "shortlisted": 36, "verdicts": {}}))
    t = _text(rd.render_codes(z))
    assert "reviewed 0 of 36 legs" in t and "The legs it did not read shipped without the Opus check" in t
    assert "review ran" not in t
    full, _ = _model(mutate=lambda x: x.update(analyst={"status": "on", "reviewed": 5, "shortlisted": 5, "verdicts": {}}))
    t = _text(rd.render_codes(full))
    assert "reviewed 5 of 5 legs" in t and "did not read every leg" not in t


def test_the_slip_legs_table_has_booked_price_and_drift_columns(board):
    html = board["html"]
    block = re.search(r'<details class="slip-legs" id="slip-ELITE_BANKERS">.*?</details>', html, re.S).group(0)
    assert "<th class=\"n\">Booked @</th>" in block and "<th class=\"n\">Drift %</th>" in block and "<th>Opus review</th>" in block
    rows = re.findall(r"<tr><td class=\"cell n\" data-label=\"#\">.*?</tr>", block, re.S)
    first = rows[0]
    legs = board["m"]["slips"]["ELITE_BANKERS"] or board["m"]["slips"]["TOP39"][:2]
    cell = lambda r, lab: re.search(rf'data-label="{re.escape(lab)}">(.*?)</td>', r, re.S).group(1)  # noqa: E731
    assert cell(first, "Booked @") == rd.num(round(legs[0]["odds"] * 0.95, 4))
    assert cell(first, "Drift %") == "-5.0%"
    assert cell(rows[1], "Drift %") == "+0.0%" if len(rows) > 1 else True
    # a slip without a booking shows dashes
    top = re.search(r'<details class="slip-legs" id="slip-TOP39">.*?</details>', html, re.S).group(0)
    r0 = re.findall(r"<tr><td class=\"cell n\" data-label=\"#\">.*?</tr>", top, re.S)[0]
    assert cell(r0, "Booked @") == "—" and cell(r0, "Drift %") == "—"
    # the summary table keeps its 8 sortable columns
    assert len(re.findall(r"<th[^>]*data-sort=", html)) == 8


def test_booked_price_reads_the_live_price_and_the_drift():
    info = {"e1": [{"typeKey": "A", "oddsAnalysed": 2.0, "oddsLive": 1.8, "drift": -0.1}, {"typeKey": "B", "odds": 3.0}]}
    assert rd.booked_price(info, {"eventId": "e1", "type_key": "A"}) == (1.8, -0.1)
    # no `drift` in the file: live / analysed - 1
    info = {"e1": [{"oddsAnalysed": 1.5, "oddsLive": 1.8}]}
    live, drift = rd.booked_price(info, {"eventId": "e1", "type_key": "A"})
    assert live == 1.8 and drift == pytest.approx(0.2)
    # the bound price is the fallback live price
    assert rd.booked_price({"e1": [{"bound": {"odds": 2.2}, "oddsAnalysed": 2.0}]}, {"eventId": "e1"}) == (2.2, pytest.approx(0.1))
    assert rd.booked_price({}, {"eventId": "e1"}) == (None, None)


def test_collect_codes_keeps_the_booked_leg_prices():
    codes = rd.collect_codes({}, {"codes": {"ELITE_BANKERS": {"code": "X1", "legCount": 1}},
                                  "tickets": [{"kind": "ELITE_BANKERS", "code": "X1", "legs": [
                                      {"eventId": "sr:match:1", "oddsAnalysed": 1.5, "oddsLive": 1.4, "drift": -0.0667}]}]}, True)
    assert codes["ELITE_BANKERS"]["event_ids"] == ["sr:match:1"]
    assert codes["ELITE_BANKERS"]["leg_info"]["sr:match:1"][0]["oddsLive"] == 1.4


def test_the_closest_market_shows_failed_rule_checks_and_only_allowed_markets(board):
    html, text, m = board["html"], board["text"], board["m"]
    rows = re.findall(r"<tr><td class=\"cell\"><span class=\"fr-fixture-name\">.*?</tr>", html, re.S)
    hit = next(r for r in rows if "Rule checks failed" in r)
    t = _text(hit)
    assert "the recent matches have too few goals for this Over" in t           # LOW_SCORING
    assert "past matches of the same kind do not support the price" in t        # EMPIRICAL
    assert "this market is picked only when the odds are above 1.25" in t       # PICK_FLOOR(<=1.25)
    assert "only 1 of 3 sources agree" in t                                    # FLAGS stays
    # the closest market that is not allowed is not shown
    assert "no allowed market could be scored" in text
    assert m["_closest_stray_tk"] not in text and m["_closest_stray_tk"] != "none"


def test_why_plain_words_for_the_new_codes():
    P = rd.load_params()
    assert rd.why_plain("DIRECTION", P, True) == "the match has a selection on the other side of the goal total"
    assert rd.why_plain("ANALYST_VETO", P, True) == "the Opus review vetoed it"
    assert rd.why_plain("PICK_FLOOR(<=1.25)", P, True).startswith("this market is picked only")
    # the older reading of the same code is unchanged
    assert rd.why_plain("GAME_STATE", P) == "GAME_STATE" and rd.why_plain("EDGE(<0.03)", P, True) == rd.why_plain("EDGE(<0.03)", P)


def test_the_card_shows_the_rule_check_rows_and_no_ev_gate_row(board):
    html = board["html"]
    card = re.search(r'<details class="pick-card".*?</details>', html, re.S).group(0)
    assert "Rule check of the market" in card and "all rules pass" in card
    assert "EV gate" not in re.search(r"<h3>Rules</h3>.*?</table>", card, re.S).group(0)
    assert "Rank key (tier, green groups, share, edge, probability, priority, data quality, match, order)" in card


def test_the_seven_glossary_has_the_new_terms_and_not_the_removed_ones(board):
    terms = [_text(t) for t in re.findall(r"<dt[^>]*>(.*?)</dt>", board["html"], re.S)]
    for term in ("Elite / Bankers", "Opus review", "Rule check", "Booked price and price change", "Both Halves Under 1.5 No"):
        assert any(term in t for t in terms), term
    for gone in ("Pivot", "Restricted market", "Asian Handicap", "Elite Gate", "Draw-risk screen", "Market type", "Optional long shot"):
        assert not any(gone == t for t in terms), gone


def test_the_calibration_tables_list_the_classes_of_the_allowed_markets_only(clean):
    html = clean["html"]
    sec = re.search(r'<section class="panel" id="calibration">.*?</section>', html, re.S).group(0)
    assert "Asian Handicap lines" not in sec and "results and handicaps" not in sec
    # [2026-10-21] 1X2 / Double Chance / Draw No Bet are live markets now, so their
    # correction rows belong in this table; the classes the contract does not carry
    # (the Asian Handicap lines, the results grid) still do not.
    assert "Home win" in sec or "1X2 Home" in sec or "Draw No Bet" in sec
    assert "Away Handicap" not in sec and "Correct score" not in sec


def test_an_older_file_renders_exactly_as_before(tmp_path):
    """The five-slip fixture draws the same page with the seven-slip code in place (no seven markers)."""
    model = rd.build_model(_load(f"slate_{DATE}.json"), _load(f"method_{DATE}.json"), _load(f"verify_{DATE}.json"),
                           None, rd.load_params(), DATE)
    model["stakes"] = None
    model["outcomes"] = []
    assert model["seven"] is False and model["hidden_not_allowed"] == []
    html = rd.render_page(model)
    assert 'id="pivots"' in html and 'id="odds"' in html and "Shortest-priced, all sources agree" in _text(html)
    assert "Opus" not in _text(html) and "Booked @" not in html


# ── end to end: the renderer script, QC and the language gate ────────────────

def test_the_renderer_script_passes_qc_and_the_language_gate(tmp_path):
    d = tmp_path / "in"
    d.mkdir()
    m = make_seven(_load(f"method_{DATE}.json"), with_stray=False)
    for k in ("_stray", "_closest_allowed", "_closest_stray", "_closest_stray_tk"):
        m.pop(k)
    (d / f"slate_{DATE}.json").write_text(json.dumps(_load(f"slate_{DATE}.json")), encoding="utf-8")
    (d / f"method_{DATE}.json").write_text(json.dumps(m), encoding="utf-8")
    (d / f"verify_{DATE}.json").write_text(json.dumps(_verify(m)), encoding="utf-8")
    (d / f"booking_{DATE}.json").write_text(json.dumps(_booking(m)), encoding="utf-8")
    out = tmp_path / "out" / f"oracle-top39-bets-{DATE}.html"
    res = subprocess.run([sys.executable, str(RENDERER), DATE, str(d / f"slate_{DATE}.json"), str(out)],
                         cwd=REPO, capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert res.returncode == 0, res.stdout + res.stderr
    qc = json.loads((out.parent / f"oracle-top39-qc-{DATE}.json").read_text(encoding="utf-8"))
    assert qc["qcPass"] is True, qc["assertions"]
    html = out.read_text(encoding="utf-8")
    assert len(re.findall(r"<tr data-slip=", html)) == len(SEVEN)
    from ste_tag import tag_document  # the shipped page has no data-ste tags: tag it as run() does
    from tools.ste_lint import lint_html

    rep = lint_html(tag_document(html))
    found = [(v.rule, v.message, v.sentence[:80]) for v in rep.errors + rep.warnings]
    assert rep.nodes_untagged == 0 and not found, found[:8]
    # the page without the stray pick passes its own audit
    assert qc["informational"]["selfAuditAllPass"] is True


# ── WS4: the HTML report fixes (H1-H11, H13) ─────────────────────────────────

def _set_picks(**kw):
    """A `mutate` for `_model`: set fields on the pick of every PICK record."""
    def go(m):
        for r in m["records"]:
            if r["status"] == "PICK":
                r["pick"].update(kw)
    return go


def _stage_run(tmp_path, mutate=None, with_booking=True, big=0, slate_only=False):
    """Stage the slate, method, verify (and booking) files of a seven-slip board and call `rd.run`
    in-process. Returns `(rc, html or None, qc or None, out)`. `big` adds that many cloned picks."""
    d = tmp_path / "in"
    d.mkdir(parents=True)
    m = make_seven(_load(f"method_{DATE}.json"), with_stray=False)
    for k in ("_stray", "_closest_allowed", "_closest_stray", "_closest_stray_tk"):
        m.pop(k)
    picks = [r for r in m["records"] if r["status"] == "PICK"]
    for i in range(big):
        src = picks[i % len(picks)]
        c = copy.deepcopy(src)
        for obj in (c, c["pick"]):
            obj["eventId"] = f"{src['eventId']}-x{i}"
        m["records"].append(c)
        leg = copy.deepcopy(next(x for x in m["slips"]["TOP39"] if x["eventId"] == src["eventId"]))
        leg["eventId"] = c["eventId"]
        m["slips"]["TOP39"].append(leg)
    if mutate:
        mutate(m)
    slate = _load(f"slate_{DATE}.json")
    (d / f"slate_{DATE}.json").write_text(json.dumps(slate), encoding="utf-8")
    if not slate_only:
        (d / f"method_{DATE}.json").write_text(json.dumps(m), encoding="utf-8")
        (d / f"verify_{DATE}.json").write_text(json.dumps(_verify(m)), encoding="utf-8")
        if with_booking:
            (d / f"booking_{DATE}.json").write_text(json.dumps(_booking(m)), encoding="utf-8")
    out = tmp_path / "out" / f"oracle-top39-bets-{DATE}.html"
    rc = rd.run(slate, DATE, str(d / f"slate_{DATE}.json"), str(out), {}, repo_root=str(REPO))
    qcp = out.parent / f"oracle-top39-qc-{DATE}.json"
    qc = json.loads(qcp.read_text(encoding="utf-8")) if qcp.exists() else None
    return rc, (out.read_text(encoding="utf-8") if out.exists() else None), qc, out


def test_h1_no_negative_badge_when_the_gate_does_not_apply_or_the_pick_value_is_not_negative():
    assert rd._neg_badge({"ev": 0.1, "ev_gate": -0.05, "ev_gate_applies": False}) == ""
    assert rd._neg_badge({"ev_gate": -0.05, "ev_pick": 0.03, "ev_gate_applies": True}) == ""
    assert rd._neg_badge({"ev_gate": -0.05, "ev_pick": 0.0, "ev_gate_applies": True}) == ""
    assert "negative value" in rd._neg_badge({"ev_gate": 0.05, "ev_pick": -0.02, "ev_gate_applies": True})
    # WP-6.3: the DISPLAY keeps the legacy badge when the key is absent; the QC
    # assertion is the tolerant one (it only fails an explicit True contradiction).
    assert "negative value" in rd._neg_badge({"ev_gate": -0.05})
    assert "negative value" in rd._neg_badge({"ev_gate": -0.05, "ev_gate_applies": True})
    # the page: gate off -> no badge on the rows or the cards
    model, _ = _model(mutate=_set_picks(ev_gate=-0.05, ev_gate_applies=False))
    assert "negative value at these odds" not in rd.render_page(model)
    # ev_pick >= 0 beats a negative ev_gate (EV on c); the source is printed beside the value
    model, _ = _model(mutate=_set_picks(ev_pick=0.041, ev_gate_source="p_vote", ev_gate=-0.05, ev_gate_applies=True))
    html = rd.render_page(model)
    assert "negative value at these odds" not in html
    assert "+4.1%" in _text(html) and "vote probability" in _text(html)
    # a pick that fails its own gate keeps the badge (row + card), with the source named
    model, _ = _model(mutate=_set_picks(ev_pick=-0.025, ev_gate_source="c", ev_gate_applies=True))
    html = rd.render_page(model)
    assert html.count("negative value at these odds") == 2 * len(model["picks"])
    assert "-2.5%" in _text(html) and "calibrated probability" in _text(html)


def test_qc_tolerates_a_seven_board_that_omits_ev_gate_applies(tmp_path):
    """WP-6.3: a missing key is "not applicable", not a contradiction; the QC
    may fail other assertions on this synthetic board, but never this one."""
    def mutate(m):
        for r in m["records"]:
            if r["status"] == "PICK":
                p = r["pick"]
                p.pop("ev_gate_applies", None)
                p.pop("ev_pick", None)
                p["ev_gate"] = -0.05

    _rc, _html, qc, _out = _stage_run(tmp_path, mutate=mutate)
    assert qc is not None
    assert qc["assertions"]["noNegativeBadgeOnPassedPicks"] is True


def test_under_evidence_line_shows_goals_league_market_and_low_env():
    """WP-6.4: an Under 3.5 leg carries the evidence the owner judges it on."""
    rec = {"mu_league": 1.4, "families": {"Season": {"lh": 1.3, "la": 1.1}}}
    p = {"market_id": "ou_u35", "fair": 0.70,
         "sop_detail": {"LOW_ENV": {"fair": 0.70, "season_total": 2.4,
                                    "recent5_total": 2.2, "failed_on": []}}}
    line = rd._under_evidence_line(rec, p)
    assert "The model expects 2.40 goals." in line
    assert "The league has an average total of 2.80 goals." in line
    assert "The market price implies a total of" in line
    assert "The check for a low score passed." in line
    # a failed screen says which input failed
    p["sop_detail"]["LOW_ENV"]["failed_on"] = ["Season"]
    assert "The check for a low score failed on the season goals." in rd._under_evidence_line(rec, p)
    # a non-Under pick gets no line
    assert rd._under_evidence_line(rec, {"market_id": "ou_o25"}) == ""


def test_h2_our_chance_minus_market_chance_is_the_edge_in_every_leg_row():
    def mutate(m):
        for legs in m["slips"].values():
            for leg in legs:
                leg["p_vote"] = round(leg["p"] + 0.0371, 4)       # the vote probability differs from the value one
                leg["g"] = leg["p_vote"] - leg["fair"]

    model, m = _model(mutate=mutate)
    html = rd.render_page(model)
    cell = lambda r, lab: re.search(rf'data-label="{re.escape(lab)}">(.*?)</td>', r, re.S).group(1)  # noqa: E731
    n = 0
    for block in re.findall(r'<details class="slip-legs".*?</details>', html, re.S):
        assert '<th class="n">Edge (our − market)</th>' in block
        for r in re.findall(r"<tr><td class=\"cell n\" data-label=\"#\">.*?</tr>", block, re.S):
            ours, mkt = float(cell(r, "Our chance")[:-1]), float(cell(r, "Market chance")[:-1])
            edge = float(cell(r, "Edge (our − market)").replace(" pts", ""))
            assert abs(ours - mkt - edge) <= 0.2, (ours, mkt, edge)
            n += 1
    assert n > 10


def _plan(stakes, skipped):
    return {"totals": {"n_stakes": len(stakes), "total_stake_units": 0, "total_stake_pct": 0.0,
                       "expected_value_units": 0, "n_skipped": len(skipped), "n_skipped_daily_cap": 0},
            "stakes": stakes, "skipped": skipped, "kelly": {}, "bankroll": 100, "mode": "flat"}


def test_h3_the_stake_panel_gives_the_skip_reasons_when_nothing_is_staked():
    model, _ = _model()
    skipped = [{"eventId": f"e{i}", "reason": "EV_GATE_NEGATIVE"} for i in range(3)] + [{"eventId": "e9", "reason": "NOT_STRONG"}]
    model["stakes"] = _plan([], skipped)
    t = _text(rd.render_stakes(model))
    assert ("4 selections have no stake. 3 have a value below 0 at the calibrated price. "
            "1 has the supported grade, not the strong grade.") in t
    assert ";" not in t and "pick" not in t.lower()
    assert "The value is in the singles" not in t and "No selection qualifies" not in t
    assert "EV_GATE_NEGATIVE" not in t
    # nothing staked and nothing listed: the old sentence stays
    model["stakes"] = _plan([], [])
    assert "No selection qualifies for a stake today." in _text(rd.render_stakes(model))
    # with a stake, the current text stays
    one = {"eventId": "e1", "rank": 1, "home": "A", "away": "B", "league": "L", "kickoff_utc": "2026-10-09T15:00:00Z",
           "type_key": "GG/NG Yes", "odds": 1.8, "stake_units": 1.0, "stake_pct": 0.01, "expected_value_units": 0.05}
    model["stakes"] = _plan([one], [])
    t = _text(rd.render_stakes(model))
    assert "The value is in the singles" in t and "skipped" not in t


def test_h4_no_opus_claim_and_no_opus_column_when_nothing_was_reviewed():
    model, _ = _model(mutate=lambda x: x.update(analyst={"status": "on", "reviewed": 0, "verdicts": {}}))
    html = rd.render_page(model)
    text = _text(html)
    assert "did not lower it" not in text
    assert "The Opus review did not run on these legs." in text
    assert "<th>Opus review</th>" not in html and 'data-label="Opus review"' not in html
    # a review that read legs keeps the sentence and the column
    model, _ = _model()
    html = rd.render_page(model)
    _t = _text(html)
    assert "The Opus review read" in _t and "and lowered none." in _t and "<th>Opus review</th>" in html


def test_h5_the_slips_params_block_drives_the_notes_and_the_old_key_still_works():
    P = copy.deepcopy(rd.load_params())
    assert "slips7" not in P
    P["slips"]["max_legs"].update(ELITE_BANKERS=11, TOP39=12)
    P["slips"]["elite"]["p_vote_min"] = 0.83
    notes = rd.slip_notes_seven(P, {"reviewed": 2})
    assert "The slip has 11 legs at most." in notes["ELITE_BANKERS"] and "83%" in notes["ELITE_BANKERS"]
    assert "12 legs at most" in notes["TOP39"]
    old = {"slips7": {"max_legs": {"TOP39": 7}, "elite": {"p_vote_min": 0.9}}}
    assert rd._slips_params(old)["max_legs"]["TOP39"] == 7
    assert "7 legs at most" in rd.slip_notes_seven(old)["TOP39"] and "90%" in rd.slip_notes_seven(old)["ELITE_BANKERS"]
    assert rd._slips_params({}) == {}


def test_h5_the_rendered_note_reads_the_slips_block(monkeypatch):
    P = copy.deepcopy(rd.load_params())
    P["slips"]["max_legs"]["ELITE_BANKERS"] = 11
    P["slips"]["elite"]["p_vote_min"] = 0.83
    monkeypatch.setattr(rd, "load_params", lambda path=None: P)
    model, _ = _model()
    text = _text(rd.render_page(model))
    assert "The slip has 11 legs at most." in text and "probability is 83% or more" in text


def test_h6_no_empty_table_bodies_and_the_votes_are_read_from_per_family():
    model, _ = _model()
    assert "<tbody></tbody>" not in rd.render_page(model)
    # `families` is {} on a real board: the table is drawn from pick.per_family
    model, _ = _model(mutate=lambda m: [r.update(families={}) for r in m["records"]])
    html = rd.render_page(model)
    assert "<tbody></tbody>" not in html
    card = re.search(r'<details class="pick-card".*?</details>', html, re.S).group(0)
    assert "<h3>Do the sources agree?</h3>" in card and "Season" in card

    # no votes and no rates at all: both sections are left out
    def bare(m):
        for r in m["records"]:
            r["families"] = {}
            if r["status"] == "PICK":
                r["pick"].update(per_family={}, top_scorelines=[])

    model, _ = _model(mutate=bare)
    html = rd.render_page(model)
    assert "<tbody></tbody>" not in html
    card = re.search(r'<details class="pick-card".*?</details>', html, re.S).group(0)
    assert "<h3>Do the sources agree?</h3>" not in card and "Goal rates (lambda)" not in card


def test_h7_the_page_is_small_has_no_ste_tags_and_the_nobet_table_is_closed(tmp_path):
    rc, html, qc, out = _stage_run(tmp_path, big=8)
    assert rc == 0, qc
    # the plan's target was 300 KB, but the cards, the slip-leg tables and the `cell` classes that the

    # language gate reads set the floor: 35 cards are ~250 KB. The guard keeps the page from growing back
    # to the size it had with the tags (about 100 KB more).
    # Measured (this ~35 pick fixture): the page is ~11 KB per pick on top of ~60 KB fixed, i.e. it does NOT
    # meet the plan's 300 KB target (35 picks measured 406,819 bytes, ~407 KB). The assertion is a per-pick budget that fails if
    # the page grows back (the language-gate tags alone added about 100 KB).
    n = len(re.findall(r'<details class="pick-card"', html))
    assert n > 30 and qc["assertions"]["pickCardsMatchPicks"]
    assert qc["artifactBytes"] <= 60_000 + 11_000 * n, (qc["artifactBytes"], n)
    assert "data-ste" not in html
    assert "<details open" not in html
    # the language gate still ran on the tagged page, and its result is kept
    ste = json.loads((out.parent / f"ste_{DATE}.json").read_text(encoding="utf-8"))
    assert ste["skipped"] is None and ste["nodesUntagged"] == 0 and ste["errors"] == 0 and ste["warnings"] == 0


def test_h7b_a_pick_in_no_booked_slip_gets_a_compact_card(board):
    """WP-6.1: the 402-pick board was 4.2 MB because every shadow pick carried
    all four audit tables. A pick in no booked slip now gets Rules + booking
    facts only; a booked pick keeps the full card."""
    model = copy.deepcopy(board["model"])
    model["compact_shadow_cards"] = True
    rec = model["picks"][0]
    eid = rec["eventId"]
    # a pick that is in NO booked slip's leg list (the shadow candidates)
    for kind, legs in (model["method"].get("slips") or {}).items():
        model["method"]["slips"][kind] = [x for x in legs if x.get("eventId") != eid]
    compact = rd.render_card(model, rec)
    assert "Not in a booked slip" in compact
    assert "<h3>Rules</h3>" in compact and "<h3>Booking and data</h3>" in compact
    assert "<h3>Do the sources agree?</h3>" not in compact
    assert "Goal rates (lambda)" not in compact
    # the same pick on a booked slip keeps the full audit body
    model2 = copy.deepcopy(board["model"])
    full = rd.render_card(model2, model2["picks"][0])
    assert "<h3>Do the sources agree?</h3>" in full and "Not in a booked slip" not in full


def test_h8_a_directive_slate_with_no_method_file_is_an_error_and_writes_nothing(tmp_path):
    rc, html, qc, out = _stage_run(tmp_path, slate_only=True)
    assert rc == 2 and html is None and qc is None and not out.exists()
    # the script exits non-zero too, and names --method
    work = tmp_path / "work"
    work.mkdir()
    src = tmp_path / "in" / f"slate_{DATE}.json"
    res = subprocess.run([sys.executable, str(RENDERER), DATE, str(src), str(tmp_path / "out2" / "x.html")],
                         cwd=work, capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert res.returncode != 0 and "--method" in res.stderr
    assert not (tmp_path / "out2" / "x.html").exists()


def test_h9_the_booking_codes_are_the_first_thing_under_the_title(board):
    html, model = board["html"], board["model"]
    assert html.index("<h1>") < html.index('id="book-now"') < html.index('<div class="kpis">') < html.index('id="codes"') < html.index('id="staking"')
    strip = re.search(r'<div class="book" id="book-now">.*?</div></div>', html, re.S).group(0)
    st = _text(strip)
    assert "ELT777" in st and '<span class="code">ELT777</span>' in strip
    for s in model["slip_rows"]:
        if s["legs"]:
            assert s["label"] in st
        else:
            # [2026-10-22 owner audit] An empty Specials row now names what was
            # priced and what refused it; "no qualifying legs today" read as "no
            # such market existed" while the engine had priced 97 legs.
            assert (f"{s['label']}: no qualifying legs today" in st
                    or f"{s['label']}: the engine priced" in st
                    or f"{s['label']}: awaiting promotion:" in st)
    line = re.search(r'<div class="book-line cell" data-bookslip="ELITE_BANKERS">.*?</div>', strip, re.S).group(0)
    t = _text(line)
    assert re.search(r"\d+ legs?", t) and re.search(r"total odds \d", t) and re.search(r"kick-off \d\d:\d\d to \d\d:\d\d WAT", t)


def test_h10_the_mobile_css_has_no_forced_width_and_the_headers_are_sticky():
    assert "min-width:440px" not in rd.CSS
    assert ".card-body .tblwrap table{min-width:0;max-width:100%}" in rd.CSS
    assert "thead th{position:sticky;top:0" in rd.CSS
    # a slip's legs are 1 line each on a phone: match, market, odds (kick-off sits in the match cell)
    assert "details.slip-legs table.stack td{display:none" in rd.CSS


def test_h11_the_leftovers_are_gone(board):
    html, text = board["html"], board["text"]
    assert "Goal-rich only" not in text and 'id="f-gr"' not in html
    assert ":root[data-theme=dark]" not in html and "prefers-color-scheme:dark" in html
    assert "NO_MARKET_PASSES" not in text and "INSUFFICIENT_DATA" not in text
    # [2026-10-21] twelve kinds, not eleven — XG_BACKED joined SEVEN. The pin is
    # derived from the drawn count so the next kind cannot leave a stale literal
    # behind. [2026-10-24 close-out] It used to be derived from `len(SEVEN)` — the
    # catalogue — and this fixture fills only 6 of the 12 kinds, so the assertion
    # pinned a headline ("12 slips") against a page that draws 6. A count must
    # agree with the page it heads; `test_h11b` pins the same law directly.
    drawn = sum(1 for k in board["model"]["slip_order"] if board["model"]["slips"].get(k))
    assert f"ORACLE picks {DATE} · {len(board['model']['picks'])} picks · {drawn} slips" in text
    assert re.search(rf"<title>ORACLE picks [^<]*{drawn} slips</title>", html)
    assert "/39)" not in re.search(r"<title>.*?</title>", html).group(0)
    assert "No market met all rules" in text           # the plain sentence replaces the code


def test_h11b_the_title_counts_the_slips_the_page_draws(board):
    """[2026-10-24 close-out] The 10-24 card said "12 slips" and drew 9.

    `slip_order` is the catalogue of kinds the method defines; a kind with no
    qualifying legs draws no section (it is named, with a reason, in the booking
    omissions). Counting the catalogue made the headline disagree with its own
    page. Pin the drawn count, and prove the pin bites by emptying one kind."""
    m = board["model"]
    drawn = sum(1 for k in m["slip_order"] if m["slips"].get(k))
    assert f"· {len(m['picks'])} picks · {drawn} slips" in rd._page_title(m)
    emptied = {**m, "slips": {**m["slips"], m["slip_order"][0]: []}}
    assert f"· {drawn - 1} slips" in rd._page_title(emptied)


def test_h13_the_booked_total_is_named_and_the_plan_total_shows_when_it_differs(board):
    html = board["html"]
    assert '<th class="n">Total odds (booked)</th>' in html
    elite = re.search(r'<tr data-slip="ELITE_BANKERS".*?</tr>', html, re.S).group(0)
    planned = math.prod(x["odds"] for x in board["m"]["slips"]["ELITE_BANKERS"])
    assert f"(planned {rd._total(planned)})" in _text(elite)       # booked at -5% on the first leg
    top = re.search(r'<tr data-slip="TOP39".*?</tr>', html, re.S).group(0)
    assert "(planned" not in top                                      # no booking: nothing to compare

    # a booking at the planned prices shows no note
    def exact(mm):
        b = _booking(mm)
        t = b["tickets"][0]
        t["legs"] = [{**x, "odds": x["oddsAnalysed"], "oddsLive": x["oddsAnalysed"], "drift": 0.0} for x in t["legs"]]
        t["totalOdds"] = math.prod(x["odds"] for x in t["legs"])
        b["codes"]["ELITE_BANKERS"]["totalOdds"] = t["totalOdds"]
        return b

    model, _m = _model(booking=exact)
    row = re.search(r'<tr data-slip="ELITE_BANKERS".*?</tr>', rd.render_page(model), re.S).group(0)
    assert "(planned" not in row


def test_qc_fails_an_empty_table_a_raw_nobet_code_and_a_badge_on_a_passed_pick(tmp_path, monkeypatch):
    orig = rd.render_page
    monkeypatch.setattr(rd, "render_page", lambda m: orig(m) + "<table><tbody></tbody></table>")
    rc, _html, qc, _out = _stage_run(tmp_path / "a")
    assert rc == 2 and qc["assertions"]["noEmptyTables"] is False
    monkeypatch.setattr(rd, "render_page", lambda m: orig(m) + "<p>NO_MARKET_PASSES</p>")
    rc, _html, qc, _out = _stage_run(tmp_path / "b")
    assert rc == 2 and qc["assertions"]["noRawNoBetCodes"] is False
    monkeypatch.setattr(rd, "render_page", orig)
    rc, _html, qc, _out = _stage_run(tmp_path / "c", mutate=lambda m: [
        r["pick"].update(ev_pick=-0.05, ev_gate_source="c", ev_gate_applies=True) for r in m["records"] if r["status"] == "PICK"])
    assert rc == 2 and qc["assertions"]["noNegativeBadgeOnPassedPicks"] is False
    # a healthy board passes all three
    rc, _html, qc, _out = _stage_run(tmp_path / "d")
    assert rc == 0 and all(qc["assertions"][k] for k in ("noEmptyTables", "noRawNoBetCodes", "noNegativeBadgeOnPassedPicks"))


def test_ws_ev_gate_label_passes_the_language_gate_for_both_sources(tmp_path):
    from ste_tag import tag_document
    from tools.ste_lint import lint_html

    for src in ("p_vote", "c"):
        model, _ = _model(mutate=_set_picks(ev_pick=0.041, ev_gate_source=src, ev_gate=0.03, ev_gate_applies=True))
        html = rd.render_page(model)
        assert "EV gate" in html
        rep = lint_html(tag_document(html))
        found = [(v.rule, v.message, v.sentence[:80]) for v in rep.errors]
        assert not found, (src, found[:6])


def test_h8b_a_zero_fixture_day_renders_a_no_selection_board(tmp_path):
    def empty(m):
        m["records"] = []
        for k in list(m.get("slips", {})):
            m["slips"][k] = []

    rc, html, qc, out = _stage_run(tmp_path, mutate=empty)
    assert rc == 0, (rc, qc)
    assert html and "no selection" in _text(html).lower()
    assert qc is not None and qc["qcPass"] is True, qc and qc.get("assertions")
# ── §23.13 (WS9-F/G) shadow section + themed-slip promotion rows ─────────────
def test_shadow_envelope_reads_candidates_by_family_and_totals():
    m = {
        "markets": {
            "cards": {"status": "shadow", "slip_eligible": ["SPECIALS"]},
            "cor_t_o": {"status": "live", "slip_eligible": ["CORNERS_OVER"]},
        },
        "shadow": {
            "candidates": [{"market_id": "cards_ou_o35"}, {"market_id": "cards_ou_u35"}],
            "by_market": {"cards": 2},
            "total": 2,
        },
        "census": {"shadow_total": 2, "shadow_markets": 1},
    }
    assert rd.has_shadow(m)
    rows = rd.shadow_market_rows(m)
    assert rows == [{
        "market": "cards", "status": "shadow", "slips": ["SPECIALS"], "n": 2,
        "candidates": m["shadow"]["candidates"],
    }]
    assert rd.shadow_totals(m) == {"total": 2, "markets": 1}


def test_empty_shadow_block_draws_nothing():
    assert not rd.has_shadow({})
    assert rd.shadow_candidates({}) == []
    assert rd.shadow_totals({}) == {"total": 0, "markets": 0}
    assert rd.render_shadow({}) == ""


def test_zero_count_shadow_envelope_states_absence_without_an_empty_table():
    """[2026-10-21] The engine can write a shadow envelope with total 0.

    The section must still say so — but a header-only table trips the QC
    assertion noEmptyTables, which deleted the 2026-10-21 canonical card.
    Stated absence, never an empty table.
    """
    m = {"shadow": {"candidates": [], "by_market": {}, "total": 0, "markets": 0}, "P": {}}
    assert rd.has_shadow(m)
    html = rd.render_shadow(m)
    assert 'id="shadow"' in html
    assert "There are 0 selections in 0 markets." in rd.visible_text(html)
    assert "<tbody></tbody>" not in html
    assert 'id="shadow-table"' not in html


def test_shadow_section_draws_the_family_table():
    m = {
        "markets": {"cards": {"status": "shadow", "slip_eligible": ["SPECIALS"]}},
        "shadow": {"candidates": [{"market_id": "cards_ou_o35"}, {"market_id": "cards_ou_u35"}],
                   "by_market": {"cards": 2}, "total": 2},
        "P": {},
    }
    html = rd.render_shadow(m)
    assert 'id="shadow"' in html and "Shadow picks" in html
    assert '<span class="cell">cards</span>' in html
    assert "Specials" in html and "There are 2 selections in 1 market." in html


def test_the_page_draws_the_shadow_section_when_the_engine_wrote_it():
    def mutate(m):
        m["shadow"] = {"candidates": [{"market_id": "cards_ou_o35"}],
                       "by_market": {"cards": 1}, "total": 1}
        m["census"] = dict(m.get("census") or {}, shadow_total=1, shadow_markets=1)

    model, _ = _model(mutate=mutate)
    html = rd.render_page(model)
    assert 'id="shadow"' in html and "Shadow picks" in html
    assert "There is 1 selection in 1 market." in rd.visible_text(html)
    # [2026-10-21] The cards/points/shots/sot markets are live, so the Specials slip no
    # longer waits on a market promotion ("not yet: N of 150"): an empty themed slip
    # states its absence instead. The row itself must still be drawn.
    row = re.search(r'<tr data-slip="SPECIALS".*?</tr>', html, re.S)
    assert row is not None
    assert "no qualifying legs today" in rd.visible_text(row.group(0))
    assert "not yet:" not in rd.visible_text(html)


def test_slip_promotion_counts_settled_family_rows():
    m = {
        "markets": {"cards": {"status": "shadow", "slip_eligible": ["SPECIALS"]}},
        "promotion": {"min_n": 150, "require_logloss_beats_market": True, "min_roi": 0.0},
        "outcomes": [{"market_id": "cards_ou_o35", "outcome": 1}] * 3,
    }
    prom = rd.slip_promotion(m, "SPECIALS")
    assert prom is not None and prom["n"] == 3 and prom["min_n"] == 150
    assert rd.awaiting_promotion_text(prom) == "awaiting promotion: 3/150 settled"
    assert rd.slip_promotion(m, "TOP39") is None


def test_themed_slip_waits_while_any_member_market_is_shadow():
    m = {"markets": {
        "cards": {"status": "shadow", "slip_eligible": ["SPECIALS"]},
        "cor_t_o": {"status": "live", "slip_eligible": ["SPECIALS"]},
    }}
    assert rd.slip_is_shadow(m, "SPECIALS") is True     # one member still shadow
    m["markets"]["cards"]["status"] = "live"
    assert rd.slip_is_shadow(m, "SPECIALS") is False    # every member promoted
    assert rd.slip_is_shadow(m, "TOP39") is False       # only themed slips wait


def test_skip_text_passes_the_language_gate_for_every_reason_and_count():
    from ste_tag import tag_document
    from tools.ste_lint import lint_html

    for reason in rd.SKIP_PLAIN:
        for n in (1, 3):
            skipped = [{"eventId": f"e{i}", "reason": reason} for i in range(n)]
            html = rd._skip_summary(_plan([], skipped))
            rep = lint_html(tag_document(f"<html><body>{html}</body></html>"))
            found = [(v.rule, v.message) for v in rep.errors + rep.warnings]
            assert not found, (reason, n, found[:4])
    # an unknown reason and the whole panel are clean too
    model, _ = _model()
    model["stakes"] = _plan([], [{"eventId": "e1", "reason": "NOPE"}, {"eventId": "e2", "reason": "DAILY_CAP"}])
    panel = rd.render_stakes(model)
    assert "2 selections have no stake." in _text(panel)
    rep = lint_html(tag_document(f"<html><body>{panel}</body></html>"))
    assert not [(v.rule, v.message) for v in rep.errors], [(v.rule, v.message) for v in rep.errors][:4]


def test_ev_gate_skip_says_the_value_is_below_0_at_the_calibrated_price():
    t = _text(rd._skip_summary(_plan([], [{"eventId": "e1", "reason": "EV_GATE_NEGATIVE"}])))
    assert "1 selection has no stake. 1 has a value below 0 at the calibrated price." in t
    assert "minimum" not in t and "real odds" not in t


def test_book_now_strip_says_one_in_n_not_p_joint_and_singular_leg(board):
    strip = rd.render_book_now(board["model"])
    t = _text(strip)
    assert "p_joint" not in t and re.search(r"chance all legs win: 1 in [\d,]+", t)
    one = {"key": "TOP39", "label": "Top 39", "legs": 1, "code": "", "booked_legs": None, "booked_total": None,
           "total_odds": 1.8, "p_model": 0.5, "one_in_model": 2.0, "note": ""}
    m = {"slip_rows": [one], "codes": {}, "slips": {"TOP39": []}, "by_event": {}}
    t1 = _text(rd.render_book_now(m))
    assert "1 leg" in t1 and "1 legs" not in t1 and "chance all legs win: 1 in 2" in t1
    m["slip_rows"] = [{**one, "legs": 3, "booked_legs": 1, "p_model": 9.26e-07}]
    assert "chance all legs win: 1 in 1,079,914" in _text(rd.render_book_now(m))


def test_book_now_strip_shows_awaiting_promotion_for_a_shadow_themed_slip():
    empty = {"key": "SPECIALS", "label": "Specials", "legs": 0, "code": "", "booked_legs": None, "booked_total": None,
             "total_odds": None, "p_model": None, "one_in_model": None, "note": ""}
    m = {"slip_rows": [empty, {**empty, "key": "TOP39", "label": "Top 39"}], "codes": {}, "slips": {}, "by_event": {},
         "markets": {"cards": {"status": "shadow", "slip_eligible": ["SPECIALS"]}},
         "promotion": {"min_n": 150, "require_logloss_beats_market": True, "min_roi": 0.0},
         "outcomes": [{"market_id": "cards_ou_o35", "outcome": 1}] * 3}
    t = _text(rd.render_book_now(m))
    assert "Specials: awaiting promotion: 3/150 settled" in t
    assert "Top 39: no qualifying legs today" in t        # not a themed slip: unchanged
    m["markets"]["cards"]["status"] = "live"               # every member promoted: back to the plain text
    # [2026-10-22 owner audit] With no specials candidate in the model the row
    # says what was priced (nothing) instead of implying the market is missing.
    assert "Specials: the engine priced no specials leg today" in _text(rd.render_book_now(m))
