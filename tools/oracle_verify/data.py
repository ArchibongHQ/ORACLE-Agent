"""Loading: params, profile resolution, sidecar, clock, and the raw market index (spec §2.1)."""

from __future__ import annotations

import gzip
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PARAMS = REPO_ROOT / "contract" / "method_params.json"

PROFILES = ("normative", "reference")


def load_params(path: str | Path | None = None) -> dict:
    with open(path or DEFAULT_PARAMS, encoding="utf-8") as fh:
        params = json.load(fh)
    # Legacy 12-kind `slips` section for the deprecated python engine's verifier
    # (main contract's `slips` is the 10-slip layout); only for the default contract.
    legacy = DEFAULT_PARAMS.with_name("method_params_legacy.json")
    if path is None and legacy.exists():
        slips = json.loads(legacy.read_text(encoding="utf-8")).get("slips")
        if isinstance(slips, dict):
            params["slips"] = slips
    return params


def resolve_profile(params: dict, profile: str) -> dict:
    """Flatten the switches the method reads. Normative values come from the main
    keys; the reference profile overrides them from `reference_profile` (§13.1)."""
    if profile not in PROFILES:
        raise ValueError(f"unknown profile {profile!r} (expected one of {PROFILES})")
    if profile == "normative":
        seven = bool(params.get("seven", False))
        return {
            "name": "normative",
            # §23 (2026-10-15.1): the live seven-switch. When on, the old odds
            # windows, banker pools, AH/restricted rows, DC12, eleven/twelve
            # slips and lowest-odds ranking leave the live path (§7.0).
            "seven": seven,
            # Pre-2026-10-15.1 normative only (seven never builds AH rungs or
            # restricted rows, §23.3): every offered rung in the ladder window.
            "ah_rungs": None,
            "restricted_pivot": not seven,
            "extra_markets": True,
            "context_family": True,
            "rank_key": "seven" if seven else "normative",
            "supported_fill": True,
            # §23 (2026-10-15.1): no per-market-type cap on the seven slips.
            "type_caps": False if seven else True,
            "league_mu_group": params["families"]["league_mu_group"],
            "team_name_senior_check": True,
            "goal_rich": "tournament_id",
            # §16 (METHOD_VERSION 2026-10-11.1)
            "ev_gate": True,
            "evidence_groups": True,
            "context_votes": False,
            "recalibration": "logit",
            "benter": True,
            "devig": params["devig"]["method"],
            "halves_coherent": bool(params["halves"]["coherent"]),
            "h2h_fix": True,
            "reserve_pattern": "2026-10-11",
            "method_state": True,
            # §17 (METHOD_VERSION 2026-10-12.1)
            "shrink_to_market": True,
            # [2026-10-23 owner ruling] Asian Handicap rungs keep the §16.4 class
            # they were calibrated with (R) instead of being forced into A. The
            # switch is the CONTRACT's (`shrink.ah_class`), not this file's, so the
            # engine and the verifier cannot disagree about a live AH rung again:
            # they did on the 2026-10-18 replay, where 14 of 39 board legs came
            # back `SHRINK_CLASS_MISMATCH(slate R vs A)` + `SHRINK_W_MISMATCH(0.15
            # vs 0.1)` and the verifier's own ranking (tier first) then diverged
            # from the engine's on 37 of 38 positions. Reference keeps its own
            # `reference_profile.ah_class` (false since 2026-10-09).
            "ah_class": bool((params.get("shrink") or {}).get("ah_class", False)),
            # §18 (METHOD_VERSION 2026-10-12.2)
            # §23 (2026-10-15.1): resolved from the `seven` switch alone; the
            # retired keys (slips.eleven/twelve, dc12, gates.odds_min_goalrich_over)
            # are never read. seven=False is the pre-2026-10-15.1 normative
            # profile (2026-10-14.2 switches; no contract carries it any more).
            "eleven_slips": not seven,
            "dc12": not seven,
            # §19 (same METHOD_VERSION 2026-10-12.2)
            "identity_votes": (params["recalibration"].get("interim_source") == "identity"),
            "ev_gate_picks": bool(params["benter"].get("ev_gate_picks", True)),
            "strength_gap": bool(params["calibration"].get("kappa_grid")),
            # §23 (2026-10-15.1): the goal-rich Over floor is gone live; no
            # inference from key presence anymore.
            "odds_floor_goalrich_over": not seven,
            "km_lowest_odds": False if seven else True,
            "kf_market_chance": False if seven else True,
            # §19.7: single-pick edge gate and p floor on p_vote
            "pick_edge_on_vote": params["gates"].get("pick_edge_on") == "p_vote",
            # §20 (METHOD_VERSION 2026-10-12.3): twelfth slip CORNERS
            # §23 (2026-10-15.1): corner scoring stays on under `seven`,
            # independent of the deleted `slips.twelve`.
            "corners_slip": True,
            # §2.4 / §23.10 D1 (2026-10-15.2): the SeasonTable group votes only
            # when both teams have played >= season_games_min (5).
            "season_games_min": params["minimums"]["season_games_min"],
            # §23.10 D1: live, a missing/thin season table is not INSUFFICIENT_DATA
            # (only Recent5 is required). Pre-seven normative keeps Season required.
            "season_required": (bool(params["minimums"].get("season_required", True)) if seven else True),
            # §23.10 D4 data hygiene (live only).
            "recent_max_age_days": (int(_hyg(params)["recent_max_age_days"])
                                    if seven and _hyg(params).get("recent_max_age_days") is not None else None),
            "block_entity_mismatch": bool(seven and _hyg(params).get("block_entity_mismatch")),
            # §23.10 D4 (owner 2026-10-15): which entityMismatch flags are real ("level_or_no_overlap"
            # = level marker on one side only, or no shared token / containment); None = every flag.
            "entity_mismatch_rule": (_hyg(params).get("entity_mismatch_rule") if seven else None),
            # §23.10 D3 (owner 2026-10-15): EV gate probability. "auto" = p_vote until method_state
            # carries a fitted Benter calibration (n >= outcomes_min_n), then c. Pre-seven: c.
            "ev_gate_source": (str(params["benter"].get("ev_gate_source", "c")) if seven else "c"),
            # §23.11 D2: "auto" reads c only once the owner has approved the flip.
            "ev_gate_flip_approved": bool(seven and params["benter"].get("ev_gate_flip_approved")),
            # §23.14a (2026-10-18): automatic evidence-based flip + emergency override.
            "ev_gate_flip_mode": (str(params["benter"].get("ev_gate_flip_mode") or "auto") if seven else "off"),
            "ev_gate_flip_auto": (params["benter"].get("ev_gate_flip_auto") if seven else None),
        }
    rp = params["reference_profile"]
    return {
        "name": "reference",
        "seven": bool(rp.get("seven", False)),
        "ah_rungs": list(rp["ah_rungs"]),
        "restricted_pivot": bool(rp["restricted_pivot"]),
        "extra_markets": bool(rp["extra_markets"]),
        "context_family": bool(rp["context_family"]),
        "rank_key": rp["rank_key"],
        "supported_fill": bool(rp["supported_fill"]),
        "type_caps": bool(rp["type_caps"]),
        "league_mu_group": rp["league_mu_group"],
        "team_name_senior_check": bool(rp["team_name_senior_check"]),
        "goal_rich": rp["goal_rich"],
        "ev_gate": bool(rp.get("ev_gate", False)),
        "evidence_groups": bool(rp.get("evidence_groups", False)),
        "context_votes": bool(rp.get("context_votes", True)),
        "recalibration": rp.get("recalibration", "offsets"),
        "benter": bool(rp.get("benter", False)),
        "devig": rp.get("devig", "proportional"),
        "halves_coherent": bool(rp.get("halves_coherent", False)),
        "h2h_fix": bool(rp.get("h2h_fix", False)),
        "reserve_pattern": rp.get("reserve_pattern", "2026-10-09"),
        "method_state": False,  # the reference profile never reads learned state
        "shrink_to_market": bool(rp.get("shrink_to_market", False)),
        "ah_class": bool(rp.get("ah_class", False)),
        "eleven_slips": bool(rp.get("eleven_slips", False)),
        "dc12": bool(rp.get("dc12", False)),
        "identity_votes": bool(rp.get("identity_votes", False)),
        "ev_gate_picks": bool(rp.get("ev_gate_picks", True)),
        "strength_gap": bool(rp.get("strength_gap", False)),
        "odds_floor_goalrich_over": bool(rp.get("odds_floor_goalrich_over", False)),
        "km_lowest_odds": bool(rp.get("km_lowest_odds", False)),
        "kf_market_chance": bool(rp.get("kf_market_chance", False)),
        "pick_edge_on_vote": bool(rp.get("pick_edge_on_vote", False)),
        "corners_slip": bool(rp.get("corners_slip", False)),
        # §2.4 (owner 2026-10-14): the reference profile pins 5 for the
        # 2026-10-09 replay; normative reads minimums.season_games_min (1).
        "season_games_min": int(rp.get("season_games_min", 5)),
        # §23.10: the reference profile has no season_required (Season stays
        # required), no data hygiene.
        "season_required": True,
        "recent_max_age_days": None,
        "block_entity_mismatch": False,
        "entity_mismatch_rule": None,
        "ev_gate_source": "c",
        "ev_gate_flip_approved": False,
        "ev_gate_flip_mode": "off",
        "ev_gate_flip_auto": None,
    }


def _hyg(params: dict) -> dict:
    """§23.10 D4: the `data_hygiene` block (absent -> {})."""
    h = params.get("data_hygiene")
    return h if isinstance(h, dict) else {}


def method_state_path(params: dict) -> Path:
    rel = (params.get("method_state") or {}).get("path") or "contract/method_state.json"
    p = Path(rel)
    return p if p.is_absolute() else REPO_ROOT / p


def load_method_state(params: dict, path: str | Path | None = None):
    """§16.9: (state dict or None, sha256 hex of the file bytes or None). A missing or
    unparseable file gives (None, sha-or-None) -> interim behaviour everywhere."""
    p = Path(path) if path is not None else method_state_path(params)
    try:
        raw = p.read_bytes()
    except OSError:
        return None, None
    sha = hashlib.sha256(raw).hexdigest()
    try:
        state = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, sha
    return (state if isinstance(state, dict) else None), sha


def load_json_any(path: str | Path):
    p = str(path)
    if p.endswith(".gz"):
        with gzip.open(p, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def parse_iso(s: str) -> datetime:
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def num(x):
    """§2.1 missing-value rule: absent, null, or not convertible -> None."""
    if x is None or isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    return v


def odds_num(x):
    """An odds string converted with float(); non-convertible or zero is missing."""
    v = num(x)
    if v is None or v == 0:
        return None
    return v


def market_index(event: dict) -> dict:
    """(name, specifier or "") -> {desc: odds|None}. Last market occurrence wins and
    a repeated desc inside one market also keeps the last value (§2.1)."""
    out: dict = {}
    odds = event.get("odds") or {}
    for m in odds.get("allMarkets") or []:
        key = (m.get("name"), m.get("specifier") or "")
        sel: dict = {}
        for o in m.get("outcomes") or []:
            sel[o.get("desc")] = odds_num(o.get("odds"))
        out[key] = sel
    return out


def ladder_of(event: dict) -> dict:
    return (event.get("odds") or {}).get("ahLadder") or {}


def ladder_lookup(ladder: dict, k: float):
    """§5.4 rung key: the exact feed string str(k) first, then str(k) + '.0'."""
    if float(k).is_integer():
        base = str(int(k))
    else:
        base = repr(float(k))
    for s in (base, base + ".0"):
        if s in ladder:
            return s, ladder[s]
    for s, v in ladder.items():  # e.g. "+1" or other spellings of the same number
        if num(s) is not None and num(s) == float(k):
            return s, v
    return None, None


def ladder_keys(ladder: dict) -> list:
    keys = set()
    for s in ladder:
        v = num(s)
        if v is not None:
            keys.add(v)
    return sorted(keys)
