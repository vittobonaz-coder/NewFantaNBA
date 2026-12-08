"""Test di cron_test_script.tied_matchups: le sfide in parità da segnalare per la rettifica manuale."""
from cron_test_script import tied_matchups


def match(home, away, h="Cile", a="Gents"):
    return {"home_score": home, "away_score": away, "home_team": {"name": h}, "away_team": {"name": a}}


def test_parita_al_centesimo():
    assert tied_matchups([match(306.93, 306.93), match(300.0, 299.99)]) == ["Cile - Gents 306.93"]


def test_nessuna_parita():
    assert tied_matchups([match(300.0, 299.99), match(100, 200)]) == []


def test_giornata_non_giocata_0_a_0_ignorata():
    assert tied_matchups([match(0.0, 0.0), match(None, None)]) == []


def test_punteggi_come_testo():
    # PostgREST restituisce i numeric come numeri, ma una stringa non deve rompere il controllo
    assert tied_matchups([match("250.5", "250.50", "A", "B")]) == ["A - B 250.50"]
