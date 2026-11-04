"""[intel §7 Phase 3 + Phase 4] The two acceptances that were marked done without numbers.

WHY THIS EXISTS
---------------
Phase 3's acceptance is "≤2 picks change on a 39-board"; Phase 4's is "on the last 10
archived slates, (a) every excluded candidate has a named killerRow with a source, (b) no
fixture loses its only candidate without a NO BET reason, (c) the board still satisfies
every invariant in docs/PIPELINE_MAP.md §3b". Both are MEASUREMENTS. Both were recorded as
done in ``PHASE_STATUS.md`` on the strength of the code paths alone, which is the same
class of claim "shipped inert" was.

WHAT IT DOES NOT DO
-------------------
It does not flip anything. ``contract/method_params.json`` is never written: the flags are
shadowed by replacing ``directive_select._P`` in-process around each run, and the shipped
contract is restored before the script returns. No network, no panel call, no LLM.

DATA HONESTY — read this before quoting a number out of the output
------------------------------------------------------------------
Each slice is run under five variants, and the evidence file names which is which:

  shipped       flags as committed (intel off). The baseline everything is compared to.
  partial       intel on, gate on, rank tiebreak, with blocks built by the REAL intake
                and no panel. Every block is therefore `partial`, which is exactly what
                an owner flipping the switches tomorrow morning would meet: §4.5 row 6,
                nothing happens. The measured delta MUST be zero; if it is not, a consumer
                is acting on evidence it was told to ignore.
  rank          intel on, rank=tiebreak, gate off — Phase 3 in isolation.
  gate          intel on, gate=on, rank off — Phase 4 in isolation.
  both          both switches, for the interaction.

``rank``/``gate``/``both`` run on SYNTHETIC COMPLETE blocks: complete blocks are
unreachable without a paid panel (completeness needs ≥10 sources), and the whole point of
these phases is what the engine does when the evidence is there. The blocks are built
deterministically from each fixture's own candidate ids — never from a fixture's prospects
— so the numbers measure the MECHANISM, not any team. The evidence files carry
``dataKind: "synthetic-complete"`` on those blocks so no reader can mistake one for a
measurement about a real fixture.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tools.fixture_intel import agent as FA
from tools.fixture_intel import merge as MG
from tools.oracle_engine import directive_select as D
from tools.oracle_engine import intel_contract as IC

REPO = Path(__file__).resolve().parents[2]
EVIDENCE = REPO / "docs" / "evidence" / "fixture_intel"
SLICE_N = 45                    # enough to fill a 39-board, small enough to run 5× per slate
CEILING = 39

SIDECARS = (
    ("2026-10-26", REPO / ".tmp" / "fixtures" / "sportybet_today.json"),
    ("2026-10-23", REPO / ".tmp" / "fixtures" / "sportybet_2026-10-23.json"),
    ("2026-10-04", REPO / ".tmp" / "fixtures" / "sportybet_2026-10-04.golden.json"),
    ("2026-10-03", REPO / ".tmp" / "fixtures" / "sportybet_2026-10-03.golden.json"),
)

VARIANTS = {
    "shipped": {"enabled": False, "gate": "off", "rank": "off"},
    "partial": {"enabled": True, "gate": "on", "rank": "tiebreak"},
    "rank": {"enabled": True, "gate": "off", "rank": "tiebreak"},
    "gate": {"enabled": True, "gate": "on", "rank": "off"},
    "both": {"enabled": True, "gate": "on", "rank": "tiebreak"},
}


def _now(date: str) -> datetime:
    """06:00Z on the slate's date: before every evening kickoff in these sidecars."""
    y, m, d = (int(p) for p in date.split("-"))
    return datetime(y, m, d, 6, 0, tzinfo=timezone.utc)


def _slice(date: str, path: Path) -> tuple[list[dict], dict]:
    """The richest ``SLICE_N`` fixtures, by ``marketCount`` desc then ``eventId`` asc.

    Same rule as Phase 0's `_slice_ids`: computable from the sidecar alone, no clock, so
    the same slice is chosen on every machine and two runs are comparable.
    """
    doc = json.loads(path.read_text(encoding="utf-8"))
    events = doc.get("events") if isinstance(doc.get("events"), list) else []
    ranked = sorted(events, key=lambda ev: (-int(ev.get("marketCount") or 0), str(ev.get("eventId"))))
    picked = [json.loads(json.dumps(ev)) for ev in ranked[:SLICE_N]]
    meta = {"sidecar": path.name, "sidecarSha256": _sha256(path), "eventsInSidecar": len(events),
            "sliceN": len(picked), "sliceRule": "marketCount desc, eventId asc"}
    return picked, meta


def _sha256(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _real_blocks(date: str, events: list[dict]) -> dict[str, dict]:
    """The intake's own blocks for these events, with the panel off and no file written.

    `merge_intel` is stubbed to capture the blocks instead of touching the sidecar: the
    real sidecar is this session's live input and a measurement must not edit it.
    """
    captured: dict[str, Any] = {}
    original = MG.merge_intel
    MG.merge_intel = lambda _path, blocks: (captured.setdefault("blocks", blocks),
                                            {"ok": True, "changed": 0})[1]
    slice_path = REPO / ".tmp" / "measure_slice.json"
    try:
        slice_path.write_text(json.dumps({"date": date, "events": events}), encoding="utf-8")
        # `audit_dir` is redirected: the default appends to
        # `docs/evidence/fixture_intel/audit_<date>.jsonl`, and a measurement must not
        # write into the tracked evidence directory.
        FA.run_date(date, sidecar=slice_path, no_llm=True, now=_now(date).isoformat(),
                    audit_dir=REPO / ".tmp" / "measure_audit")
    finally:
        MG.merge_intel = original
        slice_path.unlink(missing_ok=True)
    return captured.get("blocks") or {}


_SYNTH_ROWS = {0: (72.0, False), 1: (38.0, False), 2: (40.0, True)}


def _synthetic_blocks(date: str, records: list[dict], now: datetime) -> dict[str, dict]:
    """Complete blocks built from each record's own market ids — labelled in the output.

    Which §4.5 row a fixture exercises is decided by a SHA-256 bucket of its own
    ``eventId``, so the assignment is deterministic, reproducible and unrelated to any
    fixture's prospects:

      bucket 0 → the pick's market at support 72, not contradicted  → row 2 (KEEP)
      bucket 1 → the pick's market at support 38, not contradicted  → row 3 (DOWNGRADE)
      bucket 2 → the pick's market contradicted at support 40, with one alternative at
                 85 → row 4 (SWITCH) when the alternative clears +switch_delta, else
                 row 5 (VETO)

    A second alternative at support 85 is added in buckets 0/1 as well, so the
    top-supported market is usually NOT the pick — which is what makes the I7 price
    comparison measurable rather than a tautology.
    """
    blocks: dict[str, dict] = {}
    stamp = now.isoformat().replace("+00:00", "Z")
    for rec in records:
        fid = str(rec.get("eventId"))
        pick_mid = str((rec.get("pick") or {}).get("market_id") or "")
        ids = sorted({str(c.get("market_id")) for c in rec.get("candidates") or []
                      if c.get("market_id")})
        if not ids:
            continue
        others = [m for m in ids if m != pick_mid]
        bucket = int(_sha256_text(fid)[:8], 16) % 3
        alignment: dict[str, dict] = {}

        def put(mid: str, support: float, contradicted: bool) -> None:
            if not mid:
                return
            alignment[mid] = {"agree": 6, "contradict": 1 if contradicted else 0, "neutral": 4,
                              "killerRows": ["synthetic.killer"] if contradicted else [],
                              "support": support, "contradicted": contradicted,
                              "status": "complete"}

        support, contradicted = _SYNTH_ROWS[bucket]
        put(pick_mid, support, contradicted)
        # Prefer legs the engine itself would consider bookable, so row 4 (SWITCH) can
        # actually land: an alternative `is_eligible` refuses makes the rule fall through
        # to row 5 (VETO), which is what the first version of this harness produced.
        def _bookable(mid: str) -> bool:
            for c in rec.get("candidates") or []:
                if str(c.get("market_id")) != mid:
                    continue
                try:
                    return bool(D.is_eligible(c, rec))
                except (KeyError, TypeError):
                    return False
            return False

        bookable = [m for m in others if _bookable(m)]
        for alt in (bookable or others)[:2]:
            put(alt, 85.0, False)
        if not alignment:
            continue
        block = {
            "version": 1, "status": "complete", "generatedAtUtc": stamp, "sourceDateUtc": stamp,
            "ttlMinutes": 360,
            "matrix": {"coverageN": 17, "venueSplit": True, "rows": [], "missing": []},
            "sources": [{"id": "synthetic", "name": "synthetic (measurement only)", "lang": "ru",
                         "kind": "prediction", "url": "https://example.invalid/",
                         "weight": 1.0, "independenceGroup": "synthetic",
                         "claims": [{"market": next(iter(alignment)), "side": "for",
                                     "quote": "synthetic"}]}],
            "alignment": alignment, "blocked": [],
            "coverageLine": "intel synthetic: measurement block, not evidence about a fixture",
        }
        errors, _warnings = IC.validate_intel(dict(block))
        if errors:
            raise SystemExit(f"synthetic block for {fid} invalid: {errors[:3]}")
        blocks[fid] = block
    return blocks


def _sha256_text(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _run(date: str, events: list[dict], blocks: dict[str, dict], flags: dict) -> dict:
    """One ``run_method`` pass with the flags shadowed and every event carrying its block."""
    saved = D._P
    D._P = {**saved, "intel": {**flags, "support_min": 60, "switch_delta": 10}}
    try:
        evs = [json.loads(json.dumps(ev)) for ev in events]
        for ev in evs:
            block = blocks.get(str(ev.get("eventId")))
            if block is not None:
                ev["intel"] = json.loads(json.dumps(block))
        res = D.run_method(evs, _now(date), date=date)
        # A slice can produce no slips at all (every fixture closed or refused), and
        # `select_board` assumes `slips` is a dict. That is a measurement fact, not a
        # crash, so the empty board is stated rather than raised.
        board = (D.select_board(res) if isinstance(res.get("slips"), dict)
                 else {"rows": [], "supported": [], "no_bet": [], "dropped": [], "census": {}})
    finally:
        D._P = saved
    return {"res": res, "board": board}


def _pick_map(records: list[dict]) -> dict[str, str]:
    """eventId → the market the fixture shipped (or "" for NO BET)."""
    return {str(r.get("eventId")): str((r.get("pick") or {}).get("market_id") or "")
            for r in records}


def _board_rows(board: dict) -> list[tuple[str, str]]:
    return [(str(r.get("fixture_id")), str(r.get("label"))) for r in board.get("rows") or []]


# ── Phase 4's three acceptance checks, on one shadow-gate board ──────────────
def _gate_audit(out: dict) -> dict:
    """(a) named killerRow with a source, (b) NO BET coverage, (c) §3b invariants."""
    recs = out["res"].get("records") or []
    board = out["board"]
    rows = _board_rows(board)
    excluded_no_killer: list[str] = []
    excluded = 0
    for rec in recs:
        alignment = ((rec.get("intel") or {}).get("alignment") or {})
        for cand in rec.get("candidates") or []:
            if not cand.get("intelExcluded"):
                continue
            excluded += 1
            entry = alignment.get(str(cand.get("market_id"))) or {}
            if not [k for k in (entry.get("killerRows") or []) if str(k).strip()]:
                excluded_no_killer.append(f"{rec.get('eventId')}:{cand.get('market_id')}")
    no_reason = [str(r.get("eventId")) for r in recs
                 if r.get("status") == "NO_BET" and not (r.get("no_bet") or {}).get("reason")]
    labels = [lab for _fx, lab in rows]
    twins = sorted({lab for lab in labels if lab.startswith("Under")}
                   & {lab.replace("Under", "Over") for lab in labels if lab.startswith("Over")})
    fixtures = [fx for fx, _lab in rows]
    return {
        "excludedCandidates": excluded,
        "excludedWithoutKillerRow": excluded_no_killer,
        "noBetWithoutReason": no_reason,
        "boardRows": len(rows),
        "boardUnderCeiling": len(rows) <= CEILING,
        "oneLegPerFixture": len(fixtures) == len(set(fixtures)),
        "overUnderTwins": twins,
        "supportedRows": len(board.get("supported") or []),
        "noBetFixtures": len(board.get("no_bet") or []),
    }


def measure(date: str, path: Path) -> dict:
    """Every variant on one slate, plus the checks each phase's acceptance asks for."""
    events, meta = _slice(date, path)
    shipped = _run(date, events, {}, VARIANTS["shipped"])
    records = shipped["res"].get("records") or []
    real = _real_blocks(date, events)
    synth = _synthetic_blocks(date, records, _now(date))
    base_picks = _pick_map(records)
    base_rows = _board_rows(shipped["board"])
    out: dict[str, Any] = {
        "date": date, **meta,
        "blocks": {"realIntake": len(real), "realIntakeStatus": _status_counts(real),
                   "synthetic": len(synth)},
        "shipped": {"boardRows": len(base_rows), "picks": sum(1 for v in base_picks.values() if v),
                    "noBet": len(shipped["board"].get("no_bet") or [])},
        "tieFixtures": _tie_fixtures(records),
    }
    variants: dict[str, Any] = {}
    for name in ("partial", "rank", "gate", "both"):
        blocks = real if name == "partial" else synth
        run = _run(date, events, blocks, VARIANTS[name])
        picks = _pick_map(run["res"].get("records") or [])
        changed = sorted(fx for fx in set(base_picks) | set(picks)
                         if base_picks.get(fx, "") != picks.get(fx, ""))
        rows = _board_rows(run["board"])
        variants[name] = {
            "picksChanged": len(changed),
            "picksChangedFixtures": changed[:12],
            "boardRows": len(rows),
            "boardMembershipChanged": len(set(rows) ^ set(base_rows)),
            "verdicts": _verdict_counts(run["res"].get("records") or []),
            "recordsCarryingVerdict": sum(1 for r in run["res"].get("records") or []
                                          if r.get("intelVerdict")),
        }
        if name in ("gate", "both", "partial"):
            variants[name]["gateAudit"] = _gate_audit(run)
    out["variants"] = variants
    return out


def _status_counts(blocks: dict[str, dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for b in blocks.values():
        out[str(b.get("status"))] = out.get(str(b.get("status")), 0) + 1
    return dict(sorted(out.items()))


def _verdict_counts(records: list[dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in records:
        key = r.get("intelVerdict")
        if key:
            out[str(key)] = out.get(str(key), 0) + 1
    return dict(sorted(out.items()))


def _tie_fixtures(records: list[dict]) -> int:
    """Fixtures where two selectable candidates share an identical pre-intel ``k_f`` key.

    This is the ONLY place a tie-break can act. Reporting it stops "0 picks changed" from
    being read as "the tie-break is safe" when the slate simply contained no tie.
    """
    cfg = D._profile_cfg("normative")
    saved = D._P
    D._P = {**saved, "intel": {"enabled": False, "gate": "off", "rank": "off"}}
    try:
        n = 0
        for rec in records:
            keys = []
            for c in rec.get("candidates") or []:
                if not c.get("selectable"):
                    continue
                try:
                    keys.append(D.k_f(rec, c, cfg))
                except (KeyError, TypeError):
                    continue
            if len(keys) != len(set(keys)):
                n += 1
        return n
    finally:
        D._P = saved


def _phase3_doc(slates: list[dict]) -> dict:
    done = [s for s in slates if "skipped" not in s]
    return {
        "generatedBy": "tools/oracle_engine/measure_intel_shadow.py",
        "command": "python -m tools.oracle_engine.measure_intel_shadow",
        "kind": "shadow measurement; no flag flipped (directive_select._P shadowed in-process)",
        "acceptance": {"metric": "picks changed by intel.rank='tiebreak' with gate off",
                       "threshold": 2, "board": "39-board"},
        "slates": [{"date": s["date"], "sidecar": s["sidecar"], "sidecarSha256": s["sidecarSha256"],
                    "sliceN": s["sliceN"], "boardRows": s["shipped"]["boardRows"],
                    "picks": s["shipped"]["picks"], "fixturesWithKeyTies": s["tieFixtures"],
                    "rank": s["variants"]["rank"], "both": s["variants"]["both"],
                    "dataKind": "synthetic-complete"} for s in done],
        "totals": {
            "slatesMeasured": len(done),
            "picksChangedByRank": sum(s["variants"]["rank"]["picksChanged"] for s in done),
            "maxPicksChangedOnOneSlate": max((s["variants"]["rank"]["picksChanged"] for s in done),
                                             default=None),
            "fixturesWithKeyTies": sum(s["tieFixtures"] for s in done),
            "acceptanceMet": (all(s["variants"]["rank"]["picksChanged"] <= 2 for s in done)
                              if done else None),
        },
        "skipped": [s for s in slates if "skipped" in s],
    }


def _phase4_doc(slates: list[dict]) -> dict:
    done = [s for s in slates if "skipped" not in s]
    audits = [s["variants"]["gate"]["gateAudit"] for s in done]
    return {
        "generatedBy": "tools/oracle_engine/measure_intel_shadow.py",
        "command": "python -m tools.oracle_engine.measure_intel_shadow",
        "kind": "shadow measurement with intel.gate shadowed to 'on'; no flag flipped",
        "acceptance": {
            "(a)": "every excluded candidate carries a named killerRow (a source) — "
                   "excludedWithoutKillerRow must be empty",
            "(b)": "no fixture loses its only candidate without a NO BET reason",
            "(c)": "§3b holds: ≤39 rows, one leg per fixture, no Over+Under twin",
        },
        "slates": [{"date": s["date"], "sidecar": s["sidecar"], "sliceN": s["sliceN"],
                    "gateAudit": s["variants"]["gate"]["gateAudit"],
                    "partialInertness": {
                        "picksChanged": s["variants"]["partial"]["picksChanged"],
                        "boardMembershipChanged": s["variants"]["partial"]["boardMembershipChanged"],
                        "realBlockStatus": s["blocks"]["realIntakeStatus"]},
                    "dataKind": "gate audit on synthetic-complete; inertness on real-intake partial"}
                   for s in done],
        "totals": {
            "slatesMeasured": len(done),
            "excludedCandidates": sum(a["excludedCandidates"] for a in audits),
            "excludedWithoutKillerRow": sum(len(a["excludedWithoutKillerRow"]) for a in audits),
            "noBetWithoutReason": sum(len(a["noBetWithoutReason"]) for a in audits),
            "invariantsHeld": (all(a["boardUnderCeiling"] and a["oneLegPerFixture"]
                                   and not a["overUnderTwins"] for a in audits)
                               if audits else None),
            "partialBlocksChangedAPick": sum(s["variants"]["partial"]["picksChanged"]
                                             for s in done),
        },
        "archivedSlatesAvailable": {
            "count": len(list((REPO / ".tmp" / "oracle_engine").glob("method_*.json"))),
            "whyNotUsed": "the archived method_*.json are DELIVERED slates, produced with "
                          "intel off, so they contain no intel exclusion to audit; the (a)/(b) "
                          "checks need a gate-on run, which needs that slate's sidecar. Four "
                          "sidecars with dated events exist, so N=4 here — fewer than the 10 "
                          "the plan's acceptance names, and said so rather than substituted.",
        },
        "skipped": [s for s in slates if "skipped" in s],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Shadow-measure Phase 3 and Phase 4 (no flag flip).")
    ap.add_argument("--out-dir", default=str(EVIDENCE))
    args = ap.parse_args(argv)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    slates: list[dict] = []
    for date, path in SIDECARS:
        if not path.is_file():
            slates.append({"date": date, "skipped": f"sidecar missing: {path.name}"})
            continue
        slate = measure(date, path)
        slates.append(slate)
        print(f"{date}: rows={slate['shipped']['boardRows']} ties={slate['tieFixtures']} "
              f"rankD={slate['variants']['rank']['picksChanged']} "
              f"gateD={slate['variants']['gate']['picksChanged']} "
              f"partialD={slate['variants']['partial']['picksChanged']} "
              f"verdicts={slate['variants']['both']['verdicts']}")

    p3 = _phase3_doc(slates)
    p4 = _phase4_doc(slates)
    (out_dir / "phase3.json").write_text(json.dumps(p3, indent=1, sort_keys=True) + "\n",
                                         encoding="utf-8")
    (out_dir / "phase4.json").write_text(json.dumps(p4, indent=1, sort_keys=True) + "\n",
                                         encoding="utf-8")
    print(f"wrote {out_dir / 'phase3.json'} + {out_dir / 'phase4.json'}")
    print("phase3 totals:", json.dumps(p3["totals"], sort_keys=True))
    print("phase4 totals:", json.dumps(p4["totals"], sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
