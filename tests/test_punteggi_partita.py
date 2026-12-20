"""Test di punteggi_partita: abbinamento partite-punteggi, partita migliore, N.G. e cache dello store."""
import pytest

from punteggi_partita import GameScoresStore, game_lines, parse_scores


def game(date, opponent, home=True, status="final"):
    return {"date": date, "opponent": opponent, "home": home, "status": status}


RESPONSE = {
    "1": [["2026-12-02", "BOS", "ATL", 20.5], ["2026-12-04", "NYK", "BOS", 31.25]],
    "2": [["2026-12-02", "BOS", "ATL", 8]],
}


def test_parse_scores():
    scores = parse_scores(RESPONSE)
    assert scores[1] == {("2026-12-02", "BOS", "ATL"): 20.5, ("2026-12-04", "NYK", "BOS"): 31.25}
    assert scores[2] == {("2026-12-02", "BOS", "ATL"): 8.0}


@pytest.mark.parametrize("bad", [None, [], "x", {"1": "rotto"}])
def test_parse_scores_risposte_non_valide(bad):
    assert parse_scores(bad) == {}


def test_piu_partite_la_migliore_evidenziata():
    games = [game("2026-12-02", "ATL"), game("2026-12-04", "NYK", home=False), game("2026-12-06", "MIA")]
    lines = game_lines(games, "BOS", parse_scores(RESPONSE)[1])
    assert [ln.label for ln in lines] == ["20.50", "31.25", "N.G."]
    assert [ln.best for ln in lines] == [False, True, False]


def test_partita_conclusa_senza_statistiche_e_non_giocata():
    lines = game_lines([game("2026-12-02", "ATL")], "BOS", {})
    assert lines[0].did_not_play and lines[0].label == "N.G." and not lines[0].best


@pytest.mark.parametrize("status", ["scheduled", "in_progress", "postponed"])
def test_partite_non_concluse_senza_punteggio(status):
    lines = game_lines([game("2026-12-08", "ATL", status=status)], "BOS", {})
    assert lines[0].label == "" and not lines[0].did_not_play


def test_punteggio_presente_anche_se_il_calendario_e_indietro():
    # Calendario in cache ancora "in corso", ma il cron ha già salvato le statistiche
    lines = game_lines([game("2026-12-02", "ATL", status="in_progress")], "BOS", parse_scores(RESPONSE)[1])
    assert lines[0].label == "20.50" and lines[0].best


def test_punteggi_non_caricati_nessun_ng():
    lines = game_lines([game("2026-12-02", "ATL")], "BOS", None)
    assert lines[0].label == "" and not lines[0].did_not_play


def test_cambio_squadra_partita_con_altra_squadra_non_abbinata():
    # Giocatore passato a MIA: il calendario mostra le partite di MIA, il punteggio con BOS non si abbina
    lines = game_lines([game("2026-12-02", "ATL")], "MIA", parse_scores(RESPONSE)[1])
    assert lines[0].label == "N.G."


def test_pari_punteggio_conta_la_prima():
    scores = {("2026-12-02", "BOS", "ATL"): 10.0, ("2026-12-04", "BOS", "NYK"): 10.0}
    lines = game_lines([game("2026-12-02", "ATL"), game("2026-12-04", "NYK")], "BOS", scores)
    assert [ln.best for ln in lines] == [True, False]


class FakeRpc:
    def __init__(self, response=RESPONSE, error=None):
        self.calls, self.response, self.error = [], response, error

    def __call__(self, name, args):
        self.calls.append((name, args))
        if self.error:
            raise self.error
        return self.response


def test_store_scarica_una_volta_per_versione():
    rpc, version = FakeRpc(), {"v": "a"}
    store = GameScoresStore(rpc, lambda: version["v"])
    assert store.cached(7) is None
    assert store.get(7)[1][("2026-12-02", "BOS", "ATL")] == 20.5
    store.get(7)
    assert rpc.calls == [("game_scores", {"p_gameweek": 7})]
    assert store.cached(7) is not None
    version["v"] = "b"  # Nuovo aggiornamento dei dati: si riscarica
    assert store.cached(7) is None
    store.get(7)
    assert len(rpc.calls) == 2


def test_store_errore_nessuna_cache():
    rpc = FakeRpc(error=ConnectionError("rete"))
    store = GameScoresStore(rpc, lambda: "a")
    assert store.get(7) is None
    assert store.get(7) is None
    assert len(rpc.calls) == 2  # Riprova al tocco successivo


def test_store_senza_giornata():
    rpc = FakeRpc()
    store = GameScoresStore(rpc, lambda: "a")
    assert store.get(None) is None and rpc.calls == []
