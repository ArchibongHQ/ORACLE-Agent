"""Board fact-check 2026-11-30: referees are matched to the cards table by tournament id (league + country), never by
the shared "Premier League" label, and non-person referee strings are rejected."""
from tools import scrape_fixtures as sf
from tools import stats_sidecar_features as F
from tools.compute_referee_cards import is_person_name, league_for_tournament

EPL, ISRAEL, KENYA = "sr:tournament:17", "sr:tournament:266", "sr:tournament:1644"
MEANS = {"Premier League": 3.735}
CARDS = {"Premier League|a.taylor": {"shrunkRate": 3.669}}


def _asg(ref):
    return {(sf.normalise("Maccabi Netanya FC"), sf.normalise("Hapoel Be`er Sheva FC")): ref}


def test_person_names():
    for ok in ("Gal Leibovitz", "Oliver, Michael", "Oğuzhan Çakır", "Daniel Bruno da Silva Pinto"):
        assert is_person_name(ok), ok
    for bad in ("The Football Kenya Federation", "Kenya Premier League", "TBD", "Referee 12", "Leibovitz", "", None,
                "Football Association"):
        assert not is_person_name(bad), bad


def test_tournament_ids_map_only_covered_leagues():
    assert league_for_tournament(EPL) == "Premier League"
    assert league_for_tournament(ISRAEL) is None
    assert league_for_tournament(KENYA) is None
    assert league_for_tournament(None) is None


def test_israeli_premier_league_gets_no_english_mean():
    out = sf._referee_for(_asg("Gal Leibovitz"), CARDS, MEANS, "Maccabi Netanya FC", "Hapoel Be`er Sheva FC",
                          "Premier League", ISRAEL)
    assert out == {"name": "Gal Leibovitz", "cardsRate": None, "cardsRateSrc": None}


def test_namesake_in_another_country_does_not_borrow_the_english_rate():
    out = sf._referee_for(_asg("Amit Taylor"), CARDS, MEANS, "Maccabi Netanya FC", "Hapoel Be`er Sheva FC",
                          "Premier League", ISRAEL)
    assert out["cardsRate"] is None


def test_epl_still_uses_the_table():
    out = sf._referee_for(_asg("Anthony Taylor"), CARDS, MEANS, "Maccabi Netanya FC", "Hapoel Be`er Sheva FC",
                          "Premier League", EPL)
    assert out == {"name": "Anthony Taylor", "cardsRate": 3.669, "cardsRateSrc": "empirical"}


def test_organisation_string_is_not_a_referee():
    assert sf._referee_for(_asg("The Football Kenya Federation"), CARDS, MEANS, "Maccabi Netanya FC",
                           "Hapoel Be`er Sheva FC", "Premier League", KENYA) is None


def test_referee_of_drops_poisoned_rate_and_org_name_from_old_sidecars():
    # the live 2026-11-30 sidecar shapes
    isr = {"leagueId": ISRAEL, "referee": {"name": "Gal Leibovitz", "cardsRate": 3.735,
                                           "cardsRateSrc": "league_mean_fallback"}, "stats": {}}
    assert F.referee_of(isr) == {"name": "Gal Leibovitz", "id": None, "cardsRate": None}
    ken = {"leagueId": KENYA, "referee": {"name": "The Football Kenya Federation", "cardsRate": 3.735},
           "stats": {"conditions": {"referee": {"name": "Okello, Peter", "id": 9}}}}
    assert F.referee_of(ken) == {"name": "Peter Okello", "id": 9, "cardsRate": None}
    assert F.referee_of({"leagueId": KENYA, "referee": {"name": "The Football Kenya Federation"}}) == {}
    epl = {"leagueId": EPL, "referee": {"name": "John Brooks", "cardsRate": 3.9}}
    assert F.referee_of(epl)["cardsRate"] == 3.9
