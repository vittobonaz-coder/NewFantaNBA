"""
Statistiche di tutti i giocatori NBA per la tabella Giocatori (sql/2026-12_tabella_giocatori.sql), lato cron.
Trasforma i tabellini ESPN (api_nba.NbaDataManager.fetch_boxscores) in righe di public.player_stats con il
fanta-punteggio della partita, calcolato con le stesse regole dei punteggi della lega (Player.calculate_score).
Le medie le calcola poi il database (private.players_table_data). Nessuna rete qui: si prova con pytest.
"""
from __future__ import annotations

from typing import Any, Iterable

from fanta_obj import CURRENT_WEIGHTS, Player


def _minutes(value: Any) -> int:
    """Minuti giocati: ESPN li dà come '34' (a volte '34:12'); valori strani -> 0."""
    text = str(value or "0")
    try:
        return int(text.split(":")[0])
    except ValueError:
        return 0


def _int(box: dict, key: str) -> int:
    try:
        return int(float(box.get(key) or 0))
    except (TypeError, ValueError):
        return 0


def stat_row(box: dict, team_map: dict[str, str] | None = None) -> dict:
    """
    Una riga di player_stats da un tabellino di una partita giocata (non DNP).
    team_map: sigle ESPN -> sigle NBA (es. "GS" -> "GSW"), come in nba_players.nba_team.
    """
    pid = int(box["PLAYER_ID"])
    # Pesi attuali anche per le partite passate: la tabella Giocatori confronta tutta la stagione con le regole
    # di oggi (lo storico è stato ricalcolato con sql/2026-12_nuovi_pesi_punteggio.sql)
    fpts = Player(id=pid).calculate_score([box], target_date=box.get("GAME_DATE"), weights=CURRENT_WEIGHTS)
    return {
        "player_id": pid,
        "game_id": str(box["GAME_ID"]),
        "game_date": box.get("GAME_DATE"),
        "matchup": box.get("MATCHUP"),
        "team": (team_map or {}).get(box.get("TEAM"), box.get("TEAM")),
        "wl": box.get("WL"),
        "min": _minutes(box.get("MIN")),
        "fgm": _int(box, "FGM"), "fga": _int(box, "FGA"),
        "fg3m": _int(box, "FG3M"), "fg3a": _int(box, "FG3A"),
        "ftm": _int(box, "FTM"), "fta": _int(box, "FTA"),
        "oreb": _int(box, "OREB"), "dreb": _int(box, "DREB"), "reb": _int(box, "REB"),
        "ast": _int(box, "AST"), "stl": _int(box, "STL"), "blk": _int(box, "BLK"),
        "tov": _int(box, "TOV"), "pf": _int(box, "PF"), "pts": _int(box, "PTS"),
        "plus_minus": _int(box, "PLUS_MINUS"),
        "fpts": round(float(fpts or 0.0), 2),
    }


def stat_rows(boxscores: Iterable[dict], known_ids: set[int], team_map: dict[str, str] | None = None) -> list[dict]:
    """
    Righe di player_stats per le partite giocate. Esclusi:
    - i DNP (a referto ma non entrati): GP e FPTS contano solo le partite giocate;
    - i giocatori senza ID NBA noto (assenti da nba_players: l'ID sarebbe quello ESPN, non confrontabile);
    - i doppioni della stessa coppia giocatore-partita (un upsert non li accetta due volte).
    """
    rows: dict[tuple[int, str], dict] = {}
    for box in boxscores:
        if box.get("DNP"):
            continue
        try:
            pid = int(box["PLAYER_ID"])
        except (KeyError, TypeError, ValueError):
            continue
        if pid not in known_ids:
            continue
        row = stat_row(box, team_map)
        rows[(row["player_id"], row["game_id"])] = row
    return list(rows.values())
