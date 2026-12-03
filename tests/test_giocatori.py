"""Tabella Giocatori lato app (giocatori.py): lettura, colonne calcolate, filtri, ordinamento, cache."""
from pathlib import Path

from giocatori import COLUMNS_BY_KEY, PlayerFilter, PlayersTableStore, enrich, page, page_count, parse_players, query

DATA = {"last_date": "2026-12-02", "players": [
    {"id": 1, "name": "Luka Dončić", "pos": "Guard", "team": "LAL", "gp": 20, "fpts": 55.4, "fpts_gw": 60.1,
     "low": 30.0, "high": 80.5, "form": 58.0, "min": 36.2, "dd2": 12, "td3": 4},
    {"id": 2, "name": "Rudy Gobert", "pos": "C", "team": "MIN", "gp": 19, "fpts": 30.0, "low": 12.0, "high": 45.0},
    {"id": 3, "name": "Rookie Zero", "pos": "Forward-Center", "team": "BOS", "gp": 0},
]}


def lines():
    return enrich(parse_players(DATA), injuries={2: "DTD"}, owners={1: "Freezer"}, next_games={"LAL": 3, "MIN": 2})


def test_lettura_e_colonne_calcolate():
    luka, rudy, rookie = lines()
    assert luka.pos == "G" and rookie.pos == "A/C"           # ruoli nei codici dell'app
    assert luka.fteam == "Freezer" and not luka.free_agent and rudy.free_agent
    assert rudy.inj == "DTD" and luka.next_games == 3 and rookie.next_games == 0
    assert luka.text(COLUMNS_BY_KEY["range"]) == "30.0–80.5"
    assert luka.text(COLUMNS_BY_KEY["gp"]) == "20" and luka.text(COLUMNS_BY_KEY["fpts"]) == "55.4"
    assert rookie.text(COLUMNS_BY_KEY["fpts"]) == ""


def test_prossima_giornata_sconosciuta():
    assert all(r.next_games is None for r in enrich(parse_players(DATA), {}, {}, None))


def test_filtri():
    assert [r.id for r in query(lines(), PlayerFilter(free_only=True), "fpts", True)] == [2, 3]
    assert [r.id for r in query(lines(), PlayerFilter(role="C"), "fpts", True)] == [2, 3]
    assert [r.id for r in query(lines(), PlayerFilter(text="doncic"), "fpts", True)] == [1]


def test_ordinamento_con_valori_mancanti_in_fondo():
    assert [r.id for r in query(lines(), PlayerFilter(), "fpts", True)] == [1, 2, 3]
    assert [r.id for r in query(lines(), PlayerFilter(), "fpts", False)] == [2, 1, 3]
    assert [r.id for r in query(lines(), PlayerFilter(), "range", True)] == [1, 2, 3]
    assert [r.id for r in query(lines(), PlayerFilter(), "name", False)] == [1, 3, 2]


def test_pagine():
    rows = list(range(120))
    assert page_count(120, 50) == 3 and page_count(0, 50) == 1
    assert page(rows, 2, 50) == list(range(100, 120)) and page(rows, 9, 50) == list(range(100, 120))


class FakeFiles:
    def __init__(self, content=None):
        self.content, self.writes = content, 0

    def read(self, path, default):
        return self.content if self.content is not None else default

    def write(self, path, data):
        self.content, self.writes = data, self.writes + 1


def store(files, rpc):
    return PlayersTableStore(Path("x.json"), rpc, files.read, files.write)


def test_cache_usata_se_la_versione_non_cambia():
    files = FakeFiles({"version": "v1", "data": DATA})
    calls = []
    result = store(files, lambda n, a: calls.append(a) or {"version": "v1"}).load()
    assert result["data"] == DATA and calls == [{"p_version": "v1"}] and files.writes == 0


def test_versione_nuova_scaricata_e_salvata():
    files = FakeFiles({"version": "v1", "data": DATA})
    result = store(files, lambda n, a: {"version": "v2", "data": {"players": []}}).load()
    assert result["version"] == "v2" and files.writes == 1


def test_senza_rete_usa_la_cache():
    files = FakeFiles({"version": "v1", "data": DATA})

    def offline(name, args):
        raise OSError("rete assente")

    assert store(files, offline).load()["data"] == DATA
