"""Tests for ``tools/build_market_census.py`` (plan §1b fix #1).

Offline and synthetic: every sidecar here is written into ``tmp_path``, so the
suite never reads ``.tmp/fixtures`` and never grows slower when the real scrape
does. What is under test is the *walk* (does every outcome get a row and a status),
the *arithmetic* (do the totals and the group table add up), the frozen schema, and
the alias detector -- not the mappers, which have their own suite in
``test_market_map.py``.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:                       # `python tools/...`-style runs
    sys.path.insert(0, str(ROOT))

import tools.build_market_census as census  # noqa: E402

DATE = "2026-10-23"

#: The frozen schema (2026-10-24). Another agent codes against these keys, so the
#: test pins them: a rename here is a breaking change, not a tidy-up.
DOC_KEYS = {"date", "generatedAt", "source", "totals", "byGroup", "markets", "gates"}
ROW_KEYS = {"group", "marketId", "specifier", "outcome", "label", "type", "quantity",
            "scope", "line", "side", "status", "refusal", "gates"}


# --------------------------------------------------------------------------- #
# synthetic sidecars
# --------------------------------------------------------------------------- #

def market(market_id, name, outcomes, *, group="Main", specifier=None):
    return {
        "id": str(market_id),
        "name": name,
        "desc": name,
        "group": group,
        "specifier": specifier,
        "outcomes": [{"desc": d, "odds": "2.00"} for d in outcomes],
    }


def event(markets, *, home="Home FC", away="Away FC", when=None):
    ev = {
        "eventId": "sr:match:1",
        "home": home,
        "away": away,
        "odds": {"allMarkets": markets},
    }
    if when:
        ev["date"] = when
    return ev


def write_sidecar(tmp_path, events, *, date=DATE, name="sidecar.json"):
    path = tmp_path / name
    path.write_text(json.dumps({"date": date, "scraped_at": f"{date}T06:00:00Z",
                                "events": events}), encoding="utf-8")
    return path


def totals_market():
    """id 18 total 2.5 -- both outcomes name (``over25`` / ``under25``)."""
    return market("18", "Total Goals", ["Over 2.5", "Under 2.5"],
                  group="Goals", specifier="total=2.5")


def unknown_market():
    """An id the contract has no word for -- the 224,617 class."""
    return market("999999", "Player Fouls Won", ["Player A", "Player B"],
                  group="Players")


# --------------------------------------------------------------------------- #
# the walk: status, refusal, gates
# --------------------------------------------------------------------------- #

def test_named_outcome_lands_in_named(tmp_path):
    doc = census.build_census(write_sidecar(tmp_path, [event([totals_market()])]), DATE)

    assert doc["totals"]["outcomes"] == 2
    assert doc["totals"]["named"] == 2
    assert {row["type"] for row in doc["markets"]} == {"over25", "under25"}
    assert all(row["status"] == "named" for row in doc["markets"])
    assert all(row["refusal"] is None for row in doc["markets"])
    # over/under 2.5 goals: a claim exists and a result source could grade it, so
    # the row is shippable -- the four gates are read from claims.py, not set here.
    assert all(row["gates"] == {"named": True, "modelled": True,
                                "gradeable": True, "shippable": True}
               for row in doc["markets"])


def test_unnamed_outcome_carries_refusal(tmp_path):
    doc = census.build_census(write_sidecar(tmp_path, [event([unknown_market()])]), DATE)

    assert doc["totals"] == {"outcomes": 2, "named": 0, "unnamed": 2, "namedPct": 0.0}
    for row in doc["markets"]:
        assert row["status"] == "unnamed"
        assert row["refusal"] == census.REFUSAL_NO_TYPE
        assert row["type"] is None
        assert row["quantity"] is None and row["scope"] is None   # never invented
        assert row["gates"] == {"named": False, "modelled": False,
                                "gradeable": False, "shippable": False}


def test_every_unnamed_row_has_a_refusal(tmp_path):
    """The acceptance rule over a mixed sidecar: no silent unnamed row."""
    events = [event([totals_market(), unknown_market()]),
              event([market("2", "To Qualify", ["Home", "Away"], group="Teams"),
                     market("900393", "Shots on Target Over/Under", ["Over 7.5"],
                            group="Match", specifier="total=7.5")])]
    doc = census.build_census(write_sidecar(tmp_path, events), DATE)

    unnamed = [row for row in doc["markets"] if row["status"] == "unnamed"]
    assert len(unnamed) == len(doc["markets"]) - doc["totals"]["named"]
    assert unnamed and all(row["refusal"] for row in unnamed)
    assert all(row["refusal"] in {census.REFUSAL_NO_TYPE, census.REFUSAL_NO_MODEL,
                                  census.REFUSAL_NO_GRADER} for row in unnamed)


def test_named_but_unmodelled_row_is_visible(tmp_path):
    """The SOT shape: the vocabulary has a word, the claim table refuses it.

    [2026-10-24 SOT/shots separation] This test used to pin id 900393 to
    ``shots_over_7_5`` — the alias the split removed. The *shape* it tests is
    unchanged (a type the vocabulary carries and no claim prices), so only the
    pinned word moves. 900394 ("Shots") is the one that stays ``shots_*``.

    [2026-10-24 review D3] The last assertion used to be
    ``"shots_over_7_5" in doc["gates"]["dead"]`` — "the superseded alias, never
    reachable". D3 then deleted that twenty-type ladder from the contract
    (237 -> 217 types), so the word is not *dead*, it is GONE, and the assertion
    was measuring a dead example rather than a broken census. What it stood for is
    the invariant below, pinned as an identity off the contract itself: every
    contract word this walk did not produce is reported dead. A vocabulary change
    now moves the assertion with it instead of falsifying it.
    """
    doc = census.build_census(
        write_sidecar(tmp_path, [event([
            market("900393", "Shots on Target Over/Under", ["Over 7.5"],
                   group="Match", specifier="total=7.5")])]), DATE)

    row = doc["markets"][0]
    assert row["type"] == "sot_over_7_5"
    assert row["status"] == "named"                       # vocabulary gate only
    assert row["quantity"] == "sot"                       # from the refusal reason
    assert row["scope"] is None                           # no claim -> no scope
    assert row["gates"]["modelled"] is False
    assert row["gates"]["shippable"] is False
    assert "sot_over_7_5" in doc["gates"]["named"]
    assert "sot_over_7_5" not in doc["gates"]["modelled"]

    dead = doc["gates"]["dead"]
    assert dead, "a one-market walk cannot name the whole vocabulary"
    assert set(dead) == set(census.contract.load_market_types()) - set(
        doc["gates"]["named"])


def test_shots_ladder_is_not_filed_as_shots_on_target(tmp_path):
    """The ledger must not restate the alias it exists to break.

    [2026-10-24 SOT/shots separation, independent-review defect D2]
    ``claims.py`` refuses ``sot_*`` and ``shots_*`` with the single reason
    ``shots_on_target`` (one reason covers two unclaimed ladders). A census that
    read the quantity off that shared reason filed id 900394 -- true shots,
    19.5-30.5 -- under ``quantity: "sot"``, so the artefact built to de-alias the
    two words stated the opposite of the fix. The type's own stem now wins, and
    ``scope`` stays null because a stem names a quantity, never a scope.
    """
    doc = census.build_census(
        write_sidecar(tmp_path, [event([
            market("900393", "Shots on Target Over/Under", ["Over 7.5"],
                   group="Match", specifier="total=7.5"),
            market("900394", "Shots - Over/Under", ["Over 19.5"],
                   group="Match", specifier="total=19.5")])]), DATE)

    by_type = {row["type"]: row for row in doc["markets"]}
    assert by_type["sot_over_7_5"]["quantity"] == "sot"
    assert by_type["shots_over_19_5"]["status"] == "named"
    assert by_type["shots_over_19_5"]["quantity"] == "shots"
    assert by_type["shots_over_19_5"]["scope"] is None
    assert by_type["shots_over_19_5"]["gates"]["modelled"] is False


def test_refusal_codes_are_reachable():
    """Each code is produced by the real functions, so the enum is not aspirational.

    THREE WITNESSES, and why there are three: this test used to reach ``no_model``
    through ``shots_over_7_5``. Review D3 deleted the twenty pre-split ``shots_*``
    4.5-13.5 types (237 -> 217 contract types), so that call now stops one gate
    EARLIER and answers ``no_contract_type``: the witness had become a dead example,
    and asserting against it measured the vocabulary, not the classifier. Both codes
    get a witness the vocabulary cannot move out from under them:

    * ``no_contract_type`` was never carried by that ladder alone -- an unnamed row
      (``None``, which is what the live walk emits) and a usable type falling past
      every gate both reach it. A contract-shaped word the vocabulary does not carry
      is added, and its absence is ASSERTED FIRST so the witness cannot rot the way
      the D3 ladder did.
    * ``no_model`` is proved against the set ``claims.py`` itself produces -- so a
      vocabulary change that adds types cannot falsify it -- and then pinned to
      ``sot_over_7_5``, the type id 900393 really maps to (the neighbouring test
      above walks that market, so the pin cannot go stale unnoticed).
    * ``no_grader`` keeps its existing type, with its premise now measured.

    A type every gate accepts is not "refused" at all: ``refusal_for`` falls through
    to ``no_contract_type`` because the frozen enum has no "usable" member. Pinned,
    so that fallback cannot quietly become an exception.
    """
    types = census.contract.load_market_types()

    # (1) no_contract_type -- the live path: an outcome the mapper could not name.
    assert census.refusal_for(None, types) == census.REFUSAL_NO_TYPE
    # ... and a contract-shaped word the vocabulary no longer carries.
    delisted = "shots_over_7_5"                  # review D3, 237 -> 217 types
    assert delisted not in types, ("the D3 ladder is back: pick a fresh absent "
                                   "witness, do not delete this premise")
    assert census.refusal_for(delisted, types) == census.REFUSAL_NO_TYPE
    # ... and the fallback for a type with nothing to refuse it.
    assert census.refusal_for("over25", types) == census.REFUSAL_NO_TYPE

    # (2) no_model -- derived from claims.py, then pinned to a real contract type.
    unmodelled = {t for t in types if census.claims.uncomputable_reason(t)}
    assert unmodelled, ("no named-but-unmodelled type left: REFUSAL_NO_MODEL is "
                        "unreachable and the enum should lose it")
    assert "sot_over_7_5" in unmodelled          # named by the walk, no claim
    assert census.refusal_for("sot_over_7_5", types) == census.REFUSAL_NO_MODEL

    # (3) no_grader -- a real type no result source settles.
    assert "cards_over_3_5" in types
    assert census.claims.settle_gate_reason("cards_over_3_5") is not None
    assert census.refusal_for("cards_over_3_5", types) == census.REFUSAL_NO_GRADER


# --------------------------------------------------------------------------- #
# the arithmetic: totals, groups, frozen schema
# --------------------------------------------------------------------------- #

def mixed_sidecar(tmp_path):
    """Three groups, two events, named + unnamed rows in each."""
    events = [
        event([totals_market(),
               market("166", "Total Corners", ["Over 8.5", "Under 8.5"],
                      group="Corners", specifier="total=8.5")]),
        event([unknown_market(),
               market("1", "1X2", ["Home", "Draw", "Away"], group="Main")]),
    ]
    return write_sidecar(tmp_path, events)


def test_totals_add_up(tmp_path):
    doc = census.build_census(mixed_sidecar(tmp_path), DATE)
    totals = doc["totals"]

    assert totals["outcomes"] == len(doc["markets"])      # one row per outcome walked
    assert totals["named"] + totals["unnamed"] == totals["outcomes"]
    assert totals["named"] == sum(1 for r in doc["markets"] if r["status"] == "named")
    assert totals["unnamed"] == sum(1 for r in doc["markets"] if r["status"] == "unnamed")
    assert totals["namedPct"] == round(100.0 * totals["named"] / totals["outcomes"], 1)
    assert len(doc["markets"]) == 9       # 2 goals + 2 corners + 2 player + 3 1X2


def test_by_group_sums_to_totals(tmp_path):
    doc = census.build_census(mixed_sidecar(tmp_path), DATE)

    assert sum(g["outcomes"] for g in doc["byGroup"].values()) == doc["totals"]["outcomes"]
    assert sum(g["named"] for g in doc["byGroup"].values()) == doc["totals"]["named"]
    for group, counts in doc["byGroup"].items():
        assert counts["named"] <= counts["outcomes"]
        assert counts["namedPct"] == round(100.0 * counts["named"] / counts["outcomes"], 1)
    assert set(doc["byGroup"]) == {"Goals", "Corners", "Players", "Main"}


def test_schema_keys_are_frozen(tmp_path):
    doc = census.build_census(mixed_sidecar(tmp_path), DATE)

    assert set(doc) == DOC_KEYS
    assert set(doc["totals"]) == {"outcomes", "named", "unnamed", "namedPct"}
    assert set(doc["source"]) == {"sidecar", "fixtures"}
    assert set(doc["gates"]) == {"named", "modelled", "gradeable", "shippable",
                                 "dead", "violations"}
    assert set(doc["gates"]["violations"]) == {"notGradeable", "notModelled",
                                               "aliasCollisions"}
    for row in doc["markets"]:
        assert set(row) == ROW_KEYS
        assert set(row["gates"]) == {"named", "modelled", "gradeable", "shippable"}


def test_gates_sets_agree_with_the_rows(tmp_path):
    doc = census.build_census(mixed_sidecar(tmp_path), DATE)
    named = {row["type"] for row in doc["markets"] if row["type"]}

    assert set(doc["gates"]["named"]) == named
    assert set(doc["gates"]["modelled"]) <= named
    assert set(doc["gates"]["shippable"]) <= set(doc["gates"]["modelled"])
    assert set(doc["gates"]["shippable"]) <= set(doc["gates"]["gradeable"])
    assert not set(doc["gates"]["dead"]) & named            # dead = never named
    assert doc["gates"]["violations"]["notGradeable"] == []
    assert doc["gates"]["violations"]["notModelled"] == []


# --------------------------------------------------------------------------- #
# alias collisions -- two market ids the claim layer treats as ONE quantity
# --------------------------------------------------------------------------- #

def test_two_ids_one_quantity_trips_alias_collisions(tmp_path):
    """1X2 Home (id 1) and Draw No Bet Home (id 11) are one claim to claims.py."""
    events = [event([market("1", "1X2", ["Home", "Away"], group="Main"),
                     market("11", "Draw No Bet", ["Home", "Away"], group="Main")])]
    doc = census.build_census(write_sidecar(tmp_path, events), DATE)

    collisions = doc["gates"]["violations"]["aliasCollisions"]
    assert collisions, "two ids on one underlying quantity must be reported"
    home = [c for c in collisions if c["ids"] == ["1", "11"] and c["side"] == "home"]
    assert home, collisions
    assert home[0]["quantity"] == "result"
    assert home[0]["types"] == ["dnb_home", "match_result"]
    assert home[0]["outcomes"] >= 1


def test_declared_duplicate_does_not_trip_alias_collisions(tmp_path):
    """DNB as market 11 and as AH 0 in market 16 IS one bet -- the mapper says so."""
    events = [event([market("11", "Draw No Bet", ["Home"], group="Main"),
                     market("16", "Handicap", ["Home (0)"], group="Main",
                            specifier="hcp=0")])]
    doc = census.build_census(write_sidecar(tmp_path, events), DATE)

    assert {row["type"] for row in doc["markets"]} == {"dnb_home"}
    assert doc["gates"]["violations"]["aliasCollisions"] == []


def test_alias_collisions_is_generic_not_an_id_list():
    """The detector reads claims.py; it has no id table of its own."""
    key = census.alias_identity("match_result", "home", None)
    assert key == census.alias_identity("dnb_home", "home", 0.0)      # same claim
    assert key != census.alias_identity("match_result", "away", None)
    assert key != census.alias_identity("htft_home_home", "home", None)

    index = {key: {"900": {"match_result"}, "901": {"dnb_home"}}}
    found = census.alias_collisions(index, {key: 5})
    assert len(found) == 1
    assert found[0]["ids"] == ["900", "901"]
    assert found[0]["outcomes"] == 5

    # one id is a market; two ids on one type IS declared duplicate territory only
    # when the mapper's precedence table said so, so an undeclared twin is reported.
    assert census.alias_collisions({key: {"900": {"match_result"}}}, {}) == []
    twin = {key: {"900": {"match_result"}, "901": {"match_result"}}}
    assert len(census.alias_collisions(twin, {})) == 1


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def test_cli_writes_the_file(tmp_path, capsys):
    sidecar = mixed_sidecar(tmp_path)
    out = tmp_path / "census.json"

    code = census.main(["--date", DATE, "--sidecar", str(sidecar), "--out", str(out)])

    assert code == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["date"] == DATE
    assert written["source"]["sidecar"].endswith("sidecar.json")
    assert written["source"]["fixtures"] == 2
    assert written["totals"]["outcomes"] == len(written["markets"]) == 9
    printed = capsys.readouterr().out
    assert f"named {written['totals']['named']}" in printed


def test_cli_refuses_a_missing_sidecar(tmp_path):
    out = tmp_path / "census.json"
    assert census.main(["--date", DATE, "--sidecar", str(tmp_path / "nope.json"),
                        "--out", str(out)]) == 2
    assert not out.exists()


def test_per_event_dates_filter_the_walk(tmp_path):
    events = [event([totals_market()], when=DATE),
              event([totals_market()], when="2026-10-24")]
    doc = census.build_census(write_sidecar(tmp_path, events, date=""), DATE)

    assert doc["source"]["fixtures"] == 1
    assert doc["totals"]["outcomes"] == 2


def test_sidecar_date_mismatch_is_loud_but_walks(tmp_path, capsys):
    doc = census.build_census(
        write_sidecar(tmp_path, [event([totals_market()])], date="2026-10-22"), DATE)

    assert doc["totals"]["outcomes"] == 2
    assert "2026-10-22" in capsys.readouterr().err



