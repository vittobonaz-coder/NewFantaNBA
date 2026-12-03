"""
Tabella Giocatori lato app: dati della RPC players_table (sql/2026-12_tabella_giocatori.sql) come oggetti,
con le colonne che l'app aggiunge dai dati già in cache (infortuni, fanta-squadre, partite della prossima
giornata), più filtri, ordinamento e pagine. Nessuna interfaccia qui (la vista è in ui_giocatori.py).

Cache: data/players_table.json con la versione; la RPC rimanda i dati solo se la versione è cambiata
(una volta al giorno, dopo il cron), quindi riaprire la schermata non riscarica nulla.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable

from fanta_obj import Player
from nomi import normalize_name

log = logging.getLogger(__name__)

RpcCall = Callable[[str, dict[str, Any]], Any]
PAGE_SIZE = 50  # Righe per pagina: tutte insieme sarebbero migliaia di celle da spedire al browser


@dataclass(frozen=True)
class Column:
    """Colonna della tabella: chiave in PlayerLine, intestazione, decimali, se è tra le essenziali."""
    key: str
    label: str
    tooltip: str
    decimals: int | None = 1      # None = testo
    essential: bool = False


COLUMNS: tuple[Column, ...] = (
    Column("name", "Giocatore", "Nome del giocatore", None, True),
    Column("pos", "POS", "Ruolo: G guardia, A ala, C centro", None, True),
    Column("team", "TEAM", "Squadra NBA (dell'ultima partita giocata)", None, True),
    Column("fpts", "FPTS", "Media del fanta-punteggio per partita giocata", 1, True),
    Column("fpts_gw", "FPTS/GW", "Media del punteggio valido a fine giornata (la migliore partita della giornata)", 1, True),
    Column("form", "FORMA", "Media FPTS delle partite degli ultimi 14 giorni", 1, True),
    Column("range", "RANGE", "FPTS peggiore e migliore in una singola partita NBA della stagione (si ordina per il migliore)", None, True),
    Column("next_games", "NEXT", "Partite della squadra NBA nella prossima giornata", 0, True),
    Column("gp", "GP", "Partite giocate", 0, True),
    Column("min", "MIN", "Minuti a partita", 1, True),
    Column("pts", "PTS", "Punti a partita"),
    Column("reb", "REB", "Rimbalzi a partita"),
    Column("ast", "AST", "Assist a partita"),
    Column("stl", "STL", "Palle rubate a partita"),
    Column("blk", "BLK", "Stoppate a partita"),
    Column("tov", "TOV", "Palle perse a partita"),
    Column("fgm", "FGM", "Tiri realizzati a partita"),
    Column("fga", "FGA", "Tiri tentati a partita"),
    Column("fg3m", "3PM", "Tiri da 3 realizzati a partita"),
    Column("fg3a", "3PA", "Tiri da 3 tentati a partita"),
    Column("ftm", "FTM", "Liberi realizzati a partita"),
    Column("fta", "FTA", "Liberi tentati a partita"),
    Column("pm", "+/-", "Plus/minus a partita"),
    Column("dd2", "DD2", "Doppie doppie (totale)", 0),
    Column("td3", "TD3", "Triple doppie (totale)", 0),
    Column("inj", "INJ", "Infortunio: OUT fuori, DTD in dubbio", None, True),
    Column("fteam", "FTEAM", "Fanta-squadra (vuoto = free agent)", None, True),
)
COLUMNS_BY_KEY = {c.key: c for c in COLUMNS}
STAT_KEYS = ("gp", "min", "pts", "reb", "ast", "stl", "blk", "tov", "fgm", "fga", "fg3m", "fg3a", "ftm", "fta",
             "pm", "dd2", "td3", "fpts", "fpts_gw", "low", "high", "form")


@dataclass(frozen=True)
class PlayerLine:
    """Una riga della tabella. Le statistiche sono None per chi non ha ancora giocato."""
    id: int
    name: str
    pos: str
    team: str
    stats: dict[str, float | None] = field(default_factory=dict)
    inj: str = ""
    fteam: str = ""
    next_games: int | None = None

    @property
    def free_agent(self) -> bool:
        return not self.fteam

    @property
    def roles(self) -> set[str]:
        return set(self.pos.split("/")) if self.pos else set()

    def value(self, key: str) -> Any:
        """Valore della colonna key (per mostrarla e ordinarla). RANGE si ordina per il migliore (high)."""
        if key in ("name", "pos", "team", "inj", "fteam"):
            return getattr(self, key)
        if key == "next_games":
            return self.next_games
        if key == "range":
            return self.stats.get("high")
        return self.stats.get(key)

    def text(self, column: Column) -> str:
        """Testo della cella."""
        if column.key == "range":
            low, high = self.stats.get("low"), self.stats.get("high")
            return f"{low:.1f}–{high:.1f}" if low is not None and high is not None else ""
        value = self.value(column.key)
        if value is None or value == "":
            return ""
        if column.decimals is None:
            return str(value)
        return f"{float(value):.{column.decimals}f}"


def parse_players(data: dict[str, Any]) -> list[PlayerLine]:
    """Giocatori dal JSON della RPC (data.players), con i ruoli nei codici dell'app (G, A, C)."""
    lines = []
    for p in data.get("players") or []:
        stats = {k: (float(p[k]) if p.get(k) is not None else None) for k in STAT_KEYS}
        lines.append(PlayerLine(id=int(p["id"]), name=p.get("name") or "", team=p.get("team") or "",
                                pos=Player(position=p.get("pos") or "").position, stats=stats))
    return lines


def enrich(lines: list[PlayerLine], injuries: dict[int, str], owners: dict[int, str],
           next_games: dict[str, int] | None) -> list[PlayerLine]:
    """
    Aggiunge le colonne calcolate dall'app: INJ (etichetta OUT/DTD), FTEAM (fanta-squadra) e NEXT (partite della
    squadra NBA nella prossima giornata; None se la giornata non è nota).
    """
    return [replace(line, inj=injuries.get(line.id, ""), fteam=owners.get(line.id, ""),
                    next_games=None if next_games is None else next_games.get(line.team, 0))
            for line in lines]


@dataclass(frozen=True)
class PlayerFilter:
    """Filtri della tabella: testo nel nome, ruolo (G/A/C o None = tutti), solo free agent."""
    text: str = ""
    role: str | None = None
    free_only: bool = False

    def matches(self, line: PlayerLine) -> bool:
        if self.free_only and not line.free_agent:
            return False
        if self.role and self.role not in line.roles:
            return False
        return not self.text or normalize_name(self.text) in normalize_name(line.name)


def query(lines: list[PlayerLine], flt: PlayerFilter, sort_key: str, descending: bool) -> list[PlayerLine]:
    """Righe filtrate e ordinate; i valori mancanti (chi non ha giocato) vanno sempre in fondo."""
    rows = [line for line in lines if flt.matches(line)]
    present = [r for r in rows if r.value(sort_key) not in (None, "")]
    missing = [r for r in rows if r.value(sort_key) in (None, "")]

    def key(r: PlayerLine):
        v = r.value(sort_key)
        return normalize_name(v) if isinstance(v, str) else v

    present.sort(key=key, reverse=descending)
    missing.sort(key=lambda r: normalize_name(r.name))
    return present + missing


def page_count(total: int, size: int = PAGE_SIZE) -> int:
    return max(1, -(-total // size))  # divisione arrotondata per eccesso


def page(rows: list[PlayerLine], index: int, size: int = PAGE_SIZE) -> list[PlayerLine]:
    """Righe della pagina index (0 = prima), con l'indice riportato nell'intervallo valido."""
    index = min(max(index, 0), page_count(len(rows), size) - 1)
    return rows[index * size:(index + 1) * size]


class PlayersTableStore:
    """
    Tabella dal database con cache locale (pattern Repository: la vista chiede i dati, non sa da dove arrivano).
    load() restituisce la risposta della RPC {version, data, updated_at}: dalla cache se la versione non è
    cambiata, altrimenti scaricata e salvata. Senza rete usa la cache, se c'è.
    """

    def __init__(self, path: Path, rpc: RpcCall,
                 read_json: Callable[[Path, Any], Any], write_json: Callable[[Path, Any], None]):
        self.path = path
        self._rpc = rpc
        self._read = read_json
        self._write = write_json

    def load(self) -> dict[str, Any]:
        cached = self._read(self.path, None)
        cached = cached if isinstance(cached, dict) and cached.get("data") else None
        try:
            response = self._rpc("players_table", {"p_version": cached["version"] if cached else None})
        except Exception:
            if cached:
                log.warning("Tabella Giocatori dalla cache: aggiornamento non riuscito", exc_info=True)
                return cached
            raise
        if not response:
            raise ValueError("Tabella giocatori non ancora disponibile")
        if response.get("data") is None:
            if cached:
                return cached  # Versione invariata: vale la cache
            response = self._rpc("players_table", {"p_version": None})  # Cache illeggibile: tutto da capo
        self._write(self.path, response)
        return response
