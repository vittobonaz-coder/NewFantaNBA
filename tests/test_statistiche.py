"""Tabella Giocatori lato cron (statistiche.py): tabellini ESPN -> righe di player_stats."""
from statistiche import stat_row, stat_rows

BOX = {"PLAYER_ID": 1, "GAME_ID": "401", "GAME_DATE": "2026-11-20", "MATCHUP": "GS @ LAL", "TEAM": "GS",
       "WL": "W", "MIN": "34", "FGM": 10, "FGA": 20, "FG3M": 3, "FG3A": 8, "FTM": 4, "FTA": 5, "OREB": 1,
       "DREB": 9, "REB": 10, "AST": 7, "STL": 1, "BLK": 0, "TOV": 3, "PF": 2, "PTS": 27, "PLUS_MINUS": "+8"}


def test_riga_con_fanta_punteggio_della_lega():
    row = stat_row(BOX, {"GS": "GSW"})
    # 27 + 9 + 1.25 + 10.5 + 2 (rubata) - 6 (3 perse) - 10 - 1 + 1.6 = 34.35; +3 triple; +5 doppia doppia = 42.35;
    # x1.05 vittoria. Pesi dal 08/12/2026: rubata e stoppata +2, palla persa -2
    assert row["fpts"] == round(42.35 * 1.05, 2)
    assert row["team"] == "GSW" and row["min"] == 34 and row["plus_minus"] == 8 and row["game_id"] == "401"


def test_minuti_col_formato_mm_ss():
    assert stat_row({**BOX, "MIN": "12:30"})["min"] == 12


def test_esclusi_dnp_sconosciuti_e_doppioni():
    boxes = [BOX, dict(BOX),                                   # doppione della stessa partita
             {**BOX, "PLAYER_ID": 2, "DNP": True},             # a referto ma non entrato
             {**BOX, "PLAYER_ID": 4433134},                    # ID ESPN non mappato: non è in nba_players
             {**BOX, "PLAYER_ID": 3, "GAME_ID": "402"}]
    rows = stat_rows(boxes, known_ids={1, 2, 3})
    assert sorted((r["player_id"], r["game_id"]) for r in rows) == [(1, "401"), (3, "402")]
