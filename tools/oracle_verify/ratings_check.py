"""Verifier-side opponent-ratings check (proposal; DISABLED by default).

An INDEPENDENT re-implementation of ``docs/method/RATINGS_PROPOSAL.md`` §2-§5
from the written proposal and ``contract/method_params.json`` alone. It shares
NO code with ``tools/oracle_engine`` — stdlib only, zero engine imports — so
agreement between the two is evidence the proposal is unambiguous, not that
one implementation copies the other's bug.

Checks provided (each returns failure reasons; empty = pass):

* ``check_store`` — an engine-built ratings store recomputed from the same
  settled results matches (attack/defence ratios, fixture count, team counts).
* ``check_adjusted`` — engine-adjusted ``(Ah, Dh, Aa, Da)`` equal the proposal
  formula (scale by the stored ratios, or exact identity below ``min_n`` /
  when ``enabled`` is false).
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path as _Path
from typing import Any

TOL = 1e-9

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


def contract_ratings_params(path: str | _Path | None = None) -> dict:
    """Live ``ratings`` params from ``contract/method_params.json`` (fallbacks included)."""
    pth = _Path(path) if path is not None else _Path(__file__).resolve().parents[2] / "contract" / "method_params.json"
    with pth.open(encoding="utf-8") as fh:
        doc = json.load(fh)
    raw = (doc.get("ratings") or {}) if isinstance(doc, dict) else {}
    out = dict(_DEFAULTS)
    for k in out:
        if k == "enabled":
            out[k] = bool(raw.get("enabled", False))
        else:
            v = _num(raw.get(k))
            if v is not None:
                out[k] = v
    out["min_n"] = int(out["min_n"])
    return out


def decay_weight(days_ago: float, halflife_days: float) -> float:
    return 2.0 ** (-float(days_ago) / float(halflife_days))


def cap_scoreline(gf: float, ga: float, cap: float) -> tuple[float, float]:
    m = float(gf) - float(ga)
    if m > cap:
        return (float(ga) + float(cap), float(ga))
    if m < -cap:
        return (float(gf), float(gf) + float(cap))
    return (float(gf), float(ga))


def team_key(name: Any) -> str:
    return " ".join(
        re.sub(r"[^a-z0-9 ]", " ", unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()).split()
    )


def _as_utc(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_ts(rec: dict) -> datetime | None:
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


def rebuild(results: list[dict], asof: datetime, params: dict, default_mu: float | None = None) -> dict:
    """Independent rebuild of the ratings store (proposal §2-§4)."""
    now = _as_utc(asof)
    hl, cap, prior = float(params["halflife_days"]), float(params["cap_margin"]), float(params["prior_n"])
    obs: list[tuple[str, str, float, float, float, float]] = []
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
            continue
        mu = None
        for k in ("mu", "league_mu"):
            v = _num(r.get(k))
            if v is not None and v > 0:
                mu = v
                break
        if mu is None and default_mu is not None and default_mu > 0:
            mu = default_mu
        if mu is None:
            continue
        hfc, afc = cap_scoreline(hg, ag, cap)
        obs.append((hk, ak, hfc, afc, mu, decay_weight(days_ago, hl)))

    raw: dict[str, dict] = {}
    for hk, ak, hfc, afc, mu, w in obs:
        for key, scored, conceded in ((hk, hfc, afc), (ak, afc, hfc)):
            cell = raw.setdefault(key, {"atk": 0.0, "dfn": 0.0, "w": 0.0, "n": 0})
            cell["atk"] += w * scored / mu
            cell["dfn"] += w * conceded / mu
            cell["w"] += w
            cell["n"] += 1

    def _raw(key: str, side: str) -> float:
        cell = raw.get(key)
        wsum = cell["w"] if cell else 0.0
        return ((cell[side] if cell else 0.0) + prior) / (wsum + prior)

    adj: dict[str, dict] = {}
    for hk, ak, hfc, afc, mu, w in obs:
        pairs = (
            (hk, (hfc / mu) / _raw(ak, "dfn"), (afc / mu) / _raw(ak, "atk")),
            (ak, (afc / mu) / _raw(hk, "dfn"), (hfc / mu) / _raw(hk, "atk")),
        )
        for key, atk_o, dfn_o in pairs:
            cell = adj.setdefault(key, {"atk": 0.0, "dfn": 0.0, "w": 0.0, "n": 0})
            cell["atk"] += w * atk_o
            cell["dfn"] += w * dfn_o
            cell["w"] += w
            cell["n"] += 1

    teams = {}
    for key, cell in adj.items():
        den = cell["w"] + prior
        teams[key] = {
            "attack": (cell["atk"] + prior) / den,
            "defence": (cell["dfn"] + prior) / den,
            "n": cell["n"],
            "wsum": cell["w"],
        }
    return {"n_fixtures": len(obs), "teams": teams}


def _close(a: Any, b: Any, tol: float = TOL) -> bool:
    a, b = _num(a), _num(b)
    return a is not None and b is not None and abs(a - b) <= tol


def check_store(engine_store: dict, results: list[dict], asof: datetime, params: dict,
                default_mu: float | None = None, tol: float = TOL) -> list:
    """Recompute the store from settled results; every field must match."""
    reasons = []
    if not isinstance(engine_store, dict):
        return ["RATINGS_STORE_NOT_A_DICT"]
    want = rebuild(results, asof, params, default_mu)
    if engine_store.get("n_fixtures") != want["n_fixtures"]:
        reasons.append(f"RATINGS_N_FIXTURES(engine {engine_store.get('n_fixtures')!r} != recomputed {want['n_fixtures']!r})")
    eng_teams = engine_store.get("teams") or {}
    if set(eng_teams) != set(want["teams"]):
        reasons.append(
            f"RATINGS_TEAM_SET(engine {sorted(eng_teams)} != recomputed {sorted(want['teams'])})")
        return reasons
    for key, cell in want["teams"].items():
        got = eng_teams.get(key) or {}
        for field in ("attack", "defence"):
            if not _close(got.get(field), cell[field], tol):
                reasons.append(f"RATINGS_{field.upper()}({key}: engine {got.get(field)!r} != recomputed {cell[field]!r})")
        if got.get("n") != cell["n"]:
            reasons.append(f"RATINGS_N({key}: engine {got.get('n')!r} != recomputed {cell['n']!r})")
        if not _close(got.get("wsum"), cell["wsum"], tol):
            reasons.append(f"RATINGS_WSUM({key}: engine {got.get('wsum')!r} != recomputed {cell['wsum']!r})")
    return reasons


def expected_factors(home: Any, away: Any, store: dict, params: dict) -> tuple[float, float, float, float]:
    """Proposal §5 multipliers, or identity below ``min_n``."""
    if not isinstance(store, dict) or int(store.get("n_fixtures") or 0) < int(params["min_n"]):
        return (1.0, 1.0, 1.0, 1.0)
    teams = store.get("teams") or {}

    def _ratio(key: str, side: str) -> float:
        v = (teams.get(key) or {}).get(side)
        return v if isinstance(v, float) and math.isfinite(v) and v > 0 else 1.0

    hk, ak = team_key(home), team_key(away)
    return (_ratio(hk, "attack"), _ratio(hk, "defence"), _ratio(ak, "attack"), _ratio(ak, "defence"))


def check_adjusted(base: tuple, adjusted: tuple, home: Any, away: Any,
                   store: dict, params: dict, tol: float = TOL) -> list:
    """Engine-adjusted ``(Ah, Dh, Aa, Da)`` must equal base × expected factors.

    When the contract flag is off (or the store is below ``min_n``) the only
    acceptable output is the base tuple EXACTLY (``==``, not within tolerance).
    """
    reasons = []
    if len(base) != 4 or len(adjusted) != 4:
        return ["RATINGS_ADJUST_ARITY"]
    f = expected_factors(home, away, store, params)
    if not params.get("enabled") or f == (1.0, 1.0, 1.0, 1.0):
        if tuple(adjusted) != tuple(base):
            reasons.append("RATINGS_DISABLED_MUST_BE_IDENTITY(adjusted != base exactly)")
        return reasons
    for label, b, g, m in zip(("Ah", "Dh", "Aa", "Da"), base, adjusted, f):
        if not _close(g, b * m, tol):
            reasons.append(f"RATINGS_FACTOR_{label}(engine {g!r} != base {b!r} x {m!r})")
    return reasons
