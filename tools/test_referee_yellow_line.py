"""2026-11-30: a referee with a web-lookup yellow-card average must not read 'no card record on file'."""
import json

from tools import hfpts_story_market as M


def _asg(tmp_path, avg):
    p = tmp_path / "referee_assignments.json"
    p.write_text(json.dumps({"assignments": [
        {"home": "Real Oviedo", "away": "Celta Fortuna", "referee": "Alejandro Quintero González", "avgYellowCards": avg}]}),
        encoding="utf-8")
    return p


def test_yellow_average_found_by_accent_insensitive_name_and_home(tmp_path):
    p = _asg(tmp_path, 6.0)
    ev = {"home": "Real Oviedo", "away": "Celta Fortuna"}
    assert M._aimode_yellow_avg(ev, "Alejandro Quintero Gonzalez", path=p) == 6.0


def test_no_average_or_other_home_gives_none(tmp_path):
    ev = {"home": "Real Oviedo"}
    assert M._aimode_yellow_avg(ev, "Alejandro Quintero González", path=_asg(tmp_path, None)) is None
    assert M._aimode_yellow_avg({"home": "Other FC"}, "Alejandro Quintero González", path=_asg(tmp_path, 5.0)) is None
    assert M._aimode_yellow_avg(ev, "Alejandro Quintero González", path=tmp_path / "missing.json") is None


def test_board_line_uses_the_average(tmp_path):
    blk = {"referee": {"name": "A B", "factor": 1.0, "ref_src": "none", "avg_yellow": 4.3}}
    assert "averages 4.3 yellow cards" in M.key_data({}, blk)["Referee"]
    blk["referee"].pop("avg_yellow")
    assert "no card record on file" in M.key_data({}, blk)["Referee"]
