import io, json, re
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from oracle_extract import SRC, OUT, grab_pre, stat_rows
from oracle_extract2 import engine_and_identity

STAT_KEYS = ["form", "h2h", "overunder", "congestion", "possessionValue", "recentCorners",
             "recentCornersAgainst", "recentGoals", "recentMatchDetails", "scoringConceding",
             "disciplinary", "squadAverages", "venue", "teamProfiles", "xg", "availability", "lineup",
             "standings", "commentary", "goals"]


def main():
    s = io.open(SRC, encoding="utf-8", errors="replace").read()
    # Phase 0 ingestion contract (v4.1): raw JSON lives in fxr-e-<slug>
    # duplicates. Map by slug-strip, assert set equality, fail loud.
    real_ids = re.findall(r'<details class="fr" id="fxr-(?!e-)([^"]+)">', s)
    e_ids = re.findall(r'<details class="fr" id="fxr-e-([^"]+)">', s)
    scripts = re.findall(
        r'<details class="fr" id="fxr-e-([^"]+)">.*?<script type="application/json" class="fr-rawjson-compact">(.*?)</script>',
        s, re.S)
    assert len(real_ids) == len(set(real_ids)), "duplicate real fxr ids"
    assert set(real_ids) == set(e_ids), (
        f"real/e slug mismatch: only-real={len(set(real_ids)-set(e_ids))} "
        f"only-e={len(set(e_ids)-set(real_ids))}")
    assert len(scripts) == len(real_ids), (
        f"payload count {len(scripts)} != fixture count {len(real_ids)}")
    payload_by_slug = {}
    for slug, raw in scripts:
        assert slug not in payload_by_slug, f"duplicate e-block {slug}"
        payload_by_slug[slug] = raw
    blocks = re.split(r'<details class="fr" id="fxr-', s)
    by_slug_blk = {}
    for b in blocks[1:]:
        m = re.match(r'([^"]+)">', b)
        if m:
            by_slug_blk[m.group(1)] = b
    fixtures = []
    for slug in real_ids:
        main_blk = by_slug_blk.get(slug, "")
        detail_blk = by_slug_blk.get("e-" + slug, "")
        assert detail_blk, f"missing e-block for {slug}"
        ident, engine, news, gaps, coverage = engine_and_identity(main_blk, detail_blk)
        mj = re.search(r'<script type="application/json" class="fr-rawjson-compact">(.*?)</script>', detail_blk, re.S)
        assert mj, f"missing rawjson script for {slug}"
        # cross-check positional payload map agrees with block parse
        assert payload_by_slug[slug] == mj.group(1), f"payload mismatch for {slug}"
        raw = json.loads(mj.group(1))
        st = raw.get("stats") or {}
        fixtures.append({
            "slug": slug, **ident,
            "stats_rows": stat_rows(main_blk),
            "news": news, "gapfill": gaps, "coverage": coverage, "engine": engine,
            "event_id": raw.get("eventId"),
            "odds": raw.get("odds") or {},
            "stats": {k: st.get(k) for k in STAT_KEYS},
            "statscoverage": raw.get("statscoverage") or {},
            "extra_pre": {k: grab_pre(main_blk, k)
                          for k in re.findall(r'<summary>([^<]*?)</summary><pre class="fr-extra-pre">', main_blk)},
        })
    io.open(OUT, "w", encoding="utf-8").write(json.dumps(fixtures, indent=1))
    print("fixtures:", len(fixtures), "->", OUT)
    n = len(fixtures)
    def cnt(fn):
        return sum(1 for f in fixtures if fn(f))
    print("with ou rates:", cnt(lambda f: (f["stats"].get("overunder") or {}).get("home")))
    print("with h2h matches:", cnt(lambda f: (f["stats"].get("h2h") or {}).get("matches")))
    print("with recentMatchDetails:", cnt(lambda f: (f["stats"].get("recentMatchDetails") or {}).get("home")))
    print("with xg:", cnt(lambda f: (f["stats"].get("xg") or {}).get("home")))
    print("with availability:", cnt(lambda f: (f["stats"].get("availability") or {}).get("home")))
    print("with venue.city:", cnt(lambda f: ((f["stats"].get("venue") or {}).get("city"))))
    print("with lineup:", cnt(lambda f: any((f["stats"].get("lineup") or {}).values())))
    print("referee coverage:", cnt(lambda f: "referee" in f["statscoverage"]))
    print("insights:", cnt(lambda f: "insights" in f["statscoverage"]))
    print("leaguetable:", cnt(lambda f: (f["statscoverage"].get("leaguetable") is True)))


if __name__ == "__main__":
    main()
