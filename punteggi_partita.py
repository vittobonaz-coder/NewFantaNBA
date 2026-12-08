"""
Punteggio fanta di ogni partita nel dettaglio del giocatore (popup di PlayerCard in ui_court.py).

Dati: RPC game_scores(p_gameweek) (sql/2026-12_punteggi_partita.sql), con il punteggio grezzo (senza
moltiplicatore) delle partite giocate nella giornata dai giocatori nelle formazioni. Si scarica al primo
tocco su un giocatore, una volta per giornata, e resta in memoria fino al prossimo aggiornamento dei dati
dell'app (i punteggi cambiano solo con il cron del mattino, che fa ripartire anche la sincronizzazione).
Nessuna interfaccia qui: la logica si prova senza Flet (tests/test_punteggi_partita.py).
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any, Callable

log = logging.getLogger(__name__)

RpcCall = Callable[[str, dict[str, Any]], Any]
GameKey = tuple[str, str, str]  # (data italiana, squadra di casa, squadra in trasferta), come nel calendario
GameScores = dict[int, dict[GameKey, float]]  # id NBA -> partita -> fpts


def parse_scores(response: Any) -> GameScores:
    """Risposta della RPC {"id": [[data, casa, trasferta, fpts], ...]} -> {id: {(data, casa, trasferta): fpts}}."""
    scores: GameScores = {}
    if not isinstance(response, dict):
        return scores
    for pid, games in response.items():
        try:
            scores[int(pid)] = {(str(d), str(home), str(away)): float(fpts) for d, home, away, fpts in games}
        except (TypeError, ValueError):
            log.warning("Punteggi per partita non validi per il giocatore %s: %r", pid, games)
    return scores


def game_key(game: dict, team: str) -> GameKey:
    """Chiave di una partita del calendario vista dalla squadra team (righe di load_team_schedules)."""
    if game["home"]:
        return game["date"], team, game["opponent"]
    return game["date"], game["opponent"], team


@dataclass(frozen=True)
class GameLine:
    """Una partita nel dettaglio del giocatore, con il suo punteggio."""
    game: dict                 # Riga del calendario (load_team_schedules)
    fpts: float | None         # Punteggio grezzo; None se non c'è (da giocare, in corso, non giocata, non caricato)
    did_not_play: bool = False # Partita conclusa senza statistiche del giocatore: non è entrato in campo
    best: bool = False         # La migliore della giornata: è quella che conta per il punteggio

    @property
    def label(self) -> str:
        """Testo della colonna punteggio: vuoto se non c'è nulla da mostrare."""
        if self.fpts is not None:
            return f"{self.fpts:.1f}"
        return "N.G." if self.did_not_play else ""


def game_lines(games: list[dict], team: str, player_scores: dict[GameKey, float] | None) -> list[GameLine]:
    """
    Partite della giornata del giocatore con i punteggi. player_scores None = punteggi non (ancora) caricati:
    nessun punteggio e nessun "N.G.", perché non sappiamo se ha giocato.
    Un punteggio presente vale anche se il calendario in cache non dà ancora la partita per conclusa.
    """
    if player_scores is None:
        return [GameLine(g, None) for g in games]
    lines = []
    for g in games:
        fpts = player_scores.get(game_key(g, team))
        lines.append(GameLine(g, fpts, did_not_play=fpts is None and g.get("status") == "final"))
    played = [i for i, line in enumerate(lines) if line.fpts is not None]
    if played:
        best = max(played, key=lambda i: lines[i].fpts)  # A pari punteggio la prima
        lines[best] = GameLine(lines[best].game, lines[best].fpts, best=True)
    return lines


class GameScoresStore:
    """
    Punteggi per partita di una giornata, scaricati una volta e tenuti in memoria (pattern Repository: il popup
    chiede i dati, non sa da dove arrivano). La cache vale finché version() non cambia: l'app passa l'ora
    dell'ultimo aggiornamento dei dati, così dopo un cron i punteggi si riscaricano al tocco successivo.
    Senza rete o senza la RPC (migrazione non eseguita) restituisce None e non salva nulla: si riprova al tocco dopo.
    """

    def __init__(self, rpc: RpcCall, version: Callable[[], Any]):
        self._rpc = rpc
        self._version = version
        self._cache: dict[int, tuple[Any, GameScores]] = {}
        self._lock = threading.Lock()  # Sul web più sessioni condividono lo store

    def cached(self, gameweek: int | None) -> GameScores | None:
        """Punteggi già in memoria e ancora validi, senza rete (None se vanno scaricati)."""
        if gameweek is None:
            return None
        with self._lock:
            entry = self._cache.get(gameweek)
        return entry[1] if entry and entry[0] == self._version() else None

    def get(self, gameweek: int | None) -> GameScores | None:
        """Punteggi della giornata: dalla memoria o dalla RPC (bloccante: chiamare fuori dal loop di Flet)."""
        if gameweek is None:
            return None
        scores = self.cached(gameweek)
        if scores is not None:
            return scores
        version = self._version()
        try:
            scores = parse_scores(self._rpc("game_scores", {"p_gameweek": gameweek}))
        except Exception:
            log.warning("Punteggi per partita della giornata %s non scaricati", gameweek, exc_info=True)
            return None
        with self._lock:
            self._cache[gameweek] = (version, scores)
        return scores
