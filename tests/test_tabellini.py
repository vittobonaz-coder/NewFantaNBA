"""Test di tabellini: lettura della risposta, gruppi per giornata, medie, media mobile, grafico e cache."""
from datetime import date

import pytest

from tabellini import (COLUMNS, bubble_position, chart_width, GameLine, PlayerGamesStore, chart_points, gameweek_bests, gameweek_spans, gameweek_stats, group_by_gameweek,
                       moving_average, nearest_index, parse_games, summarize, y_ticks)


def game(gw, day, home=True, fpts=40.0, dnp=False, **stats):
    row = {"gw": gw, "date": day, "team": "DEN", "home": home, "opp": "LAL", "own": 120, "opp_score": 111,
           "dnp": dnp}
    if not dnp:
        row.update({"min": 34, "pts": 25, "reb": 10, "ast": 8, "fgm": 9, "fga": 17, "pm": -3, "fpts": fpts}, **stats)
    return row


RESPONSE = {"player_id": 1, "games": [
    game(7, "2026-12-05", home=False, fpts=30.0),
    game(6, "2026-11-28", fpts=50.0),
    game(7, "2026-12-03", dnp=True),
    game(8, "2026-12-09", fpts=60.0),
    {"gw": 8, "date": "non-una-data"},  # Scartata
]}


def col(key):
    return next(c for c in COLUMNS if c.key == key)


def test_parse_ordine_cronologico_e_righe_non_valide():
    games = parse_games(RESPONSE)
    assert [g.day for g in games] == [date(2026, 11, 28), date(2026, 12, 3), date(2026, 12, 5), date(2026, 12, 9)]
    assert parse_games(None) == [] and parse_games({"games": None}) == []


def test_testi_delle_colonne():
    played, dnp = GameLine.from_json(game(6, "2026-11-28", home=False)), GameLine.from_json(game(6, "2026-11-30", dnp=True))
    assert played.opponent_text == "@ LAL" and played.result_text == "V 120-111"
    assert played.text(col("fg")) == "9/17" and played.text(col("pm")) == "-3" and played.text(col("fpts")) == "40.0"
    assert played.text(col("stl")) == ""  # Dato mancante
    assert dnp.text(COLUMNS[0]) == "DNP" and dnp.text(col("pts")) == "" and dnp.fpts is None


def test_gruppi_per_giornata_dal_piu_recente():
    groups = group_by_gameweek(parse_games(RESPONSE))
    assert [g.gameweek for g in groups] == [8, 7, 6]
    assert [g.day.day for g in groups[1].games] == [5, 3]
    assert groups[0].title == "Giornata 8"
    assert group_by_gameweek(parse_games({"games": [game(None, "2026-10-10")]}))[0].title == "Fuori giornata"


def test_riepilogo_esclude_i_dnp_dalle_medie():
    s = summarize(parse_games(RESPONSE))
    assert (s.played, s.dnp) == (3, 1)
    assert s.averages["fpts"] == pytest.approx((30 + 50 + 60) / 3)
    assert (s.home.games, s.home.fpts) == (2, 55.0)
    assert (s.away.games, s.away.fpts) == (1, 30.0)
    assert summarize([]).home.text == "-"


def test_media_mobile():
    assert moving_average([10, 20, 30, 40, 50, 60], window=5) == [10, 15, 20, 25, 30, 40]
    assert moving_average([]) == []


def test_coordinate_del_grafico():
    assert chart_points([0, 20, 40], width=100, height=50, top=40) == [(0, 50), (50, 25), (100, 0)]
    assert chart_points([20], width=100, height=50, top=40) == [(50, 25)]  # Un punto solo: al centro
    assert chart_points([-5], width=100, height=50, top=40) == [(50, 50)]  # Negativi sulla linea dello zero


class FakeRpc:
    def __init__(self, response=RESPONSE, fail=False):
        self.calls, self.response, self.fail = 0, response, fail

    def __call__(self, name, args):
        assert name == "player_games" and args == {"p_player_id": 1}
        self.calls += 1
        if self.fail:
            raise OSError("rete assente")
        return self.response


def test_store_una_richiesta_poi_memoria_e_nuova_versione():
    rpc, version = FakeRpc(), ["v1"]
    store = PlayerGamesStore(rpc, lambda: version[0])
    assert len(store.get(1)) == 4 and len(store.get(1)) == 4 and rpc.calls == 1
    version[0] = "v2"
    store.get(1)
    assert rpc.calls == 2


@pytest.mark.parametrize("rpc", [FakeRpc(fail=True), FakeRpc(response=None)])
def test_store_senza_rete_o_senza_funzione_nessuna_cache(rpc):
    store = PlayerGamesStore(rpc, lambda: "v1")
    assert store.get(1) is None and store.get(1) is None and rpc.calls == 2


def test_colonna_risultato_anche_per_i_dnp():
    assert GameLine.from_json(game(6, "2026-11-30", dnp=True)).text(col("res")) == "V 120-111"


@pytest.mark.parametrize("values, expected", [
    ([12, 61], [0, 10, 20, 30, 40, 50, 60, 70]),
    ([12, 48], [0, 10, 20, 30, 40, 50]),
    ([3, 8], [0, 5, 10]),                      # Almeno due linee sopra lo zero
    ([], [0, 5, 10]),
    ([130], [0, 20, 40, 60, 80, 100, 120, 140]),
])
def test_valori_asse_y(values, expected):
    assert y_ticks(values) == expected


def test_tratti_per_giornata_e_punto_piu_vicino():
    spans = gameweek_spans([6, 6, 7, 8, 8, 8])
    assert [(s.gameweek, s.first, s.last) for s in spans] == [(6, 0, 1), (7, 2, 2), (8, 3, 5)]
    assert spans[0].label == "G6" and gameweek_spans([None])[0].label == "-"
    assert nearest_index([0, 50, 100], 70) == 1 and nearest_index([0, 50, 100], 80) == 2
    assert nearest_index([], 10) is None


def test_larghezza_del_grafico_e_fumetto():
    assert chart_width(10, 300) == 300 and chart_width(40, 300) == 640
    assert bubble_position(100, 80, 60, 30, 0, 400) == (70, 40)     # Sopra, centrato
    assert bubble_position(10, 80, 60, 30, 0, 400) == (0, 40)       # Bordo sinistro
    assert bubble_position(390, 80, 60, 30, 0, 400) == (340, 40)    # Bordo destro
    assert bubble_position(100, 20, 60, 30, 0, 400) == (70, 30)     # Niente spazio sopra: sotto il punto
    assert bubble_position(210, 80, 60, 30, 200, 500) == (200, 40)  # Grafico scorso: bordo della parte visibile


def test_gameweek_bests_partita_migliore_della_giornata():
    """Conta la migliore di ogni giornata (a pari punteggio la prima); fuori giornata nessuna."""
    values = [20.0, 35.0, 10.0, 18.0, 18.0, 40.0]
    spans = gameweek_spans([1, 1, 1, 2, 2, None])
    assert gameweek_bests(values, spans) == {1, 3}


def test_gameweek_stats_per_numero_di_partite():
    """
    Vale la migliore della giornata; i DNP contano tra le partite della giornata ma non nel punteggio.
    Escluse: la giornata in corso (8), quelle di soli DNP (3) e le partite fuori giornata.
    """
    games = parse_games({"games": [
        game(1, "2026-10-20", fpts=30.0), game(1, "2026-10-22", fpts=50.0),                 # 2 partite: 50
        game(2, "2026-10-27", fpts=40.0), game(2, "2026-10-29", dnp=True),                  # 2 partite: 40
        game(3, "2026-11-03", dnp=True),                                                    # solo DNP: esclusa
        game(4, "2026-11-10", fpts=20.0), game(4, "2026-11-11", fpts=60.0),
        game(4, "2026-11-13", fpts=35.0),                                                   # 3 partite: 60
        game(None, "2026-12-01", fpts=90.0),                                                # fuori giornata
        game(8, "2026-12-15", fpts=80.0),                                                   # in corso
    ]})
    stats = gameweek_stats(games, current_gw=8)
    assert stats.gameweeks == 3
    assert stats.average == pytest.approx(50.0)
    assert [(r.games, r.gameweeks, r.average) for r in stats.by_games] == [(2, 2, 45.0), (3, 1, 60.0)]


def test_gameweek_stats_senza_giornate_concluse():
    stats = gameweek_stats(parse_games({"games": [game(1, "2026-10-20")]}), current_gw=1)
    assert stats.gameweeks == 0 and stats.average is None and stats.by_games == []
