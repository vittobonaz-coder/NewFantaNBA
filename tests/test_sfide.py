"""Test di sfide: quali sfide si aprono, squadre dalla risposta della RPC e cache dello store."""
import pytest

import app_paths
from fanta_obj import ROSTER_SIZE
from sfide import LeagueRounds, Matchup, MatchupLineupsStore, can_open, teams_from_response


@pytest.fixture(autouse=True)
def cartella_dati(tmp_path, monkeypatch):
    """Team calcola il percorso del suo file: niente scritture nella cartella data/ vera."""
    monkeypatch.setattr(app_paths, "data_dir", lambda: tmp_path)


def rows(team_id: str, first_id: int, score: float | None = 10.0) -> list[dict]:
    """Rosa completa: slot 0-4 titolari, 5 sesto, 6-9 panchina, 10-14 riserve."""
    roles = ["STARTER"] * 5 + ["SIXTH"] + ["BENCH"] * 4 + ["RESERVE"] * 5
    return [{"fanta_team_id": team_id, "gameweek": 3, "nba_player_id": first_id + i, "slot": i,
             "score": score, "player_name": f"Giocatore {first_id + i}", "role": role,
             "target_date": "2026-11-20", "entered_game": True, "auto_sub": None,
             "nba_players": {"nba_team": "BOS", "position": "G"}}
            for i, role in enumerate(roles)]


RESPONSE = {
    "gameweek": 3,
    "teams": [{"id": "a", "name": "Alfa"}, {"id": "b", "name": "Beta"}, {"id": "c", "name": "Gamma"}],
    "rows": rows("a", 100) + rows("b", 200, score=None) + rows("c", 300)[:10],  # Gamma: rosa incompleta
    "lineups": {"a": "3-1-1", "b": "2-2-1"},
}

MATCHUP = Matchup.from_calendar(3, {"home_team": "Alfa", "away_team": "Beta", "home_score": 92.5,
                                    "away_score": 0, "was_played": True})


def test_matchup_dal_calendario():
    assert MATCHUP.score_text == "92.50 - 0.00"
    future = Matchup.from_calendar(9, {"home_team": "Alfa", "away_team": "Beta"})
    assert future.score_text == " vs " and not future.has_scores


@pytest.mark.parametrize("gameweek, current, expected", [
    (3, 5, True),     # Passata
    (5, 5, True),     # In corso
    (6, 5, False),    # Futura (anche con i cambi aperti): formazioni segrete
    (1, None, False), # Prima del campionato
])
def test_can_open(gameweek, current, expected):
    assert can_open(gameweek, current) is expected


CALENDAR = [
    {"round_number": gw, "matchups": [
        {"home_team": "Alfa", "away_team": "Beta"} if gw % 2 else {"home_team": "Beta", "away_team": "Gamma"},
        {"home_team": "Gamma", "away_team": "Delta"} if gw % 2 else {"home_team": "Delta", "away_team": "Alfa"},
    ]}
    for gw in range(1, 6)
]


def test_league_rounds_solo_giornate_apribili():
    assert LeagueRounds(CALENDAR, current_gw=3).gameweeks == [1, 2, 3]
    assert LeagueRounds(CALENDAR, current_gw=None).gameweeks == []
    assert [m.home for m in LeagueRounds(CALENDAR, 3).matchups(2)] == ["Beta", "Delta"]
    assert LeagueRounds(CALENDAR, 3).matchups(99) == []


@pytest.mark.parametrize("gameweek, team, expected", [
    (1, "Alfa", (0, 0)),   # Casa nella prima sfida
    (2, "Alfa", (1, 1)),   # Trasferta nella seconda
    (2, "Gamma", (0, 1)),
    (1, "Omega", (0, 0)),  # Non gioca: prima sfida, squadra di casa
])
def test_league_rounds_segue_la_squadra(gameweek, team, expected):
    assert LeagueRounds(CALENDAR, 5).follow(gameweek, team) == expected


def test_teams_from_response():
    teams = teams_from_response(RESPONSE)
    assert set(teams) == {"Alfa", "Beta"}  # Gamma senza rosa completa resta fuori
    alfa = teams["Alfa"]
    assert len(alfa.players) == ROSTER_SIZE and alfa.gameweek == 3 and alfa.lineup == "3-1-1"
    # Totale come il cron: 6 x 10 (titolari e sesto) + 4 x 10 x 0.75 (panchina), riserve escluse
    assert alfa.score == pytest.approx(90.0)
    assert teams["Beta"].score == 0.0 and teams["Beta"].players[0].score is None  # Non ancora giocata


@pytest.mark.parametrize("bad", [None, [], "x", {}, {"gameweek": None}])
def test_teams_from_response_risposte_non_valide(bad):
    assert teams_from_response(bad) == {}


class FakeRpc:
    def __init__(self, response=RESPONSE, error: Exception | None = None):
        self.response, self.error, self.calls = response, error, 0

    def __call__(self, name, args):
        assert name == "gameweek_lineups" and args == {"p_gameweek": 3}
        self.calls += 1
        if self.error:
            raise self.error
        return self.response


def make_store(rpc, current_gw=5, version=lambda: "v1", loaded=None):
    loaded = loaded if loaded is not None else []
    return MatchupLineupsStore(rpc, version, lambda name, gw: loaded.append((name, gw)) or name, current_gw)


def test_giornata_passata_una_richiesta_poi_memoria():
    rpc = FakeRpc()
    store = make_store(rpc)
    assert store.needs_download(3)
    home, away = store.get(MATCHUP)
    assert (home.name, away.name) == ("Alfa", "Beta")
    assert not store.needs_download(3)
    home2, _ = store.get(MATCHUP)
    assert rpc.calls == 1
    assert home2 is not home  # Team nuovi a ogni apertura: il Court li modifica


def test_nuovi_dati_si_riscarica():
    rpc, version = FakeRpc(), {"v": "v1"}
    store = make_store(rpc, version=lambda: version["v"])
    store.get(MATCHUP)
    version["v"] = "v2"  # Un cron ha aggiornato i dati
    store.get(MATCHUP)
    assert rpc.calls == 2


def test_giornata_in_corso_dalla_cache_locale():
    rpc, loaded = FakeRpc(), []
    store = make_store(rpc, current_gw=3, loaded=loaded)
    assert not store.needs_download(3)
    assert store.get(MATCHUP) == ("Alfa", "Beta")
    assert loaded == [("Alfa", 3), ("Beta", 3)] and rpc.calls == 0


def test_giornata_futura_mai_richiesta():
    rpc = FakeRpc()
    assert make_store(rpc, current_gw=2).get(MATCHUP) is None
    assert rpc.calls == 0


@pytest.mark.parametrize("rpc", [FakeRpc(error=OSError("rete")), FakeRpc(response=None)])
def test_senza_rete_o_senza_dati_nessuna_cache(rpc):
    store = make_store(rpc)
    assert store.get(MATCHUP) is None
    assert store.needs_download(3)  # Si riprova al tocco dopo


def test_squadra_senza_formazione():
    store = make_store(FakeRpc())
    home, away = store.get(Matchup.from_calendar(3, {"home_team": "Gamma", "away_team": "Alfa"}))
    assert home is None and away.name == "Alfa"
