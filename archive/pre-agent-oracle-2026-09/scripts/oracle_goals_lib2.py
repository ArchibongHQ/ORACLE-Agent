"""Team-rate estimators for the ORACLE goals engine."""
import math




# ------------------------------------------------------------ team rate blocks
def _num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def venue_samples(fx, side, cap=None):
    """Split a team's recent match log into home-venue and away-venue samples.

    cap winsorises each match's goals so that freak results (the payload holds a
    19-goal match) cannot inflate the attack or defence rate.
    """
    rmd = (fx["stats"].get("recentMatchDetails") or {}).get(side) or []
    out = {"home": [], "away": [], "all": []}
    for m in rmd:
        gf, ga = _num(m.get("gf")), _num(m.get("ga"))
        if gf is None or ga is None:
            continue
        if cap is not None:
            gf, ga = min(gf, cap), min(ga, cap)
        ven = (m.get("venue") or "").lower()
        ven = ven if ven in ("home", "away") else "all"
        rec = (gf, ga, m.get("date"))
        out["all"].append(rec)
        if ven != "all":
            out[ven].append(rec)
    return out


def observed_over(fx):
    """Pooled empirical goal totals from both teams' logs plus H2H."""
    totals, src = [], {"home_log": 0, "away_log": 0, "h2h": 0}
    for side, tag in (("home", "home_log"), ("away", "away_log")):
        for gf, ga, _ in venue_samples(fx, side)["all"]:
            totals.append(gf + ga)
            src[tag] += 1
    for m in ((fx["stats"].get("h2h") or {}).get("matches") or []):
        hg, ag = _num(m.get("home_goals")), _num(m.get("away_goals"))
        if hg is None or ag is None:
            continue
        totals.append(hg + ag)
        src["h2h"] += 1
    n = len(totals)
    if n == 0:
        return None
    return {
        "n": n,
        "ge2": sum(1 for t in totals if t >= 2) / n,
        "ge3": sum(1 for t in totals if t >= 3) / n,
        "ge4": sum(1 for t in totals if t >= 4) / n,
        "mean": sum(totals) / n,
        "hits3": sum(1 for t in totals if t >= 3),
        "hits4": sum(1 for t in totals if t >= 4),
        "src": src,
        "totals": totals,
    }


def team_rates(fx, side):
    """Scoring and conceding rates with home/away context and their credibilities."""
    st = fx["stats"]
    vs = venue_samples(fx, side, cap=5)
    role = side  # 'home' team plays at home, 'away' team plays away
    rec = vs[role]
    other = vs["away" if role == "home" else "home"]
    r = {"scored": [], "conceded": []}

    def add(kind, rate, n, tag):
        if rate is None or n is None or n <= 0:
            return
        cred = min(1.0, n / (n + 2.0))
        r[kind].append((rate, n, cred, tag))

    # 1. venue-specific log
    if rec:
        add("scored", sum(x[0] for x in rec) / len(rec), len(rec), f"{role}_log")
        add("conceded", sum(x[1] for x in rec) / len(rec), len(rec), f"{role}_log")
    # 2. whole recent log (other-venue matches give a shape, scaled later)
    if other:
        add("scored", sum(x[0] for x in other) / len(other), len(other) * 0.6, "venue_other")
        add("conceded", sum(x[1] for x in other) / len(other), len(other) * 0.6, "venue_other")
    # 3. recentGoals averages
    rg = (st.get("recentGoals") or {}).get(side) or {}
    n3 = _num(rg.get("n")) or 0
    add("scored", _num(rg.get("scored_avg")), n3, "recent_avg")
    add("conceded", _num(rg.get("conceded_avg")), n3, "recent_avg")
    # 4. season standings
    sd = (st.get("standings") or {}).get(side) or {}
    pl = _num(sd.get("played")) or 0
    if pl >= 5:
        add("scored", (_num(sd.get("gf")) or 0) / pl, pl, "season")
        add("conceded", (_num(sd.get("ga")) or 0) / pl, pl, "season")
    # 5. scoringConceding block
    sc = (st.get("scoringConceding") or {}).get(side) or {}
    n5 = _num(sc.get("matches")) or 0
    add("scored", _num(sc.get("scored_avg")), min(n5, 5), "sc_avg")
    add("conceded", _num(sc.get("conceded_avg")), min(n5, 5), "sc_avg")
    # 6. goals block
    gb = (st.get("goals") or {}).get(side) or {}
    add("scored", _num(gb.get("avg_scored")), 3, "goals_blk")
    add("conceded", _num(gb.get("avg_conceded")), 3, "goals_blk")
    return r


def weighted_rate(entries):
    """Credibility-weighted mean of rate sources."""
    if not entries:
        return None, 0.0
    wsum = sum(n * cred for _, n, cred, _ in entries)
    if wsum <= 0:
        return None, 0.0
    val = sum(rate * n * cred for rate, n, cred, _ in entries) / wsum
    return val, wsum
