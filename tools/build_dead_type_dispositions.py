"""Give every dead contract type a written disposition (plan §1b item 6).

WHY THIS EXISTS. The 2026-10-23 coverage audit found contract types that NO
outcome in a 244,729-outcome slate produced. A dead type is either a word nobody
quotes (harmless vocabulary) or a word the engine cannot see because a market id
has no branch (lost coverage), and from the outside those two look identical. The
plan's criterion is that each one is deleted or justified IN WRITING. This script
produces the writing.

THE FOUR CAUSES, and why they are worth distinguishing:

``superseded``    another type now carries the same claim (the ``shots_*``
                  4.5-13.5 block after the 2026-10-24 SOT split);
``id_unmapped``   SportyBet DOES quote the market, the mapping has no branch for
                  its id -- RECOVERABLE coverage, and the count that matters;
``line_excluded`` the id is mapped, the line set refuses lines the feed prices --
                  also recoverable, and a deliberate refusal that should be
                  widened or kept on purpose, not by accident;
``feed_absent``   this slate never quoted it: no evidence either way, keep.

``disposition`` is a RECOMMENDATION (``delete`` / ``keep`` / ``map`` / ``widen``).
Nothing here edits ``contract/market_types.json`` -- that file is generated from
TypeScript and its own note forbids hand edits, so deletion is a decision for the
side that owns the vocabulary.

USAGE (regeneration needs the walk, which is gitignored)::

    python tools/build_dead_type_dispositions.py \\
        --census .tmp/market_census_2026-10-23_postfix.json \\
        --out tools/oracle_engine/dead_type_dispositions.json
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CAUSES = ("superseded", "id_unmapped", "line_excluded", "feed_absent", "other_engine")
DISPOSITIONS = ("delete", "keep", "map", "widen")

#: family prefix -> the rule that explains its dead members. The ``ids`` are the
#: SportyBet ids the family belongs to, and the ``evidence`` numbers are measured
#: from the pinned 2026-10-23 walk, never estimated.
RULES: dict[str, dict[str, Any]] = {
    "sfpt": {
        "cause": "other_engine",
        "disposition": "keep",
        "ids": ["hfpts"],
        "evidence": ("sfpt_* words are produced by tools/hfpts_selection_engine.py (the "
                     "HFPTS engine), not by market_map.py or the SportyBet census this "
                     "walk folds, so the census can never name them. Registered for "
                     "contract validation (PR 5), not retired."),
    },
    "shots": {
        "cause": "superseded",
        "disposition": "delete",
        "ids": ["900393"],
        "evidence": ("id 900393 (Shots on TARGET) now maps to sot_* at the same "
                     "lines 3.5-13.5; the shots_* 4.5-13.5 block kept for the "
                     "TypeScript exhaustive Records is emitted by nothing. "
                     "Measured: named sot_* 22, named shots_* 24 (all >= 19.5)."),
    },
    "ah_home": {
        "cause": "feed_absent",
        "disposition": "keep",
        "ids": ["16"],
        "evidence": ("id 16 quotes 1,146 instances and its ONLY refused specifier "
                     "is hcp=+-3.5 (20 outcomes); no quarter-line quote appears in "
                     "the slate, so these words cost nothing."),
    },
    "ah_away": {
        "cause": "feed_absent",
        "disposition": "keep",
        "ids": ["16"],
        "evidence": "as ah_home: id 16's only refused specifier is hcp=+-3.5.",
    },
    "corners_home": {
        "cause": "id_unmapped",
        "disposition": "map",
        "ids": ["900300"],
        "evidence": ("id 900300 'Home Team Total Corners' carries 170 instances / "
                     "340 outcomes, every one unmapped by market_map -- the largest "
                     "recoverable hole behind this family."),
    },
    "corners_away": {
        "cause": "id_unmapped",
        "disposition": "map",
        "ids": ["900301"],
        "evidence": ("id 900301 'Away Team Total Corners' carries 165 instances / "
                     "330 outcomes, every one unmapped by market_map."),
    },
    "cards_under": {
        "cause": "feed_absent",
        "disposition": "keep",
        "ids": ["800063", "800064", "800065"],
        "evidence": ("the card books are one-sided N+ ladders: 800063 quotes "
                     "2+..10+, 800064 1+..6+, 800065 1+..7+, and not one 'Under' "
                     "outcome exists in the slate. Also the reason no card ladder "
                     "has a two-way anchor (see market_ladder.ladder_levels)."),
    },
    "corners_over": {
        "cause": "line_excluded",
        "disposition": "widen",
        "ids": ["166"],
        "evidence": ("_CORNER_LINES admits 7.5-11.5 while id 166 quotes 6.5 "
                     "(6 outcomes) and 12.5 (16 outcomes): deliberate refusals, "
                     "recoverable if the line set is widened. 5.5 is not quoted."),
    },
    "corners_under": {
        "cause": "line_excluded",
        "disposition": "widen",
        "ids": ["166"],
        "evidence": "as corners_over: 6.5 and 12.5 are quoted and refused.",
    },
    "gb_home": {
        "cause": "line_excluded",
        "disposition": "keep",
        "ids": ["450002"],
        "evidence": ("id 450002 'Goal Bounds - Home' carries 287 instances / 1,722 "
                     "unmapped outcomes; the gb_ family is refused wholesale as "
                     "'goal_bounds', so its dead members cost nothing until that "
                     "claim exists."),
    },
    "gb_away": {
        "cause": "line_excluded",
        "disposition": "keep",
        "ids": ["450003"],
        "evidence": "as gb_home: id 450003 carries 287 instances / 1,722 unmapped.",
    },
    "team_home": {
        "cause": "line_excluded",
        "disposition": "widen",
        "ids": ["19"],
        "evidence": ("_TEAM_LINES is (0.5, 1.5) while id 19 quotes total=2.5 "
                     "(394 outcomes), 3.5 (132), 4.5 (46) and 5.5 (2) -- 574 "
                     "outcomes refused by a line set, not by the feed."),
    },
    "team_away": {
        "cause": "line_excluded",
        "disposition": "widen",
        "ids": ["20"],
        "evidence": ("id 20 quotes total=2.5 (368 outcomes), 3.5 (94) and 4.5 (12) "
                     "-- 474 outcomes refused by _TEAM_LINES, not by the feed."),
    },
    "over": {
        "cause": "feed_absent",
        "disposition": "keep",
        "ids": ["18"],
        "evidence": ("the quarter lines 1.75/2.25/2.75/3.25 have no quote on id 18 "
                     "in this slate: its refused specifiers are 5.5, 5, 6, 6.5 only."),
    },
    "under": {
        "cause": "feed_absent",
        "disposition": "keep",
        "ids": ["18"],
        "evidence": "as over: id 18 quotes no quarter line in this slate.",
    },
    "sh": {
        "cause": "feed_absent",
        "disposition": "keep",
        "ids": ["90"],
        "evidence": ("sh_draw would need a 2nd-half 1X2; id 90 quotes Over/Under "
                     "only, so no draw outcome exists to name."),
    },
}


def family_of(market_type: str) -> str:
    """The rule family a type belongs to, longest prefix wins.

    Two prefix shapes are legal: a family separator (``team_home_over25``) and a
    derived-view spelling with a digit straight after the family word
    (``over175``, ``under325``), because those types are the typed views of the
    generic totals market.
    """
    best = ""
    for fam in RULES:
        tail = market_type[len(fam):]
        hit = (market_type == fam or market_type.startswith(fam + "_")
               or (market_type.startswith(fam) and tail[:1].isdigit()))
        if hit and len(fam) > len(best):
            best = fam
    return best


def disposition_for(market_type: str) -> dict[str, Any]:
    """One dead type -> its written disposition, or a hard stop."""
    fam = family_of(market_type)
    if not fam:
        raise SystemExit(f"no rule for dead type {market_type!r}: add one to RULES "
                         "rather than letting a type disappear unexamined")
    rule = RULES[fam]
    return {"type": market_type, "family": fam, "cause": rule["cause"],
            "disposition": rule["disposition"], "ids": rule["ids"],
            "evidence": rule["evidence"]}


def build(census: dict[str, Any]) -> dict[str, Any]:
    """Fold a census document into the disposition artefact."""
    dead = sorted(census["gates"]["dead"])
    entries = [disposition_for(t) for t in dead]
    by_cause = Counter(e["cause"] for e in entries)
    by_disp = Counter(e["disposition"] for e in entries)
    recoverable = [e for e in entries
                   if e["cause"] in ("id_unmapped", "line_excluded")
                   and e["disposition"] in ("map", "widen")]
    return {
        "note": ("Generated by tools/build_dead_type_dispositions.py from the "
                 "2026-10-23 post-fix walk. Do not hand-edit. Each entry is a "
                 "RECOMMENDATION: contract/market_types.json is generated from "
                 "TypeScript and is not edited here."),
        "date": census.get("date"),
        "contractTypes": len(census["gates"]["dead"]) + len(census["gates"]["named"]),
        "count": len(entries),
        "recoverableCount": len(recoverable),
        "byCause": dict(sorted(by_cause.items())),
        "byDisposition": dict(sorted(by_disp.items())),
        "dispositions": entries,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--census", required=True,
                   help="post-fix census JSON to read gates.dead from")
    p.add_argument("--out", default="tools/oracle_engine/dead_type_dispositions.json")
    a = p.parse_args(argv)
    doc = build(json.loads(Path(a.census).read_text(encoding="utf-8")))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {out} -- {doc['count']} dead types, "
          f"{doc['recoverableCount']} recoverable, by cause {doc['byCause']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
