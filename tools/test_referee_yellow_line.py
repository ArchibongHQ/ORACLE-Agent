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


def test_h2h_sample_size_is_shown_and_one_meeting_is_not_a_trend():
    c = {"h2h_total": 11.0, "h2h_n": 1}
    assert key_h2h(c) == "11 per game (one meeting only, not used in the estimate)"
    assert key_h2h({"h2h_total": 3.0, "h2h_n": 3}) == "3 per game (3 meetings only, not used in the estimate)"
    c2 = {"h2h_total": 2.88, "h2h_n": 8}
    assert key_h2h(c2) == "2.88 per game (8 meetings)"


def key_h2h(c):
    return M.key_data(c, {})["Head to head goals"]
