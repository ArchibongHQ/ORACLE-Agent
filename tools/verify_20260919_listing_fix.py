#!/usr/bin/env python3
"""One-off live verification: did the listing fix recover the 2026-09-19 slate?

Compares the newly-fetched browserless listing (.tmp/fixtures/
_live_http_listing_20260919.json) against the pre-fix sidecar (the committed
.tmp/fixtures/sportybet_today.json.pre_fix_backup, 50 events) for the exact
fixtures the operator reported as missing.

IMPORTANT nuance this script exists to encode: `pcUpcomingEvents` (the
todayGames=true&timeline=1.4 sweep) returns only UPCOMING events, so a fixture
whose kickoff has already passed is legitimately absent from a late-day re-run.
That is not a listing regression — the production run happens at 09:30 WAT,
~9h before most kickoffs. So a fixture is only counted as a FAILURE when it is
absent from the live listing AND its kickoff is still in the future.

Not a unit test — an evidence report for the incident write-up.
"""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The named fixtures from the 2026-09-19 report ("NOT ON TODAY'S SIDECAR
# SLATE"). The full report listed 36; these are the headline ones.
ISSUE = [
    "Atletico Mineiro|Chapecoense", "Charleroi|Cercle Brugge",
    "Odense|Midtjylland", "Chelsea U21|Fulham U21",
    "Maccabi Netanya|Maccabi Tel Aviv", "CFR Cluj|Botosani",
    "Craiova|FCSB", "Radnik Surdulica|Partizan", "Luzern|Grasshopper",
    "Young Boys|Servette", "Sion|Zurich", "TNS|Llandudno",
    "ES Setif|CS Constantine", "River Plate|Huracan",
    "KAS Eupen|RFC Liege", "Gimnasia Mendoza|Riestra",
    "Corum FK|Alanyaspor", "Trabzonspor|Galatasaray",
]

# Distinctive match tokens per fixture, because the operator's report name and
# SportyBet's own team name differ for several of these (TNS = "The New Saints
# FC", Riestra = "Deportivo Riestra AFBC", Chapecoense = "Chapecoense AF",
# Corum = "Çorum" …). Tokens are chosen to be unique to the fixture within
# today's card; each is checked against the normalised home||away string.
ALIASES: dict[str, tuple[str, str]] = {
    "Atletico Mineiro|Chapecoense": ("atleticomineiro", "chapecoense"),
    "TNS|Llandudno": ("thenewsaints", "llandudno"),
    "Gimnasia Mendoza|Riestra": ("mendoza", "riestra"),
    "Corum FK|Alanyaspor": ("orum", "alanyaspor"),
    "CFR Cluj|Botosani": ("cluj", "botosani"),
    "Chelsea U21|Fulham U21": ("chelseau21", "fulhamu21"),
    "Craiova|FCSB": ("craiova", "fcsb"),
    "KAS Eupen|RFC Liege": ("eupen", "liege"),
    "ES Setif|CS Constantine": ("setif", "constantine"),
}

# Kickoff (UTC) per fixture from the cross-source report (.tmp/fixtures/today.txt
# + SportyBet's own listing) — used ONLY to decide whether an absent fixture is
# legitimately filtered as in-play, so it never has to come from the sources
# being compared.
KICKOFFS: dict[str, str] = {
    "Atletico Mineiro|Chapecoense": "2026-09-19T19:00:00Z",
    "Charleroi|Cercle Brugge": "2026-09-19T16:15:00Z",
    "Odense|Midtjylland": "2026-09-19T16:00:00Z",
    "Chelsea U21|Fulham U21": "2026-09-19T14:00:00Z",
    "Maccabi Netanya|Maccabi Tel Aviv": "2026-09-19T17:00:00Z",
    "CFR Cluj|Botosani": "2026-09-19T14:30:00Z",
    "Craiova|FCSB": "2026-09-19T17:30:00Z",
    "Radnik Surdulica|Partizan": "2026-09-19T17:00:00Z",
    "Luzern|Grasshopper": "2026-09-19T16:00:00Z",
    "Young Boys|Servette": "2026-09-19T16:00:00Z",
    "Sion|Zurich": "2026-09-19T16:00:00Z",
    "TNS|Llandudno": "2026-09-19T16:30:00Z",
    "ES Setif|CS Constantine": "2026-09-19T18:00:00Z",
    "River Plate|Huracan": "2026-09-19T22:00:00Z",
    "KAS Eupen|RFC Liege": "2026-09-19T18:00:00Z",
    "Gimnasia Mendoza|Riestra": "2026-09-19T17:30:00Z",
    "Corum FK|Alanyaspor": "2026-09-19T14:00:00Z",
    "Trabzonspor|Galatasaray": "2026-09-19T17:00:00Z",
}


def norm(s: str) -> str:
    return re.sub(r"[^a-z]", "", s.lower())


def key_of(rec: dict) -> str:
    return norm(str(rec.get("home", "")) + "|" + str(rec.get("away", "")))


def tokens_for(fixture: str) -> tuple[str, str]:
    return ALIASES.get(fixture, tuple(norm(p) for p in fixture.split("|")))


def find(fixture: str, keys, source: list) -> dict | None:
    t1, t2 = tokens_for(fixture)
    for k, rec in zip(keys, source):
        if t1 in k and t2 in k:
            return rec
    return None


def kickoff_of(fixture: str, rec: dict | None) -> datetime | None:
    raw = (rec or {}).get("kickoff_utc") or KICKOFFS.get(fixture)
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None


def main() -> int:
    live = json.loads(
        (ROOT / ".tmp" / "fixtures" / "_live_http_listing_20260919.json")
        .read_text(encoding="utf-8"))
    backup = ROOT / ".tmp" / "fixtures" / "sportybet_today.json.pre_fix_backup"
    old = json.loads(backup.read_text(encoding="utf-8"))["events"]

    live_keys = [key_of(r) for r in live]
    old_keys = [key_of(r) for r in old]
    now = datetime.now(timezone.utc)

    print(f"now (UTC)       : {now.strftime('%Y-%m-%dT%H:%M:%SZ')}")
    print(f"pre-fix sidecar : {len(old)} events")
    print(f"live new listing: {len(live)} events")
    print()

    buckets = {"recovered": [], "both": [], "in-play": [], "FAILED": []}
    for fixture in ISSUE:
        live_rec = find(fixture, live_keys, live)
        old_rec = find(fixture, old_keys, old)

        if live_rec is not None and old_rec is None:
            tag, bucket = "RECOVERED", "recovered"
        elif live_rec is not None:
            tag, bucket = "in both", "both"
        else:
            ko = kickoff_of(fixture, old_rec)
            if ko is not None and ko <= now:
                tag, bucket = "in-play (expected)", "in-play"
            else:
                tag, bucket = "STILL MISSING", "FAILED"
        buckets[bucket].append(fixture)
        print(f"  [{tag:>18}] {fixture}")

    print()
    for name, items in buckets.items():
        print(f"{name:>8}: {len(items)}/{len(ISSUE)}"
              + (f"  -> {', '.join(items)}" if name == "FAILED" and items else ""))
    if buckets["in-play"]:
        print("  (in-play exclusions are the API's own upcoming-only filter and "
              "disappear for the 09:30 WAT production run)")
    return 0 if not buckets["FAILED"] else 1


if __name__ == "__main__":
    sys.exit(main())
