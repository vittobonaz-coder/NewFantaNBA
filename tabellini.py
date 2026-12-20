"""
Dati della schermata Tabellini (ui_tabellini.py): le statistiche di ogni partita della stagione di un giocatore,
aperta dalla tabella Giocatori e dal dettaglio della card.

- RPC player_games(p_player_id) (sql/2026-12_tabellini_giocatore.sql): partite giocate e DNP in ordine
  cronologico; in memoria fino al prossimo aggiornamento dei dati dell'app, come i punteggi per partita.
- Qui anche i calcoli della schermata: gruppi per giornata, medie, casa/trasferta, media mobile e
  coordinate del grafico. Nessuna interfaccia: la logica si prova senza Flet (tests/test_tabellini.py).
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable

log = logging.getLogger(__name__)

RpcCall = Callable[[str, dict[str, Any]], Any]

MOVING_WINDOW = 5  # Partite della media mobile (la partita stessa e le 4 precedenti)


@dataclass(frozen=True)
class StatColumn:
    """Colonna della tabella: chiave nei dati, intestazione, larghezza; base = visibile senza "Tutte le colonne"."""
    key: str
    label: str
    width: int
    base: bool = False


COLUMNS: list[StatColumn] = [
    StatColumn("min", "MIN", 34, base=True),
    StatColumn("pts", "PTS", 34, base=True),
    StatColumn("reb", "REB", 34, base=True),
    StatColumn("ast", "AST", 34, base=True),
    StatColumn("res", "RIS", 64),
    StatColumn("stl", "STL", 32),
    StatColumn("blk", "BLK", 32),
    StatColumn("tov", "TOV", 32),
    StatColumn("fg", "FG", 48),
    StatColumn("fg3", "3P", 44),
    StatColumn("ft", "TL", 44),
    StatColumn("pm", "+/-", 36),
    StatColumn("fpts", "FP", 44, base=True),
]

# Tiri: "realizzati/tentati" da due colonne dei dati
_SHOTS = {"fg": ("fgm", "fga"), "fg3": ("fg3m", "fg3a"), "ft": ("ftm", "fta")}


@dataclass(frozen=True)
class GameLine:
    """Una partita della stagione del giocatore (giocata o DNP)."""
    gameweek: int | None
    day: date
    team: str
    home: bool
    opponent: str
    own_score: int | None
    opp_score: int | None
    dnp: bool
    stats: dict[str, float] = field(default_factory=dict)  # min, pts, reb, ..., pm, fpts (vuoto per i DNP)

    @classmethod
    def from_json(cls, row: dict[str, Any]) -> "GameLine":
        stats = {k: float(row[k]) for k in ("min", "pts", "reb", "oreb", "dreb", "ast", "stl", "blk", "tov", "pf",
                                             "fgm", "fga", "fg3m", "fg3a", "ftm", "fta", "pm", "fpts")
                 if row.get(k) is not None}
        return cls(row.get("gw"), date.fromisoformat(row["date"]), row.get("team", ""), bool(row.get("home")),
                   row.get("opp", ""), row.get("own"), row.get("opp_score"), bool(row.get("dnp")), stats)

    @property
    def fpts(self) -> float | None:
        return self.stats.get("fpts")

    @property
    def opponent_text(self) -> str:
        return f"{'vs' if self.home else '@'} {self.opponent}"

    @property
    def result_text(self) -> str:
        """"V 120-111" / "S 98-104"; vuoto senza risultato."""
        if self.own_score is None or self.opp_score is None:
            return ""
        outcome = "V" if self.own_score > self.opp_score else "S"
        return f"{outcome} {self.own_score}-{self.opp_score}"

    def text(self, column: StatColumn) -> str:
        """Valore della colonna come testo; "DNP" nella prima colonna delle partite non giocate."""
        if column.key == "res":
            return self.result_text
        if self.dnp:
            return "DNP" if column is COLUMNS[0] else ""
        if column.key in _SHOTS:
            made, tried = (self.stats.get(k) for k in _SHOTS[column.key])
            return "" if made is None or tried is None else f"{made:.0f}/{tried:.0f}"
        value = self.stats.get(column.key)
        if value is None:
            return ""
        if column.key == "fpts":
            return f"{value:.1f}"
        if column.key == "pm":
            return f"{value:+.0f}"
        return f"{value:.0f}"


def parse_games(response: Any) -> list[GameLine]:
    """Risposta della RPC -> partite in ordine cronologico; righe non valide scartate (con log)."""
    if not isinstance(response, dict):
        return []
    games = []
    for row in response.get("games") or []:
        try:
            games.append(GameLine.from_json(row))
        except (KeyError, TypeError, ValueError):
            log.warning("Partita non valida nei tabellini: %r", row, exc_info=True)
    return sorted(games, key=lambda g: g.day)


@dataclass(frozen=True)
class GameweekGroup:
    gameweek: int | None  # None: partite fuori dalle giornate del campionato
    games: list[GameLine]  # Dalla più recente

    @property
    def title(self) -> str:
        return f"Giornata {self.gameweek}" if self.gameweek is not None else "Fuori giornata"


def group_by_gameweek(games: list[GameLine]) -> list[GameweekGroup]:
    """Partite dalla più recente, raggruppate per giornata (gruppi consecutivi, il più recente per primo)."""
    groups: list[GameweekGroup] = []
    for game in reversed(games):
        if groups and groups[-1].gameweek == game.gameweek:
            groups[-1].games.append(game)
        else:
            groups.append(GameweekGroup(game.gameweek, [game]))
    return groups


@dataclass(frozen=True)
class Split:
    """Media FP di un gruppo di partite giocate (es. in casa)."""
    games: int
    fpts: float | None

    @property
    def text(self) -> str:
        return f"{self.fpts:.1f} FP ({self.games})" if self.fpts is not None else "-"


@dataclass(frozen=True)
class Summary:
    played: int
    dnp: int
    averages: dict[str, float]  # Medie a partita giocata: min, pts, reb, ast, fpts
    home: Split
    away: Split


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _split(games: list[GameLine]) -> Split:
    return Split(len(games), _mean([g.fpts for g in games if g.fpts is not None]))


def summarize(games: list[GameLine]) -> Summary:
    """Medie della stagione sulle partite giocate (i DNP contano solo nel loro numero)."""
    played = [g for g in games if not g.dnp]
    averages = {}
    for key in ("min", "pts", "reb", "ast", "fpts"):
        mean = _mean([g.stats[key] for g in played if key in g.stats])
        if mean is not None:
            averages[key] = mean
    return Summary(len(played), len(games) - len(played), averages,
                   _split([g for g in played if g.home]), _split([g for g in played if not g.home]))


@dataclass(frozen=True)
class GameweekScore:
    """Una giornata conclusa: partite della squadra (DNP compresi) e partita migliore, quella che conta."""
    gameweek: int
    games: int
    best: float


@dataclass(frozen=True)
class ScoreByGames:
    """Punteggio di giornata medio nelle giornate con lo stesso numero di partite."""
    games: int
    gameweeks: int
    average: float


@dataclass(frozen=True)
class GameweekStats:
    gameweeks: int
    average: float | None  # Media dei punteggi di giornata
    by_games: list[ScoreByGames]  # Per numero di partite, crescente


def gameweek_scores(games: list[GameLine], current_gw: int | None) -> list[GameweekScore]:
    """
    Punteggio di giornata come nel cron: la partita migliore tra quelle giocate. Solo giornate concluse
    (prima di current_gw: quella in corso ha ancora partite da giocare) e con almeno una partita giocata
    (una giornata di soli DNP dice che non ha giocato, non quanto vale). Fuori giornata: escluse.
    """
    by_gw: dict[int, list[GameLine]] = {}
    for game in games:
        if game.gameweek is not None and (current_gw is None or game.gameweek < current_gw):
            by_gw.setdefault(game.gameweek, []).append(game)
    scores = []
    for gw, gw_games in sorted(by_gw.items()):
        played = [g.fpts for g in gw_games if not g.dnp and g.fpts is not None]
        if played:
            scores.append(GameweekScore(gw, len(gw_games), max(played)))
    return scores


def gameweek_stats(games: list[GameLine], current_gw: int | None) -> GameweekStats:
    """Media dei punteggi di giornata, in tutto e per numero di partite nella giornata."""
    scores = gameweek_scores(games, current_gw)
    groups: dict[int, list[float]] = {}
    for score in scores:
        groups.setdefault(score.games, []).append(score.best)
    by_games = [ScoreByGames(n, len(values), sum(values) / len(values)) for n, values in sorted(groups.items())]
    return GameweekStats(len(scores), _mean([s.best for s in scores]), by_games)


def moving_average(values: list[float], window: int = MOVING_WINDOW) -> list[float]:
    """Media della partita e delle precedenti, fino a window partite (all'inizio su quelle che ci sono)."""
    return [sum(values[max(0, i - window + 1):i + 1]) / (i + 1 - max(0, i - window + 1))
            for i in range(len(values))]


def chart_points(values: list[float], width: float, height: float, top: float) -> list[tuple[float, float]]:
    """
    Coordinate dei punti nel grafico: x distribuite sulla larghezza (un punto solo al centro), y da 0 (in basso)
    a top (in alto); il canvas ha l'origine in alto a sinistra.
    """
    if not values:
        return []
    step = width / (len(values) - 1) if len(values) > 1 else 0
    x0 = 0 if len(values) > 1 else width / 2
    top = top or 1
    return [(x0 + i * step, height - max(0.0, min(v, top)) / top * height) for i, v in enumerate(values)]


Y_STEPS = (5, 10, 20, 25, 50, 100)  # Passi "tondi" dell'asse y
MAX_Y_LINES = 8                     # Linee orizzontali sopra lo zero, al massimo


def y_ticks(values: list[float]) -> list[float]:
    """
    Valori dell'asse y, da 0 al primo multiplo del passo sopra il massimo: il passo più piccolo tra Y_STEPS con
    non più di MAX_Y_LINES linee (es. massimo 61 -> 0, 10, ..., 70). L'ultimo valore è il massimo del grafico.
    """
    highest = max(max(values, default=0), 1)
    step = next((s for s in Y_STEPS if -(-highest // s) <= MAX_Y_LINES), Y_STEPS[-1])
    lines = max(2, int(-(-highest // step)))
    return [float(step * i) for i in range(lines + 1)]


@dataclass(frozen=True)
class GameweekSpan:
    """Partite consecutive della stessa giornata nel grafico (indici dei punti, first e last compresi)."""
    gameweek: int | None
    first: int
    last: int

    @property
    def label(self) -> str:
        return f"G{self.gameweek}" if self.gameweek is not None else "-"


def gameweek_spans(gameweeks: list[int | None]) -> list[GameweekSpan]:
    """Tratti del grafico per giornata, per i divisori verticali e le etichette dell'asse x."""
    spans: list[GameweekSpan] = []
    for i, gw in enumerate(gameweeks):
        if spans and spans[-1].gameweek == gw:
            spans[-1] = GameweekSpan(gw, spans[-1].first, i)
        else:
            spans.append(GameweekSpan(gw, i, i))
    return spans


def gameweek_bests(values: list[float], spans: list[GameweekSpan]) -> set[int]:
    """
    Indici delle partite che contano per la giornata: come nel cron, a un giocatore resta la partita migliore
    della giornata (a pari punteggio la prima). Le partite fuori giornata non contano.
    """
    return {max(range(s.first, s.last + 1), key=lambda i: (values[i], -i))
            for s in spans if s.gameweek is not None}


def nearest_index(xs: list[float], x: float) -> int | None:
    """Indice del punto più vicino in orizzontale a x (il tocco sul grafico); None senza punti."""
    if not xs:
        return None
    return min(range(len(xs)), key=lambda i: abs(xs[i] - x))


PX_PER_GAME = 16  # Spazio minimo per partita: con tante partite il grafico si allarga e scorre


def chart_width(games: int, available: float, px_per_game: float = PX_PER_GAME) -> float:
    """Larghezza dell'area dei punti: quella disponibile, o di più se le partite non ci stanno (si scorre)."""
    return max(available, games * px_per_game)


def bubble_position(x: float, y: float, bubble_w: float, bubble_h: float, view_left: float, view_right: float,
                    gap: float = 10) -> tuple[float, float]:
    """
    Angolo in alto a sinistra del fumetto del punto (x, y): centrato sopra il punto e dentro la parte visibile
    del grafico (view_left-view_right, che cambia scorrendo); sotto il punto se sopra non c'è spazio.
    """
    left = min(max(view_left, x - bubble_w / 2), max(view_left, view_right - bubble_w))
    top = y - gap - bubble_h
    return left, (top if top >= 0 else y + gap)


class PlayerGamesStore:
    """
    Tabellini dei giocatori, scaricati una volta e tenuti in memoria (pattern Repository: la schermata chiede
    i dati, non sa da dove arrivano). La cache vale finché version() non cambia (ora dell'ultimo
    aggiornamento dei dati). Senza rete o senza la RPC restituisce None e non salva nulla: si riprova dopo.
    """

    def __init__(self, rpc: RpcCall, version: Callable[[], Any]):
        self._rpc = rpc
        self._version = version
        self._cache: dict[int, tuple[Any, list[GameLine]]] = {}
        self._lock = threading.Lock()  # Sul web più sessioni condividono lo store

    def get(self, player_id: int) -> list[GameLine] | None:
        """Partite del giocatore: dalla memoria o dalla RPC (bloccante: chiamare fuori dal loop di Flet)."""
        version = self._version()
        with self._lock:
            entry = self._cache.get(player_id)
        if entry and entry[0] == version:
            return entry[1]
        try:
            response = self._rpc("player_games", {"p_player_id": player_id})
        except Exception:
            log.warning("Tabellini del giocatore %s non scaricati", player_id, exc_info=True)
            return None
        if not isinstance(response, dict):
            return None
        games = parse_games(response)
        with self._lock:
            self._cache[player_id] = (version, games)
        return games
