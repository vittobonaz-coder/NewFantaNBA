"""Test dei pesi per data (fanta_obj.weights_for): rubata, stoppata e palla persa cambiati dalla giornata 8."""
import pytest

from fanta_obj import CURRENT_WEIGHTS, WEIGHTS_UNTIL_GW7, Player, weights_for

# Solo rubate, stoppate e palle perse (sconfitta, niente bonus): il punteggio dipende solo dai pesi
BOX = {"PLAYER_ID": 7, "WL": "L", "STL": 2, "BLK": 1, "TOV": 3, "PTS": 0, "FGM": 0, "FGA": 0, "FTM": 0, "FTA": 0,
       "DREB": 0, "OREB": 0, "REB": 0, "AST": 0, "FG3M": 0, "PF": 0, "PLUS_MINUS": 0}


def score(date, **kw):
    return Player(id=7).calculate_score([{**BOX, "GAME_DATE": date}], target_date=date, **kw)


@pytest.mark.parametrize("date, expected", [
    ("2026-12-07", WEIGHTS_UNTIL_GW7),   # ultima notte della giornata 7 (data italiana 08/12)
    ("2026-12-08", CURRENT_WEIGHTS),     # prima notte della giornata 8 (data italiana 09/12)
    ("2027-03-01", CURRENT_WEIGHTS),
    (None, CURRENT_WEIGHTS),
])
def test_pesi_per_data(date, expected):
    assert weights_for(date) == expected


def test_punteggio_giornata_7_con_i_pesi_vecchi():
    assert score("2026-12-07") == pytest.approx(2 * 2.5 + 2.5 - 3 * 1.5)  # 3.0


def test_punteggio_giornata_8_con_i_pesi_nuovi():
    assert score("2026-12-08") == pytest.approx(2 * 2 + 2 - 3 * 2)  # 0.0


def test_pesi_imposti_valgono_per_ogni_data():
    assert score("2026-11-20", weights=CURRENT_WEIGHTS) == pytest.approx(0.0)
