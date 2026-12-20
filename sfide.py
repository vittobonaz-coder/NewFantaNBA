"""
Dati della schermata della sfida (ui_sfida.py), aperta toccando una sfida nel Calendario Lega: formazioni e
punteggi delle due squadre in quella giornata.

- Giornata in corso: formazioni già in cache (parte lineups dello snapshot), nessuna richiesta.
- Giornate passate: RPC gameweek_lineups(p_gameweek) (sql/2026-12_formazioni_giornata.sql), tutte le squadre
  della giornata in una richiesta; in memoria fino al prossimo aggiornamento dei dati dell'app (i punteggi
  cambiano solo con il cron), come i punteggi per partita (punteggi_partita.py).
- Giornate future: non si aprono (e il database non le restituisce): formazioni segrete fino all'inizio.
Nessuna interfaccia qui: la logica si prova senza Flet (tests/test_sfide.py).
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any, Callable

from fanta_obj import Team
from league_cache import lineup_state

log = logging.getLogger(__name__)

RpcCall = Callable[[str, dict[str, Any]], Any]
TeamLoader = Callable[[str, int], "Team | None"]  # (nome squadra, giornata) -> squadra dalla cache locale


@dataclass(frozen=True)
class Matchup:
    """Una sfida del Calendario Lega (riga di matchups in calendar.json)."""
    gameweek: int
    home: str
    away: str
    home_score: float
    away_score: float
    has_scores: bool  # Giocata o con punteggi: altrimenti al posto del risultato si mostra "vs"

    @classmethod
    def from_calendar(cls, gameweek: int, row: dict) -> "Matchup":
        home_score, away_score = float(row.get("home_score") or 0.0), float(row.get("away_score") or 0.0)
        return cls(gameweek, row.get("home_team", ""), row.get("away_team", ""), home_score, away_score,
                   bool(row.get("was_played")) or home_score > 0 or away_score > 0)

    @property
    def score_text(self) -> str:
        return f"{self.home_score:.2f} - {self.away_score:.2f}" if self.has_scores else " vs "


def can_open(gameweek: int, current_gw: int | None) -> bool:
    """Si apre solo la giornata in corso o una passata (prima del campionato nessuna)."""
    return current_gw is not None and gameweek <= current_gw


class LeagueRounds:
    """
    Calendario Lega visto dalla schermata della sfida: giornate apribili, sfide di una giornata e
    "segui la squadra" (cambiando giornata si apre la sfida della squadra che si stava guardando).
    """

    def __init__(self, calendar: list[dict], current_gw: int | None):
        self._rounds = {r["round_number"]: r for r in calendar if r.get("round_number") is not None}
        self.gameweeks: list[int] = sorted(gw for gw in self._rounds if can_open(gw, current_gw))

    def matchups(self, gameweek: int) -> list[Matchup]:
        rows = (self._rounds.get(gameweek) or {}).get("matchups") or []
        return [Matchup.from_calendar(gameweek, m) for m in rows]

    def follow(self, gameweek: int, team: str) -> tuple[int, int]:
        """(indice della sfida, lato 0=casa / 1=trasferta) della squadra in quella giornata; (0, 0) se non gioca."""
        for i, m in enumerate(self.matchups(gameweek)):
            if team in (m.home, m.away):
                return i, 0 if m.home == team else 1
        return 0, 0


def teams_from_response(response: Any) -> dict[str, Team]:
    """
    Risposta della RPC (stessa forma della parte lineups dello snapshot) -> {nome squadra: Team}.
    Le squadre senza una rosa completa (es. giornate vecchie senza formazione salvata) restano fuori.
    """
    if not isinstance(response, dict) or response.get("gameweek") is None:
        return {}
    gameweek = response["gameweek"]
    rows, lineups = response.get("rows") or [], response.get("lineups") or {}
    teams: dict[str, Team] = {}
    for t in response.get("teams") or []:
        team_rows = [r for r in rows if r.get("fanta_team_id") == t.get("id")]
        if not team_rows:
            continue
        try:
            team = Team(t["name"], gameweek=gameweek)
            team.apply_state(lineup_state(t["name"], gameweek, team_rows, lineups.get(t["id"])))
        except (KeyError, TypeError, ValueError):
            log.warning("Formazione non valida per %s nella giornata %s", t.get("name"), gameweek, exc_info=True)
            continue
        if team.is_valid_roster():
            teams[t["name"]] = team
    return teams


class MatchupLineupsStore:
    """
    Formazioni delle squadre di una giornata (pattern Repository: la schermata chiede le squadre, non sa da dove
    arrivano). La giornata in corso dalla cache locale; le passate dalla RPC, tenute in memoria finché version()
    non cambia (l'app passa l'ora dell'ultimo aggiornamento dei dati). Senza rete o senza la RPC (migrazione non
    eseguita) le giornate passate restano None e non si salva nulla: si riprova al tocco dopo.
    In memoria resta la risposta, non le squadre: ogni get crea Team nuovi, perché il Court li modifica e sul web
    lo store è condiviso tra le sessioni.
    """

    def __init__(self, rpc: RpcCall, version: Callable[[], Any], load_team: TeamLoader,
                 current_gw: int | None):
        self._rpc = rpc
        self._version = version
        self._load_team = load_team
        self.current_gw = current_gw
        self._cache: dict[int, tuple[Any, dict]] = {}
        self._lock = threading.Lock()  # Sul web le sessioni chiamano get da thread diversi

    def needs_download(self, gameweek: int) -> bool:
        """True se aprire la giornata richiede una richiesta (per mostrare lo spinner)."""
        if gameweek == self.current_gw:
            return False
        with self._lock:
            entry = self._cache.get(gameweek)
        return not (entry and entry[0] == self._version())

    def get(self, matchup: Matchup) -> tuple[Team | None, Team | None] | None:
        """
        Squadre di casa e in trasferta della sfida (None per una squadra senza formazione).
        None se la giornata non si può aprire o non è scaricabile ora. Bloccante: chiamare fuori dal loop di Flet.
        """
        gw = matchup.gameweek
        if not can_open(gw, self.current_gw):
            return None
        if gw == self.current_gw:
            return self._load_team(matchup.home, gw), self._load_team(matchup.away, gw)
        response = self._past_gameweek(gw)
        if response is None:
            return None
        teams = teams_from_response(response)
        return teams.get(matchup.home), teams.get(matchup.away)

    def _past_gameweek(self, gameweek: int) -> dict | None:
        """Risposta della RPC per la giornata: dalla memoria o dalla rete; None se non disponibile."""
        version = self._version()
        with self._lock:
            entry = self._cache.get(gameweek)
        if entry and entry[0] == version:
            return entry[1]
        try:
            response = self._rpc("gameweek_lineups", {"p_gameweek": gameweek})
        except Exception:
            log.warning("Formazioni della giornata %s non scaricate", gameweek, exc_info=True)
            return None
        if not isinstance(response, dict):  # null: giornata non visibile per il database
            return None
        with self._lock:
            self._cache[gameweek] = (version, response)
        return response
