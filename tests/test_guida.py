"""Test di guida.py: divisione in sezioni, tabelle dei punteggi e file vero assets/guida.md."""
from pathlib import Path

from guida import SCORE_TABLES, load_guide, parse_guide

ROOT = Path(__file__).resolve().parents[1]

TESTO = """<!--
commento con
## titolo finto
-->
Testo prima del primo titolo.

## Uno
Riga A

- punto

## Punteggi
Prima
[[TABELLE_PUNTEGGI]]
Dopo
"""


def test_sezioni_e_commenti_ignorati():
    sections = parse_guide(TESTO)
    assert [s.title for s in sections] == ["Uno", "Punteggi"]
    assert sections[0].parts == ("Riga A\n\n- punto",)


def test_tabelle_dei_punteggi_al_loro_posto():
    assert parse_guide(TESTO)[1].parts == ("Prima", SCORE_TABLES, "Dopo")


def test_solo_tabelle():
    assert parse_guide("## X\n[[TABELLE_PUNTEGGI]]\n")[0].parts == (SCORE_TABLES,)


def test_file_mancante(tmp_path):
    assert load_guide(tmp_path / "manca.md") == []


def test_guida_vera():
    sections = load_guide(ROOT / "assets" / "guida.md")
    titles = [s.title for s in sections]
    assert titles[:2] == ["Il campionato", "Punteggi"]
    assert "Mercato" in titles and "Domande frequenti" in titles
    assert SCORE_TABLES in next(s for s in sections if s.title == "Punteggi").parts
    assert all(s.parts for s in sections)
