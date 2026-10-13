"""[ratings proposal — DISABLED by default] Opponent-adjusted team ratings with time decay.

Plain English: each team carries one attack number and one defence number
(expressed as ratios to the league mean, so 1.0 = exactly average). Both are
decayed averages over SETTLED results only — recent games count more than old
ones — adjusted for opponent strength (goals against a tight defence count
more than goals against a leaky one) and capped so one blowout cannot dominate.
When enabled, the Season and Recent5 families scale their attack/defence rates
by these ratios before pricing; when disabled (the current contract default)
the engine path is byte-identical to legacy.

Normative source: ``docs/method/RATINGS_PROPOSAL.md`` (proposal, NOT
``docs/method/ORACLE_METHOD.md``) and ``contract/method_params.json`` under
the ``ratings`` key (``enabled``, ``halflife_days``, ``cap_margin``,
``prior_n``, ``min_n``). This module reads the contract LIVE (no import-time
caching) so tests and nightlies can flip the flag without re-importing.

Status: proposal. ``enabled`` is false, and nothing in the pick path changes
until the walk-forward gate in RATINGS_PROPOSAL.md §6 passes.
"""

from __future__ import annotations

import math
import re
import unicodedata
from datetime import datetime, timezone
from typing import Any

from .directive import METHOD_PARAMS

# Contract fallbacks when the ``ratings`` stub is absent (older checkouts).
_DEFAULTS = {
    "enabled": False,
    "halflife_days": 90.0,
    "cap_margin": 4.0,
    "prior_n": 4.0,
    "min_n": 50,
}


def _num(x: Any) -> float | None:
    if x is None or isinstance(x, bool):
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def get_params() -> dict:
    """Live ``ratings`` params from the contract (with fallbacks)."""
    raw = METHOD_PARAMS.get("ratings") or {}
    out = dict(_DEFAULTS)
    for k in out:
        v = _num(raw.get(k)) if k != "enabled" else None
        if k == "enabled":
            out[k] = bool(raw.get("enabled", False))
        elif v is not None:
            out[k] = v
    out["min_n"] = int(out["min_n"])
    return out


def is_enabled() -> bool:
    """True only when the contract stub flips ``ratings.enabled`` on."""
    return get_params()["enabled"]


def decay_weight(days_ago: float, halflife_days: float = 90.0) -> float:
    """Time-decay weight ``w = 2^(-days_ago / halflife)`` (proposal §2).

    ``days_ago = 0`` (played today) weighs 1; one half-life ago weighs 0.5.
    """
    hl = float(halflife_days)
    if not math.isfinite(hl) or hl <= 0:
        raise ValueError(f"halflife_days must be a positive finite number, got {halflife_days!r}")
    return 2.0 ** (-float(days_ago) / hl)


def cap_scoreline(gf: float, ga: float, cap: float = 4.0) -> tuple[float, float]:
    """Cap the goal MARGIN to ``[-cap, +cap]`` (proposal §3).

    The loser's goals are kept and the winner's are trimmed, so 6-0 becomes
    4-0 and 0-6 becomes 0-4, while 2-1 is untouched. A margin exactly on the
    cap is unchanged.
    """
    m = float(gf) - float(ga)
    if m > cap:
        return (float(ga) + float(cap), float(ga))
    if m < -cap:
        return (float(gf), float(gf) + float(cap))
    return (float(gf), float(ga))


def team_key(name: Any) -> str:
    """Canonical team key: NFKD ascii, lowercase, non-alphanumerics to one space.

    Same normalisation as ``source_families._full`` (re-stated here so this
    module never imports the family code it adjusts).
    """
    return " ".join(
        re.sub(r"[^a-z0-9 ]", " ", unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()).split()
    )


def _as_utc(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_ts(rec: dict) -> datetime | None:
    """Kickoff time of a settled-result record, or None when unparseable.

    Accepts ``uts`` (epoch seconds), ``kickoff_utc`` (ISO) or ``date`` (ISO).
    """
    uts = _num(rec.get("uts"))
    if uts is not None:
        try:
            return datetime.fromtimestamp(uts, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    for k in ("kickoff_utc", "date"):
        s = rec.get(k)
        if s is None:
            continue
        try:
            d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    return None


def _mu_of(rec: dict, default_mu: float | None) -> float | None:
    for k in ("mu", "league_mu"):
        v = _num(rec.get(k))
        if v is not None and v > 0:
            return v
    return default_mu if default_mu is not None and default_mu > 0 else None


def build_ratings(
    results: list[dict],
    *,
    asof: datetime,
    halflife_days: float = 90.0,
    cap_margin: float = 4.0,
    prior_n: float = 4.0,
    default_mu: float | None = None,
) -> dict:
    """Build the ratings store from SETTLED results only (proposal §2-§4).

    Each usable record needs ``home``/``away`` names, ``home_goals``/
    ``away_goals`` and a kickoff time at or before ``asof`` (anything
    unparseable, missing scores, non-positive league mean, or dated after
    ``asof`` is skipped — never imputed).

    Two passes over the usable fixtures, both in the same ratio-to-league-mean
    space (so a team changing leagues keeps a meaningful prior):

    pass 1 (raw): ``raw_attack[T] = (Σ w·gf_c/mu + prior_n) / (Σ w + prior_n)``
    and the same for defence with goals conceded; the prior is worth
    ``prior_n`` pseudo-games at exactly league mean (ratio 1.0).

    pass 2 (opponent-adjusted): each observation is divided by the
    opponent's RAW ratio — goals scored through a tight defence
    (``raw_defence < 1``) count more, goals conceded to a strong attack
    count less — then blended with the same prior.

    Returns ``{"asof", "n_fixtures", "params", "teams": {key: {"attack",
    "defence", "n", "wsum"}}}``. ``n`` is the team's fixture count, ``wsum``
    its total decay weight.
    """
    now = _as_utc(asof)
    obs: list[tuple[str, str, float, float, float, float]] = []  # (hk, ak, hfc, afc, mu, w)
    for r in results:
        if not isinstance(r, dict):
            continue
        hk, ak = team_key(r.get("home")), team_key(r.get("away"))
        if not hk or not ak or hk == ak:
            continue
        hg, ag = _num(r.get("home_goals")), _num(r.get("away_goals"))
        if hg is None or ag is None or hg < 0 or ag < 0:
            continue
        ts = parse_ts(r)
        if ts is None:
            continue
        days_ago = (_as_utc(ts) - now).total_seconds() / -86400.0
        if days_ago < 0:
            continue  # not settled relative to asof
        mu = _mu_of(r, default_mu)
        if mu is None:
            continue
        hfc, afc = cap_scoreline(hg, ag, cap_margin)
        obs.append((hk, ak, hfc, afc, mu, decay_weight(days_ago, halflife_days)))

    raw: dict[str, dict] = {}
    for hk, ak, hfc, afc, mu, w in obs:
        for key, scored, conceded in ((hk, hfc, afc), (ak, afc, hfc)):
            cell = raw.setdefault(key, {"atk": 0.0, "dfn": 0.0, "w": 0.0, "n": 0})
            cell["atk"] += w * scored / mu
            cell["dfn"] += w * conceded / mu
            cell["w"] += w
            cell["n"] += 1

    def _raw_ratio(key: str, side: str) -> float:
        cell = raw.get(key)
        wsum = cell["w"] if cell else 0.0
        num_ = (cell[side] if cell else 0.0) + prior_n * 1.0
        return num_ / (wsum + prior_n)

    adj: dict[str, dict] = {}
    for hk, ak, hfc, afc, mu, w in obs:
        rh_def, ra_def = _raw_ratio(hk, "dfn"), _raw_ratio(ak, "dfn")
        rh_atk, ra_atk = _raw_ratio(hk, "atk"), _raw_ratio(ak, "atk")
        rows = (
            (hk, (hfc / mu) / ra_def, (afc / mu) / ra_atk),
            (ak, (afc / mu) / rh_def, (hfc / mu) / rh_atk),
        )
        for key, atk_o, dfn_o in rows:
            cell = adj.setdefault(key, {"atk": 0.0, "dfn": 0.0, "w": 0.0, "n": 0})
            cell["atk"] += w * atk_o
            cell["dfn"] += w * dfn_o
            cell["w"] += w
            cell["n"] += 1

    teams = {}
    for key, cell in adj.items():
        den = cell["w"] + prior_n
        teams[key] = {
            "attack": (cell["atk"] + prior_n * 1.0) / den,
            "defence": (cell["dfn"] + prior_n * 1.0) / den,
            "n": cell["n"],
            "wsum": cell["w"],
        }
    return {
        "asof": now.isoformat(),
        "n_fixtures": len(obs),
        "params": {
            "halflife_days": float(halflife_days),
            "cap_margin": float(cap_margin),
            "prior_n": float(prior_n),
        },
        "teams": teams,
    }


def _store_ok(store: dict | None, min_n: int) -> bool:
    return isinstance(store, dict) and int(store.get("n_fixtures") or 0) >= min_n


def factors_for(home: Any, away: Any, store: dict | None, *, min_n: int | None = None) -> tuple[float, float, float, float]:
    """``(f_ah, f_dh, f_aa, f_da)`` rating multipliers (proposal §5).

    Identity ``(1, 1, 1, 1)`` when the store is missing, holds fewer than
    ``min_n`` rated fixtures, or a side is unrated — which is exactly the
    "below min_n: current behavior" rule.
    """
    gate = get_params()["min_n"] if min_n is None else int(min_n)
    if not _store_ok(store, gate):
        return (1.0, 1.0, 1.0, 1.0)
    teams = store.get("teams") or {}

    def _ratio(key: str, side: str) -> float:
        v = (teams.get(key) or {}).get(side)
        return v if isinstance(v, float) and math.isfinite(v) and v > 0 else 1.0

    hk, ak = team_key(home), team_key(away)
    return (_ratio(hk, "attack"), _ratio(hk, "defence"), _ratio(ak, "attack"), _ratio(ak, "defence"))


def adjust_rates(
    ah: float,
    dh: float,
    aa: float,
    da: float,
    home: Any,
    away: Any,
    store: dict | None,
    *,
    min_n: int | None = None,
) -> tuple[float, float, float, float]:
    """Scale Season/Recent5 ``(Ah, Dh, Aa, Da)`` by the teams' rating ratios.

    Deliberately flag-agnostic: the ``ratings.enabled`` gate lives in the
    ``source_families`` hook (the only pick-path caller), so nightlies can
    call this directly to measure the walk-forward enable gate while the
    flag is still off. Returns the inputs UNCHANGED (same objects, same
    floats) whenever the ``min_n`` gate fails, so the disabled path cannot
    drift by even one ulp.
    """
    f = factors_for(home, away, store, min_n=min_n)
    if f == (1.0, 1.0, 1.0, 1.0):
        return (ah, dh, aa, da)
    return (ah * f[0], dh * f[1], aa * f[2], da * f[3])
