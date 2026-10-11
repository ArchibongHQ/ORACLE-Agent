"""Build the small directive-board fixture the renderer tests use.

Source: a full pair (METHOD_VERSION 2026-10-11.1, normative profile) written by the engine and the verifier for the frozen
2026-10-09 sidecar (about 9 MB, so it is not committed):

    python -m tools.oracle_engine run --date 2026-10-09 \
        --sidecar docs/evidence/directive/2026-10-09/sportybet_sidecar_2026-10-09.json.gz \
        --now 2026-10-09T14:25:00Z --out .tmp/r16 --analyst off
    python -m tools.oracle_verify --profile normative --slate .tmp/r16/method_2026-10-09.json \
        --sidecar docs/evidence/directive/2026-10-09/sportybet_sidecar_2026-10-09.json.gz \
        --now 2026-10-09T14:25:00Z --out .tmp/r16/verify_2026-10-09.json

Then:  python packages/runtime/test/fixtures/directive_render/build_fixture.py .tmp/r16

The output keeps real records for a mixed sample of matches (STRONG, SUPPORTED,
pivots, goal-rich, thin, and every NO BET reason). The slips, the slate board,
the census and the verifier verdicts are cut down to the same matches, so the
fixture is consistent with itself: the renderer's self-audit passes on it.
"""
import json
import os
import sys

DATE = "2026-10-09"
HERE = os.path.dirname(os.path.abspath(__file__))


def main(src_dir, out_dir=HERE):
    slate = json.load(open(os.path.join(src_dir, f"slate_{DATE}.json"), encoding="utf-8"))
    method = json.load(open(os.path.join(src_dir, f"method_{DATE}.json"), encoding="utf-8"))
    verify = json.load(open(os.path.join(src_dir, f"verify_{DATE}.json"), encoding="utf-8"))

    recs = method["records"]
    picks = sorted(
        (r for r in recs if r["status"] == "PICK"), key=lambda r: r["pick"]["rank"]["position"]
    )
    keep = []

    def add(rs):
        for r in rs:
            if r["eventId"] not in keep:
                keep.append(r["eventId"])

    add(picks[:6])
    add([r for r in picks if r["pick"]["pivot"]])
    add([r for r in picks if r["pick"]["tier"] == "SUPPORTED"][:3])
    add([r for r in picks if not r["labels"]["senior"]][:2])
    add([r for r in picks if r["labels"]["goal_rich"]][:4])
    by_id = {r["eventId"]: r for r in recs}
    add([by_id[l["eventId"]] for l in method["slips"]["BANKERS"]])
    for reason in (
        "NO_MARKET_PASSES",
        "RESTRICTED_NO_PIVOT",
        "DATA_DISAGREEMENT",
        "INSUFFICIENT_DATA",
        "BETTING_CLOSED",
    ):
        add([r for r in recs if r["status"] == "NO_BET" and r["no_bet"]["reason"] == reason][:3])
    # Keep a Goals-slip leg whose market differs from the board pick, so the cap lookup is covered.
    for leg in method["slips"]["GOALS"]:
        r = by_id[leg["eventId"]]
        if r["status"] == "PICK" and r["pick"]["type_key"] != leg["type_key"]:
            add([r])
            break
    keep_set = set(keep)

    out_recs = []
    for r in recs:
        if r["eventId"] not in keep_set:
            continue
        r = json.loads(json.dumps(r))
        need = {l["type_key"] for k in method["slips"] for l in method["slips"][k] if l["eventId"] == r["eventId"]}
        if r["status"] == "PICK":
            need.add(r["pick"]["type_key"])
        need.add("1X2 Home")
        r["candidates"] = [c for c in r.get("candidates") or [] if c["type_key"] in need]
        out_recs.append(r)

    slips = {k: [l for l in legs if l["eventId"] in keep_set] for k, legs in method["slips"].items()}
    # The 2026-10-11.1 run's own board audit (oracle_engine/audit.py) quarantined 4
    # rows from the slate that the method's ACCA39 list still names. Keep the
    # fixture self-consistent (the renderer's board_is_acca check compares the
    # two): drop from ACCA39 what the slate does not carry. The full run still
    # shows the mismatch; see the report notes.
    on_slate = {r["eventId"] for r in slate["selectedTop39"]}
    slips["ACCA39"] = [l for l in slips["ACCA39"] if l["eventId"] in on_slate]
    n_strong = sum(1 for r in out_recs if r["status"] == "PICK" and r["pick"]["tier"] == "STRONG")
    n_sup = sum(1 for r in out_recs if r["status"] == "PICK" and r["pick"]["tier"] == "SUPPORTED")
    reasons = {}
    for r in out_recs:
        if r["status"] == "NO_BET":
            reasons[r["no_bet"]["reason"]] = reasons.get(r["no_bet"]["reason"], 0) + 1
    census = {
        "events": len(out_recs),
        "BETTING_CLOSED": reasons.get("BETTING_CLOSED", 0),
        "INSUFFICIENT_DATA": reasons.get("INSUFFICIENT_DATA", 0),
        "analysed": sum(1 for r in out_recs if r.get("calibration")),
        "STRONG": n_strong,
        "SUPPORTED": n_sup,
        "NO_BET": sum(reasons.values()),
        "no_bet_reasons": {k: v for k, v in reasons.items() if k not in ("BETTING_CLOSED", "INSUFFICIENT_DATA")},
        "pivots": sum(1 for r in out_recs if r["status"] == "PICK" and r["pick"]["pivot"]),
    }
    method_out = {**method, "records": out_recs, "slips": slips, "census": census}

    acca = {l["eventId"] for l in slips["ACCA39"]}
    rows = [r for r in slate["selectedTop39"] if r["eventId"] in acca]
    keep_keys = (
        "schemaVersion", "engine", "date", "nowUtc", "generatedAt", "analysisVersion",
        "fixturesAnalyzed", "viableCount", "noBet",
    )
    slate_out = {k: slate[k] for k in keep_keys if k in slate}
    meta = json.loads(json.dumps(slate["engineMeta"]))
    meta["census"]["method"] = {"profile": method["profile"], **census}
    meta["census"]["board"] = meta["census"]["money"] = len(rows)
    meta["method"] = {k: method_out[k] for k in ("METHOD_VERSION", "NOW", "profile", "league_mu_group", "calibration", "offsets", "census", "slips")}
    slate_out["engineMeta"] = meta
    slate_out["boardCounts"] = {"ceiling": 39, "selectedRows": len(rows), "moneyRows": len(rows), "supportedRows": 0}
    slate_out["fixtureCount"] = len(rows)
    for k in ("top39", "selectedTop39"):
        slate_out[k] = rows
    slate_out["reserves"] = []

    vpicks = [p for p in verify["picks"] if p["eventId"] in keep_set]
    verify_out = {**verify, "picks": vpicks, "summary": {"total": len(vpicks), "PASS": sum(1 for p in vpicks if p["verdict"] == "PASS"), "DROP": 0, "SAFETY_ONLY": 0}}

    for name, obj in ((f"slate_{DATE}.json", slate_out), (f"method_{DATE}.json", method_out), (f"verify_{DATE}.json", verify_out)):
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as fh:
            json.dump(obj, fh, separators=(",", ":"), ensure_ascii=False)
        print(name, os.path.getsize(os.path.join(out_dir, name)), "bytes")
    print("records", len(out_recs), "picks", n_strong + n_sup, "board rows", len(rows))


if __name__ == "__main__":
    # reference profile (2026-10-09 method):  build_fixture.py .tmp/w6
    # normative profile (2026-10-11.1):        build_fixture.py .tmp/r16 normative
    main(
        sys.argv[1] if len(sys.argv) > 1 else ".tmp/r16",
        os.path.join(HERE, sys.argv[2]) if len(sys.argv) > 2 else HERE,
    )
