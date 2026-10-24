"""[2026-10-04 P8] End-to-end tests for the one-engine orchestrator (``run.py``)
and the candidate adapter (``candidates.py``) on the REAL 2026-10-02 golden
replay (224 fixtures). The golden run is computed once per module.

    python -m pytest tools/oracle_engine/test_run.py -q
"""
from __future__ import annotations

import io
import hashlib
import json
import re
import subprocess
import sys
import threading
from datetime import timedelta, timezone
from pathlib import Path

import pytest

from tools.oracle_engine import analyst, candidates, claims, contract, golden, report
from tools.oracle_engine import oracle_indep_run as legacy
from tools.oracle_engine import run as R
from tools.oracle_engine.directive import METHOD_PARAMS
from tools.oracle_engine.gates_policy import is_under_goals

ROOT = Path(__file__).resolve().parents[2]
EV_MIN = METHOD_PARAMS["gates"]["ev_min"]
DATE = golden.GOLDEN_DATE
NOW = golden.GOLDEN_NOW_UTC
SIDECAR = str(golden.GOLDEN_SIDECAR_PATH)


def _inputs(tmp_path: Path, **kw) -> Path:
    p = tmp_path / "inputs.json"
    doc = {"contractVersion": contract.contract_version(), "date": DATE, "sidecarPath": SIDECAR,
           "nowUtc": NOW, "webGateBlocked": False, **kw}
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


@pytest.fixture(scope="module")
def golden_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("golden_off")
    buf = io.StringIO()
    res = R.run(DATE, out / "absent_inputs.json", SIDECAR, NOW, out, analyst="off", stdout=buf)
    return res, buf.getvalue(), out


def _board(slate: dict) -> list[dict]:
    return slate["selectedTop39"]


def _ev_gates(out: Path) -> dict:
    """§19.8 / §23.11 (D1): eventId -> the pick's staking inputs from the written
    method file: ``{"ev": ev_pick (falling back to ev_gate), "p": p_gate}``
    ({} when the run was not directive)."""
    mp = out / f"method_{DATE}.json"
    if not mp.is_file():
        return {}
    recs = json.loads(mp.read_text(encoding="utf-8"))["records"]
    out_ev: dict[str, dict] = {}
    for r in recs:
        pk = r.get("pick")
        if not pk:
            continue
        out_ev[r["eventId"]] = {
            "ev": pk.get("ev_pick", pk.get("ev_gate")),
            "p": pk.get("p_gate"),
        }
    return out_ev


# ── (a) + (g) golden replay end-to-end ───────────────────────────────────────
def test_golden_run_writes_a_valid_slate(golden_run):
    res, out_text, out = golden_run
    assert res["exit"] == 0
    path = out / f"slate_{DATE}.json"
    assert res["path"] == path and path.is_file()
    doc = json.loads(path.read_text(encoding="utf-8"))
    contract.validate_slate(doc)
    assert doc["engineMeta"]["engine"] == "python"
    assert doc["engineMeta"]["inputsHash"] == "none"
    assert doc["engineMeta"]["analystStatus"] == "off"
    assert doc["generatedAt"] == doc["nowUtc"] == NOW
    lines = out_text.strip().splitlines()
    assert lines[-1] == f"wrote {path}"
    # [review D6, 2026-10-24] Not `lines[-2]`: a run prints exactly one coverage
    # line between the census line and `wrote`, which is D6's law (no run is silent
    # about coverage). The census line is therefore where it always was relative to
    # the run, and no longer adjacent to `wrote`. Same reasoning, and the reason the
    # coverage line's SHAPE is not pinned here, in
    # test_cli_subprocess_is_byte_identical_to_in_process.
    census_at = next(i for i, ln in enumerate(lines) if ln.startswith("census: "))
    assert lines[census_at].startswith("census: fixtures=224 ")
    coverage = [ln for ln in lines if ln.startswith(("named ", "coverage: "))]
    assert len(coverage) == 1, coverage
    assert lines.index(coverage[0]) == census_at + 1 < len(lines) - 1


def test_golden_engine_survives_every_fixture(golden_run):
    res, _, _ = golden_run
    c = res["census"]
    assert c["fixtures"] == 224
    assert c["errors"] == [], c["errors"][:5]
    assert sum(c["byStatus"].values()) == 224
    assert c["byStatus"].get("ANALYZED", 0) >= 200
    assert c["priced"] > 1000 and c["shippable"] > 0
    assert len(res["slate"]["fixtureReports"]) == 224


def test_golden_uncomputable_census_and_top10_panel(golden_run):
    """[2026-10-07 WS3 §3d] Run-level roll-up + the report's top-ten panel.

    Fixture dicts arrive pre-filtered to non-zero buckets, so the roll-up must
    equal the sum of the fixture counts, must stay frequency-sorted (the panel
    slices the first ten WITHOUT re-sorting, and the WS7 renderer reads the
    same slice off ``engineMeta.census``), and ``census_line`` must print
    exactly that slice over the closed-set reason vocabulary.
    """
    res, out_text, _ = golden_run
    c = res["census"]
    un = c["uncomputable"]
    # Roll-up mechanics. The golden capture legitimately yields {} today: the
    # refused types never REACH the claim table -- `SUPPORTED_IDS` excludes the
    # gb/bh/shots/to-qualify ids, and half-DC books 63/85 die at the Shin
    # de-vig because their three outcomes overlap (implied sum ~= 2.1, "no
    # interior root"). The census keeps those buckets VISIBLE as zeros rather
    # than pretending the refusal cannot occur (claims.UncomputableCensus
    # design). Opening enumeration is part of plan D8's implementation note.
    assert c["uncomputableTotal"] == sum(un.values())
    assert set(un) <= set(claims.CENSUS_REASONS)
    # frequency first, name on ties -- the exact key the roll-up sorted with
    assert list(un) == sorted(un, key=lambda k: (-un[k], k))
    # §6 criterion 2: the directive hard rules are greppable in `gated` -- and
    # which of them appear CHANGED with WS4 (2026-10-08). The neutral-tally
    # interlock stamped UNCOMPUTABLE_SIGNALS on corners/cards/half claims "until
    # WS4 scores them" (plan §10.4); WS4's score_families now votes all ten
    # families on every claim kind the directive table yields, so the stamp is
    # gone from the directive board -- 0, asserted rather than dropped, because
    # a regression that reintroduces it (a claim kind losing its scorer) must
    # fail loudly here, not silently. UNSETTLEABLE_MARKET is unchanged: cards
    # have no result source (WS3c), and WS4 scoring them changes nothing about
    # that hard rule.
    assert c["gated"].get("UNCOMPUTABLE_SIGNALS", 0) == 0
    assert c["gated"].get("UNSETTLEABLE_MARKET", 0) > 0
    panels = [ln for ln in out_text.splitlines() if ln.startswith("census: ")]
    assert panels, "census_line did not print"
    ten = ", ".join(f"{k}={v}" for k, v in list(un.items())[:10])
    assert f"uncomputable={c['uncomputableTotal']}" in panels[-1]
    assert f"uncomputable_top[{ten}]" in panels[-1]


def test_golden_invariants(golden_run):
    """Plan §6 invariants on the real replay board."""
    slate = golden_run[0]["slate"]
    board = _board(slate)
    evg = _ev_gates(golden_run[2])
    types = contract.load_market_types()
    assert len(board) <= 39                               # a ceiling, 0 allowed
    assert slate["top39"] == board
    ids = [r["eventId"] for r in board]
    assert len(ids) == len(set(ids))                      # one row per fixture
    for r in board:
        assert r["marketType"] in types                   # contract vocabulary
        # [2026-10-15.1 plan B12] Under 3.5 / 4.5 are allowed markets and ship; every OTHER Under goals row
        # is still banned ("Both Halves Under 1.5 No" is an Over-type claim).
        if r["marketType"] not in ("under35", "under45"):
            assert not is_under_goals(r["marketType"]) and not types[r["marketType"]]["underLeg"]
            # [2026-10-22] The invariant is "no Under SHIPS", and Under-ness is a
            # property of the PARSED side (the assertion above: `is_under_goals`
            # for the market, `types[...]["underLeg"]` for the chosen leg), never
            # of how the label happens to be spelled. This line used to be
            #   `assert "under" not in r["market"].lower() or _BH_UNDER_NO_LABEL.search(r["market"])`
            # and it failed at base 14c6b997 on
            #   `1st half - over/under over 1.5`
            # — an OVER market whose label contains the substring "over/under".
            # The escape hatch did not save it because `_BH_UNDER_NO_LABEL` matches
            # exactly one shape (`^\s*both halves under\s*1\.5\s*-?\s*no\s*$`), so
            # the guard only ever recognised the single label it had been taught.
            # A substring proxy over display text cannot answer a selection
            # question; the parse above can, and it covers every market in the
            # contract rather than the spellings someone remembered to escape.
            # Do not reintroduce a `market.lower()` test here: a label that says
            # "under" on an Over row is a RENDERING concern with its own tests.
        assert r["pShip"] <= r["pBlend"] + 1e-12          # shipped p <= blend
        assert r["marginSource"] in ("de-vig", "estimated", "dc-trio")
        g = evg.get(r["eventId"]) or {}
        if r["track"] == "supported" or (g.get("ev") is not None and g["ev"] < EV_MIN):
            assert r["stakePct"] == 0.0                   # §19.8/§23.11 D1: negative pick EV -> no stake
        elif r.get("isPivot"):
            assert r["stakePct"] == 0.25
        elif r["track"] == "banker":
            assert r["stakePct"] == 0.5
        else:
            assert r["track"] == "value" and 0.0 <= r["stakePct"] <= 2.0
    money = [r for r in board if r["track"] != "supported"]
    assert slate["noBet"] is (len(money) == 0)
    assert slate["boardCounts"]["selectedRows"] == len(board)
    assert slate["fixtureCount"] == len(set((r["home"], r["away"]) for r in board))


def test_golden_slate_carries_a_divergence_report(golden_run):
    """[2026-10-05 C] V-DIV SKIPped on every Python board: no divergenceReport.
    Built from the BROAD priced pool (gated/Under legs included), and it passes
    the harness's own re-derivation rules (exploitability = n x meanAbs, ranked
    desc, slices bounded by their populations, listed blind spots obey the bars)."""
    res = golden_run[0]
    dv = res["slate"].get("divergenceReport")
    assert dv is not None and dv["mode"] == "shadow"
    # [2026-10-15.1 plan 7.7] directive mode feeds the report ONLY allowed-market contract types, so the
    # examined pool is a strict subset of the broad priced pool (it used to equal it).
    assert 0 < dv["candidatesExamined"] + dv["candidatesSkippedNoMarketFair"] < (
        res["census"]["priced"] + res["census"]["pivotLegs"])
    assert dv["candidatesExamined"] > 1000 and dv["generatedAt"] == NOW
    ranked = dv["marketGroupsRanked"]
    assert len(ranked) == min(80, dv["marketGroups"])
    for i, g in enumerate(ranked):
        assert g["exploitability"] == pytest.approx(g["n"] * (g["meanAbsEdgePp"] or 0))
        if i:
            assert g["exploitability"] <= ranked[i - 1]["exploitability"] + 1e-9
    assert len(dv["blindSpots"]) <= min(60, dv["blindSpotCount"])
    for b in dv["blindSpots"]:
        assert b["n"] >= 3 and b["shareOver10pp"] >= 0.5 and b["meanAbsEdgePp"] > 10


def test_cli_subprocess_is_byte_identical_to_in_process(golden_run, tmp_path):
    """(b) determinism: a fresh process (fresh hash seed, no memo) writes the
    same bytes as the in-process run."""
    _, _, out = golden_run
    p = subprocess.run(
        [sys.executable, "-m", "tools.oracle_engine", "run", "--date", DATE, "--inputs",
         str(tmp_path / "absent_inputs.json"), "--sidecar", SIDECAR, "--now", NOW,
         "--out", str(tmp_path), "--analyst", "off"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=600)
    assert p.returncode == 0, p.stderr[-2000:]
    lines = p.stdout.strip().splitlines()
    # [review D6, 2026-10-24] `wrote` is still the LAST line, but the census line is
    # no longer the second-to-last: a run now prints exactly one coverage line after
    # the census line and before `wrote`, which is D6's law (no run is silent about
    # coverage). So this pins the ORDER, not the adjacency -- and it does not assume
    # which shape the coverage line takes, because that depends on whether the
    # operator's own `.tmp` holds a census for the golden date: "named a/b (p %) ..."
    # when it does, "coverage: census unavailable (...)" when it does not. A test
    # about byte-identical slates must not go red because of a file on the machine.
    assert lines[-1].startswith("wrote ")
    census_at = next(i for i, ln in enumerate(lines) if ln.startswith("census: "))
    coverage = [ln for ln in lines if ln.startswith(("named ", "coverage: "))]
    assert len(coverage) == 1, coverage
    assert lines.index(coverage[0]) == census_at + 1 < len(lines) - 1
    a = (out / f"slate_{DATE}.json").read_bytes()
    b = (tmp_path / f"slate_{DATE}.json").read_bytes()
    assert a == b
    assert b"\r\n" not in b


# ── (c) analyst replay with an empty cache ───────────────────────────────────
def test_analyst_replay_empty_cache_keeps_the_board(golden_run, tmp_path):
    off = golden_run[0]["slate"]
    res = R.run(DATE, None, SIDECAR, NOW, tmp_path, analyst="replay", stdout=io.StringIO())
    assert res["exit"] == 0
    rep = res["slate"]
    key = [(r["eventId"], r["marketType"], r["stakePct"], r["track"]) for r in _board(off)]
    assert [(r["eventId"], r["marketType"], r["stakePct"], r["track"]) for r in _board(rep)] == key
    want = "unavailable" if key else "replay"                 # a miss = KEEP stamped unavailable
    assert rep["engineMeta"]["analystStatus"] == want
    assert all(r.get("analystVerdict") is None for r in _board(rep))
    contract.validate_slate(rep)


# ── (d) analyst VETO removes the row and recomputes the board ────────────────
def test_analyst_stub_veto_recomputes_board(golden_run, tmp_path):
    # [2026-10-15.1 plan §9 / §7.6] the Opus review is per LEG ("<eventId>|<type_key>" ids) and runs inside
    # run_method BEFORE the final board: a VETO removes that leg from the board and every slip, and the
    # fixture's next eligible candidate may take the slot. (The old board-row pickId stub no longer applies.)
    off = golden_run[0]["slate"]
    money = [r for r in _board(off) if r["track"] != "supported"]
    if not money:
        pytest.skip("golden board carries no money row to veto")
    meth = json.loads((golden_run[2] / f"method_{DATE}.json").read_text(encoding="utf-8"))
    mrec = meth["records"]
    # [2026-10-22 audit R8/R9] A veto can only remove a leg the analyst actually
    # reviewed, so the target must be a reviewed leg — not whatever the board's
    # first money row happens to be.
    #
    # [2026-10-23 gate] …and it must be the BOARD ROW'S OWN leg. Two key spaces
    # meet here and they do not share a spelling: the review keys a leg
    # `"<eventId>|<type_key>"` with the market NAME ("GG/NG Yes"), the board keys
    # a row `"<eventId>|<marketType>"` with the contract key ("btts_yes"). The
    # previous version took the first reviewed money leg and asserted that the
    # board row for its fixture disappeared — i.e. it asked for a DIFFERENT market
    # to vanish. On the golden slate `sr:match:72499068` carries the slip leg
    # "Over/Under Over 1.5" while its board row is "btts_yes" (= "GG/NG Yes"), so
    # the veto landed on a leg the board never held and the row stayed. The target
    # is now the row's own pick, mapped through the method record
    # (`pick.contract_market_type` == the row's `marketType`) and then keyed the
    # way the review keys it.
    by_eid = {str(r.get("eventId")): r for r in mrec if isinstance(r, dict)}
    reviewed = set(analyst.shortlist_method_legs({"slips": meth["slips"]}))
    wanted: set[str] = set()
    for row in money:
        reid = row["pickId"].split("|")[0]
        pick = (by_eid.get(reid) or {}).get("pick") or {}
        if pick.get("contract_market_type") != row["marketType"]:
            continue                       # this board row is not the record's pick
        if (str(reid), str(pick.get("type_key"))) in reviewed:
            wanted.add(f"{reid}|{pick['type_key']}")
    if not wanted:
        pytest.skip("no reviewed money leg on the golden board")
    # …and the review must actually SEND a packet for it. A slip leg whose
    # `type_key` matches no candidate spelling is skipped silently by
    # `review_method_legs` ("leg with no scored candidate: unreviewed KEEP"), so a
    # target picked from the slips alone can no-op — measured in the phi_fit
    # state, where the board's own pick got no packet. Choose from the packets.
    #
    # [2026-10-23 review] The stub runs on the review's thread pool, so the choice
    # is made under a lock and is the smallest candidate id in the batch: without
    # the lock two batches can both see an empty `chosen`, both veto, and
    # `vetoCensus.total == 1` then flakes.
    chosen: dict[str, str] = {}
    pick_lock = threading.Lock()

    def call_fn(prompt: str, timeout_s: float) -> str:
        packets = json.loads(prompt[len(analyst._PROMPT_HEAD):])
        with pick_lock:
            if not chosen:
                hits = sorted(p for p in packets if p in wanted)
                if hits:
                    chosen["leg"] = hits[0]
            veto = chosen.get("leg")
        vs = []
        for pid in packets:
            if pid == veto:
                vs.append({"pickId": pid, "action": "VETO", "reason": "STAT_CONTRADICTION",
                           "evidence": ["model.p_vote"], "note": "stub veto"})
            else:
                vs.append({"pickId": pid, "action": "KEEP", "evidence": [], "note": ""})
        return json.dumps({"verdicts": vs})

    res = R.run(DATE, None, SIDECAR, NOW, tmp_path, analyst="on", call_fn=call_fn, stdout=io.StringIO())
    assert res["exit"] == 0          # a crashed run is a failure, never a skip
    if not chosen:
        pytest.skip("the review sent no packet for any money row's own pick")
    leg = chosen["leg"]
    eid, tkey = leg.split("|", 1)
    s = res["slate"]

    contract.validate_slate(s)
    board = _board(s)
    assert len(board) <= len(_board(off))                 # the fixture may be re-picked on its next candidate
    meth = json.loads((tmp_path / f"method_{DATE}.json").read_text(encoding="utf-8"))
    # The review must have ANSWERED for the target. A stub that names a leg the
    # review never saw no-ops into KEEP, and every assertion below then describes
    # the un-vetoed board — which is how this test went red on CI with a message
    # that said nothing about the real cause.
    assert (meth["analyst"]["verdicts"].get(leg) or {}).get("action") == "VETO"
    for legs in meth["slips"].values():
        assert (eid, tkey) not in [(x["eventId"], x["type_key"]) for x in legs]
    post = next((r for r in meth["records"] if str(r.get("eventId")) == str(eid)), {}) or {}
    post_pick = post.get("pick") or {}
    assert post_pick.get("type_key") != tkey              # §7.1 item 8: VETO = ineligible
    # The board recomputed: the fixture's row is gone, or it now belongs to the
    # post-review pick. The id can survive when the next candidate publishes the
    # same contract key under a different market name ("GG/NG Yes" -> "btts_yes"),
    # which is why the claim is about the vetoed CANDIDATE, not about the id.
    row = next((r["pickId"] for r in board if r["pickId"].split("|")[0] == eid), None)
    assert row is None or row == f"{eid}|{post_pick.get('contract_market_type')}"
    left = [r for r in board if r["track"] != "supported"]
    assert s["boardCounts"]["selectedRows"] == len(board)
    assert s["boardCounts"]["moneyRows"] == len(left)
    assert s["noBet"] is (len(left) == 0)
    if s["noBet"]:
        assert s["noBetCause"]
    vc = s["vetoCensus"]["analyst"]
    assert vc["total"] == 1 and vc["vetoes"][0]["pickId"] == leg
    # [2026-10-23 gate] This used to demand `analystStatus == "on"`, which the
    # analyst only reports when the review covered its WHOLE shortlist
    # (`analyst.py`: covered == shortlisted). That is a property of the fixture,
    # not of the veto: a leg whose market no candidate can spell never gets a
    # packet, so a perfectly working review is `partial` (measured — §7 of
    # `docs/evidence/2026-10-23-gate.md`). The claim this test needs is that the
    # review RAN, answered THIS leg, and reported what it left out.
    _an = meth["analyst"]
    assert _an["status"] in {"on", "partial"}
    assert _an["reviewed"] == len(_an["verdicts"]) >= 1
    assert leg in _an["verdicts"]
    assert s["engineMeta"]["analystStatus"] in {"on", "partial"}
    assert s["engineMeta"]["analystUnreviewed"] == len(_an.get("unreviewed") or [])

    card = next(c for c in s["fixtureReports"] if c["key"] == eid)
    assert card["analystVerdict"]["action"] == "VETO"


# ── (d2) the review is about the slips that SHIP, not the pre-rebuild ones ────
def test_analyst_reviews_the_slips_that_ship(golden_run, tmp_path):
    # [2026-10-23 gate §7] §7.6 step 10 builds the shipped slips AFTER the
    # review, from the pool the verdicts just changed. A single pass therefore
    # ships legs nobody was asked about — measured on the frozen artifacts at
    # 23/108 slip legs and 4/39 board rows (`docs/evidence/2026-10-23-gate.md`).
    # The review now repeats over the rebuilt set while the rebuild keeps naming
    # new legs, and whatever is still unanswered is REPORTED.
    #
    # The property pinned here is the accounting, not the number: a shipped leg
    # the review was OFFERED always has a verdict, and every shipped leg it was
    # never offered appears in `analyst.unreviewed` (and in the slate's
    # `engineMeta.analystUnreviewed`) instead of passing as a reviewed KEEP.
    offered: set[str] = set()
    calls: list[set[str]] = []
    lock = threading.Lock()

    def call_fn(prompt: str, timeout_s: float) -> str:
        packets = json.loads(prompt[len(analyst._PROMPT_HEAD):])
        with lock:
            offered.update(packets)
            calls.append(set(packets))
        return json.dumps({"verdicts": [{"pickId": p, "action": "KEEP", "evidence": [], "note": ""}
                                        for p in packets]})

    res = R.run(DATE, None, SIDECAR, NOW, tmp_path, analyst="on", call_fn=call_fn, stdout=io.StringIO())
    assert res["exit"] == 0            # a crashed run is a failure, never a skip
    s = res["slate"]
    contract.validate_slate(s)
    meth = json.loads((tmp_path / f"method_{DATE}.json").read_text(encoding="utf-8"))
    an = meth["analyst"]
    shipped = {f"{leg['eventId']}|{leg['type_key']}"
               for legs in (meth["slips"] or {}).values() for leg in legs}
    assert shipped, "the golden fixture ships slip legs"
    assert an["unreviewed"] is not None                       # the field exists: silence was the bug
    assert set(an["unreviewed"]) == shipped - offered         # blind legs are named, not kept by default
    assert (shipped & offered) <= set(an["verdicts"])         # every shipped leg that was offered is answered
    assert s["engineMeta"]["analystUnreviewed"] == len(an["unreviewed"])
    assert an["status"] in {"on", "partial"}
    assert an["status"] == ("on" if not an["unreviewed"] else "partial")
    # …and the pass really repeats: whenever the rebuild named a shipped leg the
    # first pass never saw, a second pass has to have run. (On a fixture whose
    # first pass already covered the shipped set the loop stops at one pass — the
    # condition, not a fixed count, is the claim.)
    assert 1 <= an["passes"] <= 2
    if calls and (shipped - calls[0]):
        assert an["passes"] >= 2, "the rebuild named legs after pass 1 and no second pass ran"


# ── (e) exit codes ───────────────────────────────────────────────────────────
def test_bad_contract_version_exits_2(tmp_path):
    p = _inputs(tmp_path, contractVersion="9.9.9")
    rc = R.main(["--date", DATE, "--inputs", str(p), "--sidecar", SIDECAR, "--now", NOW, "--out", str(tmp_path)])
    assert rc == 2
    assert not (tmp_path / f"slate_{DATE}.json").exists()


def test_unreadable_sidecar_exits_2(tmp_path):
    p = subprocess.run(
        [sys.executable, "-m", "tools.oracle_engine", "run", "--date", DATE, "--inputs", "x.json",
         "--sidecar", str(tmp_path / "missing.json.gz"), "--now", NOW, "--out", str(tmp_path)],
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert p.returncode == 2, p.stderr
    assert "sidecar unreadable" in p.stderr
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert R.main(["--date", DATE, "--inputs", "x.json", "--sidecar", str(bad), "--now", NOW,
                   "--out", str(tmp_path)]) == 2


def test_bad_args_exit_2(tmp_path):
    assert R.main(["--date", DATE]) == 2
    assert R.main(["--date", "02-10-2026", "--inputs", "x", "--sidecar", SIDECAR, "--now", NOW,
                   "--out", str(tmp_path)]) == 2
    assert R.main(["--date", DATE, "--inputs", "x", "--sidecar", SIDECAR, "--now", "yesterday",
                   "--out", str(tmp_path)]) == 2


def test_invalid_slate_exits_3_and_writes_nothing(golden_run, tmp_path, monkeypatch, capsys):
    real = report.assemble_slate

    def bad(*a, **kw):
        s = real(*a, **kw)
        row = {"home": "A", "away": "B", "market": "x", "marketType": "Not A Type", "bookOdds": 2.0,
               "ev": 0.1, "track": "value"}
        s["top39"] = s["selectedTop39"] = [row] + s["selectedTop39"][:38]
        return s

    monkeypatch.setattr(report, "assemble_slate", bad)
    monkeypatch.setattr(R.audit_mod, "audit_slate", lambda s, **kw: (s, {"status": "OK", "quarantined": []}))
    rc = R.main(["--date", DATE, "--inputs", "x.json", "--sidecar", SIDECAR, "--now", NOW,
                 "--out", str(tmp_path)])
    assert rc == 3
    assert not (tmp_path / f"slate_{DATE}.json").exists()
    assert "contract violation" in capsys.readouterr().err


def test_slate_write_is_atomic(golden_run, tmp_path, monkeypatch):
    """[P8 review] A failed write must leave the previous slate intact (a
    concurrent reader never sees a half-written file) and no temp file next to it."""
    prev = tmp_path / f"slate_{DATE}.json"
    prev.write_text('{"previous": true}\n', encoding="utf-8")

    def broken_replace(src, dst):
        raise OSError("synthetic replace failure")

    monkeypatch.setattr(R.os, "replace", broken_replace)
    with pytest.raises(OSError):
        R.run(DATE, tmp_path / "absent.json", SIDECAR, NOW, tmp_path, analyst="off", stdout=io.StringIO())
    assert prev.read_text(encoding="utf-8") == '{"previous": true}\n'
    assert list(tmp_path.glob(".slate_*.tmp")) == []
    monkeypatch.undo()
    res = R.run(DATE, tmp_path / "absent.json", SIDECAR, NOW, tmp_path, analyst="off", stdout=io.StringIO())
    assert res["exit"] == 0 and json.loads(prev.read_text(encoding="utf-8"))["date"] == DATE
    assert list(tmp_path.glob(".slate_*.tmp")) == []


def test_crash_exits_4(tmp_path, monkeypatch, capsys):
    def boom(*a, **kw):
        raise RuntimeError("synthetic crash")

    # [WS5] Patch BOTH dispatch targets: run.py picks the selector by
    # ORACLE_SELECTION_MODE (default directive), so crashing only the legacy
    # one would let the default path slip through and report exit 0.
    monkeypatch.setattr(R.selection, "select_board", boom)
    monkeypatch.setattr(R.directive_select, "select_board", boom)
    monkeypatch.setattr(R, "analyze_all", lambda *a, **kw: [])
    rc = R.main(["--date", DATE, "--inputs", "x.json", "--sidecar", SIDECAR, "--now", NOW,
                 "--out", str(tmp_path)])
    assert rc == 4
    assert "synthetic crash" in capsys.readouterr().err


# ── (f) bannedEventIds ───────────────────────────────────────────────────────
def test_banned_event_is_excluded(golden_run, tmp_path):
    off = golden_run[0]["slate"]
    board = _board(off)
    banned = board[0]["eventId"] if board else off["fixtureReports"][0]["key"]
    p = _inputs(tmp_path, bannedEventIds=[banned], calibrationFactor=0.5)
    res = R.run(DATE, p, SIDECAR, NOW, tmp_path, analyst="off", stdout=io.StringIO())
    assert res["exit"] == 0
    s = res["slate"]
    assert banned not in [r["eventId"] for r in _board(s)]
    assert banned not in [c["key"] for c in s["fixtureReports"]]
    assert res["census"]["banned"] == 1
    assert s["engineMeta"]["inputsHash"] != "none" and len(s["engineMeta"]["inputsHash"]) == 16
    # calibrationFactor is stamped, never multiplied into a stake (owner rule 8)
    assert s["engineMeta"]["calibrationFactor"]["appliedToStakes"] is False
    if "method" in s["engineMeta"]:
        # [2026-10-09 W2] Directive mode: a ban removes a fixture from the §6
        # calibration target set, so p (and hence a Kelly stake) may legitimately
        # move. The owner-rule check is therefore direct: every stake is the
        # display function of the row's OWN p / push / odds, with no factor.
        from tools.oracle_engine.directive_select import display_stake
        evg = _ev_gates(tmp_path)
        for r in _board(s):
            g = evg.get(r["eventId"]) or {}
            p_st = g.get("p") if g.get("p") is not None else r["pShip"]   # §23.11 D1: p_gate
            assert r["stakePct"] == display_stake(p_st, r["pPush"], r["bookOdds"], r["track"],
                                                  bool(r.get("isPivot")), g.get("ev"))
    else:
        stakes = {(r["eventId"], r["marketType"]): r["stakePct"] for r in _board(off)}
        for r in _board(s):
            if (r["eventId"], r["marketType"]) in stakes:
                assert r["stakePct"] == stakes[(r["eventId"], r["marketType"])]


def test_web_gate_blocked_is_stamped(golden_run, tmp_path):
    p = _inputs(tmp_path, webGateBlocked=True, consensusByEvent={"x": {"home": 0.5}})
    res = R.run(DATE, p, SIDECAR, NOW, tmp_path, analyst="off", stdout=io.StringIO())
    assert res["exit"] == 0
    meta = res["slate"]["engineMeta"]
    assert meta["webGateBlocked"] is True
    assert any("webGateBlocked" in w for w in meta["warnings"])


# ── candidates.py units ──────────────────────────────────────────────────────
def test_market_fair_dc_trio_sums_to_two():
    m = {"id": "10", "outcomes": [{"desc": "Home or Draw", "odds": "1.22"}, {"desc": "Home or Away", "odds": "1.34"},
                                  {"desc": "Draw or Away", "odds": "1.83"}]}
    qs = [candidates.market_fair(m, o["desc"])["q"] for o in m["outcomes"]]
    assert abs(sum(qs) - 2.0) < 1e-9
    f = candidates.market_fair(m, "Home or Draw")
    inv = [1 / 1.22, 1 / 1.34, 1 / 1.83]
    assert f["marginSource"] == "dc-trio" and abs(f["margin"] - (sum(inv) / 2 - 1)) < 1e-12


def test_market_fair_two_way_is_power_devig_and_needs_a_partner():
    m = {"id": "11", "outcomes": [{"desc": "Home", "odds": "1.38"}, {"desc": "Away", "odds": "3.10"}]}
    f = candidates.market_fair(m, "Home")
    g = candidates.market_fair(m, "Away")
    assert abs(f["q"] + g["q"] - 1) < 1e-9 and f["q"] > 1 / 1.38 / (1 / 1.38 + 1 / 3.10)
    assert candidates.market_fair({"id": "11", "outcomes": [{"desc": "Home", "odds": "1.38"}]}, "Home") is None


def test_claim_for_directions():
    assert candidates.claim_for("over25", None, 2.5) == {"kind": "goals", "side": "over", "line": 2.5}
    assert candidates.claim_for("over175", None, None)["line"] == 1.75
    assert candidates.claim_for("dc_x2", None, None) == {"kind": "result", "side": "away", "cover": "not_lose"}
    assert candidates.claim_for("ah_home_minus1", None, None)["cover"] == "win"
    assert candidates.claim_for("ah_away_plus05", None, None)["cover"] == "not_lose"
    assert candidates.claim_for("dnb_home", None, None) == {"kind": "result", "side": "home", "cover": "win"}


def test_claim_for_team_total_was_none_and_is_now_a_claim():
    """[2026-10-07 WS3 §3b] This assertion used to live in
    ``test_claim_for_directions`` as ``... is None  # no evidence analogue``.
    That is audit defect A4 verbatim: a team total had no claim, so its tally was
    a hard 0/0, so it could never clear the directive's G5 (c >= 3) and the family
    could never ship however strong the signal was.

    Plan §7.5 governs the change: the retired expectation is PARAMETRISED onto
    ``legacy`` with its original wording and is never deleted, and the directive
    counterpart is a new assertion. Both run.
    """
    # The pre-WS3 expectation, verbatim, under the rollback flag.
    assert claims.claim_for("team_home_over05", None, None, mode="legacy") is None

    # And the directive table, which is the default.
    assert candidates.claim_for("team_home_over05", None, None) == {
        "kind": "team_goals", "team": "home", "side": "over", "line": 0.5, "cover": "win"}


def test_news_for_maps_team_names():
    ev = {"home": "FC Zürich", "away": "Grasshopper"}
    news = {"FC Zürich": [{"category": "injury"}], "grasshopper": [{"category": "lineup"}]}
    out = candidates.news_for(ev, news)
    assert out["home"] == [{"category": "injury"}] and out["away"] == [{"category": "lineup"}]
    assert candidates.news_for(ev, None) == {"home": [], "away": []}


def test_dnb_is_conditional_on_no_push(golden_run):
    """DNB p_model is P(win | no push) with the draw as the push share; the
    legacy pricer returns it with push 0, which the adapter must not ship."""
    events = R.load_sidecar(SIDECAR)
    now = R._parse_now(NOW)
    for ev in events:
        a = legacy.analyze_fixture(ev, now, keep_vetoed=True)
        if not a or a.get("status") != "ANALYZED":
            continue
        out = candidates.build_fixture(ev, a, now=now)
        dnb = [c for c in out["candidates"] if c["market_type"] in ("dnb_home", "dnb_away")]
        if not dnb:
            continue
        h, d, aw = a["model"]["res"]
        for c in dnb:
            assert abs(c["p_push"] - d) < 1e-9
            p = h if c["market_type"] == "dnb_home" else aw
            assert abs(c["p_model"] - p / (h + aw)) < 1e-9
            assert abs(c["ev_ship"] - (1 - d) * (c["p_ship"] * c["odds"] - 1)) < 1e-12
        return
    pytest.skip("no DNB leg priced on the golden day")


def test_keep_vetoed_default_is_legacy_shape():
    events = R.load_sidecar(SIDECAR)
    now = R._parse_now(NOW)
    ev = next(e for e in events if (legacy.analyze_fixture(e, now) or {}).get("status") == "ANALYZED")
    plain = legacy.analyze_fixture(ev, now)
    kept = legacy.analyze_fixture(ev, now, keep_vetoed=True)
    assert "vetoed_entries" not in plain and "model" not in plain
    assert kept["candidates"] == plain["candidates"] and kept["vetoes"] == plain["vetoes"]
    # [2026-10-04 F] push > MAX_PUSH legs ride vetoed_entries (flagged), uncounted
    assert len([e for e in kept["vetoed_entries"] if not e.get("legacyPushSkip")]) == plain["vetoes"]
    assert all(e["gates"] for e in kept["vetoed_entries"])


def test_h2h_recency_uses_the_run_clock_not_the_wall_clock():
    """[P8 review] Both h2h_rates callers (estimate_lambdas, signals.context)
    read datetime.now(): a `--now` replay judged H2H recency at the HOST date.
    The run clock (tz-aware, as run.py passes it) is now threaded through."""
    from datetime import datetime, timezone

    from tools.oracle_engine import oracle_indep_signals as sg

    ev = {"home": "A", "away": "B", "stats": {"h2h": {"matches": [
        {"home_team": "A", "away_team": "B", "home_goals": 1, "away_goals": 0, "date": "2021-01-01"},
        {"home_team": "B", "away_team": "A", "home_goals": 2, "away_goals": 2, "date": "2021-06-01"},
    ]}}}
    then = datetime(2023, 6, 1, tzinfo=timezone.utc)   # both meetings < 3y old
    assert sg.context(ev, now=then)["h2h"]["n_recent"] == 2
    assert sg.context(ev)["h2h"]["n_recent"] == 0      # wall clock (>= 2026): stale


# ── directive audit price trace is against the SIDECAR, not the pick itself ──
def test_audit_price_trace_uses_the_sidecar_price_not_the_pick(tmp_path, monkeypatch):
    from tools.oracle_engine import directive_audit, directive_select
    seen = {}
    real_audit = R.audit_mod.audit_slate

    def spy(slate, **kw):
        seen["catalogue"] = dict(kw.get("catalogue") or {})
        return real_audit(slate, **kw)

    real_run = directive_select.run_method
    tampered = {}

    def run_method_tampered(*a, **kw):
        res = real_run(*a, **kw)
        pk = next(r["pick"] for r in res["records"] if r["pick"])
        pk["odds"] = round(pk["odds"] * 1.4, 3)           # the pick drifts away from the sidecar's price
        tampered.update(eid=pk["eventId"], mt=pk["contract_market_type"], odds=pk["odds"])
        return res

    monkeypatch.setattr(R.audit_mod, "audit_slate", spy)
    monkeypatch.setattr(directive_select, "run_method", run_method_tampered)
    # §17: the interim shrink can leave a day with no pick; a learned w = 1 (cap lifted) guarantees one
    big = directive_select._SHRINK["outcomes_min_n"]
    w1 = {"shrink": {k: {"w": 1.0, "se": 0.01, "n": big} for k in directive_select._SHRINK["classes"]}}
    monkeypatch.setattr(directive_select, "load_method_state", lambda path=None: (w1, None))
    # neutralise the pre-board self-audit so only the slate audit's price trace can catch the drift
    monkeypatch.setattr(directive_audit, "audit_method",
                        lambda r, e, p="normative": dict(checked=0, passed=0, failed=[], slipTrims=[]))
    res = R.run(DATE, tmp_path / "absent.json", SIDECAR, NOW, tmp_path, analyst="off", stdout=io.StringIO())
    assert res["exit"] == 0
    px = seen["catalogue"][(tampered["eid"], tampered["mt"])]
    assert px != tampered["odds"]                              # NOT copied from the pick
    assert res["census"]["audit"]["quarantined"] >= 1          # so the price trace catches the drift


def test_sidecar_book_price_lookup():
    ev = {"odds": {"allMarkets": [{"name": "Over/Under", "specifier": "total=2.5",
                                   "outcomes": [{"desc": "Over 2.5", "odds": "1.90"}]}],
                   "ahLadder": {"-0.5": {"home": 2.1, "away": 1.8}}}}
    ba = lambda n, s, d: dict(market_name=n, specifier=s, selection_desc=d, odds=9.9)  # noqa: E731
    assert R._sidecar_book_price(ev, ba("Over/Under", "total=2.5", "Over 2.5")) == 1.9
    assert R._sidecar_book_price(ev, ba("Handicap", "hcp=-0.5", "Home (-0.5)")) == 2.1
    assert R._sidecar_book_price(ev, ba("Handicap", "hcp=-0.5", "Away (+0.5)")) == 1.8
    assert R._sidecar_book_price(ev, ba("Over/Under", "total=3.5", "Over 3.5")) is None
    assert R._sidecar_book_price(None, ba("x", "", "y")) is None


# ── [2026-10-21 incident] a same-date rewrite must not destroy the delivered artifact ────────
# Measured defect: the delivered 2026-10-21 board was built from the 11:24 method artifact, then
# a later NON-delivering rerun of the same date overwrote method_2026-10-21.json at 16:43 with
# its own NOW, so a verifier reading disk reported disagreement.share 0.983 where the honest
# number was 0.303 (.tmp/analysis/PARITY_2026-10-21.md §2; docs/audits/
# 2026-10-21-evidence-engine.md §6/§15). The rewrite must stay possible but become
# non-destructive: archive the outgoing file, name it in the replacement's `supersedes`.
@pytest.fixture(scope="module")
def method_rewrite(tmp_path_factory):
    """Three runs on ONE date in ONE out dir: the first write, a LATER run at a different NOW
    (the shape of the 16:43 rerun — two hours on, some fixtures have closed, every
    clock-derived number moves), then a rerun of that later one with identical inputs.
    Returns the bytes/doc/archive listing captured after each step."""
    out = tmp_path_factory.mktemp("method_rewrite")
    mpath = out / f"method_{DATE}.json"
    buf = io.StringIO()
    later = (R._parse_now(NOW) + timedelta(hours=2)).astimezone(timezone.utc).isoformat()
    later = later.replace("+00:00", "Z")

    def _run(now: str) -> None:
        res = R.run(DATE, out / "absent_inputs.json", SIDECAR, now, out, analyst="off", stdout=buf)
        assert res["exit"] == 0

    def _archives() -> list[str]:
        adir = out / "archive"
        return sorted(p.name for p in adir.iterdir()) if adir.is_dir() else []

    _run(NOW)
    first = mpath.read_bytes()
    archives_first = _archives()
    _run(later)
    second = mpath.read_bytes()
    archives_second = _archives()
    _run(later)
    third = mpath.read_bytes()
    return {"out": out, "later": later, "first": first, "second": second, "third": third,
            "archives_first": archives_first, "archives_second": archives_second,
            "archives_third": _archives()}


def test_first_method_write_of_a_date_has_no_supersedes(method_rewrite):
    """A date's FIRST artifact is the delivered one: nothing was superseded, so no archive and
    no `supersedes` key (an empty block would be a claim about a file that never existed)."""
    assert "supersedes" not in json.loads(method_rewrite["first"])
    assert method_rewrite["archives_first"] == []


def test_a_differing_same_date_rewrite_archives_the_old_file_and_stamps_the_new_one(method_rewrite):
    """Different content on a second same-date write: the old artifact is archived under the
    OUTGOING file's own NOW (not this run's) and the replacement names it."""
    first = json.loads(method_rewrite["first"])
    second = json.loads(method_rewrite["second"])
    assert second["NOW"] == method_rewrite["later"]           # the later run still wins the path
    body = {k: v for k, v in second.items() if k != "supersedes"}
    assert body != first                                       # on genuinely different content
    sup = second["supersedes"]
    assert set(sup) == {"archivedAs", "archivedNow", "archivedSha256"}
    assert sup["archivedNow"] == first["NOW"]                  # the DELIVERED clock, not ours
    assert re.fullmatch(rf"archive/method_{DATE}_\d{{8}}T\d{{6}}Z\.json", sup["archivedAs"])
    assert method_rewrite["archives_second"] == [f"method_{DATE}_20261002T085700Z.json"]


def test_the_archived_copy_is_byte_identical_to_what_was_replaced(method_rewrite):
    """The archive is the evidence: it must be the exact bytes that were on disk (the sha256 in
    `supersedes` is re-checked here), and the canonical file must really have been replaced."""
    sup = json.loads(method_rewrite["second"])["supersedes"]
    archived = (method_rewrite["out"] / sup["archivedAs"]).read_bytes()
    assert archived == method_rewrite["first"]
    assert hashlib.sha256(archived).hexdigest() == sup["archivedSha256"]
    assert method_rewrite["second"] != method_rewrite["first"]


def test_an_identical_rerun_writes_nothing_and_archives_nothing(method_rewrite):
    """A no-op rerun must stay a no-op: same content (the `supersedes` stamp of an earlier
    archive is not itself "new content") -> no second archive, file untouched."""
    assert method_rewrite["third"] == method_rewrite["second"]
    assert method_rewrite["archives_third"] == method_rewrite["archives_second"]

